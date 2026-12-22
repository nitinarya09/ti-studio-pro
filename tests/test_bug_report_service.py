# -*- coding: utf-8 -*-
"""
Unit tests for BugReportService and in-app feedback reporting feature in TI Studio Pro v3.4.4.
"""
import os
import json
import zipfile
import pytest
from unittest.mock import MagicMock, patch

from services.bug_report_service import BugReportService
from api import TIStudioAPI


@pytest.fixture
def mock_api():
    api = MagicMock()
    api._base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    api.get_current_treasury.return_value = "4101 - PAO New Delhi"
    api._settings = {
        "current_treasury": "4101 - PAO New Delhi",
        "bug_report_webhook_url": "https://script.google.com/macros/s/TEST/exec"
    }
    return api


@pytest.fixture
def bug_service(mock_api):
    return BugReportService(mock_api)


def test_get_diagnostics(bug_service):
    diag = bug_service.get_diagnostics()
    assert isinstance(diag, dict)
    assert diag.get("app_version") == "3.5.2"
    assert "os" in diag
    assert "python_version" in diag
    assert "architecture" in diag
    assert diag.get("active_treasury") == "4101 - PAO New Delhi"


def test_encode_file_and_validation(bug_service, tmp_path):
    # Test nonexistent file returns None
    assert bug_service._encode_file(str(tmp_path / "nonexistent.png")) is None

    # Test real text file
    test_file = tmp_path / "sample.txt"
    test_file.write_text("Hello Bug Tracker", encoding="utf-8")

    encoded = bug_service._encode_file(str(test_file))
    assert encoded is not None
    assert encoded["filename"] == "sample.txt"
    assert encoded["size_bytes"] > 0
    assert encoded["data_base64"] is not None
    assert "plain" in encoded["mime_type"] or "text" in encoded["mime_type"] or "octet-stream" in encoded["mime_type"]


def test_export_bundle_zip(bug_service, tmp_path):
    # Create a dummy attachment
    dummy_att = tmp_path / "screenshot.png"
    dummy_att.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR...")
    encoded_att = bug_service._encode_file(str(dummy_att))

    target_zip = tmp_path / "offline_report.zip"
    bug_service.api.save_file_dialog = MagicMock(return_value=str(target_zip))

    payload = {
        "title": "Calculation mismatch in Flag 3",
        "description": "Duplicate payments count does not match filtered total.",
        "issue_type": "Calculation Discrepancy",
        "module": "Check 3: Same Party Multiple Payments",
        "user_name": "Senior Auditor",
        "user_email": "auditor@test.gov.in",
        "diagnostics": bug_service.get_diagnostics(),
        "attachments": [encoded_att]
    }

    result = bug_service.export_bundle_zip(payload)

    assert result["status"] == "success"
    assert os.path.exists(target_zip)

    # Inspect zip contents
    with zipfile.ZipFile(target_zip, 'r') as zf:
        namelist = zf.namelist()
        assert "Report_Details.txt" in namelist
        assert "Attachments/screenshot.png" in namelist

        details_content = zf.read("Report_Details.txt").decode("utf-8")
        assert "TI STUDIO PRO BUG REPORT BUNDLE" in details_content
        assert "Calculation mismatch in Flag 3" in details_content
        assert "auditor@test.gov.in" in details_content
        assert "3.5.2" in details_content


def test_api_config_gateway(tmp_path, monkeypatch):
    # Test get_bug_report_config and save_bug_report_config via API
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{}", encoding="utf-8")
    storage_root = tmp_path / "storage"
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr("services.common.get_all_desktop_dirs", lambda: [])

    api = TIStudioAPI(settings={"storage_root": str(storage_root)}, base_dir=str(tmp_path))

    res_save = api.save_bug_report_config("https://script.google.com/macros/s/DEPLOYED/exec")
    assert res_save["status"] == "success"

    cfg = api.get_bug_report_config()
    assert cfg["webhook_url"] == "https://script.google.com/macros/s/DEPLOYED/exec"


def test_submit_report_validation(bug_service):
    # Empty title
    res = bug_service.submit_report({"title": "", "description": "desc", "issue_type": "Bug"})
    assert res["status"] == "error"
    assert "subject / title" in res["message"]

    # Empty description
    res = bug_service.submit_report({"title": "Something broke", "description": "", "issue_type": "Bug"})
    assert res["status"] == "error"
    assert "description" in res["message"]


def test_submit_report_missing_webhook(bug_service):
    bug_service.api._settings = {}
    res = bug_service.submit_report({
        "title": "Bug found",
        "description": "Details of bug",
        "issue_type": "Bug",
        "webhook_url": ""
    })
    assert res["status"] == "no_webhook"
    assert res.get("can_export_zip") is True


def test_submit_report_success_mocked(bug_service):
    fake_response = MagicMock()
    fake_response.status_code = 200
    fake_response.json.return_value = {
        "status": "success",
        "issue_id": "BUG-20261002-1234",
        "message": "Report logged successfully to Google Sheet"
    }

    with patch("requests.post", return_value=fake_response) as mock_post:
        res = bug_service.submit_report({
            "title": "UI button overlapping",
            "description": "The wizard circles overlap on smaller screens",
            "issue_type": "UI / Display Issue",
            "module": "Top Stepper Wizard",
            "user_name": "Test User",
            "user_email": "test@example.com",
            "webhook_url": "https://script.google.com/macros/s/ABC/exec",
            "diagnostics": {"app_version": "3.5.2"}
        })

        assert res["status"] == "success"
        assert res["issue_id"] == "BUG-20261002-1234"
        assert mock_post.called
        args, kwargs = mock_post.call_args
        assert args[0] == "https://script.google.com/macros/s/ABC/exec"
        payload = kwargs["json"]
        assert payload["title"] == "UI button overlapping"
        assert payload["app_version"] == "3.5.2"


def test_google_apps_script_file_exists():
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    script_file = os.path.join(root_dir, "google_apps_script_bug_tracker.js")
    assert os.path.exists(script_file)
    with open(script_file, "r", encoding="utf-8") as f:
        content = f.read()
    assert "doPost(e)" in content
    assert "TI Studio Pro" in content
    assert "TI Studio Pro Bug Attachments" in content
