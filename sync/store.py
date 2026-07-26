from __future__ import annotations

from pathlib import Path

import psycopg

from sync.extract import SessionRow
from sync.pricing import PricingTable, apply_display_costs

_SCHEMA = Path(__file__).with_name("schema.sql").read_text()


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_SCHEMA)


def upsert_sessions(conn: psycopg.Connection, rows: list[SessionRow]) -> None:
    with conn.cursor() as cur:
        for row in rows:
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
                    row.session_id,
                    row.title,
                    row.agent_name,
                    row.status,
                    row.created_at,
                    row.updated_at,
                    row.workspace,
                    row.parent_session_id,
                ),
            )
            cur.execute(
                """
                INSERT INTO session_usage (
                  session_id, input_tokens, output_tokens,
                  cache_read_input_tokens, total_tokens, total_cost_usd,
                  display_cost_usd, cost_source, synced_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NOW())
                ON CONFLICT (session_id) DO UPDATE SET
                  input_tokens = EXCLUDED.input_tokens,
                  output_tokens = EXCLUDED.output_tokens,
                  cache_read_input_tokens = EXCLUDED.cache_read_input_tokens,
                  total_tokens = EXCLUDED.total_tokens,
                  total_cost_usd = EXCLUDED.total_cost_usd,
                  display_cost_usd = EXCLUDED.display_cost_usd,
                  cost_source = EXCLUDED.cost_source,
                  synced_at = NOW()
                """,
                (
                    row.session_id,
                    row.input_tokens,
                    row.output_tokens,
                    row.cache_read_input_tokens,
                    row.total_tokens,
                    row.total_cost_usd,
                    row.display_cost_usd,
                    row.cost_source,
                ),
            )


def rebuild_usage_daily(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE usage_daily")
        cur.execute(
            """
            INSERT INTO usage_daily (
              day, input_tokens, output_tokens, total_tokens, total_cost_usd,
              session_count
            )
            SELECT
              (s.updated_at AT TIME ZONE 'UTC')::date AS day,
              COALESCE(SUM(u.input_tokens), 0),
              COALESCE(SUM(u.output_tokens), 0),
              COALESCE(SUM(u.total_tokens), 0),
              SUM(u.display_cost_usd),
              COUNT(*)
            FROM sessions s
            JOIN session_usage u ON u.session_id = s.session_id
            GROUP BY 1
            """
        )


def sync_all(
    conn: psycopg.Connection,
    rows: list[SessionRow],
    pricing: PricingTable | None = None,
) -> None:
    if pricing is not None:
        apply_display_costs(rows, pricing)
    upsert_sessions(conn, rows)
    rebuild_usage_daily(conn)
