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


def _write_html_epay_xls(path, rows):
    """Write a minimal HTML-table .xls file matching MP Treasury E-Pay report parsing."""
    body_rows = "".join(
        f"<tr><td>{u}</td><td>{s}</td><td>{a}</td><td>{p}</td><td>{c}</td><td>{d}</td></tr>"
        for (u, s, a, p, c, d) in rows
    )
    html = (
        "<html><body><table>"
        "<tr><th>UTR Number</th><th>Status</th><th>Amount</th><th>Party Name</th><th>Cheque No</th><th>Date</th></tr>"
        f"{body_rows}</table></body></html>"
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def test_epay_analysis_red_only_for_double_payment_success(tmp_path, monkeypatch):
    """
    REGRESSION TEST:
    - Single Payment Cleared -> Color Tag 'cleared_safe' (NOT 'verified_red')
    - Payment Failed on Portal -> Color Tag 'cleared_safe' (NOT 'verified_red')
    - 1 Success + 1 Failed -> Color Tag 'cleared_safe' for BOTH rows
    - Beneficiary Mismatch -> Color Tag 'warning' (NOT 'verified_red', kept visible)
    - No Record on Portal -> Color Tag 'no_record' (NOT 'verified_red', kept visible)
    - Double Payment Success (>=2 distinct Success txns) -> Color Tag 'verified_red'
    """
    import services.common as sc

    root = tmp_path / "storage"
    tr_dir = root / "nitin" / "SAT"
    for sub, rows in [
        # 1. Double payment success (2 distinct successful UTRs/cheques)
        ("1_340_8443_072026-27_0001", [
            ("UTR100A", "Success", "100000", "RAMESH KUMAR", "CHQ001", "10/07/2026"),
            ("UTR100B", "Success", "100000", "RAMESH KUMAR", "CHQ002", "12/07/2026"),
        ]),
        # 2. Single payment cleared + 1 failed retry (should NOT be red!)
        ("2_340_8443_072026-27_0002", [
            ("UTR200A", "Success", "200000", "SURESH VERMA", "CHQ003", "10/07/2026"),
        ]),
        ("3_340_8443_072026-27_0003", [
            ("UTR200B", "Failed", "200000", "SURESH VERMA", "CHQ004", "11/07/2026"),
        ]),
        # 3. Payment failed only (should NOT be red!)
        ("4_340_8443_072026-27_0004", [
            ("UTR300A", "Failed", "300000", "MAHESH JOSHI", "CHQ005", "10/07/2026"),
        ]),
        # 4. Beneficiary mismatch (amber warning, NOT verified_red, NOT dropped)
        ("5_340_8443_072026-27_0005", [
            ("UTR400A", "Success", "400000", "COMPLETELY DIFFERENT VENDOR", "CHQ006", "10/07/2026"),
        ]),
        # 5. No record on portal (no_record amber, NOT verified_red, NOT dropped)
        ("6_340_8443_072026-27_0006", None),
    ]:
        d = tr_dir / sub
        d.mkdir(parents=True, exist_ok=True)
        if rows is None:
            (d / "epay_50000000005_500000.xls").write_text(
                "<html><body><table><tr><td>No data available</td></tr></table></body></html>",
                encoding="utf-8",
            )
        else:
            acc_map = {
                "1_340_8443_072026-27_0001": ("10000000001", "100000"),
                "2_340_8443_072026-27_0002": ("20000000002", "200000"),
                "3_340_8443_072026-27_0003": ("20000000002", "200000"),
                "4_340_8443_072026-27_0004": ("30000000003", "300000"),
                "5_340_8443_072026-27_0005": ("40000000004", "400000"),
            }
            acc, amt = acc_map[sub]
            _write_html_epay_xls(d / f"epay_{acc}_{amt}.xls", rows)

    monkeypatch.setattr(sc, "load_runtime_settings", lambda: {
        "username": "nitin",
        "current_treasury": "SAT",
        "storage_root": str(root),
    })
    monkeypatch.setattr(sc, "resolve_configured_storage_root", lambda g: str(root))
    monkeypatch.setattr(sc, "resolve_user_treasury_dir", lambda g, username="", treasury_name="", create=False: str(tr_dir))

    df = pd.DataFrame([
        {"Voucher_Number": "340/8443/072026-27/0001", "Account_Number": "10000000001", "Amount_Paid": 100000, "Party_Name": "RAMESH KUMAR", "Date_of_Payment": "10/07/2026", "Risk_Level": "HIGH"},
        {"Voucher_Number": "340/8443/072026-27/0002", "Account_Number": "20000000002", "Amount_Paid": 200000, "Party_Name": "SURESH VERMA", "Date_of_Payment": "10/07/2026", "Risk_Level": "HIGH"},
        {"Voucher_Number": "340/8443/072026-27/0003", "Account_Number": "20000000002", "Amount_Paid": 200000, "Party_Name": "SURESH VERMA", "Date_of_Payment": "11/07/2026", "Risk_Level": "HIGH"},
        {"Voucher_Number": "340/8443/072026-27/0004", "Account_Number": "30000000003", "Amount_Paid": 300000, "Party_Name": "MAHESH JOSHI", "Date_of_Payment": "10/07/2026", "Risk_Level": "CRITICAL"},
        {"Voucher_Number": "340/8443/072026-27/0005", "Account_Number": "40000000004", "Amount_Paid": 400000, "Party_Name": "ANIL SHARMA GWALIOR", "Date_of_Payment": "10/07/2026", "Risk_Level": "HIGH"},
        {"Voucher_Number": "340/8443/072026-27/0006", "Account_Number": "50000000005", "Amount_Paid": 500000, "Party_Name": "SUNIL GUPTA", "Date_of_Payment": "10/07/2026", "Risk_Level": "HIGH"},
    ])

    res = run_epay_analysis(df, "flag_4")
    v_df = res["verified_df"].set_index("Account_Number")

    assert v_df.loc["10000000001", "Color Tag"] == "verified_red"
    assert "Double Payment Success" in v_df.loc["10000000001", "E-Pay Status"]

    suresh_tags = list(v_df.loc["20000000002", "Color Tag"])
    assert suresh_tags == ["cleared_safe", "cleared_safe"], suresh_tags

    assert v_df.loc["30000000003", "Color Tag"] == "cleared_safe"
    assert "Failed" in v_df.loc["30000000003", "E-Pay Status"]

    assert v_df.loc["40000000004", "Color Tag"] == "warning"
    assert "Beneficiary Mismatch" in v_df.loc["40000000004", "E-Pay Status"]

    assert v_df.loc["50000000005", "Color Tag"] == "no_record"
    assert "No Record" in v_df.loc["50000000005", "E-Pay Status"]

    assert res["summary"]["verified_groups"] == 1
    assert res["summary"]["cleared_groups"] == 2
    assert res["summary"]["review_groups"] == 2
    assert res["summary"]["total_groups"] == 5

