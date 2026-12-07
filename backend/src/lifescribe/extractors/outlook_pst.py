"""Outlook PST and OST personal folder archive extractor using libpff-python (pypff)."""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime
from email.parser import HeaderParser
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from lifescribe.extractors.text_office import decode_bytes
from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedSubItem,
    ExtractedTag,
    ExtractionResult,
)

logger = logging.getLogger(__name__)

OUTLOOK_EXTENSIONS = {".pst", ".ost"}
PST_MAGIC = b"!BDN"
MAX_PST_MESSAGES = 50_000
MAX_MESSAGE_BODY_CHARS = 200_000
CHUNK_CHAR_LIMIT = 2400

# MAPI property IDs (PR_*) useful when pypff convenience accessors are empty
_PR_MESSAGE_CLASS = 0x001A
_PR_SENDER_EMAIL_ADDRESS = 0x0C1F
_PR_DISPLAY_CC = 0x0E03
_PR_DISPLAY_TO = 0x0E04
_PR_ATTACH_FILENAME = 0x3704
_PR_ATTACH_LONG_FILENAME = 0x3707

# Internal Outlook system folders that contain app metadata rather than user life records
_SKIP_FOLDER_NAMES = {
    "quick step settings",
    "conversation action settings",
    "calendar logging",
    "externalcontacts",
    "recipient cache",
    "yammer root",
    "social activity notifications",
    "personmetadata",
    "spambucket",
    "sync issues",
    "conflicts",
    "local failures",
    "server failures",
    "recoverable items",
    "deletions",
    "purges",
    "versions",
    "audits",
}

# Wrapper root names to strip from display folder paths for readability
_ROOT_WRAPPER_NAMES = {
    "root - mailbox",
    "top of personal folders",
    "top of outlook data file",
    "top of information store",
    "ipm_subtree",
}

_RTF_DEST_RE = re.compile(r"\{\\\*\\[^{}]*\}")
_RTF_CTRL_RE = re.compile(r"\\[a-zA-Z]+-?\d* ?|\\'[0-9a-fA-F]{2}|[{}]")
_WHITESPACE_RE = re.compile(r"[ \t]+\n")
_MULTI_NL_RE = re.compile(r"\n{3,}")


def _pypff_module() -> Any | None:
    try:
        import pypff  # type: ignore[import-not-found]

        return pypff
    except ImportError:
        return None


def _safe_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bytes):
        return decode_bytes(val).strip()
    return str(val).strip()


def _normalize_dt(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if 1970 <= val.year <= 2100:
            return val.replace(tzinfo=None, microsecond=0).isoformat()
        return None
    s = _safe_text(val)
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
        if 1970 <= dt.year <= 2100:
            return dt.replace(tzinfo=None, microsecond=0).isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    m = re.match(r"^(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?)", s)
    if m:
        yr = int(m.group(1)[:4])
        if 1970 <= yr <= 2100:
            return m.group(1).replace(" ", "T")
    return None


def _html_to_plain(html_raw: str) -> str:
    soup = BeautifulSoup(html_raw, "html.parser")
    for bad in soup(["script", "style", "head"]):
        bad.decompose()
    text = soup.get_text(separator="\n")
    text = _WHITESPACE_RE.sub("\n", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def _rtf_to_plain(rtf_raw: str) -> str:
    cleaned = _RTF_DEST_RE.sub(" ", rtf_raw)
    cleaned = cleaned.replace("\\par", "\n").replace("\\line", "\n").replace("\\tab", "\t")
    cleaned = _RTF_CTRL_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub("\n", cleaned)
    cleaned = _MULTI_NL_RE.sub("\n\n", cleaned)
    return cleaned.strip()


def _chunk_text(text: str, locator_prefix: str = "Message") -> list[ExtractedChunk]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= CHUNK_CHAR_LIMIT:
        return [ExtractedChunk(locator=locator_prefix, text=clean)]

    chunks: list[ExtractedChunk] = []
    start = 0
    part = 1
    while start < len(clean):
        end = min(len(clean), start + CHUNK_CHAR_LIMIT)
        if end < len(clean):
            nl = clean.rfind("\n", start + CHUNK_CHAR_LIMIT // 2, end)
            if nl != -1:
                end = nl
        segment = clean[start:end].strip()
        if segment:
            loc = locator_prefix if part == 1 else f"{locator_prefix} (part {part})"
            chunks.append(ExtractedChunk(locator=loc, text=segment))
            part += 1
        start = end
    return chunks


def _read_mapi_props(obj: Any, wanted: set[int]) -> dict[int, str]:
    """Read specific MAPI string properties from a pypff item/attachment record_sets safely."""
    found: dict[int, str] = {}
    try:
        num_sets = obj.get_number_of_record_sets()
    except Exception:
        return found
    for rs_idx in range(num_sets):
        try:
            rset = obj.get_record_set(rs_idx)
            num_entries = rset.get_number_of_entries()
        except Exception:
            continue
        for e_idx in range(num_entries):
            try:
                entry = rset.get_entry(e_idx)
                etype = entry.get_entry_type()
                if etype not in wanted or etype in found:
                    continue
                try:
                    val = entry.get_data_as_string()
                except Exception:
                    val = _safe_text(entry.get_data())
                s = _safe_text(val)
                if s:
                    found[etype] = s
                if len(found) == len(wanted):
                    return found
            except Exception:
                continue
    return found


def _parse_addresses(header_vals: list[str]) -> list[str]:
    """Extract clean display names or email addresses from RFC-822 or semicolon-separated Outlook fields."""
    raw_items: list[str] = []
    for hv in header_vals:
        if not hv:
            continue
        # Outlook PR_DISPLAY_TO uses semicolons rather than commas
        if ";" in hv and "@" not in hv:
            raw_items.extend(part.strip() for part in hv.split(";") if part.strip())
        else:
            for name, addr in getaddresses([hv]):
                clean_name = name.strip().strip('"').strip("'")
                clean_addr = addr.strip()
                if clean_name and len(clean_name) >= 2:
                    raw_items.append(clean_name)
                elif clean_addr and "@" in clean_addr:
                    raw_items.append(clean_addr)
    # Deduplicate case-insensitively while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for val in raw_items:
        norm = val.lower()
        if norm not in seen and len(val) <= 120:
            seen.add(norm)
            out.append(val)
    return out


def _classify_message_class(msg_class: str) -> tuple[str, str, str | None]:
    """Map Outlook IPM.* class to (content_type, suggested_domain, category_tag)."""
    mc = msg_class.lower()
    if mc.startswith("ipm.appointment") or mc.startswith("ipm.schedule"):
        return "note", "Communication", "outlook_calendar"
    if mc.startswith("ipm.contact") or mc.startswith("ipm.distlist"):
        return "note", "Communication", "outlook_contact"
    if mc.startswith("ipm.stickynote"):
        return "note", "Knowledge", "outlook_note"
    if mc.startswith("ipm.task"):
        return "note", "Work", "outlook_task"
    return "email", "Communication", None


def _extract_single_message(msg: Any, folder_path: str, seq_index: int) -> ExtractedSubItem | None:
    """Convert one pypff.message into an ExtractedSubItem."""
    try:
        msg_id = msg.get_identifier()
    except Exception:
        msg_id = seq_index

    subject = ""
    sender_name = ""
    transport_headers = ""
    plain_body = ""
    html_body = ""
    rtf_body = ""

    try:
        subject = _safe_text(msg.get_subject())
    except Exception:
        pass
    try:
        sender_name = _safe_text(msg.get_sender_name())
    except Exception:
        pass
    try:
        transport_headers = _safe_text(msg.get_transport_headers())
    except Exception:
        pass
    try:
        plain_body = _safe_text(msg.get_plain_text_body())
    except Exception:
        pass
    if not plain_body:
        try:
            html_body = _safe_text(msg.get_html_body())
        except Exception:
            pass
    if not plain_body and not html_body:
        try:
            rtf_body = _safe_text(msg.get_rtf_body())
        except Exception:
            pass

    # MAPI properties for message class, sender email, and display recipients
    mapi = _read_mapi_props(
        msg,
        {_PR_MESSAGE_CLASS, _PR_SENDER_EMAIL_ADDRESS, _PR_DISPLAY_TO, _PR_DISPLAY_CC},
    )
    msg_class = mapi.get(_PR_MESSAGE_CLASS, "IPM.Note")
    content_type, suggested_domain, category_tag = _classify_message_class(msg_class)

    # Parse RFC-822 transport headers if present
    hdr_from = ""
    hdr_to = ""
    hdr_cc = ""
    hdr_date: str | None = None
    hdr_msg_id = ""
    if transport_headers:
        try:
            parsed_hdr = HeaderParser().parsestr(transport_headers)
            hdr_from = _safe_text(parsed_hdr.get("From"))
            hdr_to = _safe_text(parsed_hdr.get("To"))
            hdr_cc = _safe_text(parsed_hdr.get("Cc"))
            hdr_date = _normalize_dt(parsed_hdr.get("Date"))
            hdr_msg_id = _safe_text(parsed_hdr.get("Message-ID"))
        except Exception:
            pass

    # Best event timestamp: client_submit_time -> delivery_time -> header Date -> creation_time
    primary_date: str | None = None
    for getter in ("get_client_submit_time", "get_delivery_time", "get_creation_time"):
        try:
            fn = getattr(msg, getter, None)
            if fn:
                dt_iso = _normalize_dt(fn())
                if dt_iso:
                    primary_date = dt_iso
                    break
        except Exception:
            continue
    if not primary_date and hdr_date:
        primary_date = hdr_date

    # Body text fallback chain: plain -> HTML -> RTF
    body = plain_body
    if not body and html_body:
        body = _html_to_plain(html_body)
    elif not body and rtf_body:
        body = _rtf_to_plain(rtf_body)
    if len(body) > MAX_MESSAGE_BODY_CHARS:
        body = body[:MAX_MESSAGE_BODY_CHARS] + "\n...[truncated]"

    # Attachments (metadata-only: filename + size, never exploding binary blobs into SQLite)
    attachments: list[dict[str, Any]] = []
    try:
        n_att = msg.get_number_of_attachments()
    except Exception:
        n_att = 0
    for a_idx in range(min(n_att, 100)):
        try:
            att = msg.get_attachment(a_idx)
            att_name = ""
            try:
                att_name = _safe_text(att.get_long_filename())
            except Exception:
                pass
            if not att_name:
                att_props = _read_mapi_props(att, {_PR_ATTACH_LONG_FILENAME, _PR_ATTACH_FILENAME})
                att_name = att_props.get(_PR_ATTACH_LONG_FILENAME) or att_props.get(_PR_ATTACH_FILENAME) or f"attachment_{a_idx + 1}"
            try:
                att_size = int(att.get_size() or 0)
            except Exception:
                att_size = 0
            attachments.append({"name": att_name, "size": att_size})
        except Exception:
            continue

    # Skip completely empty stub items
    if not subject and not body and not sender_name and not attachments:
        return None

    sender_email = mapi.get(_PR_SENDER_EMAIL_ADDRESS, "")
    from_display = hdr_from or (
        f"{sender_name} <{sender_email}>" if sender_name and sender_email and sender_email not in sender_name else (sender_name or sender_email)
    )
    to_display = hdr_to or mapi.get(_PR_DISPLAY_TO, "")
    cc_display = hdr_cc or mapi.get(_PR_DISPLAY_CC, "")

    header_lines: list[str] = []
    if folder_path:
        header_lines.append(f"Folder: {folder_path}")
    if from_display:
        header_lines.append(f"From: {from_display}")
    if to_display:
        header_lines.append(f"To: {to_display}")
    if cc_display:
        header_lines.append(f"Cc: {cc_display}")
    if primary_date:
        header_lines.append(f"Date: {primary_date}")
    if subject:
        header_lines.append(f"Subject: {subject}")
    if attachments:
        att_str = ", ".join(a["name"] for a in attachments[:20])
        header_lines.append(f"Attachments ({len(attachments)}): {att_str}")

    full_text = "\n".join(header_lines)
    if body:
        full_text = f"{full_text}\n\n{body}" if full_text else body

    chunks = _chunk_text(full_text, locator_prefix=f"Outlook · {folder_path}" if folder_path else "Outlook Message")

    # Structured tags: correspondents + folder + optional item category
    tags: list[ExtractedTag] = []
    people = _parse_addresses([from_display, sender_name, to_display, cc_display])
    for person in people[:15]:
        tags.append(ExtractedTag(tag_type="person", value=person, source="export", verified=False))
    if folder_path:
        leaf_folder = folder_path.rsplit("/", 1)[-1].strip()
        if leaf_folder:
            tags.append(ExtractedTag(tag_type="category", value=leaf_folder, source="export", verified=False))
    if category_tag:
        tags.append(ExtractedTag(tag_type="category", value=category_tag, source="export", verified=False))

    dates = [ExtractedDate(date_value=primary_date, date_type="created", source="export")] if primary_date else []
    title = subject or (f"Outlook Message ({primary_date[:10]})" if primary_date else f"Outlook Message #{msg_id}")

    return ExtractedSubItem(
        sub_id=f"msg_{msg_id}_{seq_index}",
        title=title[:240],
        content_type=content_type,
        source_platform="outlook",
        suggested_domain=suggested_domain,
        primary_date=primary_date,
        primary_date_type="created" if primary_date else None,
        chunks=chunks,
        dates=dates,
        tags=tags,
        metadata={
            "message_id": msg_id,
            "rfc_message_id": hdr_msg_id or None,
            "message_class": msg_class,
            "folder": folder_path,
            "from": from_display or None,
            "to": to_display or None,
            "cc": cc_display or None,
            "attachments": attachments,
            "attachment_count": len(attachments),
        },
        extraction_status="ready",
    )


class OutlookPstExtractor(BaseExtractor):
    """Extracts emails, calendar items, contacts, and notes from Outlook .pst and .ost archives via libpff-python."""

    name = "outlook_pst"
    priority = 22

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        ext = path.suffix.lower()
        if ext in OUTLOOK_EXTENSIONS:
            return True
        return sniff_bytes.startswith(PST_MAGIC)

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        ext = path.suffix.lower() or ".pst"
        pypff = _pypff_module()
        if pypff is None:
            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="unsupported",
                mime_type="application/vnd.ms-outlook",
                content_type="email",
                source_platform="outlook",
                suggested_domain="Communication",
                warning="Install `libpff-python` (`uv sync`) to index Outlook .pst/.ost archives directly.",
                metadata={"file_type": ext, "inventory_only": True},
            )

        pst = pypff.file()
        try:
            pst.open(str(path))
        except Exception as exc:
            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="failed",
                mime_type="application/vnd.ms-outlook",
                content_type="email",
                source_platform="outlook",
                suggested_domain="Communication",
                warning=f"Could not open Outlook archive ({type(exc).__name__}): {exc}",
                metadata={"file_type": ext, "error": str(exc)},
            )

        sub_items: list[ExtractedSubItem] = []
        folder_counts: Counter[str] = Counter()
        correspondent_counts: Counter[str] = Counter()
        date_values: list[str] = []
        skipped_errors = 0
        truncated = False
        notices: list[str] = []
        encryption_type: Any = None

        try:
            try:
                encryption_type = pst.get_encryption_type()
            except Exception:
                encryption_type = None

            root = pst.get_root_folder()
            if root is None:
                return ExtractionResult(
                    extractor_name=self.name,
                    extraction_status="partial",
                    title=path.stem,
                    mime_type="application/vnd.ms-outlook",
                    content_type="email",
                    source_platform="outlook",
                    suggested_domain="Communication",
                    warning="Outlook archive opened, but no root folder was found (archive may be empty or high-encrypted).",
                    metadata={"file_type": ext, "encryption_type": str(encryption_type)},
                )

            def _walk_folder(folder: Any, path_parts: list[str]) -> None:
                nonlocal skipped_errors, truncated
                if truncated:
                    return

                try:
                    fname = _safe_text(folder.get_name())
                except Exception:
                    fname = ""

                low_name = fname.lower()
                if low_name in _SKIP_FOLDER_NAMES:
                    return

                next_parts = list(path_parts)
                if fname and low_name not in _ROOT_WRAPPER_NAMES:
                    next_parts.append(fname)
                display_folder = "/".join(next_parts)

                # Extract messages in this folder
                try:
                    num_msgs = folder.get_number_of_sub_messages()
                except Exception:
                    num_msgs = 0

                for idx in range(num_msgs):
                    if len(sub_items) >= MAX_PST_MESSAGES:
                        truncated = True
                        return
                    try:
                        msg = folder.get_sub_message(idx)
                        sub = _extract_single_message(msg, display_folder, len(sub_items) + 1)
                        if sub is not None:
                            sub_items.append(sub)
                            folder_counts[display_folder or "Root"] += 1
                            if sub.primary_date:
                                date_values.append(sub.primary_date)
                            for t in sub.tags:
                                if t.tag_type == "person":
                                    correspondent_counts[t.value] += 1
                    except Exception:
                        skipped_errors += 1
                        continue

                # Recurse into subfolders
                try:
                    num_subfolders = folder.get_number_of_sub_folders()
                except Exception:
                    num_subfolders = 0
                for f_idx in range(num_subfolders):
                    if truncated:
                        return
                    try:
                        child = folder.get_sub_folder(f_idx)
                        if child is not None:
                            _walk_folder(child, next_parts)
                    except Exception:
                        skipped_errors += 1
                        continue

            _walk_folder(root, [])
        finally:
            try:
                pst.close()
            except Exception:
                pass

        if truncated:
            notices.append(f"Archive exceeded {MAX_PST_MESSAGES:,} item safety cap; indexed the first {MAX_PST_MESSAGES:,} items.")
        if skipped_errors:
            notices.append(f"Skipped {skipped_errors} unreadable or corrupted message(s)/folder(s).")

        date_values.sort()
        min_date = date_values[0] if date_values else None
        max_date = date_values[-1] if date_values else None

        summary_lines = [
            f"Outlook Archive ({ext.upper()}): {path.name}",
            f"Indexed Items: {len(sub_items):,} across {len(folder_counts)} folder(s)",
        ]
        if min_date and max_date:
            summary_lines.append(f"Date Range: {min_date[:10]} to {max_date[:10]}")
        if folder_counts:
            top_folders = ", ".join(f"{name} ({cnt})" for name, cnt in folder_counts.most_common(12))
            summary_lines.append(f"Folders: {top_folders}")
        if correspondent_counts:
            top_people = ", ".join(name for name, _ in correspondent_counts.most_common(15))
            summary_lines.append(f"Top Correspondents: {top_people}")

        parent_dates: list[ExtractedDate] = []
        if min_date:
            parent_dates.append(ExtractedDate(date_value=min_date, date_type="created", source="export"))
        if max_date and max_date != min_date:
            parent_dates.append(ExtractedDate(date_value=max_date, date_type="document_date", source="export"))

        parent_tags = [
            ExtractedTag(tag_type="person", value=person, source="export", verified=False)
            for person, _ in correspondent_counts.most_common(20)
        ]

        status = "ready" if sub_items else ("partial" if skipped_errors else "metadata_only")
        if not sub_items and not notices:
            notices.append("No extractable messages found inside Outlook archive.")

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status=status,
            title=path.stem,
            mime_type="application/vnd.ms-outlook",
            content_type="email",
            source_platform="outlook",
            suggested_domain="Communication",
            primary_date=max_date or min_date,
            primary_date_type="created" if (max_date or min_date) else None,
            warning="; ".join(notices),
            metadata={
                "file_type": ext,
                "message_count": len(sub_items),
                "folder_counts": dict(folder_counts.most_common(50)),
                "skipped_errors": skipped_errors,
                "truncated": truncated,
                "date_min": min_date,
                "date_max": max_date,
                "encryption_type": str(encryption_type) if encryption_type is not None else None,
            },
            chunks=[ExtractedChunk(locator="Outlook Archive Summary", text="\n".join(summary_lines))],
            dates=parent_dates,
            tags=parent_tags,
            sub_items=sub_items,
        )
