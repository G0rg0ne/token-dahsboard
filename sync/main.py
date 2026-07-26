from __future__ import annotations

import logging
import os
import time

import psycopg

from sync.extract import extract_sessions
from sync.pricing import load_pricing
from sync.store import apply_schema, sync_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("usage-sync")


def run_once(db_path: str, dsn: str, pricing_path: str | None = None) -> int:
    rows = extract_sessions(db_path)
    pricing = load_pricing(pricing_path) if pricing_path else None
    with psycopg.connect(dsn, autocommit=True) as conn:
        apply_schema(conn)
        sync_all(conn, rows, pricing=pricing)
    return len(rows)


def main() -> None:
    db_path = os.environ["OMNIGENT_CHAT_DB"]
    dsn = os.environ["DATABASE_URL"]
    pricing_path = os.environ.get("PRICING_FILE")
    interval = int(os.environ.get("SYNC_INTERVAL_SECONDS", "30"))
    logger.info(
        "starting usage-sync db=%s interval=%ss pricing=%s",
        db_path,
        interval,
        pricing_path or "(none)",
    )
    while True:
        try:
            n = run_once(db_path, dsn, pricing_path=pricing_path)
            logger.info("synced %s sessions", n)
        except Exception:  # noqa: BLE001
            logger.exception("sync cycle failed; will retry")
        time.sleep(interval)


if __name__ == "__main__":
    main()
