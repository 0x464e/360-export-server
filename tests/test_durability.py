import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import put_clip

from export_server.catalog import scan
from export_server.config import Settings
from export_server.db import Database, encode, set_setting
from export_server.queue import VERSION, Conflict, Queue
from export_server.storage import StorageError, file_digest, safe_path


def configured_queue(paths, clip):
    source = put_clip(clip, paths["input"], "roundtrip/clip.mp4")
    config = Settings(input_path=str(paths["input"]), output_path=str(paths["output"]),
                      staging_path=str(paths["stage"]), stable_seconds=0)
    db = Database(paths["state"] / "catalog.sqlite")
    with db.connect(write=True) as conn:
        set_setting(conn, "configured", True)
    scan(db, config)
    queue = Queue(db, paths["state"])
    return source, db, config, queue


def cap(**updates):
    return {"protocol": VERSION, "actions": ["flat_copy"], "roots": [], "transfer": True,
            "max_bytes": 1024**3, "scratch_free": 1024**3, **updates}


def job_state(db):
    with db.connect() as conn:
        return conn.execute("SELECT state FROM jobs ORDER BY id DESC").fetchone()[0]


def prepare(paths, clip, *, ready=True):
    source, db, config, queue = configured_queue(paths, clip)
    assert queue.enqueue([1], config, "local", flat=True)["jobs"]
    job = queue.claim("local", cap(local=True), config)
    assert job
    result = queue.result_file(job["attempt"], job)
    result.write_bytes(source.read_bytes())
    proof = (file_digest(result), result.stat().st_size)
    queue.complete("local", job["attempt"], job["token"], *proof)
    queue.complete("local", job["attempt"], job["token"], *proof)  # Lost response and repeat.
    if ready:
        queue.validate_one(config)
        assert job_state(db) == "publishing"
    return db, config, queue, job


def test_recover_after_link_before_database_commit(paths, clip, monkeypatch):
    db, config, queue, job = prepare(paths, clip)
    from export_server import queue as queue_module

    class Interruption(BaseException):
        pass

    def stop_after_link(_directory):
        raise Interruption

    with monkeypatch.context() as patch:
        patch.setattr(queue_module, "sync_dir", stop_after_link)
        with pytest.raises(Interruption):
            queue.publish_one(config)
    final = paths["output"] / "roundtrip/clip.mp4"
    assert final.read_bytes() == clip.read_bytes()
    assert job_state(db) == "publishing"
    Queue(Database(db.path), paths["state"]).publish_one(config)
    assert job_state(db) == "done"
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM publications WHERE state='published'").fetchone()[0] == 1
    assert final.read_bytes() == clip.read_bytes()


def test_repaired_result_is_synced_and_published(paths, clip, monkeypatch):
    from export_server import sdk

    source, db, config, queue = configured_queue(paths, clip)
    original = source.read_bytes()
    with db.connect(write=True) as conn:
        conn.execute("UPDATE sources SET classification='sphere_photo',evidence=?",
                     (encode({"sdk": "3.2.0", "model": "X6", "width": 15520}),))
    assert queue.enqueue([1], config, "local")["jobs"]
    job = queue.claim("local", cap(local=True, actions=["stitch_photo"], sdk="3.2.0", cameras=["X6"],
                                   bit_depths=[8], stitch_modes=["ai"], flowstate=True), config)
    assert job
    result = queue.result_file(job["attempt"], job)
    result.write_bytes(b"synthetic render")
    queue.complete("local", job["attempt"], job["token"], file_digest(result), result.stat().st_size)
    monkeypatch.setattr(sdk, "validate_stitched", lambda *_: {})
    monkeypatch.setattr(sdk, "repair", lambda path, *_: path.write_bytes(b"synthetic repaired render"))

    queue.validate_one(config)
    assert job_state(db) == "publishing"
    queue.publish_one(config)
    assert job_state(db) == "done"
    assert (paths["output"] / "roundtrip/clip.jpg").read_bytes() == b"synthetic repaired render"
    assert source.read_bytes() == original


def test_link_unavailable_and_disk_full_fail_closed(paths, clip, monkeypatch):
    db, config, queue, _ = prepare(paths, clip)
    from export_server import queue as queue_module

    def no_link(*_):
        raise OSError("no hard links")

    with monkeypatch.context() as patch:
        patch.setattr(queue_module.os, "link", no_link)
        queue.publish_one(config)
    assert job_state(db) == "review"
    assert not list(paths["output"].rglob("*.mp4"))
    assert not list(paths["stage"].iterdir())
    assert queue.control_jobs([1], "retry", None) == 1
    job = queue.claim("local", cap(local=True), config)
    assert job
    result = queue.result_file(job["attempt"], job)
    result.write_bytes(clip.read_bytes())
    queue.complete("local", job["attempt"], job["token"], file_digest(result), result.stat().st_size)

    def disk_full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(queue_module, "copy_verified", disk_full)
    queue.validate_one(config)
    assert job_state(db) == "review"
    assert not list(paths["output"].rglob("*.mp4"))


def test_wrong_worker_cancel_expiry_restart_and_atomic_claim(paths, clip):
    _, db, config, queue = configured_queue(paths, clip)
    first, second = [queue.enroll(name)["id"] for name in ("First", "Second")]
    assert queue.enqueue([1], config, "any", flat=True)["jobs"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda worker: queue.claim(worker, cap(), config), [first, second]))
    assert sum(job is not None for job in results) == 1
    owner, stale = next((worker, job) for worker, job in zip((first, second), results, strict=True) if job)
    other = second if owner == first else first
    with pytest.raises(Conflict):
        queue.beat(other, stale["attempt"], stale["token"], 1)
    with db.connect(write=True) as conn:
        conn.execute("UPDATE attempts SET lease=?", (time.time() - 1,))
    reopened = Queue(Database(db.path), paths["state"])
    reopened.expire()
    assert job_state(db) == "queued"
    with db.connect(write=True) as conn:
        conn.execute("UPDATE jobs SET next_run=0")
    live = reopened.claim(other, cap(), config)
    assert live and live["attempt"] != stale["attempt"]
    with pytest.raises(Conflict):
        reopened.complete(owner, stale["attempt"], stale["token"], "0" * 64, clip.stat().st_size)
    assert reopened.control_jobs([live["job"]], "cancel", None) == 1
    with pytest.raises(Conflict):
        reopened.complete(other, live["attempt"], live["token"], "0" * 64, clip.stat().st_size)
    assert not list(paths["output"].rglob("*.mp4"))


def test_lease_fence_checks_source_revision_before_publication(paths, clip):
    db, config, queue, _ = prepare(paths, clip)
    original = paths["input"] / "roundtrip/clip.mp4"
    original.write_bytes(clip.read_bytes() + b"changed")
    queue.publish_one(config)
    assert not list(paths["output"].rglob("*.mp4"))
    assert job_state(db) == "review"


@pytest.mark.parametrize("relative", ["../outside", "dir/../x", "C:/file.mp4", "file.mp4:stream",
                                      "//nas/share/video.mp4", "dir\\video.mp4", "AUX.txt", "a./x", "folder//name"])
def test_worker_path_components_reject_windows_and_traversal(paths, relative):
    with pytest.raises(StorageError):
        safe_path(paths["input"], relative)


def test_symlink_and_mount_loss(paths, clip):
    source, db, config, _ = configured_queue(paths, clip)
    (paths["input"] / "escape").symlink_to(paths["output"], target_is_directory=True)
    with pytest.raises(StorageError):
        safe_path(paths["input"], "escape/output.mp4")
    paths["input"].rename(paths["input"].with_name("offline-mount"))
    paths["input"].mkdir()
    result = scan(db, config)
    assert not result["healthy"]
    with db.connect() as conn:
        assert conn.execute("SELECT availability FROM sources").fetchone()[0] == "present"
    assert not source.exists()


def test_draining_fences_new_claims(paths, clip):
    _, db, config, queue = configured_queue(paths, clip)
    remote = queue.enroll("Desktop")["id"]
    assert queue.enqueue([1], config, remote, flat=True)["jobs"]
    with db.connect(write=True) as conn:
        set_setting(conn, "queue_mode", "draining")
    assert queue.claim(remote, cap(), config) is None
    assert job_state(db) == "queued"


def test_root_marker_preserves_health_after_last_original_is_removed(paths, clip):
    source, db, config, _ = configured_queue(paths, clip)
    (paths["input"] / ".stitch-root").write_text("fixture-id\n")
    config.storage_id = "verified-recordings"
    config.input_marker = "fixture-id"
    assert scan(db, config)["healthy"]
    source.unlink()
    assert scan(db, config)["healthy"]
    with db.connect() as conn:
        assert conn.execute(
            "SELECT availability FROM sources WHERE root='verified-recordings'"
        ).fetchone()[0] == "missing"
