import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event

from export_server.storage import BUFFER, StorageError, file_digest, identity, reserve, same_identity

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
            env={key: value for key, value in os.environ.items() if not key.startswith("EXPORT360_")},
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
    with tempfile.TemporaryDirectory() as temp:
        progress = Path(temp) / "copy-progress.json"
        command = [sys.executable, "-m", "export_server.executor", str(path), str(output), str(progress)]
        subprocess_run(command, pulse, stop, 24 * 3600, progress_path=progress)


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
        from export_server.sdk_worker import render
        render(helper, manifest, source, result, pulse, stop)
    if identity(source) != first:
        raise ExecutionError("input")
    if not result.is_file() or result.stat().st_size <= 0 or result.stat().st_size > manifest["max_bytes"]:
        raise ExecutionError("render")
    def verify_tick() -> None:
        if stop.is_set():
            raise ExecutionError("stopped", True)
        pulse(0.95)

    return file_digest(result, verify_tick), result.stat().st_size


def copy_main() -> None:
    source, result, progress = map(Path, sys.argv[1:])
    size = source.stat().st_size
    copied = 0
    last_progress = 0.0
    with source.open("rb") as original, result.open("xb") as target:
        while copied < size and (block := original.read(min(BUFFER, size - copied))):
            target.write(block)
            copied += len(block)
            if time.monotonic() - last_progress >= 0.5:
                progress.write_text(json.dumps({"progress": copied / size}))
                last_progress = time.monotonic()
        if copied != size or original.read(1):
            raise StorageError("Input changed during copy")
        target.flush()
        os.fsync(target.fileno())


if __name__ == "__main__":
    copy_main()
