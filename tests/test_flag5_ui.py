# -*- coding: utf-8 -*-
import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'POL Analyser')))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PySide6.QtWidgets import QApplication
import merge_logic
import flag_5

app = QApplication.instance() or QApplication(sys.argv)

class TestFlag5UI(unittest.TestCase):

    def setUp(self):
        data = [
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V1', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 20000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V2', 'Date_Of_Payment': '01/05/2024'},
            {'Account_Number': '1001', 'Party_Name': 'Emp Alpha', 'Amount_Paid': 25000, 'Bill_Type': 'FVC Bill', 'Voucher_Number': 'V3', 'Date_Of_Payment': '01/06/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Emp Beta', 'Amount_Paid': 30000, 'Bill_Type': 'Pay Bill', 'Voucher_Number': 'V4', 'Date_Of_Payment': '01/04/2024'},
            {'Account_Number': '1002', 'Party_Name': 'Emp Beta', 'Amount_Paid': 15000, 'Bill_Type': 'FVC Bill', 'Voucher_Number': 'V5', 'Date_Of_Payment': '01/05/2024'},
        ]
        df = pd.DataFrame(data)
        merge_logic._DF_CACHE_RAW = df
        merge_logic._DF_CACHE_FILTERED = df

    def test_flag5_analysis_and_ui(self):
        res = flag_5.run_analysis('dummy.db', 'dummy_tbl')
        self.assertEqual(res['unique_accounts'], 2)
        self.assertEqual(res['total_cases'], 4)  # 2 accounts * 2 bill types
        self.assertEqual(res['detail_rows'], 5)

        ui = flag_5.Flag5UI('dummy.db', 'dummy_tbl')
        ui._show_result(res)

        # Check KPI cards
        self.assertEqual(ui._card_accounts.text(), "2")
        self.assertEqual(ui._card_cases.text(), "4")
        self.assertIn("1,10,000", ui._card_amount.text())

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
        # Verify key in raw_df is unchecked
        key0 = res['flagged_df'].iloc[0]['_key']
        raw_rows_matching = res['raw_flagged_df'][res['raw_flagged_df']['_key'] == key0]
        self.assertTrue((raw_rows_matching['_selected'] == False).all())

        # Check row 0 back
        ui._on_check_changed(0, 0, True)
        self.assertTrue((res['raw_flagged_df'][res['raw_flagged_df']['_key'] == key0]['_selected'] == True).all())

if __name__ == '__main__':
    unittest.main()
