"""Adaptive throttling: capacity shrinks when Telegram restricts senders."""

from __future__ import annotations

import pytest

from app.workers.tasks.flows import broadcast as b


class _FakeRedis:
    def __init__(self, keys):
        self._keys = keys

    def scan_iter(self, match=None, count=None):
        for key in self._keys:
            if match is None or key.startswith(match.rstrip("*")):
                yield key


def test_restricted_sender_count_counts_matching_keys(monkeypatch):
    fake = _FakeRedis([f"cooldown:bot_restricted:{i}" for i in range(273)])
    monkeypatch.setattr(b, "redis_client", fake)
    b._SENDER_HEALTH_CACHE.update(checked_at=0.0, restricted=0.0)

    assert b._restricted_sender_count(ttl_seconds=0) == 273


def test_restricted_sender_count_is_cached(monkeypatch):
    fake = _FakeRedis([f"cooldown:bot_restricted:{i}" for i in range(5)])
    monkeypatch.setattr(b, "redis_client", fake)
    b._SENDER_HEALTH_CACHE.update(checked_at=0.0, restricted=0.0)

    assert b._restricted_sender_count(ttl_seconds=60) == 5
    monkeypatch.setattr(b, "redis_client", _FakeRedis([]))
    assert b._restricted_sender_count(ttl_seconds=60) == 5  # still cached


def test_restricted_sender_count_survives_redis_errors(monkeypatch):
    class _Broken:
        def scan_iter(self, match=None, count=None):
            raise RuntimeError("redis down")

    monkeypatch.setattr(b, "redis_client", _Broken())
    b._SENDER_HEALTH_CACHE.update(checked_at=0.0, restricted=42.0)

    assert b._restricted_sender_count(ttl_seconds=0) == 42


@pytest.mark.asyncio
async def test_max_parallel_scales_to_bot_count_and_configured_floor(monkeypatch):
    captured = {}

    class _Semaphore:
        def __init__(self, value):
            captured["value"] = value

    class _Broadcaster:
        bot_tokens = ["one", "two", "three"]

    async def _fetch_pending_broadcast_messages(_size, _now_iso):
        return [{"id": "m1", "credential_id": "c1"}]

    async def _gather(*coros, return_exceptions=False):
        for coro in coros:
            coro.close()
        return []

    monkeypatch.setenv("BROADCAST_MAX_PARALLEL_TOPICS", "1")
    monkeypatch.setattr(b.settings, "ENABLE_RAW_MESSAGE_BROADCAST", True)
    monkeypatch.setattr(b.settings, "MONITOR_GROUP_ID", 1)
    monkeypatch.setattr(b, "get_broadcaster", lambda: _Broadcaster())
    monkeypatch.setattr(b, "_fetch_pending_broadcast_messages", _fetch_pending_broadcast_messages)
    monkeypatch.setattr(b, "_restricted_sender_count", lambda: 0)
    monkeypatch.setattr(b.asyncio, "Semaphore", _Semaphore)
    monkeypatch.setattr(b.asyncio, "gather", _gather)
    monkeypatch.setattr(b.redis_client, "get", lambda _key: None)
    monkeypatch.setattr(b.redis_client, "setex", lambda *_args, **_kwargs: None)

    await b._broadcast_logic()

    assert captured["value"] == 3
