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
        cur.execute(
            "SELECT total_tokens, total_cost_usd "
            "FROM session_usage WHERE session_id='bbb'"
        )
        total, cost = cur.fetchone()
        assert total == 4
        assert cost is None
        cur.execute(
            "SELECT total_tokens, total_cost_usd, session_count "
            "FROM usage_daily WHERE day = DATE '2026-07-26'"
        )
        tok, cost_sum, sc = cur.fetchone()
        assert tok == 21
        assert cost_sum == pytest.approx(0.1)
        assert sc == 2


def test_daily_rollup_null_cost_when_no_session_costs(conn):
    rows = [
        SessionRow(
            session_id="ccc",
            title="c",
            agent_name="cursor-native-ui",
            status="idle",
            created_at=datetime(2026, 7, 25, 10, 0, tzinfo=timezone.utc),
            updated_at=datetime(2026, 7, 25, 12, 0, tzinfo=timezone.utc),
            workspace="/tmp",
            parent_session_id=None,
            input_tokens=5,
            output_tokens=1,
            cache_read_input_tokens=0,
            total_tokens=6,
            total_cost_usd=None,
        ),
    ]
    sync_all(conn, rows)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT total_tokens, total_cost_usd, session_count "
            "FROM usage_daily WHERE day = DATE '2026-07-25'"
        )
        tok, cost_sum, sc = cur.fetchone()
        assert tok == 6
        assert cost_sum is None
        assert sc == 1
        cur.execute(
            "SELECT NULLIF(total_cost_usd, 0) AS known_cost "
            "FROM usage_daily WHERE day = DATE '2026-07-25'"
        )
        assert cur.fetchone()[0] is None
