# LifeScribe Archive — Backlog

Future capabilities deferred for later implementation.

---

## 1. LifeScribe Biography Desktop App Integration (`D:\My Data\My Apps\LifeScribe Biography`)

**Status:** Backlog (removed speculative `lifescribe.us` web-export parser)  
**Context:** The user has migrated from the `lifescribe.us` website to the standalone local **LifeScribe Biography** Tauri 2 desktop app (`D:\My Data\My Apps\LifeScribe Biography`).

### Technical Notes (Observed in `LifeScribe Biography`)
- **Storage:** Local SQLite database (`src-tauri/migrations/0001_initial_schema.sql`) plus a user-chosen data folder containing copied images/backups.
- **Content Format:** Rich-text stories stored as **Tiptap 2 JSON**, alongside structured tables for:
  - Stories (draft & published, links between stories)
  - Timeline milestones (day-to-year precision)
  - Gallery albums & captioned photos/videos
  - Family tree (people & relationships)
  - Career history (jobs & education)
  - Maps & places
  - Shared categories & tags

### Planned Capabilities (When Revisited)
1. **Read-Only SQLite Importer (`LifeScribeBiographyExtractor`):** Point **Sources & Scans** at a LifeScribe Biography SQLite database (read-only) to index stories (flattening Tiptap 2 JSON to clean searchable text), timeline milestones, career entries, family tree people, and places directly into LifeScribe Archive.
2. **Optional Archive → Biography Bridge / Export:** Export curated archive items (stories, dated milestones, geotagged places, and photo albums) into a format LifeScribe Biography can import cleanly.

---

## 2. Tier 2 Legacy Archive Conversions (`D:\My Data\Archive`)

**Status:** Backlog (one-time external conversion or unpacking tasks — not suited for fragile native parsers)  
**Context:** Identified during the `D:\My Data\Archive` file-type audit. Converting or unpacking these files once into standard formats lets LifeScribe index all of their content cleanly with existing native extractors.

- **`.doc` (15 files) & `.ppt` (1 file)** — *Genealogy (`Arbol genealógico.doc`, `Organigrama Flia Spika.ppt`), `Misc\WORD`, `Work`*: Batch-convert to `.docx`/`.pptx` (or `.pdf`) using LibreOffice headless (`soffice --headless --convert-to docx` / `--convert-to pptx`) or Microsoft Office.
- **`.zip` (35 files — prioritize `Social Media\Google Plus\Google_Plus_Backup.zip` & 4× `Bookmarks\*\favorites.zip`)**: Unzip personal/social archives into subfolders so LifeScribe indexes their HTML/JSON/photos natively. *(Optional future feature: read-only ZIP container extraction.)*
- **`.snag` (65 files)** — *`Work\Virto Commerce`*: Batch-convert to `.png` using TechSmith Snagit Editor (**File → Batch Conversion Wizard**) so LifeScribe generates thumbnails and can run local Image OCR.
- **`.mdb` (2 files)** — *`Misc\ACCESS\FRIENDS.MDB`, `MUSIC.MDB`*: Export tables to `.csv` using Microsoft Access, LibreOffice Base, or `mdbtools` (`mdb-export`).
- **`.qdf` + Quicken 96–2000 companion sets (226 files: `.qdf`, `.qdt`, `.qdi`, `.qmt`, `.qnx`, `.qst`, `.qel`, `.qsd`, `.qid`, `.abd`, `.set`, `.qtx`, `.qdb`, `.qmd`, `.dir`)** — *`Finance\Quicken 3_30_00`, `Work\Alternative Computing Backup\QUICKEN`*: Open in Quicken (or legacy Windows VM) and export to `.qif` or `.csv` (LifeScribe now parses `.qif` natively).
- **`.qxd` (4 files)** — *`Misc\Quark` (1993 layouts)*: Convert to `.pdf` via QuarkXPress or Markzware QXPMarkz if needed.
- **ICQ 2002 binary database (`Messenger\ICQ 11-25-02\2063396.dat` / `.idx` / `.msg`)**: Export message history to `.txt` or `.html` via Miranda NG / `icq2000db` conversion tools.
- **`.eps` (1 file)** — *`Work\Virto Commerce\Caplugs\Mockups\CaplugsSherconLogoLockup.eps`*: Optionally convert to `.png`/`.pdf` via Inkscape/Ghostscript (low priority logo file).

---

## 3. Optional Future Enhancements
- Standalone Tauri 2 desktop packaging (`.exe` / `.dmg`)
- Browser-downloadable `.zip` archive export bundle (Markdown + optional originals + manifest)
- `.epub` ebook extraction & optional `docling` complex PDF layout engine
- Drag-and-drop file upload zone & `Start LifeScribe.cmd` 1-click Windows launcher
- Per-job expandable file-level failure/skip log viewer
