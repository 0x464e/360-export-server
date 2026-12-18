import json
import os
import socket
import subprocess
import sys
from contextlib import contextmanager

import httpx
import pytest
from conftest import put_clip, wait_for
from test_import import HEADERS, setup, sign_in


@contextmanager
def process(args, env):
    proc = subprocess.Popen([sys.executable, "-m", "stitch_server", *args], env=env)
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


@pytest.mark.parametrize(("local", "input_shared", "output_shared"), [(True, True, True), (False, False, False),
                                                                       (True, True, False)])
def test_separate_worker_process(paths, clip, local, input_shared, output_shared):
    put_clip(clip, paths["input"], "remote/clip.MP4")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "STITCH_STATE": str(paths["state"])}
    env.pop("STITCH_SDK_HELPER", None)

    def alive(client):
        try:
            return client.get("/health").status_code == 200
        except httpx.TransportError:
            return False

    with process(["controller", "--port", str(port)], env), httpx.Client(base_url=url) as client:
        wait_for(lambda: alive(client), bool)
        sign_in(client, paths["state"])
        setup(client, paths, local_worker=local, shared_staging_path=str(paths["shared"]) if output_shared else "",
              transfer="shared-only" if output_shared else "auto" if input_shared else "transfer-only")
        workers = client.post("/api/workers", json={"name": "Desktop"}, headers=HEADERS).json()
        source = client.get("/api/sources").json()["items"][0]
        queued = client.post("/api/jobs", headers=HEADERS, json={
            "ids": [source["id"]], "target": workers["id"], "confirm_flat": True,
        }).json()
        job_id = queued["jobs"][0]
        assert client.get("/api/jobs").json()["items"][0]["state"] == "queued"
        if local:
            wait_for(lambda: client.get("/api/workers").json(), lambda data: any(w["id"] == "local" for w in data))
        mappings = paths["state"] / "mappings.json"
        mappings.write_text(json.dumps({
            **({"recordings": str(paths["input"])} if input_shared else {}),
            **({"staging": str(paths["shared"])} if output_shared else {}),
        }))
        with process(["worker", "--controller", url, "--id", workers["id"], "--mappings", str(mappings),
                      "--scratch", str(paths["state"] / "worker")], {**env, "STITCH_WORKER_TOKEN": workers["token"]}):
            history = wait_for(lambda: client.get("/api/jobs").json(),
                               lambda data: data["items"][0]["state"] in {"done", "review"})
            assert history["items"][0]["state"] == "done", history
            assert history["items"][0]["worker_name"] == "Desktop"
            assert history["items"][0]["id"] == job_id
            assert (paths["output"] / "remote/clip.mp4").read_bytes() == clip.read_bytes()
        from stitch_server.db import Database
        with Database(paths["state"] / "catalog.sqlite").connect() as conn:
            route = json.loads(conn.execute("SELECT route FROM attempts").fetchone()[0])
        assert route == {"source": "shared" if input_shared else "transfer",
                         "result": "shared" if output_shared else "transfer"}
