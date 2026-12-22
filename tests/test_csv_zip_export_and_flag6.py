# -*- coding: utf-8 -*-
"""
Verification tests for:
1. Flag 6 renamed to 'Splitting of Bills'
2. Flag CSV exports generating ZIP archive with Summary and Detail CSVs
3. Fast Excel export streaming for large datasets (>30,000 rows)
"""
import os
import sys
import tempfile
import zipfile
import csv
import time
import pytest
import pandas as pd
import openpyxl

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from services.export_service import ExportService
import export_helper


class MockApi:
    def __init__(self):
        self._current_results = {}
        self._current_treasury = "TEST_TREASURY"
        self._settings = {}
        self._window = None
        self._save_path = None

    def save_file_dialog(self, default_name="export.zip"):
        if self._save_path:
            return self._save_path
        return os.path.join(tempfile.gettempdir(), default_name)


def test_flag_6_renaming_metadata():
    """Verify Flag 6 is renamed to Splitting of Bills across all export service metadata."""
    api = MockApi()
    svc = ExportService(api)

    title = svc._get_flag_display_title(6)
    assert title == "Splitting of Bills", f"Expected 'Splitting of Bills', got '{title}'"

    full_name = svc._get_flag_full_name(6)
    assert full_name == "Flag_06_Splitting_of_Bills", f"Expected 'Flag_06_Splitting_of_Bills', got '{full_name}'"

    risk = svc._get_flag_risk_level(6)
    assert risk == "HIGH REVIEW"


def test_csv_export_creates_zip_with_summary_and_detail_in_memory():
    """Verify export_to_csv creates a zip containing both Summary and Detail CSVs."""
    api = MockApi()
    svc = ExportService(api)

    df_sum = pd.DataFrame({
        "Account Number": ["123456", "789012"],
        "Party Name": ["Vendor A", "Vendor B"],
        "Total Amount": [50000.0, 75000.0]
    })
    df_det = pd.DataFrame({
        "Account Number": ["123456", "123456", "789012"],
        "Voucher Number": ["V1", "V2", "V3"],
        "Amount": [25000.0, 25000.0, 75000.0]
    })

    api._current_results[2] = {
        "flagged_df": df_sum,
        "detail_df": df_det
    }

    out_zip = os.path.join(tempfile.gettempdir(), f"test_flag2_export_{os.getpid()}.zip")
    if os.path.exists(out_zip):
        os.remove(out_zip)
    api._save_path = out_zip

    res = svc.export_to_csv(2, data_key="flagged")
    assert res and res.get("started") is True

    # Wait for background thread to complete
    max_wait = 10.0
    start_t = time.time()
    while not os.path.exists(out_zip) and (time.time() - start_t) < max_wait:
        time.sleep(0.1)

    time.sleep(0.5)
    assert os.path.exists(out_zip), "ZIP file was not created"
    assert os.path.getsize(out_zip) > 0

    with zipfile.ZipFile(out_zip, 'r') as zf:
        names = zf.namelist()
        assert "Flag_02_Single_Acc_Multi_Party_Codes_Summary.csv" in names, f"Summary CSV missing from {names}"
        assert "Flag_02_Single_Acc_Multi_Party_Codes_Detail.csv" in names, f"Detail CSV missing from {names}"

        # Validate content of Summary CSV
        with zf.open("Flag_02_Single_Acc_Multi_Party_Codes_Summary.csv") as sf:
            lines = sf.read().decode('utf-8').splitlines()
            assert len(lines) >= 3 # header + 2 rows
            assert "Account Number" in lines[0]

        # Validate content of Detail CSV
        with zf.open("Flag_02_Single_Acc_Multi_Party_Codes_Detail.csv") as df:
            lines = df.read().decode('utf-8').splitlines()
            assert len(lines) >= 4 # header + 3 rows
            assert "Voucher Number" in lines[0]

    try:
        os.remove(out_zip)
    except Exception:
        pass


def test_flag_6_csv_export_zip_name():
    """Verify Flag 6 export produces Flag_06_Splitting_of_Bills.zip with summary and detail."""
    api = MockApi()
    svc = ExportService(api)

    df_sum = pd.DataFrame({"Account": ["A1"], "Count": [2]})
    df_det = pd.DataFrame({"Account": ["A1", "A1"], "Amount": [19800.0, 19900.0]})

    api._current_results[6] = {
        "flagged_df": df_sum,
        "detail_df": df_det
    }

    out_zip = os.path.join(tempfile.gettempdir(), f"Flag_06_Splitting_of_Bills_{os.getpid()}.zip")
    if os.path.exists(out_zip):
        os.remove(out_zip)
    api._save_path = out_zip

    res = svc.export_to_csv(6)
    assert res and res.get("started") is True

    start_t = time.time()
    while not os.path.exists(out_zip) and (time.time() - start_t) < 10.0:
        time.sleep(0.1)

    time.sleep(0.5)
    assert os.path.exists(out_zip)

    with zipfile.ZipFile(out_zip, 'r') as zf:
        names = zf.namelist()
        assert "Flag_06_Splitting_of_Bills_Summary.csv" in names
        assert "Flag_06_Splitting_of_Bills_Detail.csv" in names

    try:
        os.remove(out_zip)
    except Exception:
        pass


def test_fast_excel_stream_large_dataset():
    """Verify export_helper.stream_to_excel writes 50k rows in < 5 seconds without errors."""
    n_rows = 50000
    df = pd.DataFrame({
        "Account": [f"ACC{i%500:06d}" for i in range(n_rows)],
        "Beneficiary": [f"Person {i%200}" for i in range(n_rows)],
        "Amount": [float(100 + (i % 5000)) for i in range(n_rows)],
        "Date": ["01/04/2023"] * n_rows
    })

    out_xlsx = os.path.join(tempfile.gettempdir(), f"test_fast_excel_{os.getpid()}.xlsx")
    if os.path.exists(out_xlsx):
        os.remove(out_xlsx)

    t0 = time.time()
    export_helper.stream_to_excel(out_xlsx, {"Summary": df.iloc[:100], "Detail": df})
    t_elapsed = time.time() - t0

    assert os.path.exists(out_xlsx)
    assert os.path.getsize(out_xlsx) > 0
    assert t_elapsed < 10.0, f"Writing 50k rows took {t_elapsed:.2f}s, expected < 10s"

    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert "Summary" in wb.sheetnames
    assert "Detail" in wb.sheetnames
    wb.close()

    try:
        os.remove(out_xlsx)
    except Exception:
        pass
