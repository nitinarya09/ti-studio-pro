# -*- coding: utf-8 -*-
import sys
import os
import sqlite3
import pandas as pd
import pytest

sys.path.append(os.path.abspath('POL Analyser'))
sys.path.append(os.path.abspath('services'))

import ddo_helper
import flag_6
import flag_15
import common
import settings_manager


@pytest.fixture(autouse=True)
def isolated_settings_pro(tmp_path, monkeypatch):
    """Prevent tests from mutating shipping settings_pro.json on disk."""
    orig_file = settings_manager.SETTINGS_FILE
    tmp_settings = tmp_path / "settings_pro.json"
    if os.path.exists(orig_file):
        with open(orig_file, "r", encoding="utf-8") as src:
            tmp_settings.write_text(src.read(), encoding="utf-8")
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    settings_manager.load_settings()
    yield
    monkeypatch.undo()
    settings_manager.load_settings()


def test_ddo_helper_extraction_and_resolution():
    code, name = ddo_helper.resolve_ddo('Raw_File_RIS_2902003008_Jul_2024.xlsx')
    assert code == '2902003008'
    assert 'Begumganj' in name


def test_common_clean_df_for_json_column_ordering():
    df_test = pd.DataFrame({
        'Account_Number': ['12345'],
        'Party_Name': ['Test Person'],
        'Amount': [1000],
        'DDO_Code': ['2902003008'],
        'DDO_Name': ['BEO Begumganj'],
        'Source_File': ['test.xlsx']
    })
    records, cols = common.clean_df_for_json(df_test)
    assert cols[:3] == ['Account_Number', 'DDO_Code', 'DDO_Name']
    assert cols[-1] == 'Source_File'


def test_flag_6_party_exclusions(tmp_path):
    settings_manager.set_setting('global_exclusions', 'party_name_keywords', ['EXCLUDED_VENDOR'])
    settings_manager.set_setting('global_exclusions', 'enabled', True)

    db_path = str(tmp_path / 'test_flag6.sqlite')
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Bill_Type TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT
        )
    ''')
    cur.execute("INSERT INTO ddo_payments VALUES ('1001', 'EXCLUDED_VENDOR', 19800, 'FVC Bill', 'V01', '01/01/2024')")
    cur.execute("INSERT INTO ddo_payments VALUES ('1002', 'VALID_VENDOR', 19800, 'FVC Bill', 'V02', '01/01/2024')")
    conn.commit()
    conn.close()

    res = flag_6.run_analysis_flag6(db_path, 'ddo_payments')
    flagged = res['flagged_df']
    assert not flagged.empty
    acc_list = flagged['Account Number'].tolist()
    assert '1001' not in acc_list
    assert '1002' in acc_list


def test_flag_15_ddo_resolution_and_false_positive_elimination(tmp_path):
    db_path = str(tmp_path / 'test_flag15.sqlite')
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Bill_Type TEXT,
            Source_File TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT
        )
    ''')
    # Account A: Paid 3 times from the SAME DDO 2902003008 across 3 different monthly files
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC_A', 'John Doe', 50000, 'Pay Bill', 'Raw_File_RIS_2902003008_Jul_2024.xlsx', 'V1', '01/07/2024')")
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC_A', 'John Doe', 50000, 'Pay Bill', 'Raw_File_RIS_2902003008_Aug_2024.xlsx', 'V2', '01/08/2024')")
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC_A', 'John Doe', 50000, 'Pay Bill', 'Raw_File_RIS_2902003008_Sep_2024.xlsx', 'V3', '01/09/2024')")

    # Account B: Paid from 2 DIFFERENT DDOs (2902003008 and 0100101001)
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC_B', 'Jane Smith', 60000, 'Pay Bill', 'Raw_File_RIS_2902003008_Jul_2024.xlsx', 'V4', '01/07/2024')")
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC_B', 'Jane Smith', 60000, 'Pay Bill', 'Raw_File_BPL_0100101001_Aug_2024.xlsx', 'V5', '01/08/2024')")
    conn.commit()
    conn.close()

    settings_manager.set_setting('flag_15', 'ddo_check_mode', 'any')
    res = flag_15.run_analysis_flag15(db_path, 'ddo_payments', 'Account Number')
    flagged = res['flagged_df']
    assert not flagged.empty
    acc_list = flagged['Account_Number'].tolist()

    # ACC_A has 3 months of pay bills, but from the SAME DDO, so it must NOT be flagged
    assert 'ACC_A' not in acc_list
    # ACC_B has 2 pay bills from 2 DIFFERENT DDOs, so it MUST be flagged
    assert 'ACC_B' in acc_list

    # Columns check: DDO_Code and DDO_Name must be right after Account_Number
    cols = list(flagged.columns)
    assert cols[:4] == ['Account_Number', 'DDO_Code', 'DDO_Name', 'Party_Name']


def test_extract_ddo_info_from_text():
    sample = "2902003008 : Block Education Officer (Begumganj), RAISEN >> BANK OF BARODA >> DHAR BRANCH"
    code, name = ddo_helper.extract_ddo_info_from_text(sample)
    assert code == "2902003008"
    assert name == "Block Education Officer (Begumganj), RAISEN"

    # Variations
    code2, name2 = ddo_helper.extract_ddo_info_from_text("2902003008: Block Education Officer (Begumganj), RAISEN")
    assert code2 == "2902003008"
    assert "Begumganj" in name2

    # Negative matches
    assert ddo_helper.extract_ddo_info_from_text("TOTAL") == ("", "")
    assert ddo_helper.extract_ddo_info_from_text("180/4700/042021-22/0046") == ("", "")


def test_canonical_column_sort():
    cols = [
        'Party_Code', 'Party_Name', 'Voucher_Number', 'Treasury', 'Major_Head',
        'Month', 'Year', 'Voucher_No', 'Date_Of_Payment', 'Amount_Paid', 'IFSC_Code',
        'Account_Number', 'Payment_Mode', 'Bill_Reference_No', 'Bill_Type',
        'Advice_Number', 'Cheque_Number', 'Efile_Number', 'UTR_Number',
        'DDO_Code', 'DDO_Name', 'Source_File'
    ]

    # Standard canonical: Account Number, Beneficiary Name, Amount, Date, Voucher Number, Bill Type, IFSC, Party Code, DDO Code, DDO Name...
    sorted_std = ddo_helper.canonical_column_sort(cols, prioritize_ddo=False)
    assert sorted_std[0] == 'Account_Number'
    assert sorted_std[1] == 'Party_Name'
    assert sorted_std[2] == 'Amount_Paid'
    assert sorted_std[3] == 'Date_Of_Payment'
    assert sorted_std[4] == 'Voucher_Number'
    assert 'DDO_Code' in sorted_std
    assert 'DDO_Name' in sorted_std
    assert sorted_std[-1] == 'Source_File'

    # Prioritize DDO: Account Number, DDO Code, DDO Name, Party Name, Amount...
    sorted_ddo = ddo_helper.canonical_column_sort(cols, prioritize_ddo=True)
    assert sorted_ddo[:4] == ['Account_Number', 'DDO_Code', 'DDO_Name', 'Party_Name']
    assert sorted_ddo[-1] == 'Source_File'


def test_raw_pol_file_ddo_cleaning_and_merge(tmp_path):
    import merge_logic
    import openpyxl

    raw_file = str(tmp_path / "Raw_File_RIS_2902003008_Jul_2024.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    # Row 1: Header
    ws.append([
        "Sr.No", "Party Code", "Party Name", "Voucher Number", "Date Of Payment",
        "Amount Paid", "IFSC Code", "Account Number", "Payment Mode", "Bill Reference No",
        "Advice Number", "Cheque Number", "Efile Number", "UTR Number"
    ])
    # Row 2: DDO Section header with >>
    ws.append(["2902003008 : Block Education Officer (Begumganj), RAISEN >> BANK OF BARODA >> DHAR BRANCH"] + [""] * 13)
    # Row 3: Data row 1
    ws.append([
        1, "P101", "Vendor One", "180/4700/042024-25/0001", "05/07/2024",
        15000, "BARB0DHARXX", "1234567890", "E-Payment", "PAY BILL/001",
        "ADV01", "CHQ01", "EF01", "UTR01"
    ])
    # Row 4: Total row
    ws.append(["TOTAL", "", "", "", "", 15000, "", "", "", "", "", "", "", ""])
    # Row 5: Another DDO Section header
    ws.append(["2902003008 : Block Education Officer (Begumganj), RAISEN >> STATE BANK OF INDIA >> BEGUMGANJ"] + [""] * 13)
    # Row 6: Data row 2
    ws.append([
        2, "P102", "Vendor Two", "180/4700/042024-25/0002", "06/07/2024",
        25000, "SBIN0001234", "9876543210", "E-Payment", "PAY BILL/002",
        "ADV02", "CHQ02", "EF02", "UTR02"
    ])
    wb.save(raw_file)

    # Clean single file
    df_clean, err = merge_logic._clean_single_file_polars(raw_file)
    assert err is None
    assert df_clean is not None
    assert len(df_clean) == 2

    # Check that DDO_Code and DDO_Name were extracted and forward-filled to data rows
    assert df_clean["DDO_Code"].to_list() == ["2902003008", "2902003008"]
    assert df_clean["DDO_Name"].to_list() == [
        "Block Education Officer (Begumganj), RAISEN",
        "Block Education Officer (Begumganj), RAISEN"
    ]
    assert df_clean["Account_Number"].to_list() == ["1234567890", "9876543210"]
    assert df_clean["Source_File"].to_list() == [
        "Raw_File_RIS_2902003008_Jul_2024.xlsx",
        "Raw_File_RIS_2902003008_Jul_2024.xlsx"
    ]


def test_end_to_end_merge_and_save_to_sql(tmp_path, monkeypatch):
    import merge_logic
    import openpyxl

    raw_file = str(tmp_path / "Raw_File_RIS_2902003008_Jul_2024.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    ws.append([
        "Sr.No", "Party Code", "Party Name", "Voucher Number", "Date Of Payment",
        "Amount Paid", "IFSC Code", "Account Number", "Payment Mode", "Bill Reference No",
        "Advice Number", "Cheque Number", "Efile Number", "UTR Number"
    ])
    ws.append(["2902003008 : Block Education Officer (Begumganj), RAISEN >> BANK OF BARODA >> DHAR BRANCH"] + [""] * 13)
    ws.append([
        1, "P101", "Vendor One", "180/4700/042024-25/0001", "05/07/2024",
        15000, "BARB0DHARXX", "1234567890", "E-Payment", "PAY BILL/001",
        "ADV01", "CHQ01", "EF01", "UTR01"
    ])
    ws.append(["TOTAL", "", "", "", "", 15000, "", "", "", "", "", "", "", ""])
    ws.append(["2902003008 : Block Education Officer (Begumganj), RAISEN >> STATE BANK OF INDIA >> BEGUMGANJ"] + [""] * 13)
    ws.append([
        2, "P102", "Vendor Two", "180/4700/042024-25/0002", "06/07/2024",
        25000, "SBIN0001234", "9876543210", "E-Payment", "PAY BILL/002",
        "ADV02", "CHQ02", "EF02", "UTR02"
    ])
    wb.save(raw_file)

    test_db = str(tmp_path / "test_merged.db")
    monkeypatch.setattr(merge_logic, "DB_NAME", test_db)

    total_rows, preview_df, skipped = merge_logic.merge_and_save_to_sql([raw_file])
    assert total_rows == 2
    assert len(skipped) == 0

    # Inspect SQLite database directly
    conn = sqlite3.connect(test_db)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(ddo_payments)")
    cols = [r[1] for r in cursor.fetchall()]
    assert "DDO_Code" in cols
    assert "DDO_Name" in cols
    assert "Account_Number" in cols

    # Verify primary canonical order: SrNo, Account_Number, Party_Name, Amount_Paid, Date_Of_Payment, Voucher_Number...
    assert cols[0] == "SrNo"
    assert cols[1] == "Account_Number"
    assert cols[2] == "Party_Name"
    assert cols[3] == "Amount_Paid"
    assert cols[4] == "Date_Of_Payment"
    assert cols[5] == "Voucher_Number"

    # Query rows
    rows = cursor.execute("SELECT Account_Number, Party_Name, Amount_Paid, DDO_Code, DDO_Name, Bill_Type, Major_Head FROM ddo_payments ORDER BY SrNo").fetchall()
    conn.close()

    assert len(rows) == 2
    # Row 1
    assert rows[0][0] == "1234567890"
    assert rows[0][1] == "Vendor One"
    assert rows[0][2] == 15000.0
    assert rows[0][3] == "2902003008"
    assert rows[0][4] == "Block Education Officer (Begumganj), RAISEN"
    assert rows[0][5] == "PAY BILL"
    assert rows[0][6] == "4700"

    # Row 2
    assert rows[1][0] == "9876543210"
    assert rows[1][1] == "Vendor Two"
    assert rows[1][2] == 25000.0
    assert rows[1][3] == "2902003008"
    assert rows[1][4] == "Block Education Officer (Begumganj), RAISEN"
    assert rows[1][5] == "PAY BILL"
    assert rows[1][6] == "4700"


def test_canonical_column_sort_deduplication_and_vlc_isolation():
    # Input has duplicate synonyms (Account Number & Account_Number, Party Name & Party_Name)
    # and has VLC columns that must be isolated at the end, NOT mixed with POL voucher columns
    cols = [
        "Account Number", "Account_Number", "Party Name", "Party_Name",
        "Amount_Paid", "Tx_Count", "Deviation", "Party_Share_Pct",
        "Date_Of_Payment", "Voucher_Number", "Treasury", "Major_Head",
        "Month", "Year", "Voucher_No", "VLC_MONTH", "VLC_YEAR", "VLC_VOU_NO",
        "Bill_Type", "DDO_Code", "DDO_Name", "Source_File"
    ]

    res = ddo_helper.canonical_column_sort(cols, prioritize_ddo=False, drop_synonyms=True)

    # 1. No duplicate Account Number
    acc_cols = [c for c in res if c.lower() in ("account number", "account_number")]
    assert len(acc_cols) == 1
    assert "Account Number" in acc_cols

    # 2. No duplicate Party Name
    party_cols = [c for c in res if c.lower() in ("party name", "party_name")]
    assert len(party_cols) == 1
    assert "Party Name" in party_cols
    assert "Party_Share_Pct" in res

    # 3. Canonical order matches user specification
    assert res[0] == "Account Number"
    assert res[1] == "Party Name"
    assert res[2] == "Amount_Paid"
    assert res[3] == "Tx_Count"
    assert res[4] == "Deviation"
    assert res[5] == "Party_Share_Pct"
    assert res[6] == "Date_Of_Payment"
    assert res[7] == "Voucher_Number"

    # 4. POL voucher decomposed columns strictly together
    pol_vch_idx = res.index("Voucher_No")
    mo_idx = res.index("Month")
    yr_idx = res.index("Year")
    assert mo_idx < pol_vch_idx
    assert yr_idx < pol_vch_idx

    # 5. VLC columns strictly isolated at the end before Source_File
    vlc_mo_idx = res.index("VLC_MONTH")
    assert vlc_mo_idx > res.index("DDO_Name")
    assert res[-1] == "Source_File"


def test_clean_df_for_json_deduplicates_synonyms():
    # DataFrame has both spaced and underscored duplicates with overlapping data
    df = pd.DataFrame({
        "Account Number": ["ACC101", None],
        "Account_Number": [None, "ACC102"],
        "Party Name": ["Vendor A", "Vendor B"],
        "Party_Name": ["Vendor A", "Vendor B"],
        "Amount_Paid": [5000, 10000],
        "Source_File": ["file1.xlsx", "file2.xlsx"]
    })

    records, cols = common.clean_df_for_json(df)

    # Must only have 1 Account column and 1 Party Name column
    acc_c = [c for c in cols if "account" in c.lower()]
    assert len(acc_c) == 1
    party_c = [c for c in cols if "party" in c.lower()]
    assert len(party_c) == 1

    # Coalescing preserved both row values
    acc_key = acc_c[0]
    assert records[0][acc_key] == "ACC101"
    assert records[1][acc_key] == "ACC102"


def test_ensure_decomposed_voucher_columns_existing_unmigrated_db(tmp_path):
    import merge_logic
    test_db = str(tmp_path / "legacy_payments.db")
    conn = sqlite3.connect(test_db)
    cur = conn.cursor()
    # Simulates an older pre-v3.4.3 payments.db that lacks DDO_Code and DDO_Name
    cur.execute("""
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Source_File TEXT,
            Voucher_Number TEXT
        )
    """)
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC1', 'Party 1', 1000, 'Raw_File_RIS_2902003008_Jul_2024.xlsx', '180/4700/042024-25/0001')")
    cur.execute("INSERT INTO ddo_payments VALUES ('ACC2', 'Party 2', 2000, 'Raw_File_BPL_0100101001_Aug_2024.xlsx', '180/2202/052024-25/0002')")
    conn.commit()
    conn.close()

    # Run migration
    ret = merge_logic.ensure_decomposed_voucher_columns(test_db, "ddo_payments")
    assert ret is True

    # Verify DDO columns and decomposed voucher columns were added and populated
    conn = sqlite3.connect(test_db)
    cur = conn.cursor()
    cols = [r[1] for r in cur.execute("PRAGMA table_info(ddo_payments)").fetchall()]
    assert "DDO_Code" in cols
    assert "DDO_Name" in cols
    assert "Major_Head" in cols
    assert "Month" in cols
    assert "Year" in cols
    assert "Voucher_No" in cols

    rows = cur.execute("SELECT Account_Number, DDO_Code, DDO_Name, Major_Head, Voucher_No FROM ddo_payments ORDER BY Account_Number").fetchall()
    conn.close()

    assert rows[0][0] == "ACC1"
    assert rows[0][1] == "2902003008"
    assert "Begumganj" in rows[0][2]
    assert rows[0][3] == "4700"
    assert rows[0][4] == "0001"

    assert rows[1][0] == "ACC2"
    assert rows[1][1] == "0100101001"
    assert rows[1][3] == "2202"
    assert rows[1][4] == "0002"



