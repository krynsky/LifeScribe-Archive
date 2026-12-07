"""Tests for Outlook .pst/.ost archive extraction, batched sub-item persistence, FTS5 search, and cascade cleanup."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from lifescribe.config import resolve_storage_config
from lifescribe.db.connection import Database
from lifescribe.db.repositories.items import ItemsRepository
from lifescribe.db.repositories.sources import SourcesRepository
from lifescribe.extractors import outlook_pst
from lifescribe.extractors.registry import ExtractorRegistry, get_capabilities
from lifescribe.ingest.scanner import ScanManager


class _FakeEntry:
    def __init__(self, entry_type: int, value: str) -> None:
        self._entry_type = entry_type
        self._value = value

    def get_entry_type(self) -> int:
        return self._entry_type

    def get_data_as_string(self) -> str:
        return self._value

    def get_data(self) -> bytes:
        return self._value.encode("utf-8")


class _FakeRecordSet:
    def __init__(self, entries: list[_FakeEntry]) -> None:
        self._entries = entries

    def get_number_of_entries(self) -> int:
        return len(self._entries)

    def get_entry(self, idx: int) -> _FakeEntry:
        return self._entries[idx]


class _FakeAttachment:
    def __init__(self, name: str, size: int = 1024) -> None:
        self._name = name
        self._size = size

    def get_long_filename(self) -> str:
        return self._name

    def get_size(self) -> int:
        return self._size

    def get_number_of_record_sets(self) -> int:
        return 0


class _FakeMessage:
    def __init__(
        self,
        *,
        identifier: int,
        subject: str = "",
        sender_name: str = "",
        headers: str = "",
        plain: bytes | str | None = None,
        html: bytes | str | None = None,
        rtf: bytes | str | None = None,
        submit_time: datetime | None = None,
        delivery_time: datetime | None = None,
        msg_class: str = "IPM.Note",
        display_to: str = "",
        attachments: list[_FakeAttachment] | None = None,
        corrupt: bool = False,
    ) -> None:
        self._id = identifier
        self._subject = subject
        self._sender_name = sender_name
        self._headers = headers
        self._plain = plain
        self._html = html
        self._rtf = rtf
        self._submit_time = submit_time
        self._delivery_time = delivery_time
        self._attachments = attachments or []
        self._corrupt = corrupt
        entries = [_FakeEntry(outlook_pst._PR_MESSAGE_CLASS, msg_class)]
        if display_to:
            entries.append(_FakeEntry(outlook_pst._PR_DISPLAY_TO, display_to))
        self._record_sets = [_FakeRecordSet(entries)]

    def get_identifier(self) -> int:
        if self._corrupt:
            raise OSError("Corrupted MAPI node")
        return self._id

    def get_subject(self) -> str:
        if self._corrupt:
            raise OSError("Corrupted subject")
        return self._subject

    def get_sender_name(self) -> str:
        return self._sender_name

    def get_transport_headers(self) -> str:
        return self._headers

    def get_plain_text_body(self) -> bytes | str | None:
        return self._plain

    def get_html_body(self) -> bytes | str | None:
        return self._html

    def get_rtf_body(self) -> bytes | str | None:
        return self._rtf

    def get_client_submit_time(self) -> datetime | None:
        return self._submit_time

    def get_delivery_time(self) -> datetime | None:
        return self._delivery_time

    def get_creation_time(self) -> datetime | None:
        return self._delivery_time

    def get_number_of_attachments(self) -> int:
        return len(self._attachments)

    def get_attachment(self, idx: int) -> _FakeAttachment:
        return self._attachments[idx]

    def get_number_of_record_sets(self) -> int:
        return len(self._record_sets)

    def get_record_set(self, idx: int) -> _FakeRecordSet:
        return self._record_sets[idx]


class _FakeFolder:
    def __init__(
        self,
        name: str,
        messages: list[_FakeMessage] | None = None,
        subfolders: list[_FakeFolder] | None = None,
    ) -> None:
        self._name = name
        self._messages = messages or []
        self._subfolders = subfolders or []

    def get_name(self) -> str:
        return self._name

    def get_number_of_sub_messages(self) -> int:
        return len(self._messages)

    def get_sub_message(self, idx: int) -> _FakeMessage:
        msg = self._messages[idx]
        if msg._corrupt:
            raise OSError("Simulated corrupt message")
        return msg

    def get_number_of_sub_folders(self) -> int:
        return len(self._subfolders)

    def get_sub_folder(self, idx: int) -> _FakeFolder:
        return self._subfolders[idx]


def _make_fake_pypff(root_folder: _FakeFolder) -> Any:
    class _FakeFile:
        def open(self, _path: str) -> None:
            pass

        def get_encryption_type(self) -> int:
            return 1

        def get_root_folder(self) -> _FakeFolder:
            return root_folder

        def close(self) -> None:
            pass

    class _FakeModule:
        file = _FakeFile

    return _FakeModule


def test_outlook_pst_capabilities_and_corrupt_file_graceful_failure(tmp_path: Path) -> None:
    caps = get_capabilities()
    assert caps["outlook_pst_available"] is True
    assert ".pst" in caps["supported_extensions"]
    assert ".ost" in caps["supported_extensions"]
    assert "outlook_pst" in caps["extractors"]

    # Real pypff handles invalid/corrupt .pst and .ost gracefully without crashing
    reg = ExtractorRegistry()
    for fname in ("broken.pst", "broken.ost"):
        f = tmp_path / fname
        f.write_bytes(b"not a real pst file")
        res = reg.extract(f)
        assert res.extractor_name == "outlook_pst"
        assert res.extraction_status == "failed"
        assert res.source_platform == "outlook"
        assert "Could not open Outlook archive" in res.warning


def test_outlook_pst_and_ost_extraction_batch_indexing_search_and_cascade_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = _FakeFolder(
        "Inbox",
        messages=[
            _FakeMessage(
                identifier=101,
                subject="Kyoto Autumn Flights",
                sender_name="Maya Lin",
                headers="From: Maya Lin <maya@example.com>\r\nTo: Alex Rivera <alex@example.com>\r\nDate: Fri, 12 Oct 2018 08:30:00 +0000\r\n",
                plain=b"Booked our direct flight to Osaka for the Kyoto trip!",
                submit_time=datetime(2018, 10, 12, 8, 30, 0),
                attachments=[_FakeAttachment("kyoto_itinerary_2018.pdf", 85_000)],
            ),
            _FakeMessage(
                identifier=102,
                subject="HTML Newsletter Receipt",
                sender_name="Billing Team",
                html=b"<html><body><h1>Receipt</h1><p>Thank you for renewing your climbing gym membership.</p></body></html>",
                delivery_time=datetime(2019, 3, 5, 14, 15, 0),
                display_to="Alex Rivera",
            ),
            _FakeMessage(
                identifier=103,
                subject="Corrupt Entry",
                corrupt=True,
            ),
        ],
    )
    calendar = _FakeFolder(
        "Calendar",
        messages=[
            _FakeMessage(
                identifier=201,
                subject="Dentist Checkup",
                rtf=r"{\rtf1\ansi Annual cleaning at downtown dental clinic.\par Bring insurance card.}",
                submit_time=datetime(2020, 6, 1, 9, 0, 0),
                msg_class="IPM.Appointment",
            )
        ],
    )
    noise_folder = _FakeFolder(
        "Quick Step Settings",
        messages=[_FakeMessage(identifier=999, subject="Internal Metadata", plain="should be skipped")],
    )
    root = _FakeFolder("Top of Personal Folders", subfolders=[inbox, calendar, noise_folder])
    monkeypatch.setattr(outlook_pst, "_pypff_module", lambda: _make_fake_pypff(root))

    mail_dir = tmp_path / "OutlookMail"
    mail_dir.mkdir()
    pst_file = (mail_dir / "archive_2018_2020.pst").resolve()
    pst_file.write_bytes(b"!BDN" + b"\x00" * 64)
    ost_file = (mail_dir / "cached_mailbox.ost").resolve()
    ost_file.write_bytes(b"!BDN" + b"\x01" * 64)

    storage = resolve_storage_config(explicit_data_dir=tmp_path / "data")
    storage.ensure_layout()
    db = Database(storage.db_path)
    sources_repo = SourcesRepository(db)
    items_repo = ItemsRepository(db)
    scanner = ScanManager(storage, db)

    try:
        src = sources_repo.create(name="Outlook Archives", root_path=str(mail_dir), delete_policy="auto_delete")
        job = scanner.scan_source_sync(src["id"])
        assert job["status"] == "completed"
        assert job["payload"]["added"] == 2
        # Each archive has 3 valid messages (corrupt entry & Quick Step Settings skipped) -> 6 sub_items total
        assert job["payload"]["sub_items"] == 6

        pst_parent = items_repo.get_by_source_and_path(src["id"], str(pst_file))
        assert pst_parent is not None
        assert pst_parent["domain"] == "Communication"
        assert pst_parent["source_platform"] == "outlook"
        assert pst_parent["content_type"] == "email"
        assert "Skipped 1 unreadable" in pst_parent["warning"]

        # Search child emails via FTS5: plain body, attachment filename, HTML body, and RTF calendar note!
        hit_flight = items_repo.search_items(q="kyoto_itinerary_2018")
        assert hit_flight["total"] == 2  # once in .pst, once in .ost
        assert hit_flight["items"][0]["title"] == "Kyoto Autumn Flights"
        assert hit_flight["items"][0]["primary_date"] == "2018-10-12T08:30:00"
        assert any(t["value"] == "Maya Lin" and t["tag_type"] == "person" for t in hit_flight["items"][0]["tags"])

        hit_html = items_repo.search_items(q="climbing gym membership")
        assert hit_html["total"] == 2

        hit_cal = items_repo.search_items(q="downtown dental clinic")
        assert hit_cal["total"] == 2
        assert hit_cal["items"][0]["content_type"] == "note"

        # Noise folder was skipped
        assert items_repo.search_items(q="Internal Metadata")["total"] == 0

        # Deleting the .ost file under auto_delete removes parent AND all 3 child items + FTS5 entries!
        ost_file.unlink()
        job_del = scanner.scan_source_sync(src["id"])
        assert job_del["payload"]["deleted"] == 1
        assert items_repo.search_items(q="kyoto_itinerary_2018")["total"] == 1
    finally:
        scanner.close()
