import asyncio
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from export_server.catalog import PROBE_VERSION
from export_server.config import Settings
from export_server.db import encode, set_setting, setting
from export_server.media import MediaError, decode, duration, probe, spherical, streams, validate_flat
from export_server.queue import Conflict, token_hash
from export_server.storage import (
    BUFFER,
    StorageError,
    file_digest,
    file_key,
    reserve,
    root_key,
    safe_path,
    sync_dir,
    usable_root,
    validate_layout,
)


def save_settings(controller, values: Settings):
    previous = controller.settings()
    next_config = Settings.model_validate({**values.model_dump(), **controller.external})
    storage_keys = ("input_path", "output_path", "staging_path", "shared_staging_path", "storage_id", "staging_id", "input_marker")
    moved = any(getattr(previous, key) != getattr(next_config, key) for key in storage_keys)
    if all((next_config.input_path, next_config.output_path, next_config.staging_path)):
        try:
            roots = tuple(usable_root(getattr(next_config, f"{role}_path")) for role in ("input", "output", "staging"))
        except (StorageError, OSError):
            pass  # Keep configuration editable when a mount is offline.
        else:
            shared = None
            if next_config.shared_staging_path:
                try:
                    shared = usable_root(next_config.shared_staging_path)
                except (StorageError, OSError):
                    pass
            input_root, output_root, private_stage = roots
            validate_layout(input_root, output_root, private_stage, shared)
    with controller.db.connect(write=True) as conn:
        controller.queue.target_exists(conn, next_config.default_worker, local_enabled=next_config.local_worker)
        if moved and conn.execute(
            "SELECT 1 FROM jobs WHERE state IN ('queued','running','validating','publishing') "
            "UNION ALL SELECT 1 FROM publications WHERE state='intent' LIMIT 1"
        ).fetchone():
            raise Conflict("Cancel or finish outstanding jobs before changing storage paths")
        if moved and conn.execute(
            "SELECT 1 FROM publications WHERE state IN ('published','intent')"
        ).fetchone() and previous.output_path != next_config.output_path:
            raise Conflict("Use the documented offline procedure to move a library with published assets")
        if moved:
            conn.execute("UPDATE roots SET healthy=0,detail='Awaiting scan after settings change'")
        if moved or previous.policy != next_config.policy or not setting(conn, "configured", False):
            set_setting(conn, "automation_needs_baseline", True)
        set_setting(conn, "values", {k: v for k, v in values.model_dump().items() if k not in controller.external})
        set_setting(conn, "configured", True)
    controller.last_scan = 0


def schedule(controller, config: Settings):
    if config.policy == "manual" or not config.input_path:
        return
    now = time.time()
    window = 0.0
    schedule_date = None
    if config.policy == "scheduled":
        zone = ZoneInfo(config.schedule_zone)
        local = datetime.fromtimestamp(now, zone)
        hour, minute = map(int, config.schedule_at.split(":"))
        scheduled = local.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
        roundtrip = scheduled.astimezone(ZoneInfo("UTC")).astimezone(zone)
        if (roundtrip.hour, roundtrip.minute) == (hour, minute):
            slot = scheduled.timestamp()
            if controller.started < slot <= now < slot + 60:
                window = slot
                schedule_date = scheduled.date().isoformat()
    with controller.db.connect() as conn:
        if not setting(conn, "configured", False) or setting(conn, "queue_mode", "running") != "running":
            return
        if (setting(conn, "automation_needs_baseline", True)
                or setting(conn, "last_inventory_policy") != config.policy):
            return
        enabled = setting(conn, "auto_enabled_at", controller.started)
        if config.policy == "scheduled" and schedule_date == setting(conn, "last_schedule_date"):
            window = 0
        cutoff = now - (config.stable_seconds + (config.delay_seconds if config.policy == "delayed" else 0))
        candidate_sql = """
            SELECT s.id FROM sources s JOIN roots r ON r.id=s.root
            WHERE s.root=? AND s.availability='present' AND s.disposition='pending' AND r.healthy=1
            AND s.first_seen>=? AND s.stable_since<=? AND
            NOT EXISTS (SELECT 1 FROM jobs j WHERE j.source=s.id AND j.revision=s.revision AND j.action
            %s) AND s.classification %s ORDER BY s.id LIMIT 500
        """
        params = (config.storage_id, enabled, cutoff)
        pending = conn.execute(
            candidate_sql % ("='probe' AND json_extract(j.plan,'$.probe_version')=?", "='pending_probe'"),
            (*params, PROBE_VERSION),
        ).fetchall()
        ready = (
            conn.execute(candidate_sql % ("!='probe'", "IN ('sphere_video','sphere_photo')"), params).fetchall()
            if config.policy != "scheduled" or window else []
        )
    if pending:
        controller.queue.enqueue([row[0] for row in pending], config, "any", action="probe")
    if ready:
        controller.scan()
        controller.queue.enqueue([row[0] for row in ready], config, config.default_worker, earliest_stable=cutoff)
    if window:
        with controller.db.connect(write=True) as conn:
            set_setting(conn, "last_schedule_date", schedule_date)


def cleanup(controller, config: Settings) -> None:
    cutoff = time.time() - 180
    with controller.db.connect() as conn:
        finished = conn.execute(
            "SELECT a.id FROM attempts a WHERE a.ended<? AND a.state IN ('canceled','failed','done')",
            (cutoff,),
        ).fetchall()
        intents = {row[0] for row in conn.execute("SELECT stage FROM publications WHERE state='intent'")}
    ids = {row["id"] for row in finished}
    roots = [controller.queue.scratch]
    for raw in [config.staging_path, config.shared_staging_path]:
        try:
            root = usable_root(raw)
            if root not in roots:
                roots.append(root)
        except (OSError, StorageError):
            pass
    for root in roots:
        try:
            for path in root.iterdir():
                match = re.fullmatch(r"(?:worker-|publish-)?([0-9a-f]{32})\.(?:mp4|jpg|tmp)", path.name)
                if match and match[1] in ids and path.name not in intents:
                    if stat.S_ISREG(path.lstat().st_mode):
                        path.unlink(missing_ok=True)
        except OSError:
            continue


def immich_config() -> tuple[str, str, str] | None:
    url, key, library = (os.environ.get(f"EXPORT360_IMMICH_{item}", "") for item in ("URL", "KEY", "LIBRARY"))
    parsed = urlparse(url)
    local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not ((parsed.scheme == "https" and parsed.hostname) or local_http) or parsed.username or parsed.password:
        return None
    if parsed.query or parsed.fragment or not key or not re.fullmatch(r"[a-fA-F0-9-]{36}", library):
        return None
    return url.rstrip("/"), key, library


def immich_tick(controller, transport: httpx.BaseTransport | None = None) -> None:
    config = immich_config()
    if not config:
        return
    now = time.time()
    with controller.db.connect(write=True) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO immich_scans(batch,state,next_run,updated) "
            "SELECT j.batch,'pending',?,? FROM jobs j JOIN publications p ON p.job=j.id "
            "WHERE p.state='published' AND NOT EXISTS (SELECT 1 FROM jobs other WHERE other.batch=j.batch "
            "AND other.state IN ('queued','running','validating','publishing')) GROUP BY j.batch",
            (now + 5, now),
        )
        due = conn.execute(
            "SELECT batch FROM immich_scans WHERE state IN ('pending','retry') AND next_run<=?", (now,)
        ).fetchall()
    if not due:
        return
    url, key, library = config
    ok = False
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            response = client.post(f"{url}/api/libraries/{library}/scan", headers={"x-api-key": key})
            ok = response.is_success
    except httpx.HTTPError:
        pass
    with controller.db.connect(write=True) as conn:
        conn.executemany(
            "UPDATE immich_scans SET state=?,attempts=attempts+1,next_run=?+min(300,10*(attempts+1)),updated=? "
            "WHERE batch=?", [("requested" if ok else "retry", now, now, row["batch"]) for row in due],
        )


def maintenance(controller):
    now = time.monotonic()
    if now - controller.last_cleanup > 30:
        cleanup(controller, controller.settings())
        controller.last_cleanup = now
    immich_tick(controller)
    from export_server.notifications import notify
    notify(controller.db)


def manual_validation(path: Path, kind: str) -> dict:
    if kind == "flat":
        return validate_flat(path)
    info = probe(path)
    video = streams(info, "video")
    if len(video) != 1 or video[0].get("width") != (video[0].get("height") or 0) * 2:
        raise MediaError("Manual panorama must have one 2:1 image or video stream")
    if kind == "sphere_video":
        if not spherical(info) or not video[0].get("width"):
            raise MediaError("Manual panorama video requires equirectangular projection tags")
        decode(path, duration(video[0], info))
    elif kind == "sphere_photo":
        from export_server.sdk import exif

        tags = exif(path, ["XMP-GPano:ProjectionType", "XMP-GPano:FullPanoWidthPixels",
                           "XMP-GPano:FullPanoHeightPixels"])
        if (video[0].get("codec_name") != "mjpeg" or tags.get("XMP-GPano:ProjectionType") != "equirectangular"
            or tags.get("XMP-GPano:FullPanoWidthPixels") != video[0]["width"]
            or tags.get("XMP-GPano:FullPanoHeightPixels") != video[0]["height"]):
            raise MediaError("Manual panorama photo requires matching equirectangular GPano tags")
        decode(path)
    else:
        raise MediaError("Select the intended output projection")
    return {"projection": "equirectangular", "width": video[0]["width"], "height": video[0]["height"]}


def manual_record(controller, source_id: int, relative: str, kind: str, source_file: Path, *, adopt: bool,
                  expected_config: Settings) -> dict:
    config = controller.settings()
    if config != expected_config:
        raise Conflict("Settings changed while preparing the manual export")
    input_root, dest, stage = map(usable_root, (config.input_path, config.output_path, config.staging_path))
    validate_layout(input_root, dest, stage)
    extension = Path(relative).suffix.lower()
    if extension not in ({".jpg", ".jpeg"} if kind == "sphere_photo" else {".mp4"}):
        raise Conflict("File extension must match the intended media type")
    current = file_key(source_file)
    size = source_file.stat().st_size
    if not 0 < size <= config.max_bytes:
        raise Conflict("Manual file length exceeds the configured limit")
    digest = file_digest(source_file)
    details = manual_validation(source_file, kind)
    if file_key(source_file) != current or file_digest(source_file) != digest:
        raise Conflict("Manual file changed during validation")
    from export_server.storage import path_key
    with controller.db.connect(write=True) as conn:
        source = conn.execute("SELECT * FROM sources WHERE id=? AND root=?", (source_id, config.storage_id)).fetchone()
        if not source or not setting(conn, "configured", False):
            raise Conflict("Select a catalog recording after setup")
        if conn.execute(
            "SELECT 1 FROM jobs WHERE source=? AND state IN ('queued','running','validating','publishing')",
            (source_id,),
        ).fetchone():
            raise Conflict("Cancel active work for this recording first")
        key = path_key(relative)
        if conn.execute("SELECT 1 FROM publications WHERE path_key=? OR source=?", (key, source_id)).fetchone():
            raise Conflict("An output is already registered for this path or recording")
        destination = safe_path(dest, relative)
        if adopt:
            if destination != source_file or file_key(destination) != current:
                raise Conflict("Adopted file changed during validation")
        elif destination.exists():
            raise Conflict("Destination exists. Select Adopt or resolve the conflict")
        conn.execute(
            "INSERT INTO publications(source,revision,path,path_key,stage,digest,bytes,state,ownership,identity,"
            "created,media_info) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (source_id, source["revision"], relative, key, None if adopt else source_file.name,
             digest, size, "published" if adopt else "intent", "adopted" if adopt else "manual", current,
             time.time(), encode(details)),
        )
        conn.execute("UPDATE sources SET disposition=? WHERE id=?",
                     ("published" if adopt else "manual_pending", source_id))
    return {"output": relative, "state": "published" if adopt else "publishing"}


class Adopt(BaseModel):
    source: int
    path: str = Field(max_length=1024)
    kind: str = Field(max_length=30)


class Preview(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class Remove(BaseModel):
    token: str = Field(min_length=32, max_length=100)


def removable(conn, config: Settings, source_id: int):
    row = conn.execute(
        "SELECT p.*,s.path original,r.identity root_identity,r.healthy FROM publications p "
        "JOIN sources s ON s.id=p.source JOIN roots r ON r.id=s.root WHERE s.id=? AND s.root=? "
        "AND s.availability='missing' AND p.state='published' AND p.ownership='managed'",
        (source_id, config.storage_id),
    ).fetchone()
    if not row or not row["healthy"]:
        raise Conflict("Managed output requires a healthy scan confirming the source is missing")
    root = usable_root(config.input_path)
    if root_key(root, config.input_marker) != row["root_identity"] or safe_path(root, row["original"]).exists():
        raise Conflict("Original absence could not be verified")
    output = safe_path(usable_root(config.output_path), row["path"])
    if file_key(output) != row["identity"] or output.stat().st_size != row["bytes"] or file_digest(output) != row["digest"]:
        raise Conflict("Managed output identity changed")
    return row, output


def install_routes(app, get_controller, auth):
    @app.post("/api/manual/adopt", dependencies=auth)
    def adopt(body: Adopt):
        controller = get_controller()
        config = controller.settings()
        path = safe_path(usable_root(config.output_path), body.path)
        try:
            return manual_record(controller, body.source, body.path, body.kind, path, adopt=True,
                                 expected_config=config)
        except (OSError, MediaError) as exc:
            raise Conflict(str(exc) if isinstance(exc, MediaError) else "Adoption file is unavailable") from exc

    @app.post("/api/manual/upload/{source_id}", dependencies=auth)
    async def upload(source_id: int, request: Request):
        controller = get_controller()
        config = controller.settings()
        stage = await run_in_threadpool(usable_root, config.staging_path)
        raw = request.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,14}", raw):
            raise HTTPException(411, "Content-Length is required for multipart uploads")
        length = int(raw)
        if not 0 < length <= config.max_bytes + 32 * 1024:
            raise HTTPException(413, "Manual upload exceeds the configured limit")
        if controller.shutdown_requested.is_set() or controller.manual_upload.locked():
            raise HTTPException(409, "Wait for the current upload or resume the controller")
        await run_in_threadpool(reserve, Path(tempfile.gettempdir()), length)
        await run_in_threadpool(reserve, stage, length)
        target = None
        keep = False
        try:
            async with controller.manual_upload, asyncio.timeout(3600):
                async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
                    asset = form.get("file")
                    kind, relative = form.get("kind"), form.get("path")
                    if not isinstance(asset, UploadFile) or not isinstance(kind, str) or not isinstance(relative, str):
                        raise HTTPException(422, "File, output path and projection are required")
                    if not asset.size or asset.size > config.max_bytes:
                        raise HTTPException(413, "Manual file exceeds the configured limit")
                    suffix = Path(relative).suffix.lower()
                    if suffix not in {".jpg", ".jpeg", ".mp4"}:
                        raise Conflict("Select an MP4 or JPEG output filename")
                    target = stage / f"manual-{secrets.token_hex(16)}{suffix}"

                    def spool():
                        assert target is not None
                        with target.open("xb") as output:
                            shutil.copyfileobj(asset.file, output, BUFFER)
                            output.flush()
                            os.fsync(output.fileno())
                        sync_dir(stage)
                        return manual_record(controller, source_id, relative, kind, target, adopt=False,
                                             expected_config=config)

                    result = await run_in_threadpool(spool)
                    keep = True
                    return result
        except TimeoutError as exc:
            raise HTTPException(408, "Manual upload timed out") from exc
        except (OSError, MediaError) as exc:
            raise Conflict(str(exc) if isinstance(exc, MediaError) else "Upload storage is unavailable") from exc
        finally:
            if target and not keep:
                target.unlink(missing_ok=True)

    @app.post("/api/removals/preview", dependencies=auth)
    def preview(body: Preview):
        controller = get_controller()
        config = controller.settings()
        if not controller.scan().get("healthy"):
            raise Conflict("A complete healthy scan is required")
        found = []
        token = secrets.token_urlsafe(32)
        with controller.db.connect(write=True) as conn:
            for source_id in dict.fromkeys(body.ids):
                try:
                    row, _ = removable(conn, config, source_id)
                except (OSError, StorageError) as exc:
                    raise Conflict("Source absence or output identity could not be verified") from exc
                found.append({"source": source_id, "path": row["path"], "publication": row["id"]})
            conn.execute("DELETE FROM removal_previews WHERE expires<?", (time.time(),))
            conn.execute("INSERT INTO removal_previews VALUES (?,?,?)", (token_hash(token), encode(found), time.time() + 300))
        return {"token": token, "outputs": found}

    @app.post("/api/removals/confirm", dependencies=auth)
    def remove(body: Remove):
        controller = get_controller()
        config = controller.settings()
        if not controller.scan().get("healthy"):
            raise Conflict("A complete healthy scan is required")
        with controller.db.connect(write=True) as conn:
            preview_row = conn.execute("DELETE FROM removal_previews WHERE token_hash=? AND expires>? RETURNING outputs",
                                       (token_hash(body.token), time.time())).fetchone()
        if not preview_row:
            raise Conflict("Removal confirmation expired or was already consumed")
        removed, conflicts = [], []
        for candidate in json.loads(preview_row["outputs"]):
            with controller.db.connect(write=True) as conn:
                try:
                    row, path = removable(conn, config, candidate["source"])
                    if row["id"] != candidate["publication"]:
                        raise Conflict("Output changed after preview")
                    path.unlink()
                except (Conflict, OSError, StorageError):
                    conflicts.append(candidate["path"])
                    continue
                conn.execute("UPDATE publications SET state='removed',removed=? WHERE id=?", (time.time(), row["id"]))
                conn.execute("UPDATE sources SET disposition='removed' WHERE id=?", (candidate["source"],))
                removed.append(row["path"])
        return {"removed": removed, "conflicts": conflicts}

    @app.get("/api/immich", dependencies=auth)
    def immich_status():
        controller = get_controller()
        with controller.db.connect() as conn:
            rows = conn.execute("SELECT * FROM immich_scans ORDER BY updated DESC LIMIT 100").fetchall()
        return {"enabled": immich_config() is not None, "items": [dict(row) for row in rows]}

    @app.post("/api/immich/retry", dependencies=auth)
    def immich_retry():
        controller = get_controller()
        with controller.db.connect(write=True) as conn:
            changed = conn.execute("UPDATE immich_scans SET next_run=? WHERE state='retry'", (time.time(),)).rowcount
        return {"changed": changed}
