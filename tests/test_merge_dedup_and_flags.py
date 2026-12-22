import os
import sqlite3
import pytest
import pandas as pd
import polars as pl
from unittest.mock import MagicMock
import merge_logic
import flag_11
import flag_13

def test_dedup_query_eliminates_date_format_and_export_duplicates(tmp_path):
    """
    Ensures that identical transactions with swapped date formats (03/05/2026 vs 05/03/2026)
    or from Merged_Payment_Data.xlsx are properly deduplicated, preserving the raw row with DDO_Code.
    """
    db_file = str(tmp_path / "test_dedup.db")
    import duckdb
    con = duckdb.connect()
    con.execute(f"ATTACH '{db_file}' AS sqldb (TYPE SQLITE);")

    # Staging table with two duplicate transactions: one raw, one merged with inverted date
    con.execute("""
    CREATE TABLE staging_payments (
        Account_Number VARCHAR,
        Party_Name VARCHAR,
        Amount_Paid DOUBLE,
        Date_Of_Payment VARCHAR,
        Voucher_Number VARCHAR,
        Treasury VARCHAR,
        Major_Head VARCHAR,
        Month VARCHAR,
        Year VARCHAR,
        Voucher_No VARCHAR,
        Bill_Type VARCHAR,
        IFSC_Code VARCHAR,
        Party_Code VARCHAR,
        DDO_Code VARCHAR,
        DDO_Name VARCHAR,
        Payment_Mode VARCHAR,
        Bill_Reference_No VARCHAR,
        Advice_Number VARCHAR,
        Cheque_Number VARCHAR,
        Efile_Number VARCHAR,
        UTR_Number VARCHAR,
        Source_File VARCHAR
    );
    """)

    con.execute("""
    INSERT INTO staging_payments VALUES
    ('418302011019096', 'vishwanath prasad pandey', 16275.0, '03/05/2026', '320/2071/032025-26/0187', '320', '2071', '03', '2026', '0187', 'Pay Bill', 'UBIN0541834', '500724062', '3203802010', 'GOVT COLL', 'E-Payment', 'Pay Bill/200024986479', 'ADV01', 'CHQ01', 'EF01', 'UTR01', 'Raw_File_REW.xls'),
    ('418302011019096', 'vishwanath prasad pandey', 16275.0, '05/03/2026', '320/2071/032025-26/0187', '320', '2071', '03', '2026', '0187', 'Pay Bill', 'UBIN0541834', '500724062', '', '', 'E-Payment', 'Pay Bill/200024986479', 'ADV01', 'CHQ01', 'EF01', 'UTR01', 'Merged_Payment_Data.xlsx');
    """)

    con.execute("""
    CREATE TEMP TABLE deduped_final AS
    WITH numbered AS (
        SELECT *,
               ROW_NUMBER() OVER (
                   PARTITION BY 
                       COALESCE(trim(upper(Voucher_Number)), ''),
                       COALESCE(trim(regexp_replace(regexp_replace(CAST(Account_Number AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')), ''),
                       ROUND(COALESCE(Amount_Paid, 0.0), 2),
                       COALESCE(trim(Bill_Reference_No), ''),
                       COALESCE(trim(IFSC_Code), ''),
                       CASE WHEN COALESCE(trim(Voucher_Number), '') = '' THEN COALESCE(Date_Of_Payment, '') ELSE '' END,
                       CASE WHEN COALESCE(trim(Voucher_Number), '') = '' THEN COALESCE(trim(upper(Party_Name)), '') ELSE '' END
                   ORDER BY 
                       (CASE WHEN DDO_Code IS NOT NULL AND trim(DDO_Code) != '' THEN 0 ELSE 1 END),
                       (CASE WHEN Source_File NOT LIKE 'Merged_%' AND Source_File NOT LIKE 'Flag_%' THEN 0 ELSE 1 END),
                       length(COALESCE(Party_Name, '')) DESC,
                       length(COALESCE(Party_Code, '')) DESC,
                       length(COALESCE(UTR_Number, '')) DESC
               ) as _dup_rn
        FROM staging_payments
    )
    SELECT * EXCLUDE (_dup_rn) FROM numbered WHERE _dup_rn = 1;
    """)

    res = con.execute("SELECT count(*), DDO_Code, Source_File FROM deduped_final GROUP BY DDO_Code, Source_File;").fetchall()
    assert len(res) == 1
    count, ddo_code, src = res[0]
    assert count == 1
    assert ddo_code == '3203802010'
    assert src == 'Raw_File_REW.xls'
    con.close()

def test_check_11_does_not_multiply_rows_across_months(tmp_path):
    """
    Ensures that Check 11 creates detail rows matched strictly by month,
    so an account with payments in multiple months only has transactions matched to their month.
    """
    db_file = str(tmp_path / "test_flag11.db")
    conn = sqlite3.connect(db_file)
    conn.execute("""
    CREATE TABLE ddo_payments (
        Account_Number TEXT,
        Party_Name TEXT,
        Amount_Paid REAL,
        Date_Of_Payment TEXT,
        Voucher_Number TEXT,
        Bill_Type TEXT,
        DDO_Code TEXT
    );
    """)

    # Account with 2 paybills in Month 1 (flagged) and 2 paybills in Month 2 (flagged)
    # Total transactions = 4
    conn.executemany("INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ('1234567890', 'Test Auditor', 10000.0, '05/01/2026', 'VCH-01', 'Pay Bill', 'DDO01'),
        ('1234567890', 'Test Auditor', 12000.0, '20/01/2026', 'VCH-02', 'Pay Bill', 'DDO01'),
        ('1234567890', 'Test Auditor', 10000.0, '05/02/2026', 'VCH-03', 'Pay Bill', 'DDO01'),
        ('1234567890', 'Test Auditor', 12000.0, '20/02/2026', 'VCH-04', 'Pay Bill', 'DDO01'),
    ])
    conn.commit()
    conn.close()

    res = flag_11.run_analysis(db_file, "ddo_payments")
    assert res["total_accounts"] == 1
    assert res["total_payments"] == 4
    assert res["total_cases"] == 2  # 2 months

    conn = sqlite3.connect(db_file)
    detail_rows = conn.execute("SELECT count(*) FROM flag_11_detail").fetchone()[0]
    # Detail rows must be exactly 4, NOT 4 x 2 = 8!
    assert detail_rows == 4
    conn.close()


def test_ingest_merged_and_raw_pol_files(tmp_path):
    """
    Verifies that merge_logic can ingest:
    1. Standalone merged POL Excel files without DuplicateError on Voucher_Number.
    2. Standalone merged POL CSV files.
    3. Combinations of raw and merged POL files with accurate deduplication.
    """
    # 1. Raw file
    raw_path = str(tmp_path / "raw_1402013001.xlsx")
    raw_df = pd.DataFrame({
        'Sr.No': [1, 2],
        'Party Code': ['P001', 'P002'],
        'Party Name': ['Supplier Alpha', 'Supplier Beta'],
        'Voucher Number': ['140/2013/032025-26/0016', '140/2013/032025-26/0017'],
        'Date Of Payment': ['01/01/2025', '02/01/2025'],
        'Amount Paid': [10000.0, 20000.0],
        'IFSC Code': ['SBIN0001', 'SBIN0002'],
        'Account Number': ['1111111111', '2222222222'],
        'Payment Mode': ['E-Payment', 'E-Payment'],
        'Bill Reference No.': ['Pay Bill/2025/001', 'FVC Bill/2025/002']
    })
    raw_df.to_excel(raw_path, index=False)

    # 2. Merged Excel file
    # Contains duplicate of Supplier Alpha, plus unique record Supplier Gamma
    merged_path = str(tmp_path / "Merged_POL_Data.xlsx")
    merged_df = pd.DataFrame({
        'SrNo': [1, 2],
        'Account_Number': ['1111111111', '3333333333'],
        'Party_Name': ['Supplier Alpha', 'Supplier Gamma'],
        'Amount_Paid': [10000.0, 30000.0],
        'Date_Of_Payment': ['01/01/2025', '03/01/2025'],
        'Voucher_Number': ['140/2013/032025-26/0016', '140/2013/032025-26/0018'],
        'Treasury': ['140', '140'],
        'Major_Head': ['2013', '2013'],
        'Month': ['03', '03'],
        'Year': ['2026', '2026'],
        'Voucher_No': ['0016', '0018'],
        'Bill_Type': ['Pay Bill', 'Contingent'],
        'IFSC_Code': ['SBIN0001', 'SBIN0003'],
        'Party_Code': ['P001', 'P003'],
        'DDO_Code': ['1402013001', '1402013002'],
        'DDO_Name': ['DDO 1', 'DDO 2'],
        'Payment_Mode': ['E-Payment', 'E-Payment'],
        'Bill_Reference_No': ['Pay Bill/2025/001', 'Contingent/2025/003'],
        'Advice_Number': ['ADV01', 'ADV03'],
        'Cheque_Number': ['CHQ01', 'CHQ03'],
        'Efile_Number': ['EF01', 'EF03'],
        'UTR_Number': ['UTR01', 'UTR03'],
        'Source_File': ['old_raw.xlsx', 'old_raw.xlsx']
    })
    merged_df.to_excel(merged_path, index=False)

    # Test standalone merged ingestion
    db_standalone = str(tmp_path / "standalone.db")
    orig_db = merge_logic.DB_NAME
    try:
        merge_logic.DB_NAME = db_standalone
        rows_merged, _, skipped = merge_logic.merge_and_save_to_sql([merged_path])
        assert rows_merged == 2
        assert len(skipped) == 0

        # Test combo ingestion
        db_combo = str(tmp_path / "combo.db")
        merge_logic.DB_NAME = db_combo
        rows_combo, _, skipped_combo = merge_logic.merge_and_save_to_sql([raw_path, merged_path])
        # 2 raw + 2 merged with 1 duplicate = 3 distinct records
        assert rows_combo == 3
        assert len(skipped_combo) == 0

        conn = sqlite3.connect(db_combo)
        res = conn.execute("SELECT Party_Name, Source_File, Bill_Type, Voucher_No FROM ddo_payments ORDER BY SrNo").fetchall()
        conn.close()

        parties = [r[0] for r in res]
        assert 'Supplier Alpha' in parties
        assert 'Supplier Beta' in parties
        assert 'Supplier Gamma' in parties

        # Supplier Gamma from merged file was preserved with its fields
        gamma = next(r for r in res if r[0] == 'Supplier Gamma')
        assert gamma[2] == 'Contingent'
        assert gamma[3] == '0018'
    finally:
        merge_logic.DB_NAME = orig_db


def test_workspace_folder_scan_includes_merged_files(tmp_path):
    """
    Verifies that WorkspaceService.get_excel_files_in_folder includes merged files
    while excluding audit result exports (flag_1..., etc.).
    """
    from services.workspace_service import WorkspaceService
    raw = tmp_path / "raw_file.xlsx"
    merged = tmp_path / "Merged_POL_Data.xlsx"
    merged_csv = tmp_path / "merged_records.csv"
    flag_report = tmp_path / "flag_1_double_pay.xlsx"

    raw.write_text("dummy")
    merged.write_text("dummy")
    merged_csv.write_text("dummy")
    flag_report.write_text("dummy")

    ws = WorkspaceService(None)
    found = ws.get_excel_files_in_folder(str(tmp_path))
    basenames = [os.path.basename(f) for f in found]

    assert "raw_file.xlsx" in basenames
    assert "Merged_POL_Data.xlsx" in basenames
    assert "merged_records.csv" in basenames
    assert "flag_1_double_pay.xlsx" not in basenames
