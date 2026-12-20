"""Check locally built images with isolated Compose storage and a disposable input."""

import argparse
import os
import re
import shutil
import socket
import subprocess
import tempfile
import uuid
from contextlib import ExitStack
from pathlib import Path

import httpx
from conftest import process, wait_for

HEADERS = {"X-Export360-Request": "1"}
SLIM_CHECK = r"""
import os
import subprocess
import sys
import sysconfig
from importlib.metadata import distribution
from importlib.util import find_spec
from pathlib import Path
from stat import S_IMODE

assert os.getuid() == os.getgid() == 1000
state = Path("/state")
assert state.stat().st_uid == state.stat().st_gid == 1000 and S_IMODE(state.stat().st_mode) == 0o700
assert S_IMODE(Path.home().stat().st_mode) == 0o755
assert sys.version_info[:2] == (3, 12) and sysconfig.get_config_var("MULTIARCH").endswith("-linux-musl")
assert any("musllinux" in tag for tag in distribution("pydantic-core").read_text("WHEEL").splitlines())
assert Path("/etc/alpine-release").is_file()
assert Path("/app/licenses/GPL-3.0-only.txt").is_file()
assert "/ld-musl-" in subprocess.check_output(["ldd", sys.executable], text=True)
for package in ("gcompat", "libc6-compat", "glibc"):
    assert subprocess.run(["apk", "info", "-e", package], capture_output=True).returncode == 1, package
for module in ("worker", "executor", "sdk_worker", "windows_runtime", "windows_controller", "windows_worker"):
    assert find_spec(f"export_server.{module}") is None, module
assert not Path("/opt/360-export-server/sdk").exists()

if sys.argv[1]:
    from pydantic_core import _pydantic_core

    machine = {"linux/amd64": 62, "linux/arm64": 183}[sys.argv[1]]
    for binary in (sys.executable, "/usr/bin/ffmpeg", "/usr/bin/ffprobe", "/usr/bin/perl", _pydantic_core.__file__):
        with Path(binary).open("rb") as stream:
            header = stream.read(20)
        assert header.startswith(b"\x7fELF\x02\x01"), binary
        assert int.from_bytes(header[18:20], "little") == machine, binary
    print(f"{sys.argv[1]} ELF binaries verified")
subprocess.run(["exiftool", "-ver"], check=True)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="check the SDK-included image")
    parser.add_argument("--no-gpu", action="store_true", help="check the full bundle without GPU passthrough")
    parser.add_argument("--image", help="override the local image tag")
    parser.add_argument("--platform", choices=("linux/amd64", "linux/arm64"),
                        help="select the Compose platform and check the slim image's native binaries")
    parser.add_argument("--fixture", type=Path, help="copy an authorized INSV or INSP into the isolated run")
    options = parser.parse_args()
    fixture = options.fixture.resolve(strict=True) if options.fixture else None
    if options.no_gpu and (not options.full or fixture):
        parser.error("--no-gpu requires --full and synthetic media")
    if fixture and (not options.full or fixture.suffix.lower() not in {".insv", ".insp"}):
        parser.error("--fixture requires --full and an INSV or INSP path")
    if not Path("/var/run/docker.sock").is_socket():
        raise SystemExit("Local Docker socket is required")
    project = f"export360-fixture-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix=project) as directory:
        root = Path(directory)
        input_dir, destination = root / "input", root / "destination"
        for path in (input_dir, destination / "library", destination / "staging"):
            path.mkdir(parents=True)
        if os.getuid() != 1000:
            # The disposable bind mounts also need to work on hosts such as Actions runners with UID 1001.
            for path in (destination / "library", destination / "staging"):
                path.chmod(0o777)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        source = input_dir / ("fixture" + fixture.suffix.lower() if fixture else "fixture.mp4")
        output = destination / "library" / ("fixture.jpg" if source.suffix == ".insp" else "fixture.mp4")
        if fixture:
            shutil.copyfile(fixture, source)
        else:
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=30",
                            "-t", "1", "-threads", "1", "-c:v", "libx264", str(source)], check=True)
        root.chmod(0o755)
        env = {
            **{key: value for key, value in os.environ.items() if not key.startswith("EXPORT360_")},
            "EXPORT360_PORT": str(port),
            "EXPORT360_IMAGE": options.image or ("360-export-server:full" if options.full else "360-export-server:controller"),
            "EXPORT360_INPUT_DIR": str(input_dir),
            "EXPORT360_LIBRARY_PARENT": str(destination),
            "EXPORT360_ADMIN_PASSWORD": "compose-fixture-password",
        }
        if options.platform:
            env["DOCKER_DEFAULT_PLATFORM"] = options.platform
        compose_files = ["-f", "compose.yaml", "-f", "deploy/compose.gpu.yaml"] if options.full and not options.no_gpu else []

        def compose(*args):
            subprocess.run(
                ["docker", "--host", "unix:///var/run/docker.sock", "compose", "--env-file", os.devnull,
                 "-p", project, *compose_files, *args], env=env, check=True,
            )

        def login(client):
            client.post("/api/login", json={"password": "compose-fixture-password"}, headers=HEADERS).raise_for_status()

        def run_job(client, source_id, target, **fields):
            queued = client.post("/api/jobs", json={"ids": [source_id], "target": target, **fields},
                                 headers=HEADERS).raise_for_status().json()
            assert len(queued["jobs"]) == 1, queued
            job_id = queued["jobs"][0]
            job = wait_for(lambda: next(job for job in client.get("/api/jobs").json()["items"] if job["id"] == job_id),
                           lambda item: item["state"] in {"done", "review"}, timeout=240)
            assert job["state"] == "done", job
            assert job["worker"] == target
            return job

        try:
            compose("config", "--quiet")
            compose("up", "--detach", "--pull", "never", "--wait", "--wait-timeout", "60")
            url = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=url, trust_env=False) as client, ExitStack() as stack:
                login(client)
                configured = client.get("/api/settings").json()
                assert not configured["configured"]
                assert all(configured["paths"][key] == "available" for key in ("input", "output", "staging")), configured["paths"]
                page = client.get("/").raise_for_status()
                script = re.search(r'<script[^>]+src="(/assets/[^"]+)"', page.text)
                assert script and client.get(script[1]).raise_for_status().content
                config = configured["values"]
                assert config["local_worker"] == options.full
                config["stable_seconds"] = 0
                config["profile"]["full_decode"] = True
                client.put("/api/settings", json=config, headers=HEADERS).raise_for_status()
                if options.full:
                    target = "local"
                    wait_for(
                        lambda: client.get("/api/workers").json(),
                        lambda rows: any(worker["id"] == target and worker["online"]
                                         and worker["capabilities"]["sdk"] == "3.2.0"
                                         and worker["capabilities"]["flowstate"] for worker in rows),
                        timeout=40,
                    )
                else:
                    compose("exec", "-T", "server", "/opt/venv/bin/python", "-c", SLIM_CHECK,
                            options.platform or "")
                    media_checks = Path(__file__).with_name("media_checks.py").read_text(encoding="utf-8")
                    compose("exec", "-T", "server", "/opt/venv/bin/python", "-c", media_checks)
                    assert not client.get("/api/workers").json()
                    enrollment = client.post("/api/workers", json={"name": "Fixture worker"},
                                             headers=HEADERS).raise_for_status().json()
                    target = enrollment["id"]
                    stack.enter_context(process(
                        ["worker", "--controller", url, "--id", target, "--scratch", str(root / "worker")],
                        {**env, "EXPORT360_WORKER_TOKEN": enrollment["token"]},
                    ))
                rows = wait_for(lambda: client.get("/api/sources").json()["items"],
                                lambda rows: bool(rows and rows[0]["ready"]))
                source_id = rows[0]["id"]
                if fixture:
                    run_job(client, source_id, target, action="probe")
                    run_job(client, source_id, target)
                    assert output.stat().st_size
                else:
                    job = run_job(client, source_id, target, confirm_flat=True)
                    assert job["media"] == {
                        "width": 128, "height": 72, "fps": "30", "seconds": 1.0,
                        "codec": "h264", "projection": "flat",
                    }, job
                    assert source.read_bytes() == output.read_bytes()
                before = output.stat().st_ino
                client.post("/api/shutdown", headers=HEADERS).raise_for_status()

                def stopped():
                    try:
                        return client.get("/health").status_code != 200
                    except httpx.TransportError:
                        return True

                wait_for(stopped, bool)
            compose("down")
            compose("up", "--detach", "--pull", "never", "--wait", "--wait-timeout", "60")
            with httpx.Client(base_url=url, trust_env=False) as client:
                login(client)
                assert client.get("/api/settings").json()["configured"]
                assert len(client.get("/api/jobs").json()["items"]) == (2 if fixture else 1)
                assert output.stat().st_ino == before
                assert list((destination / "library").iterdir()) == [output]
            print("Compose validation, publication and durable restart verified")
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
