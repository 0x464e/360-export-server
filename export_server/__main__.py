import argparse
import json
import logging
import os
from collections.abc import Callable
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from export_server.config import WORKER_AVAILABLE
from export_server.media import media_tools


class JsonEvents(logging.Formatter):
    def format(self, record):
        return json.dumps({"time": self.formatTime(record), "level": record.levelname,
                           "logger": record.name, "event": record.getMessage()})


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonEvents())
    logging.basicConfig(level=logging.INFO, handlers=[handler])


class ControllerServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, on_started: Callable[[], None] | None = None):
        super().__init__(config)
        self.on_started = on_started

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started and self.on_started:
            self.on_started()

    def controller(self):
        app = self.config.app
        return getattr(app.state, "controller", None) if isinstance(app, FastAPI) else None

    async def on_tick(self, counter: int) -> bool:
        controller = self.controller()
        if controller and controller.shutdown_ready.is_set():
            self.should_exit = True
        return await super().on_tick(counter)

    def handle_exit(self, sig, frame):
        controller = self.controller()
        if controller:
            controller.draining.set()
        super().handle_exit(sig, frame)


def run_controller(host: str, port: int, *, state: Path | None = None,
                   on_started: Callable[[], None] | None = None) -> bool:
    from export_server.app import create_app

    config = uvicorn.Config(create_app(state), host=host, port=port, access_log=False,
                            timeout_graceful_shutdown=12, proxy_headers=False, limit_concurrency=100)
    server = ControllerServer(config, on_started)
    server.run()
    return server.started


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m export_server")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("controller")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    if WORKER_AVAILABLE:
        from export_server.worker import DEFAULT_MAX_BYTES

        worker = commands.add_parser("worker")
        worker.add_argument("--controller", required=True)
        worker.add_argument("--id", required=True)
        worker.add_argument("--scratch", type=Path, default=Path(os.environ.get("EXPORT360_WORKER_SCRATCH", "scratch")))
        worker.add_argument("--mappings", type=Path)
        worker.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    commands.add_parser("diagnostics")
    args = parser.parse_args()
    configure_logging()
    if args.command == "controller":
        if not run_controller(args.host, args.port):
            parser.exit(1)
    elif args.command == "worker":
        from export_server.worker import run_worker

        token = os.environ.get("EXPORT360_WORKER_TOKEN")
        if not token:
            parser.error("Set EXPORT360_WORKER_TOKEN before starting a worker")
        try:
            run_worker(args.controller, args.id, token, args.scratch, args.mappings, args.max_bytes)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"Worker failed: {exc}\n")
    else:
        print(json.dumps(media_tools()))


if __name__ == "__main__":
    main()
