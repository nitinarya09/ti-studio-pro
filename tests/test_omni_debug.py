# -*- coding: utf-8 -*-
"""Hermetic tests for SearchService entity resolution across POL, PayRoll, and cached _current_results."""
import sqlite3
import pandas as pd

import merge_logic
import payroll_merge_logic
from api import TIStudioAPI
from services.search_service import SearchService


def test_search_service_resolves_account_party_and_cached_flags(tmp_path, monkeypatch):
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    con_pol = sqlite3.connect(str(pol_db))
    con_pol.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Voucher_Number TEXT,
            UTR_Number TEXT,
            VLC_DDO_CD TEXT,
            Amount_Paid REAL
        )
        """
    )
    con_pol.execute(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?)",
        ("11243310403", "VISHWAS RAWAT", "VCH100", "UTR001", "DDO1", 65000.0),
    )
    con_pol.commit()
    con_pol.close()

    con_pay = sqlite3.connect(str(pay_db))
    con_pay.execute(
        """
        CREATE TABLE salary_records (
            Account_Number TEXT,
            Employee_Name TEXT,
            Designation TEXT,
            Net_Salary REAL
        )
        """
    )
    con_pay.execute(
        "INSERT INTO salary_records VALUES (?, ?, ?, ?)",
        ("11243310403", "VISHWAS RAWAT", "Engineer", 55000.0),
    )
    con_pay.commit()
    con_pay.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(pol_db))
    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(pay_db))

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    api._current_results = {
        1: {"flagged_df": pd.DataFrame([{"Account_Number": "11243310403", "Party_Name": "VISHWAS RAWAT"}])}
    }
    svc = SearchService(api)

    short_res = svc.search_entity("a")
    assert short_res["found"] is False
    assert "at least 2" in short_res["error"]

    acc_res = svc.search_entity("11243310403")
    assert acc_res["found"] is True
    assert acc_res["total_matches"] >= 1
    assert 1 in acc_res["audit_flags_triggered"]

    name_res = svc.search_entity("VISHWAS RAWAT")
    assert name_res["found"] is True
    assert 1 in name_res["audit_flags_triggered"]
