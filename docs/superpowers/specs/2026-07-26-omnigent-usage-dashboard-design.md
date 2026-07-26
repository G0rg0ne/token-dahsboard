# Omnigent Usage Dashboard — Design

**Date:** 2026-07-26  
**Status:** Approved  
**Location:** `projects/omnigent-usage-dashboard`

## Goal

A local Docker Compose stack that shows how many tokens (and cost, when Omnigent records it) were burned across Omnigent sessions, via Grafana.

## Requirements

### In scope (MVP)

- Run locally with `docker compose up`
- Per-session burn table: title, agent, timestamps, token breakdown, cost (nullable)
- Trends over time: daily token totals; daily known cost as optional series
- Overview stats: session count, total tokens, known cost sum, tokens today
- Tokens always shown; cost only when Omnigent stores it (no price-table estimates)
- Read Omnigent data from local `~/.omnigent/chat.db` without modifying Omnigent

### Out of scope

- Cost estimation / pricing tables
- Alerts, budgets, or cost-control policies
- Multi-user / remote Omnigent servers (local DB only for MVP)
- By-model drill-down panels (data may exist in `by_model`; not required for MVP UI)
- Auth beyond Grafana’s local admin login

## Architecture

```
~/.omnigent/chat.db  --(ro mount)-->  usage-sync  -->  Postgres  -->  Grafana
     (Omnigent)                      (decode +                     (dashboard)
                                      upsert)
```

### Services (Docker Compose)

| Service | Role |
|---------|------|
| `usage-sync` | Python sidecar: poll SQLite, decompress `session_usage`, upsert Postgres |
| `postgres` | Store clean relational usage data for Grafana SQL |
| `grafana` | Pre-provisioned Postgres datasource + MVP dashboard |

Default ports: Grafana `3000` on the host; Postgres is **Compose-internal only** (not published).

### Why not query Omnigent SQLite from Grafana directly?

`omnigent_conversation_metadata.session_usage` is a **zstd-compressed JSON blob** (with a small framing prefix). Grafana cannot decode it in SQL. Materializing into Postgres is required for both table and trend panels.

## Data model

### Source (Omnigent `chat.db`)

- `conversations` — id, title, created_at, updated_at, agent_id, parent, …
- `omnigent_conversation_metadata` — `session_usage` (compressed), workspace, runner/status fields, …
- `user_daily_cost` — exists in Omnigent but may be empty; MVP **does not** read it (daily rollups come from sessions)
- `agents` — resolve agent name when available

Decoded `session_usage` JSON shape (observed / documented by Omnigent):

```json
{
  "input_tokens": 0,
  "output_tokens": 0,
  "cache_read_input_tokens": 0,
  "total_tokens": 0,
  "total_cost_usd": 0.0,
  "by_model": { "<model_id>": { "...": "..." } }
}
```

`total_cost_usd` and similar cost keys are optional. MVP ignores `by_model` for panels (may still store later).

### Target (Postgres)

**`sessions`**

| Column | Notes |
|--------|--------|
| `session_id` | PK (hex string of Omnigent conversation id) |
| `title` | nullable / empty string |
| `agent_name` | nullable |
| `status` | nullable if not easily available |
| `created_at` | timestamptz |
| `updated_at` | timestamptz |
| `workspace` | nullable |
| `parent_session_id` | nullable |

**`session_usage`**

| Column | Notes |
|--------|--------|
| `session_id` | PK / FK → sessions |
| `input_tokens` | int, default 0 |
| `output_tokens` | int, default 0 |
| `cache_read_input_tokens` | int, default 0 |
| `total_tokens` | int, default 0 |
| `total_cost_usd` | double precision, **nullable** |
| `synced_at` | timestamptz |

**`usage_daily`**

| Column | Notes |
|--------|--------|
| `day` | date PK (**UTC**) |
| `input_tokens` | sum |
| `output_tokens` | sum |
| `total_tokens` | sum |
| `total_cost_usd` | sum of non-null session costs for sessions attributed to that day |
| `session_count` | count of sessions whose `updated_at` falls on that UTC day |

**Day attribution:** attribute a session’s full token/cost totals to the UTC calendar day of `updated_at` (last activity), so ongoing sessions move with activity. Note: this is a snapshot attribution (not incremental deltas per day).

## Sync behavior

1. Open Omnigent SQLite **read-only** (URI `mode=ro` / immutable snapshot strategy). Retry on `SQLITE_BUSY`.
2. Join conversations + metadata (+ agents when possible).
3. For each row with `session_usage` blob: locate zstd magic (`0x28 0xB5 0x2F 0xFD`), decompress, `json.loads`.
4. Upsert `sessions` and `session_usage`.
5. Sessions without usage: upsert session row; usage zeros / null cost.
6. Full rebuild of `usage_daily` each cycle (simple and correct for MVP scale).
7. Sleep (default **30s**), repeat.

Config via env:

- `OMNIGENT_CHAT_DB` — path inside container (host mounts `~/.omnigent`)
- `DATABASE_URL` / Postgres connection vars
- `SYNC_INTERVAL_SECONDS` (default 30)

Mount host `~/.omnigent` read-only so WAL companions (`chat.db-wal`, `chat.db-shm`) are visible.

## Grafana dashboard (layout A — Overview first)

1. **Stat row:** Sessions · Total tokens · Known cost (Σ where not null) · Tokens today  
2. **Trend chart:** Daily `total_tokens` from `usage_daily`; optional second series `total_cost_usd` when any values exist  
3. **Session table:** title, agent, updated_at, input, output, cache_read, total tokens, cost (`—` / empty if null)

Defaults: dark theme, refresh ~30s, chart range last 7 or 30 days. Datasource and dashboard JSON **provisioned** so first load works without manual UI setup.

Grafana admin password via env (documented default for local only).

## Failure modes

| Case | Behavior |
|------|----------|
| DB locked / mid-write | Retry; skip cycle if still failing; log warning |
| Corrupt / undecodable usage blob | Log error for that session; keep prior Postgres row or zeros |
| Missing cost | Leave `total_cost_usd` null; UI shows blank |
| Empty Omnigent DB | Dashboard loads with zeros / empty table |
| Compose without Omnigent path | Fail sync with clear log; Grafana still up |

## Project layout (planned)

```
omnigent-usage-dashboard/
  docker-compose.yml
  .env.example
  .gitignore
  README.md
  sync/
    Dockerfile
    requirements.txt
    sync.py
  grafana/
    provisioning/
      datasources/
      dashboards/
    dashboards/
      omnigent-usage.json
  docs/superpowers/specs/
    2026-07-26-omnigent-usage-dashboard-design.md
```

## Success criteria

- `docker compose up` brings up sync + Postgres + Grafana
- Grafana shows real sessions from the local Omnigent DB within one sync interval
- Token totals match decoded Omnigent `session_usage` for a sample session
- Cost column empty when Omnigent has no cost; populated when present
- Daily trend panel updates as sessions accumulate

## Non-goals reminder

No estimated pricing. No production multi-tenant auth. No Omnigent code changes.
