# Verification Packet — hunter retention fix (Phase 2)

- Date: 2026-11-29
- Plan file: `.agents/diagnosis/2026-11-29-retention-audit-and-batch-cap.md`
- Implementer evidence reviewed: current working-tree diff only for `app/core/audit.py`, `app/workers/tasks/retention_tasks.py`, `supabase/config.toml`, `tests/unit/test_retention_audit.py`, and `tests/unit/test_honeypot_pipeline.py`; no implementer summary or completion claim read.
- Verifier: fresh Codex verifier session, `/home/bryan/Projects/theprawnhunter`
- Repo / working-tree scope: `559fb0b90f1e175637b7d5d1d29146e7eae953a3`; the five requested files are uncommitted.

## FACT

1. The plan requires an allow-listed `retention.cleanup_completed` audit event, `api.max_rows = 5000`, focused coverage, and one restricted live cleanup. Source: plan lines 24–29.
2. The working tree adds `AuditEvent.RETENTION_CLEANUP_COMPLETED` and includes it in `AuditLogger._should_persist`; the retention task calls the constant. Source: `git diff -- app/core/audit.py app/workers/tasks/retention_tasks.py`, exit 0; current `app/core/audit.py:68,167` and `app/workers/tasks/retention_tasks.py:26-28,64-75,188-196`.
3. Live database read through the running worker's service-role client returned exactly one retention audit record: `id=54da030a-f27d-4d2b-8c4d-f1cfb41e41b3`, `event_type=retention.cleanup_completed`, `success=true`, `timestamp=2026-11-29T03:30:56.396618+00:00`, with details `{audit_logs:0, engagement_events:0, exfiltrated_messages:1, exfiltrated_messages_stale_unbroadcasted:0, honeypot_updates:0, honeypot_updates_unredirected:0, keepalive_log:0}`. The command exited 0.
4. The same live query requested 5,000 `audit_logs` IDs and received 5,000; exact table count was 22,664. Command exited 0. This is direct evidence that hosted Data API requests on project `finjklyfedduvtzqjqad` are no longer capped at 1,000.
5. `supabase/config.toml:18` is `max_rows = 5000`. A read-only `npx --yes supabase@3.4.0 config diff --remote=finjklyfedduvtzqjqad --output-format=json` exited 0, identified the production project and included `api` in comparison scope; it reported no `api` difference. It did report 17 non-API local/remote differences (auth, pooler, and storage), so there is no clean current-state proof that no unrelated remote setting changed during this phase.
6. Focused tests were rerun by the verifier: `.venv/bin/pytest -q tests/unit/test_retention_audit.py tests/unit/test_honeypot_pipeline.py`, exit 0, collected 30, passed 30, failed 0, skipped 0; one unrelated Starlette deprecation warning.
7. Tracked code/config changes are limited to the four requested tracked files, and the requested new test is untracked; the other untracked files are the supplied diagnosis, an unrelated Supabase diagnostic artifact, and this packet. `app/workers/celery_app.py`, compose files, database files, collector files, and finding-evidence code have no diff. The daily schedule remains `flow.automated_retention_cleanup` at `crontab(minute=0, hour=3)` in `app/workers/celery_app.py:535-537`.
8. The live one-row audit details in Fact 3 show the controlled cleanup deleted only one `exfiltrated_messages` row and zero rows in every other retention table. The restricted-path test asserts the only selected/deleted ID is the supplied archive ID (`tests/unit/test_retention_audit.py:14-73`). No full retention cycle was invoked by this verifier.
9. All relevant running images are stale. Source: `sha256sum` in the working tree versus `docker exec ... sha256sum` (exit 0): local `audit.py=8ee105...` and `retention_tasks.py=047a62...`; worker has `8678c2...` and `635ce3...`; worker-heavy has `8678c2...` and `fd38de...`; beat has `8678c2...` and `635ce3...`. Direct in-container reads confirm `AuditLogger._should_persist('retention.cleanup_completed')` is `False` and the retention function has no `allowed_ids_by_table` parameter. The worker consumes the `celery` queue (`docker-compose.yml:98-121`); beat publishes the schedule (`docker-compose.yml:123-148`).

## INFERENCE

- The allow-list and single-ID cleanup changes are correct in the working tree and the controlled cleanup/audit row was already exercised against the live database.
- The hosted Data API cap is 5,000 in observable behavior and matches the checked-in API setting.
- Tomorrow's 03:00 UTC task will still execute pre-fix code until the worker and beat are rebuilt and recreated. The exact required, not-run command is:

  `docker compose build worker beat && docker compose up -d --no-deps --force-recreate worker beat`

  `worker-heavy` need not be restarted for this task because it consumes only the `heavy` queue; it is nevertheless stale.

## ASSUMPTION

- The one live audit record is the controlled run described by the plan, based on its timestamp and one-row result. The record does not retain the archive ID, so the identity of the deleted row cannot be independently read back from that audit row.

## UNKNOWN

- A current remote-config comparison cannot establish a historical claim that no unrelated remote configuration changed during this phase. It shows API parity and 17 present non-API local/remote differences, but no before snapshot or remote change-history evidence was supplied.
- There is no before/after `finding_evidence` snapshot tied to the controlled archive ID. Diff scope and retention logic show no write path to that table, but temporal non-modification cannot be proved from the current count alone.

## Checks table

| Check | Verdict | Evidence |
|---|---|---|
| Allow-list and live audit behavior | PASS | Facts 2–3; live row has `success=true` |
| Hosted `api.max_rows` | PASS | Facts 4–5; live `limit(5000)` returned 5,000 |
| No unrelated remote config changed | UNAVAILABLE (no before snapshot/change history) | Fact 5; current diff reports 17 non-API differences |
| Focused tests | PASS | Fact 6; 30 collected, 30 passed |
| Scope: no Beat/schedule, full cycle, collector pause, or finding-evidence code change | PASS | Facts 7–8; current diff and live one-row audit |
| Deployment readiness for 03:00 UTC | FAIL | Fact 9; running worker and beat have pre-fix code |
| Build / types / lint | NOT APPLICABLE (not requested; focused unit suite is the acceptance check) | No build artifact changed |
| Security | PASS | No credential values were exposed; scope check found no finding-evidence write change |

## Position (verifier's own assessment vs the plan)

The working-tree implementation, database behavior, and focused test coverage satisfy the functional retention fix. The direct live API response establishes the requested 5,000-row capability.

## Challenge (strongest case the work is wrong / incomplete / unverified)

The only containers that schedule and consume the normal retention task are still built from old sources, where the event remains absent from the allow-list and the restricted cleanup parameter does not exist. Therefore the next scheduled run cannot use the fix. Separately, a time-bounded claim that unrelated hosted configuration was untouched cannot be established from current state alone.

## Verdict

Verdict: **FAIL**

Deciding facts:

- The production worker and beat contain the old source (Fact 9), so the 03:00 UTC run is not ready.
- The required read-only remote config history evidence for “no unrelated remote config changed” is unavailable (Fact 5 / UNKNOWN).
- No deployment, restart, merge, full retention cycle, or collector pause was performed by this verifier.
