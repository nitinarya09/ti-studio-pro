# -*- coding: utf-8 -*-
import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PySide6.QtWidgets import QApplication
import merge_logic
import flag_16

app = QApplication.instance() or QApplication(sys.argv)

class TestFlag16UI(unittest.TestCase):

    def setUp(self):
        # Acc 3001: 2 vouchers of 50,000 (Non-salary: Works) -> Flagged Repeated
        # Acc 3001: 3 vouchers of 20,000 (Non-salary: Contingent) -> Flagged Repeated (Multi-cluster for same account!)
        # Acc 3002: 2 vouchers of 75,000 (Non-salary: Works) across 2 DDOs -> Flagged Repeated
        # Acc 3003: 3 vouchers of 40,000 (Pay Bills) -> Excluded (Salary)
        # Acc 3004: 1 voucher of 90,000 -> Not flagged (Single voucher)
        data = [
            # Acc 3001 - Cluster 1 (50,000 x 2 = 1,00,000)
            {'Account_Number': '3001', 'Party_Name': 'Firm Alpha', 'Amount_Paid': 50000, 'Bill_Type': 'Works', 'Voucher_Number': 'V101', 'Date_Of_Payment': '01/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3001', 'Party_Name': 'Firm Alpha', 'Amount_Paid': 50000, 'Bill_Type': 'Works', 'Voucher_Number': 'V102', 'Date_Of_Payment': '10/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            # Acc 3001 - Cluster 2 (20,000 x 3 = 60,000)
            {'Account_Number': '3001', 'Party_Name': 'Firm Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Contingent', 'Voucher_Number': 'V103', 'Date_Of_Payment': '05/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3001', 'Party_Name': 'Firm Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Contingent', 'Voucher_Number': 'V104', 'Date_Of_Payment': '12/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3001', 'Party_Name': 'Firm Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Contingent', 'Voucher_Number': 'V105', 'Date_Of_Payment': '18/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            # Acc 3002 - 75,000 x 2 = 1,50,000
            {'Account_Number': '3002', 'Party_Name': 'Contractor Beta', 'Amount_Paid': 75000, 'Bill_Type': 'Works', 'Voucher_Number': 'V201', 'Date_Of_Payment': '02/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3002', 'Party_Name': 'Contractor Beta', 'Amount_Paid': 75000, 'Bill_Type': 'Works', 'Voucher_Number': 'V202', 'Date_Of_Payment': '15/04/2024', 'DDO_Code': 'DDO2', 'Treasury_Code': 'TRY1'},
            # Acc 3003 - Pay Bills (Salary) - Excluded
            {'Account_Number': '3003', 'Party_Name': 'Employee X', 'Amount_Paid': 40000, 'Bill_Type': 'Pay Bills', 'Voucher_Number': 'VP1', 'Date_Of_Payment': '01/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3003', 'Party_Name': 'Employee X', 'Amount_Paid': 40000, 'Bill_Type': 'Pay Bills', 'Voucher_Number': 'VP2', 'Date_Of_Payment': '01/05/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            {'Account_Number': '3003', 'Party_Name': 'Employee X', 'Amount_Paid': 40000, 'Bill_Type': 'Pay Bills', 'Voucher_Number': 'VP3', 'Date_Of_Payment': '01/06/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
            # Acc 3004 - Single payment
            {'Account_Number': '3004', 'Party_Name': 'Vendor Gamma', 'Amount_Paid': 90000, 'Bill_Type': 'Works', 'Voucher_Number': 'V401', 'Date_Of_Payment': '01/04/2024', 'DDO_Code': 'DDO1', 'Treasury_Code': 'TRY1'},
        ]
        self.df = pd.DataFrame(data)

    def test_flag16_analysis_and_ui(self):
        res = flag_16.run_analysis(self.df)
        self.assertEqual(res['unique_accounts'], 2)
        self.assertEqual(res['total_cases'], 3)       # Acc 3001 (2 clusters) + Acc 3002 (1 cluster)
        self.assertEqual(res['total_payments'], 7)    # 5 from 3001 + 2 from 3002

        # Verify Salary exclusion
        s_df = res['flagged_df']
        self.assertNotIn('3003', s_df['Account Number'].values)
        self.assertNotIn('3004', s_df['Account Number'].values)

        # Baseline anchor: Acc 3001's 50,000 cluster (1,00,000 total) appears before 20,000 cluster (60,000 total)
        acc3001_rows = s_df[s_df['Account Number'] == '3001']
        self.assertEqual(len(acc3001_rows), 2)
        self.assertEqual(acc3001_rows.iloc[0]['Amount'], 50000.0)
        self.assertEqual(acc3001_rows.iloc[1]['Amount'], 20000.0)

        # Verify Share Pct formatting (.2f%)
        self.assertEqual(acc3001_rows.iloc[0]['Cluster_Share_Pct'], "62.50%")
        self.assertEqual(acc3001_rows.iloc[1]['Cluster_Share_Pct'], "37.50%")

        # Test UI widget
        ui = flag_16.Flag16UI('dummy.db', 'dummy_tbl')
        ui._show_result(res)

        # Check KPI cards
        self.assertEqual(ui._card_accounts.text(), "2")
        self.assertEqual(ui._card_cases.text(), "3")
        self.assertEqual(ui._card_payments.text(), "7")
        self.assertIn("3,10,000", ui._card_amount.text())  # 1,60,000 + 1,50,000 = 3,10,000

        # Check visual group headers between accounts
        self.assertTrue(any(isinstance(x, dict) and x.get('type') == 'group_header' for x in ui.row_idx_map))

        # Test toggle view to raw detail
        ui._toggle_view()
        self.assertEqual(ui._current_view, "raw")
        self.assertEqual(ui._view_toggle_btn.text(), "🡠 Back")
        self.assertFalse(ui._bottom_widget.isHidden())

        # Test toggle back to summary
        ui._toggle_view()
        self.assertEqual(ui._current_view, "summary")
        self.assertEqual(ui._view_toggle_btn.text(), "Next 🡢")
        self.assertTrue(ui._bottom_widget.isHidden())

        # Test 1-click key synchronization
        # Uncheck row 0
        ui._on_check_changed(0, 0, False)
        key0 = s_df.iloc[0]['_key']
        raw_df = res['raw_flagged_df']
        matching_raw = raw_df[raw_df['_key'] == key0]
        self.assertTrue((matching_raw['_selected'] == False).all())

        # Check row 0 back
        ui._on_check_changed(0, 0, True)
        self.assertTrue((raw_df[raw_df['_key'] == key0]['_selected'] == True).all())

if __name__ == '__main__':
    unittest.main()
