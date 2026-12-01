"""Unit tests for app.core.metrics — in-memory stats and Redis persistence."""
import asyncio

import pytest

from app.core.metrics import MetricData, MetricsCollector


class FakePipeline:
    def __init__(self, store, calls, explode=False):
        self.store = store
        self.calls = calls
        self.explode = explode

    def incrby(self, key, amount):
        self.calls.append(("incrby", key, amount))
        self.store[key] = self.store.get(key, 0) + amount
        return self

    def set(self, key, value):
        self.calls.append(("set", key, value))
        self.store[key] = value
        return self

    def execute(self):
        if self.explode:
            raise RuntimeError("redis down")
        self.calls.append(("execute",))
        return []


class FakeRedis:
    def __init__(self, explode=False):
        self.store = {}
        self.calls = []
        self.explode = explode

    def pipeline(self):
        return FakePipeline(self.store, self.calls, self.explode)

    def keys(self, pattern):
        return [k for k in self.store if k.startswith("metrics:counter:")]

    def get(self, key):
        return self.store.get(key)


def test_metric_data_success_and_failure_stats():
    data = MetricData()
    data.record_success(2.0)
    data.record_success(4.0)
    data.record_failure(9.0)

    assert data.count == 3
    assert data.success_count == 2
    assert data.failure_count == 1
    assert data.avg_time == pytest.approx(5.0)
    assert data.success_rate == pytest.approx(200 / 3)
    assert data.min_time == 2.0
    assert data.max_time == 4.0


def test_metric_data_empty_defaults():
    data = MetricData()

    assert data.avg_time == 0.0
    assert data.success_rate == 0.0
    assert data.min_time == float("inf")


def test_inc_and_get_metric():
    collector = MetricsCollector()

    collector.inc("queued", 3)

    assert collector.get_metric("queued").count == 3
    assert collector.get_metric("missing") is None


def test_summary_totals():
    collector = MetricsCollector()
    collector.record_success("a", 1.0)
    collector.record_failure("a", 2.0)
    collector.record_success("b", 1.0)

    summary = collector.get_summary()

    assert summary["total_executions"] == 3
    assert summary["total_successes"] == 2
    assert summary["total_failures"] == 1
    assert summary["overall_success_rate"] == pytest.approx(66.67)
    assert summary["tracked_functions"] == 2


def test_flush_without_pending_is_true_and_skips_redis():
    collector = MetricsCollector()

    assert collector.flush_to_redis() is True


def test_flush_writes_incrby_and_clears_pending():
    collector = MetricsCollector()
    fake = FakeRedis()
    collector._redis_client = fake
    collector.record_success("scan", 1.0)
    collector.record_success("scan", 1.0)
    collector.record_failure("scan", 1.0)

    assert collector.flush_to_redis() is True

    assert fake.store["metrics:counter:scan:count"] == 3
    assert fake.store["metrics:counter:scan:success_count"] == 2
    assert fake.store["metrics:counter:scan:failure_count"] == 1
    assert "metrics:flush_ts" in fake.store
    assert collector._pending_counts == {}


def test_flush_returns_false_when_redis_unavailable():
    collector = MetricsCollector()
    collector.record_success("scan", 1.0)
    collector._redis_client = None
    collector._get_redis = lambda: None

    assert collector.flush_to_redis() is False
    assert collector._pending_counts["scan"]["count"] == 1


def test_flush_failure_keeps_pending():
    collector = MetricsCollector()
    collector._redis_client = FakeRedis(explode=True)
    collector.record_success("scan", 1.0)

    assert collector.flush_to_redis() is False
    assert collector._pending_counts["scan"]["count"] == 1


def test_get_all_metrics_merges_memory_and_redis():
    collector = MetricsCollector()
    fake = FakeRedis()
    fake.store["metrics:counter:scan:count"] = 9
    fake.store["metrics:counter:scan:success_count"] = 7
    fake.store["metrics:counter:scan:failure_count"] = 2
    collector._redis_client = fake
    collector.record_success("scan", 1.0)

    metrics = collector.get_all_metrics()

    assert metrics["scan"]["count"] == 9
    assert metrics["scan"]["success_count"] == 7
    assert metrics["scan"]["failure_count"] == 2
    assert metrics["scan"]["source"] == "redis+memory"


def test_get_all_metrics_memory_only_and_none_min():
    collector = MetricsCollector()
    collector.inc("queued", 2)

    metrics = collector.get_all_metrics()

    assert metrics["queued"]["source"] == "memory"
    assert metrics["queued"]["min_time"] is None
    assert metrics["queued"]["last_execution"] is None


def test_reset_clears_memory():
    collector = MetricsCollector()
    collector.record_success("scan", 1.0)

    collector.reset()

    assert collector._metrics == {}
    assert collector._pending_counts == {}
    assert collector.get_summary()["total_executions"] == 0


def test_track_sync_success_and_failure():
    collector = MetricsCollector()

    @collector.track("ok")
    def ok():
        return "value"

    @collector.track("boom")
    def boom():
        raise ValueError("x")

    assert ok() == "value"
    assert collector.get_metric("ok").success_count == 1

    with pytest.raises(ValueError):
        boom()
    assert collector.get_metric("boom").failure_count == 1


def test_track_async_success_and_failure():
    collector = MetricsCollector()

    @collector.track("async_ok")
    async def async_ok():
        return 42

    @collector.track("async_boom")
    async def async_boom():
        raise RuntimeError("x")

    assert asyncio.run(async_ok()) == 42
    assert collector.get_metric("async_ok").success_count == 1

    with pytest.raises(RuntimeError):
        asyncio.run(async_boom())
    assert collector.get_metric("async_boom").failure_count == 1
