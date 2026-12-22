# -*- coding: utf-8 -*-
"""Hermetic test verifying Flag 16 detail-row retrieval and compound-key filtering."""
import sqlite3

import merge_logic
from api import TIStudioAPI


def test_flag16_detail_fix(tmp_path, monkeypatch):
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
            DDO_Code TEXT,
            Treasury TEXT,
            Source_File TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("1122334455", "APEX SUPPLIERS", "FVC Bill", 45000.0, "VCH01", "10/01/2026", "DDO1", "0100", "file1.xlsx"),
            ("1122334455", "APEX SUPPLIERS", "FVC Bill", 45000.0, "VCH02", "12/01/2026", "DDO1", "0100", "file1.xlsx"),
            ("1122334455", "APEX SUPPLIERS", "FVC Bill", 45000.0, "VCH03", "14/01/2026", "DDO1", "0100", "file1.xlsx"),
            ("1122334455", "APEX SUPPLIERS", "FVC Bill", 45000.0, "VCH04", "16/01/2026", "DDO1", "0100", "file1.xlsx"),
            ("9988776655", "CONTROL VENDOR", "FVC Bill", 12000.0, "VCH05", "18/01/2026", "DDO2", "0100", "file1.xlsx"),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    api.audit._analysis_worker(16)

    page = api.get_flag_page(16, view_type="detail", offset=0, limit=50)
    assert page.get("error") is None
    assert page["total"] == 4
    assert all((r.get("Account Number") or r.get("Account_Number")) == "1122334455" for r in page["rows"])

    det = api.audit.get_flag_detail_rows(16, offset=0, limit=50, checked_accounts=["1122334455_45000.0"])
    assert det["total_rows"] == 4
    assert {str(r.get("Voucher Number") or r.get("Voucher_Number")) for r in det["rows"]} == {"VCH01", "VCH02", "VCH03", "VCH04"}
