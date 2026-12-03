# Spec: Retention for `entity_edges` and `telemetry_indicators`

**Status:** SPEC COMPLETE — NEEDS REVIEW
**Author:** Claude Code (Explore item 2, Competitive Upgrade Proposal 2026-12-01)
**Date:** 2026-12-03
**Scope:** analysis and design only.

> **This spec does not delete rows. Implementation is a later change.**
> No `DELETE` statement is run or proposed for execution here. No Supabase
> management call is made. `app/workers/tasks/retention_tasks.py` is **not**
> modified. No cron / beat entry is added. This document records table sizes,
> dependencies, and a *candidate* retention window for human review.

---

## 1. Why this spec exists

The automated retention job
(`app/workers/tasks/retention_tasks.py::_automated_retention_cleanup_async`,
beat `retention-cleanup-daily` @ 03:00 UTC) prunes exactly five tables:
`audit_logs`, `keepalive_log`, `honeypot_updates`, `engagement_events`,
`exfiltrated_messages`. It has **no branch** for `entity_edges` or
`telemetry_indicators`. As of November those two tables are **91 MB** and
**41 MB** respectively — the largest unmanaged growth on a Supabase free tier
with a 500 MB ceiling.

## 2. Table facts

### 2.1 `entity_edges` — 91 MB

Defined in `supabase/migrations/20260904000003_entities_engagement.sql`.

| Property | Value |
|---|---|
| PK | `id UUID` |
| Unique | `edge_key TEXT` |
| Time columns | `first_seen_at`, `last_seen_at`, `created_at`, `updated_at` (all `TIMESTAMPTZ NOT NULL`) |
| Outbound FKs | `source_entity_id`, `target_entity_id` → `entities(id)` **`ON DELETE RESTRICT`** |
| Inbound FKs | **None.** No other table references `entity_edges`. (grep of `supabase/`, `database/` finds no `REFERENCES … entity_edges`.) |
| Soft references | `entity_edges.evidence_source_table` + `evidence_source_id` (TEXT) point at the source row — most commonly a `telemetry_indicators.id`. Not an enforced FK. |
| Writers | Only `app/services/entities.py` via the `upsert_entity_edge` / `upsert_entity_edges_batch` RPCs. Edges are a **derived graph** built from `telemetry_indicators`. |
| Readers | The entity/operator graph views built from `entities.py`. |

**Deletability:** an `entity_edges` row has no inbound dependants, so deleting
edges breaks no FK. Deleting `entities` is separately blocked
(`ON DELETE RESTRICT`) while any edge references them — so **edges must be
pruned before their entities could ever be**, not the other way around.

### 2.2 `telemetry_indicators` — 41 MB

Defined in `database/init.sql` and
`docs/history/legacy_migrations/2026-07-17-create-telemetry-indicators.sql`.

| Property | Value |
|---|---|
| PK | `id UUID` |
| Unique | `(message_id, indicator_type, indicator_value)` |
| Time column | `first_seen_at TIMESTAMPTZ DEFAULT NOW()` |
| Outbound FKs | `credential_id` → `discovered_credentials(id)` **`ON DELETE CASCADE`**; `message_id` → `exfiltrated_messages(id)` **`ON DELETE CASCADE`** |
| Inbound FKs | **None enforced.** But `entity_edges.evidence_source_id` is a TEXT soft-pointer to these rows (see §2.1). |
| Writers | `app/services/entities.py`, `app/workers/tasks/flows/scrape.py`, `app/api/routers/_monitor/common.py`, `app/services/_bot_listener/commands.py` — written at scrape/ingest time. |
| Readers | `common.py::_fetch_telemetry_target_rows` (the monitor "target feed"); `entities.py` reads them to build `entity_edges`. |

## 3. Why scheduled retention is not touching these

1. **No branch was ever written.** `retention_tasks.py` enumerates five tables
   explicitly; these two were never added. There is no disabled flag to flip —
   the code simply has no clause for them.
2. **`telemetry_indicators` is *partially* pruned by cascade.** Because
   `message_id`/`credential_id` are `ON DELETE CASCADE`, telemetry rows linked
   to a message/credential vanish when that parent is pruned by the existing
   `exfiltrated_messages` cleanup. What survives indefinitely:
   - rows with `message_id IS NULL` / `credential_id IS NULL` (indicators not
     tied to a specific message), and
   - rows whose parent message is **retained** because it backs a finding
     (`protect_finding_sources` in the message prune).
   So 41 MB is the *residue* the cascade never reaches.
3. **`entity_edges` is never touched at all** — it is a derived graph with
   `ON DELETE RESTRICT` toward `entities`, and no cascade from anything prunes
   it. It only grows.
4. **A dry-run manual script already anticipated telemetry, not edges.**
   `database/operations/retention_cleanup.sql` (an explicit, archive-before-
   delete, `v_dry_run := TRUE` script that "installs no cron job") already
   contains a *candidate-count* query for `telemetry_indicators`
   (`first_seen_at < now - 180 days` OR linked to an already-prunable message).
   It has **no** clause for `entity_edges`. That script reports counts only and
   is run by hand under a service-role session — it is not the scheduled job.

## 4. Candidate safe retention window (for review — NOT executed)

These are proposals to validate with operators before any implementation.

| Table | Candidate window | Rationale |
|---|---|---|
| `telemetry_indicators` | `first_seen_at < now() - 180 days`, **and** not the newest indicator for a still-active `credential_id`, **and** not soft-referenced by a live `entity_edges.evidence_source_id` | Matches the existing manual-script window (180d). Telemetry older than 6 months has limited pivot value; keep anything an edge still cites. |
| `entity_edges` | `last_seen_at < now() - 180 days` (align with telemetry) | Edges are derived; once the underlying indicator is prune-eligible, its edges carry no fresher evidence. Prune edges **before** considering any `entities` cleanup (RESTRICT). |

Both windows are deliberately conservative and identical so edges and their
source indicators age out together, avoiding dangling soft-references.

## 5. What breaks if we delete (dependency analysis)

- **Deleting `entity_edges` rows:** no FK breaks (no inbound FKs). Effect is
  cosmetic/graph-completeness: the operator entity graph loses old links.
  Re-derivable from surviving `telemetry_indicators` via `entities.py` if ever
  needed. **Low risk.**
- **Deleting `telemetry_indicators` rows:** no enforced inbound FK breaks, but
  any `entity_edges` row whose `evidence_source_id` points at a deleted
  telemetry row becomes a **dangling soft-reference** (TEXT, unenforced). Must
  prune the referencing edge in the same window (§4) or the graph cites a row
  that no longer exists. The monitor target feed (`common.py`) simply shows
  fewer/older targets. **Medium risk — ordering matters.**
- **Deleting `entities` rows:** out of scope. Blocked by `ON DELETE RESTRICT`
  while any edge references them; not proposed here.

## 6. Open questions (answer before implementation)

1. **Is the graph treated as durable intelligence or as a cache?** If durable,
   edges should be archived (e.g. to object storage) before any prune; if a
   cache, a straight windowed delete is fine. This determines whether build
   adds an archive step like `retention_cleanup.sql`.
2. **Prune order.** Confirm edges are pruned before (or transactionally with)
   their source indicators to avoid dangling `evidence_source_id` pointers.
3. **NULL-parent telemetry.** How much of the 41 MB is `message_id IS NULL`
   vs finding-protected? A `COUNT(*)` by those predicates (read-only) should
   run first to size the win — not included here (no live query executed).
4. **Window length.** 180 days is inherited from the manual script; confirm it
   suits intelligence needs, or diverge telemetry vs edges.
5. **Where to implement.** Two options: (a) add two branches to
   `_automated_retention_cleanup_async` using the existing `_delete_in_batches`
   helper (bounded, chunked, cascade-aware), or (b) extend the manual
   `retention_cleanup.sql` and keep it operator-run. Prefer (a) for consistency
   once the window is agreed, with edges pruned ahead of telemetry.

## 7. Pass criteria (this item)

- [x] Spec exists with table analysis (sizes, time columns, FKs, writers,
      readers — §2).
- [x] Spec explicitly says "no live delete" (banner + §4/§5 framed as
      candidates).
- [x] No code changes: `retention_tasks.py` untouched, no cron/beat entry, no
      `DELETE` executed, no Supabase management call.

## 8. Sources read (read-only)

- `app/workers/tasks/retention_tasks.py` (the scheduled job — five tables, no
  branch for these two).
- `supabase/migrations/20260904000003_entities_engagement.sql` (`entity_edges`
  DDL + `upsert_entity_edge`).
- `database/init.sql`, `docs/history/legacy_migrations/2026-07-17-create-telemetry-indicators.sql`
  (`telemetry_indicators` DDL).
- `database/operations/retention_cleanup.sql` (manual dry-run script; telemetry
  180d candidate, no edges clause).
- `app/services/entities.py`, `app/api/routers/_monitor/common.py` (writers /
  readers).
- FK grep over `supabase/` and `database/`: no inbound FK to `entity_edges`.

> November sizes (91 MB / 41 MB) are taken from the proposal; a live
> row-count/size query was **not** run, per the no-management-call constraint.
