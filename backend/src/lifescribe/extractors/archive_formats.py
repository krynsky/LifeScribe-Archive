"""Tier 1 structured extractors: Trillian chat logs, QIF finances, vCard contacts, Visio VSDX, Balsamiq BMPR, and Outlook MSG."""

from __future__ import annotations

import json
import re
import sqlite3
import zipfile
from datetime import datetime
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from defusedxml import ElementTree as SafeET

from lifescribe.extractors.text_office import (
    _chunk_lines,
    check_zip_bomb,
    decode_bytes,
    read_bounded_bytes,
    sanitize_html_to_text,
)
from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedTag,
    ExtractionResult,
)

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
SQLITE_MAGIC = b"SQLite format 3\x00"

_TRILLIAN_SESSION_RE = re.compile(
    r"^Session\s+Start\s+\(([^:)]+):([^)]+)\):\s*(.+)$",
    re.IGNORECASE,
)
_QIF_DATE_RE = re.compile(r"^(\d{1,2})/(\s*\d{1,2})[/'](\s*\d{2,4})$")


def _parse_trillian_date(raw: str) -> str | None:
    s = raw.strip()
    for fmt in ("%a %b %d %H:%M:%S %Y", "%a %b %d %Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            if 1990 <= dt.year <= 2100:
                return dt.isoformat()
        except ValueError:
            continue
    return None


def _parse_qif_date(raw: str) -> str | None:
    s = raw.strip()
    m = _QIF_DATE_RE.match(s)
    if not m:
        return None
    mo = int(m.group(1))
    day = int(m.group(2).strip())
    yr = int(m.group(3).strip())
    if yr < 100:
        yr += 1900 if yr >= 70 else 2000
    if 1970 <= yr <= 2100 and 1 <= mo <= 12 and 1 <= day <= 31:
        return f"{yr:04d}-{mo:02d}-{day:02d}"
    return None


class TrillianLogExtractor(BaseExtractor):
    """Parses Trillian AIM/ICQ/MSN/Yahoo plain-text chat logs with session timestamps and participants."""

    name = "trillian_log"
    priority = 24

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() != ".log":
            return False
        head = decode_bytes(sniff_bytes)
        if "Session Start (" in head:
            return True
        low_parts = {p.lower() for p in path.parts[:-1]}
        return "trillian" in low_parts and "logs" in low_parts

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path))
        lines = raw.splitlines()
        participants: list[str] = []
        session_dates: list[str] = []
        session_count = 0

        for ln in lines:
            m = _TRILLIAN_SESSION_RE.match(ln.strip())
            if m:
                session_count += 1
                u1, u2, dt_raw = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
                if u1 and u1 not in participants:
                    participants.append(u1)
                if u2 and u2 not in participants:
                    participants.append(u2)
                iso = _parse_trillian_date(dt_raw)
                if iso:
                    session_dates.append(iso)

        chunks, truncated = _chunk_lines(lines, prefix="Chat lines")
        unique_dates = sorted(set(session_dates))
        dates = [ExtractedDate(date_value=d, date_type="created", source="export") for d in unique_dates[:500]]
        tags = [
            ExtractedTag(tag_type="person", value=p, source="export", verified=False)
            for p in participants[:20]
            if len(p) <= 100
        ]
        # Infer network (AIM, ICQ, MSN, YAHOO) from parent folder name if available
        network = path.parent.name if path.parent.name.upper() in {"AIM", "ICQ", "MSN", "YAHOO", "IRC", "JABBER"} else ""
        if network:
            tags.append(ExtractedTag(tag_type="category", value=network, source="export", verified=False))

        buddy = path.stem
        title = f"Trillian Chat ({network}) — {buddy}" if network else f"Trillian Chat — {buddy}"
        warning = "Extracted text truncated at safety limit" if truncated else ""

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="partial" if warning else "ready",
            title=title,
            mime_type="text/plain",
            content_type="chat_log",
            source_platform="trillian",
            suggested_domain="Communication",
            primary_date=unique_dates[0] if unique_dates else None,
            primary_date_type="created" if unique_dates else None,
            warning=warning,
            metadata={
                "file_type": ".log",
                "network": network or None,
                "buddy": buddy,
                "participants": participants,
                "session_count": session_count,
                "date_range": [unique_dates[0], unique_dates[-1]] if unique_dates else [],
            },
            chunks=chunks,
            dates=dates,
            tags=tags,
        )


class QifFinanceExtractor(BaseExtractor):
    """Parses Quicken Interchange Format (.qif) financial ledgers, categories, and memorized transactions."""

    name = "qif_finance"
    priority = 25

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() == ".qif"

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path))
        lines = raw.splitlines()
        current_type = "Unknown"
        section_types: list[str] = []
        record: dict[str, str] = {}
        formatted_rows: list[str] = []
        dates_found: list[str] = []
        record_count = 0

        def _flush_record() -> None:
            nonlocal record, record_count
            if not record:
                return
            record_count += 1
            parts = [f"[{current_type}]"]
            if "D" in record:
                iso = _parse_qif_date(record["D"])
                if iso:
                    dates_found.append(iso)
                    parts.append(iso)
                else:
                    parts.append(record["D"])
            if "N" in record:
                parts.append(record["N"])
            if "P" in record:
                parts.append(record["P"])
            if "T" in record:
                parts.append(f"Amount: {record['T']}")
            if "L" in record:
                parts.append(f"Category: {record['L']}")
            if "M" in record:
                parts.append(f"Memo: {record['M']}")
            formatted_rows.append(" | ".join(parts))
            record = {}

        for ln in lines:
            stripped = ln.strip()
            if not stripped:
                continue
            if stripped.startswith("!Type:") or stripped.startswith("!Account"):
                _flush_record()
                current_type = stripped.lstrip("!").strip()
                if current_type not in section_types:
                    section_types.append(current_type)
                continue
            if stripped == "^":
                _flush_record()
                continue
            code, val = stripped[0], stripped[1:].strip()
            if val:
                record[code] = f"{record[code]}; {val}" if code in record else val
        _flush_record()

        chunks, truncated = _chunk_lines(formatted_rows or lines, prefix="QIF records")
        unique_dates = sorted(set(dates_found))
        dates = [ExtractedDate(date_value=d, date_type="document_date", source="export") for d in unique_dates[:500]]

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="partial" if truncated else "ready",
            title=f"Quicken QIF — {path.stem}",
            mime_type="application/qif",
            content_type="financial_record",
            source_platform="quicken",
            suggested_domain="Finance",
            primary_date=unique_dates[0] if unique_dates else None,
            primary_date_type="document_date" if unique_dates else None,
            warning="Extracted text truncated at safety limit" if truncated else "",
            metadata={
                "file_type": ".qif",
                "sections": section_types,
                "record_count": record_count,
            },
            chunks=chunks,
            dates=dates,
        )


class VcardExtractor(BaseExtractor):
    """Parses vCard (.vcf) contact files into searchable contact cards and person tags."""

    name = "vcard_contacts"
    priority = 26

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() == ".vcf":
            return True
        return b"BEGIN:VCARD" in sniff_bytes.upper()

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path))
        # Unfold RFC-6350 folded lines
        unfolded = re.sub(r"\r?\n[ \t]", "", raw)
        cards: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None

        for ln in unfolded.splitlines():
            s = ln.strip()
            if not s:
                continue
            up = s.upper()
            if up == "BEGIN:VCARD":
                current = {"name": "", "org": "", "phones": [], "emails": [], "notes": [], "labels": []}
                continue
            if up == "END:VCARD":
                if current is not None:
                    cards.append(current)
                    current = None
                continue
            if current is None or ":" not in s:
                continue
            key_part, val = s.split(":", 1)
            val = val.strip()
            if not val:
                continue
            # Strip item1. prefix and ;TYPE=... params
            base_key = key_part.split(";", 1)[0].split(".")[-1].upper()
            if base_key == "FN":
                current["name"] = val
            elif base_key == "N" and not current["name"]:
                parts = [p.strip() for p in val.split(";") if p.strip()]
                if parts:
                    current["name"] = " ".join(reversed(parts[:2])) if len(parts) >= 2 else parts[0]
            elif base_key == "ORG":
                current["org"] = val.replace(";", " — ").strip(" —")
            elif base_key == "TEL":
                current["phones"].append(val)
            elif base_key == "EMAIL":
                current["emails"].append(val)
            elif base_key == "NOTE":
                current["notes"].append(val)
            elif base_key == "X-ABLABEL":
                current["labels"].append(val)

        lines: list[str] = []
        tags: list[ExtractedTag] = []
        for idx, c in enumerate(cards, 1):
            label = c["name"] or c["org"] or (c["labels"][0] if c["labels"] else f"Contact {idx}")
            parts = [label]
            if c["org"] and c["org"] != label:
                parts.append(f"Org: {c['org']}")
            if c["phones"]:
                parts.append(f"Phone: {', '.join(c['phones'])}")
            if c["emails"]:
                parts.append(f"Email: {', '.join(c['emails'])}")
            if c["notes"]:
                parts.append(f"Note: {' '.join(c['notes'])}")
            lines.append(" | ".join(parts))
            if c["name"]:
                tags.append(ExtractedTag(tag_type="person", value=c["name"], source="export", verified=False))

        chunks, _ = _chunk_lines(lines or raw.splitlines(), prefix="Contacts")
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=f"Contacts — {path.stem}",
            mime_type="text/vcard",
            content_type="note",
            source_platform="local_file",
            suggested_domain="Communication",
            metadata={"file_type": ".vcf", "contact_count": len(cards)},
            chunks=chunks,
            tags=tags[:100],
        )


class VisioVsdxExtractor(BaseExtractor):
    """Extracts page names and all shape text from Microsoft Visio (.vsdx) ZIP/XML diagrams."""

    name = "visio_vsdx"
    priority = 27

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() == ".vsdx"

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        check_zip_bomb(path)
        chunks: list[ExtractedChunk] = []
        page_names: dict[str, str] = {}

        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            # Map page*.xml -> human page name via pages.xml + _rels/pages.xml.rels when present
            rels_map: dict[str, str] = {}
            if "visio/pages/_rels/pages.xml.rels" in names:
                try:
                    rel_root = SafeET.fromstring(zf.read("visio/pages/_rels/pages.xml.rels"))
                    for el in rel_root.iter():
                        if el.tag.rsplit("}", 1)[-1].lower() == "relationship":
                            rid = el.attrib.get("Id")
                            target = el.attrib.get("Target")
                            if rid and target:
                                rels_map[rid] = f"visio/pages/{target.lstrip('/')}"
                except Exception:
                    pass
            if "visio/pages/pages.xml" in names:
                try:
                    p_root = SafeET.fromstring(zf.read("visio/pages/pages.xml"))
                    for el in p_root.iter():
                        if el.tag.rsplit("}", 1)[-1].lower() == "page":
                            pname = el.attrib.get("NameU") or el.attrib.get("Name") or ""
                            for child in el:
                                if child.tag.rsplit("}", 1)[-1].lower() == "rel":
                                    for ak, av in child.attrib.items():
                                        if ak.rsplit("}", 1)[-1].lower() == "id" and av in rels_map:
                                            page_names[rels_map[av]] = pname
                except Exception:
                    pass

            page_files = sorted(
                n for n in names if re.match(r"^visio/pages/page\d+\.xml$", n, re.IGNORECASE)
            )
            for idx, pf in enumerate(page_files, 1):
                try:
                    root = SafeET.fromstring(zf.read(pf))
                except Exception:
                    continue
                texts: list[str] = []
                for el in root.iter():
                    if el.tag.rsplit("}", 1)[-1].lower() == "text":
                        txt = "".join(el.itertext()).strip()
                        if txt:
                            texts.append(re.sub(r"\s+", " ", txt))
                dedup = list(dict.fromkeys(texts))
                if dedup:
                    label = page_names.get(pf) or f"Page {idx}"
                    chunks.append(ExtractedChunk(locator=f"Visio · {label}", text="\n".join(dedup)))

        if not chunks:
            chunks.append(ExtractedChunk(locator="Visio Diagram", text=f"Visio diagram: {path.stem} (no text labels)"))

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=path.stem,
            mime_type="application/vnd.ms-visio.drawing.main+xml",
            content_type="document",
            source_platform="local_file",
            metadata={"file_type": ".vsdx", "page_count": len(page_names) or len(chunks)},
            chunks=chunks,
        )


def _collect_balsamiq_texts(obj: Any, out: list[str]) -> None:
    if isinstance(obj, dict):
        props = obj.get("properties")
        if isinstance(props, dict):
            for key in ("text", "customData"):
                val = props.get(key)
                if isinstance(val, str) and val.strip():
                    cleaned = unquote(val).replace("\\n", "\n").strip()
                    if cleaned and not cleaned.startswith("{color"):
                        out.append(cleaned)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _collect_balsamiq_texts(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_balsamiq_texts(item, out)


class BalsamiqBmprExtractor(BaseExtractor):
    """Extracts wireframe mockup names, notes, and UI text from Balsamiq (.bmpr) SQLite project files."""

    name = "balsamiq_bmpr"
    priority = 28

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() == ".bmpr" and sniff_bytes.startswith(SQLITE_MAGIC)

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        # Open strictly read-only using SQLite URI mode
        uri_path = quote(str(path.resolve()).replace("\\", "/"), safe="/:")
        conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
        chunks: list[ExtractedChunk] = []
        mockup_names: list[str] = []
        try:
            tables = {
                r[0].upper()
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "RESOURCES" in tables:
                rows = conn.execute("SELECT ATTRIBUTES, DATA FROM RESOURCES").fetchall()
                for attrs_raw, data_raw in rows:
                    try:
                        attrs = json.loads(attrs_raw) if attrs_raw else {}
                    except (ValueError, TypeError):
                        attrs = {}
                    mime = str(attrs.get("mimeType") or "")
                    if mime and "balsamiq" not in mime and "bmml" not in mime:
                        continue
                    name = str(attrs.get("name") or "").strip() or f"Wireframe {len(mockup_names) + 1}"
                    notes = str(attrs.get("notes") or "").strip()
                    texts: list[str] = []
                    if notes:
                        texts.append(f"Notes: {notes}")
                    if data_raw:
                        try:
                            payload = json.loads(data_raw) if isinstance(data_raw, str) else json.loads(decode_bytes(data_raw))
                            _collect_balsamiq_texts(payload, texts)
                        except (ValueError, TypeError):
                            pass
                    dedup = list(dict.fromkeys(t for t in texts if t))
                    mockup_names.append(name)
                    if dedup:
                        chunks.append(ExtractedChunk(locator=f"Wireframe · {name}", text="\n".join(dedup)))
        finally:
            conn.close()

        if not chunks:
            chunks.append(ExtractedChunk(locator="Balsamiq Project", text=f"Balsamiq wireframes: {path.stem}"))

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=path.stem,
            mime_type="application/x-balsamiq-bmpr",
            content_type="document",
            source_platform="local_file",
            metadata={"file_type": ".bmpr", "mockup_count": len(mockup_names), "mockups": mockup_names[:50]},
            chunks=chunks,
        )


class OutlookMsgExtractor(BaseExtractor):
    """Parses standalone Microsoft Outlook .msg (OLE2) email files using extract-msg."""

    name = "outlook_msg"
    priority = 23

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        # Strictly verify OLE2 header so legacy ICQ .msg binary files are not misidentified as Outlook .msg
        return path.suffix.lower() == ".msg" and sniff_bytes.startswith(OLE2_MAGIC)

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        try:
            import extract_msg  # type: ignore[import-not-found]
        except ImportError:
            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="unsupported",
                mime_type="application/vnd.ms-outlook",
                content_type="email",
                source_platform="outlook",
                suggested_domain="Communication",
                warning="Install `extract-msg` (`uv sync`) to index Outlook .msg email files.",
                metadata={"file_type": ".msg", "inventory_only": True},
            )

        msg = extract_msg.Message(str(path))
        try:
            subject = str(msg.subject or "").strip()
            sender = str(msg.sender or "").strip()
            to_val = str(msg.to or "").strip()
            cc_val = str(msg.cc or "").strip()
            raw_date = msg.date
            body = str(msg.body or "").strip()
            if not body:
                html_raw = getattr(msg, "htmlBody", None)
                if html_raw:
                    html_str = decode_bytes(html_raw) if isinstance(html_raw, bytes) else str(html_raw)
                    body = sanitize_html_to_text(html_str)[0]

            attachments: list[str] = []
            for att in getattr(msg, "attachments", None) or []:
                aname = getattr(att, "longFilename", None) or getattr(att, "shortFilename", None) or getattr(att, "name", None)
                if aname:
                    attachments.append(str(aname).strip())
        finally:
            try:
                msg.close()
            except Exception:
                pass

        primary_date: str | None = None
        if isinstance(raw_date, datetime):
            primary_date = raw_date.replace(tzinfo=None, microsecond=0).isoformat()
        elif raw_date:
            try:
                dt = parsedate_to_datetime(str(raw_date))
                primary_date = dt.replace(tzinfo=None, microsecond=0).isoformat()
            except (TypeError, ValueError):
                pass

        header_lines: list[str] = []
        if sender:
            header_lines.append(f"From: {sender}")
        if to_val:
            header_lines.append(f"To: {to_val}")
        if cc_val:
            header_lines.append(f"Cc: {cc_val}")
        if primary_date:
            header_lines.append(f"Date: {primary_date}")
        if subject:
            header_lines.append(f"Subject: {subject}")
        if attachments:
            header_lines.append(f"Attachments ({len(attachments)}): {', '.join(attachments[:20])}")

        combined = "\n".join(header_lines)
        if body:
            combined = f"{combined}\n\n{body}" if combined else body

        chunks, truncated = _chunk_lines(combined.splitlines(), prefix="Email lines")
        tags: list[ExtractedTag] = []
        seen_people: set[str] = set()
        for name, addr in getaddresses([sender, to_val, cc_val]):
            label = name.strip().strip('"') or addr.strip()
            if label and label.lower() not in seen_people and len(label) <= 120:
                seen_people.add(label.lower())
                tags.append(ExtractedTag(tag_type="person", value=label, source="export", verified=False))

        dates = [ExtractedDate(date_value=primary_date, date_type="created", source="document")] if primary_date else []

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="partial" if truncated else "ready",
            title=subject or path.stem,
            mime_type="application/vnd.ms-outlook",
            content_type="email",
            source_platform="outlook",
            suggested_domain="Communication",
            primary_date=primary_date,
            primary_date_type="created" if primary_date else None,
            warning="Extracted text truncated at safety limit" if truncated else "",
            metadata={
                "file_type": ".msg",
                "from": sender or None,
                "to": to_val or None,
                "cc": cc_val or None,
                "attachments": attachments,
            },
            chunks=chunks,
            dates=dates,
            tags=tags[:20],
        )
