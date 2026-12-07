-- Phase 5: Live file monitoring, filesystem identity tracking, photo pixel fingerprinting, and per-source delete policies

ALTER TABLE sources ADD COLUMN watch_enabled INTEGER NOT NULL DEFAULT 1;
ALTER TABLE sources ADD COLUMN delete_policy TEXT NOT NULL DEFAULT 'auto_delete';

ALTER TABLE items ADD COLUMN file_dev INTEGER;
ALTER TABLE items ADD COLUMN file_ino INTEGER;
ALTER TABLE items ADD COLUMN media_fingerprint TEXT NOT NULL DEFAULT '';
ALTER TABLE items ADD COLUMN missing_since TEXT;

CREATE INDEX IF NOT EXISTS idx_items_dev_ino ON items(file_dev, file_ino);
CREATE INDEX IF NOT EXISTS idx_items_media_fp ON items(media_fingerprint);
