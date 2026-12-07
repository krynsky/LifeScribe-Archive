"""Shared extractor dataclasses and base interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ExtractedChunk:
    locator: str
    text: str
    start_time_sec: float | None = None
    end_time_sec: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "text": self.text,
            "start_time_sec": self.start_time_sec,
            "end_time_sec": self.end_time_sec,
        }


@dataclass
class ExtractedDate:
    date_value: str
    date_type: str = "document_date"  # 'captured' | 'published' | 'created' | 'document_date' | 'trip_start' | 'trip_end'
    source: str = "document"  # 'exif' | 'xmp' | 'document' | 'export' | 'manual'

    def to_dict(self) -> dict[str, Any]:
        return {
            "date_value": self.date_value,
            "date_type": self.date_type,
            "source": self.source,
        }


@dataclass
class ExtractedLocation:
    latitude: float | None = None
    longitude: float | None = None
    country: str | None = None
    region: str | None = None
    city: str | None = None
    place_label: str | None = None
    visited_at: str | None = None
    source: str = "exif_gps"  # 'exif_gps' | 'xmp_gps' | 'quicktime_gps' | 'google_timeline' | 'manual'
    verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "country": self.country,
            "region": self.region,
            "city": self.city,
            "place_label": self.place_label,
            "visited_at": self.visited_at,
            "source": self.source,
            "verified": self.verified,
        }


@dataclass
class ExtractedTag:
    tag_type: str  # 'person' | 'place' | 'keyword' | 'topic' | 'category'
    value: str
    source: str  # 'xmp_mwg_face' | 'xmp_iptc' | 'exif' | 'export' | 'folder_rule' | 'custom_rule' | 'manual'
    verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag_type": self.tag_type,
            "value": self.value,
            "source": self.source,
            "verified": self.verified,
        }


@dataclass
class ExtractedSubItem:
    """A child record extracted from an export bundle (e.g., a WordPress post in a WXR XML file)."""

    sub_id: str
    title: str
    content_type: str
    source_platform: str
    suggested_domain: str | None = None
    primary_date: str | None = None
    primary_date_type: str | None = None
    chunks: list[ExtractedChunk] = field(default_factory=list)
    dates: list[ExtractedDate] = field(default_factory=list)
    locations: list[ExtractedLocation] = field(default_factory=list)
    tags: list[ExtractedTag] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    extraction_status: str = "ready"
    warning: str = ""


@dataclass
class ExtractionResult:
    extractor_name: str
    extraction_status: str = "ready"  # 'ready' | 'partial' | 'metadata_only' | 'unsupported' | 'failed'
    title: str | None = None
    mime_type: str = ""
    content_type: str | None = None
    source_platform: str | None = None
    suggested_domain: str | None = None
    primary_date: str | None = None
    primary_date_type: str | None = None
    duration_seconds: float | None = None
    warning: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    chunks: list[ExtractedChunk] = field(default_factory=list)
    dates: list[ExtractedDate] = field(default_factory=list)
    locations: list[ExtractedLocation] = field(default_factory=list)
    tags: list[ExtractedTag] = field(default_factory=list)
    sub_items: list[ExtractedSubItem] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return sum(len(c.text.split()) for c in self.chunks)


class BaseExtractor(ABC):
    name: str = "base"
    priority: int = 100  # Lower runs first

    @abstractmethod
    def can_handle(self, path: Path, sniff_bytes: bytes) -> bool:
        """Return True if this extractor handles the given file."""

    @abstractmethod
    def extract(self, path: Path, *, use_exiftool: bool = True) -> ExtractionResult:
        """Extract structured metadata, dates, locations, tags, and searchable chunks."""
