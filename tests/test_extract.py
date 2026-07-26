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
