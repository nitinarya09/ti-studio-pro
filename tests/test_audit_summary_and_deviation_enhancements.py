# -*- coding: utf-8 -*-
"""
Test Suite: Audit Summary & Universal Deviation Enhancements
Validates enhancements across Flag 10, Flag 2, Flag 14, Flag 5 (Bill Type Base),
Indic Name Normalizer 2-decimal precision, and frontend formatting.
"""

import sys
import os
import unittest
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import indic_name_normalizer
import merge_logic
import flag_10
import flag_2
import flag_14
import flag_5


class TestAuditSummaryAndDeviationEnhancements(unittest.TestCase):

    def test_01_indic_name_normalizer_2_decimals(self):
        """Verify semantic deviation calculation is rounded strictly to 2 decimals."""
        dev1 = indic_name_normalizer.calculate_name_deviation("Nitin Kumar Arya", "NK Arya")
        self.assertEqual(dev1, 0.0)

        dev2 = indic_name_normalizer.calculate_name_deviation("Pawan Sharma", "Nitin Kumar Arya")
        self.assertEqual(dev2, 100.0)

        # Partial token overlap returns clean float with <= 2 decimals
        dev3 = indic_name_normalizer.calculate_name_deviation("Pawan Kumar Arya", "Nitin Kumar Arya")
        self.assertGreaterEqual(dev3, 50.0)
        self.assertLessEqual(dev3, 85.0)
        # Ensure at most 2 decimal places
        str_val = f"{dev3:.4f}"
        self.assertEqual(dev3, round(dev3, 2))

    def test_02_flag_10_paybills_diff_name(self):
        """Verify Flag 10 intelligent clustering and rich summary columns."""
        data = [
            # Acc 1001: 5 Nitin Kumar Arya, 1 NK Arya, 2 Pawan Sharma (Total 8 salary payments)
            {'Account_Number': '1001', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/07/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 52000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V5', 'Date_Of_Payment': '01/08/2024'},
            {'Account_Number': '1001', 'Party_Name': 'NK Arya', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V6', 'Date_Of_Payment': '01/09/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Pawan Sharma', 'Amount_Paid': 45000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V7', 'Date_Of_Payment': '01/10/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Pawan Sharma', 'Amount_Paid': 45000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V8', 'Date_Of_Payment': '01/11/2024'},

            # Acc 1002: Clerical variations only (Nitin Arya, Nitin Kumar Arya, Sh Nitin Arya, नितिन आर्य)
            {'Account_Number': '1002', 'Party_Name': 'Nitin Arya', 'Amount_Paid': 30000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V9', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Nitin Kumar Arya', 'Amount_Paid': 30000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V10', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Sh Nitin Arya', 'Amount_Paid': 30000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V11', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1002', 'Party_Name': 'नितिन आर्य', 'Amount_Paid': 30000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V12', 'Date_Of_Payment': '01/07/2024'},
        ]
        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

        res = flag_10.run_analysis('dummy.db', 'dummy_tbl')
        s_df = res['flagged_df']
        d_df = res['detail_df']

        self.assertEqual(res['unique_accounts'], 1)
        self.assertNotIn('1002', s_df['Account_Number'].values)

        # Expected columns in summary
        required_cols = ['Account_Number', 'Party_Name', 'Deviation', 'Tx_Count', 'Amount_Paid', 'Name_Total_Amount', 'Beneficiary_Cluster', 'Distinct_Beneficiaries_Count', 'Total_Account_Disbursed']
        for col in required_cols:
            self.assertIn(col, s_df.columns)

        # Row 1 is Primary Baseline Anchor (Nitin Kumar Arya, 0.00% deviation)
        self.assertEqual(s_df.iloc[0]['Party_Name'], 'Nitin Kumar Arya')
        self.assertIn('0.00%', str(s_df.iloc[0]['Deviation']))
        self.assertEqual(s_df.iloc[0]['Tx_Count'], 5)
        self.assertEqual(s_df.iloc[0]['Name_Total_Amount'], 252000.0)
        self.assertIn('Primary Beneficiary', s_df.iloc[0]['Beneficiary_Cluster'])

        # Conflicting Beneficiary has 100.00% deviation (Pawan Sharma)
        conflict_row = s_df[s_df['Party_Name'] == 'Pawan Sharma'].iloc[0]
        self.assertIn('100.00%', str(conflict_row['Deviation']))
        self.assertEqual(conflict_row['Tx_Count'], 2)
        self.assertEqual(conflict_row['Name_Total_Amount'], 90000.0)
        self.assertIn('Doubtful Conflict', conflict_row['Beneficiary_Cluster'])

    def test_03_flag_2_single_acc_multi_party_codes(self):
        """Verify Flag 2 calculates volume share and code metrics."""
        data = [
            # Acc 1001: P1 (4 tx, 40000), P2 (1 tx, 10000). Total 50000.
            {'Account_Number': '1001', 'Party_Name': 'Alpha Ent', 'Party_Code': 'P1', 'Amount_Paid': 10000, 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Alpha Ent', 'Party_Code': 'P1', 'Amount_Paid': 10000, 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Alpha Ent', 'Party_Code': 'P1', 'Amount_Paid': 10000, 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Alpha Ent', 'Party_Code': 'P1', 'Amount_Paid': 10000, 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/07/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Beta Corp', 'Party_Code': 'P2', 'Amount_Paid': 10000, 'Voucher_Number': 'V5', 'Date_Of_Payment': '01/08/2024'},
            # Acc 1002: Single code (clean)
            {'Account_Number': '1002', 'Party_Name': 'Gamma Ltd', 'Party_Code': 'P3', 'Amount_Paid': 5000, 'Voucher_Number': 'V6', 'Date_Of_Payment': '01/04/2024'},
        ]
        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

        res = flag_2.run_analysis_flag2('dummy.db', 'dummy_tbl')
        s_df = res['flagged_df']

        self.assertEqual(res['unique_accounts'], 1)
        self.assertNotIn('1002', s_df['Account_Number'].values)

        required_cols = ['Account_Number', 'Party_Code', 'Deviation', 'Beneficiary_Cluster', 'Party_Share_Pct', 'Tx_Count', 'Code_Total_Amount', 'Distinct_Codes_Count', 'Distinct_Beneficiaries_Count', 'Total_Account_Disbursed']
        for col in required_cols:
            self.assertIn(col, s_df.columns)

        p1_row = s_df[s_df['Party_Code'] == 'P1'].iloc[0]
        self.assertEqual(p1_row['Party_Share_Pct'], 80.0)
        self.assertEqual(p1_row['Tx_Count'], 4)
        self.assertEqual(p1_row['Code_Total_Amount'], 40000.0)
        self.assertEqual(p1_row['Deviation'], 0.0)
        self.assertIn('Primary Beneficiary', p1_row['Beneficiary_Cluster'])

        p2_row = s_df[s_df['Party_Code'] == 'P2'].iloc[0]
        self.assertEqual(p2_row['Party_Share_Pct'], 20.0)
        self.assertEqual(p2_row['Tx_Count'], 1)
        self.assertEqual(p2_row['Code_Total_Amount'], 10000.0)
        self.assertGreaterEqual(p2_row['Deviation'], 80.0)
        self.assertIn('Doubtful Conflict', p2_row['Beneficiary_Cluster'])

        # Verify intelligent suppression of clerical party code updates (same employee)
        data_clerical = [
            {'Account_Number': '2001', 'Party_Name': 'Nitin Kumar Arya', 'Party_Code': 'P10', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill'},
            {'Account_Number': '2001', 'Party_Name': 'NK Arya', 'Party_Code': 'P11', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill'},
        ]
        df_clerical = pd.DataFrame(data_clerical)
        merge_logic._DF_CACHE_RAW = df_clerical
        merge_logic._DF_CACHE_FILTERED = df_clerical
        res_clerical = flag_2.run_analysis_flag2('dummy.db', 'dummy_tbl')
        self.assertEqual(res_clerical['unique_accounts'], 0)
        self.assertTrue(res_clerical['flagged_df'].empty)

    def test_04_flag_14_paybill_multi_party_code(self):
        """Verify Flag 14 calculates pay bill specific multi-code metrics."""
        data = [
            {'Account_Number': '1001', 'Party_Name': 'Emp One', 'Party_Code': 'E1', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp One', 'Party_Code': 'E1', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp One', 'Party_Code': 'E1', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Two', 'Party_Code': 'E2', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/07/2024'},
        ]
        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

        res = flag_14.run_analysis_flag14('dummy.db', 'dummy_tbl')
        s_df = res['flagged_df']

        self.assertEqual(res['unique_accounts'], 1)
        required_cols = ['Account_Number', 'Party_Code', 'Party_Share_Pct', 'Tx_Count', 'Code_Total_Amount', 'Distinct_Codes_Count', 'Total_Account_Disbursed']
        for col in required_cols:
            self.assertIn(col, s_df.columns)

        self.assertEqual(s_df.iloc[0]['Party_Code'], 'E1')
        self.assertEqual(s_df.iloc[0]['Party_Share_Pct'], 75.0)
        self.assertEqual(s_df.iloc[0]['Tx_Count'], 3)
        self.assertEqual(s_df.iloc[1]['Party_Code'], 'E2')
        self.assertEqual(s_df.iloc[1]['Party_Share_Pct'], 25.0)
        self.assertEqual(s_df.iloc[1]['Tx_Count'], 1)

    def test_05_flag_5_bill_type_cross_checks(self):
        """Verify Flag 5 / Bill Type Base calculates diversion volume & share."""
        data = [
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/07/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V5', 'Date_Of_Payment': '01/08/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'FVC Bill', 'Voucher_Number': 'V6', 'Date_Of_Payment': '01/09/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'FVC Bill', 'Voucher_Number': 'V7', 'Date_Of_Payment': '01/10/2024'},
        ]
        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

        res = flag_5.run_analysis('dummy.db', 'dummy_tbl')
        s_df = res['flagged_df']

        self.assertEqual(res['unique_accounts'], 1)
        required_cols = ['Account_Number', 'Bill_Type', 'Bill_Type_Share_Pct', 'Tx_Count', 'Bill_Type_Total_Amount', 'Distinct_Bill_Types_Count', 'Total_Account_Disbursed']
        for col in required_cols:
            self.assertIn(col, s_df.columns)

        pay_row = s_df[s_df['Bill_Type'] == 'Pay Bill'].iloc[0]
        self.assertEqual(pay_row['Tx_Count'], 5)
        self.assertEqual(pay_row['Bill_Type_Total_Amount'], 100000.0)
        self.assertEqual(pay_row['Bill_Type_Share_Pct'], 71.43)

        fvc_row = s_df[s_df['Bill_Type'] == 'FVC Bill'].iloc[0]
        self.assertEqual(fvc_row['Tx_Count'], 2)
        self.assertEqual(fvc_row['Bill_Type_Total_Amount'], 40000.0)
        self.assertEqual(fvc_row['Bill_Type_Share_Pct'], 28.57)


if __name__ == '__main__':
    unittest.main()
