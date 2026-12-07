# LifeScribe Archive — Architecture & Build Specification

**Project Root:** `D:\My Data\My Apps\LifeScribe Archive`
**Default User Data Root (Configurable):** `D:\My Data\App Data\LifeScribe Archive`
**Status:** Locked v1 Blueprint (ready for Phase 1 implementation)

---

## 1. Product Vision & Core Principles

**LifeScribe Archive** is a local-first, single-person personal data archive and analytics platform. It indexes heterogeneous personal files, documents, service exports, and lightweight photo/video metadata + transcripts into a single structured SQLite repository—providing **automatic LLM-free visualizations, statistics, and hybrid search**, plus **optional AI chat and local MCP access** (supporting local LLMs, cloud APIs, and existing monthly AI subscriptions via MCP).

### Guiding Principles
1. **Zero-AI Core:** Search, filtering, classification, and all five analytical dashboards/visualizations work 100% locally with **no LLM configured**.
2. **Reference-in-Place by Default:** Original files stay untouched where they live (no duplicating multi-GB/TB folders or photo libraries). Optional copy-on-import applies *only* to browser drag-and-drop uploads.
3. **Don't Rebuild DigiKam or Immich:** Photos and videos are indexed for their **metadata and transcripts as life evidence** (EXIF/XMP/MWG-RS faces, dates, GPS, keywords, `.srt`/`.vtt`/`.txt` transcripts) with lightweight thumbnails and links back to the original files—not as a full photo/video DAM or media player.
4. **Structured First, Text Second:** Dates, locations, domains, content types, and tags are promoted into normalized SQLite columns at ingest time so visualizations, SQL filters, and hybrid RAG are fast, accurate, and deterministic.
5. **Epistemic Trust & Provenance:** Always distinguish capture/event dates from filesystem `mtime`, camera GPS from confirmed presence, automated tags (`folder_rule`, `signature`, `llm_suggested`) from `manual` user annotations, and untrusted source text from system instructions.
6. **Single Codebase, Three Deployment Targets:** Built first as a cross-platform **local web app** (Python FastAPI + React/TypeScript SPA), with clean config boundaries so an **Ubuntu Docker container** (LAN/self-hosted) and a **Tauri standalone desktop installer** (Windows/macOS sharing) require zero core rewrites later.

### Explicit v1 Non-Goals (Deferred to v2 / Backlog)
- LifeScribe (`lifescribe.us`) biography import and publishing connectors → **v2**
- Immich API connector (unnecessary while media metadata is embedded in files; optional album/smart-search link-out later) → **v2**
- Obsidian Markdown vault as primary store / one-way Markdown export → **Backlog**
- Full photo/video gallery, face-management UI, or video transcoding player → **Out of scope**
- Multi-user LAN authentication & Family Legacy Portal mode → **v2 (Docker phase)**
- Tauri/PyInstaller desktop packaging → **v2 (Distribution phase)**

---

## 2. Technology Stack & Code Reuse Map

### Stack
* **Backend:** Python 3.12+, `uv`, FastAPI, Uvicorn, Pydantic v2, `httpx` (async), SQLite 3 (WAL mode + FTS5 + `sqlite-vec`).
* **Frontend:** React 19, TypeScript, Vite, React Router, TanStack Query, Tailwind CSS (or clean CSS modules), charting (`recharts` or `echarts`), interactive map (`leaflet` / `react-leaflet` with offline/lightweight tiles or vector GeoJSON fallback), `lucide-react`.
* **Extraction & Media Metadata:** `pypdf`, `python-docx`, `openpyxl`, `xlrd`, `python-pptx`, `beautifulsoup4`, `charset-normalizer`, `defusedxml`, `Pillow`, optional external `exiftool` (for full MWG-RS face regions & video QuickTime/XMP metadata) and optional `tesseract` / `docling` (pluggable fallback).
* **Local Embeddings (Background):** `fastembed` (lightweight ONNX runtime, zero Ollama dependency) **or** OpenAI-compatible `/v1/embeddings` (e.g., Ollama on a LAN GPU).
* **MCP Server:** Official Python `mcp` SDK (stdio / local SSE transport) wrapping the exact same read-only query tools used by built-in chat.

### Reference Codebases (Read-Only Cherry-Pick Sources)
Do **not** modify either legacy repository; selectively port proven logic into this clean codebase:
* **From `D:\My Data\My Apps\LifeScribe Archive New`:**
  * `archive/extract.py`: ZIP-bomb guard, encoding detection, HTML sanitizer, `defusedxml` XMP parsing, EXIF GPS DMS-to-decimal math, `exiftool` subprocess invocation.
  * `archive/geo.py` + `archive/countries.geojson`: Pure-Python point-in-polygon offline country resolution (to be extended with offline city/region lookup).
  * `archive/llm.py`: Epistemic grounding & prompt-injection-resistant system prompt, strict endpoint validation.
  * `archive/app.py`: Safe EXIF-transposed thumbnail generation and path traversal defenses.
* **From `D:\My Data\My Apps\LifeScribe Archive` (v1):**
  * `apps/backend/src/lifescribe/llm/openai_compatible.py`: Async `httpx` SSE streaming client including `reasoning_content` / `reasoning` deltas.
  * `apps/backend/src/lifescribe/chat/orchestrator.py`: Typed SSE event stream (`session`, `retrieval`, `reasoning`, `chunk`, `citations`, `done`).
  * `apps/backend/src/lifescribe/ingest/extractors/router.py`: Multi-engine fallback routing with engine provenance (`engine_selected`, `engine_attempts`, `engine_warnings`).
  * `apps/backend/src/lifescribe/vault/schemas.py`: `PrivacyLabel` enum (`private`, `shareable`, `publishable`, `restricted`) for future family/sharing ACLs.

---

## 3. Configurable App Data Storage (`data_dir`)

All generated application data must live in **one user-chosen directory** (e.g., `D:\My Data\App Data\LifeScribe Archive`).

### Resolution Order
1. Environment variable `LIFESCRIBE_DATA_DIR` (highest priority — used by CLI, tests, and future Docker deployments).
2. Bootstrap pointer file:
   * Windows: `%APPDATA%\LifeScribeArchive\bootstrap.json`
   * macOS: `~/Library/Application Support/LifeScribeArchive/bootstrap.json`
   * Linux: `${XDG_CONFIG_HOME:-~/.config}/lifescribe-archive/bootstrap.json`
   * Contents: `{"data_dir": "D:\\My Data\\App Data\\LifeScribe Archive"}`
3. First-run default / setup screen: Prompts the user to confirm or choose their `data_dir` before indexing begins.

### Directory Layout Inside `data_dir`
```text
<data_dir>/
├── archive.sqlite3          # Canonical relational DB + FTS5 + sqlite-vec
├── thumbnails/              # Content-hashed lightweight JPEG previews (max 600px)
├── uploads/                 # Browser drag-and-drop staged files only
├── models/                  # Optional local ONNX embedding cache (fastembed)
├── exports/                 # Generated JSON/CSV/ZIP exports
└── logs/                    # Rotating structured server/ingestion logs
```

### Changing `data_dir` in Settings → Storage
Two explicit, safe modes:
1. **Switch to Existing Directory:** Validates target contains a compatible `archive.sqlite3` (or initializes an empty one), updates `bootstrap.json`, and reloads services.
2. **Migrate Current Data:** Pauses background workers (scanner & embedder), executes `PRAGMA wal_checkpoint(TRUNCATE)`, copies `archive.sqlite3` and subdirectories to the new path, verifies SHA-256 checksums, updates `bootstrap.json`, and switches cleanly (leaving the old copy intact until the user chooses to remove it).

---

## 4. Reference-in-Place Indexing & Change/Move Resilience

Every configured source folder (`sources` table) is scanned without copying originals.

### File Identity & Reconciliation Lifecycle
* Compute a fast **content fingerprint**:
  * Files `<= 64 MB`: full SHA-256.
  * Files `> 64 MB` (e.g., large home videos): fast composite hash (`size` + first 1 MB + middle 1 MB + last 1 MB + embedded XMP sidecar hash) so scanning multi-GB videos stays fast.
* Track `(source_id, path, file_size, file_mtime, content_hash, sidecar_hash, availability_status)`.
* **On re-scan:**
  1. **Unchanged (`path`, `file_size`, `file_mtime`, `sidecar_hash` match):** Skip instantly.
  2. **Updated in place (same `path`, changed hash):** Re-run extractor, update chunks/metadata/embeddings, mark embedding stale, and **preserve all manual annotations and manual classifications**.
  3. **Moved or renamed (old `path` missing, new `path` has matching `content_hash`):** Re-link the existing `item_id` to the new path (recording prior path in `item_paths`), keeping zero duplicates and preserving all annotations.
  4. **Missing / unplugged drive (`path` not found, root unreachable or file deleted):** Set `availability_status = 'missing'` (or `'offline'` if the root volume is unmounted). Never silently delete user history or annotations.

---

## 5. Two-Layer Classification System

Informed directly by the user's real archive taxonomy (`D:\My Data\Vault`: `Bookmarks`, `Communication`, `Finance`, `Genealogy`, `Health`, `Knowledge`, `Location`, `Misc`, `Social Media`, `Sports`, `Websites`, `Work`).

### Layer A — Deterministic Classification at Import (LLM-Free, Instant)
Every indexed item receives three orthogonal facets, each stored with **provenance** (`folder_rule`, `signature`, `custom_rule`, `manual`, `llm_suggested`):
1. **`domain` (Life Domain):**
   * When registering a root folder, the import preview inspects top-level subdirectories and proposes a **Folder-to-Domain Mapping** (e.g., `D:\My Data\Vault\Health\*` → `Health`, `Finance\*` → `Finance`, `Websites\*` → `Websites`, etc.).
   * Users can accept auto-mapping, override individual folder mappings, or assign a single default domain + default tags to the entire source (e.g., pointing to a photo library → `Media`).
2. **`content_type` (What the item is):**
   * Derived from format & content signature: `document`, `spreadsheet`, `presentation`, `note`, `blog_post`, `email`, `chat_log`, `sms_log`, `bookmark`, `location_history`, `health_record`, `financial_record`, `genealogy`, `social_post`, `photo`, `video`, `audio`, `transcript`, `web_archive`, `other`.
3. **`source_platform` (Origin system, when detectable):**
   * Detected via file/schema signatures or path conventions: `wordpress`, `google_timeline`, `facebook`, `twitter`, `google_buzz`, `posterous`, `outlook`, `icq`, `trillian`, `digsby`, `sms_backup`, `quicken`, `kaiser`, `followmyhealth`, `workflowy`, `firefox`, `delicious`, `camera_exif`, `local_file`.

### Layer B — Post-Import Classification & Triage
Designed specifically for mixed or legacy catch-all folders (e.g., `Misc\WORD`, `Misc\EXCEL`, `Misc\Dell 400sc`):
1. **Saved Auto-Classification Rules (LLM-Free):** User-defined rules (`path contains`, `extension in`, `text matches`, `tag present` → set `domain`, add `tags`, set `privacy_label`). Rules can be previewed, applied retroactively in bulk, and automatically evaluated on future imports.
2. **Bulk Manual Triage UI:** Filter `Misc` or `Unclassified` items, multi-select, and assign domains/tags in one click. Manual assignments (`source = 'manual'`) are locked against overwrite by automatic re-scans.
3. **Optional AI Suggestion Queue (Phase 3, LLM opt-in):** Run an on-demand background pass over `Misc`/unclassified items to propose `domain`, `content_type`, `tags`, and inferred `document_date`. Suggestions land in a **Review Queue** for one-click bulk approval—never silently mutating user-curated data.

---

## 6. Extensible Extractor Registry (Vault-Informed Formats)

A simple Python registry (`backend/src/lifescribe/extractors/`) where each format/bundle is a self-contained module implementing `can_handle(path, sniff_bytes) -> bool` and `extract(path) -> ExtractedItem`.

### Phase 1 Extractors
* **Core Text & Office:** `.txt`, `.md`, `.csv`, `.tsv`, `.json`, `.xml`, `.html`/`.htm`, `.url`, `.pdf` (`pypdf` + empty-page OCR-needed detection), `.docx`, `.xlsx`, `.xls`, `.pptx`, `.eml`.
* **Photo Metadata (Metadata-Only Evidence):** `.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, `.tiff`, `.heic`, `.gif`, `.bmp`
  * Pillow EXIF + GPS IFD, `defusedxml` embedded XMP + adjacent `.xmp` sidecars, and optional `exiftool -json -n -struct` for **full MWG-RS face regions** (`mwg-rs:RegionList[].Name` where `Type == "Face"`), `IPTC:PersonInImage`, `XMP:Subject`/`Keywords`, `XMP:Title`/`Description`, and capture timestamps.
* **Video Metadata + Transcripts:** `.mp4`, `.mov`, `.mkv`, `.avi`, `.m4v`
  * Metadata-only via `exiftool` (`CreateDate`, `MediaCreateDate`, `Duration`, `Keys:LocationISO6709` / GPS, embedded XMP tags/people) — **no copying, no file size ceiling**.
  * Automatically detects and ingests adjacent transcript sidecars (`.srt`, `.vtt`, `<stem>.transcript.txt`, `<stem>.txt`) as **timestamped chunks** (locator e.g. `00:02:14–00:02:48`).
* **Vault-Informed Export Parsers (Standard Open Formats):**
  * **Google Location History / Timeline JSON** (`Records.json`, Semantic Location History `YYYY_MONTH.json`, `Timeline.json`) → extracts structured date + lat/lon visit records into `item_locations` & `item_dates` so the Travel Map lights up immediately.
  * **WordPress WXR XML Export** → parses individual posts/pages (`content_type = 'blog_post'`, publish date, categories/tags, clean HTML-to-text body).
  * **Netscape / Firefox / IE / Delicious Bookmarks HTML** → extracts URLs, titles, folder categories, and `ADD_DATE` timestamps.
  * **Workflowy OPML/TXT & Chat/SMS XML/JSON backups** → extracts structured dated entries cleanly.
* **Offline Geocoding (`geo/`):**
  * Natural Earth 1:50m country polygons (ported from Archive New) **plus** offline GeoNames `cities500` KD-tree/spatial lookup for nearest city/region/island resolution with approximate-boundary metadata.
* **Unsupported / Legacy Binaries (e.g., `.qdf` Quicken, `.mdb` Access, `.qxd` Quark, `.pst` Outlook, `.doc`):**
  * Indexed as **inventory records** (`status = 'unsupported'`) with path, size, domain, dates, and conversion guidance so they appear accurately in Archive Health without fabricating fake text.

---

## 7. Normalized SQLite Database Schema

All analytical dashboards, hybrid search, and AI tools query one clean relational schema (managed via versioned SQL migrations in `backend/src/lifescribe/db/migrations/`):

```sql
-- Configured root folders / import sources
CREATE TABLE sources (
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
CREATE TABLE items (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    parent_item_id TEXT REFERENCES items(id),     -- e.g., blog post inside a WordPress XML export
    content_hash TEXT NOT NULL,
    sidecar_hash TEXT NOT NULL DEFAULT '',
    canonical_path TEXT NOT NULL,
    title TEXT NOT NULL,
    extension TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    file_mtime REAL,
    availability TEXT NOT NULL DEFAULT 'available', -- 'available' | 'missing' | 'offline'
    extraction_status TEXT NOT NULL,              -- 'ready' | 'partial' | 'metadata_only' | 'unsupported' | 'failed'
    extractor_name TEXT NOT NULL DEFAULT '',
    warning TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT 'Unclassified',
    domain_source TEXT NOT NULL DEFAULT 'auto',   -- 'folder_rule' | 'signature' | 'custom_rule' | 'manual' | 'llm_suggested'
    content_type TEXT NOT NULL DEFAULT 'document',
    source_platform TEXT NOT NULL DEFAULT 'local_file',
    privacy_label TEXT NOT NULL DEFAULT 'private', -- 'private' | 'shareable' | 'publishable' | 'restricted'
    primary_date TEXT,                            -- ISO-8601 best event/capture/document date (NEVER raw mtime unless flagged)
    primary_date_type TEXT,                       -- 'captured' | 'published' | 'created' | 'document_date' | 'inferred'
    word_count INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL,                        -- for video/audio
    metadata_json TEXT NOT NULL DEFAULT '{}',
    user_notes TEXT NOT NULL DEFAULT '',
    embedding_status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'ready' | 'skipped' | 'failed'
    imported_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_items_hash ON items(content_hash);
CREATE INDEX idx_items_domain ON items(domain);
CREATE INDEX idx_items_content_type ON items(content_type);
CREATE INDEX idx_items_primary_date ON items(primary_date);
CREATE INDEX idx_items_status ON items(extraction_status, availability);

-- Path history & duplicate location tracking
CREATE TABLE item_paths (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES sources(id),
    is_current INTEGER NOT NULL DEFAULT 1,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (item_id, path)
);

-- Typed dates per item (supports multi-date records & timeline accuracy)
CREATE TABLE item_dates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    date_value TEXT NOT NULL,                     -- ISO-8601 (YYYY, YYYY-MM, or YYYY-MM-DD[THH:MM:SS])
    date_year INTEGER,
    date_month INTEGER,
    date_type TEXT NOT NULL,                      -- 'captured' | 'published' | 'created' | 'document_date' | 'trip_start' | 'trip_end'
    source TEXT NOT NULL                          -- 'exif' | 'xmp' | 'document' | 'export' | 'manual'
);
CREATE INDEX idx_item_dates_year_month ON item_dates(date_year, date_month);
CREATE INDEX idx_item_dates_item ON item_dates(item_id);

-- Structured geographic points & resolved places
CREATE TABLE item_locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    latitude REAL,
    longitude REAL,
    country TEXT,
    region TEXT,
    city TEXT,
    place_label TEXT,
    visited_at TEXT,                              -- optional timestamp (essential for Google Timeline multi-point files)
    source TEXT NOT NULL,                         -- 'exif_gps' | 'xmp_gps' | 'quicktime_gps' | 'google_timeline' | 'manual'
    verified INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_item_locations_country_city ON item_locations(country, city);
CREATE INDEX idx_item_locations_item ON item_locations(item_id);

-- Normalized tags, XMP/MWG people labels, keywords & manual annotations
CREATE TABLE item_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag_type TEXT NOT NULL,                       -- 'person' | 'place' | 'keyword' | 'topic' | 'category'
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    source TEXT NOT NULL,                         -- 'xmp_mwg_face' | 'xmp_iptc' | 'exif' | 'export' | 'folder_rule' | 'manual' | 'llm_suggested'
    verified INTEGER NOT NULL DEFAULT 0,
    UNIQUE(item_id, tag_type, normalized_value, source)
);
CREATE INDEX idx_item_tags_type_norm ON item_tags(tag_type, normalized_value);
CREATE INDEX idx_item_tags_item ON item_tags(item_id);

-- Searchable text chunks & timestamped transcript segments
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    locator TEXT NOT NULL,                        -- 'Page 3' | 'Sheet Trips, row 12' | '00:04:10–00:04:45' | 'Metadata'
    text TEXT NOT NULL,
    start_time_sec REAL,                          -- populated for video/audio transcripts
    end_time_sec REAL
);
CREATE INDEX idx_chunks_item ON chunks(item_id);

-- Lexical full-text search (instant on import)
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    text,
    title,
    domain,
    content_type,
    tags_text,
    item_id UNINDEXED,
    chunk_id UNINDEXED,
    tokenize='porter unicode61 remove_diacritics 2'
);

-- Optional semantic vectors (sqlite-vec virtual table, created dynamically for configured dimension)
-- CREATE VIRTUAL TABLE chunk_vectors USING vec0(chunk_id INTEGER PRIMARY KEY, embedding float[384]);

-- Reusable user classification rules
CREATE TABLE classification_rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled INTEGER NOT NULL DEFAULT 1,
    conditions_json TEXT NOT NULL,                -- e.g. {"path_contains": "Kaiser", "ext_in": [".pdf"]}
    actions_json TEXT NOT NULL,                   -- e.g. {"set_domain": "Health", "add_tags": ["medical"]}
    created_at TEXT NOT NULL
);

-- Background jobs (scan, reclassify, embed, export)
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,                       -- 'scan' | 'embed' | 'reclassify' | 'migrate' | 'ai_classify'
    status TEXT NOT NULL,                         -- 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted'
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Multi-turn chat sessions & settings
CREATE TABLE chat_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    provider_id TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE chat_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,                           -- 'user' | 'assistant'
    content TEXT NOT NULL,
    reasoning_content TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

---

## 8. Five Automatic (LLM-Free) Visualizations & Analytics API

All charts read directly from SQLite aggregations (`GET /api/analytics/*`) with optional global filters (`domain`, `content_type`, `year_from`, `year_to`, `country`, `tag`):

1. **Life Timeline & Activity (`GET /api/analytics/timeline`):** Stacked bar/area chart by decade/year/month showing documents, blog posts, emails/chats, transcripts, and dated photo/video counts—clicking any bar filters the Evidence Explorer to that exact period.
2. **Travel & Geographic Map (`GET /api/analytics/map`):** Clustered lat/lon pins + country/city summary table built from photo/video EXIF/XMP GPS, Google Location History exports, and manual place tags, with a year range slider.
3. **Life Domains & Content Breakdown (`GET /api/analytics/domains`):** Donut/treemap + stacked-over-time charts across Life Domains (`Health`, `Finance`, `Websites`, `Work`, etc.), `content_type`, file extensions, word counts, and disk footprint.
4. **Archive Health & Coverage (`GET /api/analytics/health`):** Actionable KPIs and drill-down lists for: duplicate content hashes, `missing`/`offline` moved files, `unsupported` legacy formats, PDFs needing OCR, unclassified/`Misc` items, and items missing valid event dates or GPS.
5. **Top Mentions & Trends Over Time (`GET /api/analytics/mentions`):** Automatic LLM-free frequency rankings and sparkline trends for XMP/annotated people, places, keywords, and recurring document terms across years.

---

## 9. Hybrid Retrieval, Optional Chat & Local MCP Server

### Hybrid Search Engine (`backend/src/lifescribe/search/`)
1. **Structured Pre-Filter:** Applies explicit filters (`domain`, `content_type`, `date_from`/`date_to`, `country`/`city`, `tag`, `privacy_label`).
2. **Lexical Search (FTS5 BM25):** Runs immediately with zero ML dependencies.
3. **Semantic Vector Search (`sqlite-vec`, optional):** When background embeddings exist, runs cosine similarity over `chunk_vectors` and merges with FTS5 via **Reciprocal Rank Fusion (RRF)**, diversifying results (max 3 chunks per item) so one huge document never crowds out other sources.

### Shared Read-Only Tool Surface (Used by Both Built-in Chat & Local MCP)
Four deterministic tools defined once in `backend/src/lifescribe/tools/archive_tools.py`:
1. `search_archive(query, domain?, content_type?, date_from?, date_to?, country?, city?, tag?, limit?)`
2. `filter_timeline_and_places(year_from?, year_to?, country?, city?, domain?, tag?)`
3. `get_archive_stats(group_by, filters?)`
4. `get_item_details(item_id, include_chunks?)`

### LLM Chat & Monthly Subscriptions
* **Built-in Chat (`POST /api/chat/send`, SSE):** Async multi-turn streaming with `reasoning_delta`, bounded tool-calling loop (max 4 steps, auto-fallback to single-pass hybrid RAG for models without tool calling), strict epistemic & prompt-injection guardrails, and verified inline `[S1]` citations linking to exact items/locators.
* **Providers:** Local Ollama / LM Studio (including LAN Ubuntu RTX 4070 Ti Super via allow-listed local/LAN URLs), opt-in cloud OpenAI-compatible APIs & GitHub Models.
* **Monthly AI Subscriptions via Local MCP (`backend/src/lifescribe/mcp_server.py`):** Exposes the exact same 4 read-only tools over local MCP so **Claude Desktop (Claude Pro/Max), ChatGPT/Codex, Gemini CLI, or Antigravity** can query your local archive directly using your existing monthly subscriptions—zero extra API fees and zero ToS violations.

---

## 10. Clean Project Directory Structure

```text
D:\My Data\My Apps\LifeScribe Archive\
├── ARCHITECTURE.md
├── pyproject.toml
├── run.py                           # Cross-platform launcher (opens browser, --no-browser, --port, --mcp)
├── scripts/
│   ├── start.ps1
│   └── start.sh
├── backend/
│   └── src/lifescribe/
│       ├── __init__.py
│       ├── config.py                # Bootstrap pointer, LIFESCRIBE_DATA_DIR, migration logic
│       ├── db/
│       │   ├── connection.py        # SQLite WAL + sqlite-vec loader + migration runner
│       │   ├── migrations/          # 001_initial.sql, ...
│       │   └── repositories/        # sources, items, analytics, rules, chat
│       ├── extractors/
│       │   ├── registry.py          # Extensible format/bundle registry
│       │   ├── text_office.py       # TXT/MD/CSV/JSON/XML/HTML/URL/EML/PDF/DOCX/XLSX/XLS/PPTX
│       │   ├── media_metadata.py    # Photo/video EXIF, XMP, MWG-RS faces, ExifTool, .srt/.vtt transcripts
│       │   ├── vault_exports.py     # Google Timeline JSON, WordPress WXR, Bookmarks HTML, Workflowy
│       │   └── geo.py               # Offline Natural Earth countries + GeoNames cities500
│       ├── classify/
│       │   ├── rules.py             # Folder mapping, signature detection, saved rules engine
│       │   └── ai_suggest.py        # Optional Phase 3 reviewable AI classifier
│       ├── ingest/
│       │   └── scanner.py           # Reference-in-place walker, move/update reconciliation, job queue
│       ├── search/
│       │   ├── hybrid.py            # SQL + FTS5 + sqlite-vec RRF ranker
│       │   └── embedder.py          # Background fastembed (ONNX) / OpenAI-compat embedder
│       ├── tools/
│       │   └── archive_tools.py     # Shared read-only tools for Chat & MCP
│       ├── llm/
│       │   ├── client.py            # Async OpenAI-compat SSE streaming + tool calls + privacy gate
│       │   └── orchestrator.py      # Multi-turn chat + citation validation
│       ├── mcp_server.py            # Local read-only MCP server entrypoint
│       └── api/
│           ├── app.py               # FastAPI app + SPA static serving + security middleware
│           └── routers/             # sources, items, analytics, rules, search, chat, settings, storage
├── tests/
│   ├── fixtures/                    # Synthetic docs, XMP/MWG image, SRT, Google Timeline, WXR, Bookmarks
│   ├── test_extractors.py
│   ├── test_scanner_reconcile.py
│   ├── test_classification.py
│   ├── test_analytics.py
│   ├── test_hybrid_search.py
│   └── test_api_and_mcp.py
└── web/                             # Modular React 19 + TypeScript + Vite SPA
    ├── package.json
    ├── tsconfig.json
    └── src/
        ├── api/                     # Typed client + SSE chat hook + TanStack Query hooks
        ├── pages/
        │   ├── OverviewPage.tsx     # KPIs + quick access to all 5 visualizations
        │   ├── TimelinePage.tsx     # Viz 1: Life Timeline & Activity Charts
        │   ├── MapPage.tsx          # Viz 2: Interactive Travel & Geographic Map
        │   ├── DomainsPage.tsx      # Viz 3 & 5: Life Domains + Top Mentions Trends
        │   ├── HealthPage.tsx       # Viz 4: Archive Health, Duplicates, Triage & Rules
        │   ├── ExplorerPage.tsx     # Hybrid search + faceted filter + item detail drawer
        │   ├── SourcesPage.tsx      # Add/preview folders, folder-to-domain mapper, scan jobs
        │   ├── ChatPage.tsx         # Optional multi-turn streaming chat + citations
        │   └── SettingsPage.tsx     # Storage location/migration, Embeddings, LLM, MCP setup guide
        └── components/
```

---

## 11. Phased Implementation Plan & Acceptance Criteria

### Phase 1 — Core Engine, Storage Config, Classification & Reference-in-Place Indexing
**Deliverables:**
* Project scaffold (`pyproject.toml`, `run.py`, FastAPI backend, React/TS/Vite shell) inside `D:\My Data\My Apps\LifeScribe Archive`.
* Configurable `data_dir` with bootstrap pointer + `LIFESCRIBE_DATA_DIR` + Settings storage switcher & safe WAL-checkpoint migration (default-friendly for `D:\My Data\App Data\LifeScribe Archive`).
* Normalized SQLite schema + migration runner + FTS5 index.
* Reference-in-place scanner with hash/move/update/offline reconciliation and cancellable background job queue.
* Extensible Extractor Registry: documents/Office/EML/HTML, photo/video EXIF + embedded/sidecar XMP + MWG-RS face regions + `exiftool` hook, `.srt`/`.vtt`/`.txt` video transcripts, offline country + city geocoding, plus Vault-informed parsers (Google Timeline JSON, WordPress WXR, Netscape Bookmarks HTML).
* Import-time classification (folder-to-domain mapper + content-type/platform signatures) + post-import bulk triage & saved classification rules.
* Sources & Explorer UI pages to preview folders, map domains, monitor scans, search/filter items, inspect metadata, and add manual annotations.
* **Verification:** Automated pytest suite on synthetic fixtures (moved file relinking, in-place update preserving manual annotations, MWG-RS face parsing, `.srt` timestamps, Google Timeline & WXR parsing, storage migration, SQL + FTS5 filtering) + live smoke test on a small sample folder (read-only, never mutating `D:\My Data\Vault`).

### Phase 2 — Five Automatic (LLM-Free) Visualizations & Insights
**Deliverables:**
* SQLite analytics endpoints (`/api/analytics/{timeline,map,domains,health,mentions}`) with cross-filtering.
* All 5 interactive dashboard pages (Overview, Timeline, Travel Map, Domains & Mentions, Archive Health & Triage) with click-to-drill-down into the Explorer.
* Duplicate detector, missing/moved file manager, and bulk `Misc`/unclassified triage workflow.
* **Verification:** Automated analytics accuracy tests against seeded multi-decade fixtures + browser verification at desktop and narrow viewports.

### Phase 3 — Background Semantic Vectors, Optional Tool-Calling Chat & Local MCP Server
**Deliverables:**
* Non-blocking background `sqlite-vec` embedder supporting both local ONNX (`fastembed`) and OpenAI-compatible `/v1/embeddings` (Ollama/LAN GPU), plus RRF hybrid search.
* Async SSE streaming multi-turn chat (`reasoning_delta` + structured tool-calling loop + graceful fallback to single-pass RAG + verified `[S1]` citations + epistemic/anti-injection prompt).
* Optional AI classification suggestion queue for `Misc`/unclassified items.
* Local read-only MCP server (`python run.py --mcp`) + Settings instructions for connecting Claude Desktop, ChatGPT/Codex, and Gemini CLI via existing monthly subscriptions.
* **Verification:** Mocked-LLM tool-calling + citation verification tests, hybrid RRF recall tests, MCP tool contract tests, and privacy-boundary checks (zero outbound network calls unless cloud explicitly opted in).

### Phase 4 — Future Packaging & v2 Extensions (Post-v1)
* Optional local `faster-whisper` audio/video transcription worker.
* `Dockerfile` + `docker-compose.yml` + LAN auth for headless Ubuntu home server.
* Thin Tauri desktop wrapper for standalone Windows/macOS sharing.
* LifeScribe (`lifescribe.us`) import/publish parsers, additional social export parsers (Facebook/Twitter/Outlook PST), and optional one-way Obsidian Markdown export.
