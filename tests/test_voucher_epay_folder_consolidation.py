# -*- coding: utf-8 -*-
import os
import shutil
import tempfile
import pytest
from services.epay_service import sync_sibling_folders, sync_treasury_sibling_folders, EpayService
from services.export_service import VoucherFolderResolver

class DummyApi:
    def __init__(self, test_dir):
        self._settings = {"current_treasury": "Bhopal"}
        self._base_dir = test_dir
        self._current_treasury = "Bhopal"
        self._window = None

    def _push_call(self, *args, **kwargs):
        pass


def test_sync_sibling_folders():
    with tempfile.TemporaryDirectory() as tmpdir:
        dir_a = os.path.join(tmpdir, "2226689_0051")
        dir_b = os.path.join(tmpdir, "2226689_030_2245_102023-24_0051")
        os.makedirs(dir_a, exist_ok=True)
        os.makedirs(dir_b, exist_ok=True)

        # In dir_a, write epay excel
        with open(os.path.join(dir_a, "epay_4015394443_400000.xls"), "w") as f:
            f.write("dummy epay content")

        # In dir_b, write voucher pdfs
        with open(os.path.join(dir_b, "Show_MPTC.pdf"), "w") as f:
            f.write("dummy mptc content")
        with open(os.path.join(dir_b, "bill_party_123.pdf"), "w") as f:
            f.write("dummy bill party content")
        with open(os.path.join(dir_b, "SUCCESS.marker"), "w") as f:
            f.write("DONE")

        # Verify initial state
        assert len(os.listdir(dir_a)) == 1
        assert len(os.listdir(dir_b)) == 3

        # Run sync
        sync_sibling_folders(dir_a, dir_b)

        # Both folders should have all 4 files
        files_a = set(os.listdir(dir_a))
        files_b = set(os.listdir(dir_b))

        expected = {"epay_4015394443_400000.xls", "Show_MPTC.pdf", "bill_party_123.pdf", "SUCCESS.marker"}
        assert files_a == expected
        assert files_b == expected


def test_sync_treasury_sibling_folders():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create 2 pairs of sibling folders
        p1_a = os.path.join(tmpdir, "1118218_0022")
        p1_b = os.path.join(tmpdir, "1118218_030_2245_082025-26_0022")
        p2_a = os.path.join(tmpdir, "2226689_0051")
        p2_b = os.path.join(tmpdir, "2226689_030_2245_102023-24_0051")

        for d in [p1_a, p1_b, p2_a, p2_b]:
            os.makedirs(d, exist_ok=True)

        with open(os.path.join(p1_a, "epay_p1.xls"), "w") as f: f.write("1")
        with open(os.path.join(p1_b, "Show_MPTC.pdf"), "w") as f: f.write("2")

        with open(os.path.join(p2_a, "epay_p2.xls"), "w") as f: f.write("3")
        with open(os.path.join(p2_b, "Show_MPTC.pdf"), "w") as f: f.write("4")

        synced_count = sync_treasury_sibling_folders(tmpdir)
        assert synced_count == 2

        assert "Show_MPTC.pdf" in os.listdir(p1_a)
        assert "epay_p1.xls" in os.listdir(p1_b)
        assert "Show_MPTC.pdf" in os.listdir(p2_a)
        assert "epay_p2.xls" in os.listdir(p2_b)


def test_voucher_folder_resolver_sync():
    with tempfile.TemporaryDirectory() as tmpdir:
        treasury_dir = os.path.join(tmpdir, "Bhopal")
        os.makedirs(treasury_dir, exist_ok=True)

        dir_a = os.path.join(treasury_dir, "500_0010")
        dir_b = os.path.join(treasury_dir, "500_030_2245_102023-24_0010")
        os.makedirs(dir_a, exist_ok=True)
        os.makedirs(dir_b, exist_ok=True)

        with open(os.path.join(dir_a, "epay_test.xls"), "w") as f: f.write("epay")
        with open(os.path.join(dir_b, "Show_MPTC.pdf"), "w") as f: f.write("pdf")

        resolver = VoucherFolderResolver(search_dirs=[treasury_dir], expected_treasury_code="Bhopal")
        row_data = {
            "Sr No": "500",
            "Voucher Number": "030/2245/102023-24/0010",
            "Amount Paid": "1000"
        }

        info = resolver.resolve(row_data)
        assert info["found"] is True
        # Resolver should have triggered sibling sync
        assert "Show_MPTC.pdf" in os.listdir(dir_a)
        assert "epay_test.xls" in os.listdir(dir_b)
        assert "Show_MPTC.pdf" in info["files"]
        assert "epay_test.xls" in info["files"]
