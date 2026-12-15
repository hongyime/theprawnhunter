"""Eviction of captured bots from the monitor group (T2)."""
from types import SimpleNamespace

import pytest

from app.workers.tasks.flows import session_admins


class _FakeClient:
    def __init__(self, participants):
        self.participants = participants
        self.ban_calls = []

    async def connect(self):
        return None

    async def disconnect(self):
        return None

    async def get_entity(self, _target):
        return SimpleNamespace(id=-1001)

    async def iter_participants(self, _entity, limit=1000):
        for participant in self.participants:
            yield participant

    async def __call__(self, request):
        self.ban_calls.append(request)
        return None


def _participant(pid, username, bot):
    return SimpleNamespace(id=pid, username=username, bot=bot)


@pytest.mark.asyncio
async def test_evict_kicks_only_foreign_bots(monkeypatch):
    _orig_tokens = list(session_admins.settings._bot_tokens)
    _orig_owned = list(session_admins.settings._all_owned_bot_tokens)
    object.__setattr__(session_admins.settings, "_bot_tokens", ["111:AAA"])
    object.__setattr__(session_admins.settings, "_all_owned_bot_tokens", ["111:AAA"])
    monkeypatch.setattr(session_admins.settings, "PROTECTED_BOT_IDS", "222", raising=False)
    monkeypatch.setattr(session_admins.settings, "WHITELISTED_BOT_IDS", "", raising=False)

    fake = _FakeClient(
        [
            _participant(111, "ourmonitorbot", True),
            _participant(222, "ourpersonalbot", True),
            _participant(333, "capturedbot", True),
            _participant(444, "humanuser", False),
        ]
    )

    async def profiles():
        return [{"path": "sess", "can_promote": True, "user_id": 999}]

    monkeypatch.setattr(session_admins, "_session_profiles", profiles)
    monkeypatch.setattr(session_admins, "_client", lambda _path: fake)
    monkeypatch.setattr(session_admins.asyncio, "sleep", lambda *_a, **_k: _coro())

    try:
        result = await session_admins._evict_foreign_bots_async()
    finally:
        object.__setattr__(session_admins.settings, "_bot_tokens", _orig_tokens)
        object.__setattr__(session_admins.settings, "_all_owned_bot_tokens", _orig_owned)

    assert result == "evict_foreign_bots:seen=3,kicked=1,failed=0"
    # ban + unban for the single foreign bot only
    assert len(fake.ban_calls) == 2
    assert fake.ban_calls[0].participant.id == 333


async def _coro():
    return None
