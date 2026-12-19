import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

from pydantic import BaseModel

from export_server.catalog import PROBE_VERSION, source_view
from export_server.config import Profile, Settings
from export_server.db import Database, encode, setting
from export_server.media import MediaError, probe, validate_flat
from export_server.storage import (
    StorageError,
    copy_verified,
    file_digest,
    file_key,
    identity,
    path_key,
    root_key,
    safe_path,
    same_identity,
    sync_dir,
    usable_root,
    validate_layout,
)

VERSION = 1
LEASE = 45
ONLINE = 30
MAX_ATTEMPTS = 3
ACTIVE = ("queued", "running", "validating", "publishing")


class Capabilities(BaseModel):
    protocol: int = VERSION
    actions: list[str]
    roots: list[str]
    transfer: bool = True
    max_bytes: int
    scratch_free: int
    sdk: str | None = None
    cameras: list[str] = []
    bit_depths: list[int] = []
    stitch_modes: list[str] = []
    flowstate: bool = False
    local: bool = False


class Conflict(ValueError):
    pass


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def output_path(path: str, action: str) -> str:
    return Path(path).with_suffix(".jpg" if action == "stitch_photo" else ".mp4").as_posix()


def transfer_route(plan: dict, capability: dict) -> dict | None:
    if capability.get("protocol") != VERSION or plan["action"] not in capability.get("actions", []):
        return None
    input_bytes = sum(item["identity"]["size"] for item in plan["inputs"])
    if input_bytes > capability.get("max_bytes", 0):
        return None
    if plan["action"].startswith("stitch_"):
        evidence = plan["evidence"]
        if (evidence["sdk"] != capability.get("sdk") or evidence["model"] not in capability.get("cameras", [])
                or plan["profile"]["stitch"] not in capability.get("stitch_modes", [])
                or (plan["profile"]["flowstate"] and not capability.get("flowstate"))
                or evidence.get("bit_depth", 8) not in capability.get("bit_depths", [])):
            return None
    if capability.get("local"):
        return {"source": "local", "result": "local"}
    roots = capability.get("roots", [])
    source_policy = plan["transfer"]
    result_policy = plan.get("result_transfer") or source_policy
    input_route = "shared" if source_policy != "transfer-only" and all(
        item["root"] in roots for item in plan["inputs"]
    ) else "transfer"
    output_route = "shared" if result_policy != "transfer-only" and plan["staging"] in roots else "transfer"
    if (source_policy == "shared-only" and input_route != "shared"
            or plan["action"] != "probe" and result_policy == "shared-only" and output_route != "shared"):
        return None
    if ("transfer" == input_route or (plan["action"] != "probe" and output_route == "transfer")) and not capability.get("transfer"):
        return None
    estimate = input_bytes if plan["action"] == "flat_copy" else (plan.get("render") or {}).get("estimated_bytes")
    needed = (input_bytes if input_route == "transfer" else 0) + (estimate or 0)
    if needed > capability.get("scratch_free", 0):
        return None
    return {"source": input_route, "result": output_route}


class Queue:
    def __init__(self, db: Database, state: Path):
        self.db = db
        self.scratch = state / "attempts"
        self.scratch.mkdir(mode=0o700, exist_ok=True)

    def enroll(self, name: str) -> dict:
        secret = secrets.token_urlsafe(36)
        worker_id = uuid.uuid4().hex
        try:
            with self.db.connect(write=True) as conn:
                conn.execute("INSERT INTO workers(id,name,secret_hash) VALUES (?,?,?)",
                             (worker_id, name, token_hash(secret)))
        except sqlite3.IntegrityError as exc:
            raise Conflict("Worker name already exists") from exc
        return {"id": worker_id, "token": secret}

    def authenticate(self, worker: str, token: str) -> bool:
        with self.db.connect() as conn:
            row = conn.execute("SELECT secret_hash FROM workers WHERE id=?", (worker,)).fetchone()
        return bool(row and row[0] and hmac.compare_digest(row[0], token_hash(token)))

    @staticmethod
    def target_exists(conn, target: str, *, local_enabled: bool) -> None:
        if target == "local" and not local_enabled:
            raise Conflict("Local worker is disabled")
        if target not in ("any", "local") and not conn.execute(
            "SELECT 1 FROM workers WHERE id=? AND secret_hash IS NOT NULL", (target,)
        ).fetchone():
            raise Conflict("Choose a registered worker")

    def preflight(self, conn, source, config: Settings, action: str) -> str:
        relative = output_path(source["path"], action)
        input_root, dest, stage = map(usable_root, (config.input_path, config.output_path, config.staging_path))
        validate_layout(input_root, dest, stage)
        if conn.execute("SELECT 1 FROM publications WHERE source=? OR path_key=?",
                        (source["id"], path_key(relative))).fetchone():
            raise Conflict("An output is already recorded for this recording or path")
        if safe_path(dest, relative).exists():
            raise Conflict("Destination already exists. Review or adopt it")
        return relative

    def enqueue(
        self, ids: list[int], config: Settings, target: str, *, flat: bool = False,
        action: str | None = None, profile: Profile | None = None, earliest_stable: float | None = None,
    ) -> dict:
        now = time.time()
        batch = uuid.uuid4().hex
        accepted, rejected = [], []
        with self.db.connect(write=True) as conn:
            if not setting(conn, "configured", False):
                raise Conflict("Complete setup before queueing work")
            self.target_exists(conn, target, local_enabled=config.local_worker)
            root = conn.execute("SELECT healthy FROM roots WHERE id=?", (config.storage_id,)).fetchone()
            for source_id in dict.fromkeys(ids):
                try:
                    source = conn.execute("SELECT * FROM sources WHERE id=? AND root=?",
                                          (source_id, config.storage_id)).fetchone()
                    if not source or not source_view(source, config.stable_seconds, bool(root and root[0]))["ready"]:
                        raise Conflict("Source is unavailable or still settling")
                    if earliest_stable is not None and source["stable_since"] > earliest_stable:
                        raise Conflict("Source needs to settle again")
                    if source["disposition"] != "pending":
                        raise Conflict("Source already has a disposition")
                    category = source["classification"]
                    selected_action = action
                    if not selected_action:
                        selected_action = {"flat_candidate": "flat_copy", "sphere_video": "stitch_video",
                                           "sphere_photo": "stitch_photo"}.get(category)
                    if (
                        selected_action == "flat_copy" and not (category == "flat_candidate" and flat)
                        or selected_action == "probe" and category != "pending_probe"
                        or selected_action == "stitch_video" and category != "sphere_video"
                        or selected_action == "stitch_photo" and category != "sphere_photo"
                        or selected_action not in {"flat_copy", "probe", "stitch_video", "stitch_photo"}
                    ):
                        raise Conflict("Review classification or confirm flat copy")
                    relative = None if selected_action == "probe" else self.preflight(conn, source, config, selected_action)
                    plan = {
                        "protocol": VERSION, "action": selected_action, "relative": relative,
                        "inputs": [{"root": source["root"], "path": source["path"],
                                    "identity": json.loads(source["identity"])}],
                        "staging": config.staging_id if config.shared_staging_path else None,
                        "transfer": config.transfer, "max_bytes": config.max_bytes,
                        "probe_version": PROBE_VERSION if selected_action == "probe" else None,
                        "result_transfer": config.result_transfer,
                        "profile": (profile or config.profile).model_dump(),
                        "evidence": json.loads(source["evidence"]) if source["evidence"] else None,
                    }
                    if selected_action.startswith("stitch_"):
                        from export_server.sdk import stitch_plan
                        plan["render"] = stitch_plan(plan["evidence"], profile or config.profile)
                    if plan["inputs"][0]["identity"]["size"] > config.max_bytes:
                        raise Conflict("Source exceeds the configured byte limit")
                    cursor = conn.execute(
                        "INSERT INTO jobs(source, revision, action, target, plan, created, next_run, batch) "
                        "VALUES (?,?,?,?,?,?,?,?)", (source_id, source["revision"], selected_action, target,
                                                     encode(plan), now, now, batch),
                    )
                    accepted.append(cursor.lastrowid)
                except (Conflict, StorageError, MediaError, OSError, sqlite3.IntegrityError) as exc:
                    message = str(exc) if isinstance(exc, (Conflict, StorageError, MediaError)) else "Source busy or storage unavailable"
                    rejected.append({"id": source_id, "reason": message})
        return {"batch": batch, "jobs": accepted, "rejected": rejected}

    def disposition(self, ids: list[int], value: str) -> int:
        changed = 0
        with self.db.connect(write=True) as conn:
            for source_id in set(ids):
                changed += conn.execute(
                    "UPDATE sources SET disposition=? WHERE id=? AND disposition IN ('pending','skipped','handled') "
                    "AND NOT EXISTS(SELECT 1 FROM jobs WHERE source=? AND state IN "
                    "('queued','running','validating','publishing')) AND NOT EXISTS "
                    "(SELECT 1 FROM publications WHERE source=?)",
                    (value, source_id, source_id, source_id),
                ).rowcount
        return changed

    def claim(self, worker: str, capability: dict, config: Settings) -> dict | None:
        now = time.time()
        effective_capability = capability
        if not capability.get("local") and config.staging_id in capability.get("roots", []):
            try:
                validate_layout(usable_root(config.input_path), usable_root(config.output_path),
                                usable_root(config.staging_path), usable_root(config.shared_staging_path))
            except (OSError, StorageError):
                effective_capability = {**capability, "roots": [
                    root for root in capability["roots"] if root != config.staging_id
                ]}
        with self.db.connect(write=True) as conn:
            if worker == "local":
                conn.execute("INSERT OR IGNORE INTO workers(id,name) VALUES ('local','Local')")
            conn.execute("UPDATE workers SET last_seen=?, capabilities=? WHERE id=?",
                         (now, encode(capability), worker))
            control = conn.execute("SELECT paused,draining,(id!='local' AND secret_hash IS NULL) FROM workers WHERE id=?", (worker,)).fetchone()
            if (not config.input_path or not control or any(control)
                    or setting(conn, "queue_mode", "running") != "running"):
                return None
            if conn.execute("SELECT 1 FROM attempts WHERE worker=? AND state IN ('running','validating','publishing')",
                            (worker,)).fetchone():
                return None
            rows = conn.execute(
                "SELECT j.*, s.revision AS current, s.root, s.availability, r.healthy FROM jobs j "
                "JOIN sources s ON s.id=j.source JOIN roots r ON r.id=s.root "
                "WHERE j.state='queued' AND j.next_run<=? AND j.target IN ('any',?) "
                "ORDER BY CASE j.action WHEN 'probe' THEN 1 ELSE 0 END, j.id",
                (now, worker),
            )
            for job in rows.fetchall():
                if job["revision"] != job["current"]:
                    conn.execute("UPDATE jobs SET state='review', message='Source revision changed' WHERE id=?",
                                 (job["id"],))
                    continue
                if not job["healthy"] or job["availability"] != "present" or job["root"] != config.storage_id:
                    continue
                plan = json.loads(job["plan"])
                route = transfer_route(plan, effective_capability)
                if route is None:
                    continue
                attempt = uuid.uuid4().hex
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO attempts(id,job,worker,token,lease,started,route) VALUES (?,?,?,?,?,?,?)",
                    (attempt, job["id"], worker, token_hash(token), now + LEASE, now, encode(route)),
                )
                conn.execute("UPDATE jobs SET attempt=?, state='running', message=NULL WHERE id=?",
                             (attempt, job["id"]))
                return {**plan, "attempt": attempt, "token": token, "route": route, "job": job["id"]}
        return None

    @staticmethod
    def assignment(conn, worker: str, attempt: str, token: str, *, allow_done: bool = False):
        row = conn.execute(
            "SELECT a.*, j.plan, j.source, j.revision, j.action, j.attempt current, j.state job_state "
            "FROM attempts a JOIN jobs j ON j.id=a.job WHERE a.id=? AND a.worker=?", (attempt, worker),
        ).fetchone()
        if not row or not hmac.compare_digest(row["token"], token_hash(token)):
            raise Conflict("Unknown assignment")
        if allow_done and row["state"] in {"validating", "publishing", "done"}:
            return row
        if row["current"] != attempt or row["state"] != "running" or row["lease"] < time.time():
            raise Conflict("Assignment expired or was canceled")
        return row

    def beat(self, worker: str, attempt: str, token: str, progress: float) -> None:
        now = time.time()
        with self.db.connect(write=True) as conn:
            row = self.assignment(conn, worker, attempt, token)
            conn.execute("UPDATE workers SET last_seen=? WHERE id=?", (now, worker))
            conn.execute(
                "UPDATE attempts SET lease=?, progress=?, progress_at=? WHERE id=?",
                (now + LEASE, max(row["progress"], progress), now, attempt),
            )

    def result_file(self, attempt: str, plan: dict) -> Path:
        name = f"{attempt}.jpg" if plan["action"] == "stitch_photo" else f"{attempt}.mp4"
        return self.scratch / name

    def complete(self, worker: str, attempt: str, token: str, digest: str, size: int) -> None:
        with self.db.connect(write=True) as conn:
            row = self.assignment(conn, worker, attempt, token, allow_done=True)
            if row["state"] != "running":
                if row["digest"] != digest or row["bytes"] != size:
                    raise Conflict("Completion disagrees with accepted result")
                return
            plan = json.loads(row["plan"])
            if not 0 < size <= plan["max_bytes"]:
                raise Conflict("Output exceeds byte limits")
            conn.execute("UPDATE attempts SET state='validating',digest=?,bytes=?,progress=1 WHERE id=?",
                         (digest, size, attempt))
            conn.execute("UPDATE jobs SET state='validating' WHERE id=?", (row["job"],))

    def complete_probe(self, worker: str, attempt: str, token: str, payload: dict, config: Settings) -> None:
        from pydantic import ValidationError

        from export_server.sdk import VendorEvidence, classify, tags_for_source

        with self.db.connect() as conn:
            row = self.assignment(conn, worker, attempt, token, allow_done=True)
            if row["action"] != "probe":
                raise Conflict("Assignment does not accept probe evidence")
            if row["state"] == "done":
                if row["digest"] != token_hash(encode(payload)):
                    raise Conflict("Probe completion disagrees with accepted evidence")
                return
            source_row = conn.execute("SELECT kind,revision FROM sources WHERE id=?", (row["source"],)).fetchone()
        try:
            vendor = VendorEvidence.model_validate(payload)
        except ValidationError as exc:
            raise Conflict("Invalid SDK probe evidence") from exc
        plan = json.loads(row["plan"])
        try:
            source = self.source_file(plan["inputs"][0], config)
            info = probe(source) if vendor.media_ok and vendor.metadata_ok else {}
            tags = tags_for_source(source) if info else {}
            category, reason, evidence = classify(source_row["kind"], vendor, info, tags)
            self.source_file(plan["inputs"][0], config)
        except (OSError, StorageError, MediaError) as exc:
            with self.db.connect(write=True) as conn:
                active = self.assignment(conn, worker, attempt, token)
                self.fail(conn, active, str(exc) if isinstance(exc, (StorageError, MediaError)) else
                          "Probe could not read source storage", False)
            return
        with self.db.connect(write=True) as conn:
            self.assignment(conn, worker, attempt, token)
            if not conn.execute(
                "UPDATE sources SET classification=?,reason=?,evidence=? WHERE id=? AND revision=?",
                (category, reason, encode(evidence), row["source"], row["revision"]),
            ).rowcount:
                raise Conflict("Source revision changed")
            conn.execute("UPDATE attempts SET ended=?,state='done',progress=1,digest=? WHERE id=?",
                         (time.time(), token_hash(encode(payload)), attempt))
            conn.execute("UPDATE jobs SET state='done',message=? WHERE id=?", (reason, row["job"]))

    @staticmethod
    def fail(conn, row, message: str, transient: bool, interrupted: bool = False) -> None:
        now = time.time()
        count = conn.execute("SELECT count(*) FROM attempts WHERE job=?", (row["job"],)).fetchone()[0]
        state = "queued" if transient and count < MAX_ATTEMPTS else ("interrupted" if interrupted else "review")
        conn.execute("UPDATE attempts SET state='failed',ended=?,message=? WHERE id=?", (now, message, row["id"]))
        conn.execute("UPDATE jobs SET state=?,next_run=?,message=? WHERE id=?",
                     (state, now + 5 * 2 ** (count - 1), message, row["job"]))

    def fail_assignment(self, worker: str, attempt: str, token: str, code: str, transient: bool) -> None:
        messages = {
            "input": "Worker could not verify the input revision",
            "io": "Worker storage or transfer failed",
            "render": "Worker could not render media",
            "stopped": "Worker stopped during processing",
            "disk": "Worker has insufficient scratch space",
            "unsupported": "Worker SDK cannot process this media",
            "gpu": "Worker GPU is below its configured free VRAM threshold",
            "gpu_unavailable": "Worker GPU telemetry is unavailable",
        }
        with self.db.connect(write=True) as conn:
            row = self.assignment(conn, worker, attempt, token)
            self.fail(conn, row, messages.get(code, "Worker failed"), transient, code == "stopped")

    def expire(self) -> None:
        with self.db.connect(write=True) as conn:
            for row in conn.execute("SELECT * FROM attempts WHERE state='running' AND lease<?", (time.time(),)):
                self.fail(conn, row, "Worker lease expired", True, True)

    def control_jobs(self, ids: list[int], action: str, target: str | None, *, local_enabled: bool = True) -> int:
        now = time.time()
        changed = 0
        with self.db.connect(write=True) as conn:
            if target:
                self.target_exists(conn, target, local_enabled=local_enabled)
            for job_id in set(ids):
                row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
                if not row:
                    continue
                state = row["state"]
                if action == "retarget" and state == "queued" and target:
                    conn.execute("UPDATE jobs SET target=? WHERE id=?", (target, job_id))
                elif action in {"cancel", "restart"} and state in {"queued", "running", "validating"}:
                    conn.execute("UPDATE attempts SET state='canceled',ended=? WHERE id=?", (now, row["attempt"]))
                    if action == "restart":
                        conn.execute("UPDATE jobs SET state='queued',next_run=?,target=?,attempt=NULL WHERE id=?",
                                     (now, target or row["target"], job_id))
                    else:
                        conn.execute("UPDATE jobs SET state='canceled',message='Canceled by administrator' WHERE id=?",
                                     (job_id,))
                elif action == "retry" and state in {"review", "canceled", "interrupted"}:
                    try:
                        conn.execute(
                            "INSERT INTO jobs(source,revision,action,target,plan,created,next_run,batch) "
                            "VALUES (?,?,?,?,?,?,?,?)", (row["source"], row["revision"], row["action"],
                                                         target or row["target"], row["plan"], now, now, row["batch"]),
                        )
                    except sqlite3.IntegrityError:
                        continue
                else:
                    continue
                changed += 1
        return changed

    def source_file(self, item: dict, config: Settings) -> Path:
        if item["root"] != config.storage_id:
            raise StorageError("Input mapping changed")
        root = usable_root(config.input_path)
        with self.db.connect() as conn:
            registered = conn.execute("SELECT identity,healthy FROM roots WHERE id=?", (item["root"],)).fetchone()
        if not registered or not registered["healthy"] or registered["identity"] != root_key(root, config.input_marker):
            raise StorageError("Source storage is unhealthy")
        source = safe_path(root, item["path"])
        if not same_identity(item["identity"], identity(source)):
            raise StorageError("Source changed during processing")
        return source

    def validate_one(self, config: Settings) -> None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT a.*,j.plan,j.source,j.revision FROM attempts a JOIN jobs j ON j.id=a.job "
                "JOIN sources s ON s.id=j.source JOIN roots r ON r.id=s.root "
                "WHERE a.state='validating' AND a.id=j.attempt AND s.root=? AND r.healthy=1 "
                "ORDER BY a.started LIMIT 1", (config.storage_id,),
            ).fetchone()
        if not row:
            return
        plan = json.loads(row["plan"])
        prepared = None
        try:
            source = self.source_file(plan["inputs"][0], config)
            result = self.result_file(row["id"], plan)
            route = json.loads(row["route"])
            if route["result"] == "shared":
                if plan["staging"] != config.staging_id:
                    raise StorageError("Staging mapping changed")
                shared = usable_root(config.shared_staging_path)
                validate_layout(usable_root(config.input_path), usable_root(config.output_path),
                                usable_root(config.staging_path), shared)
                result = safe_path(shared, f"worker-{result.name}")
            if result.stat().st_size != row["bytes"] or file_digest(result) != row["digest"]:
                raise StorageError("Result length or digest did not match")
            details = {}
            if plan["action"] == "flat_copy":
                if file_digest(source) != row["digest"]:
                    raise StorageError("Flat copy differed from the original")
                details = validate_flat(result, full=plan["profile"]["full_decode"])
            else:
                from export_server.sdk import validate_stitched
                details = validate_stitched(result, source, plan)
            input_root, dest, stage = map(usable_root, (config.input_path, config.output_path, config.staging_path))
            validate_layout(input_root, dest, stage)
            prepared = safe_path(stage, f"publish-{row['id']}.tmp")
            if prepared.exists():
                prepared.unlink()  # Attempt-scoped recovery from a crash before intent creation.
            copy_verified(result, prepared, row["bytes"], row["digest"])
            digest, size = row["digest"], row["bytes"]
            if plan["action"].startswith("stitch_"):
                from export_server.sdk import repair
                extension = Path(plan["relative"]).suffix
                tagged = prepared.with_suffix(extension)
                prepared.replace(tagged)
                prepared = tagged
                repair(prepared, source, plan)
                # Windows requires a writable handle to flush the repaired staging file.
                with prepared.open("r+b") as stream:
                    os.fsync(stream.fileno())
                sync_dir(prepared.parent)
                digest, size = file_digest(prepared), prepared.stat().st_size
                details["bytes"] = size
                if size > plan["max_bytes"]:
                    raise StorageError("Repaired result exceeds byte limit")
            self.source_file(plan["inputs"][0], config)
            with self.db.connect(write=True) as conn:
                job = conn.execute("SELECT * FROM jobs WHERE id=?", (row["job"],)).fetchone()
                current = conn.execute("SELECT * FROM sources WHERE id=?", (row["source"],)).fetchone()
                if job["state"] != "validating" or job["attempt"] != row["id"]:
                    prepared.unlink(missing_ok=True)
                    return
                if current["revision"] != row["revision"] or current["disposition"] != "pending":
                    raise StorageError("Source state changed during validation")
                if safe_path(dest, plan["relative"]).exists():
                    raise StorageError("Destination is occupied")
                conn.execute(
                    "INSERT INTO publications(source,revision,job,path,path_key,stage,digest,bytes,state,"
                    "ownership,identity,created,media_info) VALUES (?,?,?,?,?,?,?,?,'intent','managed',?,?,?)",
                    (row["source"], row["revision"], row["job"], plan["relative"], path_key(plan["relative"]),
                     prepared.name, digest, size, file_key(prepared), time.time(), encode(details)),
                )
                conn.execute("UPDATE jobs SET state='publishing' WHERE id=?", (row["job"],))
                conn.execute("UPDATE attempts SET state='publishing' WHERE id=?", (row["id"],))
        except (OSError, StorageError, MediaError, sqlite3.IntegrityError) as exc:
            with self.db.connect(write=True) as conn:
                active = conn.execute("SELECT state FROM attempts WHERE id=?", (row["id"],)).fetchone()
                if active and active[0] == "validating":
                    message = str(exc) if isinstance(exc, (StorageError, MediaError)) else "Result unavailable or output conflict"
                    self.fail(conn, row, message, False)
            if prepared:
                prepared.unlink(missing_ok=True)

    def fail_publication(self, intent, message: str, *, reserved: bool = False) -> None:
        with self.db.connect(write=True) as conn:
            if reserved:
                conn.execute("UPDATE publications SET state='conflict' WHERE id=? AND state='intent'", (intent["id"],))
            else:
                conn.execute("DELETE FROM publications WHERE id=? AND state='intent'", (intent["id"],))
            if intent["job"]:
                conn.execute("UPDATE jobs SET state='review',message=? WHERE id=? AND state='publishing'",
                             (message, intent["job"]))
                conn.execute("UPDATE attempts SET state='failed',ended=?,message=? WHERE job=? AND state='publishing'",
                             (time.time(), message, intent["job"]))
            else:
                conn.execute("UPDATE sources SET disposition='pending',reason=? WHERE id=?",
                             (message, intent["source"]))

    def publish_one(self, config: Settings) -> None:
        with self.db.connect() as conn:
            intent = conn.execute("SELECT * FROM publications WHERE state='intent' ORDER BY id LIMIT 1").fetchone()
            if not intent:
                return
            job = None
            if intent["job"]:
                job = conn.execute(
                    "SELECT j.plan,j.revision,s.revision current,r.healthy FROM jobs j "
                    "JOIN sources s ON s.id=j.source JOIN roots r ON r.id=s.root WHERE j.id=?",
                    (intent["job"],),
                ).fetchone()
        try:
            input_root, dest, stage = map(usable_root, (config.input_path, config.output_path, config.staging_path))
            validate_layout(input_root, dest, stage)
        except (OSError, StorageError):
            return  # Keep the durable intent intact during storage outages.
        try:
            prepared = safe_path(stage, intent["stage"])
            final = safe_path(dest, intent["path"], make_parents=True)
        except StorageError as exc:
            self.fail_publication(intent, str(exc))
            return
        except OSError:
            return

        recovering = False
        linked = False
        try:
            if final.exists():
                recovering = prepared.exists() and os.path.samefile(prepared, final)
                if not recovering:
                    raise StorageError("Destination already exists")
                if file_digest(final) != intent["digest"] or file_key(final) != intent["identity"]:
                    self.fail_publication(intent, "Recovered file differs from its publication intent", reserved=True)
                    return
            elif job:
                if not job["healthy"]:
                    return
                if job["revision"] != job["current"]:
                    raise StorageError("Input revision changed before publication")
                self.source_file(json.loads(job["plan"])["inputs"][0], config)

            with self.db.connect(write=True) as conn:
                active = conn.execute("SELECT 1 FROM publications WHERE id=? AND state='intent'", (intent["id"],))
                if not active.fetchone():
                    return
                if not prepared.exists() or file_key(prepared) != intent["identity"]:
                    raise StorageError("Prepared result identity changed")
                if recovering:
                    if not os.path.samefile(prepared, final):
                        raise StorageError("Recovered output identity changed")
                else:
                    if job and conn.execute("SELECT revision FROM sources WHERE id=?",
                                            (intent["source"],)).fetchone()[0] != job["revision"]:
                        raise StorageError("Input revision changed before publication")
                    os.link(prepared, final)
                linked = True
                sync_dir(final.parent)
                conn.execute("UPDATE publications SET state='published' WHERE id=?", (intent["id"],))
                conn.execute("UPDATE jobs SET state='done' WHERE id=?", (intent["job"],))
                conn.execute("UPDATE attempts SET state='done', ended=? WHERE job=? AND state='publishing'",
                             (time.time(), intent["job"]))
                conn.execute("UPDATE sources SET disposition='published' WHERE id=?", (intent["source"],))
        except (OSError, StorageError) as exc:
            if linked:
                return  # Keep both names so restart can finish the durable intent.
            message = str(exc) if isinstance(exc, StorageError) else "Atomic publication failed"
            self.fail_publication(intent, message)
        prepared.unlink(missing_ok=True)
