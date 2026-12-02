# Competitive upgrade 2026-12-01

Status: proposal only. No application code was changed.

Full brief: [docs/competitive-upgrade-proposal-2026-12-01.md](../docs/competitive-upgrade-proposal-2026-12-01.md)

Do not start a retention delete. Do not add a scanner. Do not raise alert thresholds.

## Do Now

1. Skip honeypot redirect enqueue when `HONEYPOT_REDIRECT_BOT` is empty.
   Pass/fail: `pytest tests/unit/test_disabled_schedule_gate.py -q -k empty_redirect_bot_omits_sweep`
2. Honeypot reject counter for secret-unset and bad header. Body stays `{"ok": true}`.
   Pass/fail: `pytest tests/unit/test_honeypot_pipeline.py -q -k reject_counter_keeps_ok_body`
3. Contract test: `/health/operational` alert is true when a reason count is `>=` threshold.
   Pass/fail: `pytest tests/test_health_readiness.py -q -k operational_alert_true_when_count_exceeds_threshold`
4. Do not raise `BROADCAST_FAILURE_ALERT_THRESHOLD` (5) or `SCRAPE_REASON_ALERT_THRESHOLD` (10).
   Pass/fail: `python -c "from pathlib import Path; t=Path('app/core/config.py').read_text(); assert 'BROADCAST_FAILURE_ALERT_THRESHOLD: int = 5' in t and 'SCRAPE_REASON_ALERT_THRESHOLD: int = 10' in t"`
5. Document the 18 mutmut survivors as equivalent. Do not chase them.
   Pass/fail: `python -c "from pathlib import Path; b=Path('.mutmut-baseline.txt').read_text(); assert b.count('_is_transient_db_error__mutmut_')==18; src=Path('app/core/db_retry.py').read_text(); assert 'equivalent' in src.lower() and '.lower()' in src"`
6. Do not slow or cache `refresh_monitor_stats` without a measured before/after of the RPC.
   Pass/fail: `python -c "from pathlib import Path; src=Path('app/workers/tasks/flows/stats_refresh.py').read_text(); note=Path('docs/measurements/refresh_monitor_stats.md'); bare=src.count('db.rpc(\"refresh_monitor_stats\")')==1 and 'cache' not in src.lower(); measured=note.exists() and 'before' in note.read_text().lower() and 'after' in note.read_text().lower(); assert bare or measured"`

Items 1–3 and the comment in item 5 are not in the tree yet. Items 4 and 6 are guards and can be run now.
