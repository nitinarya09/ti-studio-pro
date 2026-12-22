import os
import sys
import json
import sqlite3
import pandas as pd
import pytest

p_dir = os.path.abspath("POL Analyser")
if p_dir not in sys.path:
    sys.path.insert(0, p_dir)

ws_dir = os.path.abspath(".")
if ws_dir not in sys.path:
    sys.path.insert(0, ws_dir)

import merge_logic
import flag_3
import settings_manager
from services.audit_service import AuditService


class MockAPI:
    def __init__(self, base_dir):
        self._current_results = {}
        self.calls = []
        self._base_dir = str(base_dir)
        self._settings = {"storage_root": str(base_dir / "storage")}

    def _push_call(self, method, data):
        self.calls.append((method, data))


@pytest.fixture
def synthetic_flag3_env(tmp_path, monkeypatch):
    """Create a hermetic SQLite database with >=60 Flag 3 accounts + isolated settings_pro.json."""
    orig_sf = settings_manager.SETTINGS_FILE
    tmp_settings = tmp_path / "settings_pro.json"
    src_settings = os.path.join(ws_dir, "settings_pro.json")
    data = {}
    if os.path.exists(src_settings):
        with open(src_settings, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    data.setdefault("flag_3", {})["min_payments"] = 2
    # Keep Check 3 broad for hermetic test data
    for k in ("year", "month", "treasury", "major_head"):
        if k in data["flag_3"]:
            data["flag_3"][k] = ""
    if "major_heads" in data["flag_3"]:
        data["flag_3"]["major_heads"] = []
    with open(tmp_settings, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=4)

    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    settings_manager.load_settings()

    rows = []
    sr = 1
    # 60 accounts with varying repetition counts (3..12 payments each) -> > 50 rows for pagination
    for i in range(60):
        acc = f"ACC3000{i:03d}"
        repeat_cnt = 3 + (i % 10)
        for j in range(repeat_cnt):
            rows.append({
                "SrNo": str(sr),
                "Account_Number": acc,
                "Party_Name": f"BENEFICIARY_{i:03d}",
                "Amount_Paid": float(1000 + (i * 10)),
                "Date_Of_Payment": f"{(j % 28) + 1:02d}/05/2025",
                "Voucher_Number": f"330/2056/052025-26/{sr:04d}",
                "Treasury": "330",
                "Major_Head": "2056",
                "Month": "05",
                "Year": "2025",
                "Bill_Type": "FVC Bill",
            })
            sr += 1

    # Single-payment decoy accounts (should NOT be flagged when min_payments=2)
    for k in range(15):
        rows.append({
            "SrNo": str(sr),
            "Account_Number": f"SINGLE99{k:03d}",
            "Party_Name": f"SINGLE_PARTY_{k:03d}",
            "Amount_Paid": 2500.0,
            "Date_Of_Payment": "10/06/2025",
            "Voucher_Number": f"330/2056/062025-26/{sr:04d}",
            "Treasury": "330",
            "Major_Head": "2056",
            "Month": "06",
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

    try:
        yield str(db_path), "ddo_payments", tmp_path
    finally:
        settings_manager.SETTINGS_FILE = orig_sf
        settings_manager.load_settings()


def test_flag3_run_analysis_direct(synthetic_flag3_env):
    db_name, table_name, _ = synthetic_flag3_env
    assert os.path.exists(db_name)

    res = flag_3.run_analysis(db_name, table_name)
    assert res is not None
    assert res.get("error") is None
    assert res.get("total_accounts") == 60
    assert res.get("total_payments") > 60
    assert res.get("total_amount") > 0.0
    assert res.get("flagged_df") is not None
    assert not res["flagged_df"].empty
    assert "Account Number" in res["flagged_df"].columns
    assert "Total Payments" in res["flagged_df"].columns
    assert "Total Amount Paid" in res["flagged_df"].columns
    assert res.get("has_detail") is True


def test_flag3_audit_service_execution(synthetic_flag3_env):
    _db_name, _table_name, tmp_path = synthetic_flag3_env
    api = MockAPI(tmp_path)
    service = AuditService(api)

    service._analysis_worker(3)

    complete_events = [data for method, data in api.calls if method == "onAnalysisComplete"]
    assert len(complete_events) == 1, "Expected exactly 1 onAnalysisComplete push event"
    data = complete_events[0]

    assert data.get("error") is None
    assert data.get("flag_num") == 3
    assert data.get("total_flagged_rows") == 60
    assert data.get("total_flagged_amount") > 0.0
    assert data.get("has_detail") is True
    assert data.get("total_detail_rows") > 60
    assert len(data.get("flagged", [])) > 0

    # Test summary pagination (50 per page across 60 summary rows)
    s_page = service.get_flag_page(3, view_type="summary", offset=0, limit=50)
    assert s_page.get("status") == "success"
    assert s_page.get("total") == 60
    assert len(s_page.get("rows", [])) == 50

    # Test detail pagination
    d_page = service.get_flag_page(3, view_type="detail", offset=0, limit=50)
    assert d_page.get("status") == "success"
    assert d_page.get("total") > 60
    assert len(d_page.get("rows", [])) == 50
