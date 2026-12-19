import json
import os
import socket
from threading import Event

import httpx
import pytest
from conftest import process, put_clip, wait_for
from test_import import HEADERS, setup, sign_in

from export_server.worker import Remote


@pytest.mark.parametrize(("local", "input_shared", "output_shared"), [(True, True, True), (False, False, False),
                                                                       (True, True, False)])
def test_separate_worker_process(paths, clip, local, input_shared, output_shared):
    put_clip(clip, paths["input"], "remote/clip.MP4")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "EXPORT360_STATE": str(paths["state"])}
    env.pop("EXPORT360_SDK_HELPER", None)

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
                      "--scratch", str(paths["state"] / "worker")], {**env, "EXPORT360_WORKER_TOKEN": workers["token"]}):
            history = wait_for(lambda: client.get("/api/jobs").json(),
                               lambda data: data["items"][0]["state"] in {"done", "review"})
            assert history["items"][0]["state"] == "done", history
            assert history["items"][0]["worker_name"] == "Desktop"
            assert history["items"][0]["id"] == job_id
            assert (paths["output"] / "remote/clip.mp4").read_bytes() == clip.read_bytes()
        from export_server.db import Database
        with Database(paths["state"] / "catalog.sqlite").connect() as conn:
            route = json.loads(conn.execute("SELECT route FROM attempts").fetchone()[0])
        assert route == {"source": "shared" if input_shared else "transfer",
                         "result": "shared" if output_shared else "transfer"}


def test_controller_without_local_worker_rejects_local_pinning(paths, clip, monkeypatch):
    from fastapi.testclient import TestClient

    from export_server.app import create_app

    monkeypatch.setenv("EXPORT360_LOCAL_WORKER", "false")
    put_clip(clip, paths["input"], "remote/clip.mp4")
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths)
        assert not client.get("/api/workers").json()
        assert client.get("/api/settings").json()["values"]["default_worker"] == "any"
        source = client.get("/api/sources").json()["items"][0]
        body = {"ids": [source["id"]], "target": "local", "confirm_flat": True}
        response = client.post("/api/jobs", headers=HEADERS, json=body)
        assert response.status_code == 409
        job, = client.post("/api/jobs", headers=HEADERS, json={**body, "target": "any"}).json()["jobs"]
        response = client.post("/api/jobs/control", headers=HEADERS,
                               json={"ids": [job], "target": "local", "action": "retarget"})
        assert response.status_code == 409


def test_empty_claim_allows_worker_to_wait_for_drain(paths, monkeypatch):
    worker = Remote("http://127.0.0.1:8000", "a" * 32, "test token", {}, paths["state"], Event(), 1024)
    drain = Event()
    waited = []
    responses = iter([httpx.Response(200, content=b"null")])

    def wait(timeout):
        waited.append(timeout)
        drain.set()
        return True

    monkeypatch.setattr(drain, "wait", wait)
    monkeypatch.setattr(worker, "request", lambda *args, **kwargs: next(responses))
    worker.run(drain)
    assert waited == [0.5]
