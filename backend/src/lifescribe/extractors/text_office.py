"""Core text, Office, HTML, URL, and EML extractors (with ZIP-bomb and encoding guards)."""

from __future__ import annotations

import configparser
import csv
import io
import json
import mimetypes
import re
import zipfile
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from charset_normalizer import from_bytes
from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedTag,
    ExtractionResult,
)

MAX_TEXT_CHARS = 2_000_000
MAX_INPUT_BYTES = 32_000_000
MAX_ZIP_EXPANSION = 100_000_000
CHUNK_TARGET_CHARS = 1500
csv.field_size_limit(MAX_INPUT_BYTES)

TEXT_OFFICE_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".json",
    ".xml",
    ".xmp",
    ".html",
    ".htm",
    ".url",
    ".gdoc",
    ".gsheet",
    ".gslides",
    ".eml",
    ".pdf",
    ".docx",
    ".xlsx",
    ".xlsm",
    ".xlam",
    ".xls",
    ".pptx",
    ".ged",
    ".log",
    ".prt",
    ".sql",
    ".bas",
}

_HTML_SNIFF_RE = re.compile(rb"^\s*(?:\xef\xbb\xbf)?(?:<!doctype\s+html|<html\b)", re.IGNORECASE)


def _sniff_is_html(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return bool(_HTML_SNIFF_RE.match(f.read(512)))
    except OSError:
        return False

_PDF_DATE_RE = re.compile(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?")


def decode_bytes(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        match = from_bytes(data).best()
        return str(match) if match else data.decode("utf-8", errors="replace")


def sanitize_html_to_text(html_text: str) -> tuple[str, str | None]:
    """Strip scripts, styles, hidden elements; return (visible_text, html_title)."""
    soup = BeautifulSoup(html_text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else None
    for node in soup(["script", "style", "noscript", "template", "head"]):
        node.decompose()
    for node in soup.select('[hidden], [aria-hidden="true"]'):
        node.decompose()
    for node in soup.find_all(style=True):
        if node.attrs and re.search(r"(display\s*:\s*none|visibility\s*:\s*hidden)", str(node["style"]), re.IGNORECASE):
            node.decompose()
    return soup.get_text("\n", strip=True), title or None


def safe_json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")[:10000]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): safe_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe_json_value(v) for v in value]
    try:
        return float(value)
    except (ValueError, TypeError, ZeroDivisionError):
        return str(value)


def check_zip_bomb(path: Path) -> None:
    with zipfile.ZipFile(path) as package:
        entries = package.infolist()
        if len(entries) > 20000 or sum(i.file_size for i in entries) > MAX_ZIP_EXPANSION:
            raise ValueError("Office ZIP expansion exceeds the 100 MB safety limit.")


def read_bounded_bytes(path: Path, limit: int = MAX_INPUT_BYTES) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Input file exceeds the {limit // 1_000_000} MB text extraction limit.")
    return data


def _parse_pdf_date(raw: Any) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    m = _PDF_DATE_RE.search(s)
    if not m:
        return None
    y, mo, d, hh, mm, ss = m.groups()
    if not mo:
        return y
    if not d:
        return f"{y}-{mo}"
    if hh and mm:
        return f"{y}-{mo}-{d}T{hh}:{mm}:{ss or '00'}"
    return f"{y}-{mo}-{d}"


def _chunk_lines(lines: list[str], prefix: str = "Lines") -> tuple[list[ExtractedChunk], bool]:
    chunks: list[ExtractedChunk] = []
    buf: list[str] = []
    start_line = 1
    buf_chars = 0
    total_chars = 0
    truncated = False

    for idx, line in enumerate(lines, 1):
        clean = line.replace("\x00", "").rstrip()
        if not clean:
            continue
        if total_chars + len(clean) > MAX_TEXT_CHARS:
            truncated = True
            break
        if not buf:
            start_line = idx
        buf.append(clean)
        buf_chars += len(clean) + 1
        total_chars += len(clean) + 1
        if buf_chars >= CHUNK_TARGET_CHARS:
            locator = f"{prefix} {start_line}" if start_line == idx else f"{prefix} {start_line}–{idx}"
            chunks.append(ExtractedChunk(locator=locator, text="\n".join(buf)))
            buf = []
            buf_chars = 0

    if buf:
        end_line = start_line + len(buf) - 1
        locator = f"{prefix} {start_line}" if start_line == end_line else f"{prefix} {start_line}–{end_line}"
        chunks.append(ExtractedChunk(locator=locator, text="\n".join(buf)))
    return chunks, truncated


class TextOfficeExtractor(BaseExtractor):
    name = "text_office"
    priority = 80

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() in TEXT_OFFICE_EXTENSIONS:
            return True
        # Catch extensionless or misnamed HTML exports (e.g. Posterous posts with periods in titles)
        if sniff_bytes and _HTML_SNIFF_RE.match(sniff_bytes[:512]):
            return True
        return False

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        ext = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or ""
        notices: list[str] = []
        metadata: dict[str, Any] = {"file_type": ext}
        chunks: list[ExtractedChunk] = []
        dates: list[ExtractedDate] = []
        tags: list[ExtractedTag] = []
        title: str | None = None
        content_type = self._default_content_type(ext)
        source_platform = "local_file"
        truncated = False
        used_chars = 0

        def add_chunk(locator: str, text: str) -> None:
            nonlocal used_chars, truncated
            clean = str(text or "").replace("\x00", "").strip()
            if not clean:
                return
            remaining = MAX_TEXT_CHARS - used_chars
            if remaining <= 0:
                truncated = True
                return
            if len(clean) > remaining:
                clean = clean[:remaining]
                truncated = True
            chunks.append(ExtractedChunk(locator=locator, text=clean))
            used_chars += len(clean)

        if ext in {".docx", ".xlsx", ".xlsm", ".xlam", ".pptx"}:
            check_zip_bomb(path)

        if ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(path)
            metadata["pages"] = len(reader.pages)
            pdf_meta = safe_json_value(dict(reader.metadata or {}))
            metadata["pdf"] = pdf_meta
            if pdf_meta.get("/Title") and str(pdf_meta["/Title"]).strip():
                title = str(pdf_meta["/Title"]).strip()
            created_iso = _parse_pdf_date(pdf_meta.get("/CreationDate"))
            if created_iso:
                dates.append(ExtractedDate(date_value=created_iso, date_type="created", source="document"))
            empty_pages = 0
            for num, page in enumerate(reader.pages, 1):
                text = page.extract_text() or ""
                if not text.strip():
                    empty_pages += 1
                else:
                    add_chunk(f"Page {num}", text)
                if truncated:
                    break
            metadata["empty_pages"] = empty_pages
            if empty_pages:
                metadata["needs_ocr"] = True
                notices.append(f"{empty_pages} page(s) had no embedded text; PDF OCR is needed")

        elif ext == ".docx":
            from docx import Document

            doc = Document(path)
            core = doc.core_properties
            if core.title and core.title.strip():
                title = core.title.strip()
            if core.created:
                dates.append(
                    ExtractedDate(date_value=core.created.replace(microsecond=0).isoformat(), date_type="created", source="document")
                )
            if core.author:
                metadata["author"] = core.author
            para_lines = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
            para_chunks, trunc = _chunk_lines(para_lines, prefix="Paragraphs")
            chunks.extend(para_chunks)
            used_chars += sum(len(c.text) for c in para_chunks)
            truncated = truncated or trunc
            for t_idx, table in enumerate(doc.tables, 1):
                rows_text = [
                    " | ".join(cell.text.strip() for cell in row.cells)
                    for row in table.rows
                    if any(cell.text.strip() for cell in row.cells)
                ]
                if rows_text:
                    add_chunk(f"Table {t_idx}", "\n".join(rows_text))

        elif ext in {".xlsx", ".xlsm", ".xlam"}:
            from openpyxl import load_workbook

            wb = load_workbook(path, read_only=True, data_only=False)
            try:
                if wb.properties and wb.properties.created:
                    dates.append(
                        ExtractedDate(
                            date_value=wb.properties.created.replace(microsecond=0).isoformat(),
                            date_type="created",
                            source="document",
                        )
                    )
                metadata["sheets"] = list(wb.sheetnames)
                for sheet in wb:
                    row_lines: list[str] = []
                    start_row = 1
                    for r_idx, row in enumerate(sheet.iter_rows(values_only=True), 1):
                        if not any(x is not None for x in row):
                            continue
                        if not row_lines:
                            start_row = r_idx
                        row_lines.append(" | ".join("" if x is None else str(x) for x in row))
                        if sum(len(x) for x in row_lines) >= CHUNK_TARGET_CHARS:
                            add_chunk(f"Sheet {sheet.title}, rows {start_row}–{r_idx}", "\n".join(row_lines))
                            row_lines = []
                        if truncated:
                            break
                    if row_lines and not truncated:
                        add_chunk(f"Sheet {sheet.title}, rows {start_row}+", "\n".join(row_lines))
            finally:
                wb.close()

        elif ext == ".xls":
            import xlrd

            book = xlrd.open_workbook(path, on_demand=True)
            try:
                metadata["sheets"] = list(book.sheet_names())
                for sheet in book.sheets():
                    row_lines = []
                    start_row = 1
                    for r_idx in range(sheet.nrows):
                        values = []
                        for cell in sheet.row(r_idx):
                            val = cell.value
                            if cell.ctype == xlrd.XL_CELL_DATE:
                                val = xlrd.xldate_as_datetime(val, book.datemode).isoformat()
                            values.append(str(val))
                        if not any(v.strip() for v in values):
                            continue
                        if not row_lines:
                            start_row = r_idx + 1
                        row_lines.append(" | ".join(values))
                        if sum(len(x) for x in row_lines) >= CHUNK_TARGET_CHARS:
                            add_chunk(f"Sheet {sheet.name}, rows {start_row}–{r_idx + 1}", "\n".join(row_lines))
                            row_lines = []
                        if truncated:
                            break
                    if row_lines and not truncated:
                        add_chunk(f"Sheet {sheet.name}, rows {start_row}+", "\n".join(row_lines))
            finally:
                book.release_resources()

        elif ext == ".pptx":
            from pptx import Presentation

            prs = Presentation(path)
            if prs.core_properties and prs.core_properties.created:
                dates.append(
                    ExtractedDate(
                        date_value=prs.core_properties.created.replace(microsecond=0).isoformat(),
                        date_type="created",
                        source="document",
                    )
                )
            metadata["slides"] = len(prs.slides)

            def _shapes_text(shapes: Any) -> list[str]:
                out: list[str] = []
                for shape in shapes:
                    if shape.has_text_frame and shape.text.strip():
                        out.append(shape.text.strip())
                    if shape.has_table:
                        for row in shape.table.rows:
                            out.append(" | ".join(c.text.strip() for c in row.cells))
                    if hasattr(shape, "shapes"):
                        out.extend(_shapes_text(shape.shapes))
                return out

            for s_idx, slide in enumerate(prs.slides, 1):
                body = "\n".join(_shapes_text(slide.shapes))
                if body:
                    add_chunk(f"Slide {s_idx}", body)
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    notes = slide.notes_slide.notes_text_frame.text.strip()
                    if notes:
                        add_chunk(f"Slide {s_idx} notes", notes)

        elif ext == ".eml":
            raw_eml = read_bounded_bytes(path).replace(b"\r\r\n", b"\r\n")
            msg = BytesParser(policy=policy.default).parsebytes(raw_eml)
            email_headers = {
                k: str(msg[k]) for k in ("Subject", "From", "To", "Cc", "Date", "Message-ID") if msg[k]
            }
            metadata["email"] = email_headers
            if email_headers.get("Subject"):
                title = email_headers["Subject"].strip()
            if email_headers.get("Date"):
                try:
                    dt = parsedate_to_datetime(email_headers["Date"])
                    dates.append(ExtractedDate(date_value=dt.replace(microsecond=0).isoformat(), date_type="published", source="document"))
                except (TypeError, ValueError):
                    pass
            header_summary = "\n".join(f"{k}: {v}" for k, v in email_headers.items())
            if header_summary:
                add_chunk("Email headers", header_summary)
            part_num = 0
            for part in msg.walk():
                if part.get_content_disposition() == "attachment":
                    notices.append("Email attachments were not extracted")
                    continue
                ctype = part.get_content_type()
                if ctype in {"text/plain", "text/html"}:
                    part_num += 1
                    raw_content = part.get_content()
                    body_text = sanitize_html_to_text(raw_content)[0] if ctype == "text/html" else str(raw_content)
                    add_chunk(f"Email body part {part_num}", body_text)

        elif ext == ".url":
            raw = decode_bytes(read_bounded_bytes(path))
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read_string(raw)
                target_url = cp.get("InternetShortcut", "URL", fallback="").strip()
            except configparser.Error:
                m = re.search(r"(?im)^URL\s*=\s*(.+)$", raw)
                target_url = m.group(1).strip() if m else ""
            if target_url:
                metadata["url"] = target_url
                add_chunk("Shortcut", f"{path.stem}\n{target_url}")
            else:
                add_chunk("Shortcut", raw)

        elif ext in {".gdoc", ".gsheet", ".gslides"}:
            raw = decode_bytes(read_bounded_bytes(path))
            try:
                gmeta = json.loads(raw)
                target_url = str(gmeta.get("url") or "").strip()
                doc_id = str(gmeta.get("doc_id") or "").strip()
                email = str(gmeta.get("email") or "").strip()
                metadata.update({k: v for k, v in {"url": target_url, "doc_id": doc_id, "email": email}.items() if v})
                lines = [path.stem]
                if target_url:
                    lines.append(f"URL: {target_url}")
                if email:
                    lines.append(f"Account: {email}")
                add_chunk("Google Drive Shortcut", "\n".join(lines))
            except ValueError:
                add_chunk("Google Drive Shortcut", raw)

        elif ext in {".html", ".htm"} or (ext not in TEXT_OFFICE_EXTENSIONS and _sniff_is_html(path)):
            raw = decode_bytes(read_bounded_bytes(path))
            content_type = "web_archive"
            visible, html_title = sanitize_html_to_text(raw)
            if html_title:
                title = html_title
            html_chunks, trunc = _chunk_lines(visible.splitlines(), prefix="HTML lines")
            chunks.extend(html_chunks)
            truncated = truncated or trunc

        elif ext in {".xml", ".xmp"}:
            raw = decode_bytes(read_bounded_bytes(path))
            try:
                root = SafeET.fromstring(raw.encode("utf-8"))
                lines = []
                for node in root.iter():
                    tag_name = node.tag.rsplit("}", 1)[-1]
                    attrs = " ".join(f"{k.rsplit('}', 1)[-1]}={v}" for k, v in node.attrib.items())
                    text_part = (node.text or "").strip()
                    combined = " ".join(filter(None, [tag_name, text_part, attrs]))
                    if combined:
                        lines.append(combined)
                xml_chunks, trunc = _chunk_lines(lines, prefix="XML elements")
                chunks.extend(xml_chunks)
                truncated = truncated or trunc
            except (DefusedXmlException, SafeET.ParseError) as exc:
                notices.append(f"XML parse warning ({type(exc).__name__}); indexed as plain text")
                txt_chunks, trunc = _chunk_lines(raw.splitlines(), prefix="Lines")
                chunks.extend(txt_chunks)
                truncated = truncated or trunc

        elif ext in {".csv", ".tsv"}:
            raw = decode_bytes(read_bounded_bytes(path))
            delim = "\t" if ext == ".tsv" else ","
            rows = [" | ".join(r) for r in csv.reader(io.StringIO(raw), delimiter=delim) if any(c.strip() for c in r)]
            csv_chunks, trunc = _chunk_lines(rows, prefix="Rows")
            chunks.extend(csv_chunks)
            truncated = truncated or trunc

        else:
            raw = decode_bytes(read_bounded_bytes(path))
            txt_chunks, trunc = _chunk_lines(raw.splitlines(), prefix="Lines")
            chunks.extend(txt_chunks)
            truncated = truncated or trunc

        if truncated:
            notices.append(f"Extracted text truncated at {MAX_TEXT_CHARS:,} characters")

        primary_date = dates[0].date_value if dates else None
        primary_date_type = dates[0].date_type if dates else None
        status = "metadata_only" if not chunks else ("partial" if notices else "ready")

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status=status,
            title=title,
            mime_type=mime,
            content_type=content_type,
            source_platform=source_platform,
            primary_date=primary_date,
            primary_date_type=primary_date_type,
            warning="; ".join(dict.fromkeys(notices)),
            metadata=metadata,
            chunks=chunks,
            dates=dates,
            tags=tags,
        )

    @staticmethod
    def _default_content_type(ext: str) -> str:
        if ext in {".xlsx", ".xlsm", ".xlam", ".xls", ".csv", ".tsv"}:
            return "spreadsheet"
        if ext == ".pptx":
            return "presentation"
        if ext == ".eml":
            return "email"
        if ext in {".url", ".gdoc", ".gsheet", ".gslides"}:
            return "bookmark"
        if ext in {".html", ".htm"}:
            return "web_archive"
        if ext in {".md", ".markdown"}:
            return "note"
        if ext == ".ged":
            return "genealogy"
        return "document"
