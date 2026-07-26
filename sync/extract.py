from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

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
    display_cost_usd: float | None = None
    cost_source: str = "none"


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
