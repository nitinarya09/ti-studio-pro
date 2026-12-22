import os
import sys
import sqlite3

import pytest

sys.path.append(os.path.abspath("."))
import app
import merge_logic
import payroll_merge_logic
import services.common as common
import services.workspace_service as ws_mod
import services.project_manager as pm_mod
from services.workspace_service import WorkspaceService


@pytest.fixture
def isolated_workspace(tmp_path, monkeypatch):
    """Prevent WorkspaceService tests from touching repo settings.json or real payments.db."""
    settings_file = str(tmp_path / "settings.json")
    pol_db = tmp_path / "payments.db"
    pay_db = tmp_path / "salary_data.db"

    with sqlite3.connect(str(pol_db)) as conn:
        conn.execute(
            "CREATE TABLE ddo_payments ("
            "Account_Number TEXT, Amount_Paid REAL, Treasury TEXT, Voucher_Number TEXT)"
        )
        conn.execute(
            "INSERT INTO ddo_payments VALUES ('3300204006', 5000.0, '330', '330/2056/012022-23/0001')"
        )
        conn.commit()

    monkeypatch.setattr(common, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(ws_mod, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(pm_mod, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(app, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(ws_mod, "get_all_desktop_dirs", lambda: [])
    monkeypatch.setattr(merge_logic, "DB_NAME", str(pol_db))
    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(pay_db))
    return tmp_path


@pytest.fixture
def synthetic_raw_tree(isolated_workspace):
    """Create a hermetic raw POL folder hierarchy mimicking multiple treasuries."""
    base = isolated_workspace / "POL ANALYSIS" / "5 year analysis"
    sagar_inner = base / "POL_Sagar" / "POL_Sagar"
    (sagar_inner / "01_2022").mkdir(parents=True)
    (sagar_inner / "02_2023").mkdir(parents=True)
    (sagar_inner / "01_2022" / "3300204006_DIRECTOR F.xlsx").write_bytes(b"dummy-xlsx-1")
    (sagar_inner / "02_2023" / "3300204001_S.xlsx").write_bytes(b"dummy-xlsx-2")

    gwalior_inner = base / "POL_Gwalior Gorkhi" / "POL_Gwalior Gorkhi"
    (gwalior_inner / "01_2022").mkdir(parents=True)

    dewas_inner = base / "POL_Dewas" / "POL_Dewas"
    dewas_inner.mkdir(parents=True)

    return {
        "base": base,
        "sagar": sagar_inner,
        "gwalior": gwalior_inner,
        "dewas": dewas_inner,
    }


class MockApi:
    def __init__(self, raw_tree, treasury="Sagar"):
        self._settings = {
            "theme": "Dark",
            "username": "",
            "storage_root": str(raw_tree["base"].parent / "TI Studio"),
            "raw_files_folder": str(raw_tree["sagar"]),
            "last_selected_folder": str(raw_tree["sagar"].parent),
            "current_treasury": treasury,
        }
        self._current_treasury = treasury
        self._db_treasury = treasury
        self._window = None


def test_find_treasury_raw_folder(synthetic_raw_tree):
    api = MockApi(synthetic_raw_tree, "Sagar")
    ws = WorkspaceService(api)

    sagar_folder = ws._find_treasury_raw_folder("Sagar")
    assert sagar_folder is not None
    assert "POL_Sagar" in sagar_folder
    assert os.path.isdir(sagar_folder)

    gwalior_folder = ws._find_treasury_raw_folder("Gwalior")
    assert gwalior_folder is not None
    assert "POL_Gwalior" in gwalior_folder
    assert os.path.isdir(gwalior_folder)

    dewas_folder = ws._find_treasury_raw_folder("Dewas")
    assert dewas_folder is not None
    assert "POL_Dewas" in dewas_folder
    assert os.path.isdir(dewas_folder)


def test_open_file_sagar_with_context(synthetic_raw_tree, monkeypatch):
    api = MockApi(synthetic_raw_tree, "Sagar")
    ws = WorkspaceService(api)

    opened = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)

    res = ws.open_file(
        "3300204006_DIRECTOR F.xlsx",
        {"month": "01", "year": "2022", "treasury": "330", "ddo": "3300204006"},
    )
    assert res.get("status") == "opened"
    assert "3300204006_DIRECTOR F.xlsx" in res["path"]
    assert "01_2022" in res["path"]
    assert "POL_Sagar" in res["path"]
    assert len(opened) == 1
    assert opened[0] == res["path"]


def test_open_file_sagar_4001(synthetic_raw_tree, monkeypatch):
    api = MockApi(synthetic_raw_tree, "Sagar")
    ws = WorkspaceService(api)

    opened = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)

    res = ws.open_file(
        "3300204001_S.xlsx",
        {"month": "02", "year": "2023", "treasury": "330", "ddo": "3300204001"},
    )
    assert res.get("status") == "opened"
    assert "3300204001_S.xlsx" in res["path"]
    assert "02_2023" in res["path"]
    assert "POL_Sagar" in res["path"]
    assert len(opened) == 1
    assert opened[0] == res["path"]


def test_open_file_without_context(synthetic_raw_tree, monkeypatch):
    api = MockApi(synthetic_raw_tree, "Sagar")
    ws = WorkspaceService(api)

    opened = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)

    res = ws.open_file("3300204006_DIRECTOR F.xlsx", None)
    assert res.get("status") == "opened"
    assert "3300204006_DIRECTOR F.xlsx" in res["path"]
    assert "POL_Sagar" in res["path"]
    assert len(opened) == 1


def test_restore_treasury_session_auto_align(synthetic_raw_tree, tmp_path, monkeypatch):
    import settings_manager
    orig_settings_file = settings_manager.SETTINGS_FILE
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_path / "settings_pro.json"))
    settings_manager.load_settings()
    try:
        api = MockApi(synthetic_raw_tree, "Sagar")
        # Simulate a stale raw_files_folder belonging to Gwalior
        api._settings["raw_files_folder"] = str(synthetic_raw_tree["gwalior"] / "01_2022")
        ws = WorkspaceService(api)

        ws.restore_treasury_session("Sagar")
        aligned_folder = ws._settings.get("raw_files_folder")
        assert aligned_folder is not None
        assert "POL_Sagar" in aligned_folder
    finally:
        settings_manager.SETTINGS_FILE = orig_settings_file
        settings_manager.load_settings()
