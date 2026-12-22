# -*- coding: utf-8 -*-
"""Hermetic tests for PayRoll single-check CSV/XLSX, master audit report, and batch ZIP exports."""
import csv
import sqlite3
import threading
import zipfile
import openpyxl
import pandas as pd
import pytest

import payroll_merge_logic
from api import TIStudioAPI


@pytest.fixture
def payroll_export_env(tmp_path, monkeypatch):
    """Prepare isolated TIStudioAPI + PayRollAPI with synthetic cached check results."""
    db_path = tmp_path / "salary_data.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE salary_data (employee_code TEXT, employee_name TEXT, net_pay REAL)")
    conn.execute("INSERT INTO salary_data VALUES ('E001', 'RAMESH KUMAR', 52000.0)")
    conn.commit()
    conn.close()

    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(payroll_merge_logic, "TABLE_NAME", "salary_data")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    events = {"complete": None, "error": None}
    done = threading.Event()

    def _capture_push(fn, data):
        if fn == "onPayrollExportAllComplete":
            events["complete"] = data
            done.set()
        elif fn == "onPayrollExportAllError":
            events["error"] = data
            done.set()

    monkeypatch.setattr(api, "_push_call", _capture_push)

    sum_df = pd.DataFrame([
        {"Employee_Code": "E001", "Employee_Name": "RAMESH KUMAR", "Account_Number": "1100223344", "Total_Amount": 104000.0}
    ])
    det_df = pd.DataFrame([
        {"Employee_Code": "E001", "Employee_Name": "RAMESH KUMAR", "Account_Number": "1100223344", "Net_Pay": 52000.0, "Month": "01"},
        {"Employee_Code": "E001", "Employee_Name": "RAMESH KUMAR", "Account_Number": "1100223344", "Net_Pay": 52000.0, "Month": "02"},
    ])
    empty_df = pd.DataFrame()

    api.payroll_api._results_cache = {
        1: {"uc_code": "UC-1", "title": "Duplicate Accounts", "risk_level": "HIGH", "flagged_df": sum_df, "detail_df": det_df},
        2: {"uc_code": "UC-2", "title": "Duplicate Employee Names", "risk_level": "MEDIUM", "flagged_df": sum_df.copy(), "detail_df": det_df.copy()},
    }
    for f_num in [3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102]:
        api.payroll_api._results_cache[f_num] = {
            "uc_code": f"UC-{f_num}",
            "title": f"Check {f_num}",
            "risk_level": "LOW",
            "flagged_df": empty_df,
            "detail_df": empty_df,
        }

    return api, events, done, tmp_path


def test_export_payroll_check_table_csv_and_excel(payroll_export_env, monkeypatch):
    api, _, _, tmp_path = payroll_export_env

    out_csv = tmp_path / "check1_summary.csv"
    monkeypatch.setattr(api, "save_file_dialog", lambda def_name="": str(out_csv))
    res_csv = api.export_payroll_check_table(1, view_type="summary", format_type="csv")
    assert res_csv.get("success") is True
    assert out_csv.exists()
    with open(out_csv, "r", encoding="utf-8-sig", newline="") as f:
        csv_rows = list(csv.reader(f))
    assert len(csv_rows) == 2

    out_xlsx = tmp_path / "check1_detail.xlsx"
    monkeypatch.setattr(api, "save_file_dialog", lambda def_name="": str(out_xlsx))
    res_xlsx = api.export_payroll_check_table(1, view_type="detail", format_type="excel")
    assert res_xlsx.get("success") is True
    assert out_xlsx.exists()
    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert "Detail View" in wb.sheetnames
    wb.close()


def test_export_payroll_master_audit_report(payroll_export_env, monkeypatch):
    api, _, _, tmp_path = payroll_export_env
    out_master = tmp_path / "Payroll_Full_Audit_Report.xlsx"
    monkeypatch.setattr(api, "save_file_dialog", lambda def_name="": str(out_master))

    res = api.export_payroll_audit_report(unmask_accounts=False)
    assert res.get("success") is True
    assert out_master.exists()

    wb = openpyxl.load_workbook(out_master, read_only=True)
    assert "Audit Summary" in wb.sheetnames
    wb.close()


def test_export_all_payroll_checks_zip_excel(payroll_export_env):
    api, events, done, tmp_path = payroll_export_env
    out_zip = tmp_path / "Payroll_Batch_Excel.zip"

    res = api.export_all_payroll_checks_zip(
        target_filepath=str(out_zip),
        only_with_flags=True,
        export_format="excel",
    )
    assert res.get("started") is True
    assert done.wait(timeout=15), "Payroll Excel ZIP export timed out"
    assert events["error"] is None
    assert out_zip.exists()

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert "00_Payroll_Full_Audit_Report.xlsx" in names
        assert any(n.endswith(".xlsx") and n.startswith("UC-1") for n in names)


def test_export_all_payroll_checks_zip_csv(payroll_export_env):
    api, events, done, tmp_path = payroll_export_env
    out_zip = tmp_path / "Payroll_Batch_CSV.zip"

    res = api.export_all_payroll_checks_zip(
        target_filepath=str(out_zip),
        only_with_flags=True,
        export_format="csv",
    )
    assert res.get("started") is True
    assert done.wait(timeout=15), "Payroll CSV ZIP export timed out"
    assert events["error"] is None
    assert out_zip.exists()

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("_Summary.csv") for n in names)
        assert any(n.endswith("_Detail.csv") for n in names)
        assert "00_Payroll_Full_Audit_Report.xlsx" in names
