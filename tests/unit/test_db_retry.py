"""Tests for transient-error classification and the retry decorator."""
import pytest

from app.core import db_retry
from app.core.db_retry import _is_transient_db_error, with_db_retry


@pytest.mark.parametrize(
    "message",
    [
        "connection reset by peer",
        "connection refused",
        "timeout while reading",
        "timed out after 5000ms",
        "socket closed",
        "ECONNRESET",
        "broken pipe",
        "server disconnected",
        "EOF occurred in violation of protocol",
        "network is unreachable",
    ],
)
def test_transient_markers_are_retryable(message):
    assert _is_transient_db_error(RuntimeError(message)) is True


@pytest.mark.parametrize(
    "message",
    [
        "duplicate key value violates unique constraint",
        "violates not-null constraint",
        "violates foreign key constraint",
        "permission denied for table discovered_credentials",
        "relation discovered_credentials does not exist",
        "column token does not exist",
        "syntax error at or near SELECT",
        "invalid input syntax for type integer",
    ],
)
def test_permanent_markers_are_not_retryable(message):
    assert _is_transient_db_error(RuntimeError(message)) is False


# Each permanent marker tested in isolation (no other markers in message)
# to kill mutants that modify individual tuple elements.
# Messages contain ONLY the marker being tested, with no other permanent or transient markers.
@pytest.mark.parametrize(
    "marker,message",
    [
        ("unique", "unique value in index"),
        ("violates", "violates the rules"),
        ("not-null", "not-null field is empty"),
        ("foreign key", "foreign key reference"),
        ("permission", "permission required"),
        ("relation", "relation not accessible"),
        ("column", "column value missing"),
        ("syntax", "syntax problem here"),
        ("invalid input", "invalid input data"),
    ],
)
def test_each_permanent_marker_isolated(marker, message):
    """Each permanent marker must block retry even without other markers."""
    assert _is_transient_db_error(RuntimeError(message)) is False, f"marker '{marker}' should block retry"


@pytest.mark.parametrize("sqlstate", ["42P01", "23505", "23P01", "42703"])
def test_permanent_sqlstate_beats_transient_word(sqlstate):
    assert _is_transient_db_error(RuntimeError(f"connection error {sqlstate}")) is False


def test_large_numbers_do_not_look_like_sqlstate():
    assert _is_transient_db_error(RuntimeError("timed out after 420ms")) is True
    assert _is_transient_db_error(RuntimeError("connection dropped after 2300 requests")) is True


def test_unclassified_error_is_not_retryable():
    assert _is_transient_db_error(RuntimeError("something odd")) is False


def test_retries_transient_error_then_succeeds(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda seconds: sleeps.append(seconds))
    calls = {"n": 0}

    @with_db_retry
    def operation():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("connection reset by peer")
        return "ok"

    assert operation() == "ok"
    assert calls["n"] == 3
    assert sleeps == [1.0, 2.0]


def test_permanent_error_is_raised_without_retry(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda seconds: sleeps.append(seconds))
    calls = {"n": 0}

    @with_db_retry
    def operation():
        calls["n"] += 1
        raise RuntimeError("duplicate key value violates unique constraint")

    with pytest.raises(RuntimeError, match="duplicate key"):
        operation()
    assert calls["n"] == 1
    assert sleeps == []


def test_exhausts_three_attempts_and_raises(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda seconds: sleeps.append(seconds))
    calls = {"n": 0}

    @with_db_retry
    def operation():
        calls["n"] += 1
        raise RuntimeError("connection reset")

    with pytest.raises(RuntimeError, match="connection reset"):
        operation()
    assert calls["n"] == 3
    assert sleeps == [1.0, 2.0]


def test_decorator_preserves_function_metadata():
    @with_db_retry
    def named_operation():
        return 1

    assert named_operation.__name__ == "named_operation"


def test_health_check_is_wrapped():
    assert hasattr(db_retry.DatabaseHealth.check_connection, "__wrapped__")
