# LifeScribe Archive

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![SQLite](https://img.shields.io/badge/SQLite-FTS5%20%2B%20vec-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](#license)

A local-first, single-person personal data archive and analytics platform. Indexes heterogeneous personal files, documents, service exports, and photo/video metadata + transcripts into a single structured SQLite repository — providing **automatic LLM-free visualizations, statistics, and hybrid search**, plus **optional AI chat and local MCP access** — without copying your original files or sending your data to the cloud.

- 🔒 **Local-first & reference-in-place** — original files stay untouched where they live; your data stays on your machine
- 📊 **Zero-AI core** — search, filtering, classification, and all analytical dashboards work 100% locally with no LLM configured
- 🧠 **Optional AI & local MCP** — connect local models (Ollama/LM Studio), cloud APIs, or existing subscriptions via `python run.py --mcp`
- 🐳 **Single codebase, portable runtime** — run locally with `uv` + Python/React or self-host on your LAN with Docker

**Platform:** Windows, macOS, Linux (local web app & Docker)  
**Status:** Active development

[<img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" width="150">](https://www.buymeacoffee.com/krynsky)

---

## Table of Contents

- [What It Does](#-what-it-does)
- [Privacy & Trust Model](#-privacy--trust-model)
- [Tech Stack](#-tech-stack)
- [Architecture](#-architecture)
- [Getting Started](#-getting-started)
- [Development](#-development)
- [Documentation](#-documentation)
- [Contributors](#-contributors)
- [License](#-license)

---

## 🧭 What It Does

LifeScribe Archive indexes your personal folders and exports into a unified, searchable workspace:

| View | What it gives you |
|---|---|
| **Overview** | High-level archive metrics, domain breakdown, growth over time, and indexing status |
| **Sources** | Register folders in-place, configure folder-to-domain mappings, and monitor live file changes |
| **Explorer** | Filter and inspect indexed items, extracted text/chunks, metadata, thumbnails, and provenance |
| **Timeline** | Chronological view across years and months using capture/event dates (distinct from file `mtime`) |
| **Map** | Interactive travel & presence map powered by EXIF GPS and Google Location History exports |
| **Domains** | Browse life domains (`Health`, `Finance`, `Work`, `Genealogy`, `Social Media`, etc.) |
| **Rules & Triage** | Deterministic auto-classification rules, bulk manual triage, and optional AI suggestion review queue |
| **Health** | Inventory coverage, missing/offline drives, unsupported legacy binaries, and OCR/enrichment status |
| **Chat** | Grounded RAG chat over your archive with citations, or local MCP integration for external AI clients |
| **Settings** | Storage location (`data_dir`) migration, AI provider configuration, MCP setup, and Obsidian export |

---

## 🔐 Privacy & Trust Model

- **Local-only by default** — binds to `127.0.0.1:8749`; no telemetry, no cloud sync required
- **Reference-in-place indexing** — multi-GB folders and photo/video libraries are never duplicated (optional copy-on-import applies only to browser drag-and-drop uploads)
- **Epistemic provenance** — distinguishes capture/event dates from filesystem `mtime`, camera GPS from confirmed presence, and `manual` annotations from `folder_rule`, `signature`, `custom_rule`, or `llm_suggested` tags
- **Non-destructive reconciliation** — moved or renamed files re-link via content fingerprint without losing manual tags; unplugged drives are marked `offline`/`missing` instead of deleting history
- **LAN guardrails** — binding to a non-loopback host (`0.0.0.0`) requires `LIFESCRIBE_LAN_TOKEN` (minimum 12 characters)

---

## 🧰 Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12+, FastAPI, Uvicorn, Pydantic v2, `httpx`, `uv` |
| Database & Search | SQLite 3 (WAL mode + FTS5 + `sqlite-vec`), optional `fastembed` local ONNX embeddings |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Recharts, Leaflet |
| Extraction & Geo | `pypdf`, `python-docx`, `openpyxl`, `xlrd`, `python-pptx`, `Pillow`, `defusedxml`, `libpff-python`, `extract-msg`, `geonamescache`, optional `exiftool` / `pytesseract` / `faster-whisper` |
| AI & MCP | OpenAI-compatible SSE streaming, official Python `mcp` SDK |
| Testing & Lint | `pytest`, `ruff` |

---

## 🏗️ Architecture

### Configurable Storage (`data_dir`)
All generated app state lives in a single user-chosen directory (`archive.sqlite3`, `thumbnails/`, `uploads/`, `models/`, `exports/`, `logs/`), resolved via:
1. `LIFESCRIBE_DATA_DIR` environment variable
2. OS-specific `bootstrap.json` pointer file
3. First-run setup screen (supports safe switching or full checksum-verified migration in **Settings → Storage**)

### Extensible Extractor Registry
Self-contained extractors under `backend/src/lifescribe/extractors/` handle:
- **Text & Office:** `.txt`, `.md`, `.csv`, `.tsv`, `.json`, `.xml`, `.html`, `.url`, `.pdf`, `.docx`, `.xlsx`, `.xls`, `.pptx`, `.eml`, `.msg`, Outlook `.pst`
- **Media Metadata & Transcripts:** Photo EXIF/GPS/XMP/MWG-RS face tags and video metadata (via optional `exiftool`), plus adjacent `.srt`/`.vtt`/`.txt` transcript sidecars as timestamped chunks
- **Service Exports:** Google Location History / Timeline JSON, WordPress WXR XML, Netscape/Firefox/Delicious bookmarks HTML, and social/chat/vault exports
- **Offline Geocoding:** Pure-Python country polygons (`countries.geojson`) and offline city/region resolution (`geonamescache`)

### Two-Layer Classification
1. **Deterministic at import:** Folder-to-domain mappings, content-type signatures, and platform detection
2. **Post-import triage:** Saved auto-classification rules, bulk manual triage (locked against overwrite), and an opt-in AI suggestion review queue

### Local MCP Server
Run `uv run python run.py --mcp` to expose read-only archive query tools over stdio to MCP-compatible clients such as Gemini CLI, Codex, or Antigravity.

---

## 🚀 Getting Started

### Quick Start (Local)

**Windows (PowerShell):**
```powershell
.\scripts\start.ps1
```

**macOS / Linux:**
```bash
./scripts/start.sh
```

The startup script installs Python dependencies with `uv`, builds the React frontend if needed, and launches the server at `http://127.0.0.1:8749`.

### Docker (Self-Hosted / LAN)

1. Set a strong `LIFESCRIBE_LAN_TOKEN` (at least 12 characters) and optionally uncomment read-only vault volume mounts in [docker-compose.yml](docker-compose.yml).
2. Start the container:
   ```bash
   docker compose up -d
   ```
3. Open `http://<host>:8749` and enter your LAN token when prompted.

---

## 💻 Development

### Prerequisites
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+

### Commands

```powershell
# Install backend dependencies (including dev tools)
uv sync --group dev

# Install and build frontend
cd web
npm install
npm run build
cd ..

# Run backend tests and linter
uv run pytest
uv run ruff check .

# Run frontend in dev mode (Vite hot reload)
cd web
npm run dev

# Run backend server (without auto-opening browser)
uv run python run.py --no-browser
```

### Project Structure

```text
LifeScribe Archive/
├── backend/src/lifescribe/
│   ├── api/            # FastAPI app, runtime, and REST routers
│   ├── classify/       # Deterministic rules and AI suggestion queue
│   ├── db/             # SQLite connection, migrations, and repositories
│   ├── enrich/         # Background enrichment worker
│   ├── export/         # One-way Obsidian Markdown exporter
│   ├── extractors/     # Format extractors, PST/social/vault parsers, offline geo
│   ├── ingest/         # Reference-in-place scanner and watchdog file monitor
│   ├── llm/            # OpenAI-compatible client, RAG orchestrator, privacy guards
│   ├── search/         # Hybrid FTS5 + vector search and embeddings
│   ├── tools/          # Shared read-only archive tools (used by chat & MCP)
│   └── mcp_server.py   # Local stdio MCP server
├── web/                # React 19 + TypeScript + Vite SPA
├── tests/              # pytest suite
├── scripts/            # Cross-platform startup scripts
├── run.py              # CLI & server entrypoint
├── Dockerfile
└── docker-compose.yml
```

---

## 📚 Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — system architecture, schema, and design principles
- [BACKLOG.md](BACKLOG.md) — planned features and deferred v2 items

---

## 👥 Contributors

- **krynsky** — Creator & maintainer
- **Gemini** — AI development contributor

---

## 📄 License

MIT
