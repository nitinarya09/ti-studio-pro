# -*- coding: utf-8 -*-
"""Tests for resetting per-check POL settings when starting/switching to a new treasury or batch."""
import json
import os
import sqlite3
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_ANALYSER = os.path.join(_ROOT, "POL Analyser")
if _ANALYSER not in sys.path:
    sys.path.insert(0, _ANALYSER)


@pytest.fixture
def isolated_pol_settings(tmp_path, monkeypatch):
    import settings_manager

    orig_file = settings_manager.SETTINGS_FILE
    test_file = tmp_path / "settings_pro.json"
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(test_file))
    settings_manager.load_settings()
    yield settings_manager, test_file
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", orig_file)
    settings_manager.load_settings()


def _seed_custom_settings(settings_manager):
    settings_manager.set_setting("flag_4", "min_amount", "50000")
    settings_manager.set_setting("flag_4", "treasury", "180")
    settings_manager.set_setting("flag_4", "year", "2024")
    settings_manager.set_setting("flag_4", "major_heads", ["2055"])
    settings_manager.set_setting("flag_18", "threshold", "999999")
    settings_manager.set_setting("flag_18", "month", "03")
    settings_manager.append_exclusion_keywords(["CUSTOM_AUDIT_EXCLUSION"])
    settings_manager.set_check_enabled(20, True)


def _assert_flags_reset_and_globals_preserved(settings_manager):
    f4 = settings_manager.get_flag_settings(4)
    assert f4["min_amount"] == 0.0
    assert f4["amount_deviation"] == 0.0
    assert "treasury" not in f4
    assert "year" not in f4
    assert "major_heads" not in f4

    f18 = settings_manager.get_flag_settings(18)
    assert "threshold" not in f18
    assert "month" not in f18

    kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
    assert "CUSTOM_AUDIT_EXCLUSION" in kws
    assert settings_manager.is_check_enabled(20) is True


def test_settings_manager_reset_preserves_exclusions_and_enabled_checks(isolated_pol_settings):
    settings_manager, test_file = isolated_pol_settings
    _seed_custom_settings(settings_manager)

    assert settings_manager.get_flag_settings(4)["treasury"] == "180"
    assert settings_manager.reset_all_flag_settings() is True

    _assert_flags_reset_and_globals_preserved(settings_manager)
    # Reload from disk to ensure persistence
    settings_manager.load_settings()
    _assert_flags_reset_and_globals_preserved(settings_manager)
    assert test_file.exists()


def test_workspace_new_session_restore_and_pol_reset(tmp_path, monkeypatch, isolated_pol_settings):
    settings_manager, _ = isolated_pol_settings
    from services import workspace_service as ws_mod
    from services.workspace_service import WorkspaceService
    from services.pol_service import POLService
    import merge_logic

    monkeypatch.setattr(ws_mod, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(merge_logic, "DB_NAME", str(tmp_path / "active.db"))

    class _MockAudit:
        def __init__(self):
            self._current_results = {4: {"total": 10}}

    class _MockAPI:
        def __init__(self):
            self._settings = {
                "username": "auditor1",
                "storage_root": str(tmp_path),
                "current_treasury": "180",
            }
            self._window = None
            self._current_treasury = "180"
            self._current_treasury_dir = str(tmp_path / "180")
            self._db_treasury = "180"
            self._current_results = {4: {"total": 10}}
            self._current_vlc_linked_df = None
            self.audit = _MockAudit()
            self.workspace = None
            self.pol = None

        def get_active_db_path(self, treasury_name=None):
            t = treasury_name or self._current_treasury or "default"
            return str(tmp_path / t / "payments.db")

        def get_database_info(self):
            return {"exists": True, "total_rows": 1}

        def _push_call(self, fn, data):
            pass

    api = _MockAPI()
    monkeypatch.setattr(WorkspaceService, "save_settings", lambda self, data: True)
    ws = WorkspaceService(api)
    api.workspace = ws
    pol = POLService(api)
    api.pol = pol

    # Create dummy DB for Treasury 180 inside isolated tmp_path workspace and save session state + flag settings
    from pathlib import Path
    tr180_dir = Path(ws._get_treasury_dir(treasury_name="180"))
    db180 = tr180_dir / "payments.db"
    conn = sqlite3.connect(str(db180))
    conn.execute("CREATE TABLE ddo_payments (Treasury TEXT, Amount_Paid REAL)")
    conn.execute("INSERT INTO ddo_payments VALUES ('180', 100.0)")
    conn.commit()
    conn.close()

    _seed_custom_settings(settings_manager)
    save_res = ws.save_treasury_session_state()
    assert save_res.get("status") == "success"

    sdata = json.loads((tr180_dir / "session_state.json").read_text(encoding="utf-8"))
    assert sdata["flag_settings"]["flag_4"]["treasury"] == "180"

    # 1) Start New Session on Treasury 190 -> must reset per-check settings & clear caches
    init_res = ws.init_new_treasury_session("190")
    assert init_res.get("status") == "success"
    _assert_flags_reset_and_globals_preserved(settings_manager)
    assert api.audit._current_results == {}

    # 2) Restore Treasury 180 -> must restore Treasury 180's own saved flag_settings
    restore_res = ws.restore_treasury_session("180")
    assert restore_res.get("status") == "success"
    assert settings_manager.get_flag_settings(4)["treasury"] == "180"
    assert settings_manager.get_flag_settings(4)["year"] == "2024"

    # 3) Reset Analyser -> must reset per-check settings while keeping global exclusions & enabled checks
    reset_res = pol.reset_analyser()
    assert reset_res.get("status") == "success"
    _assert_flags_reset_and_globals_preserved(settings_manager)

    # 4) Restoring legacy session_state.json (without flag_settings key) must reset to defaults, not leak stale values
    _seed_custom_settings(settings_manager)
    del sdata["flag_settings"]
    (tr180_dir / "session_state.json").write_text(json.dumps(sdata), encoding="utf-8")
    restore_legacy = ws.restore_treasury_session("180")
    assert restore_legacy.get("status") == "success"
    _assert_flags_reset_and_globals_preserved(settings_manager)
