import json
import os
import re
import time
from pathlib import Path

from stitch_server.config import Settings
from stitch_server.db import Database, encode, set_setting, setting
from stitch_server.storage import StorageError, components, identity, path_key, root_key, usable_root

PROBE_VERSION = 1
KINDS = {".mp4", ".insv", ".insp", ".lrv", ".dng", ".jpg", ".jpeg"}
CAMERA_NAME = re.compile(r"^(?:VID|LRV|IMG)_(\d{8}_\d{6})_(\d{2})_(\d+)$", re.I)


def inventory(root: Path) -> tuple[dict, list[str]]:
    found = {}
    failures: list[str] = []
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=lambda _: failures.append("directory")):
        base = Path(directory)
        dirs[:] = [name for name in dirs if not (base / name).is_symlink() and not (base / name).is_junction()]
        for name in names:
            path = base / name
            kind = path.suffix.lower()
            if kind not in KINDS or path.is_symlink() or path.is_junction():
                continue
            relative = path.relative_to(root).as_posix()
            try:
                components(relative)
                if not path.is_file():
                    failures.append("entry")
                    continue
                found[relative] = (kind[1:], identity(path))
            except (OSError, StorageError):
                failures.append("entry")
    return found, failures


def grouping(found: dict) -> dict:
    groups: dict[tuple[str, str, str], list[str]] = {}
    collisions: dict[str, int] = {}
    for relative in found:
        path = Path(relative)
        key = path_key(relative)
        collisions[key] = collisions.get(key, 0) + 1
        match = CAMERA_NAME.fullmatch(path.stem)
        date, number = (match[1], match[3]) if match else ("", path.stem.casefold())
        groups.setdefault((path.parent.as_posix(), date, number), []).append(relative)
    result = {}
    for relatives in groups.values():
        primaries = [name for name in relatives if found[name][0] not in {"lrv", "dng"}]
        for relative in relatives:
            kind, info = found[relative]
            companions = sorted(name for name in relatives if name != relative)
            if collisions[path_key(relative)] > 1:
                category, reason = "review", "Ambiguous case or Unicode name"
            elif kind in {"lrv", "dng"}:
                category, reason = "companion", "Preview or RAW companion" if primaries else "Unmatched companion"
            elif len(primaries) > 1:
                category, reason = "review", "Ambiguous multi-file group"
            elif not info["size"]:
                category, reason = "review", "Empty input"
            elif kind == "mp4":
                category, reason = "flat_candidate", "Confirm this is an already-viewable flat MP4"
            elif kind in {"insv", "insp"}:
                category, reason = "pending_probe", "Waiting for a compatible SDK probe"
            else:
                category, reason = "review", "Review JPEG projection and origin"
            result[relative] = category, reason, companions
    return result


def scan(db: Database, config: Settings) -> dict:
    now = time.time()
    try:
        root = usable_root(config.input_path)
        root_identity = root_key(root, config.input_marker)
        found, failures = inventory(root)
        if root_key(root, config.input_marker) != root_identity:
            raise StorageError("Storage changed during scan")
    except (OSError, StorageError):
        with db.connect(write=True) as conn:
            conn.execute(
                "INSERT INTO roots VALUES (?, '', 0, 'Input storage unavailable') "
                "ON CONFLICT(id) DO UPDATE SET healthy=0, detail=excluded.detail", (config.storage_id,),
            )
        return {"healthy": False, "seen": 0, "detail": "Input storage unavailable"}

    groups = grouping(found)
    with db.connect(write=True) as conn:
        prior = conn.execute("SELECT * FROM roots WHERE id=?", (config.storage_id,)).fetchone()
        if prior and prior["identity"] and prior["identity"] != root_identity:
            conn.execute("UPDATE roots SET healthy=0, detail=? WHERE id=?",
                         ("Storage identity changed", config.storage_id))
            return {"healthy": False, "seen": 0, "detail": "Storage identity changed"}
        existing = {
            row["path"]: row for row in conn.execute("SELECT * FROM sources WHERE root=?", (config.storage_id,))
        }
        absent = [row for name, row in existing.items() if name not in found and row["availability"] == "present"]
        mass_loss = not config.input_marker and (
            (bool(absent) and not found) or (len(absent) >= 10 and len(absent) * 2 >= len(existing))
        )
        healthy = not (failures or mass_loss)
        detail = "Scan complete" if healthy else "Incomplete scan or possible storage outage"
        conn.execute(
            "INSERT INTO roots VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "identity=excluded.identity, healthy=excluded.healthy, detail=excluded.detail",
            (config.storage_id, root_identity, int(healthy), detail),
        )
        for name, (kind, info) in found.items():
            classification, reason, companions = groups[name]
            previous = existing.get(name)
            group = encode(companions)
            encoded = encode(info)
            if not previous:
                conn.execute(
                    "INSERT INTO sources(root,path,kind,identity,first_seen,last_seen,stable_since,"
                    "classification,reason,companions) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (config.storage_id, name, kind, encoded, now, now, now, classification, reason, group),
                )
            elif previous["identity"] != encoded or json.loads(previous["companions"]) != companions:
                conn.execute(
                    "UPDATE sources SET identity=?, last_seen=?, stable_since=?, revision=revision+1, "
                    "availability='present', classification=?, reason=?, companions=?, evidence=NULL WHERE id=?",
                    (encoded, now, now, classification, reason, group, previous["id"]),
                )
            else:
                if previous["evidence"] and json.loads(previous["evidence"]).get("probe_version") != PROBE_VERSION:
                    conn.execute(
                        "UPDATE sources SET classification=?,reason=?,evidence=NULL WHERE id=?",
                        (classification, reason, previous["id"]),
                    )
                conn.execute(
                    "UPDATE sources SET last_seen=?, availability='present', "
                    "stable_since=CASE WHEN availability='missing' THEN ? ELSE stable_since END WHERE id=?",
                    (now, now, previous["id"]),
                )
        if healthy:
            conn.executemany("UPDATE sources SET availability='missing' WHERE id=?", ((r["id"],) for r in absent))
        old_policy = setting(conn, "last_inventory_policy")
        if healthy and setting(conn, "configured", False) and (
            old_policy != config.policy or setting(conn, "automation_needs_baseline", False)
        ):
            set_setting(conn, "auto_enabled_at", time.time())
            set_setting(conn, "automation_needs_baseline", False)
            set_setting(conn, "last_inventory_policy", config.policy)
    return {"healthy": healthy, "seen": len(found), "detail": detail}


def source_view(row, stable_seconds: int, healthy: bool) -> dict:
    info = json.loads(row["identity"])
    return {
        **dict(row),
        "identity": info,
        "companions": json.loads(row["companions"]),
        "evidence": json.loads(row["evidence"]) if row["evidence"] else None,
        "ready": healthy and row["availability"] == "present" and info["size"] > 0
        and time.time() - row["stable_since"] >= stable_seconds,
    }


def setup_complete(db: Database) -> bool:
    with db.connect() as conn:
        return setting(conn, "configured", False)
