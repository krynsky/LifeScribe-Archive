"""Tests for all Tier 1 native extractors (Trillian, 2013 Twitter JS, KML, QIF, VCF, VSDX, BMPR, Outlook MSG, xlsm, gdoc, prt, sql, bas, HTML sniff)."""

from __future__ import annotations

import json
import sqlite3
import sys
import types
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from lifescribe.extractors.archive_formats import OLE2_MAGIC
from lifescribe.extractors.registry import ExtractorRegistry, get_capabilities
from openpyxl import Workbook


def test_twitter_2013_grailbird_js_and_ignore_non_tweet_js(tmp_path: Path) -> None:
    reg = ExtractorRegistry()

    tweet_js = tmp_path / "2007_02.js"
    tweet_js.write_text(
        'Grailbird.data.tweets_2007_02 = [\n'
        '  {"id_str": "5737286", "created_at": "Tue Feb 27 22:08:55 +0000 2007", '
        '"text": "Off to play some #basketball with @alex in San Francisco", '
        '"geo": {"type": "Point", "coordinates": [37.7749, -122.4194]}, '
        '"entities": {"hashtags": [{"text": "basketball"}], "user_mentions": [{"screen_name": "alex"}]}}\n'
        "];\n",
        encoding="utf-8",
    )
    res = reg.extract(tweet_js)
    assert res.extractor_name == "twitter_export"
    assert res.extraction_status == "ready"
    assert len(res.sub_items) == 1
    sub = res.sub_items[0]
    assert sub.primary_date is not None and sub.primary_date.startswith("2007-02-27")
    assert any(t.value == "basketball" and t.tag_type == "keyword" for t in sub.tags)
    assert any(t.value == "@alex" and t.tag_type == "person" for t in sub.tags)
    assert len(sub.locations) == 1
    assert sub.locations[0].country == "United States of America"

    # Regular viewer JS should NOT be claimed by TwitterExportExtractor
    ui_js = tmp_path / "application.min.js"
    ui_js.write_text("function bootstrap(){return 1;}", encoding="utf-8")
    assert reg.select(ui_js).name == "unsupported_inventory"


def test_kml_google_latitude_track_and_placemarks(tmp_path: Path) -> None:
    reg = ExtractorRegistry()
    kml = tmp_path / "latitude.kml"
    kml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2">\n'
        "<Document><name>Location history from 03/02/2013 to 04/01/2013</name>\n"
        "<Placemark><gx:Track>\n"
        "<when>2013-03-02T10:15:00-08:00</when>\n"
        "<when>2013-03-10T14:20:00+09:00</when>\n"
        "<gx:coord>-122.4194 37.7749 0</gx:coord>\n"
        "<gx:coord>139.6917 35.6895 0</gx:coord>\n"
        "</gx:Track></Placemark>\n"
        "<Placemark><name>Eiffel Tower</name><Point><coordinates>2.2945,48.8584,0</coordinates></Point></Placemark>\n"
        "</Document></kml>",
        encoding="utf-8",
    )
    res = reg.extract(kml)
    assert res.extractor_name == "kml_location"
    assert res.content_type == "location_history"
    assert res.suggested_domain == "Location"
    assert res.title == "Location history from 03/02/2013 to 04/01/2013"
    countries = {loc.country for loc in res.locations}
    assert {"United States of America", "Japan", "France"}.issubset(countries)
    assert res.primary_date is not None and res.primary_date.startswith("2013-03-02")


def test_trillian_log_and_generic_log_fallback(tmp_path: Path) -> None:
    reg = ExtractorRegistry()
    aim_dir = tmp_path / "Trillian" / "logs" / "AIM"
    aim_dir.mkdir(parents=True)
    chat = aim_dir / "BuddyOne.log"
    chat.write_text(
        "Session Start (me_user:BuddyOne): Fri Jun 10 14:34:03 2005\n"
        "BuddyOne: Hey are we still on for hiking tomorrow?\n"
        "me_user: Yes! Meet at 8am.\n",
        encoding="utf-8-sig",
    )
    res = reg.extract(chat)
    assert res.extractor_name == "trillian_log"
    assert res.content_type == "chat_log"
    assert res.source_platform == "trillian"
    assert res.suggested_domain == "Communication"
    assert res.primary_date == "2005-06-10T14:34:03"
    people = {t.value for t in res.tags if t.tag_type == "person"}
    assert {"me_user", "BuddyOne"}.issubset(people)
    assert any("hiking tomorrow" in c.text for c in res.chunks)

    # Generic non-Trillian .log falls through cleanly to text_office
    err_log = tmp_path / "ERROR.LOG"
    err_log.write_text("18 Sep 92 18:00:12 FATAL ERROR #42 Disk full\n", encoding="utf-8")
    res_err = reg.extract(err_log)
    assert res_err.extractor_name == "text_office"
    assert any("Disk full" in c.text for c in res_err.chunks)


def test_qif_vcf_vsdx_bmpr_and_quick_text_formats(tmp_path: Path) -> None:
    reg = ExtractorRegistry()

    # 1. QIF
    qif = tmp_path / "checking.qif"
    qif.write_text("!Type:Bank\nD03/15'99\nT-125.50\nPWhole Foods\nLGroceries\nMWeekly shopping\n^\n", encoding="utf-8")
    r_qif = reg.extract(qif)
    assert r_qif.extractor_name == "qif_finance"
    assert r_qif.content_type == "financial_record"
    assert r_qif.suggested_domain == "Finance"
    assert r_qif.primary_date == "1999-03-15"
    assert any("Whole Foods" in c.text and "-125.50" in c.text for c in r_qif.chunks)

    # 2. VCF
    vcf = tmp_path / "Phones.vcf"
    vcf.write_text(
        "BEGIN:VCARD\nVERSION:3.0\nFN:Jane Doe\nORG:Acme Labs\nitem1.TEL:+15551234567\nitem1.X-ABLabel:Google Voice\nEND:VCARD\n",
        encoding="utf-8",
    )
    r_vcf = reg.extract(vcf)
    assert r_vcf.extractor_name == "vcard_contacts"
    assert any(t.value == "Jane Doe" and t.tag_type == "person" for t in r_vcf.tags)
    assert any("+15551234567" in c.text for c in r_vcf.chunks)

    # 3. VSDX
    vsdx = tmp_path / "flow.vsdx"
    with zipfile.ZipFile(vsdx, "w") as zf:
        zf.writestr(
            "visio/pages/_rels/pages.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="page1.xml"/></Relationships>',
        )
        zf.writestr(
            "visio/pages/pages.xml",
            '<Pages xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<Page NameU="Checkout Flow"><Rel r:id="rId1"/></Page></Pages>',
        )
        zf.writestr(
            "visio/pages/page1.xml",
            "<PageContents><Shapes><Shape><Text>Customer Cart</Text></Shape><Shape><Text>Payment Gateway</Text></Shape></Shapes></PageContents>",
        )
    r_vsdx = reg.extract(vsdx)
    assert r_vsdx.extractor_name == "visio_vsdx"
    assert r_vsdx.chunks[0].locator == "Visio · Checkout Flow"
    assert "Customer Cart" in r_vsdx.chunks[0].text and "Payment Gateway" in r_vsdx.chunks[0].text

    # 4. BMPR (SQLite Balsamiq project)
    bmpr = tmp_path / "wireframes.bmpr"
    con = sqlite3.connect(bmpr)
    con.execute("CREATE TABLE RESOURCES (ID TEXT, BRANCHID TEXT, ATTRIBUTES TEXT, DATA TEXT)")
    con.execute(
        "INSERT INTO RESOURCES VALUES (?, ?, ?, ?)",
        (
            "r1",
            "Master",
            json.dumps({"name": "Checkout Screen", "notes": "Approve by Friday", "mimeType": "text/vnd.balsamiq.bmml"}),
            json.dumps({"mockup": {"controls": {"control": [{"properties": {"text": "Submit%20Order"}}]}}}),
        ),
    )
    con.commit()
    con.close()
    r_bmpr = reg.extract(bmpr)
    assert r_bmpr.extractor_name == "balsamiq_bmpr"
    assert r_bmpr.chunks[0].locator == "Wireframe · Checkout Screen"
    assert "Submit Order" in r_bmpr.chunks[0].text and "Approve by Friday" in r_bmpr.chunks[0].text

    # 5. XLSM, GDOC, PRT, SQL, BAS, and HTML-sniffed Posterous post
    xlsm = tmp_path / "tracker.xlsm"
    wb = Workbook()
    ws = wb.active
    ws.title = "Stores"
    ws.append(["Store", "City"])
    ws.append(["Rainbow HQ", "San Clemente"])
    wb.save(xlsm)
    r_xlsm = reg.extract(xlsm)
    assert r_xlsm.extractor_name == "text_office"
    assert r_xlsm.content_type == "spreadsheet"
    assert any("San Clemente" in c.text for c in r_xlsm.chunks)

    gdoc = tmp_path / "plan.gdoc"
    gdoc.write_text(json.dumps({"url": "https://docs.google.com/open?id=abc123", "email": "user@example.com"}), encoding="utf-8")
    r_gdoc = reg.extract(gdoc)
    assert r_gdoc.content_type == "bookmark"
    assert r_gdoc.metadata["url"] == "https://docs.google.com/open?id=abc123"

    prt = tmp_path / "REPORT.PRT"
    prt.write_text("Date:03/06/95 Report #4845 Inventory Total: 1200\n", encoding="utf-8")
    assert any("Inventory Total" in c.text for c in reg.extract(prt).chunks)

    sql_f = tmp_path / "query.sql"
    sql_f.write_text("SELECT customer_id FROM orders WHERE mixed_totes = 1;\n", encoding="utf-8")
    assert any("mixed_totes" in c.text for c in reg.extract(sql_f).chunks)

    bas_f = tmp_path / "CONVERT.BAS"
    bas_f.write_text('10 PRINT "HELLO ARCHIVE"\n', encoding="utf-8")
    assert any("HELLO ARCHIVE" in c.text for c in reg.extract(bas_f).chunks)

    posterous = tmp_path / "Well%20well%20well.%20Whatdowehavehere"
    posterous.write_text("<!DOCTYPE html><html><head><title>Posterous Memory</title></head><body><p>Found a classic post!</p></body></html>", encoding="utf-8")
    r_post = reg.extract(posterous)
    assert r_post.extractor_name == "text_office"
    assert r_post.content_type == "web_archive"
    assert r_post.title == "Posterous Memory"
    assert any("classic post" in c.text for c in r_post.chunks)


def test_outlook_msg_ole2_check_and_extraction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reg = ExtractorRegistry()

    # Non-OLE2 .msg (like ICQ 2063396.msg) must NOT be claimed by OutlookMsgExtractor
    icq_msg = tmp_path / "2063396.msg"
    icq_msg.write_bytes(b"ICQ_BINARY_BLOB_NOT_OLE2")
    assert reg.select(icq_msg).name == "unsupported_inventory"

    # OLE2 Outlook .msg routes to OutlookMsgExtractor
    fake_msg = tmp_path / "quote.msg"
    fake_msg.write_bytes(OLE2_MAGIC + b"\x00" * 64)
    assert reg.select(fake_msg).name == "outlook_msg"

    class _FakeAtt:
        longFilename = "spec_sheet.pdf"

    class _FakeMsgObj:
        def __init__(self, _path: str) -> None:
            self.subject = "Custom Part Quote Request"
            self.sender = "Alice <alice@caplugs.com>"
            self.to = "Mark <mark@example.com>"
            self.cc = ""
            self.date = datetime(2021, 5, 18, 11, 30, 0)
            self.body = "Please review the attached custom molding quote."
            self.attachments = [_FakeAtt()]

        def close(self) -> None:
            pass

    fake_mod = types.SimpleNamespace(Message=_FakeMsgObj)
    monkeypatch.setitem(sys.modules, "extract_msg", fake_mod)

    res = reg.extract(fake_msg)
    assert res.extractor_name == "outlook_msg"
    assert res.content_type == "email"
    assert res.source_platform == "outlook"
    assert res.suggested_domain == "Communication"
    assert res.title == "Custom Part Quote Request"
    assert res.primary_date == "2021-05-18T11:30:00"
    assert any("spec_sheet.pdf" in c.text and "custom molding quote" in c.text for c in res.chunks)
    assert any(t.value == "Alice" and t.tag_type == "person" for t in res.tags)

    caps = get_capabilities()
    for ext in (".kml", ".qif", ".vcf", ".vsdx", ".bmpr", ".msg", ".xlsm", ".gdoc", ".log", ".prt"):
        assert ext in caps["supported_extensions"]
