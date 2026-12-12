import pytest

from app.services._user_agent.group_archive import UserAgentGroupArchive


@pytest.mark.asyncio
async def test_topicless_delete_is_refused():
    archive = UserAgentGroupArchive()
    archive.start = lambda: pytest.fail("must not connect when the delete is refused")

    deleted = await archive.delete_old_messages("@group", age_hours=12, topic_id=None)

    assert deleted == 0


@pytest.mark.asyncio
async def test_general_cleanup_is_disabled_by_default(monkeypatch):
    from app.workers.tasks import audit_tasks

    monkeypatch.setattr(
        audit_tasks.settings, "GENERAL_TOPIC_CLEANUP_ENABLED", False, raising=False
    )

    class _Boom:
        async def delete_old_messages(self, *args, **kwargs):
            pytest.fail("cleanup must not run while disabled")

    monkeypatch.setattr("app.services.user_agent_srv.user_agent", _Boom(), raising=False)

    result = await audit_tasks._cleanup_general_topic_async()
    assert "disabled" in result.lower()


@pytest.mark.asyncio
async def test_close_unmonitorable_accepts_naive_utc_timestamp(monkeypatch):
    from types import SimpleNamespace

    from app.services import topic_admin_srv as svc

    class FakeQuery:
        def select(self, *_args, **_kwargs):
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def limit(self, *_args, **_kwargs):
            return self

        def update(self, *_args, **_kwargs):
            return self

    class FakeDB:
        def table(self, *_args, **_kwargs):
            return FakeQuery()

        def rpc(self, *_args, **_kwargs):
            return object()

    calls = 0

    async def fake_execute(_operation):
        nonlocal calls
        calls += 1
        if calls == 1:
            return SimpleNamespace(
                data=[
                    {
                        "id": "cred-1",
                        "status": "active",
                        "meta": {
                            "monitorability": "unmonitorable",
                            "first_unmonitorable_at": "2020-01-01T00:00:00",
                            "topic_id": 42,
                        },
                    }
                ]
            )
        if calls == 2:
            return SimpleNamespace(data=0)
        return SimpleNamespace(data=None)

    class FakeBroadcaster:
        async def close_topic(self, *_args, **_kwargs):
            return True

    monkeypatch.setattr(svc, "db", FakeDB())
    monkeypatch.setattr(svc, "async_execute", fake_execute)
    monkeypatch.setattr(svc, "get_broadcaster", lambda: FakeBroadcaster())

    assert await svc.close_unmonitorable_topic("cred-1") is True
