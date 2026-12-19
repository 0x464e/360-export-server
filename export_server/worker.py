import hashlib
import json
import logging
import os
import re
import signal
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from threading import Event
from urllib.parse import urlparse

import httpx

from export_server.executor import ExecutionError, Heartbeat, execute
from export_server.queue import VERSION, Capabilities, Conflict
from export_server.storage import CHUNK, StorageError, reserve, safe_path, usable_root

logger = logging.getLogger("export360.worker")

DEFAULT_MAX_BYTES = 256 * 1024**3


def worker_endpoint(base: str, worker_id: str) -> str:
    url = urlparse(base)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")):
        raise ValueError("Worker requires HTTPS for a network controller")
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or not re.fullmatch(r"[a-f0-9]{32}", worker_id)):
        raise ValueError("Invalid controller URL or worker ID")
    return base.rstrip("/") + f"/api/worker/{worker_id}/"


def run_worker(controller: str, worker_id: str, token: str, scratch: Path, mappings: Path | None,
               max_bytes: int = DEFAULT_MAX_BYTES) -> None:
    roots = json.loads(mappings.read_text(encoding="utf-8-sig")) if mappings else {}
    if not isinstance(roots, dict) or not all(isinstance(value, str) for value in roots.values()):
        raise ValueError("Mappings must be a JSON object of storage IDs and paths")
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    stop, drain = Event(), Event()

    def shutdown(_signum, _frame):
        if drain.is_set():
            stop.set()
        drain.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    Remote(controller, worker_id, token, roots, scratch, stop, max_bytes).run(drain)


def helper_path() -> Path | None:
    value = os.environ.get("EXPORT360_SDK_HELPER")
    if value and Path(value).is_file():
        return Path(value).resolve()
    return None


def capabilities(roots: dict, scratch: Path, limit: int, local: bool = False) -> dict:
    import shutil

    mapped = []
    for key, path in roots.items():
        with suppress(StorageError, OSError):
            usable_root(path)
            mapped.append(key)
    actions = ["flat_copy"]
    helper = helper_path()
    version = None
    model_files = False
    if helper:
        from export_server.sdk_worker import has_models, helper_version, models_path
        version = helper_version(helper)
        if version:
            actions += ["probe", "stitch_video", "stitch_photo"]
            model_files = has_models(models_path(helper))
    return Capabilities(
        actions=actions, roots=mapped, max_bytes=limit, scratch_free=shutil.disk_usage(scratch).free,
        sdk=version, local=local,
        cameras=["X5", "X6"] if version else [], bit_depths=[8, 10] if version else [],
        stitch_modes=(["ai", "optical"] if model_files else ["optical"]) if version else [],
        flowstate=model_files,
    ).model_dump()


def local_once(queue, config, stop: Event) -> bool:
    job = queue.claim("local", capabilities({}, queue.scratch, config.max_bytes, local=True), config)
    if not job:
        return False
    last = 0.0

    def pulse(progress: float) -> None:
        nonlocal last
        if time.monotonic() - last >= 2:
            queue.beat("local", job["attempt"], job["token"], progress)
            last = time.monotonic()

    try:
        source = queue.source_file(job["inputs"][0], config)
        path = queue.result_file(job["attempt"], job)
        if job["action"] == "probe":
            from export_server.sdk_worker import probe_on_worker
            evidence = probe_on_worker(helper_path(), source, job["inputs"][0]["identity"], pulse, stop, shared=True)
            queue.complete_probe("local", job["attempt"], job["token"], evidence, config)
        else:
            digest, size = execute(job, source, path, pulse, stop, helper_path())
            queue.complete("local", job["attempt"], job["token"], digest, size)
    except (ExecutionError, OSError, StorageError, Conflict) as exc:
        code = exc.code if isinstance(exc, ExecutionError) else "input"
        with suppress(Conflict):
            queue.fail_assignment("local", job["attempt"], job["token"], code,
                                  isinstance(exc, ExecutionError) and exc.transient)
    return True


class Remote:
    def __init__(self, base: str, worker_id: str, token: str, roots: dict[str, str], scratch: Path,
                 stop: Event, limit: int):
        self.client = httpx.Client(base_url=worker_endpoint(base, worker_id),
                                   headers={"Authorization": f"Bearer {token}"}, timeout=35)
        self.roots = roots
        self.scratch = scratch
        self.stop = stop
        self.limit = limit

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for index in range(3):
            try:
                response = self.client.request(method, path, **kwargs)
                if response.status_code == 409:
                    raise Conflict("Assignment canceled or expired")
                response.raise_for_status()
                return response
            except httpx.TransportError:
                if index == 2 or self.stop.wait(0.4 * (index + 1)):
                    raise
        raise AssertionError("request loop did not return")

    def download(self, prefix: str, source: Path, length: int, headers: dict, pulse: Heartbeat) -> None:
        reserve(source.parent, length)
        with source.open("xb") as stream:
            for offset in range(0, length, CHUNK):
                if self.stop.is_set():
                    raise ExecutionError("stopped", True)
                size = min(CHUNK, length - offset)
                with self.client.stream(
                    "GET", f"{prefix}/input/0", headers={**headers, "Range": f"bytes={offset}-{offset + size - 1}"},
                ) as response:
                    response.raise_for_status()
                    if response.status_code != 206 or response.headers.get("Content-Length") != str(size):
                        raise ExecutionError("io", True)
                    written = 0
                    try:
                        for block in response.iter_bytes(256 * 1024):
                            written += len(block)
                            if written > size:
                                raise ExecutionError("io")
                            stream.write(block)
                    except httpx.TransportError:
                        written = 0
                    if written != size:
                        stream.seek(offset)
                        stream.truncate()
                        # Restart just this bounded range following an interrupted connection.
                        response_retry = self.request(
                            "GET", f"{prefix}/input/0",
                            headers={**headers, "Range": f"bytes={offset}-{offset + size - 1}"},
                        )
                        if response_retry.status_code != 206 or len(response_retry.content) != size:
                            raise ExecutionError("io", True)
                        stream.write(response_retry.content)
                pulse(0.08 * (offset + size) / length)

    def upload(self, prefix: str, result: Path, length: int, headers: dict, pulse: Heartbeat) -> None:
        with result.open("rb") as stream:
            for offset in range(0, length, CHUNK):
                if self.stop.is_set():
                    raise ExecutionError("stopped", True)
                block = stream.read(CHUNK)
                self.request(
                    "PUT", f"{prefix}/result", params={"offset": offset, "total": length},
                    headers={**headers, "X-Chunk-SHA256": hashlib.sha256(block).hexdigest()},
                    content=block,
                )
                pulse(0.96 + 0.03 * (offset + len(block)) / length)

    def run_job(self, job: dict) -> None:
        if job.get("protocol") != VERSION or not re.fullmatch(r"[0-9a-f]{32}", job["attempt"]):
            raise ExecutionError("unsupported")
        headers = {"X-Attempt-Token": job["token"]}
        prefix = f"attempt/{job['attempt']}"
        last = 0.0

        def pulse(progress: float) -> None:
            nonlocal last
            if time.monotonic() - last >= 2:
                self.request("POST", f"{prefix}/heartbeat", headers=headers, json={"progress": progress})
                last = time.monotonic()

        try:
            with tempfile.TemporaryDirectory(dir=self.scratch) as directory:
                temp = Path(directory)
                item = job["inputs"][0]
                shared_input = job["route"]["source"] == "shared"
                if shared_input:
                    source = safe_path(usable_root(self.roots[item["root"]]), item["path"])
                else:
                    source = temp / ("input" + Path(item["path"]).suffix)
                    self.download(prefix, source, item["identity"]["size"], headers, pulse)
                if job["action"] == "probe":
                    from export_server.sdk_worker import probe_on_worker
                    evidence = probe_on_worker(helper_path(), source, item["identity"], pulse, self.stop, shared=shared_input)
                    self.request("POST", f"{prefix}/probe", headers=headers, json=evidence)
                    return
                suffix = ".jpg" if job["action"] == "stitch_photo" else ".mp4"
                shared_staging = job["route"]["result"] == "shared"
                result = temp / ("result" + suffix)
                digest, length = execute(job, source, result, pulse, self.stop, helper_path(), compare_mtime=shared_input)
                if shared_staging:
                    from export_server.storage import copy_verified
                    shared = usable_root(self.roots[job["staging"]])
                    copy_verified(result, safe_path(shared, f"worker-{job['attempt']}{suffix}"), length, digest,
                                  lambda: pulse(0.98))
                else:
                    self.upload(prefix, result, length, headers, pulse)
                self.request("POST", f"{prefix}/complete", headers=headers, json={"digest": digest, "size": length})
        except Conflict:
            logger.info("assignment_fenced")
        except (ExecutionError, StorageError, OSError, KeyError, httpx.HTTPError) as exc:
            code = exc.code if isinstance(exc, ExecutionError) else "io"
            transient = exc.transient if isinstance(exc, ExecutionError) else isinstance(exc, httpx.TransportError)
            with suppress(Conflict, httpx.HTTPError):
                self.request("POST", f"{prefix}/fail", headers=headers, json={"code": code, "transient": transient})
            logger.info("assignment_failed code=%s", code)

    def run(self, drain: Event) -> None:
        try:
            while not (self.stop.is_set() or drain.is_set()):
                try:
                    job = self.request("POST", "claim", json=capabilities(self.roots, self.scratch, self.limit)).json()
                    if job is None:
                        # A draining controller returns immediately instead of long-polling.
                        drain.wait(0.5)
                        continue
                    if drain.is_set():
                        self.request("POST", f"attempt/{job['attempt']}/fail",
                                     headers={"X-Attempt-Token": job["token"]},
                                     json={"code": "stopped", "transient": True})
                        break
                    self.run_job(job)
                except httpx.HTTPStatusError as exc:
                    logger.error("controller_rejected_worker status=%s", exc.response.status_code)
                    if exc.response.status_code in {401, 403, 422}:
                        raise ValueError("The controller rejected this worker. Check its enrollment and controller URL.") from None
                    self.stop.wait(2)
                except (httpx.TransportError, Conflict):
                    logger.info("controller_unavailable")
                    self.stop.wait(2)
        finally:
            self.client.close()
