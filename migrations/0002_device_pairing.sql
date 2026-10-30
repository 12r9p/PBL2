CREATE TABLE IF NOT EXISTS devices (
  device_id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL,
  paired_at INTEGER
);

CREATE TABLE IF NOT EXISTS pairing_sessions (
  code_hash TEXT PRIMARY KEY,
  device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL,
  claimed_at INTEGER
);

CREATE INDEX IF NOT EXISTS pairing_sessions_device_id_idx
  ON pairing_sessions(device_id);

CREATE TABLE IF NOT EXISTS control_tokens (
  token_hash TEXT PRIMARY KEY,
  device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL
);

ALTER TABLE telemetry ADD COLUMN device_id TEXT;
