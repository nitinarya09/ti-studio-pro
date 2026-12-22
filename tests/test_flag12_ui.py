# -*- coding: utf-8 -*-
import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PySide6.QtWidgets import QApplication
import merge_logic
import flag_12

app = QApplication.instance() or QApplication(sys.argv)

class TestFlag12UI(unittest.TestCase):

    def setUp(self):
        # Acc 1001: 1 payment of 250,000 + 2 of 50,000 -> Max 250k (>200k) -> Anomaly: High Value Single (> ₹2,00,000)
        # Acc 1002: 4 payments of 350,000 -> Anomaly: Suspicious Multi High (≥ ₹3,00,000 x 4)
        # Acc 1003: Clean (2 payments of 80,000 = 160,000) -> Not flagged
        data = [
            {'Account_Number': '1001', 'Party_Name': 'High Single Emp', 'Amount_Paid': 250000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'High Single Emp', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'High Single Emp', 'Amount_Paid': 50000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},

            {'Account_Number': '1002', 'Party_Name': 'Suspicious Emp', 'Amount_Paid': 350000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Suspicious Emp', 'Amount_Paid': 350000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V5', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Suspicious Emp', 'Amount_Paid': 350000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V6', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Suspicious Emp', 'Amount_Paid': 350000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V7', 'Date_Of_Payment': '01/07/2024'},

            {'Account_Number': '1003', 'Party_Name': 'Normal Emp', 'Amount_Paid': 80000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V8', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1003', 'Party_Name': 'Normal Emp', 'Amount_Paid': 80000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V9', 'Date_Of_Payment': '01/05/2024'},
        ]

        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

    def test_flag12_analysis_and_ui(self):
        res = flag_12.run_analysis_flag12('dummy.db', 'dummy_tbl', high_amount=200000.0, suspicious_amount=300000.0, suspicious_count=4)
        self.assertEqual(res['total_accounts'], 2)
        self.assertEqual(res['total_payments'], 7)  # 3 (Acc 1001) + 4 (Acc 1002) = 7

        s_df = res['flagged_df']
        # Acc 1003 should NOT be in summary
        self.assertNotIn('1003', s_df['Account Number'].values)

        # Check Anomaly Reasons
        r1001 = s_df[s_df['Account Number'] == '1001'].iloc[0]
        self.assertIn('High Value Single', r1001['Anomaly_Reason'])
        self.assertEqual(r1001['High_Value_Bills_Count'], 1)
        self.assertEqual(r1001['Total_Salary_Bills'], 3)
        self.assertEqual(r1001['Total_Account_Disbursed'], 350000.0)
        self.assertEqual(r1001['Salary_Share_Pct'], round(250000 / 350000 * 100.0, 2))

        r1002 = s_df[s_df['Account Number'] == '1002'].iloc[0]
        self.assertIn('Suspicious Multi High', r1002['Anomaly_Reason'])
        self.assertEqual(r1002['High_Value_Bills_Count'], 4)
        self.assertEqual(r1002['Total_Salary_Bills'], 4)
        self.assertEqual(r1002['Total_Account_Disbursed'], 1400000.0)

        # Baseline anchor: Row 1 of Acc 1001 must be the 250,000 bill
        acc1001_rows = s_df[s_df['Account Number'] == '1001']
        self.assertEqual(acc1001_rows.iloc[0]['Amount_Paid'], 250000.0)

        # Test Flag12UI widget
        ui = flag_12.Flag12UI('dummy.db', 'dummy_tbl')
        ui._show_result(res)

        # Check KPI cards
        self.assertEqual(ui._card_accounts.text(), "2")
        self.assertEqual(ui._card_payments.text(), "7")
        self.assertIn("17,50,000", ui._card_amount.text())

        # Check Summary Model has group headers
        model = ui._tree.model()
        self.assertIsNotNone(model)
        self.assertTrue(any(isinstance(x, dict) and x.get('type') == 'group_header' for x in ui.row_idx_map))

        # Test toggle view to detail
        ui._toggle_view()
        self.assertEqual(ui._current_view, "raw")
        self.assertEqual(ui._view_toggle_btn.text(), "🡠 Back")
        self.assertFalse(ui._bottom_widget.isHidden())

        # Test toggle view back to summary
        ui._toggle_view()
        self.assertEqual(ui._current_view, "summary")
        self.assertEqual(ui._view_toggle_btn.text(), "Next 🡢")
        self.assertTrue(ui._bottom_widget.isHidden())

        # Test 1-click synchronization
        # Uncheck row 0
        ui._on_check_changed(0, 0, False)
        key0 = res['flagged_df'].iloc[0]['_key']
        raw_rows_matching = res['raw_flagged_df'][res['raw_flagged_df']['_key'] == key0]
        self.assertTrue((raw_rows_matching['_selected'] == False).all())

        # Check row 0 back
        ui._on_check_changed(0, 0, True)
        self.assertTrue((res['raw_flagged_df'][res['raw_flagged_df']['_key'] == key0]['_selected'] == True).all())

if __name__ == '__main__':
    unittest.main()
