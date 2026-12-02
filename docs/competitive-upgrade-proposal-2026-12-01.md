# Competitive upgrade proposal — 2026-12-01

Status: proposal only. No application code changes in this document.

This file is the implementation brief. An agent may execute the Do Now list in order. It must not start a retention delete, add a scanner, or raise an alert threshold to make the operational report green.

## Evidence rules

Numbers below are the ones supplied for 2026-12-01 plus the code and the 2026-11-28 diagnosis those items point at. Log-line counts are pattern counts, not task-success rates and not an SLA.

Do not divide 2785 "succeeded" lines by 2785+59 and publish the ratio. The 59-line grep (`Task.*failed|permanent_failure`) may include result payloads such as `failed: 0`.

The 24h task-name counts are lines that named the task. They are not proof that beat fired that many times. `flow.honeypot_redirect_sweep` is scheduled every 30s (`app/workers/celery_app.py`, key `honeypot-redirect-sweep-30s`). 384 named lines in 24h is not a measured skip rate. `stats.refresh_monitor_stats` is scheduled every minute; 195 named lines is not a measured call count. The call count that is in evidence is older and is cited only in Retention and in Metrics.

`/health/operational` was not re-queried. It requires the monitor key. The degraded report is the operator report from the same day.

The Supabase note is `.agents/supabase-diag-2026-11-28.md`. It is older than this proposal. Do not copy a project ref from it into chat, commits, or new docs.

## Stack this proposal fits

| Piece | Compose default | Role |
|---|---|---|
| Redis | 0.25 CPU / 512m, `maxmemory` 256mb, policy `noeviction` | locks, cache, metric counters |
| API | 1 CPU / 768m | FastAPI, including `/health/operational` and the honeypot receiver |
| Worker | 4 CPU / 4g, concurrency 6, queues `celery,scanners,scrape,validation` | Celery |
| Beat | 0.25 CPU / 192m | schedule only |
| worker-heavy | 2 CPU / 2g, concurrency 1, profile `heavy` | ASR/OCR, queue `heavy` |
| embed-api | 1 CPU / 2g, profile `heavy` | local MiniLM (`all-MiniLM-L6-v2`, 384-d) |
| bot | 0.25 CPU / 192m, profile `bot` | optional listener |
| flower | 0.25 CPU / 256m, profile `monitoring`, loopback | Celery UI, non-default basic auth required |
| frontend | Next.js in `frontend/`, vitest | dashboard |
| cloudflared | 0.25 CPU / 128m, image `cloudflare/cloudflared:2026.10.4`, profiles `honeypot` and `full` | tunnel, token file outside the app env |

Live on 2026-12-01: all 11 containers healthy after the api, worker, and beat recreate. In the prior hour the worker logged successes for `validation.dispatch_pending`, `firehose.poll_github_events`, `flow.honeypot_redirect_sweep` with `skipped` / `redirect_bot_not_configured`, and broadcast text `No pending broadcasts`. Telegram connect `TimeoutError` warnings occurred. Those tasks still completed.

24h log-pattern counts from that inspection:

| Pattern | Lines |
|---|---:|
| contains `succeeded` | 2785 |
| `Task.*failed\|permanent_failure` | 59 (contaminated; not a failure total) |
| `validation.dispatch_pending` | 761 |
| `firehose.poll_github_events` | 391 |
| `flow.honeypot_redirect_sweep` | 384 |
| `flow.exfiltrate_chat` | 361 |
| `flow.broadcast_pending` | 203 |
| `stats.refresh_monitor_stats` | 195 |

Operator report, same day, not re-queried: operational health `degraded` because `empty_content` 30 (threshold default 5) and scrape terminal 108 (threshold default 10), split timeout 67, invite 39, disconnect 1, conflict 1.

Code facts used throughout:

- `BROADCAST_FAILURE_ALERT_THRESHOLD` defaults to 5 and `SCRAPE_REASON_ALERT_THRESHOLD` defaults to 10 in `app/core/config.py`. `app/api/routers/health.py` sets `alert` when any single reason count is `>=` the threshold, then `get_operational_health` sets `status` to `degraded` when either alert is true.
- `FINDING_ALERTS_ENABLED` defaults to False. `flow.route_finding_deltas`, `flow.daily_findings_digest`, and `flow.weekly_finding_alerts` return skipped inside the worker (`app/workers/tasks/flows/findings.py`). Beat still enqueues them.
- `HONEYPOT_REDIRECT_BOT` defaults to `""`. Empty means redirects disabled. `flow.honeypot_redirect_sweep` returns `skipped` / `redirect_bot_not_configured` only after the task has been queued (`app/workers/tasks/flows/honeypot.py`). The same empty-bot return exists on the touch task in `app/workers/tasks/honeypot_redirect_tasks.py`.
- `empty_content` is raised in `app/services/broadcaster_srv.py` `send_message` when `media_type == "text"` and the content string is empty. The error text says the message has no text, caption, or media. The reason is in `TERMINAL_NON_RETRYABLE_BROADCAST_REASONS` in `app/workers/tasks/flows/broadcast.py`.
- The string `No pending broadcasts` is logged only in `_broadcast_logic` after the enable flag has already passed. A disabled flag returns earlier, increments `broadcast.disabled_run`, and does not log that sentence. The 203 lines are the empty-queue path, not proof the flag is false.
- `app/api/routers/honeypot.py` returns `{"ok": true}` when `HONEYPOT_SECRET` is unset and when `X-Telegram-Bot-Api-Secret-Token` does not match. The 200 body is deliberate: Telegram retries non-2xx. Those two branches are invisible to metrics.
- `refresh_monitor_stats()` is one RPC call in `app/workers/tasks/flows/stats_refresh.py`, scheduled every minute. The 2026-11-28 diagnosis calls it the largest slow query: 45,611 calls, mean 577 ms, because of that schedule. `entity_edges` and `telemetry_indicators` have no scheduled retention. This proposal does not delete those rows.
- mypy in `.github/workflows/ci.yml` is a ratchet over nine modules, including `app/core/redis_srv.py`. The given history places that file on the ratchet in commit `7ed04b3`. Full-repo mypy, and a star-import rewrite of the given 2739 F405 findings, are out of scope. The 2739 count was not re-counted for this file.
- mutmut in `pyproject.toml` mutates only `app/core/db_retry.py` and `app/core/audit.py`. `.mutmut-baseline.txt` lists 18 survivors, `mutmut_24` through `mutmut_41`, all in `_is_transient_db_error`. That function lowercases `str(e)` before the marker tests, so a case edit of a marker does not change the branch.
- Tests that exist: pytest unit suite, frontend vitest (`frontend/package.json`), extension `node --test`. `tests/test_health_readiness.py` covers a failed audit query. It does not assert that `alert` stays true when a reason count crosses the threshold.
- Competitors, fetched 2026-12-01, are cited in Do Not Copy. Existing source-expansion plans already exist: `docs/plans/2026-05-26-scanner-source-expansion.md`, `docs/plans/2026-05-27-hit-rate-expansion.md`, `docs/plans/2026-06-16-phase2-expansion.md`. Another source list is not the top move.

Redis counters from `app/core/metrics.py` flush with `INCRBY` and no TTL (`metrics:counter:<name>`). Under `noeviction` at 256mb, new metrics must be a fixed handful of names. No per-token, per-URL, or per-user key.

## How to read an item

Each item has a tag (`Fix/Log`, `Streamline`, `Competitive`, `Net-New`, `10x Bet`), the evidence, Baseline → Target, cost, RAM fit, and effort. Effort is scope, not an hour estimate. Then Human Eval, Agent Eval, and Test Plan. Each category ends with one Do Not Build line.

---

## OSINT Scanning

### 1. Competitive — Rank sources we already run by live verification

- **Evidence:** `validation.dispatch_pending` is the most-named task in the 24h sample (761 lines) and was succeeding in the prior hour. `firehose.poll_github_events` is next among scanners (391 lines) and is already on a 30s beat. TruffleHog OSS discovers, classifies, verifies live, and analyzes permissions. Its enterprise product is paid. The three expansion plans above already added free scanners.
- **Baseline → Target:** Baseline: more sources is the default proposal. Target: a short report of existing scanner names to validated-live counts, using the validation queue that already exists. No new detector.
- **Cost:** No new paid API.
- **RAM fit:** No extra process. Stays on the 4g worker.
- **Effort:** Small. One read-only aggregation over results the validator already writes. No schema.
- **Human Eval:** An operator can point at one existing source and say whether its recent hits verified, without opening a new vendor console.
- **Agent Eval:** A fixture with two scanner names and two validation outcomes produces the same two names and no third source.
- **Test Plan:** Unit-test the aggregation with canned rows. Assert the output contains no new source identifier that was not in the input.

### 2. Streamline — Leave the firehose on the schedule it has

- **Evidence:** GitHub events polling is already every 30s in `app/workers/celery_app.py` (`firehose-github-events-30s`). Gitleaks is regex-only, its author calls it feature-complete, and it does not live-verify Telegram tokens. GitHub secret scanning is free on public repos and paid on private ones, with partner validity checks.
- **Baseline → Target:** Baseline: a new git scanner beside the firehose. Target: keep `firehose.poll_github_events` as the git intake. Do not add Gitleaks or a GitHub secret-scanning dependency for this hunter's own collection.
- **Cost:** No new paid API.
- **RAM fit:** No change. The firehose already runs inside the main worker.
- **Effort:** Small. A decision, plus a test that the beat key is still present. No new package.
- **Human Eval:** The operator still sees GitHub event polling in Flower and does not gain a second git tool to configure.
- **Agent Eval:** `beat_schedule` still contains `firehose-github-events-30s` and does not contain a gitleaks task name.
- **Test Plan:** Assert the existing beat key and task name. Fail the test if a new scanner module is imported from `celery_app.py` as part of this work.

**Do Not Build:** another source expansion, a TruffleHog-sized detector pack, or a SpiderFoot module catalog.

## Token Validation

### 1. Fix/Log — A connect timeout that still finishes is not a failed validation

- **Evidence:** Prior-hour worker logs showed Telegram connect `TimeoutError` warnings. The tasks still completed. `validation.dispatch_pending` is the hottest named task (761 lines / 24h). Treating the warning as a hard failure would retry work the log already shows as finished.
- **Baseline → Target:** Baseline: a timeout warning is easy to misread as a dead token. Target: when the task returns success, the warning stays a warning. A counter `validation.connect_timeout` may increment. The task result does not become `failed`.
- **Cost:** None.
- **RAM fit:** One Redis counter name. Fits the 256mb `noeviction` cap because the name is fixed.
- **Effort:** Small. One increment at the existing warning site, plus a test that success is unchanged.
- **Human Eval:** The operator sees a timeout count and still sees the dispatch task as succeeded.
- **Agent Eval:** A fake `TimeoutError` followed by a normal return yields the success string the dispatcher already returns, and the counter moves by one.
- **Test Plan:** Unit-test the dispatcher or the client wrapper with a timeout then a success. Assert the return value is not a failure and the metric name is exactly `validation.connect_timeout`.

### 2. Competitive — Keep the permission fields we already request

- **Evidence:** `getMe` is already called and cached for one hour (`app/core/redis_srv.py`, `get_cached_getme` / `set_cached_getme`). `getWebhookInfo` is already called in `app/services/_scraper/strategies.py`. The outpost runner also calls `getMe` (`scripts/ops/outpost_runner.py`). TruffleHog's "analyze permissions" step is the competitor feature. We do not need an 800-detector port to do it for Telegram bots.
- **Baseline → Target:** Baseline: permission bits are fetched and then dropped on the floor. Target: the existing validation result can carry the redacted summary defined in the inbox category. This item does not build the inbox.
- **Cost:** No new Telegram product and no new model.
- **RAM fit:** Zero extra RAM. Reuses the getMe cache that is already a one-hour Redis key per bot id.
- **Effort:** Small if the summary is a pure function over a canned JSON body. Do not add a network call in the test.
- **Human Eval:** Given a stored getMe body, a person can see bot id, username, and the boolean permission flags Telegram already returned.
- **Agent Eval:** The pure function is deterministic on a fixture. It does not call the network.
- **Test Plan:** Feed a fixture getMe object and a fixture getWebhookInfo object. Assert the username and the boolean flags survive. Assert the raw webhook URL does not appear (see the inbox category).

**Do Not Build:** a second validation pipeline or a local model beside MiniLM.

## Credential Harvesting

### 1. Competitive — Verify harvested tokens here, not in GitHub secret scanning

- **Evidence:** GitHub secret scanning (fetched 2026-12-01) is free for public repos, paid as Secret Protection on private repos, and uses partner validity checks. This hunter's collection path is the validation queue plus `getMe`, which already exists. Depending on GitHub would miss tokens that never landed in a GitHub repo and would add a paid private-repo product.
- **Baseline → Target:** Baseline: a harvest is a string that might be a bot token. Target: unchanged intake, with the live check remaining `getMe` on our worker. No GitHub App and no partner API key.
- **Cost:** No Secret Protection subscription.
- **RAM fit:** No change. Verification stays on the 4g worker.
- **Effort:** Small. Document the boundary in this proposal. Code change is none unless a later patch starts importing a GitHub scanning client. That patch is out of scope.
- **Human Eval:** The operator does not add a GitHub secret-scanning token to `.env`.
- **Agent Eval:** A search of the Do Now diff finds no new GitHub secret-scanning client and no new env var for one.
- **Test Plan:** The Do Now diff test is a file list check: paths outside the Do Now list fail review. No runtime test is required for a refusal.

### 2. Streamline — Do not put Gitleaks in front of the validator

- **Evidence:** Gitleaks is regex secret detection, feature-complete by its author's account, and moving toward Betterleaks. It has no Telegram live verify. Replacing `validation.dispatch_pending` with a git-only scan would drop the 761-line hot path that actually talks to Telegram.
- **Baseline → Target:** Baseline: regex candidates enter `validation`. Target: the same. Gitleaks is not installed and is not a worker command.
- **Cost:** No new binary and no new image.
- **RAM fit:** Avoids a new container next to the 4g worker.
- **Effort:** None for code. Reviewers reject a PR that adds the binary.
- **Human Eval:** The worker command line stays `celery ... -Q celery,scanners,scrape,validation`.
- **Agent Eval:** `docker-compose.yml` worker `command` is unchanged by this proposal's implementation.
- **Test Plan:** If any Do Now PR touches `docker-compose.yml`, the worker command still contains those four queue names and does not contain `gitleaks`.

**Do Not Build:** a Gitleaks or Betterleaks install, or a paid search API.

## Chat Exfiltration

### 1. Fix/Log — Keep the scrape terminal alert and show the split we already have

- **Evidence:** Operator report: scrape terminal 108, above `SCRAPE_REASON_ALERT_THRESHOLD` default 10. Split: timeout 67, invite 39, disconnect 1, conflict 1. `flow.exfiltrate_chat` accounted for 361 named lines in 24h and was not described as failing. `health.py` already builds `scrape_terminal_reasons.by_reason` and sets `alert` with `>=`.
- **Baseline → Target:** Baseline: the rollup exists inside `/health/operational` and is easy to miss. Target: the same four reason counts stay visible and the alert stays on. The threshold stays 10.
- **Cost:** None.
- **RAM fit:** No extra RAM. This is a response field that already exists.
- **Effort:** Small. The contract test in Health Monitoring locks it. No scraper rewrite.
- **Human Eval:** A person reading the report can say timeout and invite are the mass, and disconnect and conflict are single events.
- **Agent Eval:** A canned `by_reason` of `{timeout: 67, invite: 39, disconnect: 1, conflict: 1}` yields `alert: true` while the threshold field is still 10.
- **Test Plan:** Covered by the operational contract test. Do not assert a new total of 108 inside the unit test. That figure is an operator snapshot, not a fixture to freeze.

### 2. Streamline — Do not pick a retry change from the snapshot

- **Evidence:** The four reasons are already excluded from the health "success" and "no_new_messages" buckets in `_failure_summary`. The snapshot does not say which of them the scraper retries. A retry change from this proposal would be a guess.
- **Baseline → Target:** Baseline: one terminal total of 108. Target: operators act on the split. Code that decides retry stays as it is until a separate diagnosis names the retry site.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** None. Explicit non-change.
- **Human Eval:** The operator does not get a surprise change in who gets re-queued.
- **Agent Eval:** The Do Now diff does not modify `app/workers/tasks/flows/scrape.py`.
- **Test Plan:** Diff check. A scrape-flow edit is a failed review for this proposal.

**Do Not Build:** a new exfil channel, or a threshold bump that hides 108.

## Broadcast Delivery

### 1. Fix/Log — Classify `empty_content` against the three words in the error

- **Evidence:** `empty_content` 30 is why broadcast alert is on (threshold 5). `send_message` raises `BroadcastSendError("empty_content", ...)` only when `media_type == "text"` and the stripped content is empty. The message string says there is no text, caption, or media. The reason is terminal in `broadcast.py`. A honeypot broadcast test already expects the reason. It is not a matrix across text, caption, and media.
- **Baseline → Target:** Baseline: 30 terminal failures with one label. Target: a unit matrix that pins when the raise happens. Text with empty content raises. A non-text media type does not raise `empty_content` from this branch. A non-empty text body does not raise. Threshold stays 5.
- **Cost:** None.
- **RAM fit:** Test only. No worker memory change.
- **Effort:** Small. Tests around `BroadcasterService.send_message`. No send to Telegram.
- **Human Eval:** The operator can trust that the 30 are the text-empty path, not a media outage, or the new test fails and tells us the branch is wider than the `if`.
- **Agent Eval:** Three fixtures, one raise, two non-raises. No network.
- **Test Plan:** `pytest tests/unit/test_honeypot_service_broadcast.py -q -k empty_content` plus the new matrix in that file or a sibling. Assert `retryable is False`.

### 2. Streamline — The empty queue is already a successful no-op

- **Evidence:** `flow.broadcast_pending` was named 203 times in 24h. The prior hour logged `No pending broadcasts`, which is the empty-queue return in `_broadcast_logic`. That line is reached only when `ENABLE_RAW_MESSAGE_BROADCAST` is true. The flag defaults to False and the disabled path is a different return string plus `metrics.inc("broadcast.disabled_run")`.
- **Baseline → Target:** Baseline: a minute beat that finds nothing and says so. Target: leave that path alone while the flag is true. When the flag is false, beat should not enqueue the task (disabled-schedule gate). Do not add a second broadcaster to "fill" the empty queue.
- **Cost:** None.
- **RAM fit:** Skipping a disabled enqueue saves a slot on the concurrency-6 worker. It does not change the 4g limit.
- **Effort:** Small, and only the flag-false branch is code. The flag-true empty queue is not a bug.
- **Human Eval:** With the flag on and an empty queue, Flower still shows the task succeeding. With the flag off, the task is absent from the schedule.
- **Agent Eval:** Flag false: schedule key `broadcast-every-minute` is removed and `broadcast.disabled_run` is not required because the task never starts. Flag true and no rows: return value is still `No pending broadcasts.`
- **Test Plan:** Two tests on the schedule gate, plus the existing empty-queue return left untouched. Do not delete the log line in this proposal.

**Do Not Build:** a second sender, a lower batch size, or a higher failure threshold.

## Honeypot Webhook

### 1. Fix/Log — Count the two silent rejects

- **Evidence:** `receive_webhook_update` in `app/api/routers/honeypot.py` returns `{"ok": true}` when `HONEYPOT_SECRET` is unset (warning: receiver called but no secret configured) and when the header fails `hmac.compare_digest` (warning: missing/wrong secret token). Both hide the reject from metrics. Later `{"ok": true}` returns (allowlist, inactive credential, bad `update_id`) are out of this item.
- **Baseline → Target:** Baseline: both rejects look like accepted updates. Target: `metrics.inc("honeypot.reject.secret_unset")` or `metrics.inc("honeypot.reject.bad_header")`, then the same `{"ok": true}` body. No status-code change. No secret and no header value in the metric name or the log.
- **Cost:** None.
- **RAM fit:** Two fixed Redis counter names. Acceptable under 256mb `noeviction`. Do not add a key per credential.
- **Effort:** Small. Two call sites in `honeypot.py` and two tests.
- **Human Eval:** After a bad header, the HTTP body is still `{"ok": true}` and the bad-header counter has moved.
- **Agent Eval:** Unset secret increments only `honeypot.reject.secret_unset`. A wrong header increments only `honeypot.reject.bad_header`. Both responses equal `{"ok": true}`.
- **Test Plan:** Extend `tests/unit/test_honeypot_pipeline.py`. Monkeypatch `metrics.inc`. Assert call names and the body. Assert the response is not 401 or 403.

### 2. Streamline — Do not widen the counter in the same change

- **Evidence:** The same function returns `{"ok": true}` for an allowlist miss and an inactive credential. Those are real drops, but they are not the two branches this proposal was asked to instrument. Widening the change mixes a metrics patch with policy.
- **Baseline → Target:** Baseline: four silent 200s. Target of this change: the two named branches counted. The other 200s stay as they are until a later item.
- **Cost:** None.
- **RAM fit:** Keeps the new key count at two.
- **Effort:** Review rule, not code.
- **Human Eval:** The operator is not told that allowlist drops are counted.
- **Agent Eval:** A test for the allowlist return does not expect a new metric.
- **Test Plan:** The new tests name only `secret_unset` and `bad_header`. A third metric name fails review.

**Do Not Build:** a non-200 response, a new webhook service, or a path-secret URL. `getWebhookInfo` would expose a path secret; the receiver comment already says so.

## Admin Bot

### 1. Fix/Log — Count connect timeouts without failing the healthy listener

- **Evidence:** The optional bot is 0.25 CPU / 192m. Its healthcheck is the mtime of `/tmp/bot_alive` (touched by the loop, stale after 60s). On 2026-12-01 the containers, including the bot if it was one of the 11, were healthy. The prior hour still had Telegram connect `TimeoutError` warnings, and the tasks completed. An older bot outage (timeouts against the Bot API) is history, not the live claim.
- **Baseline → Target:** Baseline: a timeout is a warning beside a healthy container. Target: increment `bot.connect_timeout` and leave the `/tmp/bot_alive` healthcheck alone. Do not mark the container unhealthy for a warning that the task survived.
- **Cost:** None.
- **RAM fit:** One fixed counter. The bot stays inside 192m.
- **Effort:** Small, and only if the warning site is in the bot listener. If the warning is only on the worker, do not add a second increment here. One counter, at the site that logs the warning.
- **Human Eval:** The bot container stays healthy. A timeout tally exists.
- **Agent Eval:** A timeout then a continued loop still updates the alive file. The counter increments once.
- **Test Plan:** Unit-test the loop's exception path with a fake clock and a fake `TimeoutError`. Assert the health file logic is not inverted.

### 2. Streamline — One listener

- **Evidence:** Compose already runs `python -m app.services.bot_listener` under profile `bot`. A second admin framework would need another 192m and another Telegram session.
- **Baseline → Target:** Baseline: one bot process. Target: the same process.
- **Cost:** None.
- **RAM fit:** Stays at 192m. No new container.
- **Effort:** None.
- **Human Eval:** No new bot token to provision.
- **Agent Eval:** Compose still has one `bot` service.
- **Test Plan:** Diff check on `docker-compose.yml` bot `command`. It stays `python -m app.services.bot_listener`.

**Do Not Build:** a second bot process or a change that treats a survived timeout as a dead container.

## Scheduler

### 1. Streamline — Do not enqueue the redirect sweep when the bot username is empty

- **Evidence:** Beat key `honeypot-redirect-sweep-30s` schedules `flow.honeypot_redirect_sweep` every 30.0 seconds. The task takes a Redis lock, then `_honeypot_redirect_sweep_logic` returns `{status: skipped, reason: redirect_bot_not_configured}` when `HONEYPOT_REDIRECT_BOT` is empty. The prior hour showed that skip. The 24h sample named the task 384 times. The default in `app/core/config.py` is `""`.
- **Baseline → Target:** Baseline: beat enqueues a no-op every 30s. Target: `honeypot-redirect-sweep-30s` is absent from the schedule when the setting is empty, and present when it is non-empty. The task function stays for a later enablement. Do not send any redirect.
- **Cost:** None.
- **RAM fit:** Removes a 30s task from a concurrency-6 worker that is already logging the skip. No limit change. Beat stays 192m.
- **Effort:** Small. A filter applied to the existing `beat_schedule` dict. Do not rewrite the rest of the dict.
- **Human Eval:** With an empty username, Flower does not show a 30s sweep. With a username set, the sweep returns.
- **Agent Eval:** Calling the filter with bot `""` drops the key. Calling it with a non-empty name keeps the key and the 30.0 schedule.
- **Test Plan:** `pytest tests/unit/test_disabled_schedule_gate.py -q -k empty_redirect_bot_omits_sweep`. Pass: key omitted when empty, kept when set. Fail: the key is unconditional.

### 2. Streamline — Same filter for alert sends and for raw broadcast when the flag is off

- **Evidence:** `FINDING_ALERTS_ENABLED` defaults False, and three tasks already return skipped: `flow.route_finding_deltas` (beat `route-finding-deltas-5min`), `flow.daily_findings_digest` (`daily-top-findings-0805-utc`), `flow.weekly_finding_alerts` (`weekly-finding-alert-coverage`). `ENABLE_RAW_MESSAGE_BROADCAST` defaults False, and `flow.broadcast_pending` returns the disabled string before it does work. Live logs of `No pending broadcasts` mean the flag was on for those runs, so this filter must not drop the key in that case.
- **Baseline → Target:** Baseline: beat enqueues work the task will refuse. Target: the three finding-alert keys are omitted only when `FINDING_ALERTS_ENABLED` is false. `broadcast-every-minute` is omitted only when `ENABLE_RAW_MESSAGE_BROADCAST` is false. `flow.produce_findings`, the findings canary, and `firehose-github-events-30s` stay.
- **Cost:** None.
- **RAM fit:** Fewer refused tasks on the same worker. No new memory.
- **Effort:** Small, after item 1 is green. Same filter function.
- **Human Eval:** Turning the flag on brings the key back without a code edit. Turning it off removes the key.
- **Agent Eval:** Four boolean cases, one per flag, assert key presence.
- **Test Plan:** Same test module, four cases. This item is Do Next, not Do Now.

**Do Not Build:** a new scheduler, or a gate that drops `flow.produce_findings` and the canaries.

## Health Monitoring

### 1. Fix/Log — Lock the alert predicate

- **Evidence:** `get_operational_health` starts at `status: healthy` and sets `degraded` when `failures.broadcast_failures.alert` or `failures.scrape_terminal_reasons.alert` is true (also on bad queue or canary state). `_failure_summary` sets `alert` with `any(count >= threshold)`. Defaults are 5 and 10. The operator snapshot (empty_content 30, scrape terminal 108) is degraded for that reason. No test asserts the alert from a count.
- **Baseline → Target:** Baseline: a query-failure test only. Target: a contract test. One reason count `>=` threshold makes that section's `alert` true and, with queues and canary stubbed healthy, makes `status` `degraded`. A count of `threshold - 1` leaves `alert` false. The test must not raise the threshold.
- **Cost:** None.
- **RAM fit:** Test only.
- **Effort:** Small. `tests/test_health_readiness.py`. Stub Redis and `_recent_audit_rows`. Do not call the live endpoint.
- **Human Eval:** A reviewer can see the degraded bit is tied to the existing threshold, not to a new number.
- **Agent Eval:** Fixtures at `threshold - 1` and `threshold` for both broadcast and scrape. Four asserts on `alert`, two on `status`.
- **Test Plan:** `pytest tests/test_health_readiness.py -q -k operational_alert_true_when_count_exceeds_threshold`. Pass: alert is true at `>=` threshold. Fail: alert stays false, or the test edits the default constants.

### 2. Fix/Log — Thresholds stay 5 and 10

- **Evidence:** The operator report is degraded because 30 > 5 and 108 > 10. Raising the constants would silence a real split (timeout 67, invite 39) and a real terminal broadcast reason. The code comparison is `>=`, which is stricter than a plain "exceeds" check and must stay.
- **Baseline → Target:** Baseline: defaults 5 and 10. Target: the same digits in `app/core/config.py`.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** A guard, not a feature.
- **Human Eval:** The operational page can stay red. That is the point.
- **Agent Eval:** The source lines still read `BROADCAST_FAILURE_ALERT_THRESHOLD: int = 5` and `SCRAPE_REASON_ALERT_THRESHOLD: int = 10`.
- **Test Plan:** `python -c "from pathlib import Path; t=Path('app/core/config.py').read_text(); assert 'BROADCAST_FAILURE_ALERT_THRESHOLD: int = 5' in t and 'SCRAPE_REASON_ALERT_THRESHOLD: int = 10' in t"`. Do not instantiate `Settings`. That loads the env.

**Do Not Build:** a higher threshold, a mute flag, or a green override.

## Metrics and Stats

### 1. Fix/Log — Do not turn the log grep into an SLA

- **Evidence:** 2785 lines contain `succeeded`. 59 lines match a failure regex that can hit payload text such as `failed: 0`. Publishing a ratio from those two numbers is a false SLA. The top task table is the same kind of count.
- **Baseline → Target:** Baseline: a tempting ratio. Target: dashboards and this proposal quote the line counts as line counts. A real failure total needs a structured result field, which this item does not add.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** Documentation plus review. No metrics backend.
- **Human Eval:** A status update says "2785 succeeded-lines, 59 contaminated failure-lines", not a percent.
- **Agent Eval:** The proposal text and the Do Now diff do not contain a success-rate percent derived from those two figures.
- **Test Plan:** Reviewer grep of the PR description for `97.9` fails the PR. No unit test.

### 2. Streamline — Measure `refresh_monitor_stats` before any cache

- **Evidence:** The task calls `db.rpc("refresh_monitor_stats")` and returns. Beat key `stats-refresh-every-minute` uses `crontab(minute="*")`. The 2026-11-28 diagnosis: 45,611 calls, mean 577 ms, largest slow query, because it runs every minute. The 195 line count from 2026-12-01 is not a re-measurement of that RPC. A blind cache or a slower schedule could hide a real regression or serve stale monitor numbers.
- **Baseline → Target:** Baseline: one RPC per minute, uncached. Target: leave it. A later change is allowed only with a note that records before and after for that RPC (call count and mean ms). The November numbers are the reason to measure, not the new baseline.
- **Cost:** None until a measured change. No extra Redis.
- **RAM fit:** A cache of the RPC result would sit in Redis under `noeviction`. Do not add it blindly. The 4g worker is not the bottleneck named in the diagnosis. The database time is.
- **Effort:** Guard now. Measurement later, outside Do Now.
- **Human Eval:** Monitor stats keep moving every minute.
- **Agent Eval:** `stats_refresh.py` still contains a single `db.rpc("refresh_monitor_stats")` and no cache, unless `docs/measurements/refresh_monitor_stats.md` exists and contains the words before and after.
- **Test Plan:** `python -c "from pathlib import Path; src=Path('app/workers/tasks/flows/stats_refresh.py').read_text(); note=Path('docs/measurements/refresh_monitor_stats.md'); bare=src.count('db.rpc(\"refresh_monitor_stats\")')==1 and 'cache' not in src.lower(); measured=note.exists() and 'before' in note.read_text().lower() and 'after' in note.read_text().lower(); assert bare or measured"`.

**Do Not Build:** a metrics warehouse, a percent SLA, or a cache without the measurement note.

## User-Agent Sessions

### 1. Fix/Log — A connect timeout is not a corrupt session

- **Evidence:** Sessions live on the shared `sessions` volume. `tests/unit/test_user_agent_session_integrity.py` already asserts a transient SQLite lock does not quarantine a session. The prior hour's Telegram `TimeoutError` still completed the task. Quarantine-on-any-exception was a confirmed bug on 2026-11-12. This proposal does not re-open that diagnosis. It refuses to treat the new timeout warning as a reason to rename `.session` files.
- **Baseline → Target:** Baseline: lock errors stay in rotation. Target: a connect `TimeoutError` also leaves the session file name unchanged.
- **Cost:** None.
- **RAM fit:** No change. No new session broker.
- **Effort:** Small, only if the timeout path currently calls the quarantine rename. If it does not, the test is the whole change.
- **Human Eval:** After a timeout, the same `.session` file is still the one the worker lists.
- **Agent Eval:** A fake timeout does not rename the temp session file. A fake malformed SQLite file still may.
- **Test Plan:** Add a case beside `test_transient_sqlite_lock_does_not_quarantine_a_session`. Assert the path still ends in `.session`.

### 2. Streamline — The volume remains the session store

- **Evidence:** Compose mounts `sessions` into the worker, beat, and bot. Discovery and leases already live in `app/services/_user_agent/session_lifecycle.py`.
- **Baseline → Target:** Baseline: files on the volume plus the existing lease. Target: the same. No database of session bytes.
- **Cost:** None.
- **RAM fit:** Avoids loading every session into Redis (256mb, `noeviction`).
- **Effort:** None.
- **Human Eval:** No migration of session files.
- **Agent Eval:** Compose volume `sessions` is still mounted on the worker.
- **Test Plan:** Diff check only if compose is touched.

**Do Not Build:** a new session database, or a quarantine rule for timeouts.

## Media Processing

### 1. Streamline — Keep ASR/OCR on the heavy worker

- **Evidence:** `worker-heavy` is 2 CPU / 2g, `--concurrency=1`, queue `heavy`, profile `heavy`. The compose comment says the whisper model must not compete with the 4g worker. `media.sweep_archive` already runs hourly on the main schedule.
- **Baseline → Target:** Baseline: heavy tasks are isolated. Target: they stay isolated. Do not move ASR/OCR onto the concurrency-6 worker.
- **Cost:** None. The heavy image is already the opt-in cost.
- **RAM fit:** Heavy stays at 2g. The main worker stays at 4g.
- **Effort:** None.
- **Human Eval:** A media backlog shows up on the heavy queue, not as worker OOM.
- **Agent Eval:** `docker-compose.yml` `worker-heavy` command still contains `--concurrency=1` and `-Q heavy`.
- **Test Plan:** A compose diff that sets heavy concurrency above 1 fails review for this proposal.

### 2. Fix/Log — Do not call a media row `empty_content`

- **Evidence:** The raise in `send_message` is guarded by `media_type == "text"`. The operator's 30 `empty_content` events are that branch. Media types are a different path (archive sweep, heavy queue).
- **Baseline → Target:** Baseline: one terminal reason. Target: the classifier matrix in Broadcast Delivery proves a non-text row does not raise `empty_content` from this `if`. No new transcoder.
- **Cost:** None.
- **RAM fit:** No ffmpeg and no extra model on the 4g worker.
- **Effort:** Covered by the broadcast matrix. No second project.
- **Human Eval:** A photo with an empty caption is not explained as `empty_content` unless the test shows the guard is wrong.
- **Agent Eval:** Fixture `media_type="photo"` does not raise `empty_content` from that branch.
- **Test Plan:** Same matrix as Broadcast item 1.

**Do Not Build:** Whisper on the main worker, or a new media pipeline.

## Semantic Search

### 1. Streamline — Stay on MiniLM

- **Evidence:** `embed-api` is 1 CPU / 2g because sentence-transformers pulls PyTorch, and the compose comment says 2g is enough for MiniLM. `app/services/embed_api.py` pins `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, max batch 64. The 2026-11-28 diagnosis: `message_embeddings` 223 MB, one 384-d vector per message, HNSW index about 87 MB. A larger model does not fit the memory story and would rewrite the corpus.
- **Baseline → Target:** Baseline: local MiniLM behind `embed-api:8020`, loopback on the host. Target: the same model id and the same 384 dimensions.
- **Cost:** No hosted embedding API.
- **RAM fit:** Stays inside the 2g limit. Do not raise `EMBED_API_MEM_LIMIT` for a bigger model.
- **Effort:** None.
- **Human Eval:** Semantic search, if used, still returns 384-d neighbors from the current index.
- **Agent Eval:** `MODEL_ID` and `DIMENSIONS` in `embed_api.py` are unchanged.
- **Test Plan:** Existing `tests/unit/test_embed_api.py` still expects `all-MiniLM-L6-v2` and 384. Do not edit those asserts as part of this proposal.

### 2. Competitive — Search after verify, not before

- **Evidence:** TruffleHog's advantage is live verify, not a vector database. SpiderFoot's advantage on paper is module count, much of it paid APIs. Our verify step is the validation queue. Embedding every raw hit would grow the 223 MB table (November figure) with unverified text.
- **Baseline → Target:** Baseline: embeddings are a local optional path (`profile heavy`, backfill script). Target: no new embedding of unverified scanner hits. The inbox in the next section is a queue, not a vector search.
- **Cost:** No embedding vendor.
- **RAM fit:** No second model beside the 2g MiniLM service.
- **Effort:** None until the inbox exists. The inbox must not import `embed_api`.
- **Human Eval:** The operator is not asked to re-embed history.
- **Agent Eval:** The inbox module, when it is written, does not import `app.services.embed_api` or `sentence_transformers`.
- **Test Plan:** An import grep in that future test. Not a Do Now test.

**Do Not Build:** a larger embedding model, a hosted vector database, or a re-embed of the corpus.

## Retention and Cleanup

### 1. Fix/Log — Spec only for the two tables with no scheduled retention

- **Evidence:** `.agents/supabase-diag-2026-11-28.md`: `entity_edges` 91 MB and `telemetry_indicators` 41 MB have no scheduled retention. `retention_tasks.py` does not prune `entity_edges`. `telemetry_indicators` appears in manual SQL whose default is dry-run and which installs no cron. `message_embeddings` cascades from message deletion and is not an independent retention target. The diagnosis also says the scheduled retention task was not taking effect on messages and audit rows. Turning that task on would delete rows. This proposal does not do that.
- **Baseline → Target:** Baseline: no automated prune for those two tables, and an uncertain retention task elsewhere. Target: a written spec that names the tables, the November sizes, and the open question of why scheduled retention produced no audit events. No `DELETE`, no cron install, no one-off SQL.
- **Cost:** None.
- **RAM fit:** No change. Disk growth is the reason for a spec, not a license to delete.
- **Effort:** Small spec, Explore, not Do Now.
- **Human Eval:** A reader can see the two tables and the explicit "no live delete" line.
- **Agent Eval:** The spec file contains no runnable `DELETE` and no `supabase` management call.
- **Test Plan:** Reviewer rejects any PR from this proposal that edits `retention_tasks.py` or runs SQL against those tables.

### 2. Streamline — Do not "fix" retention by running it

- **Evidence:** The November note says the repo schedules `flow.automated_retention_cleanup` daily at 03:00 UTC, and the live database had no `retention.%` audit event, with old messages and old audit rows still present. The note's own conclusion is non-dispatch or a stale beat, not a request to delete. Acting on it now would be a live delete.
- **Baseline → Target:** Baseline: retention may be stale. Target: leave the task, the schedule, and the rows untouched in this upgrade.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** None.
- **Human Eval:** Row counts do not drop because of this proposal.
- **Agent Eval:** No migration file is added.
- **Test Plan:** Diff must not contain a new migration or a change to `flow.automated_retention_cleanup`.

**Do Not Build:** a live retention delete, a new prune of `entity_edges` or `telemetry_indicators`, or a cron installed from the manual SQL.

## API Endpoints

### 1. Fix/Log — Contract the operational report, do not retune it

- **Evidence:** `GET /health/operational` is monitor-key protected (`app/api/routers/health.py`, `get_operational_health`). The alert math is in `_failure_summary`. Auth coverage in `tests/test_auth.py` only checks that the route exists on the auth list. Readiness tests do not cross a threshold.
- **Baseline → Target:** Baseline: the route can flip to `degraded` with no test locking the flip. Target: the Health Monitoring contract test calls `get_operational_health` with stubs, not the network, and not the monitor key.
- **Cost:** None.
- **RAM fit:** No change. API stays 768m.
- **Effort:** The same small test as Health item 1. Do not add a field.
- **Human Eval:** The JSON shape the operator already reads stays the shape.
- **Agent Eval:** `failures.broadcast_failures` still has `total`, `by_reason`, `threshold`, and `alert`.
- **Test Plan:** The contract test asserts those four keys and the `>=` behavior. It does not print the monitor key.

### 2. Fix/Log — Honeypot success body stays exactly `{"ok": true}`

- **Evidence:** The receiver docstring says the response is always 200 because Telegram retries non-2xx. The two reject branches return `{"ok": true}` today. Changing the body would change retry behavior even if the status stayed 200.
- **Baseline → Target:** Baseline: body is `{"ok": true}` on reject. Target: the same body, plus the counter from Honeypot Webhook item 1.
- **Cost:** None.
- **RAM fit:** No change beyond the two counters.
- **Effort:** Included in that item.
- **Human Eval:** A captured webhook that fails the header check does not start a Telegram retry storm.
- **Agent Eval:** `response == {"ok": True}` in both reject tests.
- **Test Plan:** Same pytest as the counter. Fail if the body gains an `error` key.

**Do Not Build:** a public unauthenticated operational endpoint, or a honeypot status code change.

## Frontend Dashboard

### 1. Streamline — Do not put the monitor key in the browser

- **Evidence:** `/health/operational` depends on `require_monitor_key`. The Next.js app (`frontend/`, Next 16, vitest) already talks to Supabase with a public anon key baked at build time (`NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_KEY` build args). The monitor key is not a public key. This proposal does not read `.env` and does not name the key.
- **Baseline → Target:** Baseline: no contract that the dashboard shows operational reasons. Target: still no client fetch of `/health/operational`. A later panel, if any, is a server route that reads the reason-ledger file.
- **Cost:** None.
- **RAM fit:** No new frontend container and no new browser polling of the API.
- **Effort:** Review rule until the ledger file exists.
- **Human Eval:** The operator does not paste the monitor key into frontend env.
- **Agent Eval:** A frontend diff contains no `MONITOR` key and no `NEXT_PUBLIC` variable for it.
- **Test Plan:** Grep the frontend diff. Fail on `health/operational` fetched from a client component.

### 2. Net-New — One read-only panel after the ledger file exists

- **Evidence:** The API already returns `by_reason`. The missing piece is a place to look that is not a live call with the monitor key. The frontend test script is vitest, so a presentational component is testable without the network.
- **Baseline → Target:** Baseline: no panel. Target: a component that renders a fixture of the four scrape reasons and the `empty_content` count. It reads props, not the network. Ship it only with the reason ledger, not before.
- **Cost:** None.
- **RAM fit:** Static render. No embed model in the frontend image.
- **Effort:** Medium, and not Do Now. One component and one vitest.
- **Human Eval:** The four scrape numbers and the empty-content number are visible without Flower.
- **Agent Eval:** Vitest renders a fixture `{empty_content: 30}` and the scrape split, and the component has no `fetch`.
- **Test Plan:** `npm test` in `frontend/` for that component only, once the component exists. Not part of Do Now.

**Do Not Build:** a SpiderFoot-style module UI, or a client-side monitor key.

## Flower UI

### 1. Streamline — Put the reason split in a JSON file, not a Flower plugin

- **Evidence:** Flower is a Celery UI (`celery -A app.workers.flower_app flower`) on loopback port 5555, published on the host only at `127.0.0.1`. It refuses to start when basic auth is unset or left at the compose default. It does not know `by_reason`. The scrape split already exists in `health.py`. A Flower plugin would be a new UI surface inside a 256m sidecar.
- **Baseline → Target:** Baseline: Flower shows task names, including the 30s sweep skip. Target: Flower stays a task UI. The reason snapshot is one JSON file written by an operator command or by the existing health function's pure part. No Flower source fork.
- **Cost:** None.
- **RAM fit:** Flower stays 256m. The file is a few kilobytes, not Redis.
- **Effort:** Small. Do Next. One serializer over the `failures` object and a path the operator chooses on the host. Gitignore the file if it lands in the repo tree.
- **Human Eval:** The operator opens one JSON file and sees `empty_content`, timeout, invite, disconnect, and conflict, with the thresholds beside them.
- **Agent Eval:** The serializer is a pure function. Given the operator snapshot shape, the file's `broadcast_failures.by_reason.empty_content` is 30 only in a fixture, not hardcoded from production.
- **Test Plan:** Unit-test the serializer. Assert thresholds 5 and 10 are copied from settings, not literals in the serializer.

### 2. Fix/Log — Do not publish Flower on the tunnel

- **Evidence:** Flower binds loopback and requires non-default basic auth. cloudflared publishes the honeypot receiver, not the Flower port. The tunnel is the public path.
- **Baseline → Target:** Baseline: Flower is local. Target: Flower stays local. The reason file is the thing a human diffs, not a new public port.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** Review rule.
- **Human Eval:** Flower is still reached on the host loopback, with auth.
- **Agent Eval:** Compose Flower `ports` still start with `127.0.0.1`. The cloudflared service is not given the Flower port.
- **Test Plan:** Diff check if compose is edited for the pin bump. Flower `ports` and the cloudflared `command` stay as they are.

**Do Not Build:** a custom Flower theme or a tunnel hostname for Flower.

## Cloudflare Tunnel

### 1. Streamline — Bump the pinned image

- **Evidence:** Compose pins `cloudflare/cloudflared:2026.10.4` with the comment that `>=2026.10.2` is required. Container logs warned that 2026.10.4 is outdated. Tag `2026.11.2` exists at `https://github.com/cloudflare/cloudflared/releases/tag/2026.11.2`. The service is 0.25 CPU / 128m, command `tunnel --no-autoupdate run`, token file `.cloudflared/tunnel.env`, profiles `honeypot` and `full`. This is a pin bump, not a new product.
- **Baseline → Target:** Baseline: `cloudflare/cloudflared:2026.10.4`. Target: `cloudflare/cloudflared:2026.11.2`. Stay on a dated tag. Do not use `:latest`. Do not print the tunnel token or any hostname.
- **Cost:** No new Cloudflare product.
- **RAM fit:** Same 128m limit. Do not raise it for the bump.
- **Effort:** Small. Do Next. One image line, recreate that container only, after the Do Now tests are green.
- **Human Eval:** `docker compose` shows the new tag and the container becomes healthy.
- **Agent Eval:** The image string is exactly `cloudflare/cloudflared:2026.11.2`. The command is still `tunnel --no-autoupdate run`.
- **Test Plan:** `docker compose --profile honeypot config` (or the profile already in use) and confirm the image line. Then the container health check below. No live request to the public hostname.

### 2. Fix/Log — A healthcheck on the existing service

- **Evidence:** The compose service has no `healthcheck` today. API, worker, beat, bot, and flower do. A pin bump without a healthcheck repeats the "outdated" surprise as a silent unhealthy tunnel.
- **Baseline → Target:** Baseline: Docker reports the tunnel as running because the process started. Target: a local process healthcheck that does not dial the public hostname and does not print the token. If cloudflared has no stable local probe in this image, the check is `pgrep`/`pidof` of the tunnel process plus a non-zero uptime, documented as a shortcut.
- **Cost:** None.
- **RAM fit:** Negligible inside 128m.
- **Effort:** Small, shipped with the pin bump.
- **Human Eval:** After recreate, the cloudflared container is healthy, not merely started.
- **Agent Eval:** Compose config for `cloudflared` contains a `healthcheck` whose test does not include `http` to an external host.
- **Test Plan:** `docker inspect` the health status after recreate and record healthy or not. Fail the bump if the container restart loop starts. Do not paste inspect output that contains env.

**Do Not Build:** a second ingress, a public port, or an image tag of `:latest`.

---

## New categories

### Verified-only operator inbox (10x Bet)

One queue of bots that already passed live `getMe`, with a permission summary from the `getMe` / `getWebhookInfo` payloads we already fetch. Not a new scanner. Not a new model.

RAM and cost tradeoff: version 1 adds zero RAM and zero vendor cost. It is a read model over validation results the worker already produces (the 761-line hot path). It becomes expensive only if a later version adds a local model. That model would be a new container. `embed-api` is already 2g for MiniLM and is the wrong place to put a general model. Do not add it. The 4g worker stays a Celery worker.

#### 1. 10x Bet — The inbox is a filter, not a crawler

- **Evidence:** Live verify is the gap Gitleaks does not fill and the step TruffleHog advertises. This repo already has `validation.dispatch_pending`, a one-hour getMe cache, and `getWebhookInfo` in the scraper strategy. The honeypot receiver comment says a webhook URL read back from `getWebhookInfo` can leak a path secret.
- **Baseline → Target:** Baseline: verified bots are rows in the existing store, unread as a queue. Target: one list. A row requires a successful getMe. Columns: bot id, username, the boolean flags present in that payload, webhook host only, pending update count, last error string truncated. No raw webhook URL. No token.
- **Cost:** Zero in v1. No TruffleHog enterprise license.
- **RAM fit:** Zero extra. No new container. A later local model is a rejected default, not a phase-2 assumption.
- **Effort:** Medium. Explore, after Do Now. One query and one pure formatter. No beat entry.
- **Human Eval:** The operator opens one list and sees only bots whose getMe succeeded, with permissions, and cannot copy a webhook URL or a token from it.
- **Agent Eval:** A fixture with one good getMe and one 401 produces one row. The row's JSON, serialized, does not contain `https://` and does not contain the token string.
- **Test Plan:** Pure function test. Assert host-only using a fixture URL whose path looks like a secret. Assert the path is absent.

#### 2. Fix/Log — Redaction is part of the feature, not a follow-up

- **Evidence:** `app/api/routers/honeypot.py` documents that `getWebhookInfo` returns the full webhook URL. Path secrets were removed from our receiver for that reason. An inbox that shows the URL undoes that.
- **Baseline → Target:** Baseline: strategies store webhook evidence fields including `getWebhookInfo_status`. Target: the inbox formatter drops the URL and keeps the host. If the URL does not parse, the host field is empty rather than the raw string.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** Included in the formatter. A separate review cannot waive it.
- **Human Eval:** A hostile fixture URL does not appear in the rendered row.
- **Agent Eval:** The test fixture path is a unique sentinel. The sentinel is absent from the output.
- **Test Plan:** The same unit test as item 1. Fail on the sentinel.

**Do Not Build:** a new scanner, a local LLM, or a view that prints tokens or full webhook URLs.

### Reason ledger (Net-New)

Persist the operational reason counts `health.py` already computes, so a human and a test can diff day over day. Do not raise thresholds to make the diff boring.

#### 1. Net-New — One JSON snapshot, not a new table

- **Evidence:** `_failure_summary` already returns `broadcast_failures` and `scrape_terminal_reasons` with `total`, `by_reason`, `threshold`, and `alert`. The operator snapshot is empty_content 30 and the scrape split 67/39/1/1. Redis is 256mb `noeviction`, and metric keys have no TTL, so the ledger must not be a Redis stream. A new table would join the retention problem this proposal refuses to delete its way out of.
- **Baseline → Target:** Baseline: the counts exist only in a live response that needs the monitor key. Target: one JSON file, rewritten on a slow cadence (the existing 30-minute heartbeat is enough), gitignored, containing the `failures` object and a date. A human diffs two files. A test diffs two fixtures.
- **Cost:** None.
- **RAM fit:** Kilobytes on disk. No Redis key. API stays 768m.
- **Effort:** Small. Do Next, beside the Flower item, because it is the same serializer.
- **Human Eval:** Two days of files show whether empty_content moved, without a SQL client and without a threshold edit.
- **Agent Eval:** Given two fixtures, a diff helper reports the integer delta per reason. Missing reasons are zero, not an exception.
- **Test Plan:** Unit-test the diff helper. Assert threshold fields in the file match settings (5 and 10) and are not rewritten.

#### 2. Fix/Log — The ledger must not be able to clear an alert

- **Evidence:** Alerts fire from live audit rows in `_failure_summary`, not from a file. A file that became the source of truth could be edited or truncated to force `alert: false`.
- **Baseline → Target:** Baseline: live audit rows decide `alert`. Target: the file is a copy. `get_operational_health` still computes `alert` from rows. The file is not read by the health endpoint.
- **Cost:** None.
- **RAM fit:** No change.
- **Effort:** Included. A comment at the writer: the file is not an input to the alert.
- **Human Eval:** Deleting the file does not turn the operational report green.
- **Agent Eval:** `get_operational_health` tests still pass with the file absent.
- **Test Plan:** The contract test does not create the file. A separate test writes a file that says `alert: false` and asserts the endpoint result is unchanged.

**Do Not Build:** a time-series database, a Redis stream of reasons, or a threshold change.

### Disabled-schedule gate (Streamline)

Beat entries that are config-off should not enqueue. The task functions keep their internal checks as defense in depth.

#### 1. Streamline — Redirect sweep, Do Now

- **Evidence:** Same as Scheduler item 1. Empty `HONEYPOT_REDIRECT_BOT` returns `redirect_bot_not_configured` after enqueue. Schedule is every 30s. Touch-2, touch-3, and proactive outreach use the same empty-bot condition in `honeypot_redirect_tasks.py` but are daily or 6-hourly, not the 30s noise. Do Now gates the 30s key only: `honeypot-redirect-sweep-30s`.
- **Baseline → Target:** See Scheduler item 1. Internal skip in `_honeypot_redirect_sweep_logic` stays, so a stale worker still no-ops if a beat from an old process delivers one.
- **Cost:** None.
- **RAM fit:** Less lock traffic on Redis (`theprawnhunter:lock:honeypot_redirect_sweep` is taken today even when the bot is unset).
- **Effort:** Small. The Do Now slice.
- **Human Eval:** The 30s skip disappears from the worker log when the username is empty.
- **Agent Eval:** Filter test plus a unit test that the logic function still returns `redirect_bot_not_configured` if called directly with an empty setting.
- **Test Plan:** The Scheduler item 1 pytest. Pass/fail line is in the ledger.

#### 2. Streamline — Finding-alert sends and raw broadcast

- **Evidence:** Same as Scheduler item 2. Flags default off. Live `No pending broadcasts` means the broadcast flag is on in that environment, so the filter must key off the flag, not off the log line.
- **Baseline → Target:** See Scheduler item 2. Implement after the sweep test is green.
- **Cost:** None.
- **RAM fit:** Fewer skipped tasks. Beat stays 192m.
- **Effort:** Small. Do Next.
- **Human Eval:** Flags in config match what Flower shows.
- **Agent Eval:** The three finding-alert keys and `broadcast-every-minute` follow their flags. Producer and canary keys do not.
- **Test Plan:** The four cases on the same filter. Not the Do Now command.

**Do Not Build:** a beat rewrite, a new queue, or removal of the in-task checks.

---

## Prioritization ledger

### Do Now

Ship these before any pin bump, ledger file, or inbox. Each line is the pass/fail command an agent runs. Tests named here are not in the tree until that item is implemented. Guards that read source are runnable today.

1. Skip honeypot redirect enqueue when `HONEYPOT_REDIRECT_BOT` is empty. Filter `honeypot-redirect-sweep-30s` only. Leave the in-task skip in place.
   Pass/fail: `pytest tests/unit/test_disabled_schedule_gate.py -q -k empty_redirect_bot_omits_sweep`

2. Honeypot reject counter for secret-unset and bad header. Body stays `{"ok": true}`. No other branch. No secret in the metric name.
   Pass/fail: `pytest tests/unit/test_honeypot_pipeline.py -q -k reject_counter_keeps_ok_body`

3. Contract test: operational `alert` is true when a reason count is `>=` the threshold, and `status` is `degraded` when that is the only bad signal. Do not change `>=` to `>`.
   Pass/fail: `pytest tests/test_health_readiness.py -q -k operational_alert_true_when_count_exceeds_threshold`

4. Do not raise thresholds. Defaults stay 5 and 10.
   Pass/fail: `python -c "from pathlib import Path; t=Path('app/core/config.py').read_text(); assert 'BROADCAST_FAILURE_ALERT_THRESHOLD: int = 5' in t and 'SCRAPE_REASON_ALERT_THRESHOLD: int = 10' in t"`

5. Document the 18 mutmut survivors as equivalent. Do not edit the markers and do not drop them from `.mutmut-baseline.txt`. Add one comment on `_is_transient_db_error`: the 18 survivors (`mutmut_24` through `mutmut_41`) are case or string edits, and they do not change the branch because `str(e)` is lowercased first.
   Pass/fail: `python -c "from pathlib import Path; b=Path('.mutmut-baseline.txt').read_text(); assert b.count('_is_transient_db_error__mutmut_')==18; src=Path('app/core/db_retry.py').read_text(); assert 'equivalent' in src.lower() and '.lower()' in src"`

6. Do not slow or cache `refresh_monitor_stats` without a measured before/after of that RPC. The November figures (45,611 calls, mean 577 ms) are not a new baseline.
   Pass/fail: `python -c "from pathlib import Path; src=Path('app/workers/tasks/flows/stats_refresh.py').read_text(); note=Path('docs/measurements/refresh_monitor_stats.md'); bare=src.count('db.rpc(\"refresh_monitor_stats\")')==1 and 'cache' not in src.lower(); measured=note.exists() and 'before' in note.read_text().lower() and 'after' in note.read_text().lower(); assert bare or measured"`

### Do Next

After the six Do Now commands pass:

- Finish the disabled-schedule gate for `route-finding-deltas-5min`, `daily-top-findings-0805-utc`, and `weekly-finding-alert-coverage` when `FINDING_ALERTS_ENABLED` is false, and for `broadcast-every-minute` when `ENABLE_RAW_MESSAGE_BROADCAST` is false. Do not drop producer or canary keys.
- `empty_content` classifier matrix (text empty raises; non-empty text does not; non-text media does not take this branch).
- Reason snapshot: the scrape and broadcast `by_reason` object, already computed in `health.py`, written to one JSON file. Not a Flower plugin. Thresholds copied from settings.
- cloudflared pin bump from `cloudflare/cloudflared:2026.10.4` to `cloudflare/cloudflared:2026.11.2`, dated tag only, plus a local healthcheck that does not dial a public hostname and does not print the token.

### Explore

- Verified-only inbox, v1, zero extra RAM, redacted webhook host, no new scanner and no local model.
- `entity_edges` and `telemetry_indicators` retention as a spec only. No live delete, no new cron, no "make the existing retention task run" change. That task deleting rows is a live delete.

### Do Not Copy

- TruffleHog enterprise, and the OSS detector catalog (do not port hundreds of detectors).
- Gitleaks as a replacement for this pipeline, including a git-only scanner in front of Telegram verify.
- SpiderFoot's module catalog and its UI.
- OpenCTI or an MISP server.
- A full star-import rewrite (the given 2739 F405 count) and full-repo mypy at zero. The ratchet stays the nine-file list.
- Another paid search API, including GitHub Secret Protection as a dependency of this hunter.

## Suggested implementation order

The six Do Now items are independent except that item 4 is the constant lock item 3 must not violate. Run item 4's guard before and after item 3. Item 1 and item 2 touch different files (`celery_app.py` versus `honeypot.py`). Item 5 touches only a comment in `db_retry.py`. Item 6 is a refusal unless a measurement note exists.

Files a Do Now agent may edit: `app/workers/celery_app.py`, `app/api/routers/honeypot.py`, `app/core/db_retry.py` (comment only), `tests/unit/test_disabled_schedule_gate.py` (new), `tests/unit/test_honeypot_pipeline.py`, `tests/test_health_readiness.py`. No compose edit, no migration, no frontend edit, no scanner, no threshold edit, no `retention_tasks.py` edit.
