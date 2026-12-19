"""Entry point for the portable Windows controller and local worker."""

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path
from threading import Thread

from export_server.__main__ import configure_logging, run_controller
from export_server.media import media_tools
from export_server.windows_runtime import configure_runtime, runtime_diagnostics


def main() -> int:
    parser = argparse.ArgumentParser(prog="360-export-server")
    parser.add_argument("--port", type=int, default=8000, help="local HTTP port")
    parser.add_argument("--no-browser", action="store_true", help="keep the browser closed at startup")
    parser.add_argument("--diagnostics", action="store_true", help="check the bundled application and tools")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The portable application requires native Windows x64")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    root = configure_runtime()
    web = root / "app" / "web"
    os.environ["EXPORT360_WEB"] = str(web)
    app_files = {"web": (web / "index.html").is_file(),
                 "migrations": (root / "app" / "export_server" / "migrations" / "001_catalog.sql").is_file()}
    if args.diagnostics:
        report = {**runtime_diagnostics(root), **app_files}
        print(json.dumps(report))
        return 0 if all(report.values()) else 1
    if not all(app_files.values()) or not all(media_tools().values()):
        print("The bundled UI, database migrations, or media tools are missing. Extract the complete ZIP.",
              file=sys.stderr)
        return 1

    state = Path(os.environ["LOCALAPPDATA"]) / "360-export-server" / "controller"
    url = f"http://127.0.0.1:{args.port}"

    def started():
        print(f"360-export-server is ready at {url}", flush=True)
        if os.environ.get("EXPORT360_ADMIN_PASSWORD"):
            print("Sign in with the configured administrator password.", flush=True)
        elif sys.stdout.isatty():
            print(f"Administrator password: {(state / 'admin-password').read_text().strip()}", flush=True)
        else:
            print(f"Administrator password file: {state / 'admin-password'}", flush=True)
        print("To stop the app, use Finish and stop server in History.", flush=True)
        if not args.no_browser:
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    configure_logging()
    try:
        return 0 if run_controller("127.0.0.1", args.port, state=state, on_started=started) else 1
    except OSError as exc:
        print(f"Could not start 360-export-server: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
