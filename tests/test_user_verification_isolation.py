# -*- coding: utf-8 -*-
"""
Integration test for user verification path isolation and WinError 5 prevention.
Verifies that when running on ANY machine with ANY previous foreign settings:
- Alien user profiles (e.g. C:\\Users\\someone_else) are rejected and sanitized.
- save_username succeeds seamlessly without PermissionError / WinError 5.
- Directories are created safely in the current user's real desktop / workspace.
"""
import os
import sys
import tempfile
import pytest

# Add base directory to sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from services.workspace_service import WorkspaceService
from services.common import get_real_desktop


class MockAPI:
    def __init__(self, settings):
        self._settings = settings
        self._window = None
        self._base_dir = BASE_DIR
        self._current_treasury = "Bhopal"
        self._current_treasury_dir = ""


def test_is_path_safe_and_writable_rejects_foreign_user():
    """Confirms that paths pointing to another Windows user's profile are rejected."""
    current_user = os.path.basename(os.path.expanduser("~"))
    fake_alien_user = "totally_different_user_xyz_123"
    fake_alien_path = os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users", fake_alien_user, "Desktop", "TI Studio")
    
    # Must reject alien user profile path
    assert WorkspaceService._is_path_safe_and_writable(fake_alien_path) is False


def test_is_path_safe_and_writable_accepts_current_desktop(tmp_path, monkeypatch):
    """Confirms that current user desktop path is accepted."""
    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("services.common.get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr("services.workspace_service.get_real_desktop", lambda: str(fake_desktop))
    test_ti_dir = os.path.join(str(fake_desktop), "TI Studio")
    assert WorkspaceService._is_path_safe_and_writable(test_ti_dir) is True


def test_get_storage_root_sanitizes_alien_downloader_folder(tmp_path, monkeypatch):
    """When settings.json contains a foreign user's path, _get_storage_root discards it and enforces user workspace isolation."""
    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("services.common.get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr("services.workspace_service.get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.BASE_DIR", str(tmp_path))

    alien_path = os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users", "alien_auditor", "Desktop", "TI Studio", "Raisen")
    settings = {
        "downloader_folder": alien_path,
        "storage_root": alien_path,
        "username": "NewAuditor",
        "current_treasury": "Bhopal"
    }
    api = MockAPI(settings)
    ws = WorkspaceService(api)

    root = ws._get_storage_root()
    assert alien_path not in root
    assert "workspaces" in root.lower()
    # Settings should have discarded alien paths and enforced isolated user workspace
    assert alien_path not in (settings.get("storage_root") or "")
    assert os.path.normpath(settings.get("storage_root") or "") == os.path.normpath(root)
    assert settings.get("downloader_folder") == ""


def test_save_username_succeeds_with_alien_previous_path(tmp_path, monkeypatch):
    """When a new user launches the app on a system that had a foreign path in settings,
    save_username must NOT raise WinError 5 and must configure a valid local workspace."""
    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("services.common.get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr("services.workspace_service.get_real_desktop", lambda: str(fake_desktop))
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.BASE_DIR", str(tmp_path))

    alien_path = os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users", "alien_auditor", "Desktop", "TI Studio", "Raisen")
    settings = {
        "downloader_folder": alien_path,
        "username": "OldAuditor",
        "current_treasury": "Bhopal"
    }
    api = MockAPI(settings)
    ws = WorkspaceService(api)
    ws.save_settings = lambda s: True

    result = ws.save_username("AuditOfficer_01")
    assert "error" not in result
    assert result["username"] == "AuditOfficer_01"

    new_dl = result["downloader_folder"]
    assert alien_path not in new_dl
    assert os.path.exists(new_dl)
    assert "AuditOfficer_01".lower() in new_dl.lower()
    assert "bhopal" in new_dl.lower()


def test_app_load_settings_sanitizes_alien_profile(tmp_path):
    """load_settings in app.py must sanitize alien Windows user profile paths on startup."""
    import app
    fake_settings_file = tmp_path / "settings.json"
    alien_path = os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users", "foreign_user_99", "Desktop", "TI Studio")
    fake_data = {
        "theme": "Dark",
        "username": "Nitin",
        "downloader_folder": alien_path,
        "storage_root": alien_path
    }
    import json
    with open(fake_settings_file, "w", encoding="utf-8") as f:
        json.dump(fake_data, f)

    orig_settings_file = app.SETTINGS_FILE
    try:
        app.SETTINGS_FILE = str(fake_settings_file)
        loaded = app.load_settings()
        assert loaded["downloader_folder"] == ""
        assert loaded["storage_root"] == ""
    finally:
        app.SETTINGS_FILE = orig_settings_file


@pytest.fixture(autouse=True)
def _isolate_user_verif_runtime_dirs(tmp_path, monkeypatch):
    """Ensure user-verification tests never write USER_DATA or settings under repo root."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.common.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.workspace_service.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.workspace_service.BASE_DIR", str(tmp_path))
    monkeypatch.setattr("services.voucher_session_manager.EXE_DIR", str(tmp_path))


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
