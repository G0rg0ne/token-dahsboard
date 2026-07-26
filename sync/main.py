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
