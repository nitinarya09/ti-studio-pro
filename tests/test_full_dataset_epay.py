import unittest
from unittest.mock import MagicMock
import pandas as pd
import numpy as np
import os
import sqlite3
import tempfile
import shutil

from services.audit_service import AuditService
from services.epay_service import EpayService


class TestFullDatasetAndEpay(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_payments.db")
        
        # Mock api and services
        self.mock_api = MagicMock()
        self.mock_api._push_call = MagicMock()
        self.mock_api._current_results = {}
        
        self.audit_service = AuditService(self.mock_api)
        self.epay_service = EpayService(self.mock_api)
        self.mock_api.audit_service = self.audit_service
        self.mock_api.epay = self.epay_service

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_get_flag_more_rows_summary_streaming(self):
        """Verify get_flag_more_rows can stream consecutive chunks from memory."""
        # Create a mock 15,000 row summary DataFrame
        df_summary = pd.DataFrame({
            "Account Number": [f"ACC_{i:06d}" for i in range(15000)],
            "Amount": [5000.0] * 15000,
            "Repeat Count": [4] * 15000
        })
        self.audit_service._current_results[16] = {
            "flag_num": 16,
            "flagged_df": df_summary,
            "total_cases": 15000
        }

        # Fetch chunk 1 (0 to 2500)
        res1 = self.audit_service.get_flag_more_rows(16, view_type="flagged", offset=0, limit=2500)
        self.assertEqual(len(res1["rows"]), 2500)
        self.assertEqual(res1["total_rows"], 15000)
        self.assertEqual(res1["rows"][0]["Account Number"], "ACC_000000")

        # Fetch chunk 2 (2500 to 7500)
        res2 = self.audit_service.get_flag_more_rows(16, view_type="flagged", offset=2500, limit=5000)
        self.assertEqual(len(res2["rows"]), 5000)
        self.assertEqual(res2["rows"][0]["Account Number"], "ACC_002500")
        self.assertEqual(res2["rows"][-1]["Account Number"], "ACC_007499")

        # Fetch chunk 3 (10000 to 15000)
        res3 = self.audit_service.get_flag_more_rows(16, view_type="flagged", offset=10000, limit=5000)
        self.assertEqual(len(res3["rows"]), 5000)
        self.assertEqual(res3["rows"][-1]["Account Number"], "ACC_014999")

    def test_get_flag_more_rows_detail_delegation(self):
        """Verify get_flag_more_rows delegates to get_flag_detail_rows for detail view."""
        df_detail = pd.DataFrame({
            "Account Number": [f"ACC_{i // 3:06d}" for i in range(9000)],
            "Voucher Number": [f"VCH_{i:06d}" for i in range(9000)],
            "Amount Paid": [5000.0] * 9000
        })
        self.audit_service._current_results[16] = {
            "flag_num": 16,
            "detail_df": df_detail,
            "detail_rows": 9000
        }

        res = self.audit_service.get_flag_more_rows(16, view_type="detail", offset=5000, limit=4000)
        self.assertEqual(len(res["rows"]), 4000)
        self.assertEqual(res["total_rows"], 9000)
        self.assertEqual(res["rows"][0]["Voucher Number"], "VCH_005000")

    def test_start_epay_download_all_flagged(self):
        """Verify start_epay_download retrieves all detail vouchers when all_flagged is specified."""
        df_detail = pd.DataFrame({
            "Account Number": [f"ACC_{i:04d}" for i in range(10000)],
            "Voucher Number": [f"VCH_{i:04d}" for i in range(10000)],
            "Date of Payment": ["01/01/2025"] * 10000,
            "IFSC Code": ["SBIN0001234"] * 10000,
            "Amount Paid": [25000.0] * 5000 + [60000.0] * 5000
        })
        self.mock_api._current_results[16] = {
            "flag_num": 16,
            "detail_df": df_detail
        }

        # Mock run_epay_automation
        import epayment_downloader
        orig_run = epayment_downloader.run_epay_automation
        captured_df = []
        def mock_run(app, df, flag_name, **kwargs):
            captured_df.append(df)
        epayment_downloader.run_epay_automation = mock_run

        try:
            res = self.epay_service.start_epay_download(16, {"all_flagged": True}, min_amount=50000, max_workers=2)
            self.assertEqual(res.get("status"), "started")
            self.assertTrue(len(captured_df) > 0)
            # Should have filtered to 5,000 rows with amount >= 50,000
            self.assertEqual(len(captured_df[0]), 5000)
        finally:
            epayment_downloader.run_epay_automation = orig_run

    def test_start_epay_analysis_thread_full_dataset(self):
        """Verify start_epay_analysis_thread does not filter DataFrame when checked_rows is None."""
        df_detail = pd.DataFrame({
            "Account Number": [f"ACC_{i:04d}" for i in range(8000)],
            "Voucher Number": [f"VCH_{i:04d}" for i in range(8000)],
            "Amount Paid": [5000.0] * 8000,
            "Date of Payment": ["01/01/2025"] * 8000,
            "IFSC Code": ["SBIN0001234"] * 8000
        })
        self.mock_api._current_results[16] = {
            "flag_num": 16,
            "detail_df": df_detail
        }

        # Mock worker
        orig_worker = self.epay_service._epay_analysis_worker
        captured_worker_df = []
        def mock_worker(flag_num, df):
            captured_worker_df.append(df)
        self.epay_service._epay_analysis_worker = mock_worker

        try:
            res = self.epay_service.start_epay_analysis_thread(16, checked_rows=None)
            self.assertEqual(res.get("status"), "started")
            self.assertTrue(len(captured_worker_df) > 0)
            # Full 8,000 rows retained without truncation
            self.assertEqual(len(captured_worker_df[0]), 8000)
        finally:
            self.epay_service._epay_analysis_worker = orig_worker


if __name__ == "__main__":
    unittest.main()
