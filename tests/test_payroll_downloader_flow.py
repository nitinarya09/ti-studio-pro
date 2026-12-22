# -*- coding: utf-8 -*-
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure root is in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from web.voud.standalone_voucher_automation import get_locator_in_frames
from services.payroll_downloader_service import PayrollDownloaderService


class TestPayrollDownloaderFlow(unittest.TestCase):
    def test_get_locator_in_frames_robustness(self):
        # Mock a Playwright page with locator and frames
        mock_page = MagicMock()
        mock_loc_empty = MagicMock()
        mock_loc_empty.count.return_value = 0

        mock_loc_found = MagicMock()
        mock_loc_found.count.return_value = 1
        mock_loc_found.first = MagicMock()

        # If selector is "#tab2", return mock_loc_found; else empty
        def side_effect(sel):
            if sel == "#tab2":
                return mock_loc_found
            return mock_loc_empty

        mock_page.locator.side_effect = side_effect
        mock_page.frames = []

        # 1. Single selector that exists
        res1 = get_locator_in_frames(mock_page, "#tab2")
        self.assertIsNotNone(res1)

        # 2. Comma-separated selector where second one matches
        res2 = get_locator_in_frames(mock_page, "a:has-text('Paybill'), #tab2")
        self.assertEqual(res2, mock_loc_found.first)

        # 3. Non-existent selector falls back cleanly
        res3 = get_locator_in_frames(mock_page, "a:has-text('DoesNotExist')")
        self.assertIsNotNone(res3)

    def test_parse_voucher_excel_sample(self):
        import tempfile
        import pandas as pd

        service = PayrollDownloaderService()
        with tempfile.TemporaryDirectory() as td:
            sample_xlsx = os.path.join(td, "sample_vouchers.xlsx")
            pd.DataFrame([
                {"TRY": "AGR", "MH": "2225", "Voucher No": "2", "Bill Date": "15/05/2025", "DDO": "5100405001", "Amount": 50000.0},
                {"TRY": "050", "MH": "2055", "Voucher No": "17", "Bill Date": "20/05/2025", "DDO": "0500405006", "Amount": 65000.0},
            ]).to_excel(sample_xlsx, index=False)

            res = service.parse_voucher_excel(sample_xlsx)
            self.assertTrue(res.get("success"), f"Failed to parse: {res.get('error')}")
            vouchers = res.get("vouchers", [])
            self.assertEqual(len(vouchers), 2)
            v1 = vouchers[0]
            self.assertEqual(str(v1["voucher_no"]), "2")
            self.assertEqual(str(v1["treasury"]), "510")
            self.assertEqual(str(v1["mh"]), "2225")

    def test_service_initialization_and_stats(self):
        service = PayrollDownloaderService()
        self.assertEqual(service.stats["total"], 0)
        self.assertEqual(service.stats["success"], 0)
        self.assertEqual(service.stats["skipped"], 0)
        self.assertEqual(service.stats["failed"], 0)
        self.assertFalse(service._is_running)

    def test_resolve_treasury_code_acd_and_ddo(self):
        from web.voud.standalone_voucher_automation import resolve_treasury_code
        # 1. ACD without DDO maps to Bhopal 050
        self.assertEqual(resolve_treasury_code("ACD"), "050")
        # 2. ACD with Bhopal DDO maps to 050
        self.assertEqual(resolve_treasury_code("ACD", ddo="0500405006"), "050")
        # 3. ACD with Ujjain DDO maps to 430
        self.assertEqual(resolve_treasury_code("ACD", ddo="4300405001"), "430")
        # 4. Standard codes
        self.assertEqual(resolve_treasury_code("AGR"), "510")
        self.assertEqual(resolve_treasury_code("510"), "510")
        self.assertEqual(resolve_treasury_code("140"), "140")

    def test_parse_compay_try_acd(self):
        import tempfile
        import pandas as pd

        service = PayrollDownloaderService()
        with tempfile.TemporaryDirectory() as td:
            acd_csv = os.path.join(td, "compay_TRY_ACD.csv")
            pd.DataFrame([
                {"TRY": "ACD", "DDO": "0500405006", "MH": "2225", "Voucher No": "1", "Bill Date": "10/06/2025", "Amount": 42000.0},
            ]).to_csv(acd_csv, index=False)

            res = service.parse_voucher_excel(acd_csv)
            self.assertTrue(res.get("success"), f"Failed to parse compay_TRY_ACD.csv: {res.get('error')}")
            vouchers = res.get("vouchers", [])
            self.assertEqual(len(vouchers), 1)
            self.assertIn("050", res.get("treasuries", []))
            v0 = vouchers[0]
            self.assertEqual(str(v0["treasury"]), "050")
            self.assertEqual(str(v0["voucher_no"]), "1")


if __name__ == "__main__":
    unittest.main()
