"""Entry point for the portable Windows download."""

import argparse
import base64
import ctypes
import getpass
import json
import os
import re
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

from filelock import FileLock, Timeout

from export_server.__main__ import configure_logging
from export_server.media import media_tools
from export_server.sdk_worker import helper_version
from export_server.worker import run_worker, worker_endpoint


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data: bytes, *, protect: bool) -> bytes:
    """Use Windows' current-user data protection without displaying UI."""
    if sys.platform != "win32":
        raise OSError("Windows data protection is unavailable")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    operation.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    original, result = DataBlob(len(data), buffer), DataBlob()
    if not operation(ctypes.byref(original), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel32.LocalFree(result.data)


def configure(path: Path) -> None:
    print("Create a worker in the controller's Workers page and enter its enrollment details.")
    controller = input("Controller URL: ").strip()
    worker_id = input("Worker ID: ").strip()
    worker_endpoint(controller, worker_id)
    token = getpass.getpass("Worker token: ").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{48}", token):
        raise ValueError("Paste the worker token from the controller.")
    protected = base64.b64encode(dpapi(token.encode(), protect=True)).decode()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            json.dump({"controller": controller, "worker_id": worker_id, "protected_token": protected}, handle)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="360-export-server Windows worker")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--configure", action="store_true", help="replace saved enrollment")
    mode.add_argument("--diagnostics", action="store_true", help="check the bundled tools and SDK")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("The portable worker requires native Windows x64")
    root = Path(sys.executable).resolve().parent.parent
    helper = root / "sdk" / "stitch-sdk-bridge.exe"
    os.environ["EXPORT360_SDK_HELPER"] = str(helper)
    os.environ["EXPORT360_SDK_MODELS"] = str(helper.parent / "models")
    os.environ["EXPORT360_MEDIA_BIN"] = str(root / "tools")
    version = helper_version(helper)
    tools = media_tools()
    if args.diagnostics:
        print(json.dumps({**tools, "sdk": version, "models": (helper.parent / "models").is_dir()}))
        return 0 if all(tools.values()) and version and (helper.parent / "models").is_dir() else 1
    try:
        if not version or not (helper.parent / "models").is_dir() or not all(tools.values()):
            raise ValueError("Could not load the packaged SDK or media tools. Extract the complete ZIP.")
        home = Path(os.environ["LOCALAPPDATA"]) / "360-export-server"
        home.mkdir(parents=True, exist_ok=True)
        config = home / "worker.json"
        with FileLock(home / "worker.lock", timeout=0):
            if args.configure or not config.is_file():
                configure(config)
            saved = json.loads(config.read_text(encoding="utf-8"))
            token = dpapi(base64.b64decode(saved["protected_token"], validate=True), protect=False).decode()
            mappings = home / "mappings.json"
            configure_logging()
            print("360-export-server worker started. Press Ctrl+C to finish the current job and stop.", flush=True)
            run_worker(saved["controller"], saved["worker_id"], token, home / "scratch",
                       mappings if mappings.is_file() else None)
    except Timeout:
        print("A worker is already running. Stop it before opening another worker.", file=sys.stderr)
        if sys.stdin.isatty():
            input("Press Enter to close.")
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Worker failed: {exc}", file=sys.stderr)
        if sys.stdin.isatty():
            input("Press Enter to close. Use Configure worker to change enrollment.")
        return 1
    except (KeyboardInterrupt, EOFError):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
