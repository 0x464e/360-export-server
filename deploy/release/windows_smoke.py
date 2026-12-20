"""Validate the actual release ZIP using the embedded Python and a clean Windows PATH."""

import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from artifacts import write_json
from sdk_inputs import LIMIT


def smoke(zip_path: Path, kind: str, version: str, revision: str) -> None:
    if sys.platform != "win32" or not 0 < zip_path.stat().st_size < LIMIT:
        raise ValueError("Expected a Windows release ZIP under 2 GiB and native Windows")
    standalone = kind == "server"
    with TemporaryDirectory(prefix="360 export package ") as directory:
        root = Path(directory)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(root)
            installed = {f.filename: {"bytes": f.file_size, "crc32": f"{f.CRC:08x}"}
                         for f in archive.infolist()}
        package = root / f"360-export-{kind}"
        exe = package / "python" / "python.exe"
        info = json.loads((package / "BUILD-INFO.json").read_text(encoding="utf-8"))
        assert info == {"version": version, "revision": revision}, info
        env = {k: v for k, v in os.environ.items() if not k.startswith(("EXPORT360_", "PYTHON"))}
        system = Path(os.environ["SystemRoot"])
        env.update(PATH=f"{system / 'System32'};{system}", LOCALAPPDATA=str(root / "profile"))
        module = "export_server.windows_controller" if standalone else "export_server.windows_worker"
        command = [str(exe), "-m", module]
        output = subprocess.check_output(command + ["--diagnostics"], cwd=root, env=env, text=True, timeout=60)
        diagnostics = json.loads(output.splitlines()[-1])
        assert diagnostics["sdk"] == "3.2.0" and diagnostics["models"], diagnostics
        inventory = {"zip_entries": installed, **info, "diagnostics": diagnostics, "tools": {}}
        inventory["python"] = json.loads(subprocess.check_output([str(exe), "-c",
            "import json,sys; from importlib.metadata import distributions; "
            "print(json.dumps({'version':sys.version,'packages':sorted((d.metadata['Name'],d.version) "
            "for d in distributions())}))"], cwd=root, env=env, text=True, timeout=30))
        inventory["tool_inputs"] = json.loads((package / "tool-notices/windows-tools.json").read_text(encoding="utf-8"))
        for program, flag in [("ffmpeg", "-buildconf"), ("ffprobe", "-version"), ("exiftool", "-ver")]:
            details = subprocess.check_output([str(package / "tools" / f"{program}.exe"), flag],
                                              cwd=root, env=env, text=True, stderr=subprocess.STDOUT, timeout=30)
            assert "--enable-nonfree" not in details
            inventory["tools"][program] = details.strip()
            print(details.strip() if program == "ffmpeg" else details.splitlines()[0])
        if standalone:
            controller(command, root, env, package)
        write_json(zip_path.parent / f"inventory-windows-{kind}.json", inventory)


def controller(command, root, env, package):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    password = "isolated-package-smoke"
    env = {**env, "EXPORT360_ADMIN_PASSWORD": password}
    with subprocess.Popen(command + ["--no-browser", "--port", str(port)], cwd=root, env=env) as process:
        try:
            page = None
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError("The packaged controller exited during startup")
                try:
                    with urllib.request.urlopen(url + "/ready", timeout=1):
                        pass
                    with urllib.request.urlopen(url, timeout=1) as response:
                        page = response.read().decode()
                    break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.25)
            script = re.search(r'<script[^>]+src="(/assets/[^"]+)"', page or "")
            assert script, "Packaged UI did not become ready"
            with urllib.request.urlopen(url + script[1], timeout=5) as response:
                assert response.read()
            db = root / "profile/360-export-server/controller/catalog.sqlite"
            migrations = package / "app/export_server/migrations"
            expected = max(int(path.name.split("_")[0]) for path in migrations.glob("*.sql"))
            with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
                assert conn.execute("PRAGMA user_version").fetchone()[0] == expected
            client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
            headers = {"Content-Type": "application/json", "X-Export360-Request": "1"}
            with client.open(urllib.request.Request(url + "/api/login", json.dumps({"password": password}).encode(),
                                                    headers), timeout=5):
                pass
            with client.open(urllib.request.Request(url + "/api/shutdown", b"{}", headers), timeout=5):
                pass
            assert process.wait(timeout=20) == 0
        finally:
            if process.poll() is None:
                # Terminate any SDK helper still attached to this disposable controller.
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False)
                process.wait(timeout=15)


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), *sys.argv[2:])
