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

    # Unified installer descriptor: setup_url alone works without update_url
    unified_payload = {
        "latest_version": "3.5.3",
        "setup_url": "https://github.com/example/releases/download/v3.5.3/TI_Studio_Pro_Setup.exe",
        "sha256": "c" * 64,
    }
    monkeypatch.setattr(
        "services.update_service._safe_urlopen",
        lambda req, timeout=8: _FakeResponse(json.dumps(unified_payload).encode("utf-8")),
    )
    res_uni = svc.check_for_updates(manual=True)
    assert res_uni["status"] == "ok"
    assert res_uni["update_available"] is True
    assert res_uni["update_url"] == unified_payload["setup_url"]

    # Same-version rebuild detection via last_update_sha256
    same_ver_payload = {
        "latest_version": "3.5.2",
        "setup_url": "https://github.com/example/releases/download/3.5.2/TI_Studio_Pro_Setup_v3.5.2.exe",
        "sha256": "d" * 64,
    }
    monkeypatch.setattr(
        "services.update_service._safe_urlopen",
        lambda req, timeout=8: _FakeResponse(json.dumps(same_ver_payload).encode("utf-8")),
    )
    class _StubApi:
        def __init__(self, settings):
            self._settings = settings
    svc_no_hash = UpdateService(_StubApi({}))
    r0 = svc_no_hash.check_for_updates(manual=True)
    assert r0["update_available"] is False
    assert r0["same_version_rebuild"] is False
    assert r0["can_reinstall"] is True

    svc_old_hash = UpdateService(_StubApi({"last_update_sha256": "a" * 64}))
    r1 = svc_old_hash.check_for_updates(manual=True)
    assert r1["update_available"] is False
    assert r1["same_version_rebuild"] is True

    svc_same_hash = UpdateService(_StubApi({"last_update_sha256": "d" * 64}))
    r2 = svc_same_hash.check_for_updates(manual=True)
    assert r2["update_available"] is False
    assert r2["same_version_rebuild"] is False

    # force=True allows same-version reinstall without throwing "No update package URL found"
    started = []
    monkeypatch.setattr(svc_same_hash, "_run_download_and_install", lambda *a: started.append(a))
    dl_res = svc_same_hash.download_and_install_update(force=True)
    assert dl_res["status"] == "started"
    assert dl_res["update_url"] == same_ver_payload["setup_url"]
    if svc_same_hash._download_thread:
        svc_same_hash._download_thread.join(timeout=2)
    assert len(started) == 1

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


def test_atomic_replace_db_retries_on_winerror5_and_clears_readonly(tmp_path, monkeypatch):
    import stat
    import merge_logic

    target = tmp_path / "payments.db"
    tmp_db = tmp_path / "payments.db.building"
    target.write_bytes(b"old")
    tmp_db.write_bytes(b"new_valid_db")
    target.chmod(stat.S_IREAD)

    real_replace = merge_logic.os.replace
    attempts = {"n": 0}

    def _flaky_replace(src, dst):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise PermissionError(5, "Access is denied", str(src), None, str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(merge_logic.os, "replace", _flaky_replace)
    merge_logic._atomic_replace_db(str(tmp_db), str(target), max_attempts=5)
    assert attempts["n"] == 3
    assert target.read_bytes() == b"new_valid_db"
    assert not tmp_db.exists()
