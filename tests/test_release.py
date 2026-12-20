import importlib
from pathlib import Path

import pytest


@pytest.fixture
def artifacts(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "deploy/release"))
    return importlib.import_module("artifacts")


def test_version_tags_cannot_replace_different_registry_content(artifacts, monkeypatch):
    monkeypatch.setattr(artifacts, "registry_manifest", lambda _: ("sha256:old", {}))
    monkeypatch.setattr(artifacts, "run", lambda *args: pytest.fail(f"Unexpected command: {args}"))
    with pytest.raises(ValueError, match="different content"):
        artifacts.promote_tag("0.1.0", ["sha256:new"])


def test_controller_index_requires_correct_platform_mapping(artifacts, monkeypatch):
    children = [
        {"digest": "sha256:arm", "platform": {"os": "linux", "architecture": "amd64"}},
        {"digest": "sha256:amd", "platform": {"os": "linux", "architecture": "arm64"}},
    ]
    monkeypatch.setattr(artifacts, "registry_manifest", lambda _: ("sha256:index", {"manifests": children}))
    with pytest.raises(ValueError, match="different content"):
        artifacts.promote_tag("0.1.0-controller", ["sha256:amd", "sha256:arm"])
    children.reverse()
    children[0]["platform"]["architecture"] = "amd64"
    children[1]["platform"]["architecture"] = "arm64"
    assert artifacts.promote_tag("0.1.0-controller", ["sha256:amd", "sha256:arm"]) == "sha256:index"


def test_release_compose_zip_has_stable_bytes(artifacts, tmp_path):
    path = artifacts.write_compose(tmp_path, "0.1.0")
    original = path.read_bytes()
    assert artifacts.write_compose(tmp_path, "0.1.0").read_bytes() == original
