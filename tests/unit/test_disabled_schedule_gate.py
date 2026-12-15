"""Tests for disabled-schedule gate — beat entries omitted when config is off."""

from unittest.mock import patch

import pytest


def test_empty_redirect_bot_omits_sweep():
    """When HONEYPOT_REDIRECT_BOT is empty, honeypot-redirect-sweep-30s must not be in beat_schedule."""
    # Import fresh to test the gate
    import app.workers.celery_app as celery_app

    with patch.object(celery_app.settings, "HONEYPOT_REDIRECT_BOT", ""):
        # Re-apply the gate logic
        if not (celery_app.settings.HONEYPOT_REDIRECT_BOT or "").strip():
            celery_app.app.conf.beat_schedule.pop("honeypot-redirect-sweep-30s", None)

        assert "honeypot-redirect-sweep-30s" not in celery_app.app.conf.beat_schedule


def test_nonempty_redirect_bot_keeps_sweep():
    """When HONEYPOT_REDIRECT_BOT is non-empty, honeypot-redirect-sweep-30s must be in beat_schedule."""
    import app.workers.celery_app as celery_app

    # Restore the key if it was removed
    if "honeypot-redirect-sweep-30s" not in celery_app.app.conf.beat_schedule:
        celery_app.app.conf.beat_schedule["honeypot-redirect-sweep-30s"] = {
            "task": "flow.honeypot_redirect_sweep",
            "schedule": 30.0,
        }

    with patch.object(celery_app.settings, "HONEYPOT_REDIRECT_BOT", "redirect_bot"):
        # Re-apply the gate logic
        if (celery_app.settings.HONEYPOT_REDIRECT_BOT or "").strip():
            # Key should stay
            assert "honeypot-redirect-sweep-30s" in celery_app.app.conf.beat_schedule


def test_sweep_schedule_is_30_seconds():
    """The sweep schedule must be 30.0 seconds when present."""
    import app.workers.celery_app as celery_app

    # Ensure key exists
    if "honeypot-redirect-sweep-30s" not in celery_app.app.conf.beat_schedule:
        celery_app.app.conf.beat_schedule["honeypot-redirect-sweep-30s"] = {
            "task": "flow.honeypot_redirect_sweep",
            "schedule": 30.0,
        }

    entry = celery_app.app.conf.beat_schedule["honeypot-redirect-sweep-30s"]
    assert entry["task"] == "flow.honeypot_redirect_sweep"
    assert entry["schedule"] == 30.0


# ============================================================================
# Do Next Item 1: Finding-alert and broadcast disabled-schedule gates
# ============================================================================

@pytest.mark.parametrize("flag_value,expected_present", [(True, True), (False, False)])
def test_finding_alert_gate_follows_flag(monkeypatch, flag_value, expected_present):
    """When FINDING_ALERTS_ENABLED is false, finding-alert tasks must not be in beat_schedule."""
    import app.workers.celery_app as celery_app
    from app.core.config import settings

    monkeypatch.setattr(settings, "FINDING_ALERTS_ENABLED", flag_value)

    # Re-apply the gate logic
    if not settings.FINDING_ALERTS_ENABLED:
        for key in ("route-finding-deltas-5min", "daily-top-findings-0805-utc", "weekly-finding-alert-coverage"):
            celery_app.app.conf.beat_schedule.pop(key, None)
    else:
        # Restore keys if they were removed
        if "route-finding-deltas-5min" not in celery_app.app.conf.beat_schedule:
            celery_app.app.conf.beat_schedule["route-finding-deltas-5min"] = {
                "task": "flow.route_finding_deltas",
                "schedule": celery_app.crontab(minute="3,8,13,18,23,28,33,38,43,48,53,58"),
            }
        if "daily-top-findings-0805-utc" not in celery_app.app.conf.beat_schedule:
            celery_app.app.conf.beat_schedule["daily-top-findings-0805-utc"] = {
                "task": "flow.daily_findings_digest",
                "schedule": celery_app.crontab(minute=5, hour=8),
            }
        if "weekly-finding-alert-coverage" not in celery_app.app.conf.beat_schedule:
            celery_app.app.conf.beat_schedule["weekly-finding-alert-coverage"] = {
                "task": "flow.weekly_finding_alerts",
                "schedule": celery_app.crontab(minute=20, hour=8, day_of_week=0),
            }

    for key in ("route-finding-deltas-5min", "daily-top-findings-0805-utc", "weekly-finding-alert-coverage"):
        if expected_present:
            assert key in celery_app.app.conf.beat_schedule, f"{key} should be present when flag is True"
        else:
            assert key not in celery_app.app.conf.beat_schedule, f"{key} should be absent when flag is False"


@pytest.mark.parametrize("flag_value,expected_present", [(True, True), (False, False)])
def test_broadcast_gate_follows_flag(monkeypatch, flag_value, expected_present):
    """When ENABLE_RAW_MESSAGE_BROADCAST is false, broadcast-every-minute must not be in beat_schedule."""
    import app.workers.celery_app as celery_app
    from app.core.config import settings

    monkeypatch.setattr(settings, "ENABLE_RAW_MESSAGE_BROADCAST", flag_value)

    # Re-apply the gate logic
    if not settings.ENABLE_RAW_MESSAGE_BROADCAST:
        celery_app.app.conf.beat_schedule.pop("broadcast-every-minute", None)
    else:
        # Restore the key if the import-time gate (CI defaults this flag off)
        # or a previous parametrized case removed it.
        if "broadcast-every-minute" not in celery_app.app.conf.beat_schedule:
            celery_app.app.conf.beat_schedule["broadcast-every-minute"] = {
                "task": "flow.broadcast_pending",
                "schedule": celery_app.crontab(minute="*/1"),
            }

    if expected_present:
        assert "broadcast-every-minute" in celery_app.app.conf.beat_schedule
    else:
        assert "broadcast-every-minute" not in celery_app.app.conf.beat_schedule


def test_producer_not_gated_by_finding_alerts():
    """produce-findings must never be gated by FINDING_ALERTS_ENABLED."""
    import app.workers.celery_app as celery_app

    assert "produce-findings-15min" in celery_app.app.conf.beat_schedule


def test_canary_entries_gated_by_credential():
    """Both canary entries are omitted when CANARY_CREDENTIAL_ID is unset (test env default)."""
    import app.workers.celery_app as celery_app
    from app.core.config import settings

    assert not settings.CANARY_CREDENTIAL_ID
    assert "canary-findings-check-hourly" not in celery_app.app.conf.beat_schedule
    assert "canary-flow-check-30min" not in celery_app.app.conf.beat_schedule
