"""Unit tests for the CSV import pipeline (system.import_csv)."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.workers.tasks import flow_tasks, import_tasks
from app.workers.tasks.scanners import common as scanner_tasks


@pytest.fixture
def import_dirs(tmp_path, monkeypatch):
    imports = tmp_path / "imports"
    processed = imports / "processed"
    imports.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(import_tasks, "IMPORTS_DIR", imports)
    monkeypatch.setattr(import_tasks, "PROCESSED_DIR", processed)
    return imports, processed


@pytest.fixture
def broadcaster(monkeypatch):
    fake = MagicMock()
    fake.send_log = AsyncMock()
    monkeypatch.setattr(flow_tasks, "get_broadcaster", lambda: fake)
    return fake


@pytest.fixture
def saved(monkeypatch):
    calls = []

    async def fake_save(results, source):
        calls.append((results, source))
        return len(results)

    monkeypatch.setattr(scanner_tasks, "_save_credentials_async", fake_save)
    return calls


def _run():
    return asyncio.run(import_tasks._import_csv_logic())


def test_no_csv_returns_message(import_dirs, broadcaster):
    imports, processed = import_dirs

    assert _run() == "No CSV files to import."
    assert imports.is_dir()
    assert processed.is_dir()
    broadcaster.send_log.assert_not_called()


def test_valid_csv_is_imported_moved_and_marked_done(import_dirs, broadcaster, saved):
    imports, processed = import_dirs
    src = imports / "tokens.csv"
    src.write_text(
        "token,chat_id\n"
        "123456789:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,-1001234567890\n"
        "987654321:AAbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb,\n",
        encoding="utf-8",
    )

    result = _run()

    assert result == "CSV import complete. 2 credentials from 1 file(s)."
    assert not src.exists()
    assert (processed / "tokens.pending").exists()
    assert (processed / "tokens.csv.done").exists()
    results, source = saved[0]
    assert source == "csv_import"
    assert results == [
        {
            "token": "123456789:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "chat_id": -1001234567890,
            "meta": {"ingested_via": "csv_import", "filename": "tokens.csv"},
        },
        {
            "token": "987654321:AAbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "chat_id": None,
            "meta": {"ingested_via": "csv_import", "filename": "tokens.csv"},
        },
    ]
    broadcaster.send_log.assert_awaited()


def test_rows_without_token_are_skipped(import_dirs, broadcaster, saved):
    imports, _ = import_dirs
    (imports / "blank.csv").write_text(
        "token,chat_id\n,-1\n   ,2\n999:AAccccccccccccccccccccccccccccccccccc,not-a-number\n",
        encoding="utf-8",
    )

    _run()

    results, _ = saved[0]
    assert len(results) == 1
    assert results[0]["chat_id"] is None


def test_save_failure_restores_csv_for_retry(import_dirs, broadcaster, monkeypatch):
    imports, processed = import_dirs
    src = imports / "retry.csv"
    src.write_text("token,chat_id\n123456789:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,\n", encoding="utf-8")

    async def boom(results, source):
        raise RuntimeError("db down")

    monkeypatch.setattr(scanner_tasks, "_save_credentials_async", boom)

    result = _run()

    assert result == "CSV import complete. 0 credentials from 0 file(s)."
    assert src.exists()
    assert not (processed / "retry.pending").exists()
    assert not (processed / "retry.csv.done").exists()


def test_unreadable_csv_is_moved_to_processed(import_dirs, broadcaster, saved):
    imports, processed = import_dirs
    (imports / "bad.csv").write_bytes(b"token,chat_id\n\xff\xfe\x00")

    assert _run() == "CSV import complete. 0 credentials from 0 file(s)."
    assert (processed / "bad.pending").exists()
    assert saved == []


def test_stuck_pending_is_recovered_without_done_breadcrumb(import_dirs, broadcaster, saved):
    imports, processed = import_dirs
    processed.mkdir(parents=True)
    stuck = imports / "crash.pending"
    stuck.write_text("token,chat_id\n123456789:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,\n", encoding="utf-8")

    _run()

    assert len(saved) == 1
    assert (processed / "crash.pending").exists()


def test_stuck_pending_with_done_breadcrumb_is_not_reimported(import_dirs, broadcaster, saved):
    imports, processed = import_dirs
    processed.mkdir(parents=True)
    (processed / "crash.csv.done").touch()
    stuck = imports / "crash.pending"
    stuck.write_text("token,chat_id\n123456789:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,\n", encoding="utf-8")

    assert _run() == "No CSV files to import."
    assert saved == []
    assert (processed / "crash.pending").exists()


def test_two_files_are_both_counted(import_dirs, broadcaster, saved):
    imports, _ = import_dirs
    for name, token in (("a.csv", "1"), ("b.csv", "2")):
        (imports / name).write_text(
            f"token,chat_id\n12345678{token}:AAaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,\n",
            encoding="utf-8",
        )

    assert _run() == "CSV import complete. 2 credentials from 2 file(s)."


def test_import_csv_task_runs_loop(monkeypatch):
    loop = MagicMock()
    loop.run_until_complete.return_value = "done"
    monkeypatch.setattr(import_tasks, "get_worker_loop", lambda: loop)
    monkeypatch.setattr(import_tasks, "_import_csv_logic", lambda: "coro")

    assert import_tasks.import_csv() == "done"
    loop.run_until_complete.assert_called_once()
