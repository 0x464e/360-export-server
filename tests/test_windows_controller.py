import sys
from threading import Event

import pytest

from export_server import windows_controller

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Native Windows launcher")


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    root = tmp_path / "extracted ZIP"
    web = root / "app" / "web"
    web.mkdir(parents=True)
    (web / "index.html").touch()
    migrations = root / "app" / "export_server" / "migrations"
    migrations.mkdir(parents=True)
    (migrations / "001_catalog.sql").touch()
    monkeypatch.setattr(windows_controller, "configure_runtime", lambda: root)
    monkeypatch.setattr(windows_controller, "media_tools", lambda: {"ffprobe": True})
    return root


def test_standalone_uses_local_port_and_profile_outside_bundle(bundle, tmp_path, monkeypatch, capsys):
    home = tmp_path / "profile"
    monkeypatch.setenv("LOCALAPPDATA", str(home))
    monkeypatch.delenv("EXPORT360_ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(sys, "argv", ["standalone", "--port", "8020"])
    browser_started = Event()
    urls = []

    def open_browser(url):
        urls.append(url)
        browser_started.set()

    def serve(host, port, *, state, on_started):
        assert host == "127.0.0.1" and port == 8020
        assert state == home / "360-export-server" / "controller"
        assert not browser_started.is_set()
        on_started()
        return True

    monkeypatch.setattr(windows_controller.webbrowser, "open", open_browser)
    monkeypatch.setattr(windows_controller, "run_controller", serve)
    assert windows_controller.main() == 0
    assert browser_started.wait(3)
    assert urls == ["http://127.0.0.1:8020"]
    assert str(home / "360-export-server" / "controller" / "admin-password") in capsys.readouterr().out


def test_incomplete_standalone_package_does_not_start(bundle, monkeypatch):
    (bundle / "app" / "web" / "index.html").unlink()
    monkeypatch.setattr(sys, "argv", ["standalone", "--no-browser"])

    def serve(*args, **kwargs):
        pytest.fail("The controller attempted to start with a missing web UI")

    monkeypatch.setattr(windows_controller, "run_controller", serve)
    assert windows_controller.main() == 1
