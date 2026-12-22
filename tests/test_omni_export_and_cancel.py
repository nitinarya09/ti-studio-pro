# -*- coding: utf-8 -*-
"""Hermetic tests for export cancellation and Omni-Search 3-sheet entity dossier export."""
import sqlite3
import subprocess
import threading
import openpyxl

import export_helper
import merge_logic
from api import TIStudioAPI


class _WindowStub:
    def __init__(self):
        self.calls = []
        self.done = threading.Event()

    def evaluate_js(self, script):
        self.calls.append(script)
        if "showExportDoneDialog" in script or "showToast" in script:
            self.done.set()


def test_cancel_export_sets_flag_and_aborts_excel_stream(tmp_path, monkeypatch):
    """Verify api.cancel_export sets the cancellation event and stream_to_excel stops cleanly."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    res = api.cancel_export()
    assert res["status"] == "cancelled"
    assert api.export._export_cancelled.is_set()

    out_xlsx = tmp_path / "aborted.xlsx"
    import pandas as pd
    df = pd.DataFrame([{"Account_Number": f"A{i}", "Amount_Paid": i} for i in range(20)])
    # stream_to_excel aborts, returns False, and removes partial output when cancel_check is True
    completed = export_helper.stream_to_excel(
        str(out_xlsx),
        {"Sheet1": df},
        cancel_check=api.export._export_cancelled.is_set,
    )
    assert completed is False
    assert not out_xlsx.exists()


def test_export_entity_details_builds_three_sheets(tmp_path, monkeypatch):
    """Verify export_entity_details generates Dossier Summary, All Transactions, and Audit Red Flags sheets."""
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            VLC_DDO_CD TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("11243310403", "APEX TRADERS", 125000.0, "VCH01", "10/01/2026", "DDO1"),
            ("11243310403", "APEX TRADERS", 75000.0, "VCH02", "18/01/2026", "DDO2"),
        ],
    )
    conn.execute(
        "CREATE TABLE flag_1_detail (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL, Voucher_Number TEXT)"
    )
    conn.execute(
        "INSERT INTO flag_1_detail VALUES (?, ?, ?, ?)",
        ("11243310403", "APEX TRADERS", 125000.0, "VCH01"),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: None)
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    win = _WindowStub()
    api._window = win
    out_xlsx = tmp_path / "OmniSearch_Entity_Dossier.xlsx"

    res = api.export_entity_details("account", "11243310403", party_name="APEX TRADERS", target_filepath=str(out_xlsx))
    assert res.get("started") is True
    assert win.done.wait(timeout=15), "Entity dossier export did not signal completion"
    assert out_xlsx.exists()

    wb = openpyxl.load_workbook(out_xlsx, read_only=True)
    assert wb.sheetnames == ["Dossier Summary", "All Transactions", "Audit Red Flags"]
    tx_rows = list(wb["All Transactions"].iter_rows(values_only=True))
    flag_rows = list(wb["Audit Red Flags"].iter_rows(values_only=True))
    wb.close()

    # Header + 2 transactions + TOTAL row = 4
    assert len(tx_rows) == 4
    # Header + 1 flagged row = 2
    assert len(flag_rows) == 2
