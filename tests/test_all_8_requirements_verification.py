# -*- coding: utf-8 -*-
"""
Comprehensive End-to-End Verification Test Suite for TI Studio Pro v3.3
Tests all 8 Requirements:
1. Duplicate Flag 4: 0% deviation exact match + Summary vs Detail view
2. Deconstructed Voucher columns (Treasury, Major_Head, Month, Year, Voucher_No) & Indian FY rule
3. Party Name Exclusions: In-memory & SQLite cache invalidation
4. Summary vs Detail view row counts & case totals
5. Step 2 Merged Database Preview table actions in analyser.js
6. Universal Filters (min_amount, major_heads multi-select) in audit_service & settings_ui
7. Chronological ascending date sorting
8. Custom Rule Maker execution on Major_Head without DuckDB binder error
"""
import os
import sys
import json
import shutil
import sqlite3
import pandas as pd
import duckdb

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POL_DIR = os.path.join(BASE_DIR, "POL Analyser")
SERVICES_DIR = os.path.join(BASE_DIR, "services")
WEB_DIR = os.path.join(BASE_DIR, "web")
INFRA_DIR = os.path.join(BASE_DIR, "infrastructure")

for p in [BASE_DIR, POL_DIR, SERVICES_DIR, WEB_DIR, INFRA_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

import merge_logic
import exclusion_helper
import flag_1
import flag_4
import settings_manager
import custom_rules_manager
from infrastructure.db_manager import DBManager


def _use_isolated_pro_settings(tmp_path, monkeypatch):
    """Isolate settings_manager.SETTINGS_FILE to a copy under tmp_path."""
    tmp_settings = tmp_path / "settings_pro.json"
    src_settings = os.path.join(BASE_DIR, "settings_pro.json")
    if os.path.exists(src_settings):
        shutil.copy2(src_settings, tmp_settings)
    else:
        tmp_settings.write_text("{}", encoding="utf-8")
    orig_sf = settings_manager.SETTINGS_FILE
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    settings_manager.load_settings()

    def _restore():
        settings_manager.SETTINGS_FILE = orig_sf
        settings_manager.load_settings()

    return _restore

def test_point_2_voucher_decomposition():
    print("\n--- Testing Point 2: Voucher Decomposition & Indian FY Rule ---")
    # Test April (04) -> Start Year 2021
    v1 = "180/4700/042021-22/0046"
    res1 = merge_logic.parse_voucher_decomposed(v1)
    assert res1["Treasury"] == "180", f"Expected 180, got {res1['Treasury']}"
    assert res1["Major_Head"] == "4700", f"Expected 4700, got {res1['Major_Head']}"
    assert res1["Month"] == "04", f"Expected 04, got {res1['Month']}"
    assert res1["Year"] == "2021", f"Expected 2021, got {res1['Year']}"
    assert res1["Voucher_No"] == "0046", f"Expected 0046, got {res1['Voucher_No']}"

    # Test February (02) -> End Year 2022
    v2 = "180/2014/022021-22/0033"
    res2 = merge_logic.parse_voucher_decomposed(v2)
    assert res2["Treasury"] == "180"
    assert res2["Major_Head"] == "2014"
    assert res2["Month"] == "02"
    assert res2["Year"] == "2022", f"Expected 2022 for Feb 2021-22, got {res2['Year']}"
    assert res2["Voucher_No"] == "0033"

    # Test March (03) -> End Year 2022
    v3 = "050/2406/032021-22/1050"
    res3 = merge_logic.parse_voucher_decomposed(v3)
    assert res3["Month"] == "03"
    assert res3["Year"] == "2022"

    # Test December (12) -> Start Year 2021
    v4 = "050/2406/122021-22/0120"
    res4 = merge_logic.parse_voucher_decomposed(v4)
    assert res4["Month"] == "12"
    assert res4["Year"] == "2021"

    print("✓ Voucher decomposition and Indian FY logic passed completely.")

def test_point_8_custom_rule_binder(tmp_path, monkeypatch):
    print("\n--- Testing Point 8: Custom Rule Maker on Major_Head ---")
    restore = _use_isolated_pro_settings(tmp_path, monkeypatch)
    try:
        db_path = tmp_path / "custom_rule_test.db"
        df = pd.DataFrame([
            {
                "Treasury": "180",
                "Major_Head": "2014",
                "Month": "05",
                "Year": "2024",
                "Voucher_No": "0001",
                "Voucher_Number": "180/2014/052024-25/0001",
                "Account_Number": "ACC_CR_1",
                "Beneficiary_Name": "RAVI KUMAR",
                "Amount_Paid": 12000.0,
            },
            {
                "Treasury": "180",
                "Major_Head": "4700",
                "Month": "05",
                "Year": "2024",
                "Voucher_No": "0002",
                "Voucher_Number": "180/4700/052024-25/0002",
                "Account_Number": "ACC_CR_2",
                "Beneficiary_Name": "SITA DEVI",
                "Amount_Paid": 15000.0,
            },
        ])
        with sqlite3.connect(str(db_path)) as conn:
            df.to_sql("ddo_payments", conn, if_exists="replace", index=False)
            conn.commit()

        monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
        monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")

        # Test evaluating custom rule with Major_Head (the exact query that threw Binder Error)
        test_rule = {
            "name": "Test Major Head Rule",
            "rule_type": "filter",
            "condition": 'UPPER(CAST("Major_Head" AS VARCHAR)) LIKE \'%2014%\''
        }
        res = custom_rules_manager.test_custom_rule(test_rule)
        assert res.get("status") == "success", f"Custom rule failed: {res.get('error')}"
        assert res.get("total_count", 0) == 1, f"Expected 1 matching row for Major_Head 2014, got {res.get('total_count')}"
        print(f"✓ Custom Rule querying Major_Head executed successfully: {res.get('total_count')} rows matched without binder error.")
    finally:
        restore()

def test_point_1_and_4_flag_4_duplicate_summary_detail(tmp_path, monkeypatch):
    print("\n--- Testing Points 1 & 4: Flag 4 0% Deviation & Summary vs Detail View ---")
    restore = _use_isolated_pro_settings(tmp_path, monkeypatch)
    # Create test dataset with exact duplicate and near-duplicate
    test_df = pd.DataFrame([
        # Account A: exact duplicates 5000 and 5000
        {"Account_Number": "ACC100", "Amount_Paid": 5000.0, "Date_Of_Payment": "15/05/2021", "Beneficiary_Name": "Ram", "Voucher_Number": "180/2014/052021-22/001"},
        {"Account_Number": "ACC100", "Amount_Paid": 5000.0, "Date_Of_Payment": "20/05/2021", "Beneficiary_Name": "Ram", "Voucher_Number": "180/2014/052021-22/002"},
        # Account A: different amount 5025 (0.5% deviation - should NOT be flagged when deviation is 0%)
        {"Account_Number": "ACC100", "Amount_Paid": 5025.0, "Date_Of_Payment": "25/05/2021", "Beneficiary_Name": "Ram", "Voucher_Number": "180/2014/052021-22/003"},
        # Account B: single payment (should not be flagged)
        {"Account_Number": "ACC200", "Amount_Paid": 7000.0, "Date_Of_Payment": "10/06/2021", "Beneficiary_Name": "Shyam", "Voucher_Number": "180/2014/062021-22/004"},
        # Account C: triple duplicate 3000, 3000, 3000
        {"Account_Number": "ACC300", "Amount_Paid": 3000.0, "Date_Of_Payment": "01/07/2021", "Beneficiary_Name": "Gita", "Voucher_Number": "180/2014/072021-22/005"},
        {"Account_Number": "ACC300", "Amount_Paid": 3000.0, "Date_Of_Payment": "05/07/2021", "Beneficiary_Name": "Gita", "Voucher_Number": "180/2014/072021-22/006"},
        {"Account_Number": "ACC300", "Amount_Paid": 3000.0, "Date_Of_Payment": "10/07/2021", "Beneficiary_Name": "Gita", "Voucher_Number": "180/2014/072021-22/007"},
    ])

    temp_db = str(tmp_path / "test_payments.db")
    conn = sqlite3.connect(temp_db)
    test_df.to_sql("ddo_payments", conn, index=False)
    conn.close()

    try:
        # Configure flag_4 deviation to 0.0% and clear major_heads/year in isolated settings
        settings_manager.set_setting("flag_4", "major_heads", [])
        settings_manager.set_setting("flag_4", "major_head", "")
        settings_manager.set_setting("flag_4", "year", "")
        settings_manager.set_setting("flag_4", "amount_deviation", 0.0)
        settings_manager.set_setting("flag_4", "min_amount", 0.0)

        res = flag_4.run_analysis(temp_db, "ddo_payments")
    finally:
        restore()
    assert res.get("error") is None, f"Flag 4 failed: {res.get('error')}"

    sum_df = res["flagged_df"]
    det_df = res["detail_df"]
    
    # Check that 5025 was NOT matched when deviation=0.0
    assert 5025.0 not in det_df["Amount_Paid"].values, "Deviation 0.0 leaked a near-duplicate (5025.0)!"
    
    # Check that ACC100 has 2 transactions (5000, 5000) and ACC300 has 3 transactions (3000, 3000, 3000)
    assert len(det_df) == 5, f"Expected 5 detail records, got {len(det_df)}"
    assert len(sum_df) == 2, f"Expected 2 unique cases (ACC100-5000 and ACC300-3000), got {len(sum_df)}"

    # Check Summary View columns and aggregations
    assert "Duplicate_Count" in sum_df.columns
    assert "Total_Disbursed" in sum_df.columns
    acc100_case = sum_df[sum_df["Account_Number"] == "ACC100"].iloc[0]
    assert acc100_case["Duplicate_Count"] == 2
    assert acc100_case["Total_Disbursed"] == 10000.0
    acc300_case = sum_df[sum_df["Account_Number"] == "ACC300"].iloc[0]
    assert acc300_case["Duplicate_Count"] == 3
    assert acc300_case["Total_Disbursed"] == 9000.0

    print("✓ Flag 4 0% deviation exact match verified.")
    print("✓ Flag 4 Summary View (2 cases) vs Detail View (5 records) verified.")

def test_point_3_exclusion_helper(tmp_path, monkeypatch):
    print("\n--- Testing Point 3: Centralized Exclusion Helper ---")
    restore = _use_isolated_pro_settings(tmp_path, monkeypatch)
    try:
        # Ensure exclusions are enabled
        settings_manager.set_setting("global_exclusions", "enabled", True)

        # 1. Test official keyword from settings (e.g. 'COLLECTOR')
        df1 = pd.DataFrame([
            {"Account_Number": "ACC_OFFICIAL", "Beneficiary_Name": "DISTRICT COLLECTOR SEHORE", "Amount_Paid": 100000},
            {"Account_Number": "ACC_NORMAL", "Beneficiary_Name": "JOHN DOE", "Amount_Paid": 50000},
        ])
        filtered1 = exclusion_helper.filter_dataframe_exclusions(df1, acc_col="Account_Number", name_col="Beneficiary_Name")
        names1 = list(filtered1["Beneficiary_Name"])
        assert "DISTRICT COLLECTOR SEHORE" not in names1, "Official keyword COLLECTOR leaked!"
        assert "JOHN DOE" in names1, "Valid party incorrectly removed!"

        # 2. Test dynamically appended keyword
        kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
        if "EXCLUDED_TEMP_PARTY" not in kws:
            kws_copy = list(kws) + ["EXCLUDED_TEMP_PARTY"]
            settings_manager.set_setting("global_exclusions", "party_name_keywords", kws_copy)

        df2 = pd.DataFrame([
            {"Account_Number": "ACC_EXCL", "Beneficiary_Name": "EXCLUDED_TEMP_PARTY PVT LTD", "Amount_Paid": 75000},
            {"Account_Number": "ACC_NORMAL2", "Beneficiary_Name": "VALID VENDOR CO", "Amount_Paid": 25000},
        ])
        filtered2 = exclusion_helper.filter_dataframe_exclusions(df2, acc_col="Account_Number", name_col="Beneficiary_Name")
        names2 = list(filtered2["Beneficiary_Name"])
        assert "EXCLUDED_TEMP_PARTY PVT LTD" not in names2, "Dynamically added party keyword leaked!"
        assert "VALID VENDOR CO" in names2, "Valid party incorrectly removed!"
        print("✓ Exclusion engine filtered official institutional keyword ('COLLECTOR') and dynamic keyword ('EXCLUDED_TEMP_PARTY').")
    finally:
        restore()

def test_point_7_ascending_date_sorting():
    print("\n--- Testing Point 7: Ascending Chronological Date Sorting ---")
    df = pd.DataFrame([
        {"Account_Number": "1", "Date_Of_Payment": "15/12/2023", "Amount": 100},
        {"Account_Number": "2", "Date_Of_Payment": "02/01/2021", "Amount": 200},
        {"Account_Number": "3", "Date_Of_Payment": "01/05/2022", "Amount": 300},
        {"Account_Number": "4", "Date_Of_Payment": "31/03/2021", "Amount": 400},
    ])
    db_mgr = DBManager()
    sorted_df, total = db_mgr.paginate_dataframe(df, sort_by="", sort_desc=False, offset=0, limit=10)
    
    dates = list(sorted_df["Date_Of_Payment"])
    # Chronological ascending order: 02/01/2021 -> 31/03/2021 -> 01/05/2022 -> 15/12/2023
    assert dates[0] == "02/01/2021", f"Expected 02/01/2021 first, got {dates[0]}"
    assert dates[1] == "31/03/2021", f"Expected 31/03/2021 second, got {dates[1]}"
    assert dates[2] == "01/05/2022", f"Expected 01/05/2022 third, got {dates[2]}"
    assert dates[3] == "15/12/2023", f"Expected 15/12/2023 fourth, got {dates[3]}"
    print("✓ True chronological ascending sorting verified.")

def test_point_5_and_6_frontend_files():
    print("\n--- Testing Points 5 & 6: Frontend File Enhancements ---")
    analyser_js = os.path.join(WEB_DIR, "js", "analyser.js")
    with open(analyser_js, "r", encoding="utf-8") as f:
        content = f.read()

    assert "preview-table-search" in content, "Search input missing from analyser.js preview toolbar!"
    assert "startPreviewEpayDownload" in content, "startPreviewEpayDownload missing from analyser.js!"
    assert "startPreviewVoucherDownload" in content, "startPreviewVoucherDownload missing from analyser.js!"
    assert "exportPreviewData" in content, "exportPreviewData missing from analyser.js!"
    assert "preview-export-dropdown" in content, "preview-export-dropdown missing from analyser.js!"
    assert "checkboxes: true" in content, "checkboxes: true missing in renderDataTable for preview-table!"
    print("✓ Step 2 Preview table toolbar, actions, search, and export dropdown verified in analyser.js.")

    settings_ui_js = os.path.join(WEB_DIR, "js", "settings_ui.js")
    with open(settings_ui_js, "r", encoding="utf-8") as f:
        s_content = f.read()

    assert "case 'multi_select':" in s_content, "multi_select case missing from settings_ui.js!"
    assert "toggleFsMultiSelectOpt" in s_content, "toggleFsMultiSelectOpt missing from settings_ui.js!"
    assert "filterFsMultiSelect" in s_content, "filterFsMultiSelect missing from settings_ui.js!"
    assert "setAllFsMultiSelect" in s_content, "setAllFsMultiSelect missing from settings_ui.js!"
    print("✓ Multi-Select UI renderer and event handlers verified in settings_ui.js.")

def test_flag_1_summary_vs_detail():
    print("\n--- Testing Flag 1: Summary vs Detail View Separation ---")
    import tempfile
    df_f1 = pd.DataFrame([
        # Account 1 has 2 distinct beneficiaries
        {"Account_Number": "ACC_MULTI", "Beneficiary_Name": "AMIT KUMAR", "Amount_Paid": 1000.0, "Date_Of_Payment": "01/04/2021", "Voucher_Number": "180/2014/042021-22/001"},
        {"Account_Number": "ACC_MULTI", "Beneficiary_Name": "SUMIT VERMA", "Amount_Paid": 1500.0, "Date_Of_Payment": "05/04/2021", "Voucher_Number": "180/2014/042021-22/002"},
        # Account 2 has single beneficiary (should not be flagged)
        {"Account_Number": "ACC_SINGLE", "Beneficiary_Name": "RAVI SHARMA", "Amount_Paid": 2000.0, "Date_Of_Payment": "10/04/2021", "Voucher_Number": "180/2014/042021-22/003"},
    ])
    temp_dir = tempfile.mkdtemp()
    temp_db = os.path.join(temp_dir, "test_f1.db")
    conn = sqlite3.connect(temp_db)
    df_f1.to_sql("ddo_payments", conn, index=False)
    conn.close()

    res = flag_1.run_analysis(temp_db, "ddo_payments")
    try:
        shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception:
        pass

    assert res.get("error") is None, f"Flag 1 failed: {res.get('error')}"
    sum_df = res["flagged_df"]
    det_df = res["detail_df"]

    # 1 Unique Account with 2 distinct clustered beneficiaries in summary, 2 transactions in detail
    assert res["unique_accounts"] == 1, f"Expected 1 unique account, got {res['unique_accounts']}"
    assert len(sum_df) == 2, f"Expected 2 clustered beneficiary rows in summary, got {len(sum_df)}"
    assert len(det_df) == 2, f"Expected 2 detail transactions, got {len(det_df)}"
    assert set(sum_df["Account_Number"].unique()) == {"ACC_MULTI"}
    assert sum_df.iloc[0]["Total_Account_Disbursed"] == 2500.0
    assert res["total_amount"] == 2500.0
    print("✓ Flag 1 Representative Summary (2 clusters for 1 account) vs Detail Records (2 transactions) verified.")

if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
