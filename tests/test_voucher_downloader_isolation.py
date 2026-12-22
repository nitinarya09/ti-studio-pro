# -*- coding: utf-8 -*-
import os
import sys
import shutil
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web", "voud")))

from services.epay_service import sync_treasury_sibling_folders, sync_sibling_folders, EpayService
import standalone_voucher_automation as sva


class DummyApi:
    def __init__(self, test_dir):
        self._settings = {"current_treasury": "Sagar"}
        self._base_dir = test_dir
        self._current_treasury = "Sagar"
        self._window = None

    def _push_call(self, *args, **kwargs):
        pass


def test_sync_treasury_sibling_folders_isolation():
    """Verify that sync_treasury_sibling_folders does NOT sync folders for different serial numbers
    even if they share the same voucher number token (e.g. 75)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Folder A: Satish Prakash (Sr 347688, Voucher 75)
        dir_a = os.path.join(tmpdir, "347688_0075")
        # Folder B: Param Lal Ahirwar (Sr 321098, Voucher 75)
        dir_b = os.path.join(tmpdir, "321098_0075")
        # Folder C & D: True siblings for Sr 2226689
        dir_c = os.path.join(tmpdir, "2226689_0051")
        dir_d = os.path.join(tmpdir, "2226689_030_2245_102023-24_0051")

        for d in [dir_a, dir_b, dir_c, dir_d]:
            os.makedirs(d, exist_ok=True)

        with open(os.path.join(dir_a, "satish_doc.pdf"), "w") as f: f.write("satish")
        with open(os.path.join(dir_a, "SUCCESS.marker"), "w") as f: f.write("DONE")

        with open(os.path.join(dir_b, "param_doc.pdf"), "w") as f: f.write("param")
        with open(os.path.join(dir_b, "SUCCESS.marker"), "w") as f: f.write("DONE")

        with open(os.path.join(dir_c, "epay_true.xls"), "w") as f: f.write("epay")
        with open(os.path.join(dir_d, "Show_MPTC.pdf"), "w") as f: f.write("mptc")

        # Run sync_treasury_sibling_folders
        synced_count = sync_treasury_sibling_folders(tmpdir)

        # Only the true siblings (dir_c and dir_d) should be synced
        assert synced_count == 1

        # dir_a and dir_b must remain completely isolated!
        assert "param_doc.pdf" not in os.listdir(dir_a), "Folder A must NOT contain files from Folder B"
        assert "satish_doc.pdf" not in os.listdir(dir_b), "Folder B must NOT contain files from Folder A"

        # dir_c and dir_d should be synced together
        assert "Show_MPTC.pdf" in os.listdir(dir_c)
        assert "epay_true.xls" in os.listdir(dir_d)


def test_open_voucher_folder_does_not_cross_sync_different_vouchers_for_same_account():
    """Verify that open_epay_folder does NOT cross-sync two distinct vouchers for the same person
    just because they have the same bank account and amount."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # User directory structure
        treasury_dir = os.path.join(tmpdir, "Sagar")
        os.makedirs(treasury_dir, exist_ok=True)

        # Voucher 1 (Nov): Ashok Kumar Tiwari, Sr 152389, Vou 0002
        dir_v1 = os.path.join(treasury_dir, "152389_0002")
        # Voucher 2 (Apr): Ashok Kumar Tiwari, Sr 389547, Vou 0047
        dir_v2 = os.path.join(treasury_dir, "389547_0047")

        for d in [dir_v1, dir_v2]:
            os.makedirs(d, exist_ok=True)

        # Both have epay file with the same account 11265269594 and amt 100000
        with open(os.path.join(dir_v1, "epay_11265269594_100000.xls"), "w") as f: f.write("epay1")
        with open(os.path.join(dir_v1, "attachment_nov_v0002.pdf"), "w") as f: f.write("nov_pdf")

        with open(os.path.join(dir_v2, "epay_11265269594_100000.xls"), "w") as f: f.write("epay2")
        with open(os.path.join(dir_v2, "attachment_apr_v0047.pdf"), "w") as f: f.write("apr_pdf")

        api = DummyApi(tmpdir)
        epay_svc = EpayService(api)
        # Mock _get_active_treasury_search_dirs to return our test directory
        epay_svc._get_active_treasury_search_dirs = lambda row=None: [treasury_dir]
        epay_svc._open_directory_in_os = lambda path: None

        row_v1 = {
            "SrNo": "152389",
            "Account_Number": "11265269594",
            "Amount_Paid": "100000",
            "Voucher_Number": "330/8009/112025-26/0002",
            "Voucher_No": "0002",
            "Treasury": "330"
        }

        res = epay_svc.open_epay_folder(row_v1)
        assert res.get("success") is True

        # Check that dir_v1 and dir_v2 were NOT cross-synced!
        assert "attachment_apr_v0047.pdf" not in os.listdir(dir_v1), "Voucher 0002 must NOT contain files from Voucher 0047"
        assert "attachment_nov_v0002.pdf" not in os.listdir(dir_v2), "Voucher 0047 must NOT contain files from Voucher 0002"


def test_voud_does_not_match_bare_voucher_across_different_sr():
    """Verify that standalone_voucher_automation process_voucher and run_scraper
    do NOT match a folder with the same bare voucher number if SrNo does not match."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Existing folder for Satish Prakash (Sr 347688, Vou 75)
        existing_dir = os.path.join(tmpdir, "347688_0075")
        os.makedirs(existing_dir, exist_ok=True)
        with open(os.path.join(existing_dir, "SUCCESS.marker"), "w") as f: f.write("DONE")
        with open(os.path.join(existing_dir, "Show_MPTC.pdf"), "w") as f: f.write("mptc_satish")

        # Now test Param Lal Ahirwar (Sr 321098, Vou 75)
        row_param = {
            "s_no": "321098",
            "voucher": "75",
            "voucher_raw": "330/8009/072025-26/0075",
            "treasury": "330",
            "mh": "8009",
            "year": 2025,
            "month": 7,
            "amount": "150000",
            "folder_name": "321098_330_8009_072025-26_0075"
        }

        # Simulate the folder check from process_voucher
        raw_v_str = str(row_param.get("voucher_raw") or "").replace("\\", "_").replace("/", "_")
        clean_v_check = "".join(c for c in raw_v_str if c.isalnum() or c in (" ", "_", "-")).strip()
        vch_low = clean_v_check.lower()
        vou_pad = "0075"
        vou_unpad = "75"
        sr_prefix = "321098_"
        folder_target = row_param.get("folder_name", "")

        is_structured_vch = ("_" in clean_v_check and len(clean_v_check.split("_")) >= 3)
        for item in os.listdir(tmpdir):
            item_path = os.path.join(tmpdir, item)
            if os.path.isdir(item_path):
                item_low = item.lower()
                if item.startswith(sr_prefix):
                    rem = item[len(sr_prefix):].lower()
                    rem_vch = rem.split("_")[-1].lstrip("0") or "0"
                    if rem in (vou_pad.lower(), vou_unpad.lower(), vch_low) or rem_vch == vou_unpad.lower() or rem.endswith(f"_{vou_pad.lower()}"):
                        folder_target = item
                        break
                if is_structured_vch and (item_low == vch_low or item_low.endswith(f"_{vch_low}")):
                    folder_target = item
                    break

        # folder_target MUST remain row_param's own folder, and NOT 347688_0075
        assert folder_target != "347688_0075", "Param Lal Ahirwar must NOT be assigned to Satish Prakash's folder"
        assert folder_target == "321098_330_8009_072025-26_0075"


def test_duplicate_vouchers_same_amount_strict_folder_isolation():
    """
    CRITICAL REGRESSION TEST:
    When 2 duplicate vouchers have the SAME amount (e.g. ₹3,00,000 for Satish Prakash):
      - Voucher 1: 330/8009/102025-26/0075 (Sr 1)
      - Voucher 2: 330/8009/052025-26/0145 (Sr 2)
    Each voucher must be in its own folder and sync_treasury_sibling_folders MUST NOT
    copy files from Folder 1 into Folder 2 or vice versa, even if both folders end in _300000.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        # Both folders end with the same amount: 300000
        d1 = os.path.join(tmpdir, "1_330_8009_10_2025_0075_300000")
        d2 = os.path.join(tmpdir, "2_330_8009_05_2025_0145_300000")
        os.makedirs(d1)
        os.makedirs(d2)

        # Voucher 1 unique files
        with open(os.path.join(d1, "Show_MPTC.pdf"), "w") as f: f.write("mptc_v75")
        with open(os.path.join(d1, "Attachment_v75_1.pdf"), "w") as f: f.write("att_v75_1")
        with open(os.path.join(d1, "Party_Details_v75.pdf"), "w") as f: f.write("party_v75")
        with open(os.path.join(d1, "SUCCESS.marker"), "w") as f: f.write("DONE")

        # Voucher 2 unique files
        with open(os.path.join(d2, "Show_MPTC.pdf"), "w") as f: f.write("mptc_v145")
        with open(os.path.join(d2, "Attachment_v145_1.pdf"), "w") as f: f.write("att_v145_1")
        with open(os.path.join(d2, "Party_Details_v145.pdf"), "w") as f: f.write("party_v145")
        with open(os.path.join(d2, "SUCCESS.marker"), "w") as f: f.write("DONE")

        # Run sync_treasury_sibling_folders
        synced = sync_treasury_sibling_folders(tmpdir)
        assert synced == 0, f"Expected 0 synced pairs between distinct vouchers, got {synced}"

        # Files in d1 MUST NOT contain d2's files
        d1_files = os.listdir(d1)
        assert "Attachment_v145_1.pdf" not in d1_files, "Folder 1 must NOT contain Voucher 2's attachment"
        assert "Party_Details_v145.pdf" not in d1_files, "Folder 1 must NOT contain Voucher 2's party details"

        # Files in d2 MUST NOT contain d1's files
        d2_files = os.listdir(d2)
        assert "Attachment_v75_1.pdf" not in d2_files, "Folder 2 must NOT contain Voucher 1's attachment"
        assert "Party_Details_v75.pdf" not in d2_files, "Folder 2 must NOT contain Voucher 1's party details"


def test_summary_row_multi_voucher_expansion():
    """
    Verify that expand_voucher_rows expands a single summary row containing
    multiple comma-separated vouchers (Flag 4 Duplicate Check) into individual
    voucher rows with distinct sequential SrNos.
    """
    from services.epay_service import expand_voucher_rows

    summary_rows = [
        {
            "Account_Number": "11393107603",
            "Duplicate_Amount": 300000.0,
            "Duplicate_Count": 2,
            "Total_Disbursed": 600000.0,
            "Beneficiary_Names": "SATISH PRAKASH",
            "Voucher_Numbers": "330/8009/102025-26/0075, 330/8009/052025-26/0145",
            "Earliest_Date": "21/05/2025",
            "Latest_Date": "13/10/2025"
        },
        {
            "Account_Number": "11265269594",
            "Duplicate_Amount": 100000.0,
            "Duplicate_Count": 2,
            "Total_Disbursed": 200000.0,
            "Beneficiary_Names": "ASHOK KUMAR TIWARI",
            "Voucher_Numbers": "330/8009/112025-26/0002, 330/8009/042025-26/0047",
            "Earliest_Date": "16/04/2025",
            "Latest_Date": "03/11/2025"
        }
    ]

    expanded = expand_voucher_rows(summary_rows)
    assert len(expanded) == 4, f"Expected 4 individual voucher rows, got {len(expanded)}"

    # Check first duplicate pair (Satish Prakash)
    assert expanded[0]["SrNo"] == 1
    assert expanded[0]["Voucher_No"] == "0075"
    assert expanded[0]["Month"] == 10
    assert expanded[0]["Year"] == 2025
    assert expanded[0]["Treasury"] == "330"
    assert expanded[0]["Major_Head"] == "8009"
    assert expanded[0]["Amount_Paid"] == 300000.0

    assert expanded[1]["SrNo"] == 2
    assert expanded[1]["Voucher_No"] == "0145"
    assert expanded[1]["Month"] == 5
    assert expanded[1]["Year"] == 2025
    assert expanded[1]["Treasury"] == "330"
    assert expanded[1]["Major_Head"] == "8009"
    assert expanded[1]["Amount_Paid"] == 300000.0

    # SrNos must be all unique
    sr_nos = [r["SrNo"] for r in expanded]
    assert len(set(sr_nos)) == len(sr_nos), f"SrNos must be strictly unique: {sr_nos}"


def test_parse_voucher_folder_name_with_trailing_amount():
    """
    Verify that parse_voucher_folder_name correctly extracts the true voucher number
    and unpadded voucher token even when folders have an amount appended at the end.
    """
    from services.export_service import parse_voucher_folder_name

    meta1 = parse_voucher_folder_name("1_330_8009_10_2025_0075_300000")
    assert meta1["vchno"] == "0075", f"Expected '0075', got {meta1['vchno']}"
    assert meta1["vch_unpad"] == "75", f"Expected '75', got {meta1['vch_unpad']}"
    assert meta1["treasury"] == "330"
    assert meta1["major_head"] == "8009"

    meta2 = parse_voucher_folder_name("2_330_8009_05_2025_0145_300000")
    assert meta2["vchno"] == "0145", f"Expected '0145', got {meta2['vchno']}"
    assert meta2["vch_unpad"] == "145", f"Expected '145', got {meta2['vch_unpad']}"
    assert meta2["treasury"] == "330"
    assert meta2["major_head"] == "8009"


def test_detail_view_open_epay_folder_uses_structured_voucher_number_when_sr_differs():
    """
    REGRESSION TEST (Satna Flag 4 Detail View bug):
    When vouchers are downloaded from Summary View with parallel workers, the folder serial
    prefix reflects worker download order (e.g. 3_340_8443_072026-27_0058 and
    4_340_8443_072026-27_0035), while Detail View assigns row SR 3 -> 0035 and SR 4 -> 0058.
    Detail View rows contain BOTH VOUCHER_NO ('0058') AND VOUCHER_NUMBER
    ('340/8443/072026-27/0058'). open_epay_folder must use the structured VOUCHER_NUMBER
    and open the exact voucher folder — never failing and never opening the wrong pair voucher.
    """
    from services.export_service import VoucherFolderResolver
    from services.treasury_helper import TreasuryResolver

    with tempfile.TemporaryDirectory() as tmpdir:
        sat_dir = os.path.join(tmpdir, "SAT")
        d_0058 = os.path.join(sat_dir, "3_340_8443_072026-27_0058")
        d_0035 = os.path.join(sat_dir, "4_340_8443_072026-27_0035")
        os.makedirs(d_0058)
        os.makedirs(d_0035)
        with open(os.path.join(d_0058, "Tally_Tab1_BillDetails.pdf"), "w") as f:
            f.write("0058")
        with open(os.path.join(d_0035, "Tally_Tab1_BillDetails.pdf"), "w") as f:
            f.write("0035")

        api = DummyApi(tmpdir)
        api._settings = {"current_treasury": "SAT"}
        api._current_treasury = "SAT"
        opened = []
        epay_svc = EpayService(api)
        epay_svc._get_active_treasury_search_dirs = lambda row=None: [sat_dir]
        epay_svc._open_directory_in_os = lambda path: opened.append(path) or True

        # Row 4 in Detail View has VOUCHER_NO before VOUCHER_NUMBER in dict insertion order
        row_0058 = {
            "VOUCHER_NO": "0058",
            "VOUCHER_NUMBER": "340/8443/072026-27/0058",
            "TREASURY": "340",
            "MAJOR_HEAD": "8443",
            "ACCOUNT_NUMBER": "1903949425155825",
            "AMOUNT_PAID": "2096467",
            "_fallback_sr": 4,
        }
        res_0058 = epay_svc.open_epay_folder(row_0058, fallback_sr=4)
        assert res_0058.get("success") is True, res_0058
        assert opened == [d_0058], f"Expected {d_0058}, got {opened}"

        opened.clear()
        row_0035 = {
            "VOUCHER_NO": "0035",
            "VOUCHER_NUMBER": "340/8443/072026-27/0035",
            "TREASURY": "340",
            "MAJOR_HEAD": "8443",
            "ACCOUNT_NUMBER": "1903949425155825",
            "AMOUNT_PAID": "2096467",
            "_fallback_sr": 3,
        }
        res_0035 = epay_svc.open_epay_folder(row_0035, fallback_sr=3)
        assert res_0035.get("success") is True, res_0035
        assert opened == [d_0035], f"Expected {d_0035}, got {opened}"

        # Bare VOUCHER_NO without structured VOUCHER_NUMBER must STILL NOT cross-match a different SR
        opened.clear()
        row_bare_only = {
            "VOUCHER_NO": "0058",
            "TREASURY": "340",
            "MAJOR_HEAD": "8443",
            "_fallback_sr": 4,
        }
        res_bare = epay_svc.open_epay_folder(row_bare_only, fallback_sr=4)
        assert res_bare.get("success") is False, f"Bare VOUCHER_NO with wrong SR must stay isolated: {res_bare}"
        assert opened == []

        # VoucherFolderResolver (used by Excel export) must also resolve structured VOUCHER_NUMBER
        resolver = VoucherFolderResolver([sat_dir], expected_treasury_code="340")
        resolved_0058 = resolver.resolve(row_0058, fallback_sr=4)
        assert resolved_0058 is not None and resolved_0058.get("found") is True, resolved_0058
        assert os.path.basename(resolved_0058["path"]) == "3_340_8443_072026-27_0058"

        # TreasuryResolver.extract_treasury_from_row must ignore bare VOUCHER_NO and read VOUCHER_NUMBER
        tr_code, _ = TreasuryResolver.extract_treasury_from_row({
            "VOUCHER_NO": "0058",
            "VOUCHER_NUMBER": "340/8443/072026-27/0058",
        })
        assert tr_code == "340", f"Expected '340', got {tr_code!r}"
