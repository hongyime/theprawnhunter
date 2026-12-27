# Current Task: Approved frontend revamp — deploy and verify on Vercel

**Status**: BLOCKED ON EXTERNAL QUOTA - the Supabase org `sgstylesnap / telegramhunter` is over its free-tier egress quota (6.01 GB of 5.5 GB), so project requests return 402 and the live dashboard auth/data plus live-DB checks are down until 2027-01-06; Bryan will not upgrade. Egress cuts shipped: chat fallback poll 3 s -> 15 s, sidebar targets paged at 500 with Load more, thumbnail signed URLs persisted in sessionStorage with a 24 h TTL, lazy-loaded thumbnail images. Remaining known consumers: the every-minute broadcast worker reading full `exfiltrated_messages` rows (not trimmed - cut 4 declined), and per-project attribution still needs the Supabase usage dashboard. Locally: lint (0 errors, warnings only), typecheck, design-token check, 227 frontend tests, and the production frontend build pass. Per-screen wireframe layouts from the approved plan remain unapplied because the approved wireframes were never stored in the repo. Next: observe the next Supabase billing cycle; if egress still exceeds 5.5 GB, revisit media storage (R2) or the broadcast select columns.

**Started**: 2026-12-16
**Last Updated**: 2026-12-27

---

## What Changed
- 2026-12-27 branch audit: only `main` existed (clean tree, no stashes/worktrees, local == remote `4ecdd0f`, unprotected). Fixed audit redaction leak: `_TOKEN_RE` `\b` suffix missed tokens whose 35-char secret ends `-`; switched to `(?![A-Za-z0-9_-])` (same guard as `app/domain/tokens.py`). Full suite then green.
- Removed Shodan scanner + registration + query + API + key + webhook + operator + rendered + docs + validation + health + metrics + circuit-breaker references; removed `SHODAN_KEY`; regenerated contract; removed Shodan tests; rendered output checked.
- URLScan query syntax escaped.
- GitHub code-search pacing scales by configured token pool.
- Broadcast concurrency auto-scales; concurrency + send failure + `empty_content` instrumentation improved.
- Scraper + Wayback + control diagnostic details improved.
- Telethon per-process lock owner reset after fork.
- `close_unmonitorable_topic` accepts naive UTC.
- Added focused tests; full test `1387 passed, 9 skipped`, contract + rendered + key + disk + no accidental scaffolding + rendered output checked.
- Disk reclaimed; separate-BuildKit `worker-heavy` rebuild completed (builder `unblock-heavy`, tar produced then removed, docker load skipped); session recovery fixed `celery_app.py` gates to purge `_BEAT_EXPIRY_SECONDS` alongside schedule entries; local `.env` recovered (accidental marker removed); full suite re-verified `1387 passed, 9 skipped`; no secrets printed in checks; recommend rotate any session output secrets exposed accidentally.

---

## Progress Summary

| Section | Total | Done | Remaining |
|---------|-------|------|-----------|
| Do Now | 6 | 6 | 0 |
| Do Next | 5 | 5 | 0 |
| Explore | 2 | 2 | 0 |
| **TOTAL** | **13** | **13** | **0** |

---

## Do Now (6 items) — ✅ COMPLETE

| # | Item | Status | Verification |
|---|------|--------|--------------|
| 1 | Skip honeypot redirect enqueue when `HONEYPOT_REDIRECT_BOT` is empty | ✅ DONE | `pytest tests/unit/test_disabled_schedule_gate.py -q -k empty_redirect_bot_omits_sweep` |
| 2 | Honeypot reject counter for secret-unset and bad header | ✅ DONE | `pytest tests/unit/test_honeypot_pipeline.py -q -k reject_counter_keeps_ok_body` |
| 3 | Contract test: operational `alert` true when count `>=` threshold | ✅ DONE | `pytest tests/test_health_readiness.py -q -k operational_alert_true_when_count_exceeds_threshold` |
| 4 | Do not raise thresholds (5 and 10) | ✅ VERIFIED | `python3 -c "from pathlib import Path; t=Path('app/core/config.py').read_text(); assert 'BROADCAST_FAILURE_ALERT_THRESHOLD: int = 5' in t and 'SCRAPE_REASON_ALERT_THRESHOLD: int = 10' in t"` |
| 5 | Document 18 mutmut survivors as equivalent | ✅ DONE | `python3 -c "from pathlib import Path; b=Path('.mutmut-baseline.txt').read_text(); assert b.count('_is_transient_db_error__mutmut_')==18; src=Path('app/core/db_retry.py').read_text(); assert 'equivalent' in src.lower() and '.lower()' in src"` |
| 6 | Do not slow/cache `refresh_monitor_stats` without measurement | ✅ VERIFIED | `python3 -c "from pathlib import Path; src=Path('app/workers/tasks/flows/stats_refresh.py').read_text(); note=Path('docs/measurements/refresh_monitor_stats.md'); bare=src.count('db.rpc(\"refresh_monitor_stats\")')==1 and 'cache' not in src.lower(); measured=note.exists() and 'before' in note.read_text().lower() and 'after' in note.read_text().lower() if note.exists() else False; assert bare or measured"` |

**Files changed (Do Now):**
- `app/workers/celery_app.py` — redirect sweep filter
- `app/api/routers/honeypot.py` — reject counters + metrics import fix
- `app/core/db_retry.py` — mutmut survivor comment
- `tests/unit/test_disabled_schedule_gate.py` — NEW
- `tests/unit/test_honeypot_pipeline.py` — reject counter tests
- `tests/test_health_readiness.py` — operational alert contract tests

---

## Do Next (5 items) — ✅ COMPLETE

| # | Item | Status | Pass/Fail Command |
|---|------|--------|-------------------|
| 1 | Finish disabled-schedule gate for `route-finding-deltas-5min`, `daily-top-findings-0805-utc`, `weekly-finding-alert-coverage` when `FINDING_ALERTS_ENABLED` is false, and `broadcast-every-minute` when `ENABLE_RAW_MESSAGE_BROADCAST` is false | ✅ DONE | `pytest tests/unit/test_disabled_schedule_gate.py -q` |
| 2 | `empty_content` classifier matrix — text empty raises; non-empty does not; non-text media does not take this branch | ✅ DONE | `pytest tests/unit/test_honeypot_service_broadcast.py -q -k empty_content` |
| 3 | Reason snapshot — scrape and broadcast `by_reason` object written to JSON file, thresholds copied from settings | ✅ DONE | `pytest tests/unit/test_reason_snapshot.py -v` |
| 4 | cloudflared pin bump from `2026.10.4` to `2026.11.2` + local healthcheck that does not dial public hostname | ✅ DONE | `docker compose --profile honeypot config` |
| 5 | **FOFA Chrome browser robustness** — make CDP browser resilient for FOFA scanning (no API key, browser-only) | ✅ DONE | `curl http://127.0.0.1:9222/json/version` |

### FOFA Chrome Details (Item 5) — ✅ COMPLETE

**Problem**: FOFA has no API key configured. Must use browser-based scraping.

**Resolution**:
- Service already has `Restart=always` + `RestartSec=5` — Chrome restarts on crash
- Service started successfully at 07:23:13
- CDP endpoint verified at `http://127.0.0.1:9222`
- Profile: `~/.config/google-chrome-cdp` exists with login state

**Known cosmetic issues** (non-blocking):
- `chrome://newtab/` errors in logs (Chrome internal, doesn't affect FOFA)

**What's working**:
1. ✅ Service stays running and restarts Chrome if it crashes
2. ✅ CDP endpoint at 9222
3. ✅ `fofa_browser.py` has retry logic (7 attempts, 10s delay)
4. ✅ Login state persisted in profile

---

## Explore (2 items) — ✅ COMPLETE

| # | Item | Status | Notes |
|---|------|--------|-------|
| 1 | Verified-only inbox v1 — filter over validation results, redacted webhook host, no new scanner, no local model | ✅ DONE | Spec: `docs/specs/verified-inbox-v1.md`. Test: `tests/unit/test_verified_inbox.py` (15/15 pass). Redaction hardened: `netloc`→`hostname[:port]`, strips `user:pass@` userinfo, rejects non-http(s). |
| 2 | `entity_edges` and `telemetry_indicators` retention spec — spec only, no live delete, no new cron | ✅ DONE | Spec: `docs/specs/retention-entity-edges-telemetry.md`. No code changes. |

---

## Do Not Copy (Refusals)

These will NOT be built:
- TruffleHog enterprise / OSS detector catalog
- Gitleaks as replacement for Telegram verify
- SpiderFoot module catalog and UI
- OpenCTI / MISP server
- Full star-import rewrite (2739 F405)
- Paid search API / GitHub Secret Protection

---

## Files to Read

- Full brief: `docs/competitive-upgrade-proposal-2026-12-01.md`
- Agent pointer: `.agents/competitive-upgrade-2026-12-01.md`
- This state: `.agents/STATE.md`

---

## Next Agent Instructions

**PROPOSAL COMPLETE** — All Do Now, Do Next, and Explore items are finished.

No further action required on this proposal.
