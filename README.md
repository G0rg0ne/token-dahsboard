# Omnigent Usage Dashboard

Local Docker Compose stack that reads your Omnigent chat history and shows token usage and cost in Grafana. When Omnigent omits USD cost (common for Cursor), the sync estimates cost from an editable per-agent price table.

## Purpose

Omnigent stores per-session token counts in a compressed blob inside `~/.omnigent/chat.db`. This project syncs that data into Postgres on a ~30s interval and serves a pre-provisioned Grafana dashboard with overview stats, daily trends, and a per-session table.

Design specs:

- [Usage dashboard](docs/superpowers/specs/2026-07-26-omnigent-usage-dashboard-design.md)
- [Cost estimation](docs/superpowers/specs/2026-07-26-cost-estimation-design.md)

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

3. (Optional) Edit [`pricing.yaml`](pricing.yaml) — USD per 1M tokens by Omnigent agent name (`cursor-native-ui`, plus a `default` fallback).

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

After changing `pricing.yaml`:

```bash
docker compose restart usage-sync
```

Stop the stack:

```bash
docker compose down
```

## Dashboard panels

| Panel | Meaning |
|-------|---------|
| **Sessions** | Count of synced Omnigent sessions |
| **Total tokens** | Sum of `total_tokens` across all sessions |
| **Cost** | Sum of `display_cost_usd` (Omnigent actual when present, else estimate) |
| **Tokens today** | Tokens attributed to the current UTC day |
| **Daily tokens & cost** | Time series of daily rollups |
| **Sessions** (table) | Per-session tokens, `display_cost_usd`, and `cost_source` (`actual` / `estimated` / `none`) |

**Agent column** shows the Omnigent harness (e.g. `cursor-native-ui`). Cursor often reports model as `default` only — real model slugs are usually not in `chat.db`.

Daily attribution uses each session's UTC `updated_at` date.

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
pricing.yaml         --(ro)-->     ^
```
