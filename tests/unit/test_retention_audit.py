import types

import pytest

from app.core.audit import AuditEvent, AuditLogger
from app.workers.tasks import retention_tasks


def test_retention_completion_is_persisted():
    assert AuditLogger._should_persist(AuditEvent.RETENTION_CLEANUP_COMPLETED)


@pytest.mark.asyncio
async def test_restricted_retention_deletes_only_supplied_archive_id(monkeypatch):
    archive_id = "archive-message-id"
    deleted_ids = []
    selected = False

    class Query:
        def __init__(self, table_name):
            self.table_name = table_name
            self.operation = "select"
            self.not_ = self
            self.ids = None

        def select(self, *_args):
            return self

        def delete(self):
            self.operation = "delete"
            return self

        def limit(self, *_args):
            return self

        def in_(self, _field, ids):
            self.ids = list(ids)
            return self

        def lt(self, *_args):
            return self

        def eq(self, *_args):
            return self

        def is_(self, *_args):
            return self

    class Db:
        def table(self, table_name):
            return Query(table_name)

    async def execute(query):
        nonlocal selected
        if query.operation == "delete":
            deleted_ids.extend(query.ids)
            return types.SimpleNamespace(data=[])
        if query.table_name == "exfiltrated_messages" and not selected:
            selected = True
            assert query.ids == [archive_id]
            return types.SimpleNamespace(data=[{"id": archive_id}])
        return types.SimpleNamespace(data=[])

    monkeypatch.setattr(retention_tasks, "db", Db())
    monkeypatch.setattr(retention_tasks, "async_execute", execute)
    monkeypatch.setattr("app.core.audit.AuditLogger.log", lambda *_args, **_kwargs: None)

    result = await retention_tasks._automated_retention_cleanup_async(
        allowed_ids_by_table={"exfiltrated_messages": [archive_id]}
    )

    assert result["total_deleted"] == 1
    assert deleted_ids == [archive_id]
