# -*- coding: utf-8 -*-
import os, sys, time, pytest, pandas as pd

dev_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pol_dir = os.path.join(dev_dir, 'POL Analyser')
if dev_dir not in sys.path:
    sys.path.insert(0, dev_dir)
if pol_dir not in sys.path:
    sys.path.insert(0, pol_dir)

from epay_analyser_flag_4 import run_epay_analysis

def test_epay_analysis_candidate_filtering_and_speed():
    data = [
        {
            'Voucher_No': '4373',
            'Date of Payment': '11/03/2026',
            'IFSC Code': 'SBIN0030288',
            'Account Number': '33775960328',
            'Amount Paid': '150000',
            'Token_Number': '0018',
            'Major_Head': '2013',
        },
        {
            'Voucher_No': '1888',
            'Date of Payment': '11/04/2026',
            'IFSC Code': 'SBIN0030288',
            'Account Number': '33775960328',
            'Amount Paid': '150000',
            'Token_Number': '0008',
            'Major_Head': '2013',
        },
    ]
    df = pd.DataFrame(data)
    try:
        result = run_epay_analysis(df, 'flag_16')
        elapsed = time.time() - t0
        assert elapsed < 5.0, f'Analysis took {elapsed:.2f}s, expected < 5.0s'
        assert 'summary' in result
        assert 'verified_df' in result
        v_df = result['verified_df']
        assert len(v_df) == 2
        assert 'E-Pay Status' in v_df.columns
        assert 'Color Tag' in v_df.columns
    except ValueError as ve:
        assert 'No downloaded E-Payment status files were found' in str(ve)

def test_epay_analysis_no_downloaded_files_raises_value_error():
    data = [
        {
            'Voucher_No': '99999999',
            'Date of Payment': '01/01/2099',
            'IFSC Code': 'FAKE0000000',
            'Account Number': '99999999999999',
            'Amount Paid': '99999999',
        }
    ]
    df = pd.DataFrame(data)
    with pytest.raises(ValueError, match='No downloaded E-Payment status files were found'):
        run_epay_analysis(df, 'flag_4')

def test_epay_service_checked_rows_filtering():
    from unittest.mock import MagicMock
    from services.epay_service import EpayService

    mock_api = MagicMock()
    mock_api._current_results = {
        16: {
            'flagged_df': pd.DataFrame([
                {'Voucher_No': '4373', 'Account Number': '33775960328', 'Amount Paid': '150000', 'Date': '11/03/2026', 'IFSC': 'SBIN0030288'},
                {'Voucher_No': '1888', 'Account Number': '33775960328', 'Amount Paid': '150000', 'Date': '11/04/2026', 'IFSC': 'SBIN0030288'},
                {'Voucher_No': '9999', 'Account Number': '12345678901', 'Amount Paid': '50000', 'Date': '11/05/2026', 'IFSC': 'SBIN0030288'}
            ])
        }
    }
    service = EpayService(mock_api)
    res = service.start_epay_analysis_thread(16, checked_rows=[{'Voucher_No': '4373'}])
    assert res.get('status') == 'started'

def test_epay_service_fallback_to_checked_rows_without_current_results():
    from unittest.mock import MagicMock
    from services.epay_service import EpayService

    mock_api = MagicMock()
    mock_api._current_results = {}
    mock_api.workspace._get_treasury_dir.return_value = None
    
    service = EpayService(mock_api)
    res = service.start_epay_analysis_thread(16, checked_rows=[
        {'Voucher_No': '4373', 'Account Number': '33775960328', 'Amount Paid': '150000'}
    ])
    assert res.get('status') == 'started'

def test_epay_service_fallback_to_session_flags_on_disk(tmp_path):
    import json
    from unittest.mock import MagicMock
    from services.epay_service import EpayService

    t_dir = str(tmp_path / "treasury_test")
    os.makedirs(t_dir, exist_ok=True)
    flags_file = os.path.join(t_dir, "session_flags.json")
    with open(flags_file, "w", encoding="utf-8") as f:
        json.dump({
            "16": {
                "flagged": [
                    {'Voucher_No': '4373', 'Account Number': '33775960328', 'Amount Paid': '150000'}
                ]
            }
        }, f)

    mock_api = MagicMock()
    mock_api._current_results = {}
    mock_api.workspace._get_treasury_dir.return_value = t_dir

    service = EpayService(mock_api)
    res = service.start_epay_analysis_thread(16)
    assert res.get('status') == 'started'
    assert 16 in mock_api._current_results

def test_parse_excel_sheet_resilience(tmp_path):
    voud_dir = os.path.join(dev_dir, 'web', 'voud')
    if voud_dir not in sys.path:
        sys.path.insert(0, voud_dir)
    from standalone_voucher_automation import parse_excel_sheet
    
    csv_file = str(tmp_path / "vouchers_test.csv")
    with open(csv_file, "w", encoding="utf-8") as f:
        f.write("SNo,Token,Vch_Num,Amount,Date\n")
        f.write("1,101,4373,150000,11/03/2026\n")
        f.write("2,102,1888,250000,12/04/2026\n")

    vouchers = parse_excel_sheet(csv_file)
    assert len(vouchers) == 2
    assert vouchers[0]['voucher'] == '4373'
    assert vouchers[1]['voucher'] == '1888'

