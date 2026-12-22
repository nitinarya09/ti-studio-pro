import os
import shutil
import tempfile
import pytest
from unittest.mock import MagicMock, patch

from services.epay_service import EpayService
from services.export_service import VoucherFolderResolver, collect_voucher_search_dirs
from services.treasury_helper import TreasuryResolver


@pytest.fixture
def mock_treasury_fs():
    temp_dir = tempfile.mkdtemp(prefix="ti_test_treasury_")
    
    # Create mock directories
    gwalior_dir = os.path.join(temp_dir, "Gwalior")
    cha_dir = os.path.join(temp_dir, "CHA")
    os.makedirs(gwalior_dir, exist_ok=True)
    os.makedirs(cha_dir, exist_ok=True)

    # Both districts have a voucher numbered '0018'
    gwl_voucher = os.path.join(gwalior_dir, "1201284_140_2245_012025-26_0018")
    cha_voucher = os.path.join(cha_dir, "10288_060_8443_012025-26_0018")
    os.makedirs(gwl_voucher, exist_ok=True)
    os.makedirs(cha_voucher, exist_ok=True)

    # Dummy file inside each
    with open(os.path.join(gwl_voucher, "status.pdf"), "w") as f:
        f.write("gwalior voucher")
    with open(os.path.join(cha_voucher, "status.pdf"), "w") as f:
        f.write("chatarpur voucher")

    yield {
        "root": temp_dir,
        "gwalior_dir": gwalior_dir,
        "cha_dir": cha_dir,
        "gwl_voucher": gwl_voucher,
        "cha_voucher": cha_voucher,
    }

    shutil.rmtree(temp_dir, ignore_errors=True)


def test_epay_open_folder_strictly_isolated(mock_treasury_fs):
    """
    Verifies that when settings has 'Gwalior', clicking a Chatarpur row
    strictly resolves to the Chatarpur voucher folder and ignores Gwalior.
    """
    mock_api = MagicMock()
    mock_api._settings = {
        "current_treasury": "Gwalior",  # Stale/default settings pointing to Gwalior!
        "downloader_folder": mock_treasury_fs["root"],
        "storage_root": mock_treasury_fs["root"],
        "username": "nitin"
    }
    mock_api._current_treasury = "Gwalior"
    mock_api.workspace._get_treasury_dir.return_value = mock_treasury_fs["cha_dir"]

    epay = EpayService(mock_api)
    epay._settings = mock_api._settings
    epay._open_directory_in_os = MagicMock()

    # User clicks row for Chatarpur voucher 0018
    chatarpur_row = {
        "Voucher_Number": "060/8443/012025-26/0018",
        "Amount": "50000"
    }

    with patch("services.epay_service.get_all_desktop_dirs", return_value=[]):
        res = epay.open_epay_folder(chatarpur_row)
    assert res.get("success") is True

    # MUST have opened the Chatarpur voucher, NOT the Gwalior voucher!
    epay._open_directory_in_os.assert_called_once_with(mock_treasury_fs["cha_voucher"])
    assert epay._open_directory_in_os.call_args[0][0] != mock_treasury_fs["gwl_voucher"]


def test_epay_refuses_to_leak_across_districts(mock_treasury_fs):
    """
    Verifies that if voucher 0018 exists ONLY in Gwalior,
    querying for Chatarpur will NOT open Gwalior and will return not_downloaded.
    """
    # Delete the Chatarpur voucher so only Gwalior has 0018
    shutil.rmtree(mock_treasury_fs["cha_voucher"], ignore_errors=True)

    mock_api = MagicMock()
    mock_api._settings = {
        "current_treasury": "Gwalior",  # Settings says Gwalior
        "downloader_folder": mock_treasury_fs["root"],
        "storage_root": mock_treasury_fs["root"],
    }
    mock_api._current_treasury = "Gwalior"
    mock_api.workspace._get_treasury_dir.return_value = mock_treasury_fs["cha_dir"]

    epay = EpayService(mock_api)
    epay._settings = mock_api._settings
    epay._open_directory_in_os = MagicMock()

    # Query for Chatarpur
    chatarpur_row = {
        "Voucher_Number": "060/8443/012025-26/0018",
        "Amount": "50000"
    }

    with patch("services.epay_service.get_all_desktop_dirs", return_value=[]):
        res = epay.open_epay_folder(chatarpur_row)
    # Must report not downloaded, NOT open Gwalior!
    assert res.get("success") is False
    assert res.get("not_downloaded") is True
    assert "Chhatarpur" in res.get("message", "")
    epay._open_directory_in_os.assert_not_called()


def test_voucher_folder_resolver_isolation(mock_treasury_fs):
    """
    Tests VoucherFolderResolver in export_service strictly enforces treasury code isolation.
    """
    resolver = VoucherFolderResolver(
        search_dirs=[mock_treasury_fs["gwalior_dir"], mock_treasury_fs["cha_dir"]],
        expected_treasury_code="060"
    )

    chatarpur_row = {
        "Voucher_Number": "060/8443/012025-26/0018",
        "Amount": "50000"
    }

    resolved = resolver.resolve(chatarpur_row)
    assert resolved is not None
    assert resolved["path"] == mock_treasury_fs["cha_voucher"]
    assert resolved["path"] != mock_treasury_fs["gwl_voucher"]
