# -*- coding: utf-8 -*-
"""
Pytest configuration and environment bootstrap for TI Studio Pro test suite.
"""
import gc
import os
import sys

# Prevent PySide6 qwindows platform teardown aborts (0xC0000409) in headless test runs
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# Ensure POL Analyser, PayRoll Analyser, POL Downloader, web/voud are in sys.path
for sub_dir in ["POL Analyser", "PayRoll Analyser", "POL Downloader", os.path.join("web", "voud")]:
    full_path = os.path.join(ROOT_DIR, sub_dir)
    if full_path not in sys.path and os.path.isdir(full_path):
        sys.path.insert(0, full_path)


try:
    import pytest

    @pytest.fixture(autouse=True)
    def _cleanup_qt_widgets_after_test():
        """Close and delete lingering top-level Qt widgets cleanly before cyclic GC/exit."""
        yield
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                for w in list(app.topLevelWidgets()):
                    try:
                        timer = getattr(w, "_startup_timer", None)
                        if timer is not None and timer.isActive():
                            timer.stop()
                        worker = getattr(w, "_analysis_worker", None)
                        if worker is not None and worker.isRunning():
                            worker.requestInterruption()
                            worker.wait(2000)
                        w.close()
                        w.deleteLater()
                    except Exception:
                        pass
                app.sendPostedEvents()
                app.processEvents()
                gc.collect()
                app.processEvents()
        except Exception:
            pass
except ImportError:
    pass


try:
    import pytest

    _INITIAL_VSM_STATE = {}

    def _snapshot_vsm(vsm):
        sm = getattr(vsm, "session_manager", None)
        if not _INITIAL_VSM_STATE:
            _INITIAL_VSM_STATE["USER_DATA_DIR"] = getattr(vsm, "USER_DATA_DIR", None)
            _INITIAL_VSM_STATE["STATE_FILE_PATH"] = getattr(vsm, "STATE_FILE_PATH", None)
            if sm is not None:
                _INITIAL_VSM_STATE["sm_ud"] = getattr(sm, "user_data_dir", None)
                _INITIAL_VSM_STATE["sm_st"] = getattr(sm, "state_file_path", None)
                _INITIAL_VSM_STATE["sm_bs"] = None

    @pytest.fixture(autouse=True)
    def _isolate_global_singletons_and_desktop(tmp_path, monkeypatch):
        """Isolate Desktop helpers, per-test DB globals, and VoucherSessionManager across every test."""
        fake_desktop = str(tmp_path / "_isolated_desktop")
        os.makedirs(fake_desktop, exist_ok=True)

        def _fake_real_desktop():
            return fake_desktop

        def _fake_all_desktops():
            return [fake_desktop]

        for mod_name in (
            "desktop_helper",
            "services.common",
            "services.workspace_service",
            "services.epay_service",
            "services.export_service",
            "services.cross_audit_service",
            "services.vlc_service",
            "services.bug_report_service",
            "services.payroll_downloader_service",
        ):
            mod = sys.modules.get(mod_name)
            if mod is None:
                try:
                    mod = __import__(mod_name, fromlist=["*"])
                except Exception:
                    mod = None
            if mod is not None:
                if hasattr(mod, "get_real_desktop"):
                    monkeypatch.setattr(mod, "get_real_desktop", _fake_real_desktop)
                if hasattr(mod, "get_all_desktop_dirs"):
                    monkeypatch.setattr(mod, "get_all_desktop_dirs", _fake_all_desktops)

        # Keep workspace_service writes/reads out of repo USER_DATA & root settings.json by default
        ws_mod = sys.modules.get("services.workspace_service")
        if ws_mod is not None:
            isolated_ws_base = str(tmp_path / "_isolated_ws_base")
            os.makedirs(isolated_ws_base, exist_ok=True)
            monkeypatch.setattr(ws_mod, "BASE_DIR", isolated_ws_base)
            monkeypatch.setattr(ws_mod, "EXE_DIR", isolated_ws_base)
            monkeypatch.setattr(ws_mod, "SETTINGS_FILE", os.path.join(isolated_ws_base, "settings.json"))

        # Snapshot pre-test DB globals (preserves unittest.TestCase setUpClass while stopping leaks)
        pre_test_db_state = {}
        for db_mod_name in ("merge_logic", "payroll_merge_logic"):
            db_mod = sys.modules.get(db_mod_name)
            if db_mod is not None:
                pre_test_db_state[db_mod_name] = (
                    getattr(db_mod, "DB_NAME", None),
                    getattr(db_mod, "TABLE_NAME", None),
                )

        if "services.voucher_session_manager" in sys.modules:
            vsm = sys.modules["services.voucher_session_manager"]
            _snapshot_vsm(vsm)
            isolated_ud = str(tmp_path / "_isolated_vsm_ud")
            os.makedirs(isolated_ud, exist_ok=True)
            vsm.USER_DATA_DIR = isolated_ud
            vsm.STATE_FILE_PATH = os.path.join(isolated_ud, "browser_state.json")
            sm = getattr(vsm, "session_manager", None)
            if sm is not None:
                sm.user_data_dir = isolated_ud
                sm.state_file_path = os.path.join(isolated_ud, "browser_state.json")
                sm._bound_settings = None

        try:
            yield
        finally:
            vsm = sys.modules.get("services.voucher_session_manager")
            if vsm is not None:
                _snapshot_vsm(vsm)
                vsm.USER_DATA_DIR = _INITIAL_VSM_STATE.get("USER_DATA_DIR")
                vsm.STATE_FILE_PATH = _INITIAL_VSM_STATE.get("STATE_FILE_PATH")
                sm = getattr(vsm, "session_manager", None)
                if sm is not None:
                    sm.user_data_dir = _INITIAL_VSM_STATE.get("sm_ud")
                    sm.state_file_path = _INITIAL_VSM_STATE.get("sm_st")
                    sm._bound_settings = None

            for db_mod_name, (orig_db, orig_tbl) in pre_test_db_state.items():
                db_mod = sys.modules.get(db_mod_name)
                if db_mod is not None:
                    db_mod.DB_NAME = orig_db
                    db_mod.TABLE_NAME = orig_tbl

            ml_mod = sys.modules.get("merge_logic")
            if ml_mod is not None:
                try:
                    if hasattr(ml_mod, "_DF_CACHE_BY_DB") and isinstance(ml_mod._DF_CACHE_BY_DB, dict):
                        ml_mod._DF_CACHE_BY_DB.clear()
                    ml_mod._DF_CACHE_RAW = None
                    ml_mod._DF_CACHE_FILTERED = None
                    ml_mod._DF_CACHE_EXCL_HASH = None
                except Exception:
                    pass
except ImportError:
    pass
