# -*- coding: utf-8 -*-
"""Hermetic tests for Full Cross-Reconciliation, SQLite pagination/search, and Excel report export."""
import os
import sqlite3
import threading
import openpyxl
import pytest

import merge_logic
import payroll_merge_logic
from api import TIStudioAPI


@pytest.fixture
def cross_recon_env(tmp_path, monkeypatch):
    storage_dir = tmp_path / "storage"
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    con_pol = sqlite3.connect(str(pol_db))
    con_pol.execute(
        """
        CREATE TABLE ddo_payments (
            Bill_ID TEXT,
            Bill_Reference_No TEXT,
            Account_Number TEXT,
            Party_Code TEXT,
            Party_Name TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            IFSC_Code TEXT,
            Payment_Mode TEXT,
            Bill_Type TEXT,
            Advice_Number TEXT,
            UTR_Number TEXT,
            VLC_DDO_CD TEXT,
            Amount_Paid REAL
        )
        """
    )
    con_pol.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("1000000001", "REF-1000000001", "9988776655", "P001", "GHOST CONTRACTOR", "VCH01", "15/01/2026", "SBIN0001", "ECS", "FVC Bill", "ADV01", "UTR01", "DDO1", 85000.0),
            ("1000000002", "REF-1000000002", "1122334455", "P002", "RAMESH KUMAR", "VCH02", "16/01/2026", "SBIN0001", "ECS", "Paybill", "ADV02", "UTR02", "DDO1", 55000.0),
            ("1000000003", "REF-1000000003", "7766554433", "P003", "OUTSIDE VENDOR", "VCH03", "18/01/2026", "HDFC0001", "ECS", "FVC Bill", "ADV03", "UTR03", "DDO2", 95000.0),
        ],
    )
    con_pol.commit()
    con_pol.close()

    con_pay = sqlite3.connect(str(pay_db))
    con_pay.execute(
        """
        CREATE TABLE salary_data (
            Bill_ID TEXT,
            Bank_A_c_No TEXT,
            Employee_Code TEXT,
            Employee_Name TEXT,
            Designation TEXT,
            ddo_code TEXT,
            ddo_name TEXT,
            Month_Year TEXT,
            Bill_Date TEXT,
            Bill_Type TEXT,
            Gross_Salary REAL,
            Total_Deduction REAL,
            Net_Salary REAL
        )
        """
    )
    con_pay.executemany(
        "INSERT INTO salary_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("1000000001", "9988776655", "E001", "RAMESH KUMAR", "Clerk", "DDO1", "PWD Div 1", "2026-01", "10/01/2026", "Paybill", 60000.0, 10000.0, 50000.0),
            ("1000000002", "1122334455", "E001", "RAMESH KUMAR", "Clerk", "DDO1", "PWD Div 1", "2026-01", "10/01/2026", "Paybill", 60000.0, 10000.0, 50000.0),
            ("1000000004", "4455667788", "E002", "SURESH VERMA", "Peon", "DDO2", "PWD Div 2", "2026-01", "10/01/2026", "Paybill", 30000.0, 4000.0, 26000.0),
        ],
    )
    con_pay.commit()
    con_pay.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(pol_db))
    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(pay_db))

    api = TIStudioAPI({"storage_root": str(storage_dir), "downloader_folder": str(storage_dir)}, str(tmp_path))
    events = {"complete": None, "error": None}
    done = threading.Event()

    def _capture_push(fn, data):
        if fn == "onCrossReconComplete":
            events["complete"] = data
            done.set()
        elif fn == "onCrossReconError":
            events["error"] = data
            done.set()

    monkeypatch.setattr(api, "_push_call", _capture_push)
    monkeypatch.setattr(api.ipc, "push_call", _capture_push)
    return api, pol_db, pay_db, events, done, storage_dir


def test_cross_reconciliation_pagination_search_and_export(cross_recon_env, tmp_path):
    api, pol_db, pay_db, events, done, storage_dir = cross_recon_env

    res = api.cross_audit.run_full_cross_reconciliation(pol_db=str(pol_db), payroll_db=str(pay_db))
    assert res.get("status") == "started" or res.get("error") is None
    assert done.wait(timeout=30), f"Cross-reconciliation timed out (error={events['error']})"
    assert events["error"] is None, f"Cross-reconciliation error: {events['error']}"
    assert events["complete"] is not None

    recon_db = api.cross_audit._find_recon_db()
    assert recon_db and os.path.exists(recon_db)
    assert os.path.abspath(recon_db).startswith(os.path.abspath(str(storage_dir)))

    page1 = api.cross_audit.get_reconciliation_page(check_id="MASTER", offset=0, limit=2)
    assert page1["total_count"] >= 3
    assert len(page1["rows"]) == 2

    search_res = api.cross_audit.get_reconciliation_page(check_id="MASTER", offset=0, limit=20, search="RAMESH")
    assert search_res["total_count"] >= 1
    assert any("RAMESH" in str(r) for r in search_res["rows"])

    out_xlsx = tmp_path / "CrossRecon_Report.xlsx"
    exp = api.cross_audit.export_reconciliation_report(filepath=str(out_xlsx), unmask_accounts=True)
    assert exp.get("error") is None
    assert out_xlsx.exists()

    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert len(wb.sheetnames) >= 1
    wb.close()
