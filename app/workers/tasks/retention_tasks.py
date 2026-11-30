"""Automated database retention and storage cleanup.

Prunes aged rows from high-growth tables directly to maintain database size
under Supabase free-tier storage limits (500 MB).
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import settings
from app.core.database import db
from app.workers.celery_app import _run_sync, app
from app.workers.tasks.flow_tasks import async_execute, get_broadcaster

logger = logging.getLogger("retention.tasks")
logger.setLevel(logging.INFO)


@app.task(name="flow.automated_retention_cleanup")
def automated_retention_cleanup():
    """Run scheduled retention cleanup across operational database tables."""
    return _run_sync(_automated_retention_cleanup_async())


async def _automated_retention_cleanup_async(
    allowed_ids_by_table: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    if not getattr(settings, "RETENTION_CLEANUP_ENABLED", True):
        logger.info("[Retention] Cleanup disabled by configuration.")
        return {"status": "disabled"}

    now = datetime.now(UTC)
    results: dict[str, Any] = {}

    audit_days = max(1, int(getattr(settings, "RETENTION_AUDIT_LOG_DAYS", 14)))
    audit_cutoff = (now - timedelta(days=audit_days)).isoformat()

    keepalive_days = max(1, int(getattr(settings, "RETENTION_KEEPALIVE_DAYS", 7)))
    keepalive_cutoff = (now - timedelta(days=keepalive_days)).isoformat()

    hp_days = max(1, int(getattr(settings, "RETENTION_HONEYPOT_DAYS", 30)))
    hp_cutoff = (now - timedelta(days=hp_days)).isoformat()

    # Delivered history and the pending backlog age out at different speeds:
    # pruning delivered rows hard is what keeps a free-tier database inside its
    # size budget, while the backlog must survive long enough to be delivered.
    msg_days = max(1, int(getattr(settings, "RETENTION_EXFIL_MESSAGE_DAYS", 30)))
    broadcasted_days = max(1, int(getattr(settings, "RETENTION_BROADCASTED_DAYS", msg_days)))
    pending_days = max(1, int(getattr(settings, "RETENTION_PENDING_DAYS", 90)))
    msg_cutoff = (now - timedelta(days=broadcasted_days)).isoformat()
    msg_stale_cutoff = (now - timedelta(days=pending_days)).isoformat()

    max_retention_fetch_limit = 5000
    min_retention_fetch_limit = 100
    configured_batch = int(getattr(settings, "RETENTION_BATCH_SIZE", 1000))
    batch_size = max(min_retention_fetch_limit, min(max_retention_fetch_limit, configured_batch))

    async def _delete_in_batches(
        table_name: str,
        build_query_fn,
        protect_finding_sources: bool = False,
    ) -> int:
        allowed_ids = None
        if allowed_ids_by_table is not None:
            allowed_ids = allowed_ids_by_table.get(table_name, [])
            if not allowed_ids:
                return 0
        deleted_total = 0
        chunk_size = 100  # Avoid HTTP 414 Request-URI Too Large (100 UUIDs ~ 3.7 KB)
        for _ in range(10):  # Bounded to max 10 chunks per invocation to prevent long-running worker stalls
            q = build_query_fn(db.table(table_name).select("id"))
            if allowed_ids is not None:
                q = q.in_("id", allowed_ids[:batch_size])
            q = q.limit(batch_size)
            res = await async_execute(q)
            rows = res.data or []
            if not rows:
                break
            ids = [r["id"] for r in rows if "id" in r]
            if not ids:
                break
            if protect_finding_sources and table_name == "exfiltrated_messages":
                # Findings keep only a pseudonymized excerpt; keep the source
                # message so an operator can still read the actual evidence.
                backed: set[str] = set()
                for i in range(0, len(ids), chunk_size):
                    chunk = ids[i : i + chunk_size]
                    referenced = await async_execute(
                        db.table("finding_evidence")
                        .select("source_id")
                        .eq("source_table", "exfiltrated_messages")
                        .in_("source_id", chunk)
                    )
                    backed.update(
                        str(row["source_id"])
                        for row in (referenced.data or [])
                        if row.get("source_id")
                    )
                ids = [row_id for row_id in ids if row_id not in backed]
                if not ids:
                    break
                # shortcut: held rows at the head can starve later prunes; move
                # this to an SQL NOT EXISTS RPC if pruning volume matters.
            for i in range(0, len(ids), chunk_size):
                chunk = ids[i : i + chunk_size]
                await async_execute(db.table(table_name).delete().in_("id", chunk))
            deleted_total += len(ids)
            if len(ids) < batch_size:
                break
        return deleted_total

    # 1. Audit logs (> 14 days)
    try:
        results["audit_logs"] = await _delete_in_batches(
            "audit_logs", lambda q: q.lt("timestamp", audit_cutoff)
        )
    except Exception as e:
        logger.warning(f"[Retention] audit_logs prune (timestamp) error: {e}")
        try:
            results["audit_logs"] = await _delete_in_batches(
                "audit_logs", lambda q: q.lt("created_at", audit_cutoff)
            )
        except Exception as e2:
            results["audit_logs_error"] = str(e2)

    # 2. Keepalive log (> 7 days)
    try:
        results["keepalive_log"] = await _delete_in_batches(
            "keepalive_log", lambda q: q.lt("created_at", keepalive_cutoff)
        )
    except Exception as e:
        logger.debug(f"[Retention] keepalive_log prune error: {e}")
        results["keepalive_log_error"] = str(e)

    # 3. Honeypot updates:
    #    a) Redirected updates (> 30 days)
    #    b) Unredirected/stale updates (> 60 days) to prevent infinite accumulation
    hp_unredirected_cutoff = (now - timedelta(days=hp_days * 2)).isoformat()
    try:
        del_redirected = await _delete_in_batches(
            "honeypot_updates",
            lambda q: q.lt("received_at", hp_cutoff).not_.is_("redirected_at", "null"),
        )
        del_unredirected = await _delete_in_batches(
            "honeypot_updates",
            lambda q: q.lt("received_at", hp_unredirected_cutoff).is_("redirected_at", "null"),
        )
        results["honeypot_updates"] = del_redirected + del_unredirected
        results["honeypot_updates_unredirected"] = del_unredirected
    except Exception as e:
        logger.debug(f"[Retention] honeypot_updates prune error: {e}")
        results["honeypot_updates_error"] = str(e)

    # 4. Engagement events (expired)
    try:
        results["engagement_events"] = await _delete_in_batches(
            "engagement_events", lambda q: q.lt("expires_at", now.isoformat())
        )
    except Exception as e:
        logger.debug(f"[Retention] engagement_events prune error: {e}")
        results["engagement_events_error"] = str(e)

    # 5. Exfiltrated messages:
    #    a) Broadcasted messages (> 30 days)
    #    b) Stale unbroadcasted/failed messages (> 60 days) to prevent infinite accumulation
    try:
        del_broadcasted = await _delete_in_batches(
            "exfiltrated_messages",
            lambda q: q.eq("broadcast_status", "sent").lt("created_at", msg_cutoff),
            protect_finding_sources=True,
        )
        del_unbroadcasted = await _delete_in_batches(
            "exfiltrated_messages",
            lambda q: q.eq("is_broadcasted", False).lt("created_at", msg_stale_cutoff),
            protect_finding_sources=True,
        )
        results["exfiltrated_messages"] = del_broadcasted + del_unbroadcasted
        results["exfiltrated_messages_stale_unbroadcasted"] = del_unbroadcasted
    except Exception as e:
        logger.debug(f"[Retention] exfiltrated_messages prune error: {e}")
        results["exfiltrated_messages_error"] = str(e)

    total_deleted = sum(v for v in results.values() if isinstance(v, int))
    summary_msg = f"[Retention] Cleaned up {total_deleted} rows: {results}"
    logger.info(summary_msg)

    if total_deleted > 0:
        try:
            from app.core.audit import AuditEvent, AuditLogger
            AuditLogger.log(
                AuditEvent.RETENTION_CLEANUP_COMPLETED,
                details=results,
            )
        except Exception:
            logger.exception("[Retention] cleanup audit event failed")

        try:
            broadcaster = get_broadcaster()
            await broadcaster.send_log(f"🧹 **Retention Cleanup**: Pruned {total_deleted} rows: {results}")
        except Exception as _swallowed:
            logger.debug(f"[suppressed] {_swallowed}")

    return {"status": "complete", "total_deleted": total_deleted, "details": results}
