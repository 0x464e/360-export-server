import json
import os
import subprocess
import tempfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from threading import Event

from export_server.config import Profile
from export_server.executor import ExecutionError, Heartbeat, subprocess_run
from export_server.media import MediaError, duration, probe, streams
from export_server.sdk import SDK_VERSION, VendorEvidence, capture_info, tags_for_source
from export_server.storage import identity, reserve, same_identity

ACCESSORIES = {-1, 0, 9, 10, 11, 12, 14, 15, 16}


def read_message(path: Path) -> dict:
    try:
        if path.stat().st_size > 64 * 1024:
            raise ValueError("Bridge reply too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["protocol"] != 1:
            raise ValueError("Bridge protocol mismatch")
        return data
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ExecutionError("render") from exc


def helper_version(helper: Path) -> str | None:
    try:
        version = helper.stat()
    except OSError:
        return None
    return cached_helper_version(helper, version.st_mtime_ns, version.st_size)


@lru_cache(maxsize=8)
def cached_helper_version(helper: Path, mtime_ns: int, size: int) -> str | None:
    try:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "version.json"
            subprocess_run([str(helper), "v1", "version", str(path)], lambda _: None, Event(), 10,
                           cwd=Path(temp))
            version = read_message(path).get("sdk")
            return version if version == SDK_VERSION else None
    except (ExecutionError, OSError):
        return None


def probe_on_worker(helper: Path | None, source: Path, expected: dict, pulse: Heartbeat, stop: Event,
                    *, shared: bool) -> dict:
    if not helper:
        raise ExecutionError("unsupported")
    try:
        observed = identity(source)
        if not same_identity(expected, observed, 2_000_000_000 if shared else 2**64):
            raise ExecutionError("input")
        anchor = end = 0
        try:
            timing = capture_info(tags_for_source(source), source.suffix.lower() == ".insp")
            if timing["utc"]:
                info = probe(source)
                video = streams(info, "video")
                if video:
                    anchor = int(datetime.fromisoformat(timing["utc"]).timestamp() * 1000)
                    end = anchor + int(duration(video[0], info) * 1000)
        except MediaError:
            # The independent probe may reject corrupt input before the SDK gets a turn.
            # Continue without a GPS window so the controller can record the SDK's verdict.
            anchor = end = 0
        with tempfile.TemporaryDirectory() as temp:
            reply = Path(temp) / "probe.json"
            subprocess_run([str(helper), "v1", "probe", str(reply), str(source), str(anchor), str(end)],
                           pulse, stop, 60, cwd=Path(temp))
            if identity(source) != observed:
                raise ExecutionError("input")
            return VendorEvidence.model_validate(read_message(reply)).model_dump()
    except (MediaError, ValueError) as exc:
        raise ExecutionError("input") from exc


def models_path(helper: Path) -> Path:
    return Path(os.environ.get("EXPORT360_SDK_MODELS", str(helper.parent / "models"))).resolve()


def has_models(directory: Path) -> bool:
    try:
        return any(model.is_file() and model.stat().st_size > 0 for model in directory.glob("*.ins"))
    except OSError:
        return False


def render(helper: Path | None, manifest: dict, source: Path, result: Path, pulse: Heartbeat, stop: Event) -> None:
    if not helper:
        raise ExecutionError("unsupported")
    profile = Profile.model_validate(manifest["profile"])
    evidence = manifest["evidence"]
    plan = manifest["render"]
    if profile.accessory not in ACCESSORIES:
        raise ExecutionError("unsupported")
    if evidence["model"] != "X5" and profile.accessory in {14, 15, 16}:
        raise ExecutionError("unsupported")
    if os.environ.get("EXPORT360_GPU_MIN_FREE_MIB"):
        check_gpu()
    reserve(result.parent, min(manifest["max_bytes"], plan["estimated_bytes"] or 128 * 1024**2))
    photo = manifest["action"] == "stitch_photo"
    models = models_path(helper)
    if (profile.stitch == "ai" or profile.flowstate) and not has_models(models):
        raise ExecutionError("unsupported")
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        reply, progress = directory / "result.json", directory / "progress.json"
        subprocess_run([
            str(helper), "v1", "photo" if photo else "video", str(reply), str(source), str(result), str(progress),
            str(models) + os.sep, str(plan["width"]), str(plan["height"]), str(profile.accessory), str(plan["bitrate"]),
            str(int(evidence.get("bit_depth") == 10)), str(int(profile.flowstate)), str(int(profile.fusion)),
            profile.stitch,
        ], pulse, stop, 900 if photo else 24 * 3600, cwd=directory, progress_path=progress)
        if read_message(reply).get("completed") is not True:
            raise ExecutionError("render")


def check_gpu() -> None:
    try:
        command = ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"]
        selector = os.environ.get("EXPORT360_GPU_ID")
        if selector:
            command += ["-i", selector]
        output = subprocess.check_output(command, timeout=5, stderr=subprocess.DEVNULL, text=True)
        readings = [int(line.strip()) for line in output.splitlines() if line.strip()]
        required = int(os.environ["EXPORT360_GPU_MIN_FREE_MIB"])
        if not readings or readings[0] < required:
            raise ExecutionError("gpu", True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ExecutionError("gpu_unavailable", True) from exc
