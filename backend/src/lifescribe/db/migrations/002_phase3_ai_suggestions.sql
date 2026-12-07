-- Phase 3: Reviewable AI classification suggestion queue (never silently mutates user data)

CREATE TABLE IF NOT EXISTS ai_suggestions (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
    suggested_domain TEXT,
    suggested_content_type TEXT,
    suggested_tags_json TEXT NOT NULL DEFAULT '[]',
    suggested_date TEXT,
    rationale TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_ai_suggestions_status ON ai_suggestions(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_suggestions_item ON ai_suggestions(item_id);
