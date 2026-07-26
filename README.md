# Omnigent Usage Dashboard

Local Docker Compose stack that reads your Omnigent chat history and shows token usage (and cost, when Omnigent records it) in Grafana.

## Purpose

Omnigent stores per-session token counts in a compressed blob inside `~/.omnigent/chat.db`. This project syncs that data into Postgres on a ~30s interval and serves a pre-provisioned Grafana dashboard with overview stats, daily trends, and a per-session table.

See the full design spec: [docs/superpowers/specs/2026-07-26-omnigent-usage-dashboard-design.md](docs/superpowers/specs/2026-07-26-omnigent-usage-dashboard-design.md).

## Prerequisites

- Docker and Docker Compose
- A local Omnigent install with `~/.omnigent/chat.db` (read-only mount; Omnigent is not modified)

## Setup

1. Copy the environment template:

   ```bash
   cp .env.example .env
   ```

2. Edit `.env` and set `OMNIGENT_DIR` to the **absolute** path of your Omnigent data directory (Docker Compose may not expand `~` in bind mounts):

   ```bash
   OMNIGENT_DIR=/home/your-user/.omnigent
   ```

   Other defaults (optional):

   | Variable | Default | Description |
   |----------|---------|-------------|
   | `POSTGRES_PASSWORD` | `omnigent` | Postgres password (internal) |
   | `SYNC_INTERVAL_SECONDS` | `30` | How often usage-sync polls Omnigent |
   | `GRAFANA_PORT` | `3000` | Host port for Grafana |
   | `GRAFANA_ADMIN_USER` | `admin` | Grafana admin username |
   | `GRAFANA_ADMIN_PASSWORD` | `admin` | Grafana admin password |

## Run

```bash
docker compose up -d --build
```

Open Grafana at [http://localhost:3000](http://localhost:3000) (default login: `admin` / `admin`).

The **Omnigent Usage** dashboard is auto-provisioned. Postgres is Compose-internal only (not published to the host).

Stop the stack:

```bash
docker compose down
```

## Dashboard panels

| Panel | Meaning |
|-------|---------|
| **Sessions** | Count of synced Omnigent sessions |
| **Total tokens** | Sum of `total_tokens` across all sessions |
| **Known cost** | Sum of recorded `total_cost_usd` values (null session costs excluded; panel empty when none recorded; no estimates) |
| **Tokens today** | Tokens attributed to the current UTC day |
| **Daily tokens & known cost** | Time series of daily rollups from `usage_daily` |
| **Sessions** (table) | Per-session title, agent, status, timestamps, token breakdown, and cost |

**Tokens** are always shown. **Cost** (stat and table) is blank when Omnigent did not store `total_cost_usd` for that session or when no sessions have recorded costs.

Daily attribution uses each session's UTC `updated_at` date (not local timezone).

## Tests

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r sync/requirements.txt
PYTHONPATH=. pytest -v
```

## Architecture

```
~/.omnigent/chat.db  --(ro)-->  usage-sync  -->  Postgres  -->  Grafana
```

- **usage-sync** — Python sidecar: reads SQLite, decodes zstd session blobs, upserts Postgres
- **postgres** — relational store for Grafana SQL queries
- **grafana** — provisioned Postgres datasource and dashboard
