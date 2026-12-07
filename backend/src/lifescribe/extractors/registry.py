"""Extensible Extractor Registry with format sniffing and legacy binary inventory fallback."""

from __future__ import annotations

import importlib.util
import mimetypes
import shutil
from pathlib import Path
from typing import Any

from lifescribe.extractors.archive_formats import (
    BalsamiqBmprExtractor,
    OutlookMsgExtractor,
    QifFinanceExtractor,
    TrillianLogExtractor,
    VcardExtractor,
    VisioVsdxExtractor,
)
from lifescribe.extractors.geo import GEO_RESOLUTION_NOTE
from lifescribe.extractors.media_metadata import (
    AUDIO_EXTENSIONS,
    PHOTO_EXTENSIONS,
    TRANSCRIPT_EXTENSIONS,
    VIDEO_EXTENSIONS,
    PhotoMetadataExtractor,
    TranscriptExtractor,
    VideoMetadataExtractor,
)
from lifescribe.extractors.outlook_pst import OUTLOOK_EXTENSIONS, OutlookPstExtractor
from lifescribe.extractors.social_exports import (
    FacebookExportExtractor,
    TwitterExportExtractor,
)
from lifescribe.extractors.text_office import TEXT_OFFICE_EXTENSIONS, TextOfficeExtractor
from lifescribe.extractors.types import BaseExtractor, ExtractionResult
from lifescribe.extractors.vault_exports import (
    GoogleTimelineExtractor,
    KmlLocationExtractor,
    NetscapeBookmarksExtractor,
    OpmlAndSmsExtractor,
    WordPressWxrExtractor,
)

LEGACY_CONVERSION_GUIDANCE: dict[str, tuple[str, str, str]] = {
    # ext -> (content_type, source_platform, conversion_guidance)
    ".qdf": ("financial_record", "quicken", "Legacy Quicken database; export QIF/CSV from Quicken to index transactions."),
    ".mdb": ("other", "local_file", "Legacy Microsoft Access database; export tables to CSV/SQLite to index rows."),
    ".accdb": ("other", "local_file", "Microsoft Access database; export tables to CSV/SQLite to index rows."),
    ".qxd": ("document", "local_file", "Legacy QuarkXPress layout; export to PDF to index text."),
    ".doc": ("document", "local_file", "Legacy binary Word (.doc); convert to .docx or PDF via LibreOffice to index text."),
    ".ppt": ("presentation", "local_file", "Legacy binary PowerPoint (.ppt); convert to .pptx or PDF via LibreOffice to index text."),
    ".snag": ("photo", "local_file", "TechSmith Snagit capture; batch-convert to .png in Snagit Editor to index and run Image OCR."),
    ".wpd": ("document", "local_file", "Legacy WordPerfect document; convert to .docx or PDF via LibreOffice."),
    ".pub": ("document", "local_file", "Microsoft Publisher file; export to PDF to index text."),
}


class UnsupportedInventoryExtractor(BaseExtractor):
    """Fallback inventory recorder for unsupported or legacy binary formats without fabricating text."""

    name = "unsupported_inventory"
    priority = 999

    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        return True

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        ext = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ext in AUDIO_EXTENSIONS:
            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="metadata_only",
                mime_type=mime,
                content_type="audio",
                source_platform="local_file",
                warning="Audio file recorded as metadata inventory; run Transcription in Archive Health or Settings to transcribe.",
                metadata={"file_type": ext, "inventory_only": True},
            )
        if ext in LEGACY_CONVERSION_GUIDANCE:
            ctype, platform, guidance = LEGACY_CONVERSION_GUIDANCE[ext]
            return ExtractionResult(
                extractor_name=self.name,
                extraction_status="unsupported",
                mime_type=mime,
                content_type=ctype,
                source_platform=platform,
                warning=guidance,
                metadata={"file_type": ext, "conversion_guidance": guidance, "inventory_only": True},
            )
        return ExtractionResult(
            extractor_name=self.name,
            extraction_status="unsupported",
            mime_type=mime,
            content_type="other",
            source_platform="local_file",
            warning=f"Unsupported file format ({ext or 'no extension'}); recorded in archive inventory without text extraction.",
            metadata={"file_type": ext, "inventory_only": True},
        )


class ExtractorRegistry:
    def __init__(self, extractors: list[BaseExtractor] | None = None) -> None:
        self._extractors: list[BaseExtractor] = []
        defaults: list[BaseExtractor] = extractors if extractors is not None else [
            GoogleTimelineExtractor(),
            KmlLocationExtractor(),
            WordPressWxrExtractor(),
            FacebookExportExtractor(),
            TwitterExportExtractor(),
            OutlookPstExtractor(),
            OutlookMsgExtractor(),
            TrillianLogExtractor(),
            QifFinanceExtractor(),
            VcardExtractor(),
            VisioVsdxExtractor(),
            BalsamiqBmprExtractor(),
            NetscapeBookmarksExtractor(),
            OpmlAndSmsExtractor(),
            PhotoMetadataExtractor(),
            VideoMetadataExtractor(),
            TranscriptExtractor(),
            TextOfficeExtractor(),
            UnsupportedInventoryExtractor(),
        ]
        for ext in defaults:
            self.register(ext)

    def register(self, extractor: BaseExtractor) -> None:
        self._extractors.append(extractor)
        self._extractors.sort(key=lambda e: e.priority)

    @property
    def extractors(self) -> list[BaseExtractor]:
        return list(self._extractors)

    def sniff_bytes(self, path: Path, size: int = 8192) -> bytes:
        try:
            with path.open("rb") as f:
                return f.read(size)
        except OSError:
            return b""

    def select(self, path: Path, sniff: bytes | None = None) -> BaseExtractor:
        sample = self.sniff_bytes(path) if sniff is None else sniff
        for extractor in self._extractors:
            if extractor.can_handle(path, sample):
                return extractor
        return UnsupportedInventoryExtractor()

    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        sample = self.sniff_bytes(path)
        extractor = self.select(path, sample)
        try:
            return extractor.extract(path, use_exiftool=use_exiftool)
        except Exception as exc:
            ext = path.suffix.lower()
            return ExtractionResult(
                extractor_name=extractor.name,
                extraction_status="failed",
                mime_type=mimetypes.guess_type(path.name)[0] or "",
                content_type="other",
                source_platform="local_file",
                warning=f"Extraction failed ({type(exc).__name__}): {exc}",
                metadata={"file_type": ext, "error": str(exc)},
            )


def get_capabilities() -> dict[str, Any]:
    exiftool_path = shutil.which("exiftool")
    tesseract_path = shutil.which("tesseract")
    ffmpeg_path = shutil.which("ffmpeg")
    faster_whisper_available = importlib.util.find_spec("faster_whisper") is not None
    pypdfium2_available = importlib.util.find_spec("pypdfium2") is not None
    pytesseract_available = importlib.util.find_spec("pytesseract") is not None
    pypff_available = importlib.util.find_spec("pypff") is not None
    return {
        "extractors": [
            "google_timeline",
            "kml_location",
            "wordpress_wxr",
            "facebook_export",
            "twitter_export",
            "outlook_pst",
            "outlook_msg",
            "trillian_log",
            "qif_finance",
            "vcard_contacts",
            "visio_vsdx",
            "balsamiq_bmpr",
            "netscape_bookmarks",
            "opml_sms_export",
            "photo_metadata",
            "video_metadata",
            "transcript",
            "text_office",
            "unsupported_inventory",
        ],
        "supported_extensions": sorted(
            TEXT_OFFICE_EXTENSIONS
            | PHOTO_EXTENSIONS
            | VIDEO_EXTENSIONS
            | TRANSCRIPT_EXTENSIONS
            | OUTLOOK_EXTENSIONS
            | {".opml", ".ged", ".js", ".kml", ".qif", ".vcf", ".vsdx", ".bmpr", ".msg"}
        ),
        "outlook_pst_available": pypff_available,
        "exiftool_available": bool(exiftool_path),
        "exiftool_status": (
            f"Available ({exiftool_path})"
            if exiftool_path
            else "Not installed (using Pillow EXIF + defusedxml XMP/MWG-RS + ISO BMFF probe)"
        ),
        "tesseract_available": bool(tesseract_path),
        "pytesseract_available": pytesseract_available,
        "pypdfium2_available": pypdfium2_available,
        "ocr_ready": bool(tesseract_path and pytesseract_available and pypdfium2_available),
        "ocr_status": (
            "Ready (Tesseract + pypdfium2 available)"
            if (tesseract_path and pytesseract_available and pypdfium2_available)
            else "Optional: install Tesseract + `uv sync --extra ocr` to run local OCR on scanned PDFs"
        ),
        "ffmpeg_available": bool(ffmpeg_path),
        "faster_whisper_available": faster_whisper_available,
        "transcription_status": (
            "Local faster-whisper ready"
            if faster_whisper_available
            else "Optional: install `uv sync --extra transcription` or configure a LAN/local Whisper endpoint"
        ),
        "geocoding": GEO_RESOLUTION_NOTE,
        "privacy": "100% local zero-AI core; optional local/LAN Whisper, OCR, Embeddings, and LLM.",
    }
