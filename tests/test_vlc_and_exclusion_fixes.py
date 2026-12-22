# -*- coding: utf-8 -*-
import os
import sys
import pytest
import pandas as pd
import sqlite3
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
POL_DIR = os.path.join(REPO_ROOT, "POL Analyser")
if POL_DIR not in sys.path:
    sys.path.insert(0, POL_DIR)

import settings_manager
import vlc_logic
import flag_1
import flag_4
import flag_14
from api import TIStudioAPI


def test_empty_vlc_linking_graceful():
    """Verify that a 0-row VLC CSV or Excel does not raise ValueError and returns stats gracefully."""
    with tempfile.NamedTemporaryFile(suffix=".csv", mode="w", delete=False, newline="") as f:
        # Write only header row (0 data rows)
        f.write("YEAR,MONTH,SEC_MHCD,VOU_NO,DDO_CD,DHCD,SHCD,AMOUNT\n")
        empty_csv = f.name

    try:
        # Create a sample POL DataFrame
        pol_df = pd.DataFrame([
            {"Voucher_Number": "1001", "Account_Number": "ACC01", "Party_Name": "Ramesh", "Amount_Paid": 5000}
        ])

        # Test DataFrame mode
        res_df, stats = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_file_path=empty_csv)
        assert res_df is not None
        assert len(res_df) == 1
        assert stats.get("total_vlc") == 0
        assert stats.get("matched") == 0
        assert "warning" in stats
    finally:
        if os.path.exists(empty_csv):
            os.remove(empty_csv)


def test_duckdb_flag1_exclusion_enforcement():
    """Verify that DuckDB Attempt 1 in flag_1.py properly excludes accounts matching party keywords."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        conn = sqlite3.connect(db_path)
        # Create table with one genuine mismatch account and one institutional account
        conn.execute("""
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL
        );
        """)
        # Genuine mismatch (same account, two completely different names)
        conn.execute("INSERT INTO ddo_payments VALUES ('ACC_GENUINE', 'RAMESH SHARMA', 5000);")
        conn.execute("INSERT INTO ddo_payments VALUES ('ACC_GENUINE', 'DINESH VERMA', 7000);")

        # Excluded institutional account (BSNL) with multiple names
        conn.execute("INSERT INTO ddo_payments VALUES ('ACC_BSNL', 'AO CASH BSNL GWALIOR', 15000);")
        conn.execute("INSERT INTO ddo_payments VALUES ('ACC_BSNL', 'TELECOM DISTRICT MANAGER BSNL', 20000);")

        conn.commit()
        conn.close()

        res = flag_1.run_analysis(db_path, "ddo_payments")
        assert res.get("error") is None

        flagged_df = res.get("flagged_df")
        flagged_accs = flagged_df["Account_Number"].tolist() if not flagged_df.empty else []

        # Genuine should be flagged
        assert "ACC_GENUINE" in flagged_accs, "Genuine mismatch account should be flagged"
        # BSNL must be excluded!
        assert "ACC_BSNL" not in flagged_accs, "BSNL account must be excluded from Check 1"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_api_vlc_and_custom_rule_delegations(tmp_path, monkeypatch):
    """Verify that TIStudioAPI exposes all VLC and Custom Rules endpoints."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    settings = {"storage_root": str(tmp_path / "storage")}
    api = TIStudioAPI(settings, str(tmp_path))

    # VLC endpoints
    assert hasattr(api, "get_vlc_presets")
    assert hasattr(api, "get_vlc_config")
    assert hasattr(api, "save_vlc_config")
    assert hasattr(api, "test_vlc_connection")
    assert hasattr(api, "start_vlc_db_extraction")
    assert hasattr(api, "cancel_vlc_db_extraction")
    assert hasattr(api, "link_vlc_dataset")
    assert hasattr(api, "get_vlc_scheme_summary")

    # Custom Rules endpoints
    assert hasattr(api, "get_custom_rules")
    assert hasattr(api, "save_custom_rule")
    assert hasattr(api, "delete_custom_rule")
    assert hasattr(api, "test_custom_rule")
    assert hasattr(api, "get_preset_recipes")

    # Test calling get_vlc_config
    cfg = api.get_vlc_config()
    assert isinstance(cfg, dict)
    assert "user" in cfg

    # Test calling get_preset_recipes
    recipes = api.get_preset_recipes()
    assert isinstance(recipes, list)
    assert len(recipes) > 0
