"""Tests for RedisService primitives and the async cache/probe helpers."""
import asyncio

import pytest

from app.core import redis_srv as module
from app.core.redis_srv import RedisService


class FakePipeline:
    def __init__(self, client):
        self.client = client
        self.ops = []

    def incr(self, key):
        self.ops.append(("incr", key))
        return self

    def expire(self, key, ttl):
        self.ops.append(("expire", key, ttl))
        return self

    def execute(self):
        results = []
        for op in self.ops:
            if op[0] == "incr":
                results.append(self.client.incr(op[1]))
            else:
                self.client.expire(op[1], op[2])
                results.append(True)
        self.ops = []
        return results


class FakeClient:
    def __init__(self):
        self.store = {}
        self.ttls = {}
        self.calls = []
        self.fail_get = False

    def set(self, key, value, nx=False, ex=None):
        self.calls.append(("set", key, value, nx, ex))
        if nx and key in self.store:
            return None
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    def exists(self, key):
        return 1 if key in self.store else 0

    def ttl(self, key):
        return self.ttls.get(key, -1)

    def incr(self, key):
        self.store[key] = int(self.store.get(key, 0)) + 1
        return self.store[key]

    def expire(self, key, ttl):
        self.ttls[key] = ttl
        self.calls.append(("expire", key, ttl))
        return True

    def delete(self, key):
        self.store.pop(key, None)
        self.calls.append(("delete", key))
        return 1

    def get(self, key):
        if self.fail_get:
            raise RuntimeError("redis down")
        return self.store.get(key)

    def eval(self, script, numkeys, key, owner):
        self.calls.append(("eval", numkeys, key, owner))
        if self.store.get(key) == owner:
            del self.store[key]
            return 1
        return 0

    def pipeline(self):
        return FakePipeline(self)


@pytest.fixture
def service():
    svc = RedisService()
    svc._client = FakeClient()
    return svc


@pytest.fixture
def fake(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(module.redis_srv, "_client", client)
    return client


def test_cooldown_set_noop_for_non_positive(service):
    service.set_cooldown("k", 0)
    service.set_cooldown("k", -1)
    assert service.client.store == {}


def test_cooldown_set_and_query(service):
    service.set_cooldown("k", 30)

    assert service.client.store["cooldown:k"] == "active"
    assert service.client.ttls["cooldown:k"] == 30
    assert service.is_on_cooldown("k") is True
    assert service.is_on_cooldown("missing") is False


def test_cooldown_remaining_never_negative(service):
    service.set_cooldown("k", 30)
    assert service.get_cooldown_remaining("k") == 30
    assert service.get_cooldown_remaining("missing") == 0


def test_rotation_index_wraps(service):
    assert service.get_next_rotation_index("pool", 0) == 0
    assert service.get_next_rotation_index("pool", 2) == 1
    assert service.get_next_rotation_index("pool", 2) == 0


def test_acquire_lock_defaults_ttl_and_is_exclusive(service):
    assert service.acquire_lock("job", 0) is True
    assert service.client.ttls["lock:job"] == 60
    assert service.acquire_lock("job", 10) is False


def test_release_lock_only_when_owner_matches(service):
    service.acquire_lock("job", 10, owner="a")
    service.release_lock("job", owner="b")
    assert "lock:job" in service.client.store

    service.release_lock("job", owner="a")
    assert "lock:job" not in service.client.store


def test_incr_key_sets_expiry_once(service):
    assert service.incr_key("rate", 60) == 1
    assert service.incr_key("rate", 60) == 2
    expirations = [c for c in service.client.calls if c[0] == "expire"]
    assert expirations == [("expire", "counter:rate", 60)]


def test_incr_key_repairs_missing_expiry(service):
    service.client.store["counter:rate"] = 5
    service.client.ttls.pop("counter:rate", None)

    assert service.incr_key("rate", 60) == 6
    assert service.client.ttls["counter:rate"] == 60


def test_reset_key(service):
    service.client.store["counter:rate"] = 3
    service.reset_key("rate")
    assert "counter:rate" not in service.client.store


def test_cached_getme_roundtrip(fake):
    asyncio.run(module.set_cached_getme("42", {"username": "bot"}))
    assert asyncio.run(module.get_cached_getme("42")) == {"username": "bot"}


def test_cached_getme_ignores_non_dict(fake):
    asyncio.run(module.set_cached_getme("42", "nope"))
    assert "cache:getme:42" not in fake.store


def test_cached_getme_invalid_json_returns_none(fake):
    fake.store["cache:getme:42"] = "not-json"
    assert asyncio.run(module.get_cached_getme("42")) is None


def test_cached_getme_swallows_redis_errors(fake):
    fake.fail_get = True
    assert asyncio.run(module.get_cached_getme("42")) is None


def test_cached_getchat_roundtrip(fake):
    asyncio.run(module.set_cached_getchat("42", -1001, {"id": -1001}))
    assert asyncio.run(module.get_cached_getchat("42", -1001)) == {"id": -1001}


def test_probe_cools_after_three_failures(fake):
    for _ in range(3):
        asyncio.run(module.probe_host_mark_failure("evil.example"))

    assert fake.store["probe:fail:evil.example"] == 3
    assert fake.store["probe:cooldown:evil.example"] == "active"
    assert fake.ttls["probe:cooldown:evil.example"] == 86400
    assert asyncio.run(module.probe_host_is_cooling("evil.example")) is True


def test_probe_ignores_empty_hostname(fake):
    asyncio.run(module.probe_host_mark_failure(""))
    assert fake.store == {}
    assert asyncio.run(module.probe_host_is_cooling("")) is False
