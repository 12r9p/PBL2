ALTER TABLE device_messages ADD COLUMN location TEXT NOT NULL DEFAULT '';
ALTER TABLE device_messages ADD COLUMN bitmap_black TEXT;
ALTER TABLE device_messages ADD COLUMN bitmap_red TEXT;
