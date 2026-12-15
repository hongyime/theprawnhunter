from app.infrastructure.scanners.providers.exa import ExaService


def test_exa_service_returns_none_when_no_keys(monkeypatch):
    from app.infrastructure.scanners.providers import exa as scanners

    monkeypatch.setattr(scanners.settings, "EXA_API_KEY", None)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_2", None)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_3", None)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_4", None, raising=False)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_5", None, raising=False)

    assert ExaService()._get_api_key() is None


def test_exa_service_rotates_across_configured_keys(monkeypatch):
    from app.infrastructure.scanners.providers import exa as scanners

    monkeypatch.setattr(scanners.settings, "EXA_API_KEY", "key-1")
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_2", "key-2")
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_3", "")
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_4", None, raising=False)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_5", None, raising=False)

    seen_keys = []

    def fake_choice(keys):
        seen_keys.extend(keys)
        return keys[-1]

    monkeypatch.setattr(scanners.random, "choice", fake_choice)

    assert ExaService()._get_api_key() == "key-2"
    assert seen_keys == ["key-1", "key-2"]


def test_exa_quota_on_one_key_falls_through_to_next(monkeypatch):
    """A 402 on one key must not fail the search when another key has grant left."""
    from app.infrastructure.scanners.providers import exa as scanners
    from app.infrastructure.scanners.providers.exa import ExaQuotaError, ExaService

    monkeypatch.setattr(scanners.settings, "EXA_API_KEY", "dead-key")
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_2", "live-key")
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_3", None)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_4", None, raising=False)
    monkeypatch.setattr(scanners.settings, "EXA_API_KEY_5", None, raising=False)
    monkeypatch.setattr(scanners.random, "choice", lambda keys: keys[0])

    async def fake_request(query, api_key, include_domains=None):
        if api_key == "dead-key":
            raise ExaQuotaError("quota exhausted (HTTP 402)")
        return [{"id": "ok"}]

    monkeypatch.setattr(ExaService, "_request_with_retries", staticmethod(fake_request))

    import asyncio

    assert asyncio.run(ExaService()._search("telegram bot")) == [{"id": "ok"}]
