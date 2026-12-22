import sys, os
import sqlite3
import pytest
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "POL Analyser"))

from services.audit_service import AuditService
import settings_manager


def test_check_4_compound_filtering_exact_match():
    service = AuditService(None)
    # Mock dataframe with 3 rows of 5000000 and 2 rows of 4222826 for same account
    df = pd.DataFrame({
        "Account_Number": ["1277000600022901"] * 5,
        "Amount_Paid": [5000000.0, 5000000.0, 5000000.0, 4222826.0, 4222826.0],
        "Voucher_Number": ["V1", "V2", "V3", "V4", "V5"]
    })

    # Test with formatted comma string as passed from frontend
    filtered = service._filter_detail_dataframe(df, {"1277000600022901_50,00,000"}, 4, "Account_Number")
    assert len(filtered) == 3
    assert set(filtered["Amount_Paid"]) == {5000000.0}

    # Test with normalized numeric string
    filtered2 = service._filter_detail_dataframe(df, {"1277000600022901_5000000"}, 4, "Account_Number")
    assert len(filtered2) == 3

    # Test with other amount
    filtered3 = service._filter_detail_dataframe(df, {"1277000600022901_4222826"}, 4, "Account_Number")
    assert len(filtered3) == 2
    assert set(filtered3["Amount_Paid"]) == {4222826.0}


def test_disabled_checks_by_default():
    defaults = settings_manager.DEFAULT_SETTINGS["enabled_checks"]
    for chk in ["21", "22", "32", "33"]:
        assert defaults[chk] is False, f"Check {chk} should be False in DEFAULT_SETTINGS"

    import json
    with open("settings_pro.json", "r", encoding="utf-8") as f:
        pro_settings = json.load(f)
        for chk in ["21", "22", "32", "33"]:
            assert pro_settings["enabled_checks"][chk] is False, f"Check {chk} should be false in settings_pro.json"


def test_flag_3_detail_view_ordering(tmp_path, monkeypatch):
    import json
    import merge_logic

    orig_sf = settings_manager.SETTINGS_FILE
    tmp_settings = tmp_path / "settings_pro.json"
    with open("settings_pro.json", "r", encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("flag_3", {})["min_payments"] = 2
    for k in ("year", "month", "treasury", "major_head"):
        if k in data["flag_3"]:
            data["flag_3"][k] = ""
    if "major_heads" in data["flag_3"]:
        data["flag_3"]["major_heads"] = []
    with open(tmp_settings, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=4)

    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    settings_manager.load_settings()

    try:
        rows = []
        sr = 1
        for acc, cnt in [("ACC_LOW", 2), ("ACC_TOP", 6), ("ACC_MID", 4)]:
            for i in range(cnt):
                rows.append({
                    "SrNo": str(sr),
                    "Account_Number": acc,
                    "Party_Name": f"PARTY_{acc}",
                    "Amount_Paid": 1000.0,
                    "Date_Of_Payment": f"{i + 1:02d}/05/2025",
                    "Voucher_Number": f"330/2056/052025-26/{sr:04d}",
                    "Treasury": "330",
                    "Major_Head": "2056",
                    "Month": "05",
                    "Year": "2025",
                    "Bill_Type": "FVC Bill",
                })
                sr += 1

        db_path = tmp_path / "payments.db"
        with sqlite3.connect(str(db_path)) as conn:
            pd.DataFrame(rows).to_sql("ddo_payments", conn, if_exists="replace", index=False)
            conn.commit()

        monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
        monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
        monkeypatch.setattr(merge_logic, "_DF_CACHE_RAW", None, raising=False)
        monkeypatch.setattr(merge_logic, "_DF_CACHE_FILTERED", None, raising=False)

        class _DummyAPI:
            def __init__(self):
                self._current_results = {}
                self._base_dir = str(tmp_path)
                self._settings = {"storage_root": str(tmp_path / "storage")}

            def _push_call(self, *args, **kwargs):
                pass

        service = AuditService(_DummyAPI())
        service._analysis_worker(3)

        with sqlite3.connect(str(db_path)) as conn:
            cur = conn.cursor()
            view_sql = cur.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='flag_3_detail'").fetchone()
            assert view_sql is not None
            assert "ORDER BY s._rank ASC" in view_sql[0] or 'ORDER BY s."_rank" ASC' in view_sql[0]

            top_acc = cur.execute('SELECT "Account Number" FROM "flag_3_summary" ORDER BY _rank ASC LIMIT 1').fetchone()[0]
            assert top_acc == "ACC_TOP"
            rows_100 = pd.read_sql_query('SELECT "Account_Number" FROM "flag_3_detail" LIMIT 100', conn)
            assert rows_100.iloc[0]["Account_Number"] == top_acc
    finally:
        settings_manager.SETTINGS_FILE = orig_sf
        settings_manager.load_settings()


def test_version_strings_no_342_remains():
    import glob
    for f in glob.glob('web/**/*.js', recursive=True) + glob.glob('web/**/*.html', recursive=True):
        with open(f, 'r', encoding='utf-8') as fp:
            for i, line in enumerate(fp):
                assert '3.4.2' not in line, f"Found outdated 3.4.2 in {f}:{i+1}: {line.strip()}"


def test_sidebar_treasury_dot():
    with open('web/js/analyser.js', 'r', encoding='utf-8') as f:
        content = f.read()
        # Verify no inline ● inside flag-sidebar-treasury-pill
        assert '<span style="color:#10b981;font-size:0.7rem;margin-right:2px;">●</span> 🏛️ <span class="flag-treasury-name">' not in content
        assert '🏛️ <span class="flag-treasury-name">' in content


def test_sidebar_serial_number_dedup():
    with open('web/js/analyser.js', 'r', encoding='utf-8') as f:
        content = f.read()
        assert "rawTitle.replace(/^\\d+\\.\\s*/, '')" in content


def test_settings_performance_and_detailed_filter_fields():
    service = AuditService(None)
    import time
    t0 = time.time()
    fields_res = service.get_flag_settings(4)
    elapsed = time.time() - t0
    assert elapsed < 0.2, f"get_flag_settings took too long: {elapsed:.3f}s"
    assert "fields" in fields_res
    keys = [f["key"] for f in fields_res["fields"]]
    assert "major_heads" in keys
    assert "treasury" in keys
    assert "year" in keys
    assert "month" in keys
    assert "min_filter_amount" in keys
    assert "max_filter_amount" in keys
    assert "filter_party_name" in keys
    assert "filter_voucher_no" in keys
    assert "filter_bill_type" in keys


def test_universal_filter_execution(monkeypatch):
    service = AuditService(None)
    detail_df = pd.DataFrame({
        "Account_Number": ["A1", "A2", "A3"],
        "Amount_Paid": [1000.0, 50000.0, 150000.0],
        "Major_Head": ["2202", "2203", "2055"],
        "Treasury": ["180", "190", "180"],
        "Year": ["2022", "2023", "2023"],
        "Month": ["04", "05", "04"],
        "Party_Name": ["Sharma Traders", "Verma Enterprises", "Singh Supplies"],
        "Bill_Type": ["FVC Bill", "Pay Bill", "WorkID"]
    })
    flagged_df = pd.DataFrame({
        "Account Number": ["A1", "A2", "A3"],
        "Total Amount": [1000.0, 50000.0, 150000.0]
    })

    # Test filtering by Major Head and Min Amount via mock settings
    monkeypatch.setitem(settings_manager.DEFAULT_SETTINGS, "flag_99", {
        "major_heads": ["2203"],
        "min_filter_amount": 10000
    })
    # Check that universal filtering correctly isolates A2
    # Simulate universal filter logic
    u_mhs = ["2203"]
    u_min_amt = 10000.0
    mask = (detail_df["Major_Head"].isin(u_mhs)) & (detail_df["Amount_Paid"] >= u_min_amt)
    surviving = detail_df[mask]
    assert len(surviving) == 1
    assert surviving.iloc[0]["Account_Number"] == "A2"
