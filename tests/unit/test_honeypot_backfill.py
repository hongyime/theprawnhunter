"""Honeypot backfill takeover batch (T3)."""
from types import SimpleNamespace

import pytest

from app.workers.tasks.flows import honeypot as honeypot_flow


class _FakeService:
    calls = []

    async def activate_honeypot(self, token, credential_id):
        self.calls.append((token, credential_id))
        return token != "skip-me"


@pytest.mark.asyncio
async def test_backfill_activates_active_bots_and_skips_empty(monkeypatch):
    _FakeService.calls = []
    monkeypatch.setattr(honeypot_flow.settings, "HONEYPOT_MODE", True, raising=False)

    async def fake_execute(_query):
        return SimpleNamespace(
            data=[
                {"id": "cred-1", "bot_token": "111:AAA"},
                {"id": "cred-2", "bot_token": "skip-me"},
                {"id": "cred-3", "bot_token": ""},
            ]
        )

    monkeypatch.setattr(honeypot_flow, "async_execute", fake_execute)
    monkeypatch.setattr(
        "app.services._scraper.strategies.WebhookStateService", _FakeService
    )

    result = await honeypot_flow._honeypot_backfill_async(batch_size=100)

    assert result == {"status": "ok", "activated": 1, "skipped": 2, "failed": 0}
    assert _FakeService.calls == [("111:AAA", "cred-1"), ("skip-me", "cred-2")]


@pytest.mark.asyncio
async def test_backfill_disabled_when_honeypot_mode_off(monkeypatch):
    monkeypatch.setattr(honeypot_flow.settings, "HONEYPOT_MODE", False, raising=False)
    result = await honeypot_flow._honeypot_backfill_async()
    assert result["status"] == "disabled"
