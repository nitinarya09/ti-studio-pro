# -*- coding: utf-8 -*-
"""Hermetic final verification tests for storage hygiene, API wiring, and CrossAuditService."""
import os
import sqlite3

from api import TIStudioAPI
from services.common import resolve_configured_storage_root, resolve_user_data_dir


def test_v33_final_no_hardcoded_install_paths(tmp_path):
    """Verify configured user data storage routes inside the configured directory rather than C:/TI Studio Pro."""
    configured = tmp_path / "custom_data"
    settings = {"storage_root": str(configured), "downloader_folder": str(configured)}

    root = resolve_configured_storage_root(settings=settings)
    assert os.path.abspath(root) == os.path.abspath(str(configured))

    recon_dir = resolve_user_data_dir("reconciliation_sessions", settings=settings, legacy_base=str(tmp_path), create=False)
    assert os.path.abspath(recon_dir).startswith(os.path.abspath(str(configured)))
    assert "C:\\TI Studio Pro" not in recon_dir
    assert "C:/TI Studio Pro" not in recon_dir


def test_v33_final_cross_audit_hermetic(tmp_path):
    """Verify CrossAuditService runs cleanly against isolated temporary databases."""
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    c1 = sqlite3.connect(str(pol_db))
    c1.execute(
        "CREATE TABLE ddo_payments (Account_Number TEXT, Party_Name TEXT, Party_Code TEXT, Voucher_Number TEXT, Amount_Paid REAL, Bill_Type TEXT, VLC_DDO_CD TEXT)"
    )
    c1.execute("INSERT INTO ddo_payments VALUES ('9900112233', 'SHADOW PAYEE', 'P1', 'VCH1', 42000.0, 'FVC Bill', 'DDO1')")
    c1.commit()
    c1.close()

    c2 = sqlite3.connect(str(pay_db))
    c2.execute(
        "CREATE TABLE salary_data (Bank_A_c_No TEXT, Employee_Name TEXT, Employee_Code TEXT, Designation TEXT, ddo_name TEXT, ddo_code TEXT)"
    )
    c2.execute("INSERT INTO salary_data VALUES ('9900112233', 'ANITA SHARMA', 'E101', 'Clerk', 'PWD Div 1', 'DDO1')")
    c2.commit()
    c2.close()

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    res = api.cross_audit.run_ghost_employee_check({"pol_db": str(pol_db), "payroll_db": str(pay_db)})
    assert res.get("error") is None
    assert res["total_cases"] == 1
    assert res["rows"][0]["Employee_Name"] == "ANITA SHARMA"


def test_v33_final_api_facade_surfaces(tmp_path):
    """Verify TIStudioAPI initializes all core v3.4.4 subsystems cleanly."""
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    for attr in (
        "workspace",
        "audit",
        "pol",
        "epay",
        "payroll",
        "export",
        "vlc",
        "update",
        "search",
        "cross_audit",
        "payroll_dl",
        "license",
        "bug_report",
    ):
        assert hasattr(api, attr) and getattr(api, attr) is not None
