"""Photo/Video metadata-only extractors: EXIF, XMP, MWG-RS face regions, ExifTool, and transcripts."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import struct
import subprocess
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException
from PIL import ExifTags, Image, ImageOps

from lifescribe.extractors.geo import resolve_coordinates
from lifescribe.extractors.text_office import decode_bytes, read_bounded_bytes, safe_json_value
from lifescribe.extractors.types import (
    BaseExtractor,
    ExtractedChunk,
    ExtractedDate,
    ExtractedLocation,
    ExtractedTag,
    ExtractionResult,
)

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".gif", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg"}
TRANSCRIPT_EXTENSIONS = {".srt", ".vtt"}

_EXIF_DT_RE = re.compile(r"^(\d{4}):(\d{2}):(\d{2})(?:\s+(\d{2}):(\d{2}):(\d{2}))?")
_ISO_DT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2}):(\d{2}))?")
_ISO6709_RE = re.compile(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)")
_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_VTT_SHORT_TIME_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})\.(\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})\.(\d{1,3})"
)
_XMP_PACKET_RE = re.compile(rb"<x:xmpmeta\b.*?</x:xmpmeta>|<rdf:RDF\b.*?</rdf:RDF>", re.DOTALL)


def _normalize_datetime(raw: Any) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    m = _EXIF_DT_RE.match(s)
    if m:
        y, mo, d, hh, mm, ss = m.groups()
        if y == "0000":
            return None
        if hh and mm:
            return f"{y}-{mo}-{d}T{hh}:{mm}:{ss or '00'}"
        return f"{y}-{mo}-{d}"
    m2 = _ISO_DT_RE.match(s)
    if m2:
        y, mo, d, hh, mm, ss = m2.groups()
        if y == "0000":
            return None
        if hh and mm:
            return f"{y}-{mo}-{d}T{hh}:{mm}:{ss or '00'}"
        return f"{y}-{mo}-{d}"
    return None


def _local_name(tag_or_attr: str) -> str:
    return tag_or_attr.rsplit("}", 1)[-1]


def _xmp_coord_to_decimal(value: str) -> float | None:
    s = value.strip()
    parts = re.findall(r"-?\d+(?:\.\d+)?", s)
    if not parts:
        return None
    val = float(parts[0])
    if len(parts) > 1:
        val += float(parts[1]) / 60.0
    if len(parts) > 2:
        val += float(parts[2]) / 3600.0
    hemi = s[-1:].upper()
    if hemi in {"S", "W"}:
        val = -abs(val)
    elif hemi in {"N", "E"}:
        val = abs(val)
    return val


def parse_xmp_bytes(data: bytes | str, source_label: str) -> dict[str, Any]:
    """Safely parse XMP XML including MWG-RS face regions, IPTC people, subjects, title/desc, dates, and GPS."""
    raw_bytes = data.encode("utf-8") if isinstance(data, str) else data
    out: dict[str, Any] = {
        "face_regions": [],
        "people_iptc": [],
        "keywords": [],
        "title": None,
        "description": None,
        "dates": [],
        "gps": None,
        "warnings": [],
    }
    try:
        root = SafeET.fromstring(raw_bytes)
    except (DefusedXmlException, SafeET.ParseError, ValueError, TypeError) as exc:
        out["warnings"].append(f"XMP could not be parsed safely ({type(exc).__name__})")
        return out

    gps_lat_raw: str | None = None
    gps_lon_raw: str | None = None

    def _collect_rdf_list_texts(elem: Any) -> list[str]:
        vals: list[str] = []
        for child in elem.iter():
            if _local_name(child.tag) == "li" and child.text and child.text.strip():
                vals.append(child.text.strip())
        if not vals and elem.text and elem.text.strip():
            vals.append(elem.text.strip())
        return vals

    def _parse_mwg_region_element(elem: Any) -> dict[str, Any] | None:
        # Handle both attribute form and child element form (including nested rdf:Description).
        region_type: str | None = None
        region_name: str | None = None
        area: dict[str, str] = {}

        nodes = [elem]
        for child in list(elem):
            if _local_name(child.tag) == "Description":
                nodes.append(child)

        for node in nodes:
            for k, v in node.attrib.items():
                ln = _local_name(k).lower()
                if ln == "type":
                    region_type = v.strip()
                elif ln == "name":
                    region_name = v.strip()
            for child in list(node):
                cln = _local_name(child.tag).lower()
                if cln == "type" and child.text and child.text.strip():
                    region_type = child.text.strip()
                elif cln == "name" and child.text and child.text.strip():
                    region_name = child.text.strip()
                elif cln == "area":
                    for ak, av in child.attrib.items():
                        area[_local_name(ak)] = av.strip()
                    for achild in list(child):
                        if achild.text and achild.text.strip():
                            area[_local_name(achild.tag)] = achild.text.strip()

        if region_name:
            return {
                "name": region_name,
                "type": region_type or "Face",
                "area": area,
                "source": source_label,
                "verified_identity": False,
            }
        return None

    for elem in root.iter():
        ln = _local_name(elem.tag)
        ln_low = ln.lower()

        # Check attributes on every element for common XMP properties
        for attr_k, attr_v in elem.attrib.items():
            aln = _local_name(attr_k)
            aln_low = aln.lower()
            val = attr_v.strip()
            if not val:
                continue
            if aln_low in {"createdate", "datecreated", "datetimeoriginal"}:
                norm_dt = _normalize_datetime(val)
                if norm_dt:
                    out["dates"].append(norm_dt)
            elif aln_low == "gpslatitude":
                gps_lat_raw = val
            elif aln_low == "gpslongitude":
                gps_lon_raw = val
            elif aln_low == "persondisplayname":
                out["people_iptc"].append(val)

        # MWG-RS RegionList
        if ln_low == "regionlist":
            for child in elem.iter():
                if _local_name(child.tag).lower() in {"li", "region"}:
                    reg = _parse_mwg_region_element(child)
                    if reg and reg["type"].lower() == "face":
                        out["face_regions"].append(reg)

        # Microsoft Photo RegionInfo (MPReg)
        elif ln_low in {"persondisplayname"} and elem.text and elem.text.strip():
            out["people_iptc"].append(elem.text.strip())

        # IPTC PersonInImage
        elif ln_low == "personinimage":
            out["people_iptc"].extend(_collect_rdf_list_texts(elem))

        # Keywords / Subjects (dc:subject, digiKam:TagsList, lr:hierarchicalSubject)
        elif ln_low in {"subject", "tagslist", "hierarchicalsubject"}:
            for item in _collect_rdf_list_texts(elem):
                # Hierarchical tags like "Places|Japan|Kyoto" -> keep leaf & full clean form
                parts = [p.strip() for p in re.split(r"[|/]", item) if p.strip()]
                if parts:
                    out["keywords"].append(parts[-1])

        elif ln_low == "title" and not out["title"]:
            texts = _collect_rdf_list_texts(elem)
            if texts:
                out["title"] = texts[0]

        elif ln_low == "description" and not out["description"]:
            # Avoid matching rdf:Description tag itself! Only dc:description
            if "1999/02/22-rdf-syntax-ns" not in elem.tag:
                texts = _collect_rdf_list_texts(elem)
                if texts:
                    out["description"] = texts[0]

        elif ln_low in {"createdate", "datecreated", "datetimeoriginal"} and elem.text and elem.text.strip():
            norm_dt = _normalize_datetime(elem.text.strip())
            if norm_dt:
                out["dates"].append(norm_dt)

        elif ln_low == "gpslatitude" and elem.text and elem.text.strip():
            gps_lat_raw = elem.text.strip()
        elif ln_low == "gpslongitude" and elem.text and elem.text.strip():
            gps_lon_raw = elem.text.strip()

    if gps_lat_raw and gps_lon_raw:
        lat = _xmp_coord_to_decimal(gps_lat_raw)
        lon = _xmp_coord_to_decimal(gps_lon_raw)
        if lat is not None and lon is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            out["gps"] = {"latitude": lat, "longitude": lon, "source": "xmp_gps"}

    return out


def _run_exiftool(path: Path) -> dict[str, Any] | None:
    exe = shutil.which("exiftool")
    if not exe:
        return None
    try:
        res = subprocess.run(
            [exe, "-json", "-n", "-struct", "-G", str(path.resolve())],
            capture_output=True,
            timeout=30,
            check=True,
        )
        rows = json.loads(res.stdout.decode("utf-8", errors="replace"))
        return rows[0] if rows and isinstance(rows[0], dict) else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def find_photo_sidecars(path: Path) -> list[Path]:
    candidates = dict.fromkeys([path.with_suffix(".xmp"), Path(str(path) + ".xmp")])
    return [p for p in candidates if p.is_file()]


def find_video_sidecars(path: Path) -> list[Path]:
    stem = path.with_suffix("")
    candidates = [
        path.with_suffix(".xmp"),
        Path(str(path) + ".xmp"),
        path.with_suffix(".srt"),
        Path(str(path) + ".srt"),
        path.with_suffix(".vtt"),
        Path(str(path) + ".vtt"),
        Path(str(stem) + ".transcript.txt"),
        path.with_suffix(".txt"),
    ]
    return [p for p in dict.fromkeys(candidates) if p.is_file()]


def _format_hms(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hh = total // 3600
    mm = (total % 3600) // 60
    ss = total % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def parse_transcript_file(path: Path) -> list[ExtractedChunk]:
    """Parse .srt, .vtt, or plain .txt transcript into timestamped chunks."""
    ext = path.suffix.lower()
    raw = decode_bytes(read_bounded_bytes(path))
    if ext in {".srt", ".vtt"}:
        return _parse_srt_vtt(raw)
    # Plain text transcript: chunk into readable segments
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return []
    chunks: list[ExtractedChunk] = []
    buf: list[str] = []
    start_ln = 1
    for idx, ln in enumerate(lines, 1):
        if not buf:
            start_ln = idx
        buf.append(ln)
        if sum(len(x) for x in buf) >= 1200:
            chunks.append(ExtractedChunk(locator=f"Transcript lines {start_ln}–{idx}", text="\n".join(buf)))
            buf = []
    if buf:
        chunks.append(ExtractedChunk(locator=f"Transcript lines {start_ln}–{len(lines)}", text="\n".join(buf)))
    return chunks


def _parse_srt_vtt(raw: str, group_seconds: float = 35.0) -> list[ExtractedChunk]:
    """Parse SRT/VTT cues and group adjacent cues into ~35s timestamped chunks."""
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    cues: list[tuple[float, float, str]] = []

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE"):
            continue
        time_idx = None
        start_s = end_s = 0.0
        for i, ln in enumerate(lines[:2]):
            m = _SRT_TIME_RE.search(ln)
            if m:
                h1, m1, s1, ms1, h2, m2, s2, ms2 = m.groups()
                start_s = int(h1) * 3600 + int(m1) * 60 + int(s1) + int(ms1.ljust(3, "0")) / 1000.0
                end_s = int(h2) * 3600 + int(m2) * 60 + int(s2) + int(ms2.ljust(3, "0")) / 1000.0
                time_idx = i
                break
            m2 = _VTT_SHORT_TIME_RE.search(ln)
            if m2:
                h1, m1, s1, ms1, h2, m2_, s2, ms2 = m2.groups()
                start_s = int(h1 or 0) * 3600 + int(m1) * 60 + int(s1) + int(ms1.ljust(3, "0")) / 1000.0
                end_s = int(h2 or 0) * 3600 + int(m2_) * 60 + int(s2) + int(ms2.ljust(3, "0")) / 1000.0
                time_idx = i
                break
        if time_idx is None:
            continue
        text_lines = lines[time_idx + 1 :]
        # Strip simple WebVTT / HTML inline tags like <i> or <c>
        cleaned = re.sub(r"<[^>]+>", "", " ".join(text_lines)).strip()
        if cleaned:
            cues.append((start_s, end_s, cleaned))

    if not cues:
        return []

    chunks: list[ExtractedChunk] = []
    grp_start, grp_end = cues[0][0], cues[0][1]
    grp_texts: list[str] = [cues[0][2]]

    for st, en, txt in cues[1:]:
        if (en - grp_start) <= group_seconds and sum(len(t) for t in grp_texts) < 1000:
            grp_end = max(grp_end, en)
            grp_texts.append(txt)
        else:
            chunks.append(
                ExtractedChunk(
                    locator=f"{_format_hms(grp_start)}–{_format_hms(grp_end)}",
                    text=" ".join(grp_texts),
                    start_time_sec=round(grp_start, 3),
                    end_time_sec=round(grp_end, 3),
                )
            )
            grp_start, grp_end = st, en
            grp_texts = [txt]

    chunks.append(
        ExtractedChunk(
            locator=f"{_format_hms(grp_start)}–{_format_hms(grp_end)}",
            text=" ".join(grp_texts),
            start_time_sec=round(grp_start, 3),
            end_time_sec=round(grp_end, 3),
        )
    )
    return chunks


def _extract_mp4_quicktime_fallback(path: Path) -> dict[str, Any]:
    """Pure-Python lightweight ISO BMFF (MP4/MOV) metadata probe for duration, CreateDate, and ISO6709 GPS."""
    info: dict[str, Any] = {}
    try:
        file_size = path.stat().st_size
        with path.open("rb") as f:
            # Scan top-level boxes for 'moov' (could be at start or end of file)
            pos = 0
            moov_data: bytes | None = None
            while pos + 8 <= file_size:
                f.seek(pos)
                header = f.read(8)
                if len(header) < 8:
                    break
                size, box_type = struct.unpack(">I4s", header)
                header_len = 8
                if size == 1:
                    ext_size = f.read(8)
                    if len(ext_size) < 8:
                        break
                    size = struct.unpack(">Q", ext_size)[0]
                    header_len = 16
                elif size == 0:
                    size = file_size - pos
                if size < header_len:
                    break
                if box_type == b"moov" and size <= 16 * 1024 * 1024:
                    f.seek(pos + header_len)
                    moov_data = f.read(size - header_len)
                    break
                pos += size

        if moov_data:
            # Parse mvhd for creation_time & duration
            mvhd_idx = moov_data.find(b"mvhd")
            if mvhd_idx >= 4:
                body = moov_data[mvhd_idx + 4 :]
                if len(body) >= 24:
                    version = body[0]
                    epoch = datetime(1904, 1, 1, tzinfo=UTC)
                    if version == 0 and len(body) >= 20:
                        ctime, _mtime, timescale, duration = struct.unpack(">IIII", body[4:20])
                    elif version == 1 and len(body) >= 32:
                        ctime, _mtime, timescale, duration = struct.unpack(">QQIQ", body[4:32])
                    else:
                        ctime = timescale = duration = 0
                    if timescale > 0 and duration > 0:
                        info["duration_seconds"] = round(duration / timescale, 2)
                    if ctime > 0:
                        dt = epoch + timedelta(seconds=ctime)
                        if 1970 <= dt.year <= 2100:
                            info["create_date"] = dt.replace(tzinfo=None).isoformat()

            # Look for ISO 6709 location string (e.g. "+37.7749-122.4194/")
            xyz_idx = moov_data.find(b"\xa9xyz")
            if xyz_idx != -1:
                snippet = moov_data[xyz_idx + 4 : xyz_idx + 64].decode("latin-1", errors="ignore")
                m = _ISO6709_RE.search(snippet)
                if m:
                    lat, lon = float(m.group(1)), float(m.group(2))
                    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                        info["gps"] = {"latitude": lat, "longitude": lon, "source": "quicktime_gps"}

            # Embedded XMP packet inside moov/udta
            xm = _XMP_PACKET_RE.search(moov_data)
            if xm:
                info["embedded_xmp"] = xm.group(0)
    except OSError:
        pass
    return info


def compute_photo_media_fingerprint(path: Path) -> str:
    """Compute a fast metadata-invariant pixel fingerprint for photos (survives XMP/EXIF edits and re-wraps)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                w, h = im.size
                small = im.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
                digest = hashlib.sha256()
                digest.update(f"px1:{w}x{h}:".encode("ascii"))
                digest.update(small.tobytes())
                return "px1:" + digest.hexdigest()[:40]
    except Exception:
        return ""


def generate_thumbnail(image_path: Path, dest_path: Path, max_dim: int = 600) -> bool:
    """Create an EXIF-transposed lightweight JPEG thumbnail (max 600px) if not already present."""
    if dest_path.is_file():
        return True
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(image_path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((max_dim, max_dim))
                im.convert("RGB").save(dest_path, format="JPEG", quality=82, optimize=True)
        return True
    except Exception:
        return False


class PhotoMetadataExtractor(BaseExtractor):
    name = "photo_metadata"
    priority = 40

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() in PHOTO_EXTENSIONS

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        ext = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or f"image/{ext.lstrip('.')}"
        notices: list[str] = []
        metadata: dict[str, Any] = {"file_type": ext}
        dates: list[ExtractedDate] = []
        locations: list[ExtractedLocation] = []
        tags: list[ExtractedTag] = []
        xmp_results: list[dict[str, Any]] = []
        gps_candidate: dict[str, Any] | None = None
        title: str | None = None
        found_embedded_xmp = False

        # 1. Pillow EXIF + GPS + embedded XMP
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(path) as img:
                    metadata["width"] = img.width
                    metadata["height"] = img.height
                    metadata["image_format"] = img.format

                    exif = img.getexif()
                    raw_exif = dict(exif)
                    try:
                        raw_exif.update(exif.get_ifd(34665))
                    except (ValueError, TypeError, KeyError, OSError):
                        pass

                    named_exif = {
                        ExifTags.TAGS.get(k, str(k)): safe_json_value(v) for k, v in raw_exif.items() if k != 34853
                    }
                    if named_exif:
                        metadata["exif"] = named_exif
                        for key in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
                            iso = _normalize_datetime(named_exif.get(key))
                            if iso:
                                dates.append(ExtractedDate(date_value=iso, date_type="captured", source="exif"))
                                break

                    # EXIF GPS IFD
                    try:
                        gps = exif.get_ifd(34853)
                        if gps and 2 in gps and 4 in gps:
                            def _dms_to_deg(parts: Any, ref: Any) -> float:
                                deg = float(parts[0]) + float(parts[1]) / 60.0 + float(parts[2]) / 3600.0
                                return -deg if str(safe_json_value(ref)).upper() in {"S", "W"} else deg

                            lat = _dms_to_deg(gps[2], gps.get(1, "N"))
                            lon = _dms_to_deg(gps[4], gps.get(3, "E"))
                            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                                gps_candidate = {"latitude": lat, "longitude": lon, "source": "exif_gps"}
                    except (ValueError, TypeError, ZeroDivisionError, IndexError):
                        notices.append("Invalid EXIF GPS coordinates")

                    # Embedded XMP from Pillow info dict
                    for key, val in img.info.items():
                        if "xmp" in key.lower() and isinstance(val, (str, bytes)):
                            xmp_results.append(parse_xmp_bytes(val, f"embedded:{key}"))
                            found_embedded_xmp = True
        except Exception as exc:
            notices.append(f"Image header read warning ({type(exc).__name__})")

        # 1b. Raw embedded XMP packet fallback (runs OUTSIDE Image.open so HEIC / RAW / tail XMP still parse!)
        if not found_embedded_xmp:
            try:
                file_size = path.stat().st_size
                with path.open("rb") as raw_f:
                    head = raw_f.read(512 * 1024)
                    xm = _XMP_PACKET_RE.search(head)
                    if not xm and file_size > 512 * 1024:
                        raw_f.seek(max(0, file_size - 512 * 1024))
                        tail = raw_f.read(512 * 1024)
                        xm = _XMP_PACKET_RE.search(tail)
                    if xm:
                        xmp_results.append(parse_xmp_bytes(xm.group(0), "embedded:xmp"))
            except OSError:
                pass

        # 2. Adjacent .xmp sidecars
        for sidecar in find_photo_sidecars(path):
            try:
                xmp_results.append(parse_xmp_bytes(read_bounded_bytes(sidecar), f"sidecar:{sidecar.name}"))
            except (OSError, ValueError) as exc:
                notices.append(f"Sidecar {sidecar.name} skipped ({type(exc).__name__})")

        # Consolidate XMP results
        all_face_regions: list[dict[str, Any]] = []
        for xr in xmp_results:
            notices.extend(xr["warnings"])
            if xr["title"] and not title:
                title = xr["title"]
            if xr["description"] and "description" not in metadata:
                metadata["description"] = xr["description"]
            for reg in xr["face_regions"]:
                all_face_regions.append(reg)
                tags.append(ExtractedTag(tag_type="person", value=reg["name"], source="xmp_mwg_face", verified=False))
            for person in xr["people_iptc"]:
                tags.append(ExtractedTag(tag_type="person", value=person, source="xmp_iptc", verified=False))
            for kw in xr["keywords"]:
                tags.append(ExtractedTag(tag_type="keyword", value=kw, source="xmp_iptc", verified=False))
            for dt_val in xr["dates"]:
                if not any(d.date_value == dt_val for d in dates):
                    dates.append(ExtractedDate(date_value=dt_val, date_type="captured", source="xmp"))
            if not gps_candidate and xr["gps"]:
                gps_candidate = xr["gps"]

        # 3. Optional ExifTool enrichment
        if use_exiftool:
            et = _run_exiftool(path)
            if et:
                metadata["exiftool_used"] = True
                # MWG-RS RegionInfo via ExifTool -struct
                region_info = et.get("XMP:RegionInfo") or et.get("XMP-mwg-rs:RegionInfo")
                if isinstance(region_info, dict):
                    rlist = region_info.get("RegionList") or []
                    if isinstance(rlist, dict):
                        rlist = [rlist]
                    for reg in rlist:
                        if isinstance(reg, dict) and str(reg.get("Type", "Face")).lower() == "face" and reg.get("Name"):
                            name = str(reg["Name"]).strip()
                            all_face_regions.append(
                                {"name": name, "type": "Face", "area": reg.get("Area", {}), "source": "exiftool"}
                            )
                            tags.append(
                                ExtractedTag(tag_type="person", value=name, source="xmp_mwg_face", verified=False)
                            )
                # PersonInImage
                for k, v in et.items():
                    kl = k.rsplit(":", 1)[-1].lower()
                    if kl == "personinimage":
                        vals = v if isinstance(v, list) else [v]
                        for p in vals:
                            if str(p).strip():
                                tags.append(
                                    ExtractedTag(tag_type="person", value=str(p).strip(), source="xmp_iptc", verified=False)
                                )
                    elif kl in {"subject", "keywords"}:
                        vals = v if isinstance(v, list) else [v]
                        for kw in vals:
                            if str(kw).strip():
                                tags.append(
                                    ExtractedTag(tag_type="keyword", value=str(kw).strip(), source="xmp_iptc", verified=False)
                                )
                if not dates:
                    for key in ("EXIF:DateTimeOriginal", "XMP:DateCreated", "XMP:CreateDate"):
                        iso = _normalize_datetime(et.get(key))
                        if iso:
                            dates.append(ExtractedDate(date_value=iso, date_type="captured", source="exif"))
                            break
                if not gps_candidate:
                    lat_val = et.get("Composite:GPSLatitude") or et.get("EXIF:GPSLatitude") or et.get("XMP:GPSLatitude")
                    lon_val = et.get("Composite:GPSLongitude") or et.get("EXIF:GPSLongitude") or et.get("XMP:GPSLongitude")
                    try:
                        if lat_val is not None and lon_val is not None:
                            lat_f, lon_f = float(lat_val), float(lon_val)
                            if -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0:
                                gps_candidate = {"latitude": lat_f, "longitude": lon_f, "source": "exif_gps"}
                    except (ValueError, TypeError):
                        pass

        if all_face_regions:
            metadata["face_regions"] = all_face_regions

        # 4. Offline country + city geocoding
        if gps_candidate:
            geo = resolve_coordinates(gps_candidate["latitude"], gps_candidate["longitude"])
            metadata["gps"] = {
                **gps_candidate,
                "country": geo.country,
                "region": geo.region,
                "city": geo.city,
                "place_label": geo.place_label,
                "resolution_note": geo.resolution_note,
            }
            locations.append(
                ExtractedLocation(
                    latitude=gps_candidate["latitude"],
                    longitude=gps_candidate["longitude"],
                    country=geo.country,
                    region=geo.region,
                    city=geo.city,
                    place_label=geo.place_label,
                    visited_at=dates[0].date_value if dates else None,
                    source=gps_candidate["source"],
                    verified=False,
                )
            )

        # Build concise metadata summary chunk for FTS5 search
        summary_lines = [f"Photo: {title or path.stem}"]
        if dates:
            summary_lines.append(f"Captured: {dates[0].date_value}")
        exif_dict = metadata.get("exif") or {}
        cam = " ".join(filter(None, [str(exif_dict.get("Make", "")).strip(), str(exif_dict.get("Model", "")).strip()]))
        if cam:
            summary_lines.append(f"Camera: {cam}")
        if locations and locations[0].place_label:
            summary_lines.append(f"Location (GPS): {locations[0].place_label}")
        if metadata.get("description"):
            summary_lines.append(f"Description: {metadata['description']}")
        people_names = list(dict.fromkeys(t.value for t in tags if t.tag_type == "person"))
        if people_names:
            summary_lines.append(f"People (unverified XMP/MWG): {', '.join(people_names)}")
        kw_names = list(dict.fromkeys(t.value for t in tags if t.tag_type == "keyword"))
        if kw_names:
            summary_lines.append(f"Keywords: {', '.join(kw_names)}")

        chunks = [ExtractedChunk(locator="Metadata", text="\n".join(summary_lines))]
        source_platform = "camera_exif" if exif_dict else "local_file"

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="metadata_only",
            title=title,
            mime_type=mime,
            content_type="photo",
            source_platform=source_platform,
            primary_date=dates[0].date_value if dates else None,
            primary_date_type="captured" if dates else None,
            warning="; ".join(dict.fromkeys(notices)),
            metadata=metadata,
            chunks=chunks,
            dates=dates,
            locations=locations,
            tags=tags,
        )


class VideoMetadataExtractor(BaseExtractor):
    name = "video_metadata"
    priority = 42

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() in VIDEO_EXTENSIONS

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        ext = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or f"video/{ext.lstrip('.')}"
        notices: list[str] = []
        metadata: dict[str, Any] = {"file_type": ext}
        dates: list[ExtractedDate] = []
        locations: list[ExtractedLocation] = []
        tags: list[ExtractedTag] = []
        chunks: list[ExtractedChunk] = []
        duration: float | None = None
        gps_candidate: dict[str, Any] | None = None
        title: str | None = None

        # 1. Optional ExifTool (preferred for full QuickTime/XMP video metadata)
        et = _run_exiftool(path) if use_exiftool else None
        if et:
            metadata["exiftool_used"] = True
            for key in ("QuickTime:CreateDate", "QuickTime:MediaCreateDate", "XMP:CreateDate", "Matroska:DateTimeOriginal"):
                iso = _normalize_datetime(et.get(key))
                if iso:
                    dates.append(ExtractedDate(date_value=iso, date_type="captured", source="exif"))
                    break
            dur_raw = et.get("QuickTime:Duration") or et.get("Composite:Duration") or et.get("Matroska:Duration")
            try:
                if dur_raw is not None:
                    duration = round(float(dur_raw), 2)
            except (ValueError, TypeError):
                pass
            loc_iso = et.get("Keys:LocationISO6709") or et.get("QuickTime:GPSCoordinates")
            if isinstance(loc_iso, str):
                m = _ISO6709_RE.search(loc_iso)
                if m:
                    gps_candidate = {"latitude": float(m.group(1)), "longitude": float(m.group(2)), "source": "quicktime_gps"}
            if not gps_candidate:
                lat_val = et.get("Composite:GPSLatitude") or et.get("QuickTime:GPSLatitude")
                lon_val = et.get("Composite:GPSLongitude") or et.get("QuickTime:GPSLongitude")
                try:
                    if lat_val is not None and lon_val is not None:
                        gps_candidate = {"latitude": float(lat_val), "longitude": float(lon_val), "source": "quicktime_gps"}
                except (ValueError, TypeError):
                    pass
            for k, v in et.items():
                kl = k.rsplit(":", 1)[-1].lower()
                if kl in {"subject", "keywords"}:
                    for kw in (v if isinstance(v, list) else [v]):
                        if str(kw).strip():
                            tags.append(ExtractedTag(tag_type="keyword", value=str(kw).strip(), source="xmp_iptc"))
                elif kl == "personinimage":
                    for p in (v if isinstance(v, list) else [v]):
                        if str(p).strip():
                            tags.append(ExtractedTag(tag_type="person", value=str(p).strip(), source="xmp_iptc"))
        else:
            # Pure-Python ISO BMFF fallback for MP4/MOV/M4V
            if ext in {".mp4", ".mov", ".m4v"}:
                fb = _extract_mp4_quicktime_fallback(path)
                if fb.get("duration_seconds"):
                    duration = fb["duration_seconds"]
                if fb.get("create_date"):
                    dates.append(ExtractedDate(date_value=fb["create_date"], date_type="captured", source="exif"))
                if fb.get("gps"):
                    gps_candidate = fb["gps"]
                if fb.get("embedded_xmp"):
                    xr = parse_xmp_bytes(fb["embedded_xmp"], "embedded:xmp")
                    for kw in xr["keywords"]:
                        tags.append(ExtractedTag(tag_type="keyword", value=kw, source="xmp_iptc"))
                    for reg in xr["face_regions"]:
                        tags.append(ExtractedTag(tag_type="person", value=reg["name"], source="xmp_mwg_face"))
            if not shutil.which("exiftool"):
                notices.append("ExifTool not installed; video metadata uses lightweight container probe")

        # 2. Adjacent sidecars (.xmp, .srt, .vtt, .transcript.txt, .txt)
        attached_sidecars: list[str] = []
        has_transcript = False
        for sidecar in find_video_sidecars(path):
            sext = sidecar.suffix.lower()
            attached_sidecars.append(sidecar.name)
            if sext == ".xmp":
                xr = parse_xmp_bytes(read_bounded_bytes(sidecar), f"sidecar:{sidecar.name}")
                if xr["title"] and not title:
                    title = xr["title"]
                for reg in xr["face_regions"]:
                    tags.append(ExtractedTag(tag_type="person", value=reg["name"], source="xmp_mwg_face"))
                for p in xr["people_iptc"]:
                    tags.append(ExtractedTag(tag_type="person", value=p, source="xmp_iptc"))
                for kw in xr["keywords"]:
                    tags.append(ExtractedTag(tag_type="keyword", value=kw, source="xmp_iptc"))
                for dt_val in xr["dates"]:
                    if not any(d.date_value == dt_val for d in dates):
                        dates.append(ExtractedDate(date_value=dt_val, date_type="captured", source="xmp"))
                if not gps_candidate and xr["gps"]:
                    gps_candidate = xr["gps"]
            elif sext in {".srt", ".vtt", ".txt"}:
                try:
                    t_chunks = parse_transcript_file(sidecar)
                    if t_chunks:
                        chunks.extend(t_chunks)
                        has_transcript = True
                except (OSError, ValueError) as exc:
                    notices.append(f"Transcript sidecar {sidecar.name} failed ({type(exc).__name__})")

        if attached_sidecars:
            metadata["sidecars"] = attached_sidecars
        metadata["has_transcript"] = has_transcript

        if gps_candidate:
            geo = resolve_coordinates(gps_candidate["latitude"], gps_candidate["longitude"])
            metadata["gps"] = {
                **gps_candidate,
                "country": geo.country,
                "region": geo.region,
                "city": geo.city,
                "place_label": geo.place_label,
                "resolution_note": geo.resolution_note,
            }
            locations.append(
                ExtractedLocation(
                    latitude=gps_candidate["latitude"],
                    longitude=gps_candidate["longitude"],
                    country=geo.country,
                    region=geo.region,
                    city=geo.city,
                    place_label=geo.place_label,
                    visited_at=dates[0].date_value if dates else None,
                    source=gps_candidate["source"],
                    verified=False,
                )
            )

        summary_lines = [f"Video: {title or path.stem}"]
        if dates:
            summary_lines.append(f"Captured: {dates[0].date_value}")
        if duration is not None:
            summary_lines.append(f"Duration: {_format_hms(duration)}")
        if locations and locations[0].place_label:
            summary_lines.append(f"Location (GPS): {locations[0].place_label}")
        if has_transcript:
            summary_lines.append("Transcript: Attached sidecar indexed with timestamps")

        chunks.insert(0, ExtractedChunk(locator="Metadata", text="\n".join(summary_lines)))

        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready" if has_transcript else "metadata_only",
            title=title,
            mime_type=mime,
            content_type="video",
            source_platform="camera_exif" if dates or gps_candidate else "local_file",
            primary_date=dates[0].date_value if dates else None,
            primary_date_type="captured" if dates else None,
            duration_seconds=duration,
            warning="; ".join(dict.fromkeys(notices)),
            metadata=metadata,
            chunks=chunks,
            dates=dates,
            locations=locations,
            tags=tags,
        )


class TranscriptExtractor(BaseExtractor):
    name = "transcript"
    priority = 45

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return path.suffix.lower() in TRANSCRIPT_EXTENSIONS

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        chunks = parse_transcript_file(path)
        duration = max((c.end_time_sec for c in chunks if c.end_time_sec is not None), default=None)
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="ready" if chunks else "metadata_only",
            mime_type="text/vtt" if path.suffix.lower() == ".vtt" else "application/x-subrip",
            content_type="transcript",
            source_platform="local_file",
            duration_seconds=duration,
            metadata={"file_type": path.suffix.lower(), "cue_chunks": len(chunks)},
            chunks=chunks,
        )
