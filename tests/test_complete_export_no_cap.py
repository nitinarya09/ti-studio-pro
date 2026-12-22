# -*- coding: utf-8 -*-
"""Hermetic tests verifying complete export without artificial row caps and clean sheet splitting."""
import sqlite3
import openpyxl
import pandas as pd

import export_helper
import merge_logic
from api import TIStudioAPI


def test_stream_to_excel_multi_part_no_cap(tmp_path, monkeypatch):
    """Verify rows exceeding MAX_ROWS_PER_SHEET split across Part 1..N sheets without dropping rows."""
    monkeypatch.setattr(export_helper, "MAX_ROWS_PER_SHEET", 25)
    df = pd.DataFrame(
        [{"Account_Number": f"ACC{i:04d}", "Party_Name": f"Party {i}", "Amount_Paid": float(1000 + i)} for i in range(65)]
    )
    out_xlsx = tmp_path / "split_export.xlsx"
    export_helper.stream_to_excel(str(out_xlsx), {"Detail Data": df})

    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert wb.sheetnames == [
        "Detail Data - Part 1",
        "Detail Data - Part 2",
        "Detail Data - Part 3",
    ]
    part_counts = []
    for name in wb.sheetnames:
        rows = list(wb[name].iter_rows(values_only=True))
        part_counts.append(len(rows) - 1)  # exclude header row
    wb.close()

    assert part_counts == [25, 25, 15]
    assert sum(part_counts) == 65


def test_load_flag_dfs_no_cap_reads_all_synthetic_rows(tmp_path, monkeypatch):
    """Verify ExportService._load_flag_dfs(detail_limit=None) reads 100% of synthetic summary and detail rows."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE flag_1_summary (Account_Number TEXT, Party_Name TEXT, Total_Amount REAL)")
    conn.executemany(
        "INSERT INTO flag_1_summary VALUES (?, ?, ?)",
        [(f"ACC{i:03d}", f"Vendor {i}", 10000.0 + i) for i in range(60)],
    )
    conn.execute("CREATE TABLE flag_1_detail (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL, Date_Of_Payment TEXT)")
    conn.executemany(
        "INSERT INTO flag_1_detail VALUES (?, ?, ?, ?)",
        [(f"ACC{i % 60:03d}", f"Vendor {i % 60}", 5000.0 + i, "15/01/2026") for i in range(120)],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    flagged_df, detail_df = api.export._load_flag_dfs(1, detail_limit=None)
    assert len(flagged_df) == 60
    assert len(detail_df) == 120
