import argparse
import json
import logging
import os
import shutil
import signal
from pathlib import Path
from threading import Event

import uvicorn

from stitch_server.worker import Remote


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m stitch_server")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("controller")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    worker = commands.add_parser("worker")
    worker.add_argument("--controller", required=True)
    worker.add_argument("--id", required=True)
    worker.add_argument("--scratch", type=Path, default=Path("scratch"))
    worker.add_argument("--mappings", type=Path)
    worker.add_argument("--max-bytes", type=int, default=256 * 1024**3)
    commands.add_parser("diagnostics")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if args.command == "controller":
        uvicorn.run("stitch_server.app:create_app", factory=True, host=args.host, port=args.port,
                    access_log=False, timeout_graceful_shutdown=12,
                    proxy_headers=False, limit_concurrency=100)
    elif args.command == "worker":
        token = os.environ.get("STITCH_WORKER_TOKEN")
        if not token:
            parser.error("Set STITCH_WORKER_TOKEN before starting a worker")
        roots = json.loads(args.mappings.read_text(encoding="utf-8-sig")) if args.mappings else {}
        if not isinstance(roots, dict) or not all(isinstance(value, str) for value in roots.values()):
            parser.error("Mappings must be a JSON object of storage IDs and paths")
        args.scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        stop, drain = Event(), Event()

        def shutdown(_signum, _frame):
            if drain.is_set():
                stop.set()
            drain.set()

        signal.signal(signal.SIGINT, shutdown)
        signal.signal(signal.SIGTERM, shutdown)
        Remote(args.controller, args.id, token, roots, args.scratch, stop, args.max_bytes).run(drain)
    else:
        print(json.dumps({program: bool(shutil.which(program)) for program in ("ffmpeg", "ffprobe", "exiftool")}))


if __name__ == "__main__":
    main()
