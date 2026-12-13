"""CommonCrawl lane: URL sweep + WARC body fetch for paste prefixes."""

import gzip
import json
import types

import pytest

from app.infrastructure.scanners.providers import commoncrawl as cc_provider
from app.infrastructure.scanners.providers.commoncrawl import (
    CommonCrawlService,
    _warc_http_body,
)

TOKEN = "123456789:AAHhbW3Pzj9V5JhU5KzJ9V5JhU5KzJ9V5Jh"


def _warc_payload(body: bytes) -> bytes:
    record = (
        b"WARC-Type: response\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n"
        b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n" + body
    )
    return gzip.compress(record)


class _FakeResponse:
    def __init__(self, status_code=200, text="", content=b"", payload=None):
        self.status_code = status_code
        self.text = text
        self.content = content
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, *args, **kwargs):
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, params=None, headers=None):
        self.requests.append(url)
        if "collinfo" in url:
            return _FakeResponse(payload=[{"id": "CC-TEST", "cdx-api": "https://index.example/cdx"}])
        if url.startswith("https://data.commoncrawl.org/"):
            body = f"leaked bot token {TOKEN} end".encode()
            return _FakeResponse(content=_warc_payload(body))
        prefix = (params or {}).get("url", "")
        if prefix.startswith("pastebin.com"):
            rec = {
                "url": "https://pastebin.com/raw/abc123",
                "timestamp": "20260101",
                "filename": "crawl-data/test.warc.gz",
                "offset": "0",
                "length": "100",
            }
        else:
            rec = {
                "url": f"https://api.telegram.org/bot{TOKEN}/getMe",
                "timestamp": "20260101",
            }
        return _FakeResponse(text=json.dumps(rec) + "\n")


_FAKE_REDIS = types.SimpleNamespace(
    client=types.SimpleNamespace(
        exists=lambda _key: False,
        setex=lambda *_args: True,
    )
)


def test_warc_http_body_strips_warc_and_http_headers():
    raw = (
        b"WARC-Type: response\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello"
    )
    assert _warc_http_body(raw) == b"hello"


@pytest.mark.asyncio
async def test_search_sweeps_url_and_warc_body(monkeypatch):
    monkeypatch.setattr(cc_provider.httpx, "AsyncClient", _FakeClient)
    import app.core.redis_srv as redis_srv_module

    monkeypatch.setattr(redis_srv_module, "redis_srv", _FAKE_REDIS)

    results = await CommonCrawlService().search()

    origins = {r["meta"]["extracted_from"] for r in results}
    assert results and all(r["token"] == TOKEN for r in results)
    assert origins == {"url", "warc_body"}
