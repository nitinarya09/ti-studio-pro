# -*- coding: utf-8 -*-
"""
Verification tests for TI Studio Pro v3.4.3:
1. Retention of VLC Detailed Classification columns in Details tab of all checks.
2. Hiding of disabled checks (Checks 21, 22, 32, 33) from the sidebar.
3. Clean ordering and non-duplication of check serial numbers.
4. Complete removal of "99" from Red Flag Dashboard.
"""

import sys
import os
import re
import pandas as pd
import pytest

# Ensure POL Analyser and project root are in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "POL Analyser"))


def test_ddo_helper_vlc_columns_not_pruned_by_synonyms():
    import ddo_helper
    test_cols = [
        "Account Number", "Party Name", "Amount", "Date of Payment",
        "Voucher Number", "Bill Type", "DDO Code", "DDO Name",
        "VLC_MONTH", "VLC_YEAR", "VLC_SEC_MHCD", "VLC_VOU_NO",
        "VLC_GNCD", "VLC_GHCD", "VLC_SHCD", "VLC_DHCD", "VLC_SDCD",
        "VLC_AMOUNT", "VLC_REFUND", "VLC_DDO_CD",
        "Source_File"
    ]

    sorted_cols = ddo_helper.canonical_column_sort(test_cols, drop_synonyms=True)

    # Verify that ALL distinct VLC fields are preserved!
    expected_vlc = [
        "VLC_MONTH", "VLC_YEAR", "VLC_SEC_MHCD", "VLC_VOU_NO",
        "VLC_GNCD", "VLC_GHCD", "VLC_SHCD", "VLC_DHCD", "VLC_SDCD",
        "VLC_AMOUNT", "VLC_REFUND", "VLC_DDO_CD"
    ]
    for v_col in expected_vlc:
        assert v_col in sorted_cols, f"Column {v_col} was improperly dropped by canonical_column_sort!"

    # Verify Source_File is at the very end
    assert sorted_cols[-1] == "Source_File", "Source_File must be the final column"

    # Verify VLC columns come after primary POL columns
    acc_idx = sorted_cols.index("Account Number")
    amt_idx = sorted_cols.index("Amount")
    dhcd_idx = sorted_cols.index("VLC_DHCD")
    src_idx = sorted_cols.index("Source_File")

    assert acc_idx < amt_idx < dhcd_idx < src_idx, "Column ordering must place VLC fields after POL fields and before Source_File"


def test_audit_service_detail_view_vlc_columns_retained():
    from services.audit_service import AuditService

    svc = AuditService(api=None)

    # Test DataFrame with POL columns + VLC detailed classification columns
    data = {
        "Account_Number": ["111222333", "444555666"],
        "Party_Name": ["ALOK SHARMA", "NEHA VERMA"],
        "Amount_Paid": [15000.0, 25000.0],
        "VLC_DHCD": ["02", "04"],
        "VLC_SHCD": ["2018", "5504"],
        "VLC_AMOUNT": [15000.0, 25000.0],
        "VLC_GNCD": ["10", "12"],
        "VLC_GHCD": ["00", "01"],
        "VLC_SEC_MHCD": ["2052", "2225"]
    }
    df = pd.DataFrame(data)

    # 1. Summary df should have VLC columns pruned for Check 1 (non-VLC check)
    pruned_summary = svc._prune_vlc_cols_if_needed(df.copy(), 1)
    assert "VLC_DHCD" not in pruned_summary.columns
    assert "Account_Number" in pruned_summary.columns

    # 2. Detail rows method should preserve VLC columns in detail view
    # Mock _current_results
    svc._current_results[1] = {
        "flag_num": 1,
        "detail_df": df.copy(),
        "flagged": [{"Account_Number": "111222333"}]
    }

    res = svc.get_flag_detail_rows(1, offset=0, limit=100)
    assert "columns" in res
    assert "rows" in res
    assert len(res["rows"]) == 2
    # Ensure VLC columns are present in columns and rows
    assert "VLC_DHCD" in res["columns"], f"VLC_DHCD missing from detail columns: {res['columns']}"
    assert "VLC_AMOUNT" in res["columns"], f"VLC_AMOUNT missing from detail columns: {res['columns']}"
    assert res["rows"][0].get("VLC_DHCD") in ("02", 2)


def test_sidebar_categories_order_and_no_99():
    analyser_js_path = os.path.join(BASE_DIR, "web", "js", "analyser.js")
    with open(analyser_js_path, "r", encoding="utf-8") as f:
        js_content = f.read()

    # 1. Verify FLAG_CATEGORIES does NOT contain 99
    cat_match = re.search(r'var\s+FLAG_CATEGORIES\s*=\s*(\[[\s\S]*?\]);', js_content)
    assert cat_match, "FLAG_CATEGORIES not found in analyser.js"
    cat_json_str = cat_match.group(1)

    assert "99" not in cat_json_str, "Flag 99 must NOT be present in FLAG_CATEGORIES!"

    # 2. Verify all flags in FLAG_CATEGORIES are in strictly ascending order:
    # 1..6, 7..15, 16..17, 18..20, 21..23, 32..34
    all_flags = [int(n) for n in re.findall(r'\b(\d+)\b', cat_json_str)]
    expected_order = [
        1, 2, 3, 4, 5, 6,
        7, 8, 9, 10, 11, 12, 13, 14, 15,
        16, 17,
        18, 19, 20,
        21, 22, 23,
        32, 33, 34
    ]
    assert all_flags == expected_order, f"Flag order in FLAG_CATEGORIES is out of order: {all_flags} != {expected_order}"


def test_sidebar_filtering_of_disabled_checks():
    analyser_js_path = os.path.join(BASE_DIR, "web", "js", "analyser.js")
    with open(analyser_js_path, "r", encoding="utf-8") as f:
        js_content = f.read()

    # Verify renderFlagItemsList filters flags with isAuditCheckEnabled
    assert "isAuditCheckEnabled" in js_content
    assert "var enabledFlags = (cat.flags || []).filter(function(num)" in js_content
    assert "if (enabledFlags.length === 0) return;" in js_content


def test_default_disabled_checks_in_settings():
    import settings_manager
    # Checks 21, 22, 32, 33 must be disabled by default
    assert not settings_manager.is_check_enabled(21), "Check 21 (March Rush) must be disabled by default"
    assert not settings_manager.is_check_enabled(22), "Check 22 (Ghost Employee) must be disabled by default"
    assert not settings_manager.is_check_enabled(32), "Check 32 (FVC Labour) must be disabled by default"
    assert not settings_manager.is_check_enabled(33), "Check 33 (MH 2245 Aapda) must be disabled by default"

    # Core checks must be enabled by default
    assert settings_manager.is_check_enabled(1)
    assert settings_manager.is_check_enabled(4)
    assert settings_manager.is_check_enabled(6)
    assert settings_manager.is_check_enabled(15)
    assert settings_manager.is_check_enabled(16)
    assert settings_manager.is_check_enabled(18)
    assert settings_manager.is_check_enabled(23)


if __name__ == "__main__":
    pytest.main(["-v", __file__])
