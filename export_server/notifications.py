import os
import time
from urllib.parse import urlparse

import httpx

from export_server.db import Database


def notify(db: Database, transport: httpx.BaseTransport | None = None) -> None:
    url = os.environ.get("EXPORT360_NOTIFICATION_URL", "")
    endpoint = urlparse(url)
    loopback = endpoint.scheme == "http" and endpoint.hostname in {"127.0.0.1", "::1", "localhost"}
    if not (loopback or endpoint.scheme == "https") or not endpoint.hostname or endpoint.username or endpoint.password:
        return
    now = time.time()
    with db.connect(write=True) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO notifications(batch,next_run) SELECT DISTINCT j.batch,? FROM jobs j "
            "WHERE j.action!='probe' AND NOT EXISTS (SELECT 1 FROM jobs other WHERE other.batch=j.batch "
            "AND other.state IN ('queued','running','validating','publishing'))", (now,),
        )
        due = conn.execute(
            "SELECT batch FROM notifications WHERE next_run<=? AND state IN ('pending','retry') "
            "ORDER BY next_run LIMIT 1", (now,),
        ).fetchone()
        if not due:
            return
        batch = due["batch"]
        counts = {row["state"]: row["total"] for row in conn.execute(
            "SELECT state,count(*) total FROM jobs WHERE batch=? GROUP BY state", (batch,),
        )}
    header = {"Idempotency-Key": batch}
    if token := os.environ.get("EXPORT360_NOTIFICATION_TOKEN"):
        header["Authorization"] = "Bearer " + token
    delivered = False
    try:
        with httpx.Client(timeout=8, transport=transport) as client:
            response = client.post(url, headers=header, json={
                "event": "stitch.batch.finished", "batch": batch, "counts": counts,
            })
            delivered = response.is_success
    except httpx.HTTPError:
        pass
    with db.connect(write=True) as conn:
        conn.execute(
            "UPDATE notifications SET attempts=attempts+1,state=?,next_run=?+min(300,10*(attempts+1)) WHERE batch=?",
            ("delivered" if delivered else "retry", now, batch),
        )
