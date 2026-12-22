# -*- coding: utf-8 -*-
"""
Tests for Check 23 (Near-Duplicate Permutations) and Check 34 (VLC vs POL Reconciliation),
and verification that all checks [17, 18, 19, 20, 21, 22, 23, 32, 33, 34] execute cleanly.
"""
import os
import sys
import pytest
import duckdb
import pandas as pd
import numpy as np

# Ensure paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
ANALYSER_DIR = os.path.join(BASE_DIR, "POL Analyser")
if ANALYSER_DIR not in sys.path:
    sys.path.insert(0, ANALYSER_DIR)

import flag_23
import flag_34
from services.audit_service import AuditService
import merge_logic


def test_flag_23_synthetic():
    """Verify Flag 23 logic on synthetic data with known fraud patterns."""
    data = {
        "Account_Number": [
            "10000000001", "10000000001", # Trailing zero: 12500 -> 125000 (10x)
            "20000000002", "20000000002", # Leading digit: 50000 -> 250000 (+2)
            "30000000003", "30000000003", # 4-digit prefix: 11868 -> 1186020 (100x approx)
            "40000000004", "40000000004", # Normal distinct amounts: 10000 and 20000 (no pattern)
        ],
        "Amount_Paid": [
            12500.0, 125000.0,
            50000.0, 250000.0,
            11868.0, 1186020.0,
            10000.0, 20000.0,
        ],
        "Party_Name": [
            "Vendor Alpha", "Vendor Alpha",
            "Vendor Beta", "Vendor Beta",
            "Vendor Gamma", "Vendor Gamma",
            "Vendor Delta", "Vendor Delta"
        ],
        "Voucher_Number": [
            "VCH-01", "VCH-02",
            "VCH-03", "VCH-04",
            "VCH-05", "VCH-06",
            "VCH-07", "VCH-08"
        ],
        "Date_of_Payment": [
            "01/04/2023", "15/04/2023",
            "05/05/2023", "20/05/2023",
            "10/06/2023", "25/06/2023",
            "01/07/2023", "15/07/2023"
        ],
        "DDO_Code": [
            "DDO-1", "DDO-1",
            "DDO-2", "DDO-2",
            "DDO-3", "DDO-3",
            "DDO-4", "DDO-4"
        ]
    }
    df = pd.DataFrame(data)
    cols = flag_23._resolve_columns(list(df.columns))
    assert cols is not None

    con = duckdb.connect()
    con.register("df_synth", df)
    res = flag_23._run_duckdb_flag_23(con, "df_synth", cols)
    con.close()

    assert res["error"] is None
    flagged = res["flagged_df"]
    assert len(flagged) == 3, f"Expected 3 flagged pairs, got {len(flagged)}"

    accs = set(flagged["Account Number"])
    assert "10000000001" in accs
    assert "20000000002" in accs
    assert "30000000003" in accs
    assert "40000000004" not in accs

    # Verify pattern classifications
    patterns = dict(zip(flagged["Account Number"], flagged["Fraud Pattern Detected"]))
    assert "Trailing Zero" in patterns["10000000001"]
    assert "Leading Digit" in patterns["20000000002"]
    assert "4-Digit" in patterns["30000000003"]

    # Verify detail_df
    detail = res["detail_df"]
    assert not detail.empty
    assert "Permutation Role" in detail.columns
    assert set(detail["Permutation Role"]) == {"BASE AMOUNT", "INFLATED / PERMUTED"}


def test_flag_34_synthetic():
    """Verify Flag 34 VLC vs POL reconciliation on synthetic data."""
    data = {
        "Voucher_Number": [
            "VCH-EXACT", "VCH-EXACT",       # 2 POL tx summing to 100,000, VLC = 100,000 (reconciled)
            "VCH-TDS", "VCH-TDS",           # 2 POL tx summing to 98,000, VLC = 100,000 (2% IT-TDS)
            "VCH-EXCESS",                   # 1 POL tx = 150,000, VLC = 100,000 (50,000 excess!)
        ],
        "Amount_Paid": [
            60000.0, 40000.0,
            50000.0, 48000.0,
            150000.0
        ],
        "VLC_AMOUNT": [
            100000.0, 100000.0,
            100000.0, 100000.0,
            100000.0
        ],
        "VLC_VOU_NO": ["1", "1", "2", "2", "3"],
        "Account_Number": ["ACC-1", "ACC-2", "ACC-3", "ACC-4", "ACC-5"],
        "Party_Name": ["Party A", "Party B", "Party C", "Party D", "Party E"],
        "Date_of_Payment": ["01/04/2023"] * 5,
        "DDO_Code": ["DDO-1"] * 5,
        "Major_Head": ["2202"] * 5
    }
    df = pd.DataFrame(data)
    cols = flag_34._resolve_columns(list(df.columns))
    assert cols is not None

    con = duckdb.connect()
    con.register("df_synth_vlc", df)
    res = flag_34._run_duckdb_flag_34(con, "df_synth_vlc", cols, {"min_difference": 1.0})
    con.close()

    assert res["error"] is None
    flagged = res["flagged_df"]
    assert len(flagged) == 2, f"Expected 2 mismatched vouchers, got {len(flagged)}"

    vchs = dict(zip(flagged["Voucher Number"], flagged["Discrepancy Type"]))
    assert "VCH-EXACT" not in vchs
    assert "TREASURY_DEDUCTION" in vchs["VCH-TDS"]
    assert "EXCESS_POL_DISBURSEMENT" in vchs["VCH-EXCESS"]

    # Verify risk levels
    risks = dict(zip(flagged["Voucher Number"], flagged["Risk Level"]))
    assert risks["VCH-EXCESS"] == "CRITICAL REVIEW"


def test_live_execution_flags(tmp_path, monkeypatch):
    """Verify execution of checks 17, 18, 19, 20, 21, 22, 23, 32, 33, 34 on a hermetic synthetic dataset."""
    import sqlite3
    from api import TIStudioAPI

    db_path = tmp_path / "all_flags_synth.db"
    table = "ddo_payments"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        f"""
        CREATE TABLE {table} (
            Treasury TEXT,
            Year TEXT,
            Month TEXT,
            DDO_Code TEXT,
            Major_Head TEXT,
            Bill_Type TEXT,
            Bill_Reference_No TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            Account_Number TEXT,
            Party_Name TEXT,
            Party_Code TEXT,
            Amount_Paid REAL,
            Narration TEXT,
            VLC_VOU_NO TEXT,
            VLC_AMOUNT REAL,
            VLC_DHCD TEXT,
            VLC_SHCD TEXT,
            VLC_GHCD TEXT,
            VLC_SEC_MHCD TEXT,
            VLC_DDO_CD TEXT,
            VLC_MONTH TEXT,
            VLC_YEAR TEXT
        )
        """
    )
    pol_rows = [
        ("0100", "2025-26", "06", "DDO1", "2055", "FVC Bill", "REF1", "VCH01", "10/06/2025", "ACC101", "Vendor Alpha", "P01", 12500.0, "Office supplies", "VCH01", 12500.0, "31", "0101", "101", "2055", "DDO1", "06", "2025"),
        ("0100", "2025-26", "06", "DDO1", "2055", "FVC Bill", "REF1", "VCH01", "10/06/2025", "ACC102", "Vendor Beta", "P02", 125000.0, "Equipment purchase", "VCH01", 125000.0, "31", "0101", "101", "2055", "DDO1", "06", "2025"),
        ("0100", "2025-26", "09", "DDO1", "2055", "FVC Bill", "REF2", "VCH02", "15/09/2025", "ACC101", "Vendor Alpha", "P01", 15000.0, "Stationery", "VCH02", 15000.0, "31", "0101", "101", "2055", "DDO1", "09", "2025"),
        ("0100", "2025-26", "09", "DDO1", "2055", "FVC Bill", "REF2", "VCH02", "15/09/2025", "ACC102", "Vendor Beta", "P02", 18000.0, "Daily labour mazdoor wages", "VCH02", 18000.0, "02", "0101", "101", "2055", "DDO1", "09", "2025"),
        ("0100", "2025-26", "03", "DDO1", "2245", "FVC Bill", "REF3", "VCH03", "28/03/2026", "ACC301", "Relief Recipient", "P03", 50000.0, "Aapda relief fund", "VCH03", 50000.0, "50", "0102", "102", "2245", "DDO1", "03", "2026"),
        ("0100", "2025-26", "03", "DDO2", "2245", "FVC Bill", "REF4", "VCH04", "29/03/2026", "ACC301", "Relief Recipient", "P03", 60000.0, "Flood relief ex-gratia", "VCH04", 60000.0, "50", "0102", "102", "2245", "DDO2", "03", "2026"),
        ("0100", "2025-26", "03", "DDO1", "2055", "FVC Bill", "REF5", "VCH34", "30/03/2026", "ACC999", "GHOST WORKER", "P99", 120000.0, "Excess payment & ghost payee", "VCH34", 100000.0, "31", "0101", "101", "2055", "DDO1", "03", "2026"),
    ]
    conn.executemany(
        f"INSERT INTO {table} VALUES ({','.join(['?'] * 23)})",
        pol_rows,
    )
    conn.commit()
    conn.close()

    pay_db = tmp_path / "salary_data.db"
    pconn = sqlite3.connect(str(pay_db))
    pconn.execute(
        """
        CREATE TABLE salary_data (
            Bank_A_c_No TEXT,
            Employee_Name TEXT,
            Employee_Code TEXT,
            Designation TEXT,
            ddo_name TEXT,
            ddo_code TEXT
        )
        """
    )
    pconn.execute(
        "INSERT INTO salary_data VALUES (?, ?, ?, ?, ?, ?)",
        ("ACC999", "GHOST WORKER", "EMP001", "Peon", "PWD Div 1", "DDO1"),
    )
    pconn.commit()
    pconn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", table)

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    api.cross_audit.inspect_and_register_dataset(str(db_path), "pol")
    api.cross_audit.inspect_and_register_dataset(str(pay_db), "payroll")

    svc = AuditService(api)
    flags_to_test = [17, 18, 19, 20, 21, 22, 23, 32, 33, 34]

    for f in flags_to_test:
        res = svc._run_flag_function(f, str(db_path), table)
        assert res is not None, f"Flag {f} returned None"
        assert res.get("error") is None, f"Flag {f} returned error: {res.get('error')}"
        assert "flagged_df" in res or "flagged" in res or "rows" in res, f"Flag {f} missing result payload"
        assert "flagged_df" in res or "flagged" in res, f"Flag {f} missing flagged_df/flagged"
