# -*- coding: utf-8 -*-
"""
Unit & Integration tests for Batch Red-Flag ZIP Export and Amount Tracking.
"""
import os
import sys
import tempfile
import zipfile
import json
import pytest
import pandas as pd
import openpyxl

# Add root directory to sys.path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from services.export_service import ExportService


class DummyAudit:
    def _get_flag_group_cols(self, flag_num):
        return ["account"]

    def _align_detail_df_group_order(self, flagged_df, detail_df, flag_num):
        return detail_df


class DummyApi:
    def __init__(self, base_dir=None, tmp_dir=None):
        self._current_results = {}
        self._current_treasury = "CHHATARPUR"
        self._base_dir = str(base_dir) if base_dir else tempfile.gettempdir()
        storage_root = os.path.join(self._base_dir, "storage")
        self._settings = {"current_treasury": "CHHATARPUR", "storage_root": storage_root}
        self._window = None
        self.audit = DummyAudit()
        self._tmp_export_dir = str(tmp_dir) if tmp_dir else tempfile.gettempdir()

    def save_file_dialog(self, default_name="export.xlsx"):
        return os.path.join(self._tmp_export_dir, default_name)


@pytest.fixture(autouse=True)
def _isolated_batch_export_env(tmp_path, monkeypatch):
    """Keep all batch ZIP and executive summary tests off live payments.db and repo USER_DATA."""
    import sqlite3
    import merge_logic

    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE ddo_payments (Treasury TEXT, Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL)")
    conn.execute("INSERT INTO ddo_payments VALUES ('0600', '111222333444', 'TEST PARTY', 50000.0)")
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))


def test_flag_metadata_coverage():
    """Verify that FLAG_METADATA_MAP covers standard checks 1-21, 32, 33."""
    export_svc = ExportService(DummyApi())
    for f in list(range(1, 22)) + [32, 33]:
        title = export_svc._get_flag_display_title(f)
        risk = export_svc._get_flag_risk_level(f)
        fname = export_svc._get_flag_full_name(f)

        assert title is not None and len(title) > 0
        assert risk in ["CRITICAL REVIEW", "HIGH REVIEW", "MEDIUM / REVIEW", "LOW / REVIEW"]
        assert fname.startswith(f"Flag_{f:02d}_")


def test_write_executive_summary_excel():
    """Verify that _write_executive_summary_excel generates a compliant workbook."""
    api = DummyApi()
    export_svc = ExportService(api)

    temp_excel = os.path.join(tempfile.gettempdir(), "test_exec_summary.xlsx")
    manifest_records = [
        {
            "sr": 1,
            "flag_id": "1",
            "title": "Single Acc, Multi Beneficiary",
            "risk": "HIGH REVIEW",
            "cases": 474,
            "amount": 136594529.0,
            "filename": "Flag_01_Single_Acc_Multi_Beneficiary.xlsx"
        },
        {
            "sr": 2,
            "flag_id": "2",
            "title": "Single Acc, Multi Party Codes",
            "risk": "HIGH REVIEW",
            "cases": 120,
            "amount": 5400000.0,
            "filename": "Flag_02_Single_Acc_Multi_Party_Codes.xlsx"
        }
    ]

    export_svc._write_executive_summary_excel(temp_excel, manifest_records, treasury_name="CHHATARPUR")
    assert os.path.exists(temp_excel)

    # Validate using openpyxl
    wb = openpyxl.load_workbook(temp_excel, data_only=False)
    ws = wb["Executive Audit Summary"]

    # Header title check
    assert "EXECUTIVE AUDIT RED-FLAG SUMMARY REPORT" in str(ws.cell(row=1, column=1).value)
    assert "CHHATARPUR" in str(ws.cell(row=2, column=1).value)

    # Column headers at row 4
    headers = [ws.cell(row=4, column=c).value for c in range(1, 8)]
    assert "Check ID" in headers
    assert "Audit Check Title" in headers
    assert "Flagged Cases" in headers
    assert "Total Amount (INR)" in headers

    # Data row checks
    assert ws.cell(row=5, column=2).value == "Check 1"
    assert ws.cell(row=5, column=5).value == 474
    assert ws.cell(row=5, column=6).value == 136594529.0

    wb.close()
    try:
        os.remove(temp_excel)
    except Exception:
        pass


def test_batch_zip_export_workflow():
    """Verify end-to-end batch export into a zip file with manifest and individual workbooks."""
    api = DummyApi()
    export_svc = ExportService(api)

    # Populate dummy analysis results for Flag 1 and Flag 4
    df_flag1_sum = pd.DataFrame({
        "account": ["111222333444", "555666777888"],
        "beneficiary_count": [5, 3],
        "total_amount": [500000.0, 300000.0]
    })
    df_flag1_det = pd.DataFrame({
        "account": ["111222333444", "111222333444", "555666777888"],
        "amount": [250000.0, 250000.0, 300000.0],
        "beneficiary_name": ["Alice", "Bob", "Charlie"]
    })

    df_flag4_sum = pd.DataFrame({
        "bill_no": ["B101", "B102"],
        "duplicate_count": [2, 2],
        "amount": [75000.0, 85000.0]
    })
    df_flag4_det = pd.DataFrame({
        "bill_no": ["B101", "B101", "B102", "B102"],
        "amount": [75000.0, 75000.0, 85000.0, 85000.0],
        "ddo_code": ["D01", "D02", "D01", "D03"]
    })

    api._current_results[1] = {
        "flagged_df": df_flag1_sum,
        "detail_df": df_flag1_det,
        "stats": {"total_cases": 2, "total_amount": 800000.0}
    }
    api._current_results[4] = {
        "flagged_df": df_flag4_sum,
        "detail_df": df_flag4_det,
        "stats": {"total_cases": 2, "total_amount": 160000.0}
    }

    temp_zip = os.path.join(tempfile.gettempdir(), f"test_audit_export_{os.getpid()}.zip")
    if os.path.exists(temp_zip):
        os.remove(temp_zip)

    # Trigger export for flags 1 and 4
    res = export_svc.export_all_red_flags_zip(target_filepath=temp_zip, only_with_flags=True, flags_list=[1, 4])
    assert res.get("started") is True

    # Join worker thread deterministically
    thread = res.get("_thread") or getattr(export_svc, "_last_export_thread", None)
    if thread:
        thread.join(timeout=15)

    assert os.path.exists(temp_zip), "ZIP export file was not created"
    assert os.path.getsize(temp_zip) > 0

    # Inspect zip contents
    with zipfile.ZipFile(temp_zip, 'r') as zf:
        namelist = zf.namelist()
        assert "00_Audit_Executive_Summary.xlsx" in namelist
        assert "Flag_01_Single_Acc_Multi_Beneficiary.xlsx" in namelist
        assert "Flag_04_Duplicate_Amount_Across_Bills.xlsx" in namelist

    # Cleanup
    try:
        os.remove(temp_zip)
    except Exception:
        pass


def test_amount_calculation_and_fallback():
    """Verify fallback amount computation and exposure calculation when stats lack total_amount."""
    api = DummyApi()
    export_svc = ExportService(api)

    # Flag without stats total_amount, but with paid column in detail_df
    df_det = pd.DataFrame({
        "account": ["A1", "A2", "A3"],
        "amount_paid": [15000000.0, 25000000.0, 10000000.0]  # Total = 5 Cr
    })

    api._current_results[1] = {
        "flagged_df": df_det,
        "detail_df": df_det,
        "stats": {"total_cases": 3}  # missing total_amount
    }

    temp_zip = os.path.join(tempfile.gettempdir(), f"test_amt_calc_{os.getpid()}.zip")
    if os.path.exists(temp_zip):
        os.remove(temp_zip)

    res = export_svc.export_all_red_flags_zip(target_filepath=temp_zip, only_with_flags=True, flags_list=[1])
    assert res.get("started") is True
    thread = res.get("_thread") or getattr(export_svc, "_last_export_thread", None)
    if thread:
        thread.join(timeout=10)

    assert os.path.exists(temp_zip)

    # Inspect executive summary to check computed amount
    with zipfile.ZipFile(temp_zip, 'r') as zf:
        zf.extract("00_Audit_Executive_Summary.xlsx", tempfile.gettempdir())
        extracted_summary = os.path.join(tempfile.gettempdir(), "00_Audit_Executive_Summary.xlsx")
        wb = openpyxl.load_workbook(extracted_summary, data_only=True)
        ws = wb["Executive Audit Summary"]
        # Row 5 is the first flag row, Column 6 is Total Amount (INR)
        amount_cell = ws.cell(row=5, column=6).value
        assert amount_cell == 50000000.0  # 5 Crore
        wb.close()
        try:
            os.remove(extracted_summary)
        except Exception:
            pass

    try:
        os.remove(temp_zip)
    except Exception:
        pass


def test_api_batch_export_json_serializable(tmp_path):
    """Verify that calling api.export_all_red_flags_zip returns an object that is strictly JSON serializable."""
    from api import TIStudioAPI
    api = TIStudioAPI({"current_treasury": "CHHATARPUR", "storage_root": str(tmp_path / "storage")}, str(tmp_path))

    # Set dummy results for Flag 1
    api._current_results[1] = {
        "flagged_df": pd.DataFrame({"account": ["111222"], "amount": [50000.0]}),
        "detail_df": pd.DataFrame({"account": ["111222"], "amount": [50000.0]}),
        "stats": {"total_cases": 1, "total_amount": 50000.0}
    }

    temp_zip = str(tmp_path / f"test_api_json_{os.getpid()}.zip")
    if os.path.exists(temp_zip):
        os.remove(temp_zip)

    # Call through the API gateway as JS pywebview bridge does
    res = api.export_all_red_flags_zip(target_filepath=temp_zip, only_with_flags=True, flags_list=[1])
    
    # Must be JSON serializable without raising TypeError
    json_bytes = json.dumps(res)
    parsed = json.loads(json_bytes)
    assert parsed.get("started") is True
    assert "_thread" not in parsed

    # Clean up thread
    thread = getattr(api.export, "_last_export_thread", None)
    if thread:
        thread.join(timeout=10)

    try:
        os.remove(temp_zip)
    except Exception:
        pass


def test_batch_zip_export_csv_mode():
    """Verify that batch export in CSV format outputs Summary and Detail CSVs with executive summaries."""
    api = DummyApi()
    export_svc = ExportService(api)

    df_flag1_sum = pd.DataFrame({
        "account": ["111222333444", "555666777888"],
        "beneficiary_count": [5, 3],
        "total_amount": [500000.0, 300000.0]
    })
    df_flag1_det = pd.DataFrame({
        "account": ["111222333444", "111222333444", "555666777888"],
        "amount": [250000.0, 250000.0, 300000.0],
        "beneficiary_name": ["Alice", "Bob", "Charlie"]
    })

    api._current_results[1] = {
        "flagged_df": df_flag1_sum,
        "detail_df": df_flag1_det,
        "stats": {"total_cases": 2, "total_amount": 800000.0}
    }

    temp_zip = os.path.join(tempfile.gettempdir(), f"test_csv_export_{os.getpid()}.zip")
    if os.path.exists(temp_zip):
        os.remove(temp_zip)

    res = export_svc.export_all_red_flags_zip(target_filepath=temp_zip, only_with_flags=True, flags_list=[1], export_format="csv")
    assert res.get("started") is True

    thread = res.get("_thread") or getattr(export_svc, "_last_export_thread", None)
    if thread:
        thread.join(timeout=30)

    assert os.path.exists(temp_zip)
    with zipfile.ZipFile(temp_zip, 'r') as zf:
        namelist = zf.namelist()
        assert "00_Audit_Executive_Summary.xlsx" in namelist
        assert "00_Audit_Executive_Summary.csv" in namelist
        assert "Flag_01_Single_Acc_Multi_Beneficiary_Summary.csv" in namelist
        assert "Flag_01_Single_Acc_Multi_Beneficiary_Detail.csv" in namelist

    try:
        os.remove(temp_zip)
    except Exception:
        pass


def test_batch_zip_export_dossier_cap():
    """Verify that Dossier export caps detail rows to detail_cap while keeping summary intact."""
    api = DummyApi()
    export_svc = ExportService(api)

    df_sum = pd.DataFrame({"account": ["A1"], "amount": [1000.0]})
    # Create 100 detail rows
    df_det = pd.DataFrame({"account": [f"A_{i}" for i in range(100)], "amount": [10.0] * 100})

    api._current_results[1] = {
        "flagged_df": df_sum,
        "detail_df": df_det,
        "stats": {"total_cases": 1, "total_amount": 1000.0}
    }

    temp_zip = os.path.join(tempfile.gettempdir(), f"test_dossier_cap_{os.getpid()}.zip")
    if os.path.exists(temp_zip):
        os.remove(temp_zip)

    # Export with detail_cap=20
    res = export_svc.export_all_red_flags_zip(target_filepath=temp_zip, only_with_flags=True, flags_list=[1], export_format="excel", detail_cap=20)
    assert res.get("started") is True

    thread = res.get("_thread") or getattr(export_svc, "_last_export_thread", None)
    if thread:
        thread.join(timeout=30)

    assert os.path.exists(temp_zip)
    with zipfile.ZipFile(temp_zip, 'r') as zf:
        zf.extract("Flag_01_Single_Acc_Multi_Beneficiary.xlsx", tempfile.gettempdir())
        fpath = os.path.join(tempfile.gettempdir(), "Flag_01_Single_Acc_Multi_Beneficiary.xlsx")
        wb = openpyxl.load_workbook(fpath)
        sheetnames = wb.sheetnames
        assert "Summary View" in sheetnames
        # Detail view capped to 20 rows (+ 1 header row = 21 rows)
        detail_sheet_name = next((s for s in sheetnames if "Detail" in s), None)
        assert detail_sheet_name is not None
        ws = wb[detail_sheet_name]
        # max_row should be 21 (header + 20 rows)
        assert ws.max_row <= 21
        wb.close()
        try: os.remove(fpath)
        except Exception: pass

    try:
        os.remove(temp_zip)
    except Exception:
        pass


def test_export_executive_summary_standalone():
    """Verify that export_executive_summary writes a valid standalone Excel dossier."""
    api = DummyApi()
    export_svc = ExportService(api)

    temp_file = os.path.join(tempfile.gettempdir(), f"test_exec_standalone_{os.getpid()}.xlsx")
    if os.path.exists(temp_file):
        os.remove(temp_file)

    res = export_svc.export_executive_summary(target_filepath=temp_file)
    assert res.get("success") is True
    assert os.path.exists(temp_file)

    wb = openpyxl.load_workbook(temp_file)
    assert "Executive Audit Summary" in wb.sheetnames
    wb.close()
    try:
        os.remove(temp_file)
    except Exception:
        pass


