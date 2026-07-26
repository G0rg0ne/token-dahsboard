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
  display_cost_usd DOUBLE PRECISION,
  cost_source TEXT NOT NULL DEFAULT 'none',
  synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS usage_daily (
  day DATE PRIMARY KEY,
  input_tokens BIGINT NOT NULL DEFAULT 0,
  output_tokens BIGINT NOT NULL DEFAULT 0,
  total_tokens BIGINT NOT NULL DEFAULT 0,
  total_cost_usd DOUBLE PRECISION,
  session_count BIGINT NOT NULL DEFAULT 0
);

-- Existing volumes created before cost estimation:
ALTER TABLE session_usage ADD COLUMN IF NOT EXISTS display_cost_usd DOUBLE PRECISION;
ALTER TABLE session_usage ADD COLUMN IF NOT EXISTS cost_source TEXT NOT NULL DEFAULT 'none';
