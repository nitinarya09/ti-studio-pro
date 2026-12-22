# -*- coding: utf-8 -*-
import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PySide6.QtWidgets import QApplication
import merge_logic
import flag_8

app = QApplication.instance() or QApplication(sys.argv)

class TestFlag8UI(unittest.TestCase):

    def setUp(self):
        # Acc 1001: 1 High Value TA bill (35,000) -> Anomaly: High Value (> ₹20,000)
        # Acc 1002: 7 Normal TA bills (5,000 each = 35,000) -> Anomaly: High Frequency (> 6 Bills)
        # Acc 1003: 7 TA bills, one of which is 25,000 -> Anomaly: High Value & Frequency
        # Acc 1004: Clean (2 TA bills of 5,000 each = 10,000) -> Not flagged
        data = [
            {'Account_Number': '1001', 'Party_Name': 'High Val Emp', 'Amount_Paid': 35000, 'Bill_Type': 'TA Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1004', 'Party_Name': 'Clean Emp', 'Amount_Paid': 5000, 'Bill_Type': 'TA Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1004', 'Party_Name': 'Clean Emp', 'Amount_Paid': 5000, 'Bill_Type': 'TA Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/05/2024'},
        ]
        for i in range(7):
            data.append({
                'Account_Number': '1002', 'Party_Name': 'Freq Emp', 'Amount_Paid': 5000,
                'Bill_Type': 'TA Bill', 'Voucher_Number': f'VF{i+1}', 'Date_Of_Payment': f'0{i+1}/04/2024'
            })
        for i in range(6):
            data.append({
                'Account_Number': '1003', 'Party_Name': 'Both Emp', 'Amount_Paid': 5000,
                'Bill_Type': 'TA Bill', 'Voucher_Number': f'VB{i+1}', 'Date_Of_Payment': f'0{i+1}/04/2024'
            })
        data.append({
            'Account_Number': '1003', 'Party_Name': 'Both Emp', 'Amount_Paid': 25000,
            'Bill_Type': 'TA Bill', 'Voucher_Number': 'VB7', 'Date_Of_Payment': '15/04/2024'
        })

        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

    def test_flag8_analysis_and_ui(self):
        res = flag_8.run_analysis('dummy.db', 'dummy_tbl', ta_amount=20000.0, max_ta_bills=6)
        self.assertEqual(res['total_accounts'], 3)
        self.assertEqual(res['total_payments'], 15)  # 1 (Acc 1001) + 7 (Acc 1002) + 7 (Acc 1003) = 15

        s_df = res['flagged_df']
        # Acc 1004 should NOT be in summary
        self.assertNotIn('1004', s_df['Account Number'].values)

        # Check Anomaly Reasons
        r1001 = s_df[s_df['Account Number'] == '1001'].iloc[0]
        self.assertIn('High Value', r1001['Anomaly_Reason'])
        self.assertEqual(r1001['Total_TA_Bills'], 1)
        self.assertEqual(r1001['Total_TA_Disbursed'], 35000.0)
        self.assertEqual(r1001['TA_Share_Pct'], 100.0)

        r1002 = s_df[s_df['Account Number'] == '1002'].iloc[0]
        self.assertIn('High Frequency', r1002['Anomaly_Reason'])
        self.assertEqual(r1002['Total_TA_Bills'], 7)
        self.assertEqual(r1002['Total_TA_Disbursed'], 35000.0)
        self.assertEqual(r1002['TA_Share_Pct'], round(5000 / 35000 * 100.0, 2))

        r1003 = s_df[s_df['Account Number'] == '1003'].iloc[0]
        self.assertEqual(r1003['Anomaly_Reason'], 'High Value & Frequency')
        self.assertEqual(r1003['Total_TA_Bills'], 7)
        self.assertEqual(r1003['Total_TA_Disbursed'], 55000.0)

        # Baseline anchor: Row 1 of Acc 1003 must be the 25,000 bill
        acc1003_rows = s_df[s_df['Account Number'] == '1003']
        self.assertEqual(acc1003_rows.iloc[0]['Amount_Paid'], 25000.0)

        # Test Flag8UI widget
        ui = flag_8.Flag8UI('dummy.db', 'dummy_tbl')
        ui._show_result(res)

        # Check KPI cards
        self.assertEqual(ui._card_accounts.text(), "3")
        self.assertEqual(ui._card_payments.text(), "15")
        self.assertIn("1,25,000", ui._card_amount.text())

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
