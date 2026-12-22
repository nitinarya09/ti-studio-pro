# -*- coding: utf-8 -*-
"""Hermetic tests for Flag 6 Party_Name retention and VLC stats delivery in preview/API."""
import sqlite3
import pytest

import merge_logic
from flag_6 import run_analysis_flag6
from api import TIStudioAPI


@pytest.fixture
def synthetic_flag6_vlc_db(tmp_path, monkeypatch):
    """Build an isolated SQLite DB containing Flag 6 FVC rows and VLC enrichment columns."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Bill_Type TEXT,
            Amount_Paid REAL,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            Major_Head TEXT,
            DDO_Code TEXT,
            Treasury TEXT,
            Year TEXT,
            Month TEXT,
            VLC_VOU_NO TEXT,
            VLC_AMOUNT REAL,
            VLC_DHCD TEXT,
            VLC_SHCD TEXT,
            VLC_MONTH TEXT,
            VLC_YEAR TEXT
        )
        """
    )
    rows = [
        ("1122334455", "RAMESH KUMAR", "FVC Bill", 19800.0, "VCH001", "15/01/2026", "2055", "DDO101", "0100", "2025-26", "01", "VCH001", 19800.0, "31", "0101", "01", "2026"),
        ("1122334455", "RAMESH KUMAR", "FVC Bill", 19750.0, "VCH002", "16/01/2026", "2055", "DDO101", "0100", "2025-26", "01", "VCH002", 19750.0, "31", "0101", "01", "2026"),
        ("9988776655", "SURESH VERMA", "FVC Bill", 19900.0, "VCH003", "18/01/2026", "2055", "DDO102", "0100", "2025-26", "01", "VCH003", 19900.0, "31", "0101", "01", "2026"),
        ("5544332211", "ANITA SHARMA", "FVC Bill", 49500.0, "VCH004", "19/01/2026", "2055", "DDO103", "0100", "2025-26", "01", "VCH004", 49500.0, "31", "0101", "01", "2026"),
        ("7777888899", "CONTROL PAYEE", "Pay Bill", 25000.0, "VCH005", "20/01/2026", "2055", "DDO104", "0100", "2025-26", "01", None, None, None, None, None, None),
    ]
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    return db_path


def test_flag_6_party_name_retention(synthetic_flag6_vlc_db):
    """Verify Flag 6 retains non-empty Party Name in summary and Party_Name in detail."""
    res = run_analysis_flag6(str(synthetic_flag6_vlc_db), "ddo_payments")
    assert res["error"] is None
    assert res["total_cases"] == 3

    summary_df = res["flagged_df"]
    detail_df = res["detail_df"]
    assert "Party Name" in summary_df.columns
    assert "Party_Name" in detail_df.columns

    summary_names = {str(x).strip() for x in summary_df["Party Name"]}
    detail_names = {str(x).strip() for x in detail_df["Party_Name"]}
    assert {"RAMESH KUMAR", "SURESH VERMA", "ANITA SHARMA"}.issubset(summary_names)
    assert {"RAMESH KUMAR", "SURESH VERMA", "ANITA SHARMA"}.issubset(detail_names)


def test_api_flag_6_detail_page(synthetic_flag6_vlc_db, tmp_path, monkeypatch):
    """Verify TIStudioAPI serves paginated Flag 6 flagged and detail rows with party names."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    monkeypatch.setattr(api.pol, "db_path", str(synthetic_flag6_vlc_db), raising=False)

    api.audit._analysis_worker(6)

    flagged_page = api.get_flag_page(6, view_type="flagged", offset=0, limit=50)
    assert flagged_page.get("error") is None
    assert flagged_page["total"] == 3
    flagged_parties = {row.get("Party Name") for row in flagged_page["rows"]}
    assert "RAMESH KUMAR" in flagged_parties

    detail_page = api.get_flag_page(6, view_type="detail", offset=0, limit=50)
    assert detail_page.get("error") is None
    assert detail_page["total"] == 4
    detail_parties = {row.get("Party_Name") for row in detail_page["rows"]}
    assert "RAMESH KUMAR" in detail_parties


def test_preview_vlc_stats_delivery(synthetic_flag6_vlc_db, tmp_path, monkeypatch):
    """Verify query_preview_data, get_preview_data, and get_database_info deliver vlc_stats."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    monkeypatch.setattr(api.pol, "db_path", str(synthetic_flag6_vlc_db), raising=False)
    api.pol._cached_vlc_stats = None

    db_info = api.get_database_info()
    assert db_info is not None
    assert "vlc_stats" in db_info, "db_info must include vlc_stats"
    vlc = db_info["vlc_stats"]
    assert vlc is not None
    assert vlc["total_pol_rows"] == 5
    assert vlc["matched_rows"] == 4
    assert vlc["unmatched_rows"] == 1
    assert vlc["match_rate_pct"] == 80.0

    prev = api.pol.query_preview_data(filters=None, page=1, page_size=20)
    assert prev["status"] == "success"
    assert len(prev["rows"]) == 5
    assert prev["vlc_stats"] == vlc

    prev_compat = api.get_preview_data()
    assert prev_compat["total_rows"] == 5
    assert prev_compat["vlc_stats"] == vlc
