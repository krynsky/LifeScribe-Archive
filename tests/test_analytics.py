"""Phase 2 analytics accuracy tests against seeded multi-decade fixtures."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from fastapi.testclient import TestClient
from lifescribe.api.app import create_app

from tests.conftest import build_synthetic_vault

HEADERS = {"X-LifeScribe-Request": "1"}


def _wait_job(client: TestClient, job_id: str) -> dict:
    for _ in range(150):
        jr = client.get(f"/api/jobs/{job_id}").json()
        if jr["status"] in ("completed", "failed", "cancelled"):
            return jr
        time.sleep(0.05)
    raise AssertionError("Scan job timed out")


def _seed_multi_decade_vault(root: Path) -> Path:
    build_synthetic_vault(root)
    # Add a 1998 email (1990s decade) and a 2005 email (2000s decade) for multi-decade coverage
    comm = root / "Communication"
    eml_1998 = (
        "From: friend@example.com\r\n"
        "To: me@example.com\r\n"
        "Subject: College Graduation 1998\r\n"
        "Date: Sat, 16 May 1998 10:00:00 -0700\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Congratulations on graduating in 1998!\r\n"
    )
    (comm / "graduation_1998.eml").write_bytes(eml_1998.encode("utf-8"))

    eml_2005 = (
        "From: coworker@example.com\r\n"
        "To: me@example.com\r\n"
        "Subject: Seattle Move 2005\r\n"
        "Date: Mon, 04 Jul 2005 11:30:00 -0700\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Welcome to Seattle! Let's grab coffee near Pike Place.\r\n"
    )
    (comm / "seattle_2005.eml").write_bytes(eml_2005.encode("utf-8"))

    # Add an exact duplicate file copy to test duplicate content_hash detection
    shutil.copy2(root / "Health" / "lab_results.pdf", root / "Misc" / "lab_results_duplicate_copy.pdf")
    return root


def test_all_five_analytics_endpoints_and_cross_filtering(tmp_path: Path) -> None:
    vault = _seed_multi_decade_vault(tmp_path / "vault")
    app = create_app(data_dir=tmp_path / "data")

    with TestClient(app) as client:
        prev = client.post("/api/sources/preview", json={"root_path": str(vault)}, headers=HEADERS).json()
        created = client.post(
            "/api/sources",
            json={
                "name": "Multi-Decade Vault",
                "root_path": str(vault),
                "folder_domain_map": prev["proposed_folder_domain_map"],
                "auto_scan": True,
                "delete_policy": "keep_missing",
            },
            headers=HEADERS,
        ).json()
        job = _wait_job(client, created["job"]["id"])
        assert job["status"] == "completed"

        # Delete one file and re-scan so Archive Health reports a missing item too
        (vault / "Communication" / "reunion_email.eml").unlink()
        rescan = client.post(f"/api/sources/{created['source']['id']}/scan", headers=HEADERS).json()
        assert _wait_job(client, rescan["id"])["status"] == "completed"

        # 1. Overview KPIs
        ov = client.get("/api/analytics/overview").json()
        kpis = ov["kpis"]
        assert kpis["total_items"] >= 18
        assert kpis["min_year"] == 1998
        assert kpis["max_year"] >= 2024
        assert kpis["countries_count"] == 3  # France, Japan, United States of America
        assert kpis["duplicate_groups"] == 1
        assert kpis["duplicate_files"] == 1
        assert kpis["missing_offline_count"] == 1
        assert kpis["unsupported_count"] == 1
        assert len(ov["timeline_sparkline"]) >= 5

        # 2. Viz 1 — Timeline (decade, year, month + cross-filter)
        tl_dec = client.get("/api/analytics/timeline", params={"granularity": "decade"}).json()
        decades = {s["period"]: s for s in tl_dec["series"]}
        assert {"1990s", "2000s", "2010s", "2020s"}.issubset(decades.keys())
        assert decades["1990s"]["communications"] == 1
        assert decades["2000s"]["communications"] == 1
        assert tl_dec["undated_items"] >= 1  # undated docs stay separate from mtime!

        tl_yr = client.get("/api/analytics/timeline", params={"granularity": "year", "domain": "Websites"}).json()
        yr_periods = [s["period"] for s in tl_yr["series"]]
        assert "2019" in yr_periods and "2020" in yr_periods

        tl_mo = client.get("/api/analytics/timeline", params={"granularity": "month", "year_from": 2024, "year_to": 2024}).json()
        assert any(s["period"] == "2024-07" for s in tl_mo["series"])

        # 3. Viz 2 — Travel Map + Year Range filtering + Offline GeoJSON
        mp = client.get("/api/analytics/map").json()
        assert mp["countries_count"] == 3
        assert {c["country"] for c in mp["countries"]} == {"France", "Japan", "United States of America"}
        assert mp["year_bounds"]["min_year"] == 2022
        assert mp["year_bounds"]["max_year"] == 2024
        assert len(mp["pins"]) >= 3

        # Filter map by year 2023 only -> should include Japan (Google Timeline), exclude France (2022) & SF (2024)
        mp_2023 = client.get("/api/analytics/map", params={"year_from": 2023, "year_to": 2023}).json()
        assert [c["country"] for c in mp_2023["countries"]] == ["Japan"]

        # Offline Natural Earth GeoJSON endpoint
        geo_resp = client.get("/api/analytics/world-geojson")
        assert geo_resp.status_code == 200
        assert "FeatureCollection" in geo_resp.text[:200]

        # 4. Viz 3 — Domains & Content Breakdown
        dom = client.get("/api/analytics/domains").json()
        dom_names = {d["domain"] for d in dom["domains"]}
        assert {"Health", "Finance", "Media", "Websites", "Communication", "Misc"}.issubset(dom_names)
        assert any(ct["content_type"] == "blog_post" for ct in dom["content_types"])
        assert any(e["extension"] == ".pdf" for e in dom["extensions"])
        assert len(dom["domains_over_time"]) >= 4

        # 5. Viz 4 — Archive Health & Coverage
        hl = client.get("/api/analytics/health").json()
        assert hl["kpis"]["duplicate_groups"] == 1
        assert hl["kpis"]["reclaimable_bytes"] > 0
        assert len(hl["duplicate_groups"][0]["items"]) == 2
        assert hl["kpis"]["missing_count"] == 1
        assert len(hl["missing_offline_items"]) == 1
        assert hl["kpis"]["unsupported_count"] == 1
        assert hl["unsupported_by_ext"][0]["extension"] == ".qdf"
        assert hl["kpis"]["pdfs_needing_ocr_count"] == 1
        assert hl["pdfs_needing_ocr"][0]["title"] == "scanned_xray_receipt"
        assert hl["kpis"]["unclassified_count"] >= 2

        # 6. Viz 5 — Top Mentions & Yearly Sparklines
        men = client.get("/api/analytics/mentions").json()
        people_names = {p["value"] for p in men["people"]}
        assert {"Alice Rivera", "Bob Rivera", "Maya Lin"}.issubset(people_names)
        alice = next(p for p in men["people"] if p["value"] == "Alice Rivera")
        assert alice["verified"] is False
        assert alice["yearly_trend"] == [{"year": 2024, "count": 1}]

        place_labels = {p["value"] for p in men["places"]}
        assert any("San Francisco" in p for p in place_labels)
        assert any("Paris" in p for p in place_labels)
        assert len(men["keywords"]) > 0
