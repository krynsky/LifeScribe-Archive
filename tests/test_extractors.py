"""Tests for all Phase 1 extractors, MWG-RS face regions, .srt/.vtt transcripts, Vault exports, and offline geo."""

from __future__ import annotations

import json
from pathlib import Path

from lifescribe.extractors.geo import resolve_coordinates
from lifescribe.extractors.registry import ExtractorRegistry

from tests.conftest import (
    create_sample_photo_with_exif_and_xmp,
    create_synthetic_mp4_with_srt,
)


def test_offline_country_and_city_geocoding() -> None:
    sf = resolve_coordinates(37.7749, -122.4194)
    assert sf.country == "United States of America"
    assert sf.city == "San Francisco"
    assert sf.region == "California"

    tokyo = resolve_coordinates(35.6762, 139.6503)
    assert tokyo.country == "Japan"
    assert tokyo.city is not None

    paris = resolve_coordinates(48.8566, 2.3522)
    assert paris.country == "France"
    assert paris.city == "Paris"


def test_photo_exif_gps_and_mwg_rs_face_regions(tmp_path: Path) -> None:
    photo = create_sample_photo_with_exif_and_xmp(tmp_path / "family.jpg", write_sidecar=True)
    reg = ExtractorRegistry()
    res = reg.extract(photo, use_exiftool=False)

    assert res.extractor_name == "photo_metadata"
    assert res.content_type == "photo"
    assert res.extraction_status == "metadata_only"
    assert res.title == "Golden Gate Afternoon"
    assert res.primary_date == "2024-07-14T16:45:00"
    assert res.primary_date_type == "captured"

    # GPS + offline country & city
    assert len(res.locations) == 1
    loc = res.locations[0]
    assert loc.country == "United States of America"
    assert loc.city == "San Francisco"
    assert loc.region == "California"
    assert loc.verified is False

    # MWG-RS Face regions (Type == "Face" only, excluding Focus region!)
    mwg_people = {t.value for t in res.tags if t.tag_type == "person" and t.source == "xmp_mwg_face"}
    assert mwg_people == {"Alice Rivera", "Bob Rivera"}
    assert all(t.verified is False for t in res.tags if t.source == "xmp_mwg_face")

    # IPTC PersonInImage & dc:subject keywords
    iptc_people = {t.value for t in res.tags if t.tag_type == "person" and t.source == "xmp_iptc"}
    assert "Maya Lin" in iptc_people
    keywords = {t.value for t in res.tags if t.tag_type == "keyword"}
    assert {"Travel", "Bridge"}.issubset(keywords)


def test_video_metadata_and_srt_timestamps(tmp_path: Path) -> None:
    vid = create_synthetic_mp4_with_srt(tmp_path / "paris_trip.mp4")
    reg = ExtractorRegistry()
    res = reg.extract(vid, use_exiftool=False)

    assert res.extractor_name == "video_metadata"
    assert res.content_type == "video"
    assert res.extraction_status == "ready"  # because transcript sidecar was indexed!
    assert res.duration_seconds == 125.0
    assert res.primary_date == "2022-09-10T12:00:00"
    assert len(res.locations) == 1
    assert res.locations[0].country == "France"
    assert res.locations[0].city == "Paris"

    # Check timestamped transcript chunks
    timed = [c for c in res.chunks if c.start_time_sec is not None]
    assert len(timed) == 2
    assert timed[0].locator == "00:00:05–00:00:22"
    assert "Notre-Dame" in timed[0].text
    assert timed[1].locator == "00:01:45–00:02:04"
    assert "Eiffel Tower" in timed[1].text


def test_google_timeline_all_three_formats(tmp_path: Path) -> None:
    reg = ExtractorRegistry()

    # Semantic Location History
    sem = tmp_path / "2023_NOVEMBER.json"
    sem.write_text(
        json.dumps(
            {
                "timelineObjects": [
                    {
                        "placeVisit": {
                            "location": {"latitudeE7": 356762000, "longitudeE7": 1396503000, "name": "Shibuya"},
                            "duration": {"startTimestamp": "2023-11-04T09:15:00Z"},
                        }
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    r1 = reg.extract(sem)
    assert r1.extractor_name == "google_timeline"
    assert r1.content_type == "location_history"
    assert r1.source_platform == "google_timeline"
    assert len(r1.locations) == 1
    assert r1.locations[0].country == "Japan"
    assert r1.locations[0].visited_at == "2023-11-04T09:15:00"

    # On-device Timeline.json
    dev = tmp_path / "Timeline.json"
    dev.write_text(
        json.dumps(
            {
                "semanticSegments": [
                    {
                        "startTime": "2024-06-01T10:00:00Z",
                        "visit": {
                            "topCandidate": {
                                "semanticType": "WORK",
                                "placeLocation": {"latLng": "37.7749°, -122.4194°"},
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    r2 = reg.extract(dev)
    assert r2.extractor_name == "google_timeline"
    assert len(r2.locations) == 1
    assert r2.locations[0].city == "San Francisco"

    # Raw Records.json
    rec = tmp_path / "Records.json"
    rec.write_text(
        json.dumps(
            {
                "locations": [
                    {"latitudeE7": 488566000, "longitudeE7": 23522000, "timestamp": "2022-05-01T12:00:00Z"},
                    {"latitudeE7": 488566100, "longitudeE7": 23522100, "timestamp": "2022-05-01T12:01:00Z"},
                ]
            }
        ),
        encoding="utf-8",
    )
    r3 = reg.extract(rec)
    assert r3.extractor_name == "google_timeline"
    assert len(r3.locations) == 1  # deduplicated within same day/5km cell
    assert r3.locations[0].country == "France"


def test_wordpress_wxr_bookmarks_opml_sms_and_office(synthetic_vault: Path, tmp_path: Path) -> None:
    reg = ExtractorRegistry()

    # WordPress WXR
    wxr_res = reg.extract(synthetic_vault / "Websites" / "wordpress_export.xml")
    assert wxr_res.extractor_name == "wordpress_wxr"
    assert wxr_res.source_platform == "wordpress"
    assert len(wxr_res.sub_items) == 2
    rainier = wxr_res.sub_items[0]
    assert rainier.title == "Hiking Mount Rainier"
    assert rainier.content_type == "blog_post"
    assert rainier.primary_date == "2019-08-12T18:20:00"
    assert "marmots" in rainier.chunks[0].text
    assert "alert(1)" not in rainier.chunks[0].text  # script stripped!
    assert {t.value for t in rainier.tags} == {"Outdoors", "Washington"}

    # Bookmarks HTML
    bm_res = reg.extract(synthetic_vault / "Bookmarks" / "delicious_bookmarks.html")
    assert bm_res.extractor_name == "netscape_bookmarks"
    assert bm_res.content_type == "bookmark"
    assert bm_res.source_platform == "delicious"
    assert bm_res.metadata["bookmark_count"] == 2
    assert any("sqlite.org/fts5.html" in c.text for c in bm_res.chunks)

    # PDF with text vs empty scanned PDF
    pdf_ok = reg.extract(synthetic_vault / "Health" / "lab_results.pdf")
    assert pdf_ok.extraction_status == "ready"
    assert "Hemoglobin" in pdf_ok.chunks[0].text

    pdf_empty = reg.extract(synthetic_vault / "Health" / "scanned_xray_receipt.pdf")
    assert pdf_empty.extraction_status == "metadata_only"
    assert pdf_empty.metadata.get("needs_ocr") is True

    # DOCX, XLSX, PPTX, EML
    docx_res = reg.extract(synthetic_vault / "Health" / "kaiser_checkup_2024.docx")
    assert "cholesterol" in docx_res.chunks[0].text
    xlsx_res = reg.extract(synthetic_vault / "Finance" / "household_budget.xlsx")
    assert "Tokyo flights" in xlsx_res.chunks[0].text
    pptx_res = reg.extract(synthetic_vault / "Work" / "architecture_deck.pptx")
    assert "Q4 Architecture Review" in pptx_res.chunks[0].text
    eml_res = reg.extract(synthetic_vault / "Communication" / "reunion_email.eml")
    assert eml_res.content_type == "email"
    assert eml_res.title == "Family Reunion Planning"
    assert "Lake Tahoe" in "\n".join(c.text for c in eml_res.chunks)

    # Unsupported legacy binary (.qdf)
    qdf_res = reg.extract(synthetic_vault / "Finance" / "quicken_2009.qdf")
    assert qdf_res.extraction_status == "unsupported"
    assert qdf_res.source_platform == "quicken"
    assert "Quicken" in qdf_res.warning

    # Workflowy OPML & SMS XML
    opml = tmp_path / "workflowy.opml"
    opml.write_text(
        '<opml version="2.0"><head><title>Ideas</title></head><body><outline text="Projects"><outline text="Build LifeScribe" _note="Phase 1"/></outline></body></opml>',
        encoding="utf-8",
    )
    opml_res = reg.extract(opml)
    assert opml_res.source_platform == "workflowy"
    assert "Build LifeScribe" in opml_res.chunks[0].text

    sms = tmp_path / "sms_backup.xml"
    sms.write_text(
        '<smses count="1"><sms address="5551234" contact_name="Sam" date="1700000000000" body="See you at the airport!"/></smses>',
        encoding="utf-8",
    )
    sms_res = reg.extract(sms)
    assert sms_res.content_type == "sms_log"
    assert sms_res.source_platform == "sms_backup"
    assert "airport" in sms_res.chunks[0].text
