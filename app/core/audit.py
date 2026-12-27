"""
Audit logging for security-sensitive operations.
Tracks credential access, token decryption, and security events.
"""
import asyncio
import re
from datetime import UTC, datetime
from typing import Any

from app.core.logger import get_logger

logger = get_logger(__name__)

# Regex that matches Telegram bot token shape (digits:alphanum 35 chars).
# LOGIC-007: was previously permissive (5-15 digits + 20+ chars secret), which
# over-redacted unrelated numeric:alphanum patterns. Real Telegram tokens are
# 8-15 digit bot-id followed by ':' then exactly 35 URL-safe chars.
_TOKEN_RE = re.compile(r'(?<![0-9])\d{8,15}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])')
# Also match tokens embedded in URLs where the colon is URL-encoded as %3A.
_TOKEN_URL_RE = re.compile(r'/bot\d{8,15}(?::|%3A)[A-Za-z0-9_-]{35}/', re.IGNORECASE)


def _redact_details(details: dict) -> dict:
    """
    Return a copy of details with any credential-shaped values scrubbed.
    Replaces raw bot tokens with '<redacted>' before logging or persisting.
    Operates recursively on nested dicts/lists.
    """
    if not details:
        return {}
    return {k: _redact_value(v) for k, v in details.items()}


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return _TOKEN_RE.sub('<redacted>', _TOKEN_URL_RE.sub('/bot<redacted>/', value))
    if isinstance(value, dict):
        return _redact_details(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


class AuditEvent:
    """Security audit event types"""
    TOKEN_DECRYPTED = "token_decrypted"
    CREDENTIAL_ACCESSED = "credential_accessed"
    CREDENTIAL_CREATED = "credential_created"
    CREDENTIAL_UPDATED = "credential_updated"
    TOKEN_VALIDATED = "token_validated"
    TOKEN_REVOKED = "token_revoked"
    BROADCAST_SENT = "broadcast_sent"
    BROADCAST_FAILED = "broadcast.failed"
    BROADCAST_RETRY_REQUESTED = "broadcast.retry_requested"
    SCRAPE_CLASSIFIED = "scrape.classified"
    SCRAPE_STRATEGY_ATTEMPT = "scrape.strategy_attempt"
    CANARY_FLOW_CHECK = "canary.flow_check"
    WEBHOOK_PROBED = "webhook.probed"
    WEBHOOK_TAKEOVER = "webhook.takeover"
    TOPIC_CLOSED = "topic.closed"
    TASK_FAILURE = "task_permanent_failure"
    SCANNER_RUN = "scanner_run"
    RETENTION_CLEANUP_COMPLETED = "retention.cleanup_completed"


class AuditLogger:
    """
    Audit logger for security events.
    Logs to both application logs and optionally to database.

    All details dicts are redacted before logging or persisting — raw bot
    tokens must never appear in audit logs or the audit_logs table.
    """

    _last_missing_table_log_ts: float = 0.0

    @staticmethod
    def log(
        event_type: str,
        credential_id: str | None = None,
        user: str = "system",
        details: dict[str, Any] | None = None,
        success: bool = True
    ):
        """
        Log a security audit event.

        Args:
            event_type: Type of event (use AuditEvent constants)
            credential_id: Associated credential ID if applicable
            user: User/service performing the action
            details: Additional event details (credential-shaped values are redacted)
            success: Whether the operation succeeded
        """
        timestamp = datetime.now(UTC).isoformat()
        safe_details = _redact_details(details or {})

        audit_entry = {
            "timestamp": timestamp,
            "event_type": event_type,
            "credential_id": credential_id,
            "user": user,
            "success": success,
            "details": safe_details,
        }

        # Log to application logger (safe_details already redacted)
        log_level = logger.info if success else logger.warning
        log_msg = f"Audit: {event_type}"
        if credential_id:
            log_msg += f" | cred_id={credential_id}"
        log_msg += f" | user={user} | success={success}"
        if safe_details:
            log_msg += f" | details={safe_details}"
        log_level(log_msg)

        # Optionally persist to DB for compliance
        if AuditLogger._should_persist(event_type):
            # _persist_to_db is sync. If called from an async context, move it
            # to a plain thread so we do not leave an unawaited asyncio task
            # behind when short-lived loops shut down.
            try:
                asyncio.get_running_loop()
                import threading

                threading.Thread(
                    target=AuditLogger._persist_to_db,
                    args=(audit_entry,),
                    daemon=True,
                ).start()
            except RuntimeError:
                # No running loop — sync Celery task, call directly
                try:
                    AuditLogger._persist_to_db(audit_entry)
                except Exception as e:
                    logger.error(f"Failed to persist audit log: {e}")

    @staticmethod
    def _should_persist(event_type: str) -> bool:
        """
        Determine if event should be persisted to database.
        Only persist high-importance events to avoid bloat.

        DATA-002: SCRAPE_STRATEGY_ATTEMPT was dominating audit_logs insertions
        (188 of the last 1000 rows) and driving the table past 350k rows. The
        strategy-attempt evidence remains available via stdout logs where the
        rest of the scraper diagnostics live. Removing it from the persist
        set drops the growth rate significantly without losing operator
        visibility.
        """
        high_importance = [
            AuditEvent.TOKEN_DECRYPTED,
            AuditEvent.TOKEN_REVOKED,
            AuditEvent.CREDENTIAL_CREATED,
            AuditEvent.SCRAPE_CLASSIFIED,
            # AuditEvent.SCRAPE_STRATEGY_ATTEMPT intentionally excluded — see DATA-002 above.
            AuditEvent.BROADCAST_FAILED,
            AuditEvent.BROADCAST_RETRY_REQUESTED,
            AuditEvent.SCANNER_RUN,
            AuditEvent.CANARY_FLOW_CHECK,
            AuditEvent.WEBHOOK_PROBED,
            AuditEvent.WEBHOOK_TAKEOVER,
            AuditEvent.TOPIC_CLOSED,
            AuditEvent.TASK_FAILURE,
            AuditEvent.RETENTION_CLEANUP_COMPLETED,
        ]
        return event_type in high_importance

    @staticmethod
    def _persist_to_db(audit_entry: dict):
        """
        Persist audit log to database (synchronous — run in a thread from async context).
        Writes to the audit_logs table for compliance tracking.
        Failures are logged but never raised — audit must not break the main flow.

        DATA-006: caps the JSON-serialised `details` payload to 8 KB. Any
        overflow is replaced with a marker dict that records what was cut,
        so pathological callers (large scrape evidence blobs, tracebacks
        with local frames) cannot bloat the table.

        Throttles the "audit_logs table missing" error to once per 5 minutes so
        deployments that haven't applied init.sql don't flood stderr.
        """
        try:
            from app.core import database

            details = audit_entry.get("details") or {}
            # DATA-006: cap serialized details to 8 KB.
            try:
                import json as _json

                serialized = _json.dumps(details, default=str)
                if len(serialized) > 8 * 1024:  # 8 KB cap
                    kept_keys = sorted(details.keys())[:20] if isinstance(details, dict) else []
                    details = {
                        "__truncated": True,
                        "original_size_bytes": len(serialized),
                        "kept_keys_sample": kept_keys,
                    }
            except Exception:
                # Serialisation failed — persist a sentinel instead of raising.
                details = {"__truncated": True, "reason": "serialisation_failed"}

            db = database.db
            db.table("audit_logs").insert({
                "event_type":    audit_entry["event_type"],
                "credential_id": audit_entry.get("credential_id"),
                "user_agent":    audit_entry.get("user", "system"),
                "success":       audit_entry.get("success", True),
                "details":       details,
            }).execute()
            # Reset throttle marker on success
            AuditLogger._last_missing_table_log_ts = 0.0
        except Exception as e:
            err = str(e)
            if "audit_logs" in err and ("does not exist" in err or "42P01" in err):
                # Table missing — throttle to once per 5 minutes
                import time as _time
                now = _time.time()
                if now - getattr(AuditLogger, "_last_missing_table_log_ts", 0.0) > 300:
                    logger.error(
                        "Audit DB persist failed — audit_logs table missing. "
                        "Run database/init.sql. Suppressing further occurrences for 5min."
                    )
                    AuditLogger._last_missing_table_log_ts = now
                return
            logger.error(f"Audit DB persist failed for {audit_entry.get('event_type')}: {e}")


# ---------------------------------------------------------------------------
# Convenience wrappers for common audit events
# ---------------------------------------------------------------------------

def audit_token_decryption(credential_id: str, success: bool = True):
    """Audit token decryption event — does NOT log the token itself."""
    AuditLogger.log(
        AuditEvent.TOKEN_DECRYPTED,
        credential_id=credential_id,
        success=success
    )


def audit_credential_access(credential_id: str, operation: str):
    """Audit credential access event."""
    AuditLogger.log(
        AuditEvent.CREDENTIAL_ACCESSED,
        credential_id=credential_id,
        details={"operation": operation}
    )


def audit_scanner_run(
    scanner: str,
    results_count: int,
    success: bool = True,
    staged: int | None = None,
    deduped: int | None = None,
    failed: int | None = None,
):
    """Audit scanner execution with per-run yield metrics."""
    details: dict[str, Any] = {"scanner": scanner, "results": results_count}
    if staged is not None:
        details["staged"] = staged
    if deduped is not None:
        details["deduped"] = deduped
    if failed is not None:
        details["failed"] = failed
    AuditLogger.log(
        AuditEvent.SCANNER_RUN,
        user="celery_worker",
        details=details,
        success=success
    )


def audit_token_validation(token_hash: str, is_valid: bool):
    """Audit token validation — logs full hash, never the raw token."""
    AuditLogger.log(
        AuditEvent.TOKEN_VALIDATED,
        # Use the full hash — truncating to 16 chars was misleadingly weak
        details={"token_hash": token_hash, "is_valid": is_valid}
    )


def audit_broadcast(credential_id: str, message_count: int):
    """Audit message broadcast."""
    AuditLogger.log(
        AuditEvent.BROADCAST_SENT,
        credential_id=credential_id,
        details={"message_count": message_count}
    )
