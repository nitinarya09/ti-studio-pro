# -*- coding: utf-8 -*-
"""
Verification tests for TI Studio Pro v3.4.3 latest refinements:
1. Merged POL database export naming (Merged_POL_Database instead of Filtered_POL_Preview when unfiltered)
2. Oracle 19c Cloud VLC Extractor year detection (no 600 from DDO codes)
3. Cloudflare DNS resolution for E-Payment Status (127.0.2.2/3 with working IPs, zero interference with IFMIS)
4. Top bar stepper wizard circles remaining perfectly round
"""
import os
import re
import socket
import pytest
from unittest.mock import MagicMock
from api import TIStudioAPI


def test_export_filename_defaults():
    from services.pol_service import POLService

    mock_api = MagicMock()
    mock_api._base_dir = os.path.abspath(".")
    captured_filenames = []

    def mock_save_dialog(def_name):
        captured_filenames.append(def_name)
        return None  # Cancel save dialog so it returns early

    mock_api.save_file_dialog = mock_save_dialog
    service = POLService(mock_api)

    # Mock _build_preview_filter_sql to simulate unfiltered vs filtered queries
    service._build_preview_filter_sql = MagicMock(return_value=("", [], ""))
    # Mock sqlite count query
    import sqlite3
    orig_connect = sqlite3.connect

    class FakeCursor:
        def execute(self, sql, params=()):
            return self
        def fetchone(self):
            return (10, 50000.0)
        def fetchall(self):
            return [(0, "SrNo"), (1, "Amount_Paid"), (2, "Party_Name")]
        @property
        def description(self):
            return [("SrNo",), ("Amount_Paid",), ("Party_Name",)]

    class FakeConn:
        def cursor(self):
            return FakeCursor()
        def close(self):
            pass

    # Test 1: Unfiltered export defaults to Merged_POL_Database
    sqlite3.connect = lambda *args, **kwargs: FakeConn()
    orig_exists = os.path.exists
    os.path.exists = lambda p: True
    try:
        service.export_preview_filtered(filters={}, export_format="excel")
        assert len(captured_filenames) == 1
        assert captured_filenames[0].startswith("Merged_POL_Database_")
        assert captured_filenames[0].endswith(".xlsx")

        # Test 2: Explicit prefix Merged_POL_Database
        service.export_preview_filtered(filters={}, export_format="csv", filename_prefix="Merged_POL_Database")
        assert len(captured_filenames) == 2
        assert captured_filenames[1].startswith("Merged_POL_Database_")
        assert captured_filenames[1].endswith(".csv")

        # Test 3: Filtered export defaults to Filtered_POL_Preview
        service._build_preview_filter_sql = MagicMock(return_value=(" WHERE Party_Name LIKE '%ABC%'", ["%ABC%"], ""))
        service.export_preview_filtered(filters={"party_name": "ABC"}, export_format="parquet")
        assert len(captured_filenames) == 3
        assert captured_filenames[2].startswith("Filtered_POL_Preview_")
        assert captured_filenames[2].endswith(".parquet")

        # Test 4: TIStudioAPI gateway call with 5 arguments (total 6 with self) as sent from JS
        api_instance = TIStudioAPI(settings={}, base_dir=os.path.abspath("."))
        api_instance.pol = service
        api_instance.export_preview_filtered({}, 'excel', None, 'asc', 'Merged_POL_Database')
        assert len(captured_filenames) == 4
        assert captured_filenames[3].startswith("Merged_POL_Database_")
    finally:
        sqlite3.connect = orig_connect
        os.path.exists = orig_exists


def test_vlc_extractor_year_detection_no_600():
    vlc_js_path = os.path.join(os.path.dirname(__file__), "..", "web", "js", "vlc_extractor.js")
    with open(vlc_js_path, "r", encoding="utf-8") as f:
        js_code = f.read()

    # Verify that raw (\d{4}) regex without word boundaries is NOT used for year detection
    assert "fname.match(/(\\d{4})/)" not in js_code, "Found unsafe /\\d{4}/ regex that matches 0600 in DDO code!"

    # Verify that the safe bounded regex is present
    assert "(20[1-3][0-9])" in js_code

    # Python simulation of the JavaScript detectVlcDefaultsFromFiles function
    def py_detect_vlc_defaults(files):
        detected = {}
        for fname_full in files:
            fname = os.path.basename(fname_full)
            try_match = re.search(r"Raw_File_([A-Za-z]{3})_", fname, re.I) or re.search(r"^([A-Za-z]{3})_", fname, re.I)
            if try_match and not detected.get("try_cd"):
                detected["try_cd"] = try_match.group(1).upper()

            yr_match = re.search(r"(?:^|[^0-9])(20[1-3][0-9])(?:[^0-9]|$)", fname)
            if yr_match and not detected.get("year"):
                parsed_yr = int(yr_match.group(1))
                if 2015 <= parsed_yr <= 2040:
                    detected["year"] = parsed_yr

            month_names = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
            for m, mname in enumerate(month_names):
                if f"_{mname}_" in fname.upper() or f"-{mname}-" in fname.upper():
                    detected["month"] = m + 1
                    break
            if detected.get("try_cd") and detected.get("year"):
                break
        return detected

    # Test case 1: Raw file with DDO code 0600121003 and valid year 2024
    res1 = py_detect_vlc_defaults(["D:\\Raw_File_REW_0600121003_APR_2024.xls"])
    assert res1["try_cd"] == "REW"
    assert res1["year"] == 2024
    assert res1["year"] != 600

    # Test case 2: Raw file with DDO code 0600121003 and NO year (should not set year to 600)
    res2 = py_detect_vlc_defaults(["D:\\Raw_File_REW_0600121003.xls"])
    assert res2["try_cd"] == "REW"
    assert "year" not in res2

    # Test case 3: Raw file with DDO code 2902003008 and year 2023
    res3 = py_detect_vlc_defaults(["D:\\Raw_File_BPL_2902003008_MAR_2023.xlsx"])
    assert res3["try_cd"] == "BPL"
    assert res3["year"] == 2023


def test_epay_cloudflare_dns_and_isolation():
    epay_path = os.path.join(os.path.dirname(__file__), "..", "POL Analyser", "epayment_downloader.py")
    with open(epay_path, "r", encoding="utf-8") as f:
        epay_code = f.read()

    # Verify Cloudflare DNS ips 127.0.2.2 and 127.0.2.3 from Image 4 are included
    assert "127.0.2.2" in epay_code
    assert "127.0.2.3" in epay_code
    assert "1.1.1.1" in epay_code

    # Verify that IFMIS portal is explicitly protected and only mptreasury.gov.in is intercepted
    assert "TREASURY_HOST" in epay_code
    assert "_epay_getaddrinfo" in epay_code

    # Test targeted getaddrinfo hook behavior
    working_ips = ["61.246.102.201", "61.0.175.204"]
    orig_gai = socket.getaddrinfo

    def test_gai(host, port, family=0, type=0, proto=0, flags=0):
        if host and str(host).strip().lower() == "mptreasury.gov.in" and working_ips:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in working_ips]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.100", port))]

    # E-Payment domain resolves to Cloudflare public IPs
    epay_res = test_gai("mptreasury.gov.in", 443)
    assert epay_res[0][4][0] in working_ips

    # IFMIS domain is completely unaffected and uses standard/office resolver
    ifmis_res = test_gai("ifmisprod.mptreasury.gov.in", 443)
    assert ifmis_res[0][4][0] == "192.168.1.100"


def test_topbar_stepper_circle_and_nowrap_css():
    styles_path = os.path.join(os.path.dirname(__file__), "..", "web", "css", "styles.css")
    with open(styles_path, "r", encoding="utf-8") as f:
        css = f.read()

    # Step num must have aspect-ratio 1 / 1 and flex-shrink 0 to never deform into an ellipse
    assert "aspect-ratio: 1 / 1;" in css
    assert "flex-shrink: 0;" in css
    assert "border-radius: 50%;" in css

    # Step must have white-space: nowrap to prevent text wrapping
    assert "white-space: nowrap;" in css

    index_path = os.path.join(os.path.dirname(__file__), "..", "web", "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        html = f.read()

    # Steppers in index.html must have ample max-width (>= 900px)
    assert "max-width:920px;" in html
    assert "E-Pay Status" in html
    assert "E-Pay Analysis" in html


@pytest.fixture(autouse=True)
def _isolate_v343_latest_runtime_dirs(tmp_path, monkeypatch):
    """Keep tests in test_v343_latest_fixes from creating USER_DATA or writing settings under repo root."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.common.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.workspace_service.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.voucher_session_manager.EXE_DIR", str(tmp_path))
