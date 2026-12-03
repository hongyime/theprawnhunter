"""Tests for reason snapshot serializer."""

import json
from datetime import UTC, datetime

from scripts.ops.write_reason_snapshot import serialize_reason_snapshot


def test_serialize_reason_snapshot_copies_thresholds_from_settings():
    """Thresholds must come from settings, not be hardcoded."""
    from app.core.config import settings
    
    failures = {
        "broadcast_failures": {
            "total": 30,
            "by_reason": {"empty_content": 30},
            "alert": True,
        },
        "scrape_terminal_reasons": {
            "total": 108,
            "by_reason": {"timeout": 67, "invite": 39, "disconnect": 1, "conflict": 1},
            "alert": True,
        },
    }
    
    snapshot = serialize_reason_snapshot(failures)
    
    # Thresholds must match settings
    assert snapshot["broadcast_failures"]["threshold"] == settings.BROADCAST_FAILURE_ALERT_THRESHOLD
    assert snapshot["scrape_terminal_reasons"]["threshold"] == settings.SCRAPE_REASON_ALERT_THRESHOLD
    
    # Counts must be preserved
    assert snapshot["broadcast_failures"]["total"] == 30
    assert snapshot["broadcast_failures"]["by_reason"]["empty_content"] == 30
    assert snapshot["scrape_terminal_reasons"]["by_reason"]["timeout"] == 67


def test_serialize_reason_snapshot_includes_timestamp():
    """Snapshot must include a timestamp."""
    failures = {
        "broadcast_failures": {"total": 0, "by_reason": {}, "alert": False},
        "scrape_terminal_reasons": {"total": 0, "by_reason": {}, "alert": False},
    }
    
    snapshot = serialize_reason_snapshot(failures)
    
    assert "timestamp" in snapshot
    # Timestamp should be parseable as ISO format
    parsed = datetime.fromisoformat(snapshot["timestamp"])
    assert parsed.tzinfo is not None


def test_serialize_reason_snapshot_handles_empty_input():
    """Snapshot must handle empty/missing input gracefully."""
    failures = {}
    
    snapshot = serialize_reason_snapshot(failures)
    
    assert snapshot["broadcast_failures"]["total"] == 0
    assert snapshot["broadcast_failures"]["by_reason"] == {}
    assert snapshot["scrape_terminal_reasons"]["total"] == 0


def test_serialize_reason_snapshot_is_json_serializable():
    """Output must be JSON serializable."""
    failures = {
        "broadcast_failures": {
            "total": 30,
            "by_reason": {"empty_content": 30},
            "alert": True,
        },
        "scrape_terminal_reasons": {
            "total": 108,
            "by_reason": {"timeout": 67},
            "alert": True,
        },
    }
    
    snapshot = serialize_reason_snapshot(failures)
    
    # Must not raise
    json_str = json.dumps(snapshot)
    parsed = json.loads(json_str)
    assert parsed["broadcast_failures"]["total"] == 30
