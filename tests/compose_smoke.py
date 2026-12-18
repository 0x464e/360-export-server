"""Opt-in Compose check on the local Docker socket using an isolated project and fixtures."""
import argparse
import os
import socket
import subprocess
import tempfile
import uuid
from pathlib import Path

import httpx
from conftest import wait_for

HEADERS = {"X-Stitch-Request": "1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-runtime", type=Path, help="also check a private GPU runtime bundle on a Linux GPU host")
    options = parser.parse_args()
    sdk = options.sdk_runtime.resolve(strict=True) if options.sdk_runtime else None
    if sdk and not (sdk / "stitch-sdk-bridge").is_file():
        parser.error("--sdk-runtime must contain stitch-sdk-bridge")
    if not Path("/var/run/docker.sock").is_socket():
        raise SystemExit("Local Docker socket is required")
    project = f"stitch-fixture-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix=project) as directory:
        root = Path(directory)
        input_dir, destination = root / "input", root / "destination"
        for path in (input_dir, destination / "library", destination / "staging"):
            path.mkdir(parents=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        source = input_dir / "from-camera.MP4"
        output = destination / "library/from-camera.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=30",
                        "-t", "1", "-threads", "1", "-c:v", "mpeg4", str(source)], check=True)
        root.chmod(0o755)
        env = {
            **os.environ,
            "STITCH_PORT": str(port),
            "STITCH_VENDOR_DIR": str(sdk) if sdk else "",
            "STITCH_GPU_MIN_FREE_MIB": "",
            "STITCH_GPU_ID": "",
            "STITCH_INPUT_DIR": str(input_dir),
            "STITCH_LIBRARY_PARENT": str(destination),
            "STITCH_ADMIN_PASSWORD": "compose-fixture-password",
            "STITCH_LOCAL_WORKER": "true",
            "STITCH_DEFAULT_WORKER": "local",
            "STITCH_SECURE_COOKIE": "false",
            "STITCH_SHARED_STAGING_PATH": "",
            "STITCH_IMMICH_URL": "",
            "STITCH_IMMICH_KEY": "",
            "STITCH_IMMICH_LIBRARY": "",
            "STITCH_NOTIFICATION_URL": "",
            "STITCH_NOTIFICATION_TOKEN": "",
        }

        compose_files = ["-f", "compose.yaml", "-f", "deploy/compose.gpu.yaml"] if sdk else []

        def compose(*args):
            subprocess.run(
                ["docker", "--host", "unix:///var/run/docker.sock", "compose", "-p", project, *compose_files, *args],
                env=env, check=True,
            )

        def login(client):
            result = client.post("/api/login", json={"password": "compose-fixture-password"}, headers=HEADERS)
            result.raise_for_status()

        try:
            compose("config", "--quiet")
            compose("up", "--detach", "--build", "--wait", "--wait-timeout", "60")
            url = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=url, trust_env=False) as client:
                login(client)
                configured = client.get("/api/settings").json()
                assert not configured["configured"]
                assert all(configured["paths"][key] == "available" for key in ("input", "output", "staging")), configured["paths"]
                assert client.get("/").status_code == 200
                if sdk:
                    wait_for(
                        lambda: client.get("/api/workers").json(),
                        lambda rows: any(worker["id"] == "local" and worker["online"]
                                         and worker["capabilities"]["sdk"] == "3.2.0" for worker in rows),
                    )
                    print("GPU Compose worker negotiated Media SDK 3.2.0")
                config = configured["values"]
                config["stable_seconds"] = 0
                client.put("/api/settings", json=config, headers=HEADERS).raise_for_status()
                wait_for(lambda: client.get("/api/sources").json()["items"],
                         lambda rows: bool(rows and rows[0]["ready"]))
                row = client.get("/api/sources").json()["items"][0]
                queued = client.post("/api/jobs", json={"ids": [row["id"]], "confirm_flat": True},
                                     headers=HEADERS).json()
                assert queued["jobs"], queued
                job = wait_for(lambda: client.get("/api/jobs").json()["items"][0],
                               lambda item: item["state"] in {"done", "review"})
                assert job["state"] == "done", job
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
            compose("up", "--detach", "--wait", "--wait-timeout", "60")
            with httpx.Client(base_url=url, trust_env=False) as client:
                login(client)
                assert client.get("/api/settings").json()["configured"]
                client.post("/api/scan", headers=HEADERS).raise_for_status()
                assert len(client.get("/api/jobs").json()["items"]) == 1
                assert output.stat().st_ino == before
                assert list((destination / "library").iterdir()) == [output]
            print("Compose flat import and durable restart verified")
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
