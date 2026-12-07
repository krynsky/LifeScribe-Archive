-- LifeScribe Archive v1 Normalized Schema (Migration 001)

-- Configured root folders / import sources
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    mode TEXT NOT NULL DEFAULT 'reference',       -- 'reference' | 'managed_upload'
    default_domain TEXT,
    folder_domain_map_json TEXT NOT NULL DEFAULT '{}',
    default_tags_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_scanned_at TEXT,
    created_at TEXT NOT NULL
);

-- Canonical indexed items (files or sub-records extracted from export bundles)
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    parent_item_id TEXT REFERENCES items(id) ON DELETE CASCADE,
    content_hash TEXT NOT NULL,
    sidecar_hash TEXT NOT NULL DEFAULT '',
    canonical_path TEXT NOT NULL,
    title TEXT NOT NULL,
    extension TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    file_mtime REAL,
    availability TEXT NOT NULL DEFAULT 'available', -- 'available' | 'missing' | 'offline'
    extraction_status TEXT NOT NULL,                -- 'ready' | 'partial' | 'metadata_only' | 'unsupported' | 'failed'
    extractor_name TEXT NOT NULL DEFAULT '',
    warning TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT 'Unclassified',
    domain_source TEXT NOT NULL DEFAULT 'auto',     -- 'folder_rule' | 'signature' | 'custom_rule' | 'manual' | 'llm_suggested' | 'auto'
    content_type TEXT NOT NULL DEFAULT 'document',
    source_platform TEXT NOT NULL DEFAULT 'local_file',
    privacy_label TEXT NOT NULL DEFAULT 'private',  -- 'private' | 'shareable' | 'publishable' | 'restricted'
    primary_date TEXT,                              -- ISO-8601 best event/capture/document date (NEVER raw mtime unless flagged)
    primary_date_type TEXT,                         -- 'captured' | 'published' | 'created' | 'document_date' | 'inferred'
    word_count INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL,                          -- for video/audio
    metadata_json TEXT NOT NULL DEFAULT '{}',
    user_notes TEXT NOT NULL DEFAULT '',
    embedding_status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'ready' | 'skipped' | 'failed'
    imported_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_items_hash ON items(content_hash);
CREATE INDEX IF NOT EXISTS idx_items_domain ON items(domain);
CREATE INDEX IF NOT EXISTS idx_items_content_type ON items(content_type);
CREATE INDEX IF NOT EXISTS idx_items_primary_date ON items(primary_date);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(extraction_status, availability);
CREATE INDEX IF NOT EXISTS idx_items_source_path ON items(source_id, canonical_path);
CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_item_id);

-- Path history & duplicate location tracking
CREATE TABLE IF NOT EXISTS item_paths (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    is_current INTEGER NOT NULL DEFAULT 1,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (item_id, path)
);

CREATE INDEX IF NOT EXISTS idx_item_paths_source_path ON item_paths(source_id, path);

-- Typed dates per item (supports multi-date records & timeline accuracy)
CREATE TABLE IF NOT EXISTS item_dates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    date_value TEXT NOT NULL,                       -- ISO-8601 (YYYY, YYYY-MM, or YYYY-MM-DD[THH:MM:SS])
    date_year INTEGER,
    date_month INTEGER,
    date_type TEXT NOT NULL,                        -- 'captured' | 'published' | 'created' | 'document_date' | 'trip_start' | 'trip_end'
    source TEXT NOT NULL                            -- 'exif' | 'xmp' | 'document' | 'export' | 'manual'
);

CREATE INDEX IF NOT EXISTS idx_item_dates_year_month ON item_dates(date_year, date_month);
CREATE INDEX IF NOT EXISTS idx_item_dates_item ON item_dates(item_id);

-- Structured geographic points & resolved places
CREATE TABLE IF NOT EXISTS item_locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    latitude REAL,
    longitude REAL,
    country TEXT,
    region TEXT,
    city TEXT,
    place_label TEXT,
    visited_at TEXT,                                -- optional timestamp (essential for Google Timeline multi-point files)
    source TEXT NOT NULL,                           -- 'exif_gps' | 'xmp_gps' | 'quicktime_gps' | 'google_timeline' | 'manual'
    verified INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_item_locations_country_city ON item_locations(country, city);
CREATE INDEX IF NOT EXISTS idx_item_locations_item ON item_locations(item_id);

-- Normalized tags, XMP/MWG people labels, keywords & manual annotations
CREATE TABLE IF NOT EXISTS item_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag_type TEXT NOT NULL,                         -- 'person' | 'place' | 'keyword' | 'topic' | 'category'
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    source TEXT NOT NULL,                           -- 'xmp_mwg_face' | 'xmp_iptc' | 'exif' | 'export' | 'folder_rule' | 'custom_rule' | 'manual' | 'llm_suggested'
    verified INTEGER NOT NULL DEFAULT 0,
    UNIQUE(item_id, tag_type, normalized_value, source)
);

CREATE INDEX IF NOT EXISTS idx_item_tags_type_norm ON item_tags(tag_type, normalized_value);
CREATE INDEX IF NOT EXISTS idx_item_tags_item ON item_tags(item_id);

-- Searchable text chunks & timestamped transcript segments
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    locator TEXT NOT NULL,                          -- 'Page 3' | 'Sheet Trips, row 12' | '00:04:10–00:04:45' | 'Metadata'
    text TEXT NOT NULL,
    start_time_sec REAL,                            -- populated for video/audio transcripts
    end_time_sec REAL
);

CREATE INDEX IF NOT EXISTS idx_chunks_item ON chunks(item_id);

-- Lexical full-text search (instant on import)
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    title,
    domain,
    content_type,
    tags_text,
    item_id UNINDEXED,
    chunk_id UNINDEXED,
    tokenize='porter unicode61 remove_diacritics 2'
);

-- Reusable user classification rules
CREATE TABLE IF NOT EXISTS classification_rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled INTEGER NOT NULL DEFAULT 1,
    conditions_json TEXT NOT NULL,                  -- e.g. {"path_contains": "Kaiser", "ext_in": [".pdf"]}
    actions_json TEXT NOT NULL,                     -- e.g. {"set_domain": "Health", "add_tags": ["medical"]}
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rules_priority ON classification_rules(enabled, priority);

-- Background jobs (scan, reclassify, embed, export)
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,                         -- 'scan' | 'embed' | 'reclassify' | 'migrate' | 'ai_classify'
    status TEXT NOT NULL,                           -- 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted'
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);

-- Multi-turn chat sessions & settings
CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    provider_id TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,                             -- 'user' | 'assistant'
    content TEXT NOT NULL,
    reasoning_content TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
