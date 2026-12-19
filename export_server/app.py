import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from filelock import FileLock
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from export_server.catalog import scan, source_view
from export_server.config import WORKER_AVAILABLE, Profile, Settings, external_settings
from export_server.db import Database, set_setting, setting
from export_server.queue import ONLINE, Capabilities, Conflict, Queue, output_path, transfer_route
from export_server.storage import CHUNK, StorageError, reserve, usable_root

logger = logging.getLogger("export360.controller")
IDS = Annotated[list[int], Field(min_length=1, max_length=500)]
DIGEST = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Login(BaseModel):
    password: str = Field(max_length=1024)


class Selection(BaseModel):
    ids: IDS


class Disposition(Selection):
    value: Literal["pending", "skipped", "handled"]


class Enqueue(Selection):
    target: str | None = None
    confirm_flat: bool = False
    action: Literal["probe"] | None = None
    profile: Profile | None = None


class JobControl(Selection):
    action: Literal["retarget", "cancel", "retry", "restart"]
    target: str | None = None


class Enrollment(BaseModel):
    name: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")


class WorkerControl(BaseModel):
    action: Literal["pause", "resume", "drain", "revoke"]


class Completion(BaseModel):
    digest: DIGEST
    size: int = Field(gt=0)


class Progress(BaseModel):
    progress: float = Field(ge=0, le=1)


class WorkerFailure(BaseModel):
    code: str = Field(max_length=32)
    transient: bool = False


def secret_file(state: Path, name: str) -> str:
    path = state / name
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    value = secrets.token_urlsafe(36)
    with os.fdopen(fd, "w") as stream:
        stream.write(value + "\n")
    return value


class Controller:
    def __init__(self, state: Path):
        self.state = state
        self.external = external_settings()
        self.stop = Event()
        self.draining = Event()
        self.shutdown_requested = Event()
        self.shutdown_ready = Event()
        self.manual_upload = asyncio.Semaphore(1)
        self.scan_lock = Lock()
        self.upload_lock = Lock()
        self.started = time.time()
        self.last_cleanup = 0.0
        self.last_scan = 0.0
        self.db = Database(state / "catalog.sqlite")
        self.queue = Queue(self.db, state)
        with self.db.connect(write=True) as conn:
            conn.execute("UPDATE roots SET healthy=0,detail='Awaiting startup scan'")

    def settings(self) -> Settings:
        with self.db.connect() as conn:
            return Settings.model_validate({**setting(conn, "values", {}), **self.external})

    def scan(self) -> dict:
        if not self.scan_lock.acquire(blocking=False):
            return {"detail": "Scan already in progress"}
        try:
            return scan(self.db, self.settings())
        finally:
            self.last_scan = time.monotonic()
            self.scan_lock.release()

    def loop(self, task, delay: float = 0.5) -> None:
        while not self.stop.is_set():
            try:
                task()
            except Exception:
                logger.error("background_task_failed task=%s", task.__name__)
                self.stop.wait(2)
            self.stop.wait(delay)

    def catalog_tick(self) -> None:
        config = self.settings()
        if self.last_scan == 0 or time.monotonic() - self.last_scan >= config.scan_seconds:
            self.scan()
        from export_server.operations import schedule
        schedule(self, config)

    def local_tick(self) -> None:
        config = self.settings()
        if config.local_worker and not self.draining.is_set():
            from export_server.worker import local_once

            local_once(self.queue, config, self.stop)

    def publish_tick(self) -> None:
        config = self.settings()
        self.queue.publish_one(config)
        self.queue.validate_one(config)

    def active_count(self) -> int:
        with self.db.connect() as conn:
            return conn.execute(
                "SELECT (SELECT count(*) FROM jobs WHERE state IN ('running','validating','publishing')) + "
                "(SELECT count(*) FROM publications WHERE state='intent' AND job IS NULL)"
            ).fetchone()[0] + int(self.manual_upload.locked())

    def maintenance(self) -> None:
        self.queue.expire()
        if self.shutdown_requested.is_set() and self.active_count() == 0:
            self.shutdown_ready.set()
        from export_server.operations import maintenance
        maintenance(self)


def worker_auth(request: Request, worker_id: str, authorization: Annotated[str, Header()] = "") -> str:
    controller = request.app.state.controller
    if len(authorization) > 160 or not authorization.startswith("Bearer ") or not controller.queue.authenticate(
        worker_id, authorization[7:]
    ):
        raise HTTPException(401, "Worker authentication required")
    return worker_id


WorkerId = Annotated[str, Depends(worker_auth)]
Token = Annotated[str, Header(alias="X-Attempt-Token")]


def create_app(state_dir: Path | None = None) -> FastAPI:
    state = (state_dir or Path(os.environ.get("EXPORT360_STATE", "state"))).resolve()
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    password = os.environ.get("EXPORT360_ADMIN_PASSWORD") or secret_file(state, "admin-password")
    session_secret = secret_file(state, "session-key")
    secure_cookie = os.environ.get("EXPORT360_SECURE_COOKIE", "false").lower() in {"1", "true"}
    controller: Controller
    failures: dict[str, tuple[int, float]] = {}
    login_lock = Lock()

    @asynccontextmanager
    async def lifespan(starting_app: FastAPI):
        nonlocal controller
        with FileLock(state / "controller.lock", timeout=0):
            controller = Controller(state)
            starting_app.state.controller = controller
            threads = [
                Thread(target=controller.loop, args=(task, delay), daemon=True)
                for task, delay in [(controller.catalog_tick, 2), (controller.publish_tick, 0.5),
                                    (controller.maintenance, 2)]
            ]
            if WORKER_AVAILABLE:
                threads.append(Thread(target=controller.loop, args=(controller.local_tick,), daemon=True))
            for thread in threads:
                thread.start()
            try:
                yield
            finally:
                controller.draining.set()
                with suppress(TimeoutError):
                    async with asyncio.timeout(7):
                        while True:
                            if not await asyncio.to_thread(controller.active_count):
                                break
                            await asyncio.sleep(0.25)
                controller.stop.set()
                for thread in threads:
                    await asyncio.to_thread(thread.join, 4)

    app = FastAPI(title="360-export-server", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=session_secret, same_site="strict", max_age=12 * 3600,
                       https_only=secure_cookie)

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        path = request.url.path
        is_api = path.startswith("/api")
        streaming = path.startswith("/api/manual/upload/") or (
            path.startswith("/api/worker/") and path.endswith("/result") and request.method == "PUT"
        )
        if is_api and request.method in {"POST", "PUT", "PATCH"} and not streaming:
            length = request.headers.get("content-length", "0")
            if request.headers.get("transfer-encoding") or not length.isascii() or not length.isdigit():
                return JSONResponse({"detail": "A bounded Content-Length is required"}, status_code=411)
            if len(length) > 8 or int(length) > 256 * 1024:
                return JSONResponse({"detail": "Request exceeds the API body limit"}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        if is_api:
            response.headers["Cache-Control"] = "no-store"
        return response

    def admin(request: Request) -> None:
        if request.session.get("admin") != session_epoch:
            raise HTTPException(401, "Sign in required")
        if request.method not in {"GET", "HEAD"}:
            csrf(request)

    def csrf(request: Request) -> None:
        if request.headers.get("X-Export360-Request") != "1":
            raise HTTPException(403, "Same-origin request header required")
        if request.headers.get("Sec-Fetch-Site") not in {None, "same-origin", "none"}:
            raise HTTPException(403, "Cross-origin changes are forbidden")

    session_epoch = hmac.new(session_secret.encode(), password.encode(), hashlib.sha256).hexdigest()
    authorize = [Depends(admin)]

    @app.exception_handler(Conflict)
    @app.exception_handler(StorageError)
    def conflict_error(_: Request, exc: Exception):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(OSError)
    def storage_error(_: Request, _exc: OSError):
        logger.warning("storage_unavailable")
        return JSONResponse({"detail": "Storage is unavailable or refused the operation"}, status_code=409)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        with controller.db.connect() as conn:
            conn.execute("SELECT 1")
        return {"status": "ready"}

    @app.post("/api/login", dependencies=[Depends(csrf)])
    def login(payload: Login, request: Request):
        now = time.monotonic()
        client = request.client.host if request.client else "unknown"
        with login_lock:
            if len(failures) >= 1024:
                for key in list(failures):
                    if failures[key][1] <= now:
                        failures.pop(key)
                if len(failures) >= 1024 and client not in failures:
                    raise HTTPException(429, "Try again later")
            count, until = failures.get(client, (0, 0))
            count = count if until > now else 0
            if count >= 12:
                raise HTTPException(429, "Try again later")
            if not hmac.compare_digest(payload.password.encode(), password.encode()):
                failures[client] = (count + 1, now + 60)
                raise HTTPException(401, "Invalid password")
            failures.pop(client, None)
        request.session["admin"] = session_epoch
        return {"signed_in": True}

    @app.post("/api/logout", dependencies=authorize)
    def logout(request: Request):
        request.session.clear()
        return {"signed_in": False}

    @app.get("/api/settings", dependencies=authorize)
    def get_settings():
        config = controller.settings()
        with controller.db.connect() as conn:
            configured = setting(conn, "configured", False)
            root = conn.execute("SELECT healthy,detail FROM roots WHERE id=?", (config.storage_id,)).fetchone()
            mode = setting(conn, "queue_mode", "running")
        paths = {}
        for role in ("input", "output", "staging", "shared_staging"):
            try:
                usable_root(getattr(config, f"{role}_path"))
                paths[role] = "available"
            except (StorageError, OSError):
                paths[role] = "unavailable"
        return {"values": config.model_dump(), "locked": sorted(controller.external), "configured": configured,
                "paths": paths, "root": dict(root) if root else None, "queue_mode": mode}

    @app.put("/api/settings", dependencies=authorize)
    def put_settings(values: Settings):
        from export_server.operations import save_settings
        save_settings(controller, values)
        return get_settings()

    @app.post("/api/scan", dependencies=authorize)
    def scan_now():
        return controller.scan()

    @app.get("/api/sources", dependencies=authorize)
    def sources(q: str = "", offset: int = 0, review: bool = False, folder: str = ""):
        config = controller.settings()
        with controller.db.connect() as conn:
            root = conn.execute("SELECT healthy FROM roots WHERE id=?", (config.storage_id,)).fetchone()
            query = " FROM sources s LEFT JOIN publications p ON p.source=s.id AND p.state='published' WHERE s.root=?"
            params: list[str | int] = [config.storage_id]
            if q:
                query += " AND instr(lower(s.path),lower(?))>0"
                params.append(q[:300])
            if folder:
                query += " AND substr(s.path,1,length(?))=?"
                params.extend([folder + "/", folder + "/"])
            if review:
                query += (
                    " AND (s.availability='missing' AND p.ownership='managed' OR s.disposition='pending' AND "
                    "(s.classification IN ('review','pending_probe') OR "
                    "(SELECT state FROM jobs WHERE source=s.id ORDER BY id DESC LIMIT 1)='review'))"
                )
            total = conn.execute("SELECT count(*)" + query, params).fetchone()[0]
            directories = {parent for record in conn.execute(
                "SELECT path FROM sources WHERE root=?", (config.storage_id,),
            ) if (parent := str(Path(record[0]).parent.as_posix())) != "."}
            rows = conn.execute(
                "SELECT s.*,p.path AS published_path,p.ownership" + query +
                " ORDER BY s.path COLLATE NOCASE LIMIT 500 OFFSET ?", [*params, max(0, offset)],
            ).fetchall()
        return {"total": total, "folders": sorted(directories, key=str.casefold), "items": [
            {**source_view(row, config.stable_seconds, bool(root and root[0])),
             "proposed": output_path(row["path"], "stitch_photo" if row["kind"] == "insp" else "flat_copy")}
            for row in rows
        ]}

    @app.post("/api/disposition", dependencies=authorize)
    def disposition(payload: Disposition):
        return {"changed": controller.queue.disposition(payload.ids, payload.value)}

    @app.post("/api/jobs", dependencies=authorize)
    def enqueue(payload: Enqueue):
        config = controller.settings()
        return controller.queue.enqueue(payload.ids, config, payload.target or config.default_worker,
                                        flat=payload.confirm_flat, action=payload.action, profile=payload.profile)

    @app.get("/api/jobs", dependencies=authorize)
    def jobs():
        config = controller.settings()
        with controller.db.connect() as conn:
            mode = setting(conn, "queue_mode", "running")
            rows = conn.execute(
                "SELECT j.id,j.source,j.action,j.target,j.state,j.message,j.created,j.batch,j.plan,j.next_run,"
                "s.path,s.availability,r.healthy,a.worker,a.progress,a.started,a.ended,a.progress_at,w.name worker_name,p.media_info,"
                "(SELECT count(*) FROM attempts WHERE job=j.id) attempts FROM jobs j "
                "JOIN sources s ON s.id=j.source JOIN roots r ON r.id=s.root "
                "LEFT JOIN attempts a ON a.id=j.attempt LEFT JOIN workers w ON w.id=a.worker "
                "LEFT JOIN publications p ON p.job=j.id "
                "ORDER BY j.id DESC LIMIT 500"
            ).fetchall()
            worker_data = worker_list(conn, config.local_worker)
        now = time.time()
        items = []
        for row in rows:
            item = dict(row)
            plan = json.loads(item.pop("plan"))
            item["media"] = json.loads(item.pop("media_info") or "null")
            item["render"] = plan.get("render")
            if (row["state"] == "running" and row["progress_at"] and row["started"] and row["progress"]
                    and 0.15 <= row["progress"] <= 0.9 and row["progress_at"] - row["started"] >= 5):
                elapsed = row["progress_at"] - row["started"]
                item["eta_seconds"] = round(elapsed * (1 - row["progress"]) / row["progress"])
            if row["state"] == "queued":
                eligible = [worker for worker in worker_data if worker["online"]
                            and not worker["paused"] and not worker["draining"]
                            and row["target"] in ("any", worker["id"])]
                reason = "Waiting for a compatible worker"
                if mode != "running":
                    reason = "Queue is paused or draining"
                elif row["next_run"] > now:
                    reason = "Retry backoff"
                elif not row["healthy"] or row["availability"] != "present":
                    reason = "Source storage unavailable"
                elif not eligible and row["target"] != "any":
                    reason = "Requested worker is offline or paused"
                elif any(transfer_route(plan, worker["capabilities"]) for worker in eligible):
                    reason = "Waiting for available worker slot"
                item["waiting"] = reason
            items.append(item)
        return {"items": items, "mode": mode, "safe_to_stop": not controller.active_count(),
                "shutdown_requested": controller.shutdown_requested.is_set()}

    @app.post("/api/jobs/control", dependencies=authorize)
    def job_control(payload: JobControl):
        return {"changed": controller.queue.control_jobs(payload.ids, payload.action, payload.target,
                                                         local_enabled=controller.settings().local_worker)}

    @app.post("/api/queue/{mode}", dependencies=authorize)
    def queue_mode(mode: Literal["running", "paused", "draining"]):
        with controller.db.connect(write=True) as conn:
            set_setting(conn, "queue_mode", mode)
        if mode == "running":
            controller.shutdown_requested.clear()
            controller.shutdown_ready.clear()
        return {"mode": mode}

    @app.post("/api/shutdown", dependencies=authorize)
    def finish_and_stop():
        with controller.db.connect(write=True) as conn:
            set_setting(conn, "queue_mode", "draining")
        controller.shutdown_requested.set()
        return {"mode": "draining", "shutdown_requested": True}

    def worker_list(conn, local_enabled: bool):
        return [
            {**dict(row), "capabilities": json.loads(row["capabilities"]),
             "online": bool(row["last_seen"] and time.time() - row["last_seen"] < ONLINE
                            and (local_enabled or row["id"] != "local") and not row["revoked"])}
            for row in conn.execute(
                "SELECT w.id,w.name,w.capabilities,w.last_seen,w.paused,w.draining,"
                "(w.secret_hash IS NULL AND w.id!='local') revoked,"
                "(SELECT job FROM attempts WHERE worker=w.id AND state IN ('running','validating','publishing') "
                "ORDER BY started DESC LIMIT 1) current_job FROM workers w ORDER BY name"
            )
            if local_enabled or row["id"] != "local"
        ]

    @app.get("/api/workers", dependencies=authorize)
    def workers():
        with controller.db.connect() as conn:
            return worker_list(conn, controller.settings().local_worker)

    @app.post("/api/workers", dependencies=authorize)
    def enroll(payload: Enrollment):
        if payload.name.casefold() in {"local", "any"}:
            raise Conflict("Choose a different worker name")
        return controller.queue.enroll(payload.name)

    @app.post("/api/workers/{worker_id}", dependencies=authorize)
    def worker_control(worker_id: str, payload: WorkerControl):
        with controller.db.connect(write=True) as conn:
            if payload.action == "revoke":
                if worker_id == "local":
                    raise Conflict("Local worker is controlled through settings")
                conn.execute("UPDATE workers SET secret_hash=NULL,paused=1 WHERE id=?", (worker_id,))
                conn.execute("UPDATE attempts SET lease=0 WHERE worker=? AND state='running'", (worker_id,))
            else:
                conn.execute("UPDATE workers SET paused=?,draining=? WHERE id=?",
                             (payload.action == "pause", payload.action == "drain", worker_id))
        return {"ok": True}

    prefix = "/api/worker/{worker_id}"

    @app.post(prefix + "/claim")
    async def worker_claim(worker: WorkerId, caps: Capabilities):
        caps.local = False
        if len(caps.actions) > 8 or len(caps.roots) > 20 or any(len(root) > 48 for root in caps.roots):
            raise HTTPException(422, "Invalid worker capability limits")
        for _ in range(10):
            if controller.draining.is_set() or controller.shutdown_requested.is_set():
                break
            job = await asyncio.to_thread(controller.queue.claim, worker, caps.model_dump(), controller.settings())
            if job:
                return job
            await asyncio.sleep(1)
        return None

    attempt_prefix = prefix + "/attempt/{attempt}"

    @app.post(attempt_prefix + "/heartbeat")
    def heartbeat(worker: WorkerId, attempt: str, token: Token, progress: Progress):
        controller.queue.beat(worker, attempt, token, progress.progress)
        return {"ok": True}

    @app.post(attempt_prefix + "/fail")
    def fail_job(worker: WorkerId, attempt: str, token: Token, payload: WorkerFailure):
        controller.queue.fail_assignment(worker, attempt, token, payload.code, payload.transient)
        return {"ok": True}

    @app.post(attempt_prefix + "/complete")
    def complete(worker: WorkerId, attempt: str, token: Token, payload: Completion):
        controller.queue.complete(worker, attempt, token, payload.digest, payload.size)
        return {"ok": True}

    @app.post(attempt_prefix + "/probe")
    def complete_probe(worker: WorkerId, attempt: str, token: Token, payload: dict):
        controller.queue.complete_probe(worker, attempt, token, payload, controller.settings())
        return {"ok": True}

    @app.get(attempt_prefix + "/input/{index}")
    def input_range(worker: WorkerId, attempt: str, token: Token, index: int, range: Annotated[str, Header()]):
        with controller.db.connect() as conn:
            row = controller.queue.assignment(conn, worker, attempt, token)
            if json.loads(row["route"])["source"] != "transfer":
                raise HTTPException(403, "Assignment uses direct source access")
            plan = json.loads(row["plan"])
        if not 0 <= index < len(plan["inputs"]):
            raise HTTPException(404, "Input index unavailable")
        item = plan["inputs"][index]
        match = re.fullmatch(r"bytes=([0-9]{1,14})-([0-9]{1,14})", range)
        length = item["identity"]["size"]
        if not match:
            raise HTTPException(416, "Bounded range required")
        first, last = map(int, match.groups())
        if not 0 <= first <= last < length or last - first + 1 > CHUNK:
            raise HTTPException(416, "Invalid range")
        path = controller.queue.source_file(item, controller.settings())
        size = last - first + 1

        def stream():
            with path.open("rb") as source:
                source.seek(first)
                left = size
                while left:
                    block = source.read(min(left, 256 * 1024))
                    if not block:
                        break
                    yield block
                    left -= len(block)

        return StreamingResponse(stream(), status_code=206, media_type="application/octet-stream", headers={
            "Content-Length": str(size), "Content-Range": f"bytes {first}-{last}/{length}", "Accept-Ranges": "bytes",
        })

    @app.put(attempt_prefix + "/result")
    async def result_chunk(worker: WorkerId, attempt: str, token: Token, request: Request,
                           offset: int, total: int, x_chunk_sha256: Annotated[DIGEST, Header()]):
        with controller.db.connect() as conn:
            row = controller.queue.assignment(conn, worker, attempt, token)
            plan = json.loads(row["plan"])
            if json.loads(row["route"])["result"] != "transfer":
                raise HTTPException(403, "Assignment uses shared staging")
        size = min(CHUNK, total - offset)
        if not 0 <= offset < total <= plan["max_bytes"] or offset % CHUNK:
            raise HTTPException(422, "Invalid chunk range")
        if request.headers.get("content-length") != str(size):
            raise HTTPException(411, "Expected exact chunk length")
        data = bytearray()
        try:
            async with asyncio.timeout(30):
                async for block in request.stream():
                    if len(data) + len(block) > size:
                        raise HTTPException(413, "Chunk exceeds limit")
                    data.extend(block)
        except TimeoutError as exc:
            raise HTTPException(408, "Chunk transfer timed out") from exc
        if len(data) != size or hashlib.sha256(data).hexdigest() != x_chunk_sha256:
            raise HTTPException(422, "Chunk digest or length mismatch")

        def append():
            with controller.upload_lock, controller.db.connect(write=True) as conn:
                active = controller.queue.assignment(conn, worker, attempt, token)
                if active["bytes"] not in (None, total):
                    raise Conflict("Upload length changed")
                conn.execute("UPDATE attempts SET bytes=? WHERE id=?", (total, attempt))
                path = controller.queue.result_file(attempt, plan)
                reserve(path.parent, total if not path.exists() else max(0, total - path.stat().st_size))
                with path.open("a+b") as output:
                    current = output.tell()
                    if current == offset:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                    elif current >= offset + size:
                        output.seek(offset)
                        if hashlib.sha256(output.read(size)).hexdigest() != x_chunk_sha256:
                            raise Conflict("Chunk conflicts with existing bytes")
                    elif current > offset:
                        output.seek(offset)
                        output.truncate()
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                    else:
                        raise Conflict("Chunks must arrive in order")
        await asyncio.to_thread(append)
        return {"offset": offset + size}

    @app.get("/metrics", dependencies=authorize)
    def metrics():
        with controller.db.connect() as conn:
            rows = conn.execute("SELECT state,count(*) AS count FROM jobs GROUP BY state").fetchall()
        return PlainTextResponse("# TYPE export360_jobs gauge\n" + "".join(
            f'export360_jobs{{state="{row["state"]}"}} {row["count"]}\n' for row in rows
        ))

    from export_server.operations import install_routes
    install_routes(app, lambda: controller, authorize)

    web = Path(os.environ.get("EXPORT360_WEB", "web/dist")).resolve()

    @app.get("/{path:path}")
    def static(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (web / path).resolve()
        if candidate.is_relative_to(web) and candidate.is_file():
            return FileResponse(candidate)
        index = web / "index.html"
        if index.is_file():
            return FileResponse(index)
        return PlainTextResponse("360-export-server UI is unavailable. Build web/ first.", status_code=503)

    return app
