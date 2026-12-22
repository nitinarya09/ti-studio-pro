# -*- coding: utf-8 -*-
"""Hermetic verification tests for v3.3 -> v3.4.4 features (version, mocked UpdateService, CrossAudit, Checks 23 & 34)."""
import io
import json
import sqlite3
import urllib.error

import flag_23
import flag_34
from api import TIStudioAPI
from services.common import APP_VERSION
from services.cross_audit_service import CrossAuditService
from services.update_service import UpdateService


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def test_v33_app_version_is_350(tmp_path):
    assert APP_VERSION == "3.5.2"
    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    assert api.get_app_version() == "3.5.2"


def test_v33_update_service_mocked(monkeypatch):
    payload = {
        "latest_version": "3.5.3",
        "update_url": "https://github.com/example/releases/download/v3.5.3/setup.exe",
        "sha256": "b" * 64,
        "release_notes": "Stability update",
    }
    monkeypatch.setattr(
        "services.update_service._safe_urlopen",
        lambda req, timeout=8: _FakeResponse(json.dumps(payload).encode("utf-8")),
    )
    svc = UpdateService(None)
    res = svc.check_for_updates(manual=True)
    assert res["status"] == "ok"
    assert res["current_version"] == "3.5.2"
    assert res["latest_version"] == "3.5.3"
    assert res["update_available"] is True

    def _raise_offline(req, timeout=8):
        raise urllib.error.URLError("getaddrinfo failed")

    monkeypatch.setattr("services.update_service._safe_urlopen", _raise_offline)
    off = svc.check_for_updates(manual=False)
    assert off["status"] == "offline"
    assert off["update_available"] is False


def test_v33_cross_audit_datasets_hermetic(tmp_path):
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    c1 = sqlite3.connect(str(pol_db))
    c1.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Amount_Paid REAL)")
    c1.execute("INSERT INTO ddo_payments VALUES ('11001122', 10000.0)")
    c1.commit()
    c1.close()

    c2 = sqlite3.connect(str(pay_db))
    c2.execute("CREATE TABLE salary_data (Bank_A_c_No TEXT, Net_Salary REAL)")
    c2.execute("INSERT INTO salary_data VALUES ('11001122', 10000.0)")
    c2.commit()
    c2.close()

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    svc = CrossAuditService(api)
    svc.inspect_and_register_dataset(str(pol_db), "pol")
    svc.inspect_and_register_dataset(str(pay_db), "payroll")

    ds = svc.get_available_datasets()
    assert len(ds["pol_datasets"]) >= 1
    assert len(ds["payroll_datasets"]) >= 1


def test_v33_flag_23_and_34_execution(tmp_path):
    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            DDO_Code TEXT,
            Bill_Type TEXT,
            Amount_Paid REAL,
            VLC_VOU_NO TEXT,
            VLC_AMOUNT REAL,
            VLC_SEC_MHCD TEXT,
            VLC_DHCD TEXT,
            VLC_DDO_CD TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("1122334455", "APEX TRADERS", "VCH01", "10/01/2026", "DDO1", "FVC Bill", 12500.0, "VCH01", 12500.0, "2055", "31", "DDO1"),
            ("1122334455", "APEX TRADERS", "VCH02", "11/01/2026", "DDO1", "FVC Bill", 125000.0, "VCH02", 100000.0, "2055", "31", "DDO1"),
        ],
    )
    conn.commit()
    conn.close()

    res23 = flag_23.run_analysis(str(db_path), "ddo_payments", {})
    res34 = flag_34.run_analysis(str(db_path), "ddo_payments", {})
    assert res23.get("error") is None and len(res23.get("flagged_df", [])) >= 1
    assert res34.get("error") is None and len(res34.get("flagged_df", [])) >= 1
