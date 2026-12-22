# -*- coding: utf-8 -*-
"""Hermetic tests for CrossAuditService dataset discovery, ghost employee detection, and pagination."""
import sqlite3
import pandas as pd

import merge_logic
import payroll_merge_logic
from api import TIStudioAPI


def test_cross_service_discovery_and_ghost_employee_check(tmp_path, monkeypatch):
    storage_dir = tmp_path / "storage"
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    con_pol = sqlite3.connect(str(pol_db))
    con_pol.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Party_Code TEXT,
            Voucher_Number TEXT,
            Amount_Paid REAL,
            Bill_Type TEXT,
            VLC_DDO_CD TEXT
        )
        """
    )
    con_pol.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("0011223344", "M/S SHADOW SUPPLIERS", "P01", "VCH10", 75000.0, "FVC Bill", "DDO1"),
            ("0099887766", "LEGIT VENDOR", "P02", "VCH11", 12000.0, "FVC Bill", "DDO1"),
        ],
    )
    con_pol.commit()
    con_pol.close()

    con_pay = sqlite3.connect(str(pay_db))
    con_pay.execute(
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
    con_pay.execute(
        "INSERT INTO salary_data VALUES (?, ?, ?, ?, ?, ?)",
        ("11223344", "RAMESH KUMAR", "EMP101", "Accountant", "PWD Div 1", "DDO1"),
    )
    con_pay.commit()
    con_pay.close()

    monkeypatch.setattr(merge_logic, "DB_NAME", str(pol_db))
    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(pay_db))

    api = TIStudioAPI({"storage_root": str(storage_dir)}, str(tmp_path))
    reg_pol = api.cross_audit.inspect_and_register_dataset(str(pol_db), "pol")
    reg_pay = api.cross_audit.inspect_and_register_dataset(str(pay_db), "payroll")
    assert reg_pol.get("error") is None
    assert reg_pay.get("error") is None

    available = api.cross_audit.get_available_datasets()
    assert any(d["path"] == str(pol_db) for d in available["pol_datasets"])
    assert any(d["path"] == str(pay_db) for d in available["payroll_datasets"])

    ghost = api.cross_audit.run_ghost_employee_check({"pol_db": str(pol_db), "payroll_db": str(pay_db)})
    assert ghost.get("error") is None
    assert ghost["total_cases"] == 1
    assert ghost["rows"][0]["Employee_Name"] == "RAMESH KUMAR"
    assert ghost["rows"][0]["POL_Beneficiary_Name"] == "M/S SHADOW SUPPLIERS"


def test_cross_service_in_memory_pagination_and_search(tmp_path):
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    api.cross_audit._results_cache["ALL"] = pd.DataFrame([
        {"Account_Number": "ACC1", "POL_Payee_Name": "ALPHA TRADERS", "Audit_Flag": "CR-01"},
        {"Account_Number": "ACC2", "POL_Payee_Name": "BETA SUPPLIERS", "Audit_Flag": "CR-04"},
        {"Account_Number": "ACC3", "POL_Payee_Name": "ALPHA MOTORS", "Audit_Flag": "CR-06"},
    ])

    page = api.cross_audit.get_reconciliation_page(check_id="ALL", offset=1, limit=2)
    assert page["total_count"] == 3
    assert len(page["rows"]) == 2

    searched = api.cross_audit.get_reconciliation_page(check_id="ALL", offset=0, limit=10, search="alpha")
    assert searched["total_count"] == 2
    assert len(searched["rows"]) == 2
