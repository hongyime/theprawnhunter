"""Opt-in, read-only connectivity probes for external scanner providers."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.live]

TIMEOUT_PER_SCANNER = 45


async def _run_with_timeout(
    name: str,
    operation: Callable[[], Awaitable[object]],
    timeout: int = TIMEOUT_PER_SCANNER,
) -> object:
    try:
        return await asyncio.wait_for(operation(), timeout=timeout)
    except TimeoutError:
        pytest.fail(f"{name} timed out after {timeout}s")
    except Exception as exc:
        pytest.fail(f"{name} failed: {exc}")


def _assert_success_result(name: str, result: object) -> None:
    assert isinstance(result, str), f"{name} returned an unexpected result: {result!r}"
    normalized = result.lower()
    failure_markers = (
        "error",
        "failed",
        "paused",
        "cooldown",
        "exhausted",
        "limit reached",
        "skipped",
    )
    assert not any(marker in normalized for marker in failure_markers), (
        f"{name} did not complete a healthy provider probe: {result}"
    )


@pytest.mark.asyncio
async def test_all_configured_scanners_are_reachable(monkeypatch):
    if os.getenv("RUN_LIVE_SCANNER_TESTS") != "1":
        pytest.skip("set RUN_LIVE_SCANNER_TESTS=1 to enable external scanner probes")

    from app.workers.tasks.scanners.providers import bitbucket as _bitbucket_tasks
    from app.workers.tasks.scanners.providers import github as _github_tasks
    from app.workers.tasks.scanners.providers import github_gist as _gist_tasks
    from app.workers.tasks.scanners.providers import grepapp as _grepapp_tasks
    from app.workers.tasks.scanners.providers import netlas as _netlas_tasks
    from app.workers.tasks.scanners.providers import publicwww as _publicwww_tasks
    from app.workers.tasks.scanners.providers import urlscan as _urlscan_tasks

    redis_client = MagicMock()
    redis_client.get.return_value = None
    redis_client.set.return_value = True
    monkeypatch.setattr("app.workers.tasks.scanners.common.redis_client", redis_client)

    # A connectivity probe must never persist discovered credentials or enqueue validation.
    save_credentials = AsyncMock(return_value=0)
    monkeypatch.setattr("app.workers.tasks.scanners.common._save_credentials_async", save_credentials)
    for provider in (
        "bitbucket", "github", "github_gist", "grepapp",
        "netlas", "publicwww", "urlscan",
    ):
        module = f"app.workers.tasks.scanners.providers.{provider}"
        monkeypatch.setattr(f"{module}.redis_client", redis_client)
        monkeypatch.setattr(f"{module}._save_credentials_async", save_credentials)

    probes: list[tuple[str, Callable[[], Awaitable[object]], int]] = [
        (
            "GitHub",
            lambda: _github_tasks._scan_github_async('filename:.env "TELEGRAM_BOT_TOKEN"'),
            45,
        ),
        ("Gist", _gist_tasks._scan_gist_async, 30),
        ("GrepApp", _grepapp_tasks._scan_grepapp_async, 30),
        ("Bitbucket", _bitbucket_tasks._scan_bitbucket_async, 30),
        ("PublicWWW", _publicwww_tasks._scan_publicwww_async, 20),
        (
            "URLScan",
            lambda: _urlscan_tasks._scan_urlscan_async("api.telegram.org/bot"),
            45,
        ),
        ("Netlas", _netlas_tasks._scan_netlas_async, 45),
    ]

    results = {}
    for name, operation, timeout in probes:
        results[name] = await _run_with_timeout(name, operation, timeout)

    for name, result in results.items():
        _assert_success_result(name, result)

    assert set(results) == {name for name, _, _ in probes}
