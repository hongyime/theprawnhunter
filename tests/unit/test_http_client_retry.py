"""Tests for retry_with_backoff — retry policy, delays, and fail-fast rules."""
import asyncio

import httpx
import pytest

from app.utils import http_client
from app.utils.http_client import retry_with_backoff


def _status_error(code, headers=None):
    request = httpx.Request("GET", "https://example.com")
    response = httpx.Response(code, headers=headers or {}, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []

    async def fake_sleep(seconds):
        recorded.append(seconds)

    monkeypatch.setattr(http_client.asyncio, "sleep", fake_sleep)
    return recorded


def test_success_first_try_does_not_sleep(sleeps):
    async def func():
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert sleeps == []


def test_429_uses_retry_after_header(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        if calls["n"] == 1:
            raise _status_error(429, {"Retry-After": "1"})
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert calls["n"] == 2
    assert sleeps == [1]


def test_429_without_header_uses_initial_delay(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        if calls["n"] == 1:
            raise _status_error(429)
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert sleeps == [2]


def test_500_is_retried(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        if calls["n"] == 1:
            raise _status_error(503)
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert sleeps == [2]


def test_non_429_client_error_fails_fast(sleeps):
    async def func():
        raise _status_error(403)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(retry_with_backoff(func))
    assert sleeps == []


def test_network_error_is_retried(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("connection refused")
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert sleeps == [2]


def test_timeout_is_retried(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("timed out")
        return "ok"

    assert asyncio.run(retry_with_backoff(func)) == "ok"
    assert sleeps == [2]


def test_exhaustion_returns_none_with_exponential_delays(sleeps):
    calls = {"n": 0}

    async def func():
        calls["n"] += 1
        raise _status_error(500)

    result = asyncio.run(
        retry_with_backoff(func, max_retries=2, initial_delay=1, backoff_factor=2)
    )

    assert result is None
    assert calls["n"] == 3
    assert sleeps == [1, 2, 4]
