from conftest import put_clip, wait_for
from fastapi.testclient import TestClient

from export_server.app import create_app

HEADERS = {"X-Export360-Request": "1"}


def sign_in(client, state):
    password = (state / "admin-password").read_text().strip()
    response = client.post("/api/login", json={"password": password}, headers=HEADERS)
    assert response.status_code == 200


def setup(client, paths, **extra):
    settings = {
        "input_path": str(paths["input"]), "output_path": str(paths["output"]),
        "staging_path": str(paths["stage"]), "stable_seconds": 0, **extra,
    }
    assert client.put("/api/settings", json=settings, headers=HEADERS).status_code == 200
    wait_for(lambda: client.post("/api/scan", headers=HEADERS).json(), lambda data: data.get("healthy"))


def test_local_import_and_restart(paths, clip):
    source = put_clip(clip, paths["input"], "day one/camera/clip_001.MP4")
    put_clip(clip, paths["input"], "day two/clip_001.MP4")
    (paths["input"] / "orphan.LRV").write_bytes(b"preview")
    (paths["input"] / "partial.insv").touch()
    with TestClient(create_app(paths["state"])) as client:
        assert client.get("/api/settings").status_code == 401
        sign_in(client, paths["state"])
        assert not client.get("/api/settings").json()["configured"]
        assert client.post("/api/scan").status_code == 403
        setup(client, paths)
        catalog = client.get("/api/sources").json()["items"]
        assert len(catalog) == 4
        assert {item["classification"] for item in catalog} == {"flat_candidate", "companion", "review"}
        first, second = [item["id"] for item in catalog if item["classification"] == "flat_candidate"]
        assert client.get("/api/jobs").json()["items"] == []
        assert client.post("/api/disposition", json={"ids": [second], "value": "skipped"}, headers=HEADERS).json() == {
            "changed": 1,
        }
        queued = client.post("/api/jobs", json={"ids": [first], "confirm_flat": True}, headers=HEADERS).json()
        assert queued["jobs"] and not queued["rejected"]
        jobs = wait_for(lambda: client.get("/api/jobs").json(),
                        lambda data: data["items"][0]["state"] in {"done", "review"})
        assert jobs["items"][0]["state"] == "done", jobs
        final = paths["output"] / "day one/camera/clip_001.mp4"
        assert final.read_bytes() == source.read_bytes()
        assert client.post("/api/scan", headers=HEADERS).json()["healthy"]
        assert client.post("/api/jobs", json={"ids": [first], "confirm_flat": True}, headers=HEADERS).json()["rejected"]
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        assert len(client.get("/api/jobs").json()["items"]) == 1
        assert len(list(paths["output"].rglob("*.mp4"))) == 1
        states = {item["disposition"] for item in client.get("/api/sources").json()["items"]}
        assert {"published", "skipped"} <= states


def test_corrupt_and_collision(paths, clip):
    put_clip(clip, paths["input"], "occupied.MP4")
    (paths["output"] / "OCCUPIED.mp4").write_bytes(b"manual")
    (paths["input"] / "broken.mp4").write_bytes(b"broken")
    with TestClient(create_app(paths["state"])) as client:
        sign_in(client, paths["state"])
        setup(client, paths)
        entries = client.get("/api/sources").json()["items"]
        ids = [row["id"] for row in entries]
        assert not client.post("/api/jobs", json={"ids": ids}, headers=HEADERS).json()["jobs"]
        result = client.post("/api/jobs", json={"ids": ids, "confirm_flat": True}, headers=HEADERS).json()
        assert len(result["jobs"]) == len(result["rejected"]) == 1
        wait_for(lambda: client.get("/api/jobs").json(), lambda data: data["items"][0]["state"] == "review")
        assert list(paths["output"].iterdir()) == [paths["output"] / "OCCUPIED.mp4"]
