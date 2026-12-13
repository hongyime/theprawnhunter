import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api.routers import health
from app.core.db_retry import DatabaseHealth


@pytest.fixture
def healthy_dependencies(monkeypatch):
    calls = {}

    def probe(name):
        calls[name] = threading.get_ident()
        return True

    monkeypatch.setattr(DatabaseHealth, "check_connection", lambda: probe("database"))
    redis_client = MagicMock()
    redis_client.__enter__.return_value = redis_client
    redis_client.ping.side_effect = lambda: probe("redis")
    monkeypatch.setattr("redis.from_url", lambda *args, **kwargs: redis_client)

    response = SimpleNamespace(status_code=200)
    sync_client = MagicMock()
    sync_client.__enter__.return_value = sync_client
    sync_client.get.return_value = response
    monkeypatch.setattr("httpx.Client", lambda *args, **kwargs: sync_client)
    async_client = MagicMock()
    async_client.__aenter__ = AsyncMock(return_value=async_client)
    async_client.__aexit__ = AsyncMock(return_value=False)
    async_client.get = AsyncMock(return_value=response)
    monkeypatch.setattr("httpx.AsyncClient", lambda *args, **kwargs: async_client)
    return calls


@pytest.mark.asyncio
async def test_detailed_health_keeps_sync_probes_off_event_loop(healthy_dependencies):
    loop_thread = threading.get_ident()
    result = await health.detailed_health()

    assert result == {
        "status": "healthy",
        "checks": {
            "database": {"status": "healthy"},
            "redis": {"status": "healthy"},
            "telegram_bot": {"status": "healthy"},
        },
    }
    assert set(healthy_dependencies) == {"database", "redis"}
    assert all(thread != loop_thread for thread in healthy_dependencies.values())


@pytest.fixture
def probe_pool(monkeypatch):
    with ThreadPoolExecutor(max_workers=3) as executor:
        monkeypatch.setattr(health, "_health_probe_executor", executor)
        monkeypatch.setattr(health, "_health_probe_futures", {})
        yield


@pytest.mark.asyncio
async def test_slow_probe_is_bounded_shared_and_recovers(monkeypatch, probe_pool):
    monkeypatch.setattr(health, "_HEALTH_PROBE_TIMEOUT_SECONDS", 0.1)
    release = threading.Event()
    calls = []

    def blocked_database():
        calls.append(threading.get_ident())
        release.wait(10)

    try:
        results = await asyncio.gather(
            health._run_health_probe("database", blocked_database),
            health._run_health_probe("database", blocked_database),
        )
        assert results == [{"status": "unhealthy", "error": "timeout"}] * 2
        assert len(calls) == 1
        assert (await health.health_check())["status"] == "healthy"
    finally:
        release.set()
        future = health._health_probe_futures.get("database")
        if future is not None:
            await asyncio.wrap_future(future)

    assert await health._run_health_probe("database", lambda: True) == {"status": "healthy"}


@pytest.mark.asyncio
async def test_consume_probe_exception_retrieves_late_failure_and_ignores_cancelled():
    loop = asyncio.get_running_loop()
    failed = loop.create_future()
    failed.set_exception(RuntimeError("private"))
    health._consume_probe_exception(failed)
    assert isinstance(failed.exception(), RuntimeError)

    cancelled = loop.create_future()
    cancelled.cancel()
    health._consume_probe_exception(cancelled)


@pytest.mark.asyncio
async def test_detailed_health_reports_dependency_failure_without_secrets(
    monkeypatch, healthy_dependencies, probe_pool
):
    def failing_database():
        raise RuntimeError("private database connection secret")

    monkeypatch.setattr(DatabaseHealth, "check_connection", failing_database)
    with pytest.raises(HTTPException) as failure:
        await health.detailed_health()

    assert failure.value.status_code == 503
    assert failure.value.detail == {
        "status": "degraded",
        "checks": {
            "database": {"status": "unhealthy", "error": "connection_failed"},
            "redis": {"status": "healthy"},
            "telegram_bot": {"status": "healthy"},
        },
    }


def test_queue_health_exposes_delivery_latency(monkeypatch):
    class _FakeRedis:
        def llen(self, _key):
            return 0

        def lrange(self, key, start, stop):
            values = {
                "queue_monitor:broadcast:delivery_latency_seconds": ["4.2", "7.5"],
            }.get(key, [])
            return values[start:stop + 1]

        def delete(self, _key):
            return 0

    monkeypatch.setattr("redis.from_url", lambda *_args, **_kwargs: _FakeRedis())

    result = health.get_queue_health()

    assert result["delivery_latency"]["status"] == "ok"
    assert result["delivery_latency"]["sample_size"] == 2
    assert result["delivery_latency"]["max_seconds"] == 7.5


def test_failure_summary_survives_audit_query_failure(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("private")

    monkeypatch.setattr(health, "_recent_audit_rows", boom)
    result = health._failure_summary(datetime.now(UTC))
    assert result["broadcast_failures"]["error"] == "audit_query_failed"
    assert result["scrape_terminal_reasons"]["error"] == "audit_query_failed"


def test_canary_status_survives_audit_query_failure(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("private")

    from app.core.config import settings

    # _canary_status short-circuits to "disabled" when no canary is configured;
    # CI has no CANARY_CREDENTIAL_ID, local .env does. Pin it so the audit
    # failure path is actually exercised everywhere.
    monkeypatch.setattr(settings, "CANARY_CREDENTIAL_ID", "canary-test-id", raising=False)
    monkeypatch.setattr(health, "_latest_audit_row", boom)
    assert health._canary_status(datetime.now(UTC)) == {
        "status": "unknown",
        "error": "audit_query_failed",
    }


# ============================================================================
# Do Now Item 3: Contract test for operational alert predicate
# ============================================================================

def test_operational_alert_true_when_count_exceeds_threshold(monkeypatch):
    """When a reason count >= threshold, alert is True and status is degraded."""
    from datetime import UTC, datetime

    from app.api.routers.health import _failure_summary

    # The function looks for details.reason, not metadata.reason
    # Broadcast failures: count by reason in details
    monkeypatch.setattr(health, "_recent_audit_rows", lambda event, since: [
        {"event_type": "broadcast_failed", "details": {"reason": "empty_content"}, "created_at": datetime.now(UTC).isoformat()},
    ] * 30)  # 30 empty_content > threshold 5

    result = _failure_summary(datetime.now(UTC))

    # Alert must be True when count >= threshold
    assert result["broadcast_failures"]["alert"] is True
    assert result["broadcast_failures"]["by_reason"]["empty_content"] == 30

    # For scrape terminal - need SCRAPE_CLASSIFIED event with terminal reason
    monkeypatch.setattr(health, "_recent_audit_rows", lambda event, since: [
        {"event_type": "scrape_classified", "details": {"reason": "timeout"}, "created_at": datetime.now(UTC).isoformat()},
    ] * 108)  # 108 > threshold 10

    result = _failure_summary(datetime.now(UTC))
    assert result["scrape_terminal_reasons"]["alert"] is True
    assert result["scrape_terminal_reasons"]["by_reason"]["timeout"] == 108


def test_operational_alert_false_when_count_below_threshold(monkeypatch):
    """When a reason count < threshold, alert is False."""
    from datetime import UTC, datetime

    from app.api.routers.health import _failure_summary

    # 4 empty_content < threshold 5
    monkeypatch.setattr(health, "_recent_audit_rows", lambda event, since: [
        {"event_type": "broadcast_failed", "details": {"reason": "empty_content"}, "created_at": datetime.now(UTC).isoformat()},
    ] * 4)

    result = _failure_summary(datetime.now(UTC))
    assert result["broadcast_failures"]["alert"] is False
    assert result["broadcast_failures"]["by_reason"]["empty_content"] == 4


def test_thresholds_are_5_and_10():
    """Verify thresholds are not raised."""
    from app.core.config import settings

    assert settings.BROADCAST_FAILURE_ALERT_THRESHOLD == 5
    assert settings.SCRAPE_REASON_ALERT_THRESHOLD == 10


def test_scanner_yield_verdict_flags_dead_and_silent_lanes():
    from app.workers.tasks.flows.health import (
        SCANNER_YIELD_EXPECTED,
        _scanner_yield_verdict,
    )

    rows = [{"details": {"scanner": name, "results": 3}} for name in SCANNER_YIELD_EXPECTED]
    healthy = _scanner_yield_verdict(rows)
    assert healthy["healthy"] is True and healthy["dead"] == []

    zeroed = [
        {"details": {"scanner": name, "results": (0 if name == "github" else 1)}}
        for name in SCANNER_YIELD_EXPECTED
    ]
    verdict = _scanner_yield_verdict(zeroed)
    assert verdict["healthy"] is False
    assert verdict["dead"] == ["github"]
    assert "never ran" not in verdict["detail"]

    silent = _scanner_yield_verdict([])
    assert silent["healthy"] is False
    assert silent["dead"] == list(SCANNER_YIELD_EXPECTED)
    assert "never ran" in silent["detail"]
