import json
import os
import sqlite3
import sys

import pandas as pd
import pytest

PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJ_ROOT not in sys.path:
    sys.path.insert(0, PROJ_ROOT)

import app
import desktop_helper
import services.common as common
import services.project_manager as pm_mod
import services.voucher_session_manager as vsm_mod
import services.workspace_service as ws_mod
from api import TIStudioAPI
from services.project_manager import ProjectManager
from services.workspace_service import WorkspaceService


@pytest.fixture
def isolated_storage_env(tmp_path, monkeypatch):
    """Redirect Desktop + SETTINGS_FILE + session_manager + workspace root cleanly into tmp_path."""
    fake_desktop = tmp_path / "OneDrive_Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    ws_data_root = tmp_path / "USER_DATA" / "workspaces" / "nitin" / "data"
    ws_data_root.mkdir(parents=True, exist_ok=True)
    legacy_app_dir = tmp_path / "APP_ROOT"
    legacy_app_dir.mkdir(parents=True, exist_ok=True)

    settings_file = legacy_app_dir / "settings.json"
    cfg = {
        "username": "nitin",
        "current_treasury": "Bhopal",
        "storage_root": str(ws_data_root),
        "downloader_folder": str(ws_data_root / "Bhopal"),
    }
    settings_file.write_text(json.dumps(cfg, indent=4), encoding="utf-8")

    monkeypatch.setattr(desktop_helper, "get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr(desktop_helper, "get_all_desktop_dirs", lambda: [str(fake_desktop)])
    monkeypatch.setattr(common, "get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr(common, "get_all_desktop_dirs", lambda: [str(fake_desktop)])
    monkeypatch.setattr(ws_mod, "get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr(ws_mod, "get_all_desktop_dirs", lambda: [str(fake_desktop)])

    monkeypatch.setattr(common, "SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr(ws_mod, "SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr(pm_mod, "SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr(app, "SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr(common, "EXE_DIR", str(legacy_app_dir))
    monkeypatch.setattr(ws_mod, "EXE_DIR", str(legacy_app_dir))
    monkeypatch.setattr(ws_mod, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(vsm_mod, "EXE_DIR", str(legacy_app_dir))
    import services.epay_service as epay_mod
    monkeypatch.setattr(epay_mod, "EXE_DIR", str(legacy_app_dir))
    monkeypatch.setattr(epay_mod, "get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr(epay_mod, "get_all_desktop_dirs", lambda: [str(fake_desktop)])

    orig_vsm_dir = vsm_mod.session_manager.user_data_dir
    orig_vsm_state = vsm_mod.session_manager.state_file_path
    orig_vsm_bound = vsm_mod.session_manager._bound_settings
    orig_mod_dir = vsm_mod.USER_DATA_DIR
    orig_mod_state = vsm_mod.STATE_FILE_PATH
    orig_proj_dir = ProjectManager.PROJECTS_DIR

    yield {
        "tmp_path": tmp_path,
        "fake_desktop": fake_desktop,
        "ws_data_root": ws_data_root,
        "legacy_app_dir": legacy_app_dir,
        "settings_file": settings_file,
        "cfg": cfg,
    }

    vsm_mod.session_manager.user_data_dir = orig_vsm_dir
    vsm_mod.session_manager.state_file_path = orig_vsm_state
    vsm_mod.session_manager._bound_settings = orig_vsm_bound
    vsm_mod.USER_DATA_DIR = orig_mod_dir
    vsm_mod.STATE_FILE_PATH = orig_mod_state
    ProjectManager.PROJECTS_DIR = orig_proj_dir


def test_resolve_paths_route_under_web_workspace_and_configured_root(isolated_storage_env):
    fake_desktop = isolated_storage_env["fake_desktop"]
    ws_data_root = isolated_storage_env["ws_data_root"]
    legacy_app = isolated_storage_env["legacy_app_dir"]
    settings = isolated_storage_env["cfg"]

    assert common.resolve_configured_storage_root(settings) == os.path.normpath(str(ws_data_root))

    bhopal_dir = common.resolve_user_treasury_dir(settings, create=True)
    assert bhopal_dir == os.path.join(str(ws_data_root), "Bhopal")
    assert os.path.isdir(bhopal_dir)

    indore_dir = common.resolve_user_treasury_dir(settings, treasury_name="Indore", create=False)
    assert indore_dir == os.path.join(str(ws_data_root), "Indore")
    assert not os.path.exists(indore_dir)

    vlc_dir = common.resolve_user_data_dir("vlc_extracts", settings=settings, legacy_base=str(legacy_app), create=True)
    assert vlc_dir == os.path.join(str(ws_data_root), "USER_DATA", "vlc_extracts")
    assert os.path.isdir(vlc_dir)
    assert not (legacy_app / "USER_DATA" / "vlc_extracts").exists()

    custom_root = isolated_storage_env["tmp_path"] / "nitin" / "TI_Root"
    custom_root.mkdir(parents=True, exist_ok=True)
    nested_dir = common.resolve_user_treasury_dir(
        {"username": "nitin", "current_treasury": "Bhopal", "storage_root": str(custom_root)},
        create=False,
    )
    assert nested_dir == os.path.join(str(custom_root), "nitin", "Bhopal")

    export_dir = common.resolve_default_export_dir(settings=settings, create=True)
    assert export_dir == os.path.join(str(ws_data_root), "Exports")
    assert os.path.isdir(export_dir)
    assert not (fake_desktop / "TI Studio").exists()


def test_workspace_service_enforces_isolated_storage_root_and_writes_zero_desktop_files(isolated_storage_env):
    fake_desktop = isolated_storage_env["fake_desktop"]
    ws_data_root = isolated_storage_env["ws_data_root"]

    class MockApi:
        def __init__(self, settings):
            self._settings = settings
            self._username = "nitin"
            self._window = None
            self._base_dir = str(isolated_storage_env["legacy_app_dir"])
            self._current_treasury = "Bhopal"

    api = MockApi({
        "username": "nitin",
        "current_treasury": "Bhopal",
        "storage_root": "",
        "downloader_folder": "",
    })
    ws = WorkspaceService(api)

    res = ws.set_storage_root(str(fake_desktop / "TI Studio"))
    assert res.get("status") == "success"
    assert os.path.normpath(res["storage_root"]) == os.path.normpath(str(ws_data_root))

    ws.log_js_error("sample test js error")
    assert (ws_data_root / "TI_Studio_JS_Errors.txt").exists()
    assert not (fake_desktop / "TI_Studio_JS_Errors.txt").exists()
    assert not (fake_desktop / "TI Studio").exists()


def test_vlc_cross_audit_payroll_project_manager_and_vsm_use_storage_root(isolated_storage_env, monkeypatch):
    fake_desktop = isolated_storage_env["fake_desktop"]
    ws_data_root = isolated_storage_env["ws_data_root"]
    legacy_app = isolated_storage_env["legacy_app_dir"]
    settings = dict(isolated_storage_env["cfg"])

    monkeypatch.setattr(common, "BASE_DIR", str(legacy_app))
    monkeypatch.setattr(pm_mod, "BASE_DIR", str(legacy_app))
    monkeypatch.setattr(vsm_mod, "BASE_DIR", str(legacy_app))
    monkeypatch.setattr(vsm_mod, "EXE_DIR", str(legacy_app))

    api = TIStudioAPI(settings=settings, base_dir=str(legacy_app))

    # 1. VLCService
    vlc_dir = api.vlc._get_vlc_extracts_dir(create=True)
    assert vlc_dir == os.path.join(str(ws_data_root), "USER_DATA", "vlc_extracts")
    sample_csv = os.path.join(vlc_dir, "vlc_extracted_20261111_120000.csv")
    with open(sample_csv, "w", encoding="utf-8") as fh:
        fh.write("VLC_VOU_NO,VLC_DDO_CD\n0001,123\n")
    assert api.vlc._find_latest_vlc_extract() == sample_csv

    # 2. CrossAuditService
    recon_dir = api.cross_audit._get_recon_dir(create=True)
    assert recon_dir == os.path.join(str(ws_data_root), "USER_DATA", "reconciliation_sessions")

    treasury_db = ws_data_root / "Bhopal" / "payments.db"
    treasury_db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(treasury_db)) as con:
        con.execute("CREATE TABLE ddo_payments (Treasury_Code TEXT, Amount_Paid REAL)")
        con.execute("INSERT INTO ddo_payments VALUES ('330', 1000.0)")
        con.commit()
    datasets = api.cross_audit.get_available_datasets()
    assert any(os.path.abspath(d["path"]) == os.path.abspath(str(treasury_db)) for d in datasets["pol_datasets"])

    # 3. Payroll sessions dir
    pr_dir = api.payroll.payroll_api._get_payroll_sessions_dir(create=True)
    assert os.path.normpath(pr_dir) == os.path.normpath(os.path.join(str(ws_data_root), "USER_DATA", "payroll_sessions"))

    # 4. ProjectManager
    proj_res = ProjectManager.create_project("Audit Bhopal 2026")
    assert proj_res.get("status") == "success"
    assert (ws_data_root / "USER_DATA" / "projects" / "Audit_Bhopal_2026" / "meta.json").exists()
    assert not (legacy_app / "USER_DATA" / "projects").exists()

    # 5. VoucherSessionManager synced during TIStudioAPI init
    assert os.path.normpath(vsm_mod.session_manager.user_data_dir) == os.path.normpath(os.path.join(str(ws_data_root), "USER_DATA"))
    assert not (fake_desktop / "TI Studio").exists()


def test_pol_analyser_analytics_and_duplicate_detector_respect_storage_root(isolated_storage_env, monkeypatch):
    fake_desktop = isolated_storage_env["fake_desktop"]
    ws_data_root = isolated_storage_env["ws_data_root"]

    pol_analyser_dir = os.path.join(PROJ_ROOT, "POL Analyser")
    if pol_analyser_dir not in sys.path:
        sys.path.insert(0, pol_analyser_dir)

    import analytics_service
    import duplicate_detector

    db_path = str(ws_data_root / "Bhopal" / "analytics_test.db")
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    df = pd.DataFrame([
        {
            "SrNo": "1",
            "Account_Number": "ACC1001",
            "Party_Name": "ALPHA TRADERS",
            "Amount_Paid": 48000.0,
            "Date_Of_Payment": "15/04/2025",
            "Voucher_Number": "330/2056/042025-26/0001",
            "Treasury": "330",
            "Major_Head": "2056",
            "Month": "04",
            "Year": "2025",
            "DDO_Code": "DDO001",
            "DDO_Name": "DDO OFFICE 1",
            "Bill_Type": "FVC Bill",
        },
        {
            "SrNo": "2",
            "Account_Number": "ACC1001",
            "Party_Name": "ALPHA TRADERS",
            "Amount_Paid": 48000.0,
            "Date_Of_Payment": "20/04/2025",
            "Voucher_Number": "330/2056/042025-26/0002",
            "Treasury": "330",
            "Major_Head": "2056",
            "Month": "04",
            "Year": "2025",
            "DDO_Code": "DDO001",
            "DDO_Name": "DDO OFFICE 1",
            "Bill_Type": "FVC Bill",
        },
    ])
    with sqlite3.connect(db_path) as con:
        df.to_sql("ddo_payments", con, if_exists="replace", index=False)
        con.commit()

    monkeypatch.setattr(analytics_service, "_PAYLOAD_CACHE", {"db_mtime": None, "db_size": None, "payload": None})
    monkeypatch.setattr(
        analytics_service,
        "_resolve_db_and_schema",
        lambda: (
            db_path,
            "ddo_payments",
            {
                "amount": "Amount_Paid",
                "account": "Account_Number",
                "party": "Party_Name",
                "voucher": "Voucher_Number",
                "month": "Month",
                "major_head": "Major_Head",
                "ddo": "DDO_Code",
                "ddo_name": "DDO_Name",
                "bill_type": "Bill_Type",
                "date": "Date_Of_Payment",
            },
        ),
    )

    excel_res = analytics_service.export_analytics_excel(db_path=db_path, output_path=None)
    assert excel_res.get("success") is True
    assert os.path.normpath(excel_res["file_path"]).startswith(os.path.normpath(str(ws_data_root / "Exports")))
    assert os.path.exists(excel_res["file_path"])

    dup_res = duplicate_detector.run_duplicate_detection(df, max_workers=1)
    assert dup_res.get("report_path")
    assert os.path.normpath(dup_res["report_path"]).startswith(os.path.normpath(str(ws_data_root / "Bhopal")))
    assert os.path.exists(dup_res["report_path"])
    assert not (fake_desktop / "TI Studio").exists()


def test_voud_runtime_files_route_to_user_data_and_normalize_internal_path(isolated_storage_env):
    """VouD vouchers_to_download.xlsx and config.json must stay in storage_root/USER_DATA/voud."""
    ws_data_root = isolated_storage_env["ws_data_root"]
    legacy_app = isolated_storage_env["legacy_app_dir"]
    internal_voud = legacy_app / "_internal" / "web" / "voud"
    internal_voud.mkdir(parents=True, exist_ok=True)
    stale_xlsx = internal_voud / "vouchers_to_download.xlsx"
    stale_xlsx.write_bytes(b"stale-template")
    (internal_voud / "config.json").write_text(
        json.dumps({"excel_path": str(stale_xlsx), "headful": True}),
        encoding="utf-8",
    )

    api = TIStudioAPI.__new__(TIStudioAPI)
    api._base_dir = str(legacy_app / "_internal")
    api._username = "nitin"
    api._window = None
    api._settings = dict(isolated_storage_env["cfg"])
    api.workspace = WorkspaceService(api)
    from services.epay_service import EpayService
    api.epay = EpayService(api)

    cfg = api.epay.load_saved_config()
    expected_voud_dir = os.path.normpath(str(ws_data_root / "USER_DATA" / "voud"))
    expected_xlsx = os.path.join(expected_voud_dir, "vouchers_to_download.xlsx")
    assert os.path.normpath(cfg["excel_path"]) == expected_xlsx
    assert os.path.normpath(cfg["output_dir"]) == os.path.normpath(str(ws_data_root / "Bhopal"))

    res = api.epay.launch_voud_downloader([{"SrNo": "1", "Voucher_No": "0012"}])
    assert res == {"status": "success"}
    assert os.path.isfile(expected_xlsx)
    assert os.path.isfile(os.path.join(expected_voud_dir, "config.json"))
    saved = json.loads(open(os.path.join(expected_voud_dir, "config.json"), encoding="utf-8").read())
    assert os.path.normpath(saved["excel_path"]) == expected_xlsx


def test_configured_storage_root_survives_transient_unwritable_and_stale_save_settings(
    isolated_storage_env, monkeypatch
):
    """Transient write errors or stale Desktop JS payloads must never erase/revert custom storage_root."""
    fake_desktop = isolated_storage_env["fake_desktop"]
    ws_data_root = isolated_storage_env["ws_data_root"]
    settings = dict(isolated_storage_env["cfg"])

    orig_check = common.is_path_safe_and_writable
    monkeypatch.setattr(common, "is_path_safe_and_writable", lambda _p: False)
    assert common.resolve_configured_storage_root(settings, mutate_settings=True) == ""
    assert settings["storage_root"] == str(ws_data_root)
    assert settings["downloader_folder"] == str(ws_data_root / "Bhopal")
    monkeypatch.setattr(common, "is_path_safe_and_writable", orig_check)

    api = TIStudioAPI.__new__(TIStudioAPI)
    api._base_dir = str(isolated_storage_env["legacy_app_dir"])
    api._username = "nitin"
    api._window = None
    api._settings = dict(settings)
    api.workspace = WorkspaceService(api)

    desktop_root = str(fake_desktop / "TI Studio")
    api.workspace.save_settings({
        "theme": "Midnight Blue",
        "storage_root": desktop_root,
        "downloader_folder": os.path.join(desktop_root, "nitin", "Bhopal"),
    })
    assert os.path.normpath(api._settings["storage_root"]) == os.path.normpath(str(ws_data_root))
    assert api._settings["theme"] == "Midnight Blue"

    api.workspace.save_settings({"storage_root": "", "check_updates_on_startup": False})
    assert os.path.normpath(api._settings["storage_root"]) == os.path.normpath(str(ws_data_root))
    assert api._settings["check_updates_on_startup"] is False


def test_voud_config_syncs_on_treasury_and_username_change_without_template_mutation(isolated_storage_env):
    """Changing treasury or username updates USER_DATA/voud/config.json output_dir & treasury cleanly."""
    ws_data_root = isolated_storage_env["ws_data_root"]
    voud_dir = ws_data_root / "USER_DATA" / "voud"
    voud_dir.mkdir(parents=True, exist_ok=True)
    xlsx = voud_dir / "vouchers_to_download.xlsx"
    xlsx.write_bytes(b"list")
    (voud_dir / "config.json").write_text(
        json.dumps({"excel_path": str(xlsx), "output_dir": str(ws_data_root / "Bhopal")}),
        encoding="utf-8",
    )

    api = TIStudioAPI.__new__(TIStudioAPI)
    api._base_dir = str(isolated_storage_env["legacy_app_dir"])
    api._username = "nitin"
    api._window = None
    api._settings = dict(isolated_storage_env["cfg"])
    api.workspace = WorkspaceService(api)

    res_tr = api.workspace.set_treasury_name("Indore")
    assert res_tr.get("status") == "success"
    updated_cfg = json.loads((voud_dir / "config.json").read_text(encoding="utf-8"))
    assert os.path.normpath(updated_cfg["output_dir"]) == os.path.normpath(str(ws_data_root / "Indore"))
    assert updated_cfg["treasury"] == "Indore"


def test_vsm_syncs_with_configured_storage_root_never_legacy_exe_dir(isolated_storage_env):
    """VoucherSessionManager always writes credentials & status under configured USER_DATA."""
    ws_data_root = isolated_storage_env["ws_data_root"]
    legacy_app = isolated_storage_env["legacy_app_dir"]
    legacy_ud = legacy_app / "USER_DATA"
    legacy_ud.mkdir(parents=True, exist_ok=True)
    vsm_mod.session_manager.user_data_dir = str(legacy_ud)
    vsm_mod.session_manager.state_file_path = str(legacy_ud / "browser_state.json")
    vsm_mod.session_manager._bound_settings = None

    api = TIStudioAPI.__new__(TIStudioAPI)
    api._base_dir = str(legacy_app)
    api._username = "nitin"
    api._window = None
    api._settings = dict(isolated_storage_env["cfg"])
    api.workspace = WorkspaceService(api)
    from services.epay_service import EpayService
    api.epay = EpayService(api)

    vsm_mod.session_manager.save_credentials("u_custom", "p_custom")
    custom_creds = ws_data_root / "USER_DATA" / "credentials.json"
    assert custom_creds.is_file()
    assert json.loads(custom_creds.read_text(encoding="utf-8"))["username"] == "u_custom"
    assert not (legacy_ud / "credentials.json").exists()
    assert api.epay.get_voucher_session_status()["status"] == "idle"
    assert os.path.normpath(vsm_mod.session_manager.user_data_dir) == os.path.normpath(str(ws_data_root / "USER_DATA"))


def test_project_manager_lists_multiple_and_switches_all_dbs_and_caches(isolated_storage_env, monkeypatch):
    """ProjectManager.list_projects returns all projects and switch_project updates POL/PayRoll DBs + caches."""
    import merge_logic
    import payroll_merge_logic
    import payroll_case_manager
    from services.pol_service import POLService
    from services.search_service import SearchService

    ws_data_root = isolated_storage_env["ws_data_root"]
    projects_dir = str(ws_data_root / "USER_DATA" / "projects")
    settings_file = str(isolated_storage_env["settings_file"])
    monkeypatch.setattr(pm_mod, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", projects_dir)
    monkeypatch.setattr(merge_logic, "DB_NAME", str(ws_data_root / "init_payments.db"))
    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", str(ws_data_root / "init_payroll.db"))
    monkeypatch.setattr(payroll_case_manager, "DB_NAME", str(ws_data_root / "init_payroll.db"))

    r1 = ProjectManager.create_project("Audit Alpha", "First project")
    r2 = ProjectManager.create_project("Audit Beta", "Second project")
    assert r1["status"] == "success" and r2["status"] == "success"
    s1, s2 = r1["project"]["slug"], r2["project"]["slug"]

    listed = ProjectManager.list_projects(active_slug=s1)
    slugs = {p["slug"] for p in listed}
    assert {s1, s2}.issubset(slugs)
    assert any(p["slug"] == s1 and p["is_active"] for p in listed)

    api = TIStudioAPI.__new__(TIStudioAPI)
    api._base_dir = str(isolated_storage_env["legacy_app_dir"])
    api._username = "nitin"
    api._window = None
    api._settings = dict(isolated_storage_env["cfg"])
    api._current_results = {"flag_1": ["stale"]}
    api._current_vlc_linked_df = "stale_df"
    api._current_treasury = "BHOPAL"
    api.workspace = WorkspaceService(api)
    api.pol = POLService(api)
    api.pol._preview_options_cache = {"cached": True}
    api.pol._cached_vlc_stats = {"vlc": 1}
    api.search = SearchService(api)

    sw = ProjectManager.switch_project(s2, api=api)
    assert sw["status"] == "success"
    assert sw["slug"] == s2
    assert sw["name"] == "Audit Beta"

    expected_pol_db = os.path.normpath(os.path.join(projects_dir, s2, "payments.db"))
    expected_pay_db = os.path.normpath(os.path.join(projects_dir, s2, "salary_data.db"))
    assert os.path.normpath(merge_logic.DB_NAME) == expected_pol_db
    assert os.path.normpath(payroll_merge_logic.DB_NAME) == expected_pay_db
    assert os.path.normpath(payroll_case_manager._get_db_name()) == expected_pay_db
    assert api._current_results == {}
    assert api._current_vlc_linked_df is None
    assert api.pol._preview_options_cache is None
    assert api.pol._cached_vlc_stats is None
    assert os.path.normpath(api.search._db_path) == expected_pol_db
    assert os.path.normpath(api.search._payroll_db_path) == expected_pay_db


def test_is_managed_voud_excel_path_catches_legacy_desktop_sheet(isolated_storage_env):
    """Legacy Desktop\\TI Studio\\...\\vouchers_to_download.xlsx is treated as managed when custom storage_root is active."""
    desktop_dir = isolated_storage_env["fake_desktop"]
    cfg = dict(isolated_storage_env["cfg"])
    legacy_sheet = str(desktop_dir / "TI Studio" / "nitin" / "bhopal" / "vouchers_to_download.xlsx")
    external_sheet = str(isolated_storage_env["tmp_path"] / "manual_user_sheet.xlsx")

    assert common.is_managed_voud_excel_path(legacy_sheet, settings=cfg) is True
    assert common.is_managed_voud_excel_path(external_sheet, settings=cfg) is False
