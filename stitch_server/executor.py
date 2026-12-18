import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event

from stitch_server.storage import StorageError, file_digest, identity, reserve, same_identity

Heartbeat = Callable[[float], None]


class ExecutionError(Exception):
    def __init__(self, code: str, transient: bool = False):
        self.code = code
        self.transient = transient


def subprocess_run(
    args: list[str], pulse: Heartbeat, stop: Event, timeout: float,
    *, output=None, cwd: Path | None = None, progress_path: Path | None = None,
) -> None:
    try:
        process = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=output or subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, cwd=cwd, start_new_session=os.name == "posix",
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise ExecutionError("render") from exc
    start = time.monotonic()
    try:
        while process.poll() is None:
            if stop.wait(0.25):
                raise ExecutionError("stopped", True)
            if time.monotonic() - start > timeout:
                raise ExecutionError("render")
            progress = 0.1
            if progress_path:
                try:
                    with progress_path.open("rb") as stream:
                        line = stream.read(1024)
                    progress = min(0.95, max(0.1, float(json.loads(line)["progress"]) * 0.85 + 0.1))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            pulse(progress)
        if process.returncode:
            raise ExecutionError("render")
    finally:
        if process.poll() is None:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
                process.wait()


def flat_copy(path: Path, output: Path, pulse: Heartbeat, stop: Event) -> None:
    try:
        reserve(output.parent, path.stat().st_size)
    except StorageError as exc:
        raise ExecutionError("disk", True) from exc
    command = [sys.executable, "-m", "stitch_server.executor", str(path), str(output)]
    subprocess_run(command, pulse, stop, 24 * 3600)


def execute(
    manifest: dict, source: Path, result: Path, pulse: Heartbeat, stop: Event,
    helper: Path | None, *, compare_mtime: bool = True,
) -> tuple[str, int]:
    expected = manifest["inputs"][0]["identity"]
    first = identity(source)
    if not same_identity(expected, first, 2_000_000_000 if compare_mtime else 2**64):
        raise ExecutionError("input")
    if manifest["action"] == "flat_copy":
        flat_copy(source, result, pulse, stop)
    else:
        from stitch_server.sdk import render
        render(helper, manifest, source, result, pulse, stop)
    if identity(source) != first:
        raise ExecutionError("input")
    if not result.is_file() or result.stat().st_size <= 0 or result.stat().st_size > manifest["max_bytes"]:
        raise ExecutionError("render")
    return file_digest(result), result.stat().st_size


if __name__ == "__main__":
    with Path(sys.argv[1]).open("rb") as original, Path(sys.argv[2]).open("xb") as target:
        shutil.copyfileobj(original, target, 1024 * 1024)
        target.flush()
        os.fsync(target.fileno())
