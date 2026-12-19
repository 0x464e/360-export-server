import base64
import json
import sys

import pytest

from export_server.windows_worker import configure, dpapi


@pytest.mark.skipif(sys.platform != "win32", reason="Uses Windows current-user data protection")
def test_enrollment_saves_only_a_protected_token(tmp_path, monkeypatch):
    config = tmp_path / "360-export-server" / "worker.json"
    token = "test" * 12
    fields = iter(("https://example.test", "a" * 32))
    monkeypatch.setattr("builtins.input", lambda _: next(fields))
    monkeypatch.setattr("getpass.getpass", lambda _: token)
    configure(config)
    contents = config.read_text()
    assert token not in contents
    enrollment = json.loads(contents)
    assert enrollment["controller"] == "https://example.test"
    assert enrollment["worker_id"] == "a" * 32
    assert dpapi(base64.b64decode(enrollment["protected_token"]), protect=False).decode() == token
