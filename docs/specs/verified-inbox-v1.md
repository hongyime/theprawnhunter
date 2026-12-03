# Spec: Verified-Only Inbox v1

**Status:** SPEC COMPLETE — NEEDS REVIEW
**Author:** Claude Code (Explore item 1, Competitive Upgrade Proposal 2026-12-01)
**Date:** 2026-12-03
**Scope:** design only. No implementation code ships with this document.

> This spec contains **no runnable implementation code**. The sole code produced
> for this item is the pure redaction unit test at
> `tests/unit/test_verified_inbox.py`, which carries the reference
> `redact_webhook_host` function it tests. `build` promotes that function into
> the read-model formatter; nothing else here is wired until a later change.

---

## 1. Goal

A read-only queue ("inbox") of bots that **passed live `getMe` verification**,
each shown with a permission summary assembled from the `getMe` /
`getWebhookInfo` payloads the pipeline **already fetches and persists**. The
webhook is shown as a **host only** — never the full URL or token.

This is a **read model** over `discovered_credentials`. It is:

- **Not** a new scanner.
- **Not** a new table or model.
- **Not** a new Telegram API call — it reads fields already written by
  validation (`app/workers/tasks/validation_tasks.py`) and scrape capability
  enrichment (`app/workers/tasks/flows/scrape.py::_fetch_bot_capabilities`).

## 2. Constraints (from proposal) and how this spec meets them

| Constraint | How met |
|---|---|
| Zero extra RAM | Read model over existing `discovered_credentials` rows; one bounded SQL read per request, no caching layer, no background job. |
| Zero vendor cost | No new API calls; reuses persisted `meta`. |
| No new scanner | Pure query + formatter over validation results. |
| No local LLM | None used. |
| Redacted webhook host (no full URL, no token) | `redact_webhook_host()` returns only the lowercased host; path/token/query/userinfo/port stripped. |
| Pure function test passes with fixture | `tests/unit/test_verified_inbox.py` — 5 cases, no network. |

## 3. What "verified" means

A row qualifies for the inbox when a live `getMe` succeeded. In the current
schema that is recorded as `discovered_credentials.status = 'active'`: validation
sets `status = 'active'` **only after** a `200 OK` + `{"ok": true}` from
`getMe` (`validation_tasks.py::_validate_token_core`, step 3). A successful
`getMe` proves token validity even when no chat is yet accessible, so the inbox
intentionally includes `monitorability = 'unmonitorable'` rows.

The inbox **excludes** rows that never passed `getMe` (e.g. `status` other than
`active`). It does not re-verify; it reports the last recorded verification.

## 4. Columns

Every column is sourced from an existing field. Nothing is recomputed from the
network.

| Column | Source field | Notes |
|---|---|---|
| `credential_id` | `discovered_credentials.id` | UUID. |
| `bot_id` | `bot_id` (or `meta.bot_id`) | Telegram numeric bot id as string. |
| `bot_username` | `bot_username` (or `meta.bot_username`) | `@handle`; may be `"unknown"`. |
| `can_join_groups` | `meta.capabilities.can_join_groups` | bool / null. From `getMe`. |
| `can_read_all_group_messages` | `meta.capabilities.can_read_all_group_messages` | bool / null. From `getMe` — the privacy-off flag; high signal. |
| `supports_inline_queries` | `meta.capabilities.supports_inline_queries` | bool / null. From `getMe`. |
| `has_default_admin_rights` | derived: `meta.capabilities.default_admin_rights_groups` or `…_channels` is non-null | bool. Summary flag, not the full rights object. |
| `webhook_host` | **redacted** `meta.webhook_url` (fallback `meta.gateway_telemetry.configured_webhook_url`) | host (optionally `host:port`) only; **no path, no token, no userinfo**; see §6. |
| `webhook_present` | derived: `webhook_host is not None` | bool. |
| `pending_update_count` | `meta.gateway_telemetry` / webhook evidence if present, else `null` | From `getWebhookInfo`. Best-effort; **nullable** — not every path persists it today (see §8 open questions). |
| `last_error` | `meta.gateway_telemetry.last_error_info` | From `getWebhookInfo`; truncated to 200 chars by the formatter. |
| `last_error_at` | `meta.gateway_telemetry.last_error_date` | ISO/epoch as stored. |
| `collection_yield_score` | `meta.collection_yield_score` (stored generated column) | 0–100; lets the inbox sort by value. |
| `last_verified_at` | `meta.last_verified_at` / `updated_at` | When verification last confirmed the token. |

**Permission summary** = the group `{can_join_groups,
can_read_all_group_messages, supports_inline_queries, has_default_admin_rights}`.
A bot with `can_read_all_group_messages = true` (privacy mode off) is the
highest-signal row and the inbox should make that visually obvious at build time.

## 5. Query

A single bounded read. Server-side where the generated columns exist; `meta`
subkeys are projected by the formatter after fetch (they are jsonb, already
loaded with the row).

```text
SELECT id, bot_id, bot_username, status, chat_id, meta,
       collection_yield_score, updated_at
FROM   discovered_credentials
WHERE  status = 'active'                         -- getMe passed
ORDER  BY collection_yield_score DESC NULLS LAST, -- value-first
          updated_at DESC
LIMIT  :limit                                     -- clamp 1..500, default 100
```

Implementation note for `build`: mirror the existing pattern in
`app/api/routers/_monitor/credentials.py::list_credentials` — whitelist sort
keys, use `execute_async`, and fall back to `created_at` ordering if the
generated score column is absent (migration not applied). The formatter maps
each row → the §4 columns and applies `redact_webhook_host` to the webhook.

No pagination cursor in v1 (bounded `LIMIT`); add later only if measured need.

## 6. Redaction logic

The webhook URL must be reduced to its **host** (optionally `host:port`) before
it ever leaves the server. Telegram C2 webhooks put the secret in the path
(`https://host/bot<token>/...` or `https://host/hook/<secret>`), and may carry
`user:pass@` userinfo or a `?key=` query — all of which must be stripped. The
**port is retained** because `host:port` identifies the C2 endpoint without
exposing any secret (design decision reflected in the on-disk test).

Correct rule (what `build` must ship):

1. `None`/blank/whitespace → `None`.
2. Parse with `urllib.parse.urlsplit` (or `urlparse`).
3. Scheme not in `{http, https}` → `None` (a mis-stored bare token never leaks).
4. Take `parsed.hostname` (lowercased, trailing dots stripped) — this drops
   userinfo **and** port. Re-append `:{parsed.port}` only when a port is present.
5. Empty host → `None`.

Result contains **no** `/`, no token, no query, and **no `user:pass@`
credentials**. `webhook_present` is derived from whether the redacted host is
non-null, so the UI can say "has a webhook on `c2.evil-panel.example:8443`"
without exposing the route.

> ✅ **Userinfo leak fixed (2026-12-03).** An earlier on-disk reference returned
> `urlparse(url).netloc`, which **kept `user:pass@` userinfo** —
> `https://admin:hunter2@panel.example.net/bot123/x` redacted to
> `admin:hunter2@panel.example.net`, leaking embedded credentials. The reference
> now uses `urlsplit(...).hostname` (+ `:port` when present), rejects non-http(s)
> schemes, and `tests/unit/test_verified_inbox.py` covers userinfo,
> userinfo-with-port, and non-http scheme cases (15 tests, all passing).

## 7. Where to expose

Extend the **existing** monitor router rather than adding a service. Add one
route under `app/api/routers/_monitor/` (e.g. `inbox.py`, included by
`monitor.py` like `credentials.py`), guarded by the existing
`require_monitor_key` dependency (`X-Monitor-Key` header):

```text
GET /monitor/inbox/verified?limit=100&sort=collection_yield_score&order=desc
```

Returns a JSON list of the §4 rows. No new auth, no new infra, no beat entry.

## 8. Open questions (for review before build)

1. **`pending_update_count` persistence.** It is captured in `getWebhookInfo`
   evidence and the takeover audit event (`strategies.py`) but is not reliably
   written to `meta`. Options: (a) ship v1 with the column nullable and
   populate it opportunistically from `meta.gateway_telemetry` when present, or
   (b) add a one-line persist in the webhook pin path during build. Prefer (a)
   — stays a pure read model.
2. **Capabilities freshness.** `meta.capabilities` is written during scrape, not
   at `getMe` time, so a brand-new verified bot may show null permission flags
   until its first scrape. v1 renders null as "unknown" rather than fetching.
3. **Sort default.** `collection_yield_score DESC` (value-first) vs
   `updated_at DESC` (recency). Spec picks value-first; confirm with operators.

## 9. Test plan

- **Unit (shipped now):** `tests/unit/test_verified_inbox.py` — pure
  `redact_webhook_host`; secret path and query proven absent from output, port
  retained, `user:pass@` userinfo stripped (with and without a port), non-http(s)
  scheme rejected, `None`/empty/whitespace/invalid handling, bare host, IP,
  localhost. No network/DB. Verified: `.venv/bin/python -m pytest
  tests/unit/test_verified_inbox.py -q` → 15 passed.
- **At build time (not now):**
  - Formatter mapping test with a fixture `discovered_credentials` row
    (`meta.capabilities` + `meta.webhook_url`) → expected column dict, host
    redacted.
  - Query filter test: a non-`active` row is excluded; an `active` row with no
    `chat_id` is included.
  - Route auth test: missing `X-Monitor-Key` → 401 (reuse monitor auth fixtures).

## 10. Pass criteria (this item)

- [x] Spec exists with schema (§4), query (§5), redaction logic (§6).
- [x] Unit test passes for redaction (pure function, no network) — 15 passed.
- [x] Spec contains no runnable implementation code (only SQL sketch + prose).
- [x] Redaction correctness: userinfo leak fixed — `hostname[:port]`, non-http(s)
      rejected, userinfo/port cases covered.
