import os
import shutil
import subprocess
from pathlib import Path
from threading import Event

import pytest
from conftest import wait_for
from test_import import HEADERS, setup, sign_in

from export_server.config import Profile
from export_server.executor import ExecutionError
from export_server.media import probe
from export_server.sdk import (
    VendorEvidence,
    capture_info,
    classify,
    exif,
    repair,
    stitch_plan,
    tags_for_source,
    validate_stitched,
)
from export_server.sdk_worker import helper_version, probe_on_worker, render
from export_server.storage import identity
from export_server.worker import capabilities


def vendor(**updates):
    return VendorEvidence.model_validate({
        "protocol": 1, "sdk": "3.2.0", "media_ok": True, "metadata_ok": True, "mode": 0,
        "width": 7680, "height": 3840, "model": "Insta360 X6", "gyro": True, "gps_status": "absent", **updates,
    })


def dual(rate="30000/1001"):
    lens = {"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 3840,
            "profile": "Main 10", "color_range": "tv", "color_space": "bt709", "color_primaries": "bt709",
            "color_transfer": "bt709", "avg_frame_rate": rate, "duration": "20.0", "bit_rate": "92000000"}
    return {"streams": [lens, lens.copy()]}


def test_mode_and_rational_fps_and_bitrate_policy():
    category, _, evidence = classify("insv", vendor(), dual(), {})
    assert category == "sphere_video"
    assert evidence["fps"] == "30000/1001"
    assert evidence["bit_depth"] == 10
    assert stitch_plan(evidence, Profile())["estimated_bps"] == 92_000_000
    chosen = stitch_plan(evidence, Profile(bitrate_mode="combined", fraction=.75, max_mbps=130, width_cap=6016))
    assert chosen["bitrate"] == 130_000_000 and chosen["height"] == 3008
    for mode, word in [(1, "Bullet Time"), (2, "Timelapse"), (20, "PureVideo")]:
        result = classify("insv", vendor(mode=mode), dual("120000/1001"), {})
        assert result[0] == "review" and word in result[1]
    result = classify("insv", vendor(), dual("120000/1001"), {})
    assert result[0] == "review" and "ordinary high-frame-rate" in result[1].lower()
    assert classify("insv", vendor(), {"streams": dual()["streams"][:1]}, {})[0] == "review"
    assert classify("insv", vendor(metadata_ok=False), dual(), {})[0] == "review"


def test_photo_zero_video_dimensions_and_timezone_rollover():
    info = {"streams": [{"codec_type": "video", "codec_name": "mjpeg", "width": 15520, "height": 7760}]}
    tags = {"IFD0:Model": "Insta360 X6", "ExifIFD:DateTimeOriginal": "2025:11:21 22:59:17"}
    category, _, evidence = classify("insp", vendor(width=0, height=0), info, tags)
    assert category == "sphere_photo"
    assert evidence["capture"]["utc"] is None
    assert evidence["capture"]["wall"] == "2025-11-21T22:59:17"
    original = {"QuickTime:CreateDate": "2025:11:21 22:59:17"}
    result = capture_info(original, photo=False, timezone="Europe/Helsinki")
    assert result["wall"] == "2025-11-22T00:59:17"
    assert result["utc"] == "2025-11-21T22:59:17+00:00"


def test_absent_late_and_valid_gps():
    tags = {"QuickTime:CreateDate": "2025:01:01 00:00:00"}
    epoch = 1735689600000
    assert classify("insv", vendor(), dual(), tags)[2]["gps"] is None
    gps = {"timestamp_ms": epoch + 480, "latitude": 10, "longitude": 20}
    assert classify("insv", vendor(gps=gps, gps_status="in_clip"), dual(), tags)[2]["gps"] == gps
    gps["timestamp_ms"] += 6000
    evidence = classify("insv", vendor(gps=gps, gps_status="in_clip"), dual(), tags)[2]
    assert evidence["gps_status"] == "late" and evidence["gps"] is None


def test_worker_advertises_model_backed_modes_only_with_model_payload(tmp_path, monkeypatch):
    helper = tmp_path / "bridge"
    helper.touch()
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setenv("EXPORT360_SDK_HELPER", str(helper))
    monkeypatch.setenv("EXPORT360_SDK_MODELS", str(models))
    monkeypatch.setattr("export_server.sdk_worker.helper_version", lambda _: "3.2.0")

    empty = capabilities({}, tmp_path, 10**9)
    assert empty["sdk"] == "3.2.0"
    assert empty["stitch_modes"] == ["optical"] and not empty["flowstate"]

    model = models / "fixture.ins"
    model.touch()
    empty_file = capabilities({}, tmp_path, 10**9)
    assert empty_file["stitch_modes"] == ["optical"] and not empty_file["flowstate"]

    model.write_bytes(b"fixture model")
    ready = capabilities({}, tmp_path, 10**9)
    assert ready["stitch_modes"] == ["ai", "optical"] and ready["flowstate"]


@pytest.mark.skipif(os.name == "nt", reason="Uses a disposable POSIX executable")
def test_zero_exit_without_completed_message_fails(tmp_path, clip):
    helper = tmp_path / "empty-helper"
    helper.write_text("#!/bin/sh\nexit 0\n")
    helper.chmod(0o700)
    assert helper_version(helper) is None
    result = tmp_path / "view.mp4"
    report = {"model": "X5", "width": 7680, "height": 3840}
    plan = {"evidence": report, "profile": {"stitch": "optical", "flowstate": False},
            "action": "stitch_video", "render": stitch_plan(report, Profile()), "max_bytes": 10**9}
    with pytest.raises(ExecutionError):
        render(helper, plan, clip, result, lambda _: None, Event())
    assert not result.exists()


@pytest.mark.skipif(os.name == "nt", reason="Fixture bridge is a POSIX executable")
def test_photo_probe_and_render_in_real_job_path(paths, monkeypatch):
    if not shutil.which("exiftool"):
        pytest.skip("ExifTool is needed for the synthetic JPEG metadata round trip")
    from fastapi.testclient import TestClient

    from export_server.app import create_app

    source = paths["input"] / "sample.insp"
    original = paths["state"] / "fixture.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=11904x5952:rate=1",
                    "-frames:v", "1", "-threads", "1", "-q:v", "18", str(original)], check=True)
    subprocess.run(["exiftool", "-overwrite_original", "-IFD0:Make=Arashi Vision", "-IFD0:Model=Insta360 X5",
                    "-ExifIFD:DateTimeOriginal=2025:11:21 23:11:09", str(original)],
                   stdout=subprocess.DEVNULL, check=True)
    shutil.copyfile(original, source)
    helper = paths["state"] / "fixture-adapter"
    import sys

    helper.write_text(f"""#!{sys.executable}
import json
import subprocess
import sys
from pathlib import Path
op, reply, *args = sys.argv[2:]
payload = {{"protocol": 1}}
if op == "version":
    payload["sdk"] = "3.2.0"
if op == "probe":
    payload.update(sdk="3.2.0", media_ok=True, metadata_ok=True, mode=3, width=0, height=0,
                   model="Insta360 X5", gyro=True, gps_status="absent")
if op == "photo":
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={{args[4]}}x{{args[5]}}:rate=1", "-frames:v", "1",
                    "-threads", "1", args[1]], check=True)
    payload["completed"] = True
Path(reply).write_text(json.dumps(payload))
""")
    helper.chmod(0o700)
    monkeypatch.setenv("EXPORT360_SDK_HELPER", str(helper))
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths)
        row = client.get("/api/sources").json()["items"][0]
        assert row["classification"] == "pending_probe"
        assert client.post("/api/jobs", json={"ids": [row["id"]], "action": "probe"}, headers=HEADERS).json()["jobs"]
        wait_for(lambda: client.get("/api/sources").json()["items"][0],
                 lambda item: item["classification"] == "sphere_photo", timeout=30)
        queued = client.post("/api/jobs", json={"ids": [row["id"]], "profile": {
            "width_cap": 1920, "stitch": "optical", "flowstate": False,
        }}, headers=HEADERS).json()
        assert queued["jobs"], queued
        job = wait_for(lambda: client.get("/api/jobs").json()["items"][0],
                       lambda item: item["state"] in {"done", "review"}, timeout=30)
        assert job["state"] == "done", job
    output = paths["output"] / "sample.jpg"
    metadata = exif(output, ["XMP-GPano:ProjectionType", "XMP-GPano:FullPanoWidthPixels",
                             "ExifIFD:DateTimeOriginal", "ExifIFD:OffsetTimeOriginal", "IFD0:Make"])
    assert metadata["IFD0:Make"] == "Arashi Vision"
    assert metadata["XMP-GPano:ProjectionType"] == "equirectangular"
    assert metadata["XMP-GPano:FullPanoWidthPixels"] == 1920
    assert metadata["ExifIFD:DateTimeOriginal"] == "2025:11:21 23:11:09"
    assert "ExifIFD:OffsetTimeOriginal" not in metadata


def test_opt_in_real_sdk_smoke(tmp_path):
    raw_source, raw_helper = os.environ.get("EXPORT360_SMOKE_SOURCE"), os.environ.get("EXPORT360_SDK_HELPER")
    if not raw_source or not raw_helper:
        pytest.skip("Set EXPORT360_SMOKE_SOURCE and EXPORT360_SDK_HELPER for an authorized isolated fixture")
    source, helper = Path(raw_source).resolve(strict=True), Path(raw_helper).resolve(strict=True)
    assert source.suffix.lower() in {".insp", ".insv"}
    vendor_data = probe_on_worker(helper, source, identity(source), lambda _: None, Event(), shared=True)
    category, why, evidence = classify(source.suffix.lower()[1:], VendorEvidence.model_validate(vendor_data),
                                        probe(source), tags_for_source(source))
    assert category in {"sphere_video", "sphere_photo"}, why
    photo = category == "sphere_photo"
    profile = Profile(full_decode=True)
    plan = {"action": "stitch_photo" if photo else "stitch_video", "evidence": evidence,
            "profile": profile.model_dump(), "render": stitch_plan(evidence, profile), "max_bytes": 256 * 1024**3}
    target = tmp_path / ("render.jpg" if photo else "render.mp4")
    render(helper, plan, source, target, lambda _: None, Event())
    validate_stitched(target, source, plan)
    repair(target, source, plan)


def test_worker_runs_sdk_probe_when_metadata_tools_reject_input(tmp_path, monkeypatch):
    from export_server import sdk_worker
    from export_server.media import MediaError

    source = tmp_path / "invalid.insv"
    source.write_bytes(b"synthetic invalid input")
    negative = vendor(media_ok=False, metadata_ok=False, mode=-1, width=0, height=0,
                      model="", gyro=False, gps_status="parse_failure")

    def fail_tags(_):
        raise MediaError("Independent metadata reader rejected the input")

    def bridge(args, *_args, **_kwargs):
        assert args[1:3] == ["v1", "probe"]
        assert args[5:] == ["0", "0"]
        Path(args[3]).write_text(negative.model_dump_json())

    monkeypatch.setattr(sdk_worker, "tags_for_source", fail_tags)
    monkeypatch.setattr(sdk_worker, "subprocess_run", bridge)
    assert probe_on_worker(tmp_path / "helper", source, identity(source), lambda _: None, Event(),
                           shared=True) == negative.model_dump()


def test_completed_negative_sdk_probe_moves_recording_to_review(paths):
    from export_server.catalog import scan
    from export_server.config import Settings
    from export_server.db import Database, set_setting
    from export_server.queue import VERSION, Queue

    source = paths["input"] / "invalid.insv"
    source.write_bytes(b"synthetic invalid input")
    config = Settings(input_path=str(paths["input"]), stable_seconds=0)
    db = Database(paths["state"] / "catalog.sqlite")
    with db.connect(write=True) as conn:
        set_setting(conn, "configured", True)
    scan(db, config)
    queue = Queue(db, paths["state"])
    assert queue.enqueue([1], config, "local", action="probe")["jobs"]
    job = queue.claim("local", {"protocol": VERSION, "actions": ["probe"], "max_bytes": 1000, "local": True}, config)
    assert job
    negative = vendor(media_ok=False, metadata_ok=False, mode=-1, width=0, height=0,
                      model="", gyro=False, gps_status="parse_failure").model_dump()
    for _ in range(2):
        queue.complete_probe("local", job["attempt"], job["token"], negative, config)
    with db.connect() as conn:
        assert tuple(conn.execute("SELECT classification,reason FROM sources").fetchone()) == (
            "review", "SDK could not parse media or camera metadata",
        )
        assert conn.execute("SELECT state FROM jobs").fetchone()[0] == "done"
    assert not queue.enqueue([1], config, "local")["jobs"]
