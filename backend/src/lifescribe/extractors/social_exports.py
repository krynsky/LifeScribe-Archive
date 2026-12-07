"""Phase 4 structured export parsers: Facebook Takeout JSON and X/Twitter Archive JS/JSON."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from lifescribe.extractors.geo import resolve_coordinates
from lifescribe.extractors.text_office import decode_bytes, read_bounded_bytes
from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedLocation,
    ExtractedSubItem,
    ExtractedTag,
    ExtractionResult,
)

_HASHTAG_RE = re.compile(r"(?:^|\s)#([A-Za-z][A-Za-z0-9_-]{1,40})")
_MENTION_RE = re.compile(r"(?:^|\s)@([A-Za-z0-9_]{2,32})")
_YTD_PREFIX_RE = re.compile(r"^\s*window\.YTD\.[A-Za-z0-9_]+\.part\d+\s*=\s*", re.IGNORECASE)
_GRAILBIRD_PREFIX_RE = re.compile(r"^\s*Grailbird\.data\.tweets_[A-Za-z0-9_]+\s*=\s*", re.IGNORECASE)


def fix_facebook_mojibake(text: str) -> str:
    """Repair Facebook Takeout's Latin-1-encoded UTF-8 strings (e.g. '\\u00e2\\u0080\\u0099' -> '’')."""
    if not text:
        return ""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _iso_from_ts(ts: int | float | str | None) -> str | None:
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


def _clean_date(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return _iso_from_ts(raw)
    s = str(raw).strip()
    if not s:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:19]
    if re.match(r"^\d{4}$", s):
        return s
    try:
        dt = parsedate_to_datetime(s)
        return dt.replace(microsecond=0).isoformat()
    except (TypeError, ValueError):
        return None


def _extract_hashtags_and_mentions(text: str) -> list[ExtractedTag]:
    tags: list[ExtractedTag] = []
    for ht in dict.fromkeys(_HASHTAG_RE.findall(text)):
        tags.append(ExtractedTag(tag_type="keyword", value=ht, source="export", verified=False))
    for mn in dict.fromkeys(_MENTION_RE.findall(text)):
        tags.append(ExtractedTag(tag_type="person", value=f"@{mn}", source="export", verified=False))
    return tags


class FacebookExportExtractor(BaseExtractor):
    """Parses Facebook Takeout JSON exports (posts, Messenger threads, and comments) with mojibake repair."""

    name = "facebook_export"
    priority = 18

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        if path.suffix.lower() != ".json":
            return False
        head = sniff_bytes.decode("utf-8", errors="ignore")
        # Messenger thread JSON
        if '"participants"' in head and '"messages"' in head and ('"timestamp_ms"' in head or '"sender_name"' in head):
            return True
        # Facebook posts / comments JSON
        if any(m in head for m in ('"status_updates_v2"', '"posts_v2"', '"comments_v2"')):
            return True
        if '"timestamp"' in head and '"data"' in head and ('"post"' in head or '"attachments"' in head):
            low_name = path.name.lower()
            if "post" in low_name or "facebook" in str(path).lower() or "status" in low_name:
                return True
        return False

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path, limit=64_000_000))
        data = json.loads(raw)

        # Case 1: Facebook Messenger thread JSON
        if isinstance(data, dict) and isinstance(data.get("messages"), list) and "participants" in data:
            thread_title = fix_facebook_mojibake(str(data.get("title") or path.stem))
            participants = [
                fix_facebook_mojibake(str(p.get("name", "")).strip())
                for p in (data.get("participants") or [])
                if isinstance(p, dict) and p.get("name")
            ]
            tags = [
                ExtractedTag(tag_type="person", value=name, source="export", verified=False)
                for name in dict.fromkeys(participants)
                if name
            ]
            msgs = list(reversed(data.get("messages") or []))  # chronological order
            lines: list[str] = []
            dates: list[ExtractedDate] = []
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                sender = fix_facebook_mojibake(str(m.get("sender_name") or "Unknown"))
                content = fix_facebook_mojibake(str(m.get("content") or "")).strip()
                ts = _iso_from_ts(m.get("timestamp_ms"))
                if ts:
                    dates.append(ExtractedDate(date_value=ts, date_type="sent_date", source="export"))
                if content:
                    dt_prefix = ts[:16].replace("T", " ") if ts else ""
                    lines.append(f"[{dt_prefix}] {sender}: {content}")

            chunks: list[ExtractedChunk] = []
            batch_size = 40
            for idx in range(0, len(lines), batch_size):
                batch = lines[idx : idx + batch_size]
                chunks.append(
                    ExtractedChunk(
                        locator=f"Messages {idx + 1}–{idx + len(batch)}",
                        text="\n".join(batch),
                    )
                )
            if not chunks:
                chunks.append(ExtractedChunk(locator="Thread Summary", text=f"Facebook Messenger thread: {thread_title}"))

            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="ready",
                mime_type="application/json",
                content_type="chat_log",
                source_platform="facebook",
                title=f"Facebook Messenger — {thread_title}",
                chunks=chunks,
                dates=dates[:200],
                tags=tags,
                metadata={"message_count": len(msgs), "participants": participants},
            )

        # Case 2: Facebook Posts / Comments JSON
        posts: list[dict[str, Any]] = []
        if isinstance(data, list):
            posts = [p for p in data if isinstance(p, dict)]
        elif isinstance(data, dict):
            for key in ("status_updates_v2", "posts_v2", "comments_v2", "posts"):
                if isinstance(data.get(key), list):
                    posts = [p for p in data[key] if isinstance(p, dict)]
                    break

        sub_items: list[ExtractedSubItem] = []
        all_dates: list[ExtractedDate] = []
        all_locations: list[ExtractedLocation] = []
        summary_lines: list[str] = []

        for idx, post in enumerate(posts[:400]):
            ts = _iso_from_ts(post.get("timestamp"))
            if ts:
                all_dates.append(ExtractedDate(date_value=ts, date_type="published_date", source="export"))
            text_parts: list[str] = []
            title_hint = fix_facebook_mojibake(str(post.get("title") or "")).strip()
            for d in post.get("data") or []:
                if not isinstance(d, dict):
                    continue
                if d.get("post"):
                    text_parts.append(fix_facebook_mojibake(str(d["post"])))
                elif isinstance(d.get("comment"), dict) and d["comment"].get("comment"):
                    text_parts.append(fix_facebook_mojibake(str(d["comment"]["comment"])))

            post_locs: list[ExtractedLocation] = []
            for att in post.get("attachments") or []:
                if not isinstance(att, dict):
                    continue
                for ad in att.get("data") or []:
                    if not isinstance(ad, dict):
                        continue
                    place = ad.get("place")
                    if isinstance(place, dict):
                        coord = place.get("coordinate") or {}
                        lat, lon = coord.get("latitude"), coord.get("longitude")
                        pname = fix_facebook_mojibake(str(place.get("name") or "")).strip()
                        if lat is not None and lon is not None:
                            try:
                                geo = resolve_coordinates(float(lat), float(lon))
                                loc = ExtractedLocation(
                                    latitude=float(lat),
                                    longitude=float(lon),
                                    country=geo.country,
                                    region=geo.region,
                                    city=geo.city,
                                    place_label=pname or geo.place_label,
                                    visited_at=ts,
                                    source="export",
                                    verified=False,
                                )
                                post_locs.append(loc)
                                all_locations.append(loc)
                            except (TypeError, ValueError):
                                pass
                    ext_ctx = ad.get("external_context")
                    if isinstance(ext_ctx, dict) and ext_ctx.get("url"):
                        text_parts.append(f"Link: {ext_ctx['url']}")

            body = "\n".join(p.strip() for p in text_parts if p.strip())
            if not body and not title_hint:
                continue
            post_title = (body[:72].splitlines()[0] if body else title_hint) or f"Facebook Post {idx + 1}"
            tags = _extract_hashtags_and_mentions(body)
            for tag_entry in post.get("tags") or []:
                tname = fix_facebook_mojibake(str(tag_entry.get("name") if isinstance(tag_entry, dict) else tag_entry)).strip()
                if tname:
                    tags.append(ExtractedTag(tag_type="person", value=tname, source="export", verified=False))

            summary_lines.append(f"{ts[:10] if ts else 'Undated'} — {post_title}")
            sub_items.append(
                ExtractedSubItem(
                    sub_id=f"fb:{ts or idx}:{idx}",
                    title=post_title,
                    content_type="social_post",
                    source_platform="facebook",
                    suggested_domain="Social Media",
                    primary_date=ts,
                    primary_date_type="published_date" if ts else None,
                    chunks=[ExtractedChunk(locator="Post", text=body or title_hint)],
                    dates=[ExtractedDate(date_value=ts, date_type="published_date", source="export")] if ts else [],
                    locations=post_locs,
                    tags=tags,
                    metadata={"facebook_title": title_hint},
                )
            )

        summary_text = f"Facebook Export ({len(sub_items)} posts):\n" + "\n".join(summary_lines[:80])
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            mime_type="application/json",
            content_type="social_post",
            source_platform="facebook",
            title=f"Facebook Export — {path.stem}",
            chunks=[ExtractedChunk(locator="Facebook Export Summary", text=summary_text)],
            dates=all_dates[:200],
            locations=all_locations[:200],
            metadata={"post_count": len(sub_items)},
            sub_items=sub_items,
        )


class TwitterExportExtractor(BaseExtractor):
    """Parses X/Twitter archive exports (modern window.YTD.*, legacy 2013 Grailbird.data.tweets_*, or JSON)."""

    name = "twitter_export"
    priority = 19

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        ext = path.suffix.lower()
        if ext not in (".js", ".json"):
            return False
        head = sniff_bytes.decode("utf-8", errors="ignore")
        if _YTD_PREFIX_RE.match(head) or _GRAILBIRD_PREFIX_RE.match(head):
            return True
        if ext == ".json" and '"tweet"' in head and '"full_text"' in head:
            return True
        return False

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        raw = decode_bytes(read_bounded_bytes(path, limit=64_000_000))
        cleaned = _YTD_PREFIX_RE.sub("", raw, count=1)
        cleaned = _GRAILBIRD_PREFIX_RE.sub("", cleaned, count=1).strip()
        if cleaned.endswith(";"):
            cleaned = cleaned[:-1].strip()
        rows = json.loads(cleaned)
        if not isinstance(rows, list):
            raise ValueError("Twitter/X export payload must be a list.")

        sub_items: list[ExtractedSubItem] = []
        all_dates: list[ExtractedDate] = []
        all_locations: list[ExtractedLocation] = []
        summary_lines: list[str] = []

        for idx, entry in enumerate(rows[:2000]):
            if not isinstance(entry, dict):
                continue
            # Support both modern {"tweet": {...}} and 2013 Grailbird bare tweet dicts ({"id_str": ..., "text": ...})
            tw: dict[str, Any] | None = None
            if "tweet" in entry and isinstance(entry["tweet"], dict):
                tw = entry["tweet"]
            elif ("text" in entry or "full_text" in entry) and ("id_str" in entry or "created_at" in entry):
                tw = entry

            if tw is not None:
                tid = str(tw.get("id_str") or tw.get("id") or idx + 1)
                text = str(tw.get("full_text") or tw.get("text") or "").strip()
                dt = _clean_date(tw.get("created_at"))
                if not text:
                    continue
                if dt:
                    all_dates.append(ExtractedDate(date_value=dt, date_type="published_date", source="export"))
                tags = _extract_hashtags_and_mentions(text)
                entities = tw.get("entities") if isinstance(tw.get("entities"), dict) else {}
                for ht in entities.get("hashtags") or []:
                    if isinstance(ht, dict) and ht.get("text"):
                        tags.append(ExtractedTag(tag_type="keyword", value=str(ht["text"]), source="export", verified=False))
                for um in entities.get("user_mentions") or []:
                    if isinstance(um, dict) and um.get("screen_name"):
                        tags.append(
                            ExtractedTag(tag_type="person", value=f"@{um['screen_name']}", source="export", verified=False)
                        )
                # Optional geotag on legacy tweets
                tweet_locs: list[ExtractedLocation] = []
                geo_obj = tw.get("geo")
                if isinstance(geo_obj, dict) and isinstance(geo_obj.get("coordinates"), list) and len(geo_obj["coordinates"]) == 2:
                    try:
                        lat, lon = float(geo_obj["coordinates"][0]), float(geo_obj["coordinates"][1])
                        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                            resolved = resolve_coordinates(lat, lon)
                            loc = ExtractedLocation(
                                latitude=round(lat, 6),
                                longitude=round(lon, 6),
                                country=resolved.country,
                                region=resolved.region,
                                city=resolved.city,
                                place_label=resolved.place_label,
                                visited_at=dt,
                                source="export",
                                verified=False,
                            )
                            tweet_locs.append(loc)
                            all_locations.append(loc)
                    except (TypeError, ValueError):
                        pass

                title = text[:72].splitlines()[0]
                summary_lines.append(f"{dt[:10] if dt else 'Undated'} — {title}")
                sub_items.append(
                    ExtractedSubItem(
                        sub_id=f"tweet:{tid}",
                        title=title,
                        content_type="social_post",
                        source_platform="twitter",
                        suggested_domain="Social Media",
                        primary_date=dt,
                        primary_date_type="published_date" if dt else None,
                        chunks=[ExtractedChunk(locator=f"Tweet {tid}", text=text)],
                        dates=[ExtractedDate(date_value=dt, date_type="published_date", source="export")] if dt else [],
                        locations=tweet_locs,
                        tags=tags,
                        metadata={
                            "tweet_id": tid,
                            "favorite_count": tw.get("favorite_count"),
                            "retweet_count": tw.get("retweet_count"),
                        },
                    )
                )
            elif "like" in entry and isinstance(entry["like"], dict):
                lk = entry["like"]
                tid = str(lk.get("tweetId") or idx + 1)
                text = str(lk.get("fullText") or "").strip()
                if text:
                    summary_lines.append(f"Liked tweet {tid}: {text[:80]}")

        chunks = [
            ExtractedChunk(
                locator="Twitter/X Export Summary",
                text=f"X / Twitter Export ({len(sub_items)} tweets, {len(rows)} total records):\n"
                + "\n".join(summary_lines[:100]),
            )
        ]
        all_dates_sorted = sorted({d.date_value for d in all_dates})
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready",
            mime_type="application/json",
            content_type="social_post",
            source_platform="twitter",
            suggested_domain="Social Media",
            title=f"X / Twitter Archive — {path.stem}",
            primary_date=all_dates_sorted[0] if all_dates_sorted else None,
            primary_date_type="published_date" if all_dates_sorted else None,
            chunks=chunks,
            dates=all_dates[:200],
            locations=all_locations[:200],
            metadata={"record_count": len(rows), "tweet_count": len(sub_items)},
            sub_items=sub_items,
        )
