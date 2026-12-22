# -*- coding: utf-8 -*-
"""Hermetic verification tests for v3.2+ features (Payroll exporter, Checks 32/33, Search & VLC services)."""
import sqlite3
import openpyxl
import pandas as pd

import flag_32
import flag_33
import merge_logic
import payroll_exporter
from api import TIStudioAPI
from services.search_service import SearchService
from services.vlc_service import VLCService


def test_v32_payroll_exporter_builds_workbook(tmp_path):
    """Verify multi-sheet Payroll Excel report builds cleanly into tmp_path."""
    out_xlsx = tmp_path / "Payroll_Audit_Report.xlsx"
    flag_results = {
        1: {
            "uc_code": "UC-1",
            "title": "Duplicate Accounts",
            "risk_level": "HIGH",
            "flagged_df": pd.DataFrame([
                {"Employee_Code": "E001", "Employee_Name": "RAMESH KUMAR", "Account_Number": "1100223344", "Amount": 50000.0}
            ]),
        }
    }
    payroll_exporter.export_payroll_audit_workbook(flag_results, str(out_xlsx), unmask_accounts=True)
    assert out_xlsx.exists()
    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert "Audit Summary" in wb.sheetnames
    wb.close()


def test_v32_checks_32_and_33_on_synthetic_db(tmp_path, monkeypatch):
    """Verify Check 32 (FVC Labour) and Check 33 (MH 2245 Aapda) execute cleanly on synthetic SQLite DB."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            DDO_Code TEXT,
            Major_Head TEXT,
            Bill_Type TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Narration TEXT,
            VLC_VOU_NO TEXT,
            VLC_AMOUNT REAL,
            VLC_DHCD TEXT,
            VLC_SHCD TEXT,
            VLC_GHCD TEXT,
            VLC_SEC_MHCD TEXT,
            VLC_DDO_CD TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # Below 2L cumulative in FY 2025-26 -> should NOT be flagged by canonical >2L Check 32 rule
            ("DDO1", "2055", "FVC Bill", "VCH01", "10/01/2026", "1100223344", "MAJDOOR GANG", 22000.0, "Daily labour mazdoor wages", "VCH01", 22000.0, "02", "0101", "101", "2055", "DDO1"),
            # Two DH 02 payments summing > 2L in FY 2025-26 -> SHOULD be flagged by Check 32
            ("DDO1", "2055", "FVC Bill", "VCH03", "11/01/2026", "3300445566", "SHRAMIK CONTRACTOR", 120000.0, "Wages muster roll", "VCH03", 120000.0, "02", "0101", "101", "2055", "DDO1"),
            ("DDO1", "2055", "FVC Bill", "VCH04", "18/02/2026", "3300445566", "SHRAMIK CONTRACTOR", 90000.0, "Wages muster roll", "VCH04", 90000.0, "02", "0101", "101", "2055", "DDO1"),
            # DH 32 must NOT match Check 32 (canonical Detail Head is 02 Wages)
            ("DDO1", "2055", "FVC Bill", "VCH05", "19/02/2026", "4400556677", "OTHER AGENCY", 300000.0, "Contract work", "VCH05", 300000.0, "32", "0101", "101", "2055", "DDO1"),
            # Check 33 MH 2245 relief disbursement
            ("DDO1", "2245", "FVC Bill", "VCH02", "15/01/2026", "2200334455", "RELIEF AGENCY", 75000.0, "Flood relief ex-gratia", "VCH02", 75000.0, "50", "0102", "102", "2245", "DDO1"),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")

    res32 = flag_32.run_analysis(str(db_path), "ddo_payments", {})
    res33 = flag_33.run_analysis(str(db_path), "ddo_payments", {})
    assert res32.get("error") is None and len(res32.get("flagged_df", [])) == 1
    assert str(res32["flagged_df"].iloc[0]["Account Number"]) == "3300445566"
    assert res33.get("error") is None and len(res33.get("flagged_df", [])) == 1


def test_v32_omni_search_and_vlc_service_exist(tmp_path):
    """Verify SearchService and VLCService attach cleanly on TIStudioAPI."""
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    assert isinstance(api.search, SearchService)
    assert isinstance(api.vlc, VLCService)
