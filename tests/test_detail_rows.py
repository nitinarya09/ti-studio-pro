# -*- coding: utf-8 -*-
import sqlite3
import pandas as pd
import pytest
from unittest.mock import MagicMock
from services.audit_service import AuditService


@pytest.fixture
def mock_audit_service(tmp_path):
    mock_api = MagicMock()
    mock_api._current_results = {}
    service = AuditService(mock_api)
    return service, mock_api


def test_detail_rows_from_memory(mock_audit_service):
    service, mock_api = mock_audit_service
    df = pd.DataFrame({
        "Account_Number": ["111", "111", "222"],
        "Party_Name": ["Alice", "Bob", "Charlie"],
        "Amount_Paid": [100.0, 200.0, 300.0],
    })
    mock_api._current_results[1] = {
        "flag_num": 1,
        "detail_df": df,
        "flagged": [{"Account_Number": "111"}, {"Account_Number": "222"}],
    }

    res = service.get_flag_detail_rows(1, offset=0, limit=10)
    assert res["total_rows"] == 3
    assert len(res["rows"]) == 3
    assert res["columns"] == ["Account_Number", "Party_Name", "Amount_Paid"]


def test_detail_rows_subset_filtering(mock_audit_service):
    service, mock_api = mock_audit_service
    df = pd.DataFrame({
        "Account_Number": ["111", "111", "222"],
        "Party_Name": ["Alice", "Bob", "Charlie"],
        "Amount_Paid": [100.0, 200.0, 300.0],
    })
    mock_api._current_results[1] = {
        "flag_num": 1,
        "detail_df": df,
        "flagged": [{"Account_Number": "111"}, {"Account_Number": "222"}],
    }

    res = service.get_flag_detail_rows(1, offset=0, limit=10, checked_accounts=["111"])
    assert res["total_rows"] == 2
    assert len(res["rows"]) == 2
    assert all(r["Account_Number"] == "111" for r in res["rows"])


def test_detail_rows_fallback_sqlite_table(mock_audit_service, tmp_path, monkeypatch):
    service, mock_api = mock_audit_service
    db_file = str(tmp_path / "test_payments.db")
    conn = sqlite3.connect(db_file)
    df = pd.DataFrame({
        "Account_Number": ["555", "555", "777"],
        "Party_Name": ["Dev1", "Dev2", "Dev3"],
        "Amount_Paid": [500.0, 600.0, 700.0],
    })
    df.to_sql("flag_1_detail", conn, index=False)
    conn.close()

    import merge_logic
    monkeypatch.setattr(merge_logic, "DB_NAME", db_file)

    # Simulate restored session with NO in-memory detail_df
    mock_api._current_results[1] = {
        "flag_num": 1,
        "flagged": [{"Account_Number": "555"}, {"Account_Number": "777"}],
        "detail": [],
    }

    res = service.get_flag_detail_rows(1, offset=0, limit=10)
    assert res["total_rows"] == 3
    assert len(res["rows"]) == 3
    assert "Account_Number" in res["columns"]


def test_detail_rows_fallback_ddo_payments(mock_audit_service, tmp_path, monkeypatch):
    service, mock_api = mock_audit_service
    db_file = str(tmp_path / "test_ddo.db")
    conn = sqlite3.connect(db_file)
    df = pd.DataFrame({
        "Account_Number": ["999", "999", "888", "111"],
        "Party_Name": ["P1", "P2", "P3", "P4"],
        "Amount_Paid": [10.0, 20.0, 30.0, 40.0],
        "Voucher_Number": ["V1", "V2", "V3", "V4"],
    })
    df.to_sql("ddo_payments", conn, index=False)
    conn.close()

    import merge_logic
    monkeypatch.setattr(merge_logic, "DB_NAME", db_file)
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")

    # Simulate restored session with flagged accounts only
    mock_api._current_results[1] = {
        "flag_num": 1,
        "flagged": [{"Account_Number": "999"}, {"Account_Number": "888"}],
        "detail": [],
    }

    res = service.get_flag_detail_rows(1, offset=0, limit=10)
    # Accounts 999 and 888 have 3 rows in total in ddo_payments
    assert res["total_rows"] == 3
    assert len(res["rows"]) == 3
    assert set(r["Account_Number"] for r in res["rows"]) == {"999", "888"}
