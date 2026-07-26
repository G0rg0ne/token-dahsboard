# Omnigent Usage Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a local Docker Compose stack (usage-sync + Postgres + Grafana) that displays Omnigent session token burn and known cost.

**Architecture:** A Python `usage-sync` sidecar read-only mounts `~/.omnigent/chat.db`, decompresses zstd `session_usage` blobs, upserts into Postgres (`sessions`, `session_usage`, `usage_daily`). Grafana is provisioned with a Postgres datasource and an overview-first dashboard (stats → trend → session table).

**Tech Stack:** Docker Compose, Python 3.12, `zstandard`, `psycopg[binary]`, Postgres 16, Grafana 11, pytest.

## Global Constraints

- Cost is **nullable**; never estimate prices — only show Omnigent-provided cost.
- Omnigent DB is mounted **read-only**; never write to `chat.db`.
- Day attribution uses **UTC** calendar day of session `updated_at` (full snapshot totals, not deltas).
- Postgres is **Compose-internal only**; publish Grafana on host port **3000**.
- Sync interval default **30s**.
- Follow design spec: `docs/superpowers/specs/2026-07-26-omnigent-usage-dashboard-design.md`.

---

## File structure

| Path | Responsibility |
|------|----------------|
| `sync/decode.py` | Locate zstd frame in blob → decompress → parse usage dict |
| `sync/extract.py` | Read Omnigent SQLite; return session + usage rows |
| `sync/schema.sql` | Postgres DDL |
| `sync/store.py` | Connect, apply schema, upsert sessions/usage, rebuild `usage_daily` |
| `sync/main.py` | Env config + sync loop |
| `sync/Dockerfile` | Sync image |
| `sync/requirements.txt` | Runtime deps |
| `tests/test_decode.py` | Decode unit tests |
| `tests/test_extract.py` | Extract unit tests (temp SQLite fixtures) |
| `tests/test_store.py` | Store/rollup tests (requires Postgres or skip if unavailable — use pytest + docker for CI local) |
| `docker-compose.yml` | postgres, usage-sync, grafana |
| `.env.example` | Documented env defaults |
| `grafana/provisioning/datasources/datasource.yml` | Postgres datasource |
| `grafana/provisioning/dashboards/dashboards.yml` | Dashboard provider |
| `grafana/dashboards/omnigent-usage.json` | MVP dashboard |
| `README.md` | How to run |

---

### Task 1: Decode `session_usage` blobs

**Files:**
- Create: `sync/decode.py`
- Create: `sync/__init__.py`
- Create: `tests/test_decode.py`
- Create: `sync/requirements.txt` (dev: add pytest later in Task 1 deps for local test)

**Interfaces:**
- Consumes: raw `bytes` from Omnigent `session_usage` column
- Produces:
  - `decode_session_usage(blob: bytes | None) -> dict[str, object] | None`
  - Returns `None` for `None`/empty blob
  - On success returns keys at least: `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `total_tokens`, and optional `total_cost_usd` (int/float as in JSON)
  - Raises `ValueError` if blob present but undecodable

- [ ] **Step 1: Write the failing tests**

Create `tests/test_decode.py`:

```python
import json
import zstandard as zstd

from sync.decode import decode_session_usage


def _frame(payload: dict) -> bytes:
    raw = json.dumps(payload).encode()
    compressed = zstd.ZstdCompressor().compress(raw)
    # Omnigent stores a 2-byte prefix before the zstd frame
    return b"\x00\x01" + compressed


def test_decode_none_returns_none():
    assert decode_session_usage(None) is None


def test_decode_empty_returns_none():
    assert decode_session_usage(b"") is None


def test_decode_valid_usage():
    blob = _frame(
        {
            "cache_read_input_tokens": 10,
            "input_tokens": 20,
            "output_tokens": 3,
            "total_tokens": 33,
            "by_model": {"default": {"input_tokens": 20}},
        }
    )
    out = decode_session_usage(blob)
    assert out["input_tokens"] == 20
    assert out["output_tokens"] == 3
    assert out["cache_read_input_tokens"] == 10
    assert out["total_tokens"] == 33
    assert "total_cost_usd" not in out or out.get("total_cost_usd") is None


def test_decode_with_cost():
    blob = _frame({"input_tokens": 1, "output_tokens": 1, "total_tokens": 2, "total_cost_usd": 0.05})
    out = decode_session_usage(blob)
    assert out["total_cost_usd"] == 0.05


def test_decode_invalid_raises():
    try:
        decode_session_usage(b"not-zstd-at-all")
        assert False, "expected ValueError"
    except ValueError:
        pass
```

Create empty `sync/__init__.py` and stub:

```python
# sync/decode.py
def decode_session_usage(blob: bytes | None) -> dict[str, object] | None:
    raise NotImplementedError
```

Create `sync/requirements.txt`:

```
zstandard>=0.22
psycopg[binary]>=3.1
pytest>=8.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/hunterjaxx/projects/omnigent-usage-dashboard && python3 -m venv .venv && . .venv/bin/activate && pip install -r sync/requirements.txt && PYTHONPATH=. pytest tests/test_decode.py -v`

Expected: FAIL (`NotImplementedError` or import/assert failures)

- [ ] **Step 3: Implement decode**

```python
# sync/decode.py
from __future__ import annotations

import json
from typing import Any

import zstandard as zstd

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def decode_session_usage(blob: bytes | None) -> dict[str, Any] | None:
    if blob is None or len(blob) == 0:
        return None
    idx = blob.find(_ZSTD_MAGIC)
    if idx < 0:
        raise ValueError("session_usage blob missing zstd magic")
    try:
        raw = zstd.ZstdDecompressor().decompress(blob[idx:])
        data = json.loads(raw)
    except Exception as exc:  # noqa: BLE001 — surface as ValueError
        raise ValueError(f"failed to decode session_usage: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("session_usage JSON must be an object")
    return data
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. pytest tests/test_decode.py -v`  
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add sync/__init__.py sync/decode.py sync/requirements.txt tests/test_decode.py
git commit -m "feat: decode Omnigent zstd session_usage blobs"
```

---

### Task 2: Extract sessions from Omnigent SQLite

**Files:**
- Create: `sync/extract.py`
- Create: `tests/test_extract.py`

**Interfaces:**
- Consumes: `decode_session_usage` from Task 1
- Produces:
  - `@dataclass SessionRow` with fields: `session_id: str`, `title: str`, `agent_name: str | None`, `status: str | None`, `created_at: datetime`, `updated_at: datetime`, `workspace: str | None`, `parent_session_id: str | None`, `input_tokens: int`, `output_tokens: int`, `cache_read_input_tokens: int`, `total_tokens: int`, `total_cost_usd: float | None`
  - `extract_sessions(db_path: str) -> list[SessionRow]`
  - Timestamps: Omnigent stores Unix **seconds**; convert to timezone-aware UTC `datetime`
  - `session_id` / `parent_session_id` / agent join via `bytes.hex()`
  - Map `live_status` int → string labels: `1="running"`, `2="idle"`, else `str(value)` or `None` if column null
  - Undecodable usage: log warning (use `logging`), treat as zeros / null cost (do not raise out of extract)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_extract.py
import json
import sqlite3
import time
from pathlib import Path

import zstandard as zstd

from sync.extract import extract_sessions


def _usage_blob(payload: dict) -> bytes:
    return b"\x00\x01" + zstd.ZstdCompressor().compress(json.dumps(payload).encode())


def _build_fixture(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE agents (
          workspace_id INTEGER NOT NULL DEFAULT 0,
          id BLOB NOT NULL,
          created_at INTEGER NOT NULL,
          name VARCHAR(256) NOT NULL,
          bundle_location VARCHAR(512) NOT NULL,
          version INTEGER DEFAULT 1 NOT NULL,
          description BLOB,
          updated_at INTEGER,
          kind SMALLINT NOT NULL,
          PRIMARY KEY (workspace_id, id)
        );
        CREATE TABLE conversations (
          workspace_id INTEGER NOT NULL DEFAULT 0,
          id BLOB NOT NULL,
          created_at INTEGER NOT NULL,
          updated_at INTEGER NOT NULL,
          title VARCHAR(768) NOT NULL DEFAULT '',
          parent_conversation_id BLOB,
          root_conversation_id BLOB NOT NULL,
          next_position INTEGER,
          archived BOOLEAN DEFAULT 0 NOT NULL,
          title_hash BLOB,
          agent_id BLOB,
          session_overrides VARCHAR(512),
          PRIMARY KEY (workspace_id, id)
        );
        CREATE TABLE omnigent_conversation_metadata (
          workspace_id INTEGER NOT NULL DEFAULT 0,
          id BLOB NOT NULL,
          kind SMALLINT DEFAULT 1 NOT NULL,
          runner_id VARCHAR(64),
          host_id BLOB,
          sub_agent_name VARCHAR(128),
          external_session_id VARCHAR(128),
          session_state BLOB,
          session_usage BLOB,
          terminal_launch_args BLOB,
          workspace VARCHAR(2048),
          git_branch VARCHAR(255),
          runner_last_seen INTEGER,
          live_status SMALLINT,
          pending_elicitation_count INTEGER,
          PRIMARY KEY (workspace_id, id)
        );
        """
    )
    agent_id = bytes.fromhex("a5fac3a24c1961af2dbb1cafe0a81425")
    sid = bytes.fromhex("452f2a46940d41939b0b7732ad0991b8")
    now = int(time.time())
    conn.execute(
        "INSERT INTO agents (workspace_id, id, created_at, name, bundle_location, kind) VALUES (0, ?, ?, 'cursor-native-ui', 'x', 1)",
        (agent_id, now),
    )
    conn.execute(
        """INSERT INTO conversations
           (workspace_id, id, created_at, updated_at, title, root_conversation_id, agent_id)
           VALUES (0, ?, ?, ?, 'hello', ?, ?)""",
        (sid, now, now, sid, agent_id),
    )
    conn.execute(
        """INSERT INTO omnigent_conversation_metadata
           (workspace_id, id, session_usage, workspace, live_status)
           VALUES (0, ?, ?, '/tmp/ws', 1)""",
        (
            sid,
            _usage_blob(
                {
                    "input_tokens": 20,
                    "output_tokens": 3,
                    "cache_read_input_tokens": 10,
                    "total_tokens": 33,
                }
            ),
        ),
    )
    # session with no usage
    sid2 = bytes.fromhex("8c3c765bc775448b9b93f2c567aa4ce4")
    conn.execute(
        """INSERT INTO conversations
           (workspace_id, id, created_at, updated_at, title, root_conversation_id, agent_id)
           VALUES (0, ?, ?, ?, '', ?, ?)""",
        (sid2, now, now, sid2, agent_id),
    )
    conn.execute(
        """INSERT INTO omnigent_conversation_metadata
           (workspace_id, id, workspace, live_status)
           VALUES (0, ?, '/tmp/ws', 2)""",
        (sid2,),
    )
    conn.commit()
    conn.close()


def test_extract_sessions(tmp_path: Path):
    db = tmp_path / "chat.db"
    _build_fixture(db)
    rows = extract_sessions(str(db))
    assert len(rows) == 2
    by_id = {r.session_id: r for r in rows}
    a = by_id["452f2a46940d41939b0b7732ad0991b8"]
    assert a.title == "hello"
    assert a.agent_name == "cursor-native-ui"
    assert a.status == "running"
    assert a.total_tokens == 33
    assert a.input_tokens == 20
    assert a.total_cost_usd is None
    b = by_id["8c3c765bc775448b9b93f2c567aa4ce4"]
    assert b.total_tokens == 0
    assert b.status == "idle"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. pytest tests/test_extract.py -v`  
Expected: FAIL (import / NotImplemented)

- [ ] **Step 3: Implement extract**

```python
# sync/extract.py
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sync.decode import decode_session_usage

logger = logging.getLogger(__name__)

_STATUS = {1: "running", 2: "idle"}


@dataclass
class SessionRow:
    session_id: str
    title: str
    agent_name: str | None
    status: str | None
    created_at: datetime
    updated_at: datetime
    workspace: str | None
    parent_session_id: str | None
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    total_tokens: int
    total_cost_usd: float | None


def _hex_id(value: bytes | None) -> str | None:
    if value is None:
        return None
    return value.hex()


def _as_utc(ts: int) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def _usage_fields(blob: bytes | None) -> tuple[int, int, int, int, float | None]:
    if blob is None:
        return 0, 0, 0, 0, None
    try:
        data = decode_session_usage(blob)
    except ValueError:
        logger.warning("undecodable session_usage; using zeros", exc_info=True)
        return 0, 0, 0, 0, None
    if data is None:
        return 0, 0, 0, 0, None
    cost = data.get("total_cost_usd")
    cost_f: float | None
    if cost is None:
        cost_f = None
    else:
        cost_f = float(cost)
    return (
        int(data.get("input_tokens") or 0),
        int(data.get("output_tokens") or 0),
        int(data.get("cache_read_input_tokens") or 0),
        int(data.get("total_tokens") or 0),
        cost_f,
    )


def extract_sessions(db_path: str) -> list[SessionRow]:
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT
              c.id,
              c.title,
              c.created_at,
              c.updated_at,
              c.parent_conversation_id,
              a.name AS agent_name,
              m.session_usage,
              m.workspace,
              m.live_status
            FROM conversations c
            LEFT JOIN agents a
              ON a.id = c.agent_id AND a.workspace_id = c.workspace_id
            LEFT JOIN omnigent_conversation_metadata m
              ON m.id = c.id AND m.workspace_id = c.workspace_id
            """
        ).fetchall()
    finally:
        conn.close()

    out: list[SessionRow] = []
    for r in rows:
        inp, out_t, cache, total, cost = _usage_fields(r["session_usage"])
        live = r["live_status"]
        status = None if live is None else _STATUS.get(int(live), str(live))
        out.append(
            SessionRow(
                session_id=_hex_id(r["id"]) or "",
                title=r["title"] or "",
                agent_name=r["agent_name"],
                status=status,
                created_at=_as_utc(r["created_at"]),
                updated_at=_as_utc(r["updated_at"]),
                workspace=r["workspace"],
                parent_session_id=_hex_id(r["parent_conversation_id"]),
                input_tokens=inp,
                output_tokens=out_t,
                cache_read_input_tokens=cache,
                total_tokens=total,
                total_cost_usd=cost,
            )
        )
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. pytest tests/test_decode.py tests/test_extract.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sync/extract.py tests/test_extract.py
git commit -m "feat: extract Omnigent sessions and usage from SQLite"
```

---

### Task 3: Postgres schema + upsert + daily rollup

**Files:**
- Create: `sync/schema.sql`
- Create: `sync/store.py`
- Create: `tests/test_store.py`

**Interfaces:**
- Consumes: `SessionRow` from Task 2
- Produces:
  - `apply_schema(conn)` — runs `schema.sql`
  - `upsert_sessions(conn, rows: list[SessionRow]) -> None`
  - `rebuild_usage_daily(conn) -> None` — truncate + insert from `sessions` ⨝ `session_usage`, grouping by `updated_at::date` (UTC)
  - `sync_all(conn, rows: list[SessionRow]) -> None` — upsert then rebuild

DDL:

```sql
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  agent_name TEXT,
  status TEXT,
  created_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL,
  workspace TEXT,
  parent_session_id TEXT
);

CREATE TABLE IF NOT EXISTS session_usage (
  session_id TEXT PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
  input_tokens BIGINT NOT NULL DEFAULT 0,
  output_tokens BIGINT NOT NULL DEFAULT 0,
  cache_read_input_tokens BIGINT NOT NULL DEFAULT 0,
  total_tokens BIGINT NOT NULL DEFAULT 0,
  total_cost_usd DOUBLE PRECISION,
  synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS usage_daily (
  day DATE PRIMARY KEY,
  input_tokens BIGINT NOT NULL DEFAULT 0,
  output_tokens BIGINT NOT NULL DEFAULT 0,
  total_tokens BIGINT NOT NULL DEFAULT 0,
  total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  session_count BIGINT NOT NULL DEFAULT 0
);
```

- [ ] **Step 1: Write failing store tests**

Use a disposable Postgres. Prefer Compose service for tests:

```python
# tests/test_store.py
import os
from datetime import datetime, timezone

import psycopg
import pytest

from sync.extract import SessionRow
from sync.store import apply_schema, sync_all


def _dsn() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql://omnigent:omnigent@127.0.0.1:54329/omnigent_usage",
    )


@pytest.fixture
def conn():
    try:
        c = psycopg.connect(_dsn(), autocommit=True)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Postgres not available: {exc}")
    with c.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS usage_daily, session_usage, sessions CASCADE")
    apply_schema(c)
    yield c
    c.close()


def test_sync_and_daily_rollup(conn):
    rows = [
        SessionRow(
            session_id="aaa",
            title="a",
            agent_name="cursor-native-ui",
            status="idle",
            created_at=datetime(2026, 7, 26, 10, 0, tzinfo=timezone.utc),
            updated_at=datetime(2026, 7, 26, 12, 0, tzinfo=timezone.utc),
            workspace="/tmp",
            parent_session_id=None,
            input_tokens=10,
            output_tokens=2,
            cache_read_input_tokens=5,
            total_tokens=17,
            total_cost_usd=0.1,
        ),
        SessionRow(
            session_id="bbb",
            title="b",
            agent_name="cursor-native-ui",
            status="running",
            created_at=datetime(2026, 7, 26, 11, 0, tzinfo=timezone.utc),
            updated_at=datetime(2026, 7, 26, 13, 0, tzinfo=timezone.utc),
            workspace="/tmp",
            parent_session_id=None,
            input_tokens=3,
            output_tokens=1,
            cache_read_input_tokens=0,
            total_tokens=4,
            total_cost_usd=None,
        ),
    ]
    sync_all(conn, rows)
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM sessions")
        assert cur.fetchone()[0] == 2
        cur.execute("SELECT total_tokens, total_cost_usd FROM session_usage WHERE session_id='bbb'")
        total, cost = cur.fetchone()
        assert total == 4
        assert cost is None
        cur.execute(
            "SELECT total_tokens, total_cost_usd, session_count FROM usage_daily WHERE day = DATE '2026-07-26'"
        )
        tok, cost_sum, sc = cur.fetchone()
        assert tok == 21
        assert cost_sum == pytest.approx(0.1)
        assert sc == 2
```

- [ ] **Step 2: Start throwaway Postgres for tests**

```bash
docker rm -f omnigent-usage-test-pg 2>/dev/null || true
docker run -d --name omnigent-usage-test-pg \
  -e POSTGRES_USER=omnigent -e POSTGRES_PASSWORD=omnigent -e POSTGRES_DB=omnigent_usage \
  -p 54329:5432 postgres:16
# wait until ready
until docker exec omnigent-usage-test-pg pg_isready -U omnigent; do sleep 1; done
```

Run: `PYTHONPATH=. pytest tests/test_store.py -v`  
Expected: FAIL (missing store module)

- [ ] **Step 3: Implement schema + store**

Create `sync/schema.sql` with the DDL above.

```python
# sync/store.py
from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import tuple_row

from sync.extract import SessionRow

_SCHEMA = Path(__file__).with_name("schema.sql").read_text()


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_SCHEMA)


def upsert_sessions(conn: psycopg.Connection, rows: list[SessionRow]) -> None:
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO sessions (
                  session_id, title, agent_name, status, created_at, updated_at,
                  workspace, parent_session_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (session_id) DO UPDATE SET
                  title = EXCLUDED.title,
                  agent_name = EXCLUDED.agent_name,
                  status = EXCLUDED.status,
                  created_at = EXCLUDED.created_at,
                  updated_at = EXCLUDED.updated_at,
                  workspace = EXCLUDED.workspace,
                  parent_session_id = EXCLUDED.parent_session_id
                """,
                (
                    r.session_id,
                    r.title,
                    r.agent_name,
                    r.status,
                    r.created_at,
                    r.updated_at,
                    r.workspace,
                    r.parent_session_id,
                ),
            )
            cur.execute(
                """
                INSERT INTO session_usage (
                  session_id, input_tokens, output_tokens, cache_read_input_tokens,
                  total_tokens, total_cost_usd, synced_at
                ) VALUES (%s,%s,%s,%s,%s,%s, NOW())
                ON CONFLICT (session_id) DO UPDATE SET
                  input_tokens = EXCLUDED.input_tokens,
                  output_tokens = EXCLUDED.output_tokens,
                  cache_read_input_tokens = EXCLUDED.cache_read_input_tokens,
                  total_tokens = EXCLUDED.total_tokens,
                  total_cost_usd = EXCLUDED.total_cost_usd,
                  synced_at = NOW()
                """,
                (
                    r.session_id,
                    r.input_tokens,
                    r.output_tokens,
                    r.cache_read_input_tokens,
                    r.total_tokens,
                    r.total_cost_usd,
                ),
            )


def rebuild_usage_daily(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE usage_daily")
        cur.execute(
            """
            INSERT INTO usage_daily (day, input_tokens, output_tokens, total_tokens, total_cost_usd, session_count)
            SELECT
              (s.updated_at AT TIME ZONE 'UTC')::date AS day,
              COALESCE(SUM(u.input_tokens), 0),
              COALESCE(SUM(u.output_tokens), 0),
              COALESCE(SUM(u.total_tokens), 0),
              COALESCE(SUM(u.total_cost_usd), 0),
              COUNT(*)
            FROM sessions s
            JOIN session_usage u ON u.session_id = s.session_id
            GROUP BY 1
            """
        )


def sync_all(conn: psycopg.Connection, rows: list[SessionRow]) -> None:
    upsert_sessions(conn, rows)
    rebuild_usage_daily(conn)
```

- [ ] **Step 4: Run store tests**

Run: `PYTHONPATH=. pytest tests/test_store.py -v`  
Expected: PASS

- [ ] **Step 5: Stop test container and commit**

```bash
docker rm -f omnigent-usage-test-pg
git add sync/schema.sql sync/store.py tests/test_store.py
git commit -m "feat: upsert sessions into Postgres and rebuild daily rollups"
```

---

### Task 4: Sync loop entrypoint

**Files:**
- Create: `sync/main.py`

**Interfaces:**
- Consumes: `extract_sessions`, `sync_all`, `apply_schema`
- Produces: long-running process reading env:
  - `OMNIGENT_CHAT_DB` (required)
  - `DATABASE_URL` (required), e.g. `postgresql://omnigent:omnigent@postgres:5432/omnigent_usage`
  - `SYNC_INTERVAL_SECONDS` (default `30`)

- [ ] **Step 1: Implement main loop**

```python
# sync/main.py
from __future__ import annotations

import logging
import os
import time

import psycopg

from sync.extract import extract_sessions
from sync.store import apply_schema, sync_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("usage-sync")


def run_once(db_path: str, dsn: str) -> int:
    rows = extract_sessions(db_path)
    with psycopg.connect(dsn, autocommit=True) as conn:
        apply_schema(conn)
        sync_all(conn, rows)
    return len(rows)


def main() -> None:
    db_path = os.environ["OMNIGENT_CHAT_DB"]
    dsn = os.environ["DATABASE_URL"]
    interval = int(os.environ.get("SYNC_INTERVAL_SECONDS", "30"))
    logger.info("starting usage-sync db=%s interval=%ss", db_path, interval)
    while True:
        try:
            n = run_once(db_path, dsn)
            logger.info("synced %s sessions", n)
        except Exception:  # noqa: BLE001
            logger.exception("sync cycle failed; will retry")
        time.sleep(interval)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-test one cycle against real Omnigent DB + test Postgres**

```bash
docker run -d --name omnigent-usage-test-pg \
  -e POSTGRES_USER=omnigent -e POSTGRES_PASSWORD=omnigent -e POSTGRES_DB=omnigent_usage \
  -p 54329:5432 postgres:16
until docker exec omnigent-usage-test-pg pg_isready -U omnigent; do sleep 1; done
OMNIGENT_CHAT_DB=/home/hunterjaxx/.omnigent/chat.db \
DATABASE_URL=postgresql://omnigent:omnigent@127.0.0.1:54329/omnigent_usage \
PYTHONPATH=. python -c 'from sync.main import run_once; print(run_once("/home/hunterjaxx/.omnigent/chat.db", "postgresql://omnigent:omnigent@127.0.0.1:54329/omnigent_usage"))'
```

Expected: prints session count ≥ 1; `psql` shows rows:

```bash
docker exec -i omnigent-usage-test-pg psql -U omnigent -d omnigent_usage -c 'SELECT session_id, total_tokens FROM session_usage;'
docker rm -f omnigent-usage-test-pg
```

- [ ] **Step 3: Commit**

```bash
git add sync/main.py
git commit -m "feat: add usage-sync polling loop entrypoint"
```

---

### Task 5: Docker Compose stack

**Files:**
- Create: `sync/Dockerfile`
- Create: `docker-compose.yml`
- Create: `.env.example`

- [ ] **Step 1: Write Dockerfile**

```dockerfile
# sync/Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app/sync
ENV PYTHONPATH=/app
CMD ["python", "-m", "sync.main"]
```

Note: build context is `./sync`, so `COPY . /app/sync` places package at `/app/sync`. Ensure `requirements.txt` remains at sync root.

- [ ] **Step 2: Write compose + env example**

```yaml
# docker-compose.yml
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_USER: omnigent
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-omnigent}
      POSTGRES_DB: omnigent_usage
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U omnigent -d omnigent_usage"]
      interval: 5s
      timeout: 5s
      retries: 10
    restart: unless-stopped

  usage-sync:
    build: ./sync
    environment:
      OMNIGENT_CHAT_DB: /omnigent/chat.db
      DATABASE_URL: postgresql://omnigent:${POSTGRES_PASSWORD:-omnigent}@postgres:5432/omnigent_usage
      SYNC_INTERVAL_SECONDS: ${SYNC_INTERVAL_SECONDS:-30}
    volumes:
      - ${OMNIGENT_DIR:-${HOME}/.omnigent}:/omnigent:ro
    depends_on:
      postgres:
        condition: service_healthy
    restart: unless-stopped

  grafana:
    image: grafana/grafana:11.5.2
    ports:
      - "${GRAFANA_PORT:-3000}:3000"
    environment:
      GF_SECURITY_ADMIN_USER: ${GRAFANA_ADMIN_USER:-admin}
      GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_ADMIN_PASSWORD:-admin}
      GF_USERS_DEFAULT_THEME: dark
      GF_AUTH_ANONYMOUS_ENABLED: "false"
    volumes:
      - grafana_data:/var/lib/grafana
      - ./grafana/provisioning:/etc/grafana/provisioning:ro
      - ./grafana/dashboards:/var/lib/grafana/dashboards:ro
    depends_on:
      - postgres
    restart: unless-stopped

volumes:
  pgdata:
  grafana_data:
```

```env
# .env.example
OMNIGENT_DIR=~/.omnigent
POSTGRES_PASSWORD=omnigent
SYNC_INTERVAL_SECONDS=30
GRAFANA_PORT=3000
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=admin
```

- [ ] **Step 3: Verify compose builds (Grafana provisioning stubs OK temporarily)**

Create minimal stubs so Grafana starts before Task 6 finishes — or proceed to Task 6 first if preferred. Minimum stub:

`grafana/provisioning/datasources/datasource.yml` and dashboards provider (full content in Task 6). If Task 5 is done alone, create empty dashboard provider pointing at `/var/lib/grafana/dashboards`.

Run: `docker compose build usage-sync`  
Expected: image builds successfully

- [ ] **Step 4: Commit**

```bash
git add sync/Dockerfile docker-compose.yml .env.example
git commit -m "feat: add Docker Compose stack for sync, Postgres, Grafana"
```

---

### Task 6: Grafana datasource + MVP dashboard (layout A)

**Files:**
- Create: `grafana/provisioning/datasources/datasource.yml`
- Create: `grafana/provisioning/dashboards/dashboards.yml`
- Create: `grafana/dashboards/omnigent-usage.json`

- [ ] **Step 1: Provision datasource**

```yaml
# grafana/provisioning/datasources/datasource.yml
apiVersion: 1
datasources:
  - name: OmnigentUsage
    uid: omnigent_usage
    type: postgres
    access: proxy
    url: postgres:5432
    user: omnigent
    secureJsonData:
      password: omnigent
    jsonData:
      database: omnigent_usage
      sslmode: disable
      postgresVersion: 1600
    isDefault: true
    editable: false
```

```yaml
# grafana/provisioning/dashboards/dashboards.yml
apiVersion: 1
providers:
  - name: Omnigent
    orgId: 1
    folder: ""
    type: file
    disableDeletion: false
    updateIntervalSeconds: 30
    options:
      path: /var/lib/grafana/dashboards
```

- [ ] **Step 2: Create dashboard JSON**

Create `grafana/dashboards/omnigent-usage.json` as a Grafana 11 dashboard with:

1. **Title:** `Omnigent Usage`
2. **Refresh:** `30s`
3. **Timezone:** `utc`
4. **Panels (layout A):**
   - Row of 4 stats (x=0/6/12/18, w=6, h=4, y=0):
     - Sessions: `SELECT COUNT(*) FROM sessions`
     - Total tokens: `SELECT COALESCE(SUM(total_tokens),0) FROM session_usage`
     - Known cost: `SELECT COALESCE(SUM(total_cost_usd),0) FROM session_usage WHERE total_cost_usd IS NOT NULL`
     - Tokens today: `SELECT COALESCE(SUM(total_tokens),0) FROM usage_daily WHERE day = (NOW() AT TIME ZONE 'UTC')::date`
   - Timeseries (y=4, h=8, w=24): query `usage_daily` for `$__timeFrom`/`$__timeTo` — use:
     ```sql
     SELECT day AS time, total_tokens AS tokens, total_cost_usd AS known_cost
     FROM usage_daily
     WHERE day BETWEEN $__timeFrom::date AND $__timeTo::date
     ORDER BY 1
     ```
     (Format as time series; if Grafana needs epoch, use `day::timestamp`)
   - Table (y=12, h=12, w=24):
     ```sql
     SELECT s.title, s.agent_name, s.status, s.updated_at,
            u.input_tokens, u.output_tokens, u.cache_read_input_tokens,
            u.total_tokens, u.total_cost_usd
     FROM sessions s
     JOIN session_usage u ON u.session_id = s.session_id
     ORDER BY s.updated_at DESC
     ```

Use datasource uid `omnigent_usage`. Keep JSON valid (escape properly). Prefer building via Grafana UI once stack is up, then export — acceptable alternative for the implementer:

1. `docker compose up -d`
2. Manually create panels once
3. Export JSON to `grafana/dashboards/omnigent-usage.json`
4. Restart Grafana and confirm provisioned load

If exporting manually, still commit the exported JSON in this task.

Minimal hand-written dashboard skeleton (implementer must ensure panels work):

```json
{
  "annotations": { "list": [] },
  "editable": true,
  "fiscalYearStartMonth": 0,
  "graphTooltip": 0,
  "id": null,
  "links": [],
  "panels": [],
  "refresh": "30s",
  "schemaVersion": 39,
  "tags": ["omnigent"],
  "templating": { "list": [] },
  "time": { "from": "now-30d", "to": "now" },
  "timepicker": {},
  "timezone": "utc",
  "title": "Omnigent Usage",
  "uid": "omnigent-usage",
  "version": 1
}
```

Fill `panels` with the four stats, one timeseries, and one table as specified above (full panel objects required in the committed file — do not leave `panels: []`).

- [ ] **Step 3: Bring stack up and verify**

```bash
# ensure .env exists
cp -n .env.example .env
# expand HOME for OMNIGENT_DIR if needed — set absolute path in .env:
# OMNIGENT_DIR=/home/hunterjaxx/.omnigent
docker compose up -d --build
docker compose logs usage-sync --tail 50
```

Expected: sync logs `synced N sessions`; open `http://localhost:3000` (admin/admin); dashboard **Omnigent Usage** visible with real token numbers matching a sample decode from SQLite.

Verify one session:

```bash
python3 - <<'PY'
import sqlite3, json, zstandard as zstd
db=sqlite3.connect('file:/home/hunterjaxx/.omnigent/chat.db?mode=ro', uri=True)
blob=db.execute('select session_usage from omnigent_conversation_metadata where session_usage is not null').fetchone()[0]
idx=blob.find(b'\x28\xb5\x2f\xfd')
print(json.loads(zstd.ZstdDecompressor().decompress(blob[idx:])))
PY
```

Compare `total_tokens` to Grafana table / `psql` via `docker compose exec postgres psql -U omnigent -d omnigent_usage -c 'select * from session_usage;'`.

- [ ] **Step 4: Commit**

```bash
git add grafana/
git commit -m "feat: provision Grafana Omnigent usage dashboard"
```

---

### Task 7: README + final verification

**Files:**
- Create: `README.md`
- Modify: `.gitignore` if needed (already ignores `.env`, `.superpowers/`)

- [ ] **Step 1: Write README**

Include:
- Purpose
- Prerequisites: Docker Compose, local Omnigent with `~/.omnigent/chat.db`
- Setup: copy `.env.example` → `.env`, set `OMNIGENT_DIR` to absolute path
- Run: `docker compose up -d --build`
- Open Grafana at `http://localhost:3000` (defaults admin/admin)
- What the panels mean (tokens always; cost only when Omnigent records it; daily attribution by UTC `updated_at`)
- Tests: `python -m venv .venv && . .venv/bin/activate && pip install -r sync/requirements.txt && PYTHONPATH=. pytest -v`
- Link to design spec under `docs/superpowers/specs/`

- [ ] **Step 2: End-to-end check**

- `docker compose ps` — all healthy/running  
- Grafana dashboard loads without datasource errors  
- At least one session row with non-zero tokens if Omnigent has usage  

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add README for Omnigent usage dashboard"
```

---

## Spec coverage checklist

| Spec item | Task |
|-----------|------|
| Docker Compose local run | 5, 7 |
| Per-session table | 6 |
| Daily trends | 3, 6 |
| Overview stats | 6 |
| Tokens always; cost nullable / no estimates | 1–3, 6 |
| Read-only Omnigent DB | 2, 5 |
| zstd decode | 1 |
| Postgres tables sessions / session_usage / usage_daily | 3 |
| UTC day via updated_at | 3 |
| Sync ~30s | 4, 5 |
| Grafana port 3000; Postgres internal | 5 |
| Failure: undecodable blob → zeros | 2 |
| Failure: sync error retry | 4 |

## Placeholder / consistency review

- Function names consistent: `decode_session_usage`, `extract_sessions`, `SessionRow`, `apply_schema`, `upsert_sessions`, `rebuild_usage_daily`, `sync_all`, `run_once`
- Cost field always `total_cost_usd`
- No TBD left in task steps; dashboard JSON must be fully filled in Task 6 (export-from-UI path allowed)
