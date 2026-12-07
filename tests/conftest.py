"""Shared synthetic fixture builders for Phase 1 tests."""

from __future__ import annotations

import json
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfWriter


def create_minimal_pdf(path: Path, text: str | None = None) -> Path:
    """Create a valid PDF (with or without embedded text to test OCR-needed detection)."""
    writer = PdfWriter()
    if text:
        # Build a tiny valid PDF page with a Helvetica text stream
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        page = writer.add_blank_page(width=612, height=792)
        font_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_ref = writer._add_object(font_dict)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    else:
        writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/Title": path.stem, "/CreationDate": "D:20230515103000Z"})
    with path.open("wb") as f:
        writer.write(f)
    return path


def create_sample_photo_with_exif_and_xmp(path: Path, *, write_sidecar: bool = True) -> Path:
    """Create a real JPEG with EXIF DateTimeOriginal + San Francisco GPS + optional MWG-RS XMP sidecar."""
    img = Image.new("RGB", (320, 240), color=(42, 120, 142))
    exif = Image.Exif()
    exif[271] = "Fujifilm"  # Make
    exif[272] = "X-T5"  # Model
    exif[306] = "2024:07:14 16:45:00"  # DateTime
    exif[36867] = "2024:07:14 16:45:00"  # DateTimeOriginal
    # GPS IFD (34853): San Francisco (37.7749 N, 122.4194 W)
    gps_ifd = {
        1: "N",
        2: (37.0, 46.0, 29.64),
        3: "W",
        4: (122.0, 25.0, 9.84),
    }
    exif[34853] = gps_ifd
    img.save(path, format="JPEG", exif=exif.tobytes())

    if write_sidecar:
        xmp_xml = """<?xml version="1.0" encoding="UTF-8"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
          xmlns:dc="http://purl.org/dc/elements/1.1/"
          xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"
          xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#"
          xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">
  <rdf:Description rdf:about="">
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">Golden Gate Afternoon</rdf:li></rdf:Alt></dc:title>
   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">Walk across Crissy Field with family</rdf:li></rdf:Alt></dc:description>
   <dc:subject>
    <rdf:Bag>
     <rdf:li>Travel</rdf:li>
     <rdf:li>Bridge</rdf:li>
    </rdf:Bag>
   </dc:subject>
   <Iptc4xmpExt:PersonInImage>
    <rdf:Bag>
     <rdf:li>Maya Lin</rdf:li>
    </rdf:Bag>
   </Iptc4xmpExt:PersonInImage>
   <mwg-rs:Regions rdf:parseType="Resource">
    <mwg-rs:RegionList>
     <rdf:Bag>
      <rdf:li rdf:parseType="Resource">
       <mwg-rs:Name>Alice Rivera</mwg-rs:Name>
       <mwg-rs:Type>Face</mwg-rs:Type>
       <mwg-rs:Area stArea:x="0.45" stArea:y="0.35" stArea:w="0.18" stArea:h="0.22" stArea:unit="normalized"/>
      </rdf:li>
      <rdf:li>
       <rdf:Description mwg-rs:Name="Bob Rivera" mwg-rs:Type="Face"/>
      </rdf:li>
      <rdf:li>
       <rdf:Description mwg-rs:Name="Golden Gate Bridge" mwg-rs:Type="Focus"/>
      </rdf:li>
     </rdf:Bag>
    </mwg-rs:RegionList>
   </mwg-rs:Regions>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
"""
        path.with_suffix(".xmp").write_text(xmp_xml, encoding="utf-8")
    return path


def create_synthetic_mp4_with_srt(path: Path) -> Path:
    """Create a tiny valid ISO BMFF MP4 container (ftyp + moov/mvhd + ©xyz GPS) + adjacent .srt transcript."""
    # Creation time: 2022-09-10 12:00:00 UTC in QuickTime epoch (seconds since 1904-01-01)
    qt_epoch = datetime(1904, 1, 1, tzinfo=UTC)
    target_dt = datetime(2022, 9, 10, 12, 0, 0, tzinfo=UTC)
    ctime = int((target_dt - qt_epoch).total_seconds())
    timescale = 1000
    duration = 125_000  # 125 seconds

    ftyp = struct.pack(">I4s4sI4s", 20, b"ftyp", b"isom", 512, b"isom")
    # mvhd v0 body: version(1) + flags(3) + ctime(4) + mtime(4) + timescale(4) + duration(4) + rest(80)
    mvhd_body = struct.pack(">B3sIIII", 0, b"\x00\x00\x00", ctime, ctime, timescale, duration) + (b"\x00" * 80)
    mvhd = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    # QuickTime ISO 6709 GPS atom inside udta: Paris (48.8566 N, 2.3522 E)
    gps_str = b"+48.8566+002.3522/"
    xyz_atom = struct.pack(">I4sHH", 12 + len(gps_str), b"\xa9xyz", len(gps_str), 0x15C7) + gps_str
    udta = struct.pack(">I4s", 8 + len(xyz_atom), b"udta") + xyz_atom
    moov_payload = mvhd + udta
    moov = struct.pack(">I4s", 8 + len(moov_payload), b"moov") + moov_payload
    path.write_bytes(ftyp + moov)

    srt = """1
00:00:05,000 --> 00:00:12,500
Welcome to our Paris walking tour along the Seine.

2
00:00:13,000 --> 00:00:22,000
We stopped at a small bakery near Notre-Dame for fresh croissants.

3
00:01:45,000 --> 00:02:04,500
Sunset view from Trocadero looking toward the Eiffel Tower.
"""
    path.with_suffix(".srt").write_text(srt, encoding="utf-8")
    return path


def build_synthetic_vault(root: Path) -> Path:
    """Create a realistic miniature Vault directory covering all Phase 1 extractors and domains."""
    root.mkdir(parents=True, exist_ok=True)

    # 1. Health folder (DOCX + PDF with text + scanned empty PDF)
    health = root / "Health"
    health.mkdir()
    doc = Document()
    doc.core_properties.title = "Annual Checkup Notes"
    doc.core_properties.created = datetime(2024, 3, 20, 9, 30, 0)
    doc.add_paragraph("Kaiser Permanente blood panel showed normal cholesterol and vitamin D.")
    doc.save(health / "kaiser_checkup_2024.docx")
    create_minimal_pdf(health / "lab_results.pdf", "Hemoglobin A1C 5.2 percent normal range")
    create_minimal_pdf(health / "scanned_xray_receipt.pdf", text=None)

    # 2. Finance folder (XLSX + legacy unsupported .qdf)
    finance = root / "Finance"
    finance.mkdir()
    wb = Workbook()
    ws = wb.active
    ws.title = "Budget2024"
    ws.append(["Category", "Amount", "Notes"])
    ws.append(["Travel", 2450, "Tokyo flights"])
    ws.append(["Groceries", 620, "Monthly market"])
    wb.save(finance / "household_budget.xlsx")
    (finance / "quicken_2009.qdf").write_bytes(b"QDF_BINARY_HEADER\x00\x01\x02\x03")

    # 3. Media folder (Photo with EXIF+XMP MWG-RS faces + Video with .srt transcript)
    media = root / "Media"
    media.mkdir()
    create_sample_photo_with_exif_and_xmp(media / "sf_bridge.jpg", write_sidecar=True)
    create_synthetic_mp4_with_srt(media / "paris_walk.mp4")

    # 4. Location folder (Google Semantic Location History JSON)
    location = root / "Location"
    location.mkdir()
    timeline_data = {
        "timelineObjects": [
            {
                "placeVisit": {
                    "location": {
                        "latitudeE7": 356762000,
                        "longitudeE7": 1396503000,
                        "name": "Shibuya Crossing",
                        "address": "Shibuya, Tokyo, Japan",
                    },
                    "duration": {
                        "startTimestamp": "2023-11-04T09:15:00Z",
                        "endTimestamp": "2023-11-04T11:00:00Z",
                    },
                }
            },
            {
                "placeVisit": {
                    "location": {
                        "latitudeE7": 350116000,
                        "longitudeE7": 1357681000,
                        "name": "Kyoto Station",
                    },
                    "duration": {
                        "startTimestamp": "2023-11-06T14:30:00Z",
                    },
                }
            },
        ]
    }
    (location / "2023_NOVEMBER.json").write_text(json.dumps(timeline_data, indent=2), encoding="utf-8")

    # 5. Websites folder (WordPress WXR XML)
    websites = root / "Websites"
    websites.mkdir()
    wxr = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:wp="http://wordpress.org/export/1.2/">
  <channel>
    <title>Personal Journal Blog</title>
    <link>https://example.org/blog</link>
    <wp:wxr_version>1.2</wp:wxr_version>
    <item>
      <title>Hiking Mount Rainier</title>
      <link>https://example.org/blog/rainier</link>
      <wp:post_id>101</wp:post_id>
      <wp:post_type>post</wp:post_type>
      <wp:status>publish</wp:status>
      <wp:post_date>2019-08-12 18:20:00</wp:post_date>
      <category domain="category"><![CDATA[Outdoors]]></category>
      <category domain="post_tag"><![CDATA[Washington]]></category>
      <content:encoded><![CDATA[<p>Started early at Paradise trailhead and spotted marmots near Panorama Point.</p><script>alert(1)</script>]]></content:encoded>
    </item>
    <item>
      <title>Sourdough Bread Notes</title>
      <link>https://example.org/blog/sourdough</link>
      <wp:post_id>102</wp:post_id>
      <wp:post_type>post</wp:post_type>
      <wp:status>publish</wp:status>
      <wp:post_date>2020-04-05 08:10:00</wp:post_date>
      <category domain="category"><![CDATA[Cooking]]></category>
      <content:encoded><![CDATA[<p>75 percent hydration country loaf with overnight cold fermentation.</p>]]></content:encoded>
    </item>
  </channel>
</rss>
"""
    (websites / "wordpress_export.xml").write_text(wxr, encoding="utf-8")

    # 6. Bookmarks folder (Netscape/Delicious HTML)
    bookmarks = root / "Bookmarks"
    bookmarks.mkdir()
    bm_html = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>Bookmarks</TITLE>
<H1>Bookmarks</H1>
<DL><p>
  <DT><H3 ADD_DATE="1600000000">Research</H3>
  <DL><p>
    <DT><A HREF="https://sqlite.org/fts5.html" ADD_DATE="1672531200" TAGS="sqlite,search">SQLite FTS5 Guide</A>
    <DT><A HREF="https://fastapi.tiangolo.com/" ADD_DATE="1680000000" TAGS="python,api">FastAPI Docs</A>
  </DL><p>
</DL><p>
"""
    (bookmarks / "delicious_bookmarks.html").write_text(bm_html, encoding="utf-8")

    # 7. Communication folder (EML)
    comm = root / "Communication"
    comm.mkdir()
    eml = (
        "From: alice@example.com\r\n"
        "To: me@example.com\r\n"
        "Subject: Family Reunion Planning\r\n"
        "Date: Tue, 15 Jun 2021 14:22:00 -0700\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Let's reserve the cabin at Lake Tahoe for August 2021.\r\n"
    )
    (comm / "reunion_email.eml").write_bytes(eml.encode("utf-8"))

    # 8. Misc folder (catch-all items for triage & saved rules)
    misc = root / "Misc"
    misc.mkdir()
    (misc / "kaiser_dental_invoice.txt").write_text(
        "Invoice for dental cleaning at Kaiser Clinic. Total paid $145.", encoding="utf-8"
    )
    (misc / "random_note.md").write_text("# Idea\nBuild a woodworking bench this autumn.", encoding="utf-8")

    # 9. Work folder (PPTX)
    work = root / "Work"
    work.mkdir()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Q4 Architecture Review"
    slide.placeholders[1].text = "Migration roadmap and reliability metrics."
    prs.save(work / "architecture_deck.pptx")

    return root


@pytest.fixture()
def synthetic_vault(tmp_path: Path) -> Path:
    return build_synthetic_vault(tmp_path / "vault")
