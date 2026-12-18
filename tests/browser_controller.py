"""Isolated controller fixture used by Playwright's webServer."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory(prefix="stitch-browser-") as directory:
        root = Path(directory)
        recordings = root / "input"
        (recordings / "Weekend").mkdir(parents=True)
        for folder in ("library", "staging", "state"):
            (root / folder).mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=30",
                        "-t", "1", "-threads", "1", "-c:v", "mpeg4", str(recordings / "Weekend" / "Clip_01.MP4")],
                       check=True)
        (recordings / "Weekend" / "Photo.insp").write_bytes(b"synthetic review sample")
        env = {
            **os.environ,
            "STITCH_STATE": str(root / "state"),
            "STITCH_INPUT_PATH": str(recordings),
            "STITCH_OUTPUT_PATH": str(root / "library"),
            "STITCH_STAGING_PATH": str(root / "staging"),
            "STITCH_ADMIN_PASSWORD": "browser-fixture-password",
            "STITCH_LOCAL_WORKER": "true",
            "STITCH_DEFAULT_WORKER": "local",
            "STITCH_SECURE_COOKIE": "false",
        }
        subprocess.run([sys.executable, "-m", "stitch_server", "controller", "--port", "18750"], env=env, check=True)


if __name__ == "__main__":
    main()
