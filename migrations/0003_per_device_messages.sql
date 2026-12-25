ALTER TABLE devices ADD COLUMN last_seen_at INTEGER;

CREATE TABLE IF NOT EXISTS device_messages (
  device_id TEXT PRIMARY KEY REFERENCES devices(device_id) ON DELETE CASCADE,
  message TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  delivered_at TEXT
);
