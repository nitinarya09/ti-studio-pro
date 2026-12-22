# -*- coding: utf-8 -*-
"""Hermetic tests verifying Flag summary-to-detail grouping alignment and chronological order."""
import datetime
import sqlite3
import pandas as pd
import pytest

import merge_logic
from api import TIStudioAPI


@pytest.fixture
def synthetic_grouped_flag_db(tmp_path, monkeypatch):
    """Build hermetic SQLite DB with grouped Flag 1 & Flag 3 tables ordered by _sort_rank and date."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))

    conn.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Bill_Type TEXT,
            Major_Head TEXT,
            Amount_Paid REAL,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("11243310403", "APEX TRADERS", "FVC Bill", "2245", 50000.0, "VCH01", "01/01/2026"),
    )

    # Flag 1 summary (case order: ACC_A then ACC_B)
    conn.execute(
        "CREATE TABLE flag_1_summary (Account_Number TEXT, Party_Name TEXT, Total_Amount REAL, _rank INTEGER, _sort_rank INTEGER)"
    )
    conn.executemany(
        "INSERT INTO flag_1_summary VALUES (?, ?, ?, ?, ?)",
        [
            ("ACC_A", "ENTITY ALPHA", 30000.0, 1, 0),
            ("ACC_B", "ENTITY BETA", 20000.0, 2, 1),
        ],
    )
    conn.execute(
        "CREATE TABLE flag_1_detail (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL, Date_Of_Payment TEXT, _rank INTEGER, _sort_rank INTEGER)"
    )
    conn.executemany(
        "INSERT INTO flag_1_detail VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("ACC_A", "ENTITY ALPHA", 10000.0, "05/01/2026", 1, 0),
            ("ACC_A", "ENTITY ALPHA", 20000.0, "18/02/2026", 1, 0),
            ("ACC_B", "ENTITY BETA", 12000.0, "10/01/2026", 2, 1),
            ("ACC_B", "ENTITY BETA", 8000.0, "22/03/2026", 2, 1),
        ],
    )

    # Flag 2 & Flag 3 summary/detail tables
    conn.execute(
        "CREATE TABLE flag_2_summary (Account_Number TEXT, Party_Name TEXT, Total_Amount REAL, _rank INTEGER, _sort_rank INTEGER)"
    )
    conn.execute("INSERT INTO flag_2_summary VALUES (?, ?, ?, ?, ?)", ("ACC_A", "ENTITY ALPHA", 15000.0, 1, 0))

    conn.execute(
        "CREATE TABLE flag_3_summary (Account_Number TEXT, Party_Name TEXT, Total_Amount REAL, _rank INTEGER, _sort_rank INTEGER)"
    )
    conn.executemany(
        "INSERT INTO flag_3_summary VALUES (?, ?, ?, ?, ?)",
        [
            ("ACC_Z", "ZETA ENTERPRISES", 90000.0, 1, 0),
            ("ACC_M", "MEGA TRADERS", 45000.0, 2, 1),
        ],
    )
    conn.execute(
        "CREATE TABLE flag_3_detail (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL, Date_Of_Payment TEXT, _rank INTEGER, _sort_rank INTEGER)"
    )
    conn.executemany(
        "INSERT INTO flag_3_detail VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("ACC_Z", "ZETA ENTERPRISES", 40000.0, "12/01/2026", 1, 0),
            ("ACC_Z", "ZETA ENTERPRISES", 50000.0, "03/02/2026", 1, 0),
            ("ACC_M", "MEGA TRADERS", 20000.0, "14/01/2026", 2, 1),
            ("ACC_M", "MEGA TRADERS", 25000.0, "19/02/2026", 2, 1),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    monkeypatch.setattr(api.pol, "db_path", str(db_path), raising=False)
    return api


def _parse_dmy(date_str):
    return datetime.datetime.strptime(date_str, "%d/%m/%Y")


def test_summary_and_detail_alignment_and_grouping(synthetic_grouped_flag_db):
    """Verify summary case order matches contiguous detail case blocks with zero skips."""
    api = synthetic_grouped_flag_db
    for flag_num in (1, 3):
        sum_page = api.get_flag_page(flag_num, view_type="flagged", offset=0, limit=50)
        det_page = api.get_flag_page(flag_num, view_type="detail", offset=0, limit=50)

        assert sum_page.get("status") == "success"
        assert det_page.get("status") == "success"

        sum_accs = [r["Account_Number"] for r in sum_page["rows"]]
        det_accs_ordered = []
        for r in det_page["rows"]:
            acc = r["Account_Number"]
            if not det_accs_ordered or det_accs_ordered[-1] != acc:
                det_accs_ordered.append(acc)

        assert det_accs_ordered == sum_accs


def test_detail_chronological_order_within_case(synthetic_grouped_flag_db):
    """Verify detail rows within each grouped entity are chronologically ordered via _align_detail_df_group_order and DB pages."""
    api = synthetic_grouped_flag_db

    # 1. Verify persisted DB order via get_flag_page
    det_page = api.get_flag_page(3, view_type="detail", offset=0, limit=50)
    assert det_page.get("status") == "success"
    last_date_by_acc = {}
    for row in det_page["rows"]:
        acc = row["Account_Number"]
        dt = _parse_dmy(row["Date_Of_Payment"])
        if acc in last_date_by_acc:
            assert dt >= last_date_by_acc[acc], f"Out-of-order date for {acc}: {dt} < {last_date_by_acc[acc]}"
        last_date_by_acc[acc] = dt

    # 2. Verify live alignment helper sorts shuffled detail rows by summary group + chronological date
    summary_df = pd.DataFrame([
        {"Account_Number": "ACC_Z", "Total_Amount": 90000.0},
        {"Account_Number": "ACC_M", "Total_Amount": 45000.0},
    ])
    shuffled_detail_df = pd.DataFrame([
        {"Account_Number": "ACC_M", "Amount_Paid": 25000.0, "Date_Of_Payment": "19/02/2026"},
        {"Account_Number": "ACC_Z", "Amount_Paid": 50000.0, "Date_Of_Payment": "03/02/2026"},
        {"Account_Number": "ACC_M", "Amount_Paid": 20000.0, "Date_Of_Payment": "14/01/2026"},
        {"Account_Number": "ACC_Z", "Amount_Paid": 40000.0, "Date_Of_Payment": "12/01/2026"},
    ])
    aligned = api.audit._align_detail_df_group_order(summary_df, shuffled_detail_df, flag_num=3)
    assert list(aligned["Account_Number"]) == ["ACC_Z", "ACC_Z", "ACC_M", "ACC_M"]
    assert list(aligned["Date_Of_Payment"]) == ["12/01/2026", "03/02/2026", "14/01/2026", "19/02/2026"]
