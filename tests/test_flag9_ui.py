# -*- coding: utf-8 -*-
import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PySide6.QtWidgets import QApplication
import merge_logic
import flag_9

app = QApplication.instance() or QApplication(sys.argv)

class TestFlag9UI(unittest.TestCase):

    def setUp(self):
        # Acc 2001: 1 High Value Medical bill (1,20,000) -> Anomaly: High Value (> ₹1,00,000)
        # Acc 2002: 7 Normal Medical bills (10,000 each = 70,000) -> Anomaly: High Frequency (> 6 Bills)
        # Acc 2003: 7 Medical bills, one of which is 1,10,000 -> Anomaly: High Value & Frequency
        # Acc 2004: Clean (2 Medical bills of 10,000 each = 20,000) -> Not flagged
        # Acc 2005: 2 Non-medical bills (Works/Contingent) of 2,00,000 -> Not flagged
        data = [
            {'Account_Number': '2001', 'Party_Name': 'High Med Emp', 'Amount_Paid': 120000, 'Bill_Type': 'Medical Bills', 'Voucher_Number': 'VM1', 'Date_Of_Payment': '01/04/2024', 'Year': '2024'},
            {'Account_Number': '2004', 'Party_Name': 'Clean Med Emp', 'Amount_Paid': 10000, 'Bill_Type': 'Medical Bills', 'Voucher_Number': 'VM2', 'Date_Of_Payment': '01/04/2024', 'Year': '2024'},
            {'Account_Number': '2004', 'Party_Name': 'Clean Med Emp', 'Amount_Paid': 10000, 'Bill_Type': 'Medical Bills', 'Voucher_Number': 'VM3', 'Date_Of_Payment': '01/05/2024', 'Year': '2024'},
            {'Account_Number': '2005', 'Party_Name': 'Works Vendor', 'Amount_Paid': 200000, 'Bill_Type': 'Works', 'Voucher_Number': 'VW1', 'Date_Of_Payment': '01/05/2024', 'Year': '2024'},
        ]
        for i in range(7):
            data.append({
                'Account_Number': '2002', 'Party_Name': 'Freq Med Emp', 'Amount_Paid': 10000,
                'Bill_Type': 'Medical Bills', 'Voucher_Number': f'VMF{i+1}', 'Date_Of_Payment': f'0{i+1}/04/2024', 'Year': '2024'
            })
        for i in range(6):
            data.append({
                'Account_Number': '2003', 'Party_Name': 'Both Med Emp', 'Amount_Paid': 10000,
                'Bill_Type': 'Medical Bills', 'Voucher_Number': f'VMB{i+1}', 'Date_Of_Payment': f'0{i+1}/04/2024', 'Year': '2024'
            })
        data.append({
            'Account_Number': '2003', 'Party_Name': 'Both Med Emp', 'Amount_Paid': 110000,
            'Bill_Type': 'Medical Bills', 'Voucher_Number': 'VMB7', 'Date_Of_Payment': '15/04/2024', 'Year': '2024'
        })

        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

    def test_flag9_analysis_and_ui(self):
        res = flag_9.run_analysis('dummy.db', 'dummy_tbl', yearly_sum=100000.0, max_med_bills=6)
        self.assertEqual(res['total_accounts'], 3)
        self.assertEqual(res['total_payments'], 15)  # 1 (Acc 2001) + 7 (Acc 2002) + 7 (Acc 2003) = 15

        s_df = res['flagged_df']
        # Acc 2004 and 2005 should NOT be in summary
        self.assertNotIn('2004', s_df['Account Number'].values)
        self.assertNotIn('2005', s_df['Account Number'].values)

        # Check Anomaly Reasons
        r2001 = s_df[s_df['Account Number'] == '2001'].iloc[0]
        self.assertIn('High Value', r2001['Anomaly_Reason'])
        self.assertEqual(r2001['Total_Medical_Bills'], 1)
        self.assertEqual(r2001['Total_Medical_Disbursed'], 120000.0)
        self.assertEqual(r2001['Medical_Share_Pct'], 100.0)

        r2002 = s_df[s_df['Account Number'] == '2002'].iloc[0]
        self.assertIn('High Frequency', r2002['Anomaly_Reason'])
        self.assertEqual(r2002['Total_Medical_Bills'], 7)
        self.assertEqual(r2002['Total_Medical_Disbursed'], 70000.0)
        self.assertEqual(r2002['Medical_Share_Pct'], round(10000 / 70000 * 100.0, 2))

        r2003 = s_df[s_df['Account Number'] == '2003'].iloc[0]
        self.assertEqual(r2003['Anomaly_Reason'], 'High Value & Frequency')
        self.assertEqual(r2003['Total_Medical_Bills'], 7)
        self.assertEqual(r2003['Total_Medical_Disbursed'], 170000.0)

        # Baseline anchor: Row 1 of Acc 2003 must be the 110,000 bill
        acc2003_rows = s_df[s_df['Account Number'] == '2003']
        self.assertEqual(acc2003_rows.iloc[0]['Amount_Paid'], 110000.0)

        # Test Flag9UI widget
        ui = flag_9.Flag9UI('dummy.db', 'dummy_tbl')
        ui._show_result(res)

        # Check KPI cards
        self.assertEqual(ui._card_accounts.text(), "3")
        self.assertEqual(ui._card_payments.text(), "15")
        self.assertIn("3,60,000", ui._card_amount.text())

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
