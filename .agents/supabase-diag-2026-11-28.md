# Supabase quota diagnosis — `finjklyfedduvtzqjqad`

Date: 2026-11-28
Mode: read-only investigation — no application code, data, schema, or configuration was changed.

## Conclusion

The quota breach is real and is driven by three separate mechanisms:

1. **Retention is not taking effect in the live project.** The repository schedules
   `flow.automated_retention_cleanup` daily at 03:00 UTC, but the live database has
   no `retention.%` audit event and still contains 27,713 immediately-deletable
   old messages plus 10,964 audit rows older than the configured seven-day limit.
   There is no recorded permanent failure for the task, so the evidence points to
   non-dispatch, a stale deployed Beat schedule, or a deployment/configuration
   mismatch—not an exhausted task retry.
2. **Two large growth tables have no automated retention route.**
   `entity_edges` (91 MB) is never pruned by `retention_tasks.py`; the manual
   retention operation does not cover it either. `telemetry_indicators` (41 MB)
   appears in the manual SQL only, whose safe default is dry-run and which
   installs no cron job. `message_embeddings` has no independent retention, but
   its foreign key cascades when its source messages are successfully deleted.
3. **Very frequent PostgREST reads are the common cause of slow queries, log
   ingest, and likely database egress.** The last 24 hours produced 65,764
   API-gateway log records (26.9 MB of `event_message` text alone); 14,250 GETs
   to `exfiltrated_messages` account for 14.9 MB (55%) of that visible volume.
   The billing meter reports 2.6 GB log ingest, so the visible message-text total
   is a lower bound—structured log attributes also count. The API-log endpoint
   does not expose response bytes, so it cannot apportion the reported 7.8 GB
   egress precisely by endpoint.

## Live database measurement

Read at approximately 2026-11-28 15:10 UTC using only `SELECT` through the
Supabase Management API. `n_live_tup` is PostgreSQL's estimate, hence the small
difference from the dashboard row counts supplied for this investigation.

| Table | Total | Heap | Indexes | Live-row estimate | Primary storage observation | Automated retention? |
|---|---:|---:|---:|---:|---|---|
| `message_embeddings` | 223 MB | 132 MB | 91 MB | 71,185 | 87 MB HNSW vector index; one 384-d vector per message | Indirect only: `ON DELETE CASCADE` from message deletion |
| `exfiltrated_messages` | 173 MB | 67 MB | 91 MB | 80,155 | 39 MB trigram-content GIN + 16 MB FTS GIN are the largest indexes | Yes, but currently not taking effect |
| `entity_edges` | 91 MB | 41 MB | 49 MB | 123,804 | `edge_key` unique index 15 MB; evidence index 13 MB | **No** |
| `audit_logs` | 46 MB | 12 MB | 34 MB | 25,625 | event/timestamp index 16 MB; PK 9.1 MB | Yes, but currently not taking effect |
| `telemetry_indicators` | 41 MB | 20 MB | 20 MB | 86,087 | `(message_id, indicator_type, indicator_value)` unique index 11 MB | **No** in scheduled task |
| **Five tables above** | **574 MB** | **272 MB** | **285 MB** | — | 86% of the reported 664 MB database | — |

The supplied dashboard figures are consistent with the live results: 223 MB /
71,169 rows for embeddings, 173 MB / 80,139 messages, 91 MB / 123,791 edges,
46 MB audit logs, and 41 MB telemetry indicators. The remaining roughly 90 MB
of the 664 MB database is other relations, indexes, and catalog/overhead.

## Retention evidence

### What the current source actually does

- `retention-cleanup-daily` calls `flow.automated_retention_cleanup` at 03:00
  UTC ([celery_app.py](../app/workers/celery_app.py#L535)).
- The effective local configuration has cleanup enabled, `RETENTION_BATCH_SIZE`
  = 5,000, `RETENTION_AUDIT_LOG_DAYS` = 7, and message retention = 30 days.
- The claimed **10,000-row daily per-table cap is not present in current source**.
  The helper loops ten times and clamps a configured batch to 5,000
  ([retention_tasks.py](../app/workers/tasks/retention_tasks.py#L52)), yielding
  **up to 50,000 rows per predicate invocation**. `exfiltrated_messages` has
  two predicates, so its theoretical cap is 100,000 per run. The runtime cap
  can be lower when finding evidence protects rows.
- Scheduled retention only targets `audit_logs`, `keepalive_log`,
  `honeypot_updates`, `engagement_events`, and `exfiltrated_messages`
  ([retention_tasks.py](../app/workers/tasks/retention_tasks.py#L103)).
- The separate `database/operations/retention_cleanup.sql` is deliberately
  dry-run by default and installs no cron. It adds a manual rule for telemetry,
  but not entity edges.

### Current candidate backlog

| Rule | Live count | Meaning |
|---|---:|---|
| Sent messages older than 30 days | 32,289 | Meets the scheduled-message predicate before evidence protection |
| Old messages protected by `finding_evidence` | 4,576 | Cannot be deleted by the app task without changing its evidence policy |
| **Immediately deletable old messages** | **27,713** | Direct retention recovery candidate |
| Old candidate messages with embeddings | 27,978 | A successful message deletion cascades to its vector and HNSW entry |
| Audit rows older than configured 7 days | 10,964 | Contradicts the active seven-day setting |
| Audit rows older than the source default 14 days | 1,092 | Confirms even the unoverridden default is not being maintained |
| Entity edges with `last_seen_at` older than 180 days | 93 | Small current historic tail; continued hourly generation is the larger risk |
| Telemetry indicators older than 180 days | 0 | Its 41 MB is recent growth, not an old-retention backlog |

No `retention.%` event exists in `audit_logs`, and no permanent failure for
`flow.automated_retention_cleanup` exists. This is strong evidence that the
task has not completed, but it cannot by itself distinguish a missing Beat
process, a stale persisted schedule, or code/environment drift in the running
deployment. The production overlay inherits the base `beat` service, so the
repository configuration is capable of running it ([docker-compose.yml](../docker-compose.yml#L123)); the running deployment needs verification.

## HNSW and slow-query findings

`idx_message_embeddings_embedding_hnsw` is exactly **87 MB** of the 91 MB
embedding indexes. It uses `m=16` and `ef_construction=64`, as defined by the
semantic-search migration ([20261025000007_semantic_search.sql](../supabase/migrations/20261025000007_semantic_search.sql#L37)).
It is not orphaned: semantic search depends on it. Removing or rebuilding it is
therefore a recall/latency product decision, not the first quota response.
Deleting retained source messages will cascade the associated vectors; index
space may then require normal maintenance/reindex planning before it is returned
to the quota meter.

The dashboard reported 485 slow queries. The current `pg_stat_statements`
snapshot (whose reset window and threshold need not match the dashboard) has
**405 normalized statements with mean execution time >=100 ms**, accounting for
275,852 calls. Its highest cumulative-cost entries are:

| Statement shape | Calls | Mean time | Cumulative time | Code/schedule link |
|---|---:|---:|---:|---|
| `refresh_monitor_stats()` RPC | 45,611 | 577 ms | 7.31 h | Scheduled every minute; each call counts `exfiltrated_messages` twice ([disk_io_reduction.sql](../supabase/migrations/20261027000001_disk_io_reduction.sql#L11), [celery_app.py](../app/workers/celery_app.py#L313)) |
| JSON candidate-batch RPC | 20,801 | 1,039 ms | 6.00 h | High-frequency batch processing |
| `exfiltrated_messages` credential/message-id read | 90,526 | 120 ms | 3.01 h | Repeated broadcast/poll work |
| JSON candidate-batch RPC | 15,244 | 446 ms | 1.89 h | Entity/finding batch flow |
| JSON edge-batch RPC | 6,817 | 631 ms | 1.20 h | Hourly entity graph build with up to 50,000 evidence rows ([celery_app.py](../app/workers/celery_app.py#L412)) |

The source also polls GitHub and redirects every 30 seconds, dispatches
validation every 15 seconds, broadcasts every minute, produces findings every
15 minutes, and refreshes stats every minute. These cadences multiply the
database calls rather than explaining the retained data directly.

## Log ingestion and egress

The reported **2.6 GB log ingest / 1 GB allowance** is consistent with a very
chatty Database API workload. For the sampled 24 hours:

| Log source | Events | `event_message` bytes | Share of visible bytes |
|---|---:|---:|---:|
| API gateway (`edge_logs`) | 65,764 | 26,933,097 | 99.5% |
| Postgres | 665 | 88,264 | 0.3% |
| PostgREST | 1,179 | 75,218 | 0.3% |
| Realtime, pooler, Storage | 619 | 51,047 | 0.2% |

Within API-gateway logs, `GET /rest/v1/exfiltrated_messages` alone made 14,250
events and 14.9 MB of visible log text. The largest log signature was 3,176
bulk-ID GETs (`select=id&id=in...`), which emitted 10.9 MB because the UUID list
is encoded in the URL. This is a direct log-ingest cost even if response payloads
are small.

The reported **7.8 GB egress / 5 GB allowance** is separately metered: it is
data returned to clients, not log ingest. Current Supabase API logs do not
include response byte counts, so the exact endpoint split is unavailable from
this evidence. The 14,250 message GETs/day and repeated full-table/count-style
queries are the leading code-supported suspects; confirm their response sizes in
the Supabase Usage/Custom Report before assigning the 7.8 GB to any one path.

## Ranked fixes for the next approved change

1. **Restore and prove scheduled retention execution.** Inspect the live Beat
   process and its persisted schedule, confirm the deployed task import and
   effective retention env, then run/observe one controlled retention cycle.
   This recovers 27,713 safe old messages immediately and cascades their
   embeddings. It is the fastest safe DB-size reduction, but deletion needs an
   explicit retention-execution approval and a backup/evidence review.
2. **Add deliberate lifecycle policies for `entity_edges` and
   `telemetry_indicators`.** Decide the required historical horizon, then apply
   the same evidence-aware, bounded scheduled deletion approach. These tables
   account for 132 MB now and otherwise grow indefinitely. Do not use the
   archival SQL as a size fix unless its archive is outside the same database;
   its archive table retains a full JSON snapshot in the quota-bound database.
3. **Reduce the `refresh_monitor_stats()` cadence or make it event/cached
   driven.** It is the largest measured slow-query cost and runs every minute
   despite counting growing tables. A five- or fifteen-minute cached refresh is
   the smallest likely reduction in repeated reads, API logs, and egress.
4. **Remove bulk UUID lists from GET URLs and collapse repeated message reads.**
   The 3,176 bulk-ID reads/day are the largest visible log-text source. A
   server-side batch/RPC or request coalescing path avoids URL-sized log records;
   caching/idempotent reuse reduces both log events and egress.
5. **Keep the HNSW index, but make its retention consequence explicit.** Do not
   drop the 87 MB index blindly. First reclaim rows through message lifecycle
   deletion, measure semantic-search use/latency, then decide whether a smaller
   corpus, different index parameters, or a rebuild is justified.
6. **After retention is functioning, reduce audit production.**
   `scrape.classified` is 22,482 of 25,625 audit rows (88%). Aggregate or sample
   that operational event only if its compliance value permits; the seven-day
   retention setting otherwise should cap the table near half its present size.

## Verification plan for the next step

1. Capture a backup and record current per-relation sizes.
2. Prove Beat has enqueued and a worker has completed one retention task; require
   a `retention.cleanup_completed` audit event and compare candidate counts.
3. Recheck `pg_total_relation_size`, HNSW size, and the API-log source/path
   breakdown after 24 hours.
4. Use Supabase's Usage/Custom Report to compare database/API egress before and
   after the cadence/read changes; logs cannot supply response-byte attribution.
