"""Vault-informed structured export parsers: Google Timeline JSON, WordPress WXR, Bookmarks HTML, Workflowy OPML, SMS XML."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from defusedxml import ElementTree as SafeET

from lifescribe.extractors.geo import resolve_coordinates
from lifescribe.extractors.text_office import decode_bytes, read_bounded_bytes, sanitize_html_to_text
from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedLocation,
    ExtractedSubItem,
    ExtractedTag,
    ExtractionResult,
)

_GEO_PAIR_RE = re.compile(r"(-?\d+(?:\.\d+)?)°?\s*,\s*(-?\d+(?:\.\d+)?)°?")


def _iso_from_unix(ts: str | int | float | None) -> str | None:
    if ts is None:
        return None
    try:
        val = float(ts)
        if val > 1e12:
            val /= 1000.0
        if val <= 0:
            return None
        return datetime.fromtimestamp(val, tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except (ValueError, TypeError, OSError):
        return None


def _clean_iso_timestamp(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Handle WordPress "YYYY-MM-DD HH:MM:SS"
    if re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}$", s):
        if s.startswith("0000"):
            return None
        return s.replace(" ", "T")
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:19]
    try:
        dt = parsedate_to_datetime(s)
        return dt.replace(microsecond=0).isoformat()
    except (TypeError, ValueError):
        return None


class GoogleTimelineExtractor(BaseExtractor):
    """Parses Google Takeout Records.json, Semantic Location History YYYY_MONTH.json, and on-device Timeline.json."""

    name = "google_timeline"
    priority = 15

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() != ".json":
            return False
        head = sniff_bytes.decode("utf-8", errors="ignore")
        return any(
            marker in head
            for marker in ('"timelineObjects"', '"semanticSegments"', '"latitudeE7"', '"placeVisit"')
        )

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        # Allow slightly larger Google Takeout JSON files (up to 128 MB)
        raw = decode_bytes(read_bounded_bytes(path, limit=128_000_000))
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Google Timeline JSON root must be an object.")

        locations: list[ExtractedLocation] = []
        dates_set: list[str] = []
        summary_lines: list[str] = []
        variant = "unknown"

        def _add_visit(lat: float, lon: float, visited_at: str | None, label: str | None) -> None:
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                return
            geo = resolve_coordinates(lat, lon)
            final_label = label or geo.place_label
            locations.append(
                ExtractedLocation(
                    latitude=round(lat, 6),
                    longitude=round(lon, 6),
                    country=geo.country,
                    region=geo.region,
                    city=geo.city,
                    place_label=final_label,
                    visited_at=visited_at,
                    source="google_timeline",
                    verified=False,
                )
            )
            if visited_at:
                dates_set.append(visited_at)
            place_str = " — ".join(filter(None, [visited_at[:10] if visited_at else None, final_label, geo.country]))
            if place_str:
                summary_lines.append(place_str)

        # Format 1: Semantic Location History (timelineObjects)
        if "timelineObjects" in data and isinstance(data["timelineObjects"], list):
            variant = "semantic_location_history"
            for obj in data["timelineObjects"]:
                if not isinstance(obj, dict):
                    continue
                pv = obj.get("placeVisit")
                if isinstance(pv, dict):
                    loc = pv.get("location") or {}
                    lat_e7 = loc.get("latitudeE7")
                    lon_e7 = loc.get("longitudeE7")
                    if lat_e7 is not None and lon_e7 is not None:
                        dur = pv.get("duration") or {}
                        ts = _clean_iso_timestamp(dur.get("startTimestamp")) or _iso_from_unix(dur.get("startTimestampMs"))
                        label = loc.get("name") or loc.get("address")
                        _add_visit(lat_e7 / 1e7, lon_e7 / 1e7, ts, label)
                seg = obj.get("activitySegment")
                if isinstance(seg, dict):
                    end_loc = seg.get("endLocation") or {}
                    if end_loc.get("latitudeE7") is not None and end_loc.get("longitudeE7") is not None:
                        dur = seg.get("duration") or {}
                        ts = _clean_iso_timestamp(dur.get("endTimestamp")) or _iso_from_unix(dur.get("endTimestampMs"))
                        _add_visit(end_loc["latitudeE7"] / 1e7, end_loc["longitudeE7"] / 1e7, ts, None)

        # Format 2: On-device Timeline.json (semanticSegments)
        elif "semanticSegments" in data and isinstance(data["semanticSegments"], list):
            variant = "on_device_timeline"
            for seg in data["semanticSegments"]:
                if not isinstance(seg, dict):
                    continue
                ts = _clean_iso_timestamp(seg.get("startTime"))
                visit = seg.get("visit")
                if isinstance(visit, dict):
                    top = visit.get("topCandidate") or {}
                    pl = top.get("placeLocation") or {}
                    raw_ll = pl.get("latLng") or ""
                    m = _GEO_PAIR_RE.search(str(raw_ll).replace("geo:", ""))
                    if m:
                        label = top.get("semanticType") or None
                        _add_visit(float(m.group(1)), float(m.group(2)), ts, label)

        # Format 3: Raw Records.json (locations[])
        elif "locations" in data and isinstance(data["locations"], list):
            variant = "records_json"
            seen_day_cell: set[tuple[str, int, int]] = set()
            for rec in data["locations"]:
                if not isinstance(rec, dict):
                    continue
                lat_e7 = rec.get("latitudeE7")
                lon_e7 = rec.get("longitudeE7")
                if lat_e7 is None or lon_e7 is None:
                    continue
                lat = lat_e7 / 1e7
                lon = lon_e7 / 1e7
                ts = _clean_iso_timestamp(rec.get("timestamp")) or _iso_from_unix(rec.get("timestampMs"))
                day_key = ts[:10] if ts else "unknown"
                # Deduplicate raw GPS pings to ~5 km grid per day to keep records clean and fast
                cell_key = (day_key, int(round(lat * 20)), int(round(lon * 20)))
                if cell_key in seen_day_cell:
                    continue
                seen_day_cell.add(cell_key)
                _add_visit(lat, lon, ts, None)
                if len(locations) >= 5000:
                    break

        unique_dates = sorted(set(dates_set))
        dates = [ExtractedDate(date_value=d, date_type="captured", source="export") for d in unique_dates[:500]]
        # Group summary lines into searchable chunks
        chunks: list[ExtractedChunk] = []
        unique_summary = list(dict.fromkeys(summary_lines))
        for i in range(0, len(unique_summary), 40):
            batch = unique_summary[i : i + 40]
            chunks.append(
                ExtractedChunk(locator=f"Timeline stops {i + 1}–{i + len(batch)}", text="\n".join(batch))
            )
        if not chunks:
            chunks.append(ExtractedChunk(locator="Metadata", text=f"Google Location History ({variant}): 0 visits"))

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=f"Google Timeline — {path.stem}",
            mime_type="application/json",
            content_type="location_history",
            source_platform="google_timeline",
            suggested_domain="Location",
            primary_date=unique_dates[0] if unique_dates else None,
            primary_date_type="captured" if unique_dates else None,
            metadata={
                "timeline_variant": variant,
                "location_points": len(locations),
                "date_range": [unique_dates[0], unique_dates[-1]] if unique_dates else [],
            },
            chunks=chunks,
            dates=dates,
            locations=locations,
        )


class KmlLocationExtractor(BaseExtractor):
    """Parses KML location tracks and placemarks (including Google Latitude history .kml exports)."""

    name = "kml_location"
    priority = 15

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() == ".kml":
            return True
        head = sniff_bytes.decode("utf-8", errors="ignore").lower()
        return "<kml" in head and ("<gx:track" in head or "<placemark" in head)

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = read_bounded_bytes(path, limit=64_000_000)
        root = SafeET.fromstring(raw)

        doc_name: str | None = None
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1].lower() == "document":
                for child in el:
                    if child.tag.rsplit("}", 1)[-1].lower() == "name" and child.text and child.text.strip():
                        doc_name = child.text.strip()
                        break
                break

        locations: list[ExtractedLocation] = []
        dates_set: list[str] = []
        summary_lines: list[str] = []
        seen_day_cell: set[tuple[str, int, int]] = set()

        def _add_point(lat: float, lon: float, visited_at: str | None, label: str | None) -> None:
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                return
            day_key = visited_at[:10] if visited_at else "unknown"
            cell_key = (day_key, int(round(lat * 20)), int(round(lon * 20)))
            if not label and cell_key in seen_day_cell:
                return
            seen_day_cell.add(cell_key)
            geo = resolve_coordinates(lat, lon)
            final_label = label or geo.place_label
            locations.append(
                ExtractedLocation(
                    latitude=round(lat, 6),
                    longitude=round(lon, 6),
                    country=geo.country,
                    region=geo.region,
                    city=geo.city,
                    place_label=final_label,
                    visited_at=visited_at,
                    source="google_timeline",
                    verified=False,
                )
            )
            if visited_at:
                dates_set.append(visited_at)
            line = " — ".join(filter(None, [visited_at[:10] if visited_at else None, final_label, geo.country]))
            if line:
                summary_lines.append(line)

        # 1. Google Latitude <gx:Track> (<when> paired with <gx:coord> lon lat [alt])
        for el in root.iter():
            tag_local = el.tag.rsplit("}", 1)[-1].lower()
            if tag_local == "track":
                whens: list[str] = []
                coords: list[str] = []
                for child in el:
                    cname = child.tag.rsplit("}", 1)[-1].lower()
                    if cname == "when" and child.text:
                        whens.append(child.text.strip())
                    elif cname == "coord" and child.text:
                        coords.append(child.text.strip())
                for idx, coord_str in enumerate(coords):
                    parts = coord_str.split()
                    if len(parts) < 2:
                        continue
                    try:
                        lon, lat = float(parts[0]), float(parts[1])
                    except ValueError:
                        continue
                    ts = _clean_iso_timestamp(whens[idx]) if idx < len(whens) else None
                    _add_point(lat, lon, ts, None)
                    if len(locations) >= 5000:
                        break
            elif tag_local == "placemark":
                pm_name: str | None = None
                pm_ts: str | None = None
                for child in el.iter():
                    cname = child.tag.rsplit("}", 1)[-1].lower()
                    if cname == "name" and not pm_name and child.text and child.text.strip():
                        pm_name = child.text.strip()
                    elif cname == "when" and not pm_ts and child.text and child.text.strip():
                        pm_ts = _clean_iso_timestamp(child.text.strip())
                    elif cname == "coordinates" and child.text:
                        for token in child.text.strip().split():
                            parts = token.split(",")
                            if len(parts) >= 2:
                                try:
                                    lon, lat = float(parts[0]), float(parts[1])
                                    _add_point(lat, lon, pm_ts, pm_name)
                                except ValueError:
                                    continue
                                if len(locations) >= 5000:
                                    break

        unique_dates = sorted(set(dates_set))
        dates = [ExtractedDate(date_value=d, date_type="captured", source="export") for d in unique_dates[:500]]
        unique_summary = list(dict.fromkeys(summary_lines))
        chunks: list[ExtractedChunk] = []
        for i in range(0, len(unique_summary), 40):
            batch = unique_summary[i : i + 40]
            chunks.append(
                ExtractedChunk(locator=f"KML stops {i + 1}–{i + len(batch)}", text="\n".join(batch))
            )
        if not chunks:
            chunks.append(ExtractedChunk(locator="Metadata", text=f"KML Location History ({doc_name or path.stem}): 0 points"))

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=doc_name or path.stem,
            mime_type="application/vnd.google-earth.kml+xml",
            content_type="location_history",
            source_platform="google_timeline",
            suggested_domain="Location",
            primary_date=unique_dates[0] if unique_dates else None,
            primary_date_type="captured" if unique_dates else None,
            metadata={
                "file_type": ".kml",
                "location_points": len(locations),
                "date_range": [unique_dates[0], unique_dates[-1]] if unique_dates else [],
            },
            chunks=chunks,
            dates=dates,
            locations=locations,
        )


class WordPressWxrExtractor(BaseExtractor):
    """Parses WordPress eXtended RSS (WXR) XML exports into a parent bundle + child blog_post items."""

    name = "wordpress_wxr"
    priority = 16

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() != ".xml":
            return False
        head = sniff_bytes.decode("utf-8", errors="ignore")
        return "wordpress.org/export/" in head or "<wp:wxr_version>" in head

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = read_bounded_bytes(path, limit=64_000_000)
        root = SafeET.fromstring(raw)
        channel = root.find("channel")
        if channel is None:
            raise ValueError("WordPress WXR missing <channel> element.")

        site_title = (channel.findtext("title") or path.stem).strip()
        site_link = (channel.findtext("link") or "").strip()

        def _find_local(elem: Any, local_name: str) -> str:
            for ch in list(elem):
                if ch.tag.rsplit("}", 1)[-1] == local_name and ch.text:
                    return ch.text.strip()
            return ""

        sub_items: list[ExtractedSubItem] = []
        post_titles: list[str] = []
        all_dates: list[str] = []

        for idx, item_el in enumerate(channel.findall("item"), 1):
            post_type = _find_local(item_el, "post_type") or "post"
            status = _find_local(item_el, "status") or "publish"
            if post_type not in {"post", "page"}:
                continue
            post_id = _find_local(item_el, "post_id") or str(idx)
            ptitle = (item_el.findtext("title") or f"Untitled {post_type} #{post_id}").strip()
            link = (item_el.findtext("link") or "").strip()
            pub_raw = _find_local(item_el, "post_date") or (item_el.findtext("pubDate") or "")
            pub_iso = _clean_iso_timestamp(pub_raw)
            content_html = _find_local(item_el, "encoded") or (item_el.findtext("description") or "")
            body_text, _ = sanitize_html_to_text(content_html) if content_html else ("", None)

            tags: list[ExtractedTag] = []
            for cat in item_el.findall("category"):
                val = (cat.text or "").strip()
                if not val or val.lower() == "uncategorized":
                    continue
                dom = cat.attrib.get("domain", "")
                ttype = "category" if dom == "category" else "keyword"
                tags.append(ExtractedTag(tag_type=ttype, value=val, source="export", verified=False))

            post_dates = [ExtractedDate(date_value=pub_iso, date_type="published", source="export")] if pub_iso else []
            if pub_iso:
                all_dates.append(pub_iso)

            post_chunks: list[ExtractedChunk] = []
            if body_text:
                # Split long blog posts into ~1500 char chunks
                paras = [p.strip() for p in body_text.splitlines() if p.strip()]
                buf: list[str] = []
                p_start = 1
                for p_idx, para in enumerate(paras, 1):
                    if not buf:
                        p_start = p_idx
                    buf.append(para)
                    if sum(len(x) for x in buf) >= 1500:
                        post_chunks.append(
                            ExtractedChunk(locator=f"Post paragraphs {p_start}–{p_idx}", text="\n".join(buf))
                        )
                        buf = []
                if buf:
                    post_chunks.append(
                        ExtractedChunk(locator=f"Post paragraphs {p_start}–{len(paras)}", text="\n".join(buf))
                    )
            else:
                post_chunks.append(ExtractedChunk(locator="Post header", text=ptitle))

            post_titles.append(f"{pub_iso[:10] if pub_iso else 'undated'} — {ptitle}")
            sub_items.append(
                ExtractedSubItem(
                    sub_id=f"wp-{post_id}",
                    title=ptitle,
                    content_type="blog_post",
                    source_platform="wordpress",
                    suggested_domain="Websites",
                    primary_date=pub_iso,
                    primary_date_type="published" if pub_iso else None,
                    chunks=post_chunks,
                    dates=post_dates,
                    tags=tags,
                    metadata={"wp_post_id": post_id, "wp_post_type": post_type, "wp_status": status, "link": link},
                )
            )

        all_dates.sort()
        summary_chunk = ExtractedChunk(
            locator="WordPress Export Summary",
            text=f"WordPress Site: {site_title}\nURL: {site_link}\nPosts/Pages: {len(sub_items)}\n"
            + "\n".join(post_titles[:80]),
        )

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=f"WordPress Export — {site_title}",
            mime_type="application/xml",
            content_type="blog_post",
            source_platform="wordpress",
            suggested_domain="Websites",
            primary_date=all_dates[0] if all_dates else None,
            primary_date_type="published" if all_dates else None,
            metadata={"site_title": site_title, "site_link": site_link, "post_count": len(sub_items)},
            chunks=[summary_chunk],
            dates=[ExtractedDate(date_value=d, date_type="published", source="export") for d in all_dates[:200]],
            sub_items=sub_items,
        )


class NetscapeBookmarksExtractor(BaseExtractor):
    """Parses Netscape / Firefox / IE / Delicious Bookmarks HTML exports."""

    name = "netscape_bookmarks"
    priority = 17

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() not in {".html", ".htm"}:
            return False
        head = sniff_bytes.decode("utf-8", errors="ignore").upper()
        return "NETSCAPE-BOOKMARK-FILE-1" in head or ("<DT><A HREF=" in head and "<DL>" in head)

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path))
        soup = BeautifulSoup(raw, "html.parser")
        is_delicious = "delicious" in path.name.lower() or bool(soup.find("a", attrs={"tags": True}))
        platform = "delicious" if is_delicious else "firefox"

        entries: list[dict[str, Any]] = []
        tags: list[ExtractedTag] = []
        dates_list: list[str] = []

        # Walk H3 folders and A links in document order
        current_folder: str | None = None
        for elem in soup.find_all(["h3", "a"]):
            if elem.name == "h3":
                folder = elem.get_text(" ", strip=True)
                if folder:
                    current_folder = folder
                    tags.append(ExtractedTag(tag_type="category", value=folder, source="export"))
            elif elem.name == "a":
                href = (elem.get("href") or "").strip()
                if not href:
                    continue
                btitle = elem.get_text(" ", strip=True) or href
                add_ts = _iso_from_unix(elem.get("add_date"))
                if add_ts:
                    dates_list.append(add_ts)
                raw_tags = str(elem.get("tags") or "")
                link_tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
                for lt in link_tags:
                    tags.append(ExtractedTag(tag_type="keyword", value=lt, source="export"))
                entries.append(
                    {
                        "title": btitle,
                        "url": href,
                        "folder": current_folder,
                        "added_at": add_ts,
                        "tags": link_tags,
                    }
                )

        chunks: list[ExtractedChunk] = []
        for i in range(0, len(entries), 30):
            batch = entries[i : i + 30]
            lines = []
            for b in batch:
                prefix = f"[{b['folder']}] " if b["folder"] else ""
                tag_suffix = f" ({', '.join(b['tags'])})" if b["tags"] else ""
                date_suffix = f" [{b['added_at'][:10]}]" if b["added_at"] else ""
                lines.append(f"{prefix}{b['title']} — {b['url']}{date_suffix}{tag_suffix}")
            chunks.append(ExtractedChunk(locator=f"Bookmarks {i + 1}–{i + len(batch)}", text="\n".join(lines)))

        dates_list.sort()
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=f"Bookmarks — {path.stem}",
            mime_type="text/html",
            content_type="bookmark",
            source_platform=platform,
            suggested_domain="Bookmarks",
            primary_date=dates_list[0] if dates_list else None,
            primary_date_type="created" if dates_list else None,
            metadata={"bookmark_count": len(entries), "sample_bookmarks": entries[:20]},
            chunks=chunks,
            dates=[ExtractedDate(date_value=d, date_type="created", source="export") for d in dates_list[:300]],
            tags=tags[:300],
        )


class OpmlAndSmsExtractor(BaseExtractor):
    """Parses Workflowy OPML outlines and SMS Backup & Restore XML files."""

    name = "opml_sms_export"
    priority = 18

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        ext = path.suffix.lower()
        head = sniff_bytes.decode("utf-8", errors="ignore").lower()
        if ext == ".opml":
            return True
        if ext == ".xml":
            return "<opml" in head or "<smses" in head
        return False

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = read_bounded_bytes(path)
        root = SafeET.fromstring(raw)
        root_tag = root.tag.rsplit("}", 1)[-1].lower()

        if root_tag == "opml":
            lines: list[str] = []
            title_el = root.find("./head/title")
            title = (title_el.text or "").strip() if title_el is not None and title_el.text else path.stem

            def _walk(node: Any, depth: int = 0) -> None:
                text = (node.attrib.get("text") or "").strip()
                note = (node.attrib.get("_note") or "").strip()
                indent = "  " * depth
                if text:
                    lines.append(f"{indent}- {text}")
                if note:
                    lines.append(f"{indent}  Note: {note}")
                for child in node.findall("outline"):
                    _walk(child, depth + 1)

            body = root.find("body")
            if body is not None:
                for ol in body.findall("outline"):
                    _walk(ol, 0)

            chunks: list[ExtractedChunk] = []
            for i in range(0, len(lines), 50):
                batch = lines[i : i + 50]
                chunks.append(ExtractedChunk(locator=f"Outline lines {i + 1}–{i + len(batch)}", text="\n".join(batch)))

            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="ready",
                title=title,
                mime_type="text/x-opml",
                content_type="note",
                source_platform="workflowy",
                suggested_domain="Knowledge",
                metadata={"outline_items": len(lines)},
                chunks=chunks,
            )

        # SMS Backup & Restore XML (<smses><sms .../></smses>)
        messages: list[str] = []
        dates_list: list[str] = []
        contacts: set[str] = set()
        for sms in root.findall(".//sms"):
            contact = (sms.attrib.get("contact_name") or sms.attrib.get("address") or "Unknown").strip()
            body = (sms.attrib.get("body") or "").strip()
            ts = _iso_from_unix(sms.attrib.get("date"))
            if ts:
                dates_list.append(ts)
            if contact and contact != "(Unknown)":
                contacts.add(contact)
            messages.append(f"[{ts[:16] if ts else 'undated'}] {contact}: {body}")

        chunks = []
        for i in range(0, len(messages), 40):
            batch = messages[i : i + 40]
            chunks.append(ExtractedChunk(locator=f"Messages {i + 1}–{i + len(batch)}", text="\n".join(batch)))

        dates_list.sort()
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            title=f"SMS Backup — {path.stem}",
            mime_type="application/xml",
            content_type="sms_log",
            source_platform="sms_backup",
            suggested_domain="Communication",
            primary_date=dates_list[0] if dates_list else None,
            primary_date_type="published" if dates_list else None,
            metadata={"message_count": len(messages), "contacts": sorted(contacts)[:50]},
            chunks=chunks,
            dates=[ExtractedDate(date_value=d, date_type="published", source="export") for d in dates_list[:300]],
            tags=[ExtractedTag(tag_type="person", value=c, source="export") for c in sorted(contacts)[:100]],
        )
