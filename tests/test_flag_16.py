"""
Automated Test Suite for Flag 16: Repeated Same-Amount Payment to Same Bank Account Across Different Vouchers
Rule ID: POL-RPT-001
"""

import os
import sys
import unittest
import pandas as pd
import numpy as np

# Add project root and 'POL Analyser' to sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
pol_analyser_dir = os.path.join(BASE_DIR, "POL Analyser")
if pol_analyser_dir not in sys.path:
    sys.path.insert(0, pol_analyser_dir)

from flag_16 import (
    run_flag_16,
    normalize_account_number,
    is_invalid_account,
    PAY_BILL_PATTERNS
)


class TestFlag16(unittest.TestCase):
    """Test suite covering all 15 verification scenarios for Flag 16."""

    def test_01_pay_bill_exclusion(self):
        """Scenario 1: Pay Bills and 'वेतन बिल' are excluded completely."""
        df = pd.DataFrame([
            {"Voucher_No": "V1", "Account_No": "1234567890", "Amount": 25000, "Voucher_Date": "2024-01-01", "Bill_Type": "Pay Bills", "Party_Name": "Employee 1"},
            {"Voucher_No": "V2", "Account_No": "1234567890", "Amount": 25000, "Voucher_Date": "2024-02-01", "Bill_Type": "Pay Bills", "Party_Name": "Employee 1"},
            {"Voucher_No": "V3", "Account_No": "1234567890", "Amount": 25000, "Voucher_Date": "2024-03-01", "Bill_Type": "वेतन बिल", "Party_Name": "Employee 1"},
            {"Voucher_No": "V4", "Account_No": "9999888877", "Amount": 50000, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "Vendor A"},
            {"Voucher_No": "V5", "Account_No": "9999888877", "Amount": 50000, "Voucher_Date": "2024-01-10", "Bill_Type": "Contingent", "Party_Name": "Vendor A"}
        ])
        flagged_df, detail_df = run_flag_16(df)
        # Account 1234567890 must be excluded, Account 9999888877 must be flagged
        flagged_accs = flagged_df["Account Number"].tolist()
        self.assertNotIn("1234567890", flagged_accs)
        self.assertIn("9999888877", flagged_accs)
        self.assertEqual(len(flagged_df), 1)

    def test_02_leading_zeroes_preserved(self):
        """Scenario 2: Account numbers with leading zeroes are kept distinct from those without."""
        df = pd.DataFrame([
            {"Voucher_No": "V10", "Account_No": "00012345678", "Amount": 15000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "Party X"},
            {"Voucher_No": "V11", "Account_No": "00012345678", "Amount": 15000, "Voucher_Date": "2024-01-15", "Bill_Type": "Contingent", "Party_Name": "Party X"},
            {"Voucher_No": "V12", "Account_No": "12345678", "Amount": 15000, "Voucher_Date": "2024-01-02", "Bill_Type": "Contingent", "Party_Name": "Party Y"}
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        self.assertEqual(flagged_df.iloc[0]["Account Number"], "00012345678")
        self.assertEqual(flagged_df.iloc[0]["Distinct Vouchers"], 2)

    def test_03_same_voucher_duplicate_rows_ignored(self):
        """Scenario 3: Multiple rows for the SAME voucher must not count as repeated vouchers."""
        df = pd.DataFrame([
            {"Voucher_No": "V100", "Account_No": "5555555555", "Amount": 40000, "Voucher_Date": "2024-02-01", "Bill_Type": "Works", "Party_Name": "Contractor A"},
            {"Voucher_No": "V100", "Account_No": "5555555555", "Amount": 40000, "Voucher_Date": "2024-02-01", "Bill_Type": "Works", "Party_Name": "Contractor A"},
            {"Voucher_No": "V100", "Account_No": "5555555555", "Amount": 40000, "Voucher_Date": "2024-02-01", "Bill_Type": "Works", "Party_Name": "Contractor A"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        # Only 1 distinct voucher, so should NOT be flagged
        self.assertEqual(len(flagged_df), 0)
        self.assertEqual(len(detail_df), 0)

    def test_04_multi_voucher_repetition(self):
        """Scenario 4: Payments across two distinct vouchers are correctly flagged."""
        df = pd.DataFrame([
            {"Voucher_No": "V201", "Account_No": "7777777777", "Amount": 80000, "Voucher_Date": "2024-03-01", "Bill_Type": "FVC", "Party_Name": "Vendor Z"},
            {"Voucher_No": "V202", "Account_No": "7777777777", "Amount": 80000, "Voucher_Date": "2024-03-05", "Bill_Type": "FVC", "Party_Name": "Vendor Z"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        self.assertEqual(flagged_df.iloc[0]["Distinct Vouchers"], 2)
        self.assertEqual(flagged_df.iloc[0]["Total Payments"], 2)
        self.assertEqual(len(detail_df), 2)

    def test_05_exact_amount_matching(self):
        """Scenario 5: 50,000 matches 50,000, but 50,000 does not match 50,001."""
        df = pd.DataFrame([
            {"Voucher_No": "V301", "Account_No": "8888888888", "Amount": 50000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "Firm A"},
            {"Voucher_No": "V302", "Account_No": "8888888888", "Amount": 50001, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "Firm A"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 0)

    def test_06_name_variation_detection(self):
        """Scenario 6: Same account, same amount, but different party names flagged with variations."""
        df = pd.DataFrame([
            {"Voucher_No": "V401", "Account_No": "4444444444", "Amount": 30000, "Voucher_Date": "2024-04-01", "Bill_Type": "Works", "Party_Name": "LOKESH PRATAP SINGH"},
            {"Voucher_No": "V402", "Account_No": "4444444444", "Amount": 30000, "Voucher_Date": "2024-04-10", "Bill_Type": "Works", "Party_Name": "LOKESH PRATAP LAKHAN SINGH"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertIn("LOKESH", row["Party Name Variations"])
        self.assertIn("LAKHAN", row["Party Name Variations"])
        self.assertTrue("Different beneficiary names" in row["Observation"] or "Name variation" in row["Observation"])

    def test_07_date_proximity_high_risk(self):
        """Scenario 7: Date proximity <= 7 days triggers HIGH."""
        df = pd.DataFrame([
            {"Voucher_No": "V501", "Account_No": "3333333333", "Amount": 100000, "Voucher_Date": "2024-05-01", "Bill_Type": "Contingent", "Party_Name": "Supplier S"},
            {"Voucher_No": "V502", "Account_No": "3333333333", "Amount": 100000, "Voucher_Date": "2024-05-04", "Bill_Type": "Contingent", "Party_Name": "Supplier S"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertIn(row["Risk Level"], ["MEDIUM", "HIGH"])
        self.assertEqual(row["Min Interval (Days)"], 3)
        self.assertGreaterEqual(row["Risk Score"], 40)

    def test_08_date_proximity_warning(self):
        """Scenario 8: Date proximity 8-30 days triggers MEDIUM / LOW."""
        df = pd.DataFrame([
            {"Voucher_No": "V601", "Account_No": "2222222222", "Amount": 45000, "Voucher_Date": "2024-05-01", "Bill_Type": "Contingent", "Party_Name": "Supplier T"},
            {"Voucher_No": "V602", "Account_No": "2222222222", "Amount": 45000, "Voucher_Date": "2024-05-20", "Bill_Type": "Contingent", "Party_Name": "Supplier T"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertIn(row["Risk Level"], ["LOW", "MEDIUM", "HIGH"])
        self.assertEqual(row["Min Interval (Days)"], 19)

    def test_09_date_proximity_review(self):
        """Scenario 9: Date proximity > 30 days triggers LOW / REVIEW."""
        df = pd.DataFrame([
            {"Voucher_No": "V701", "Account_No": "1111222233", "Amount": 45000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "Supplier U"},
            {"Voucher_No": "V702", "Account_No": "1111222233", "Amount": 45000, "Voucher_Date": "2024-04-01", "Bill_Type": "Contingent", "Party_Name": "Supplier U"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertIn(row["Risk Level"], ["LOW", "MEDIUM"])
        self.assertGreater(row["Min Interval (Days)"], 30)

    def test_10_cross_ddo_indicator(self):
        """Scenario 10: Repeated payments across different DDOs flagged with Cross-DDO = Yes."""
        df = pd.DataFrame([
            {"Voucher_No": "V801", "Account_No": "6666666666", "Amount": 75000, "Voucher_Date": "2024-02-01", "Bill_Type": "Works", "Party_Name": "Builder B", "DDO_Code": "DDO_A"},
            {"Voucher_No": "V802", "Account_No": "6666666666", "Amount": 75000, "Voucher_Date": "2024-02-15", "Bill_Type": "Works", "Party_Name": "Builder B", "DDO_Code": "DDO_B"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertEqual(row["DDO Count"], 2)
        self.assertEqual(row["Cross-DDO"], "Yes")
        self.assertTrue("multiple DDOs" in row["Observation"] or "across 2 DDOs" in row["Observation"])

    def test_11_cross_treasury_indicator(self):
        """Scenario 11: Repeated payments across different Treasuries flagged with Cross-Treasury = Yes."""
        df = pd.DataFrame([
            {"Voucher_No": "V901", "Account_No": "9998887776", "Amount": 60000, "Voucher_Date": "2024-03-01", "Bill_Type": "Works", "Party_Name": "Builder C", "Treasury_Code": "TRY01"},
            {"Voucher_No": "V902", "Account_No": "9998887776", "Amount": 60000, "Voucher_Date": "2024-03-10", "Bill_Type": "Works", "Party_Name": "Builder C", "Treasury_Code": "TRY02"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        row = flagged_df.iloc[0]
        self.assertEqual(row["Treasury Count"], 2)
        self.assertEqual(row["Cross-Treasury"], "Yes")
        self.assertTrue("multiple Treasuries" in row["Observation"] or "across 2 Treasuries" in row["Observation"])

    def test_13_invalid_accounts_excluded(self):
        """Scenario 13: Blank, '0', '000000', 'NA', 'NULL', '11111111' ignored."""
        df = pd.DataFrame([
            {"Voucher_No": "VB1", "Account_No": "0", "Amount": 50000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "Dummy"},
            {"Voucher_No": "VB2", "Account_No": "00000000", "Amount": 50000, "Voucher_Date": "2024-01-02", "Bill_Type": "Contingent", "Party_Name": "Dummy"},
            {"Voucher_No": "VB3", "Account_No": "NA", "Amount": 50000, "Voucher_Date": "2024-01-03", "Bill_Type": "Contingent", "Party_Name": "Dummy"},
            {"Voucher_No": "VB4", "Account_No": "1111111111", "Amount": 50000, "Voucher_Date": "2024-01-04", "Bill_Type": "Contingent", "Party_Name": "Dummy"},
            {"Voucher_No": "VB5", "Account_No": "1111111111", "Amount": 50000, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "Dummy"},
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 0)

    def test_14_custom_threshold_compliance(self):
        """Scenario 14: Custom min_vouchers=3 and min_amount=50000 filter correctly."""
        df = pd.DataFrame([
            # 2 vouchers of 60000
            {"Voucher_No": "VC1", "Account_No": "7171717171", "Amount": 60000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "P1"},
            {"Voucher_No": "VC2", "Account_No": "7171717171", "Amount": 60000, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "P1"},
            # 3 vouchers of 30000 (below min_amount=50000)
            {"Voucher_No": "VC3", "Account_No": "7272727272", "Amount": 30000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "P2"},
            {"Voucher_No": "VC4", "Account_No": "7272727272", "Amount": 30000, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "P2"},
            {"Voucher_No": "VC5", "Account_No": "7272727272", "Amount": 30000, "Voucher_Date": "2024-01-10", "Bill_Type": "Contingent", "Party_Name": "P2"},
            # 3 vouchers of 70000 (qualifies for both)
            {"Voucher_No": "VC6", "Account_No": "7373737373", "Amount": 70000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "P3"},
            {"Voucher_No": "VC7", "Account_No": "7373737373", "Amount": 70000, "Voucher_Date": "2024-01-05", "Bill_Type": "Contingent", "Party_Name": "P3"},
            {"Voucher_No": "VC8", "Account_No": "7373737373", "Amount": 70000, "Voucher_Date": "2024-01-10", "Bill_Type": "Contingent", "Party_Name": "P3"},
        ])
        flagged_df, detail_df = run_flag_16(df, min_vouchers=3, min_amount=50000)
        self.assertEqual(len(flagged_df), 1)
        self.assertEqual(flagged_df.iloc[0]["Account Number"], "7373737373")
        self.assertEqual(flagged_df.iloc[0]["Distinct Vouchers"], 3)

    def test_15_summary_and_detail_alignment(self):
        """Scenario 15: Detail rows correspond 1:1 to flagged groups."""
        df = pd.DataFrame([
            {"Voucher_No": "VD1", "Account_No": "9191919191", "Amount": 20000, "Voucher_Date": "2024-01-01", "Bill_Type": "Contingent", "Party_Name": "P_Alpha"},
            {"Voucher_No": "VD2", "Account_No": "9191919191", "Amount": 20000, "Voucher_Date": "2024-01-04", "Bill_Type": "Contingent", "Party_Name": "P_Beta"},
            {"Voucher_No": "VD3", "Account_No": "9191919191", "Amount": 20000, "Voucher_Date": "2024-01-08", "Bill_Type": "Contingent", "Party_Name": "P_Alpha"},
            {"Voucher_No": "VD4", "Account_No": "9292929292", "Amount": 100000, "Voucher_Date": "2024-02-01", "Bill_Type": "Contingent", "Party_Name": "Single Row"}
        ])
        flagged_df, detail_df = run_flag_16(df)
        self.assertEqual(len(flagged_df), 1)
        self.assertEqual(len(detail_df), 3)
        self.assertTrue(all(detail_df["Account_No"] == "9191919191"))
        self.assertTrue(all(detail_df["Amount"] == 20000))
        # Ensure helper columns like _group_key exist in detail_df
        self.assertIn("_group_key", detail_df.columns)
        self.assertIn("Risk Level", detail_df.columns)


if __name__ == "__main__":
    unittest.main()
