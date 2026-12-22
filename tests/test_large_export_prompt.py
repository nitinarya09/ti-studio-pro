# -*- coding: utf-8 -*-
"""Hermetic tests verifying >1M-row export warning prompt and single_csv streaming ZIP export."""
import csv
import io
import sqlite3
import zipfile

import merge_logic
from api import TIStudioAPI


def test_large_export_prompts_over_1m_rows(tmp_path, monkeypatch):
    """Verify export_to_excel prompts for CSV choice when detail row count exceeds 1,000,000."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    monkeypatch.setattr(api.export, "_get_flag_detail_row_count", lambda flag_num: 1_500_000)

    res = api.export.export_to_excel(3, data_key="flagged")
    assert isinstance(res, dict)
    assert res.get("prompt_large_dataset") is True
    assert res.get("flag_num") == 3
    assert res.get("total_rows") == 1_500_000


def test_large_export_single_csv_streams_zip(tmp_path, monkeypatch):
    """Verify large_format_choice='single_csv' streams SQLite summary and detail CSVs into a ZIP archive."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE flag_3_summary (Account_Number TEXT, Party_Name TEXT, Total_Amount REAL)")
    conn.execute("INSERT INTO flag_3_summary VALUES (?, ?, ?)", ("ACC101", "RAMESH KUMAR", 55000.0))
    conn.execute("CREATE TABLE flag_3_detail (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL, Date_Of_Payment TEXT)")
    conn.executemany(
        "INSERT INTO flag_3_detail VALUES (?, ?, ?, ?)",
        [
            ("ACC101", "RAMESH KUMAR", 25000.0, "10/01/2026"),
            ("ACC101", "RAMESH KUMAR", 30000.0, "20/01/2026"),
        ],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    out_zip = tmp_path / "Flag3_SingleCSV.zip"
    monkeypatch.setattr(api, "save_file_dialog", lambda default_name="": str(out_zip))

    res = api.export.export_to_excel(3, data_key="detail", large_format_choice="single_csv")
    assert res == {"started": True}
    api.export._last_csv_thread.join(timeout=15)

    assert out_zip.exists()
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("Summary.csv") for n in names)
        assert any(n.endswith("Detail.csv") for n in names)
        det_name = next(n for n in names if n.endswith("Detail.csv"))
        with zf.open(det_name) as bf:
            rows = list(csv.reader(io.TextIOWrapper(bf, encoding="utf-8-sig")))
        assert len(rows) == 3  # header + 2 detail rows
