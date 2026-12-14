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


class _FakeQuery:
    def __init__(self, calls):
        self.calls = calls

    def update(self, payload):
        self.calls.append(payload)
        return self

    def eq(self, _col, _val):
        return self


@pytest.mark.asyncio
async def test_finalize_sweep_skip_marks_row_done(monkeypatch):
    calls = []

    class _FakeDb:
        def table(self, _name):
            return _FakeQuery(calls)

    async def fake_execute(_query):
        return SimpleNamespace(data=[])

    monkeypatch.setattr(honeypot_flow, "db", _FakeDb())
    monkeypatch.setattr(honeypot_flow, "async_execute", fake_execute)

    await honeypot_flow._finalize_sweep_skip("upd-1", "skipped_bot_sender")

    assert len(calls) == 1
    assert calls[0]["redirected_bot"] == "skipped_bot_sender"
    assert calls[0]["redirect_claimed_at"] is None
    assert calls[0]["redirected_at"]


@pytest.mark.asyncio
async def test_backfill_disabled_when_honeypot_mode_off(monkeypatch):
    monkeypatch.setattr(honeypot_flow.settings, "HONEYPOT_MODE", False, raising=False)
    result = await honeypot_flow._honeypot_backfill_async()
    assert result["status"] == "disabled"
