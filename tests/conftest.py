import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest


@pytest.fixture
def paths(tmp_path):
    result = {key: tmp_path / key for key in ("input", "output", "stage", "shared", "state")}
    for path in result.values():
        path.mkdir()
    return result


@pytest.fixture
def clip(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("Synthetic video generation requires FFmpeg")
    path = tmp_path / "synthetic.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=30000/1001",
        "-t", "1.1", "-threads", "1", "-c:v", "mpeg4", str(path),
    ], check=True)
    return path


def put_clip(clip: Path, root: Path, relative: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(clip, path)
    return path


def wait_for(get, check, timeout=18):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = get()
        if check(result):
            return result
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for condition. Last observed: {result}")


@contextmanager
def process(args, env):
    proc = subprocess.Popen([sys.executable, "-m", "export_server", *args], env=env)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(14)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
