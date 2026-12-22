# -*- coding: utf-8 -*-
"""Hermetic tests for Merged Payroll Export (CSV with BOM, Excel, cancellation, and API facade)."""
import csv
import sqlite3
import threading
import openpyxl
import pytest

import payroll_merge_logic
from api import TIStudioAPI


class _WindowStub:
    def __init__(self):
        self.calls = []
        self.done = threading.Event()
        self.error = None

    def evaluate_js(self, script):
        self.calls.append(script)
        if "onExportError" in script:
            self.error = script
            self.done.set()
        elif "onExportComplete" in script or "hideExportSpinner" in script:
            self.done.set()


@pytest.fixture
def synthetic_payroll_db(tmp_path, monkeypatch):
    db_path = tmp_path / "salary_data.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE salary_data (
            ddo_code TEXT,
            office_name TEXT,
            employee_code TEXT,
            employee_name TEXT,
            designation TEXT,
            bank_a_c_no TEXT,
            gross_pay REAL,
            net_pay REAL,
            bill_type TEXT,
            month TEXT,
            year TEXT
        )
        """
    )
    rows = [
        ("DDO101", "PWD Division 1", "E001", "रमेश कुमार", "Engineer", "1100223344", 65000.0, 52000.0, "NPS Paybill", "01", "2026"),
        ("DDO101", "PWD Division 1", "E002", "SURESH VERMA", "Clerk", "1100223355", 42000.0, 35000.0, "GPF Paybill", "01", "2026"),
        ("DDO102", "PWD Division 2", "E003", "ANITA SHARMA", "Accountant", "2200334455", 55000.0, 44000.0, "NPS Paybill", "01", "2026"),
        ("DDO102", "PWD Division 2", "E004", "MOHAN LAL", "Peon", "2200334466", 28000.0, 24000.0, "GPF Paybill", "02", "2026"),
        ("DDO103", "Health Directorate", "E005", "PRIYA SINGH", "Supervisor", "3300445566", 48000.0, 39000.0, "NPS Paybill", "02", "2026"),
    ]
    conn.executemany(
        "INSERT INTO salary_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(payroll_merge_logic, "TABLE_NAME", "salary_data")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    return db_path


def test_payroll_merged_export_csv_and_bom(synthetic_payroll_db, tmp_path, monkeypatch):
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    win = _WindowStub()
    api._window = win
    out_csv = tmp_path / "Merged_Payroll_Data.csv"
    monkeypatch.setattr(api, "save_file_dialog", lambda default_name="": str(out_csv))

    res = api.export_merged_payroll("csv")
    assert res == {"started": True}
    assert win.done.wait(timeout=15), "CSV payroll export did not finish in time"
    assert win.error is None
    assert out_csv.exists()

    raw = out_csv.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "CSV export must include UTF-8 BOM"

    with open(out_csv, "r", encoding="utf-8-sig", newline="") as f:
        parsed = list(csv.reader(f))
    assert len(parsed) == 6
    assert "employee_name" in parsed[0]
    assert parsed[1][3] == "रमेश कुमार"


def test_payroll_merged_export_excel(synthetic_payroll_db, tmp_path, monkeypatch):
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    win = _WindowStub()
    api._window = win
    out_xlsx = tmp_path / "Merged_Payroll_Data.xlsx"
    monkeypatch.setattr(api, "save_file_dialog", lambda default_name="": str(out_xlsx))

    res = api.export_merged_payroll("excel")
    assert res == {"started": True}
    assert win.done.wait(timeout=15), "Excel payroll export did not finish in time"
    assert win.error is None
    assert out_xlsx.exists()

    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert "Merged Payroll Data" in wb.sheetnames
    ws = wb["Merged Payroll Data"]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    assert len(rows) >= 6


def test_payroll_merged_export_cancel_and_facade(synthetic_payroll_db, tmp_path, monkeypatch):
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    win = _WindowStub()
    api._window = win
    cancelled_xlsx = tmp_path / "Cancelled_Payroll.xlsx"
    monkeypatch.setattr(api, "save_file_dialog", lambda default_name="": str(cancelled_xlsx))

    # Pre-trigger cancellation via facade before Excel export completes
    orig_read_sql = __import__("pandas").read_sql_query

    def slow_read_sql(*args, **kwargs):
        api.cancel_export()
        return orig_read_sql(*args, **kwargs)

    monkeypatch.setattr("pandas.read_sql_query", slow_read_sql)

    res = api.export_merged_payroll("excel")
    assert res == {"started": True}
    assert win.done.wait(timeout=15), "Cancelled payroll export did not invoke spinner hide"
    assert any("hideExportSpinner" in c for c in win.calls)
    assert not any("onExportComplete" in c for c in win.calls)
    assert not cancelled_xlsx.exists()
