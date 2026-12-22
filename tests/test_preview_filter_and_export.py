# -*- coding: utf-8 -*-
"""Hermetic tests for POLService preview filter options, multi-value filtering, pagination, and export."""
import os
import sqlite3
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import merge_logic
from services.pol_service import POLService


class DummyAPI:
    def __init__(self, tmp_path):
        self._base_dir = str(tmp_path)
        self._settings = {"storage_root": str(tmp_path / "storage")}
        self._merge_lock = None
        self.tmp_dir = str(tmp_path / "exports")
        os.makedirs(self.tmp_dir, exist_ok=True)

    def _push_call(self, *args, **kwargs):
        pass

    def save_file_dialog(self, default_name):
        return os.path.join(self.tmp_dir, default_name)


@pytest.fixture
def pol_preview_env(tmp_path, monkeypatch):
    """Create an isolated synthetic SQLite POL database with >=15 rows across multiple Major Heads."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            SrNo INTEGER,
            Treasury TEXT,
            Year TEXT,
            Month TEXT,
            DDO_Code TEXT,
            Major_Head TEXT,
            Bill_Type TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL
        )
        """
    )
    rows = []
    # 15 rows in Major_Head 2055 (ensures >10-row pagination slice test executes both pages)
    for idx in range(1, 16):
        rows.append((
            idx,
            "0100",
            "2025-26",
            f"{(idx % 3) + 1:02d}",
            f"DDO{(idx % 2) + 1}",
            "2055",
            "FVC Bill",
            f"VCH{idx:03d}",
            f"{(idx % 20) + 1:02d}/01/2026",
            f"110000{idx:04d}",
            f"PARTY_{idx:02d}",
            float(1500 + idx * 500),
        ))
    # Additional rows in Major_Head 2245 and 2202 for multi-value filter coverage
    rows.extend([
        (16, "0200", "2024-25", "04", "DDO3", "2245", "FVC Bill", "VCH016", "10/04/2025", "2200000001", "RELIEF VENDOR", 25000.0),
        (17, "0200", "2024-25", "05", "DDO3", "2245", "TA Bill", "VCH017", "15/05/2025", "2200000002", "TRAVEL VENDOR", 800.0),
        (18, "0300", "2025-26", "06", "DDO4", "2202", "Pay Bill", "VCH018", "20/06/2025", "3300000003", "EDU VENDOR", 42000.0),
    ])
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))

    api = DummyAPI(tmp_path)
    pol = POLService(api)
    return api, pol


def test_preview_filter_options(pol_preview_env):
    _, pol = pol_preview_env
    opts = pol.get_preview_filter_options()
    assert opts.get("status") == "success"
    assert len(opts.get("major_heads", [])) == 3
    assert len(opts.get("treasuries", [])) == 3
    assert len(opts.get("years", [])) == 2


def test_multi_value_major_heads_query(pol_preview_env):
    _, pol = pol_preview_env
    opts = pol.get_preview_filter_options()
    selected_mhs = opts.get("major_heads", [])[:3]
    assert len(selected_mhs) > 0
    res = pol.query_preview_data({"major_heads": selected_mhs}, page=1, page_size=50)
    assert res.get("status") == "success"
    assert len(res["rows"]) == 18
    assert res["total_filtered_rows"] == 18
    assert res["total_filtered_amount"] > 0


def test_combined_filters_and_comma_separation(pol_preview_env):
    _, pol = pol_preview_env
    opts = pol.get_preview_filter_options()
    selected_mhs = opts.get("major_heads", [])[:3]
    mh_str = ", ".join(selected_mhs)
    res = pol.query_preview_data({"major_heads": mh_str, "min_amount": 1000}, page=1, page_size=25)
    assert res.get("status") == "success"
    assert len(res["rows"]) == 17  # excludes VCH017 with Amount_Paid=800
    assert res["total_filtered_rows"] == 17


def test_pagination_slicing(pol_preview_env):
    _, pol = pol_preview_env
    p1 = pol.query_preview_data({"major_heads": ["2055"]}, page=1, page_size=10)
    p2 = pol.query_preview_data({"major_heads": ["2055"]}, page=2, page_size=10)
    assert p1["total_filtered_rows"] == 15
    assert len(p1["rows"]) == 10
    assert len(p2["rows"]) == 5

    def _row_key(r):
        if r.get("SrNo") is not None:
            return r["SrNo"]
        return tuple(sorted((k, str(v)) for k, v in r.items()))

    p1_keys = {_row_key(r) for r in p1["rows"]}
    p2_keys = {_row_key(r) for r in p2["rows"]}
    assert p1_keys.isdisjoint(p2_keys), "Overlap found between page 1 and page 2"


def test_export_preview_filtered_csv_and_excel(pol_preview_env):
    _, pol = pol_preview_env
    csv_res = pol.export_preview_filtered({"major_heads": ["2055"]}, export_format="csv")
    assert csv_res and csv_res.get("status") == "success"
    assert os.path.exists(csv_res["filepath"])
    assert os.path.getsize(csv_res["filepath"]) > 0

    xlsx_res = pol.export_preview_filtered({"major_heads": ["2055"]}, export_format="excel")
    assert xlsx_res and xlsx_res.get("status") == "success"
    assert os.path.exists(xlsx_res["filepath"])
    assert os.path.getsize(xlsx_res["filepath"]) > 0
