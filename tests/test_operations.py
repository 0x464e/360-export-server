import hashlib
import time

import httpx
from conftest import put_clip, wait_for
from fastapi.testclient import TestClient
from test_import import HEADERS, setup, sign_in

from export_server.app import Controller, create_app
from export_server.config import Settings
from export_server.operations import immich_tick
from export_server.storage import CHUNK


def test_manual_adopt_and_upload_protect_outputs(paths, clip):
    put_clip(clip, paths["input"], "a/one.mp4")
    put_clip(clip, paths["input"], "a/two.mp4")
    put_clip(clip, paths["output"], "manual/existing.mp4")
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths)
        one, two = [row["id"] for row in client.get("/api/sources").json()["items"]]
        adopted = client.post("/api/manual/adopt", headers=HEADERS, json={
            "source": one, "path": "manual/existing.mp4", "kind": "flat",
        })
        assert adopted.json()["state"] == "published"
        uploaded = client.post(f"/api/manual/upload/{two}", headers=HEADERS,
                               data={"path": "manual/new.mp4", "kind": "flat"},
                               files={"file": ("sample.mp4", clip.read_bytes(), "video/mp4")})
        assert uploaded.status_code == 200, uploaded.text
        wait_for(lambda: (paths["output"] / "manual/new.mp4").exists(), bool)
        results = client.post("/api/jobs", headers=HEADERS, json={"ids": [one, two], "confirm_flat": True}).json()
        assert len(results["rejected"]) == 2
        assert (paths["output"] / "manual/existing.mp4").read_bytes() == clip.read_bytes()
        assert (paths["output"] / "manual/new.mp4").read_bytes() == clip.read_bytes()


def test_removal_requires_confirmation_after_source_disappears(paths, clip):
    original = put_clip(clip, paths["input"], "one.mp4")
    put_clip(clip, paths["input"], "another.mp4")
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths)
        source = next(row["id"] for row in client.get("/api/sources").json()["items"] if row["path"] == "one.mp4")
        assert client.post("/api/jobs", json={"ids": [source], "confirm_flat": True}, headers=HEADERS).json()["jobs"]
        wait_for(lambda: client.get("/api/jobs").json(), lambda data: data["items"][0]["state"] == "done")
        assert client.post("/api/removals/preview", json={"ids": [source]}, headers=HEADERS).status_code == 409
        original.unlink()
        preview = client.post("/api/removals/preview", json={"ids": [source]}, headers=HEADERS).json()
        assert preview["outputs"][0]["path"] == "one.mp4"
        assert (paths["output"] / "one.mp4").is_file()
        payload = {"token": preview["token"]}
        assert client.post("/api/removals/confirm", json=payload, headers=HEADERS).json()["removed"] == ["one.mp4"]
        assert client.post("/api/removals/confirm", json=payload, headers=HEADERS).status_code == 409
        assert not (paths["output"] / "one.mp4").exists()


def test_chunk_resume_and_wrong_digest(paths, clip):
    put_clip(clip, paths["input"], "clip.mp4")
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths, local_worker=False, transfer="transfer-only")
        worker = client.post("/api/workers", json={"name": "Worker"}, headers=HEADERS).json()
        base = f"/api/worker/{worker['id']}"
        assert client.post(base + "/claim", json={}).status_code == 401
        source = client.get("/api/sources").json()["items"][0]["id"]
        assert client.post("/api/jobs", json={"ids": [source], "target": worker["id"], "confirm_flat": True},
                           headers=HEADERS).json()["jobs"]
        credentials = {"Authorization": f"Bearer {worker['token']}"}
        claim = client.post(base + "/claim", headers=credentials, json={
            "actions": ["flat_copy"], "roots": [], "scratch_free": 1024**3, "max_bytes": 1024**3,
        }).json()
        headers = {**credentials, "X-Attempt-Token": claim["token"]}
        endpoint = base + f"/attempt/{claim['attempt']}"
        assert client.get(endpoint + "/input/0", headers={**headers, "Range": "bytes=0-63"}).content == clip.read_bytes()[:64]
        data = b"x" * CHUNK
        total = len(data) + 32
        assert client.put(endpoint + "/result", params={"offset": 0, "total": total}, content=data,
                          headers={**headers, "X-Chunk-SHA256": "0"*64}).status_code == 422
        chunk_headers = {**headers, "X-Chunk-SHA256": hashlib.sha256(data).hexdigest()}
        for _ in range(2):
            assert client.put(endpoint + "/result", params={"offset": 0, "total": total},
                              content=data, headers=chunk_headers).json()["offset"] == CHUNK
        tail = b"y" * 32
        assert client.put(endpoint + "/result", params={"offset": CHUNK, "total": total}, content=tail,
                          headers={**headers, "X-Chunk-SHA256": hashlib.sha256(tail).hexdigest()}).status_code == 200
        assert client.post(endpoint + "/complete", headers=headers, json={"digest": "0"*64, "size": total}).status_code == 200
        wait_for(lambda: client.get("/api/jobs").json(), lambda data: data["items"][0]["state"] == "review")
        assert not (paths["output"] / "clip.mp4").exists()


def test_immich_fixture_retries_without_export(paths, monkeypatch):
    library = "12345678-9abc-4def-8123-456789abcdef"
    monkeypatch.setenv("EXPORT360_IMMICH_URL", "https://immich.example.invalid")
    monkeypatch.setenv("EXPORT360_IMMICH_KEY", "fixture-key")
    monkeypatch.setenv("EXPORT360_IMMICH_LIBRARY", library)
    controller = Controller(paths["state"])
    times = []
    with controller.db.connect(write=True) as conn:
        conn.execute("INSERT INTO immich_scans VALUES ('fixture-batch','pending',0,0,?)", (time.time(),))

    def remote(request):
        assert request.method == "POST"
        assert request.url.path == f"/api/libraries/{library}/scan"
        assert request.headers["x-api-key"] == "fixture-key"
        times.append(time.time())
        return httpx.Response(503 if len(times) == 1 else 204)

    fixture = httpx.MockTransport(remote)
    immich_tick(controller, fixture)
    immich_tick(controller, fixture)
    assert len(times) == 1
    with controller.db.connect(write=True) as conn:
        assert conn.execute("SELECT state FROM immich_scans").fetchone()[0] == "retry"
        conn.execute("UPDATE immich_scans SET next_run=0")
    immich_tick(controller, fixture)
    with controller.db.connect() as conn:
        assert tuple(conn.execute("SELECT state,attempts FROM immich_scans").fetchone()) == ("requested", 2)
        assert not conn.execute("SELECT 1 FROM jobs").fetchone()


def test_automatic_schedule_requires_setup_and_never_queues_flat_without_consent(paths, clip):
    put_clip(clip, paths["input"], "clip.mp4")
    controller = Controller(paths["state"])
    config = Settings(input_path=str(paths["input"]), output_path=str(paths["output"]),
                      staging_path=str(paths["stage"]), policy="immediate", stable_seconds=0)
    from export_server.catalog import scan
    from export_server.operations import save_settings, schedule
    schedule(controller, config)
    save_settings(controller, config)
    scan(controller.db, config)
    schedule(controller, config)
    with controller.db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM jobs").fetchone()


def test_webhook_emits_counts_without_paths_or_credentials(paths, clip, monkeypatch):
    from test_durability import configured_queue

    from export_server.notifications import notify

    _, db, config, queue = configured_queue(paths, clip)
    assert queue.enqueue([1], config, "local", flat=True)["jobs"]
    assert queue.control_jobs([1], "cancel", None) == 1
    monkeypatch.setenv("EXPORT360_NOTIFICATION_URL", "https://listener.example.invalid/receive")
    monkeypatch.setenv("EXPORT360_NOTIFICATION_TOKEN", "test-bearer")
    received = []

    def fixture(request):
        import json

        event = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer test-bearer"
        assert event == {"event": "stitch.batch.finished", "batch": request.headers["idempotency-key"],
                         "counts": {"canceled": 1}}
        received.append(event)
        return httpx.Response(204)

    transport = httpx.MockTransport(fixture)
    notify(db, transport)
    notify(db, transport)
    assert len(received) == 1


def test_background_policy_has_inventory_baseline(paths, clip):
    from export_server.catalog import scan
    from export_server.operations import save_settings, schedule

    controller = Controller(paths["state"])
    config = Settings(input_path=str(paths["input"]), output_path=str(paths["output"]),
                      staging_path=str(paths["stage"]), policy="immediate", stable_seconds=0)
    old = paths["input"] / "existing.insv"
    old.write_bytes(clip.read_bytes())
    save_settings(controller, config)
    assert scan(controller.db, config)["healthy"]
    schedule(controller, config)
    with controller.db.connect() as conn:
        assert not conn.execute("SELECT id FROM jobs").fetchall()
    (paths["input"] / "new.insv").write_bytes(clip.read_bytes())
    assert scan(controller.db, config)["healthy"]
    schedule(controller, config)
    with controller.db.connect() as conn:
        assert [tuple(row) for row in conn.execute(
            "SELECT j.action,s.path FROM jobs j JOIN sources s ON s.id=j.source"
        )] == [("probe", "new.insv")]
