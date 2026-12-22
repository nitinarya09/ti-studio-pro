# -*- coding: utf-8 -*-
"""
Tests for Voucher Folder Export Feature
Verifies VoucherFolderResolver, batch voucher folder copy, manifest generation,
and API delegation.
"""
import os
import shutil
import tempfile
import pytest
import openpyxl

from services.export_service import VoucherFolderResolver, ExportService


class MockWorkspace:
    def __init__(self, treasury_dir=None):
        self._treasury_dir = treasury_dir

    def _get_treasury_dir(self):
        return self._treasury_dir

    def select_folder(self):
        return None


class MockAPI:
    def __init__(self, base_dir, treasury_dir=None):
        self._base_dir = base_dir
        self._settings = {}
        self.workspace = MockWorkspace(treasury_dir)
        self.export = ExportService(self)

    def export_selected_voucher_folders(self, checked_rows, target_dir=None):
        return self.export.export_selected_voucher_folders(checked_rows, target_dir)


@pytest.fixture
def sample_voucher_env():
    """Creates a temporary sandbox environment with downloaded voucher folders and files."""
    tmp_root = tempfile.mkdtemp(prefix="ti_test_vouchers_")
    src_dir = os.path.join(tmp_root, "downloads", "Ujjain")
    os.makedirs(src_dir, exist_ok=True)

    # Voucher 1: 260_430_8009_092022-23_0105
    v1_dir = os.path.join(src_dir, "260_430_8009_092022-23_0105")
    os.makedirs(v1_dir, exist_ok=True)
    with open(os.path.join(v1_dir, "bill_party_1.pdf"), "w") as f:
        f.write("pdf data 1")
    with open(os.path.join(v1_dir, "epay_912610110007092_1600000.xls"), "w") as f:
        f.write("xls data 1")
    with open(os.path.join(v1_dir, "SUCCESS.marker"), "w") as f:
        f.write("OK")

    # Voucher 2: 1000_430_2203_012025-26_0035
    v2_dir = os.path.join(src_dir, "1000_430_2203_012025-26_0035")
    os.makedirs(v2_dir, exist_ok=True)
    with open(os.path.join(v2_dir, "epay_schedule.xls"), "w") as f:
        f.write("xls data 2")

    dst_dir = os.path.join(tmp_root, "exported_output")
    os.makedirs(dst_dir, exist_ok=True)

    yield {
        "root": tmp_root,
        "src_dir": src_dir,
        "dst_dir": dst_dir,
        "v1_name": "260_430_8009_092022-23_0105",
        "v2_name": "1000_430_2203_012025-26_0035"
    }

    shutil.rmtree(tmp_root, ignore_errors=True)


def test_voucher_folder_resolver_exact_and_suffix_match(sample_voucher_env):
    """Test fast lookup by full folder name, clean voucher number, and suffix matching."""
    resolver = VoucherFolderResolver(search_dirs=[sample_voucher_env["src_dir"]])

    # Row 1: Matching voucher by voucher number
    row1 = {
        "SR": 9,
        "PARTY_NAME": "MAHBOOB MAGAR",
        "VOUCHER_NUMBER": "430/8009/092022-23/0105",
        "AMOUNT_PAID": "16,00,000",
        "Account No": "912610110007092",
        "DATE_OF_PAYMENT": "09/09/2022"
    }
    res1 = resolver.resolve(row1)
    assert res1["found"] is True
    assert res1["folder_name"] == sample_voucher_env["v1_name"]
    assert res1["files_count"] == 3
    assert "bill_party_1.pdf" in res1["files"]
    assert "epay_912610110007092_1600000.xls" in res1["files"]

    # Row 2: Matching voucher by voucher number
    row2 = {
        "SR": 1000,
        "PARTY_NAME": "TEST BENEFICIARY",
        "VOUCHER_NUMBER": "430/2203/012025-26/0035",
        "AMOUNT_PAID": "5,00,000"
    }
    res2 = resolver.resolve(row2)
    assert res2["found"] is True
    assert res2["folder_name"] == sample_voucher_env["v2_name"]
    assert res2["files_count"] == 1


def test_voucher_folder_resolver_not_found(sample_voucher_env):
    """Test behavior when a voucher is not downloaded yet."""
    resolver = VoucherFolderResolver(search_dirs=[sample_voucher_env["src_dir"]])
    row_missing = {
        "SR": 9999,
        "PARTY_NAME": "MISSING PARTY",
        "VOUCHER_NUMBER": "430/9999/999999-99/9999",
        "AMOUNT_PAID": "10,000"
    }
    res = resolver.resolve(row_missing)
    assert res["found"] is False
    assert res["path"] is None
    assert res["files_count"] == 0


def test_export_selected_voucher_folders(sample_voucher_env):
    """Test batch export of selected voucher folders and generation of Excel manifest."""
    api = MockAPI(base_dir=sample_voucher_env["root"], treasury_dir=sample_voucher_env["src_dir"])

    checked_rows = [
        {
            "SR": 9,
            "PARTY_NAME": "MAHBOOB MAGAR",
            "VOUCHER_NUMBER": "430/8009/092022-23/0105",
            "AMOUNT_PAID": "16,00,000",
            "Account No": "912610110007092",
            "DATE_OF_PAYMENT": "09/09/2022"
        },
        {
            "SR": 1000,
            "PARTY_NAME": "TEST BENEFICIARY",
            "VOUCHER_NUMBER": "430/2203/012025-26/0035",
            "AMOUNT_PAID": "5,00,000",
            "Account No": "1234567890",
            "DATE_OF_PAYMENT": "15/01/2025"
        },
        {
            "SR": 50,
            "PARTY_NAME": "NON DOWNLOADED VOUCHER",
            "VOUCHER_NUMBER": "430/8888/012024-25/0001",
            "AMOUNT_PAID": "1,00,000",
            "Account No": "9999999999",
            "DATE_OF_PAYMENT": "01/01/2024"
        }
    ]

    result = api.export_selected_voucher_folders(checked_rows, target_dir=sample_voucher_env["dst_dir"])

    assert result["success"] is True
    assert result["total"] == 3
    assert result["copied_count"] == 2
    assert result["missing_count"] == 1
    assert result["target_dir"] == sample_voucher_env["dst_dir"]

    # Check copied folders in destination
    v1_dst = os.path.join(sample_voucher_env["dst_dir"], sample_voucher_env["v1_name"])
    assert os.path.isdir(v1_dst)
    assert os.path.isfile(os.path.join(v1_dst, "bill_party_1.pdf"))
    assert os.path.isfile(os.path.join(v1_dst, "epay_912610110007092_1600000.xls"))

    v2_dst = os.path.join(sample_voucher_env["dst_dir"], sample_voucher_env["v2_name"])
    assert os.path.isdir(v2_dst)
    assert os.path.isfile(os.path.join(v2_dst, "epay_schedule.xls"))

    # Check Manifest file
    manifest_file = os.path.join(sample_voucher_env["dst_dir"], "Exported_Vouchers_Manifest.xlsx")
    assert os.path.isfile(manifest_file)

    wb = openpyxl.load_workbook(manifest_file)
    ws = wb["Exported Vouchers"]
    assert ws.cell(row=1, column=1).value == "Sr No"
    assert ws.cell(row=1, column=2).value == "Voucher No"
    assert ws.cell(row=1, column=7).value == "Export Status"

    # Row 2 (Voucher 1): Exported
    assert ws.cell(row=2, column=2).value == "430/8009/092022-23/0105"
    assert ws.cell(row=2, column=7).value == "Exported"
    assert ws.cell(row=2, column=8).value == 3

    # Row 3 (Voucher 2): Exported
    assert ws.cell(row=3, column=2).value == "430/2203/012025-26/0035"
    assert ws.cell(row=3, column=7).value == "Exported"
    assert ws.cell(row=3, column=8).value == 1

    # Row 4 (Voucher 3): Not Downloaded
    assert ws.cell(row=4, column=2).value == "430/8888/012024-25/0001"
    assert ws.cell(row=4, column=7).value == "Not Downloaded"
    assert ws.cell(row=4, column=8).value == 0


def test_export_canonical_naming_and_sibling_merge():
    """
    Verifies that:
    1. Folders are exported with canonical full names: {sr}_{try}_{mh}_{mfy}_{vch}
       (e.g. 1952508_070_2235_082024-25_0046).
    2. Sibling folders (e.g. canonical folder in chi/ and short epay folder in nitin/CHI/)
       have all files merged into the canonical destination directory.
    3. False-positive matching (e.g. voucher 0588 matching voucher 0579 because of same
       account and amount) is strictly prevented.
    """
    tmp_root = tempfile.mkdtemp(prefix="ti_test_canonical_")
    try:
        chi_dir = os.path.join(tmp_root, "chi")
        nitin_chi_dir = os.path.join(tmp_root, "nitin", "CHI")
        dst_dir = os.path.join(tmp_root, "exported")
        os.makedirs(chi_dir, exist_ok=True)
        os.makedirs(nitin_chi_dir, exist_ok=True)
        os.makedirs(dst_dir, exist_ok=True)

        # 1. Voucher 0046 (Sr 1952508):
        # Canonical folder in chi/ with voucher PDFs
        v46_canon = os.path.join(chi_dir, "1952508_070_2235_082024-25_0046")
        os.makedirs(v46_canon, exist_ok=True)
        with open(os.path.join(v46_canon, "Show_MPTC.pdf"), "w") as f: f.write("mptc")
        with open(os.path.join(v46_canon, "2894000.pdf"), "w") as f: f.write("order")

        # Sibling short folder in nitin/CHI/ with epay Excel
        v46_short = os.path.join(nitin_chi_dir, "1952508_0046")
        os.makedirs(v46_short, exist_ok=True)
        with open(os.path.join(v46_short, "epay_33074694849_2000.xls"), "w") as f: f.write("epay")

        # 2. Voucher 0579 (Sr 2953783):
        v579_canon = os.path.join(chi_dir, "2953783_070_2202_062022-23_0579")
        os.makedirs(v579_canon, exist_ok=True)
        with open(os.path.join(v579_canon, "bill_party.pdf"), "w") as f: f.write("party")
        with open(os.path.join(v579_canon, "epay_33074694849_14198.xls"), "w") as f: f.write("epay579")

        api = MockAPI(base_dir=tmp_root, treasury_dir=chi_dir)
        api._settings = {"storage_root": tmp_root}

        resolver = VoucherFolderResolver(search_dirs=[chi_dir, nitin_chi_dir], expected_treasury_code="070")

        # Test Row 1: Voucher 0046 (Sr 1952508)
        row_0046 = {
            "SrNo": "1952508",
            "Voucher_No": "0046",
            "Voucher_Number": "070/2235/082024-25/0046",
            "Account_Number": "33074694849",
            "Amount_Paid": "2000",
            "Treasury": "070",
            "Major_Head": "2235",
            "Month": "08",
            "Year": "2024"
        }
        res_46 = resolver.resolve(row_0046)
        assert res_46["found"] is True
        assert res_46["canonical_folder_name"] == "1952508_070_2235_082024-25_0046"
        assert res_46["folder_name"] == "1952508_070_2235_082024-25_0046"
        # Sibling files merged
        assert "Show_MPTC.pdf" in res_46["files"]
        assert "2894000.pdf" in res_46["files"]
        assert "epay_33074694849_2000.xls" in res_46["files"]
        assert res_46["files_count"] == 3

        # Test Row 2: Voucher 0588 (NOT downloaded - has same acc and amt as 0579)
        row_0588 = {
            "SrNo": "2642979",
            "Voucher_No": "0588",
            "Voucher_Number": "070/2202/112021-22/0588",
            "Account_Number": "33074694849",
            "Amount_Paid": "14198",
            "Treasury": "070"
        }
        res_588 = resolver.resolve(row_0588)
        # MUST NOT match voucher 0579!
        assert res_588["found"] is False
        assert res_588["path"] is None

        # Test Full Export
        export_rows = [row_0046, row_0588]
        result = resolver_export_test(resolver, export_rows, dst_dir)
        assert result["total"] == 2
        assert result["copied_count"] == 1
        assert result["missing_count"] == 1

        # Check destination directory
        dst_folder = os.path.join(dst_dir, "1952508_070_2235_082024-25_0046")
        assert os.path.isdir(dst_folder)
        dst_files = set(os.listdir(dst_folder))
        assert dst_files == {"Show_MPTC.pdf", "2894000.pdf", "epay_33074694849_2000.xls"}

    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def resolver_export_test(resolver, checked_rows, target_dir):
    copied_count = 0
    missing_count = 0
    copied_dest_folders = set()

    for idx, row in enumerate(checked_rows, 1):
        info = resolver.resolve(row, fallback_sr=idx)
        if info["found"] and info["path"]:
            src_path = info["path"]
            dst_folder_name = info.get("canonical_folder_name") or info.get("folder_name")
            dst_path = os.path.join(target_dir, dst_folder_name)
            os.makedirs(dst_path, exist_ok=True)

            if os.path.abspath(src_path) != os.path.abspath(dst_path):
                shutil.copytree(src_path, dst_path, dirs_exist_ok=True)
            for sib in info.get("sibling_paths", []):
                if os.path.exists(sib) and os.path.abspath(sib) != os.path.abspath(dst_path):
                    shutil.copytree(sib, dst_path, dirs_exist_ok=True)

            if dst_folder_name not in copied_dest_folders:
                copied_dest_folders.add(dst_folder_name)
                copied_count += 1
        else:
            missing_count += 1

    return {"total": len(checked_rows), "copied_count": copied_count, "missing_count": missing_count}

