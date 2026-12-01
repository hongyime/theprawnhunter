# Diagnosis: retention audit event and batch cap

Date: 2026-11-29 | Repo: `/home/bryan/Projects/theprawnhunter` | Status: CONFIRMED

## Symptom Contract

- Expected: each successful retention deletion writes a `retention.cleanup_completed` row and fetches up to the configured 5,000 candidates.
- Observed: the 2026-11-29 scheduled run deleted 1,773 rows without a retention audit row; prior manual run had the same audit omission. Live `limit(5000)` reads returned 1,000 rows.
- Scope: every retention completion event and every PostgREST candidate fetch.
- Reproduction: invoke `AuditLogger.log("retention.cleanup_completed")` in an async context with `_persist_to_db` patched; request 5,000 IDs from the live `audit_logs` and `exfiltrated_messages` endpoints.

## Evidence

1. `AuditLogger._should_persist("retention.cleanup_completed")` returned `False`; the control event `task_permanent_failure` returned `True` (local reproduction, 2026-11-29).
2. With `_persist_to_db` patched to count invocations, async `AuditLogger.log("retention.cleanup_completed")` produced `persist_calls=0`, without an exception (local reproduction, 2026-11-29).
3. `AuditEvent` has no retention completion member and `_should_persist` has no corresponding allow-list entry (`app/core/audit.py`).
4. The retention task computes `batch_size=5000` from the live effective settings (`RETENTION_BATCH_SIZE=5000`), but live requests `select("id").limit(5000)` returned exactly 1,000 rows for both target tables (2026-11-29).
5. The linked hosted project’s Data API configuration matches `supabase/config.toml` at `[api] max_rows = 1000`; Supabase documents this as the maximum returned rows and the hosted default (live `supabase config diff`; official Supabase CLI/API docs).

## Root Cause

`retention.cleanup_completed` is logged with a string that is absent from the AuditLogger persistence allow-list. The logger therefore returns normally before starting a persistence thread; no exception exists for the outer swallow block to catch. Separately, the hosted PostgREST `api.max_rows` setting limits each requested 5,000-row candidate fetch to 1,000 rows.

## Fix and Verification Plan

1. Define and allow-list the retention completion event, and call it via `AuditEvent`.
2. Raise only the hosted and checked-in Data API `max_rows` setting to 5,000.
3. Add focused unit coverage for the allow-list and archive-ID-restricted retention path.
4. Invoke retention once with a single `exfiltrated_messages` ID taken from `retention-candidates-20261128T153407Z.jsonl.gz`; read back that it is gone, no `finding_evidence` row was touched, the audit event exists, and a live 5,000-row read returns 5,000 rows.
