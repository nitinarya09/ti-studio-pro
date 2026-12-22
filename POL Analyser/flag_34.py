# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.3 — Check 34: VLC vs. POL Amount Reconciliation & Treasury Deduction Audit
Audit Objective:
Reconciles the sanctioned voucher amount recorded in VLC (Voucher Level Classification)
against the total electronic disbursement actually released to beneficiaries in POL
(Payment Order List / Cyber Treasury).

Audit Insights:
1. Treasury Deductions (VLC > POL):
   Statutory deductions withheld at the treasury counter before electronic release:
   - Income Tax TDS (Section 194C / 194J): ~1% or 2%
   - GST TDS (CGST + SGST): ~2%
   - Labour Welfare Cess: ~1%
   - Security Deposit / Advance Recovery / Retained amount
2. Unauthorized Excess Electronic Disbursements (POL > VLC - CRITICAL RISK):
   Identifies instances where total electronic disbursements in POL exceed the voucher
   amount passed by the Treasury, indicating potential bill inflation, unauthorized drawals,
   or token manipulation.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np
import exclusion_helper

RULE_ID = "VLC-POL-REC-034"
RULE_NAME = "VLC vs POL Amount Reconciliation & Treasury Deduction Audit"
RULE_SHORT_NAME = "Check 34: VLC vs POL Reconciliation"


def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {
        re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', str(c).strip().lower()).strip('_'): c
        for c in df_columns
    }

    targets = {
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "voucher"],
        "amount": ["amount_paid", "amountpaid", "amount", "amt_paid", "net_amount"],
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "account"],
        "name": ["party_name", "partyname", "beneficiary_name", "name"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "date"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo"],
        "vlc_voucher": ["vlc_vou_no", "vlcvouno", "vlc_voucher_no", "vlc_voucher"],
        "vlc_amount": ["vlc_amount", "vlcamount", "vlc_amt"],
        "vlc_mh": ["vlc_sec_mhcd", "vlc_major_head", "major_head", "vlc_mh", "mh"],
        "vlc_dh": ["vlc_dhcd", "vlc_detail_head", "detail_head", "dhcd", "dh"],
        "vlc_ddo": ["vlc_ddo_cd", "vlc_ddocode", "vlc_ddo"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for cand in candidates:
            if cand in norm_map:
                resolved[key] = norm_map[cand]
                break

    if "voucher" not in resolved or "amount" not in resolved:
        return None
    return resolved


def _run_duckdb_flag_34(con, source_ref: str, cols: dict, custom_params: dict = None) -> dict:
    c_vch = cols["voucher"]
    c_amt = cols["amount"]
    c_acc = cols.get("account")
    c_name = cols.get("name")
    c_date = cols.get("date")
    c_ddo = cols.get("ddo")
    c_vlc_vch = cols.get("vlc_voucher")
    c_vlc_amt = cols.get("vlc_amount")
    c_vlc_mh = cols.get("vlc_mh")
    c_vlc_dh = cols.get("vlc_dh")
    c_vlc_ddo = cols.get("vlc_ddo")
    c_bt = cols.get("bill_type")

    params = custom_params or {}
    min_diff = float(params.get("min_difference", 1.0))
    disc_type = str(params.get("discrepancy_type", "all")).strip().lower()

    if not c_vlc_amt:
        return {
            "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
            "total_cases": 0, "detail_rows": 0, "unique_accounts": 0,
            "unique_vouchers": 0, "total_amount": 0.0,
            "error": "VLC_AMOUNT column not found in database. Please link VLC data first."
        }

    # Expressions
    acc_expr = f'COALESCE(NULLIF(trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), \'[\\s\\-]+\', \'\', \'g\'), \'\\.0$\', \'\')), \'\'), \'UNKNOWN_ACC\')' if c_acc else "'UNKNOWN_ACC'"
    name_expr = f'COALESCE(trim(CAST("{c_name}" AS VARCHAR)), \'\')' if c_name else "''"
    ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
    date_expr = f'CAST("{c_date}" AS VARCHAR)' if c_date else "''"
    vlc_vch_expr = f'COALESCE(trim(CAST("{c_vlc_vch}" AS VARCHAR)), split_part("{c_vch}", \'/\', 4))' if c_vlc_vch else f'split_part("{c_vch}", \'/\', 4)'
    vlc_mh_expr = f'COALESCE(trim(CAST("{c_vlc_mh}" AS VARCHAR)), split_part("{c_vch}", \'/\', 2))' if c_vlc_mh else f'split_part("{c_vch}", \'/\', 2)'
    bt_expr = f'COALESCE(trim(CAST("{c_bt}" AS VARCHAR)), \'\')' if c_bt else "''"

    excl_filter = ""
    try:
        import settings_manager
        if settings_manager.get_setting("global_exclusions", "enabled", True):
            raw_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords", [])
            clean_kws = [re.escape(str(k).strip()) for k in raw_kws if str(k).strip()]
            if clean_kws and c_name:
                regex_pattern = "(?i)(" + "|".join(clean_kws) + ")"
                excl_filter = f"""
                AND NOT regexp_matches(CAST("{c_name}" AS VARCHAR), $${regex_pattern}$$)
                """
    except Exception as e_excl:
        print(f"[FLAG_34] DuckDB exclusion filtering notice: {e_excl}")

    con.execute("DROP TABLE IF EXISTS vch_grouped;")
    con.execute("DROP TABLE IF EXISTS vch_reconciliation_summary;")
    con.execute("DROP TABLE IF EXISTS vch_reconciliation_detail;")

    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)
    amt_clean_p_expr = exclusion_helper.duck_clean_amount_expr(c_amt, alias="p")
    vlc_amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_vlc_amt)

    # 1. Aggregate POL rows by Voucher Number
    sql_group = f"""
    CREATE TEMP TABLE vch_grouped AS
    SELECT 
        trim(CAST("{c_vch}" AS VARCHAR)) AS _vch_num,
        arbitrary({vlc_vch_expr}) AS _vlc_vou_no,
        arbitrary({vlc_mh_expr}) AS _major_head,
        arbitrary({ddo_expr}) AS _ddo_code,
        arbitrary({date_expr}) AS _payment_date,
        arbitrary({bt_expr}) AS _bill_type,
        MAX({vlc_amt_clean_expr}) AS _vlc_amt_num,
        round(SUM({amt_clean_expr}), 2) AS _pol_total_num,
        count(*) AS _tx_count,
        count(DISTINCT {acc_expr}) AS _benef_count
    FROM {source_ref}
    WHERE "{c_vch}" IS NOT NULL 
      AND trim(CAST("{c_vch}" AS VARCHAR)) != ''
      AND lower(trim(CAST("{c_vch}" AS VARCHAR))) != 'nan'
      AND "{c_vlc_amt}" IS NOT NULL
      AND {vlc_amt_clean_expr} > 0
      {excl_filter}
    GROUP BY trim(CAST("{c_vch}" AS VARCHAR));
    """
    con.execute(sql_group)

    # Filter condition by discrepancy type
    if disc_type == "excess_pol":
        diff_filter = f"(_pol_total_num - _vlc_amt_num) >= {min_diff}"
    elif disc_type == "treasury_deduction":
        diff_filter = f"(_vlc_amt_num - _pol_total_num) >= {min_diff}"
    else:
        diff_filter = f"abs(_vlc_amt_num - _pol_total_num) >= {min_diff}"

    # 2. Build Summary Table with audit observations & deduction classification
    sql_summary = f"""
    CREATE TEMP TABLE vch_reconciliation_summary AS
    SELECT 
        _vch_num AS "Voucher Number",
        _vlc_vou_no AS "VLC Voucher No",
        _major_head AS "Major Head",
        _ddo_code AS "DDO Code",
        _payment_date AS "Payment Date",
        _bill_type AS "Bill Type",
        round(_vlc_amt_num, 2) AS "VLC Voucher Amount (Rs)",
        round(_pol_total_num, 2) AS "POL Total Disbursed (Rs)",
        round((_vlc_amt_num - _pol_total_num), 2) AS "Difference (VLC - POL) (Rs)",
        round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 2) AS "Variance %",
        CASE 
            WHEN _pol_total_num > _vlc_amt_num THEN 'EXCESS_POL_DISBURSEMENT (POL > VLC)'
            WHEN _vlc_amt_num > _pol_total_num THEN 'TREASURY_DEDUCTION_OR_SHORTFALL (VLC > POL)'
            ELSE 'RECONCILED'
        END AS "Discrepancy Type",
        CASE 
            WHEN _pol_total_num > _vlc_amt_num THEN 'Unauthorized Electronic Payout / Bill Inflation'
            WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 1.8 AND 2.2 THEN 'Likely IT-TDS (2%) or GST-TDS (2%)'
            WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 3.7 AND 4.3 THEN 'Likely Combined IT-TDS (2%) + GST-TDS (2%)'
            WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 0.8 AND 1.2 THEN 'Likely Labour Welfare Cess (1%) or IT-TDS (1%)'
            WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 4.7 AND 5.3 THEN 'Likely Combined TDS (4%) + Labour Cess (1%)'
            ELSE 'Statutory Deduction / Recovery / Retained Drawal'
        END AS "Likely Cause",
        _tx_count AS "POL Transaction Count",
        _benef_count AS "Beneficiary Count",
        CASE 
            WHEN _pol_total_num > _vlc_amt_num THEN 'CRITICAL REVIEW'
            WHEN abs(_vlc_amt_num - _pol_total_num) >= 100000 THEN 'HIGH REVIEW'
            ELSE 'MEDIUM / REVIEW'
        END AS "Risk Level",
        CASE 
            WHEN _pol_total_num > _vlc_amt_num THEN 
                'CRITICAL: POL electronic payout exceeds Treasury passed voucher by Rs. ' || printf('%,.2f', _pol_total_num - _vlc_amt_num) || '. Verify bank scroll and token approval.'
            ELSE 
                'Treasury deduction/difference of Rs. ' || printf('%,.2f', _vlc_amt_num - _pol_total_num) || ' (' || printf('%.2f', abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0) || '% of voucher amount).'
        END AS "Audit Observation"
    FROM vch_grouped
    WHERE {diff_filter}
    ORDER BY abs(_vlc_amt_num - _pol_total_num) DESC;
    """
    con.execute(sql_summary)

    flagged_df = con.execute("SELECT * FROM vch_reconciliation_summary;").df()
    if not flagged_df.empty and "DDO Code" in flagged_df.columns:
        import ddo_helper
        flagged_df["DDO Name"] = flagged_df["DDO Code"].apply(ddo_helper.get_ddo_name)
        cols = list(flagged_df.columns)
        if "DDO Name" in cols:
            cols.remove("DDO Name")
            idx = cols.index("DDO Code") + 1
            cols.insert(idx, "DDO Name")
            flagged_df = flagged_df[cols]

    # 3. Build Detail Table: all raw POL transactions for the mismatched vouchers
    if not flagged_df.empty:
        sql_detail = f"""
        CREATE TEMP TABLE vch_reconciliation_detail AS
        SELECT 
            s."Voucher Number",
            p.*,
            s."VLC Voucher Amount (Rs)",
            s."POL Total Disbursed (Rs)",
            s."Difference (VLC - POL) (Rs)",
            s."Discrepancy Type",
            s."Likely Cause",
            s."Risk Level",
            s."Audit Observation"
        FROM {source_ref} p
        INNER JOIN vch_reconciliation_summary s 
            ON trim(CAST(p."{c_vch}" AS VARCHAR)) = s."Voucher Number"
        ORDER BY abs(s."Difference (VLC - POL) (Rs)") DESC, {amt_clean_p_expr} DESC;
        """
        con.execute(sql_detail)
        detail_df = con.execute("SELECT * FROM vch_reconciliation_detail;").df()
    else:
        detail_df = pd.DataFrame()

    total_cases = len(flagged_df)
    detail_rows = len(detail_df)
    total_amount = float(flagged_df["Difference (VLC - POL) (Rs)"].abs().sum()) if not flagged_df.empty else 0.0
    unique_vouchers = total_cases
    unique_accounts = int(flagged_df["Beneficiary Count"].sum()) if not flagged_df.empty else 0

    return {
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": total_cases,
        "detail_rows": detail_rows,
        "unique_accounts": unique_accounts,
        "unique_vouchers": unique_vouchers,
        "total_amount": total_amount,
        "error": None
    }


def run_analysis(db_name: str, table_name: str, custom_params: dict = None) -> dict:
    """
    Executes Check 34: VLC vs. POL Amount Reconciliation.
    Direct vectorized DuckDB SQLite engine with zero-disk SQLite VIEW and DataFrame fallback.
    """
    if isinstance(db_name, str) and os.path.isfile(db_name):
        con = None
        try:
            import sqlite3
            try:
                conn_clean = sqlite3.connect(db_name, timeout=15.0)
                for obj_name in ["flag_34_summary", "flag_34_detail"]:
                    try:
                        row_chk = conn_clean.execute("SELECT type FROM sqlite_master WHERE name = ?", (obj_name,)).fetchone()
                        if row_chk and row_chk[0]:
                            conn_clean.execute(f'DROP {row_chk[0].upper()} IF EXISTS "{obj_name}"')
                    except Exception:
                        pass
                conn_clean.commit()
                conn_clean.close()
            except Exception:
                pass

            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_columns(table_cols)
            if cols is None:
                return {"error": "Required columns (Voucher Number, Amount Paid) not found in database."}

            c_vch = cols["voucher"]
            c_amt = cols["amount"]
            c_acc = cols.get("account")
            c_name = cols.get("name")
            c_date = cols.get("date")
            c_ddo = cols.get("ddo")
            c_vlc_vch = cols.get("vlc_voucher")
            c_vlc_amt = cols.get("vlc_amount")
            c_vlc_mh = cols.get("vlc_mh")
            c_vlc_dh = cols.get("vlc_dh")
            c_vlc_ddo = cols.get("vlc_ddo")
            c_bt = cols.get("bill_type")

            params = custom_params or {}
            min_diff = float(params.get("min_difference", 1.0))
            disc_type = str(params.get("discrepancy_type", "all")).strip().lower()

            if not c_vlc_amt:
                return {
                    "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                    "total_cases": 0, "detail_rows": 0, "unique_accounts": 0,
                    "unique_vouchers": 0, "total_amount": 0.0,
                    "error": "VLC_AMOUNT column not found in database. Please link VLC data first."
                }

            acc_expr = f'COALESCE(NULLIF(trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), \'[\\s\\-]+\', \'\', \'g\'), \'\\.0$\', \'\')), \'\'), \'UNKNOWN_ACC\')' if c_acc else "'UNKNOWN_ACC'"
            name_expr = f'COALESCE(trim(CAST("{c_name}" AS VARCHAR)), \'\')' if c_name else "''"
            ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
            date_expr = f'CAST("{c_date}" AS VARCHAR)' if c_date else "''"
            vlc_vch_expr = f'COALESCE(trim(CAST("{c_vlc_vch}" AS VARCHAR)), split_part("{c_vch}", \'/\', 4))' if c_vlc_vch else f'split_part("{c_vch}", \'/\', 4)'
            vlc_mh_expr = f'COALESCE(trim(CAST("{c_vlc_mh}" AS VARCHAR)), split_part("{c_vch}", \'/\', 2))' if c_vlc_mh else f'split_part("{c_vch}", \'/\', 2)'
            bt_expr = f'COALESCE(trim(CAST("{c_bt}" AS VARCHAR)), \'\')' if c_bt else "''"

            excl_filter = ""
            try:
                import settings_manager
                if settings_manager.get_setting("global_exclusions", "enabled", True):
                    raw_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords", [])
                    clean_kws = [re.escape(str(k).strip()) for k in raw_kws if str(k).strip()]
                    if clean_kws and c_name:
                        regex_pattern = "(?i)(" + "|".join(clean_kws) + ")"
                        excl_filter = f"""
                        AND NOT regexp_matches(CAST("{c_name}" AS VARCHAR), $${regex_pattern}$$)
                        """
            except Exception as e_excl:
                pass

            if disc_type == "excess_pol":
                diff_filter = f"(_pol_total_num - _vlc_amt_num) >= {min_diff}"
            elif disc_type == "treasury_deduction":
                diff_filter = f"(_vlc_amt_num - _pol_total_num) >= {min_diff}"
            else:
                diff_filter = f"abs(_vlc_amt_num - _pol_total_num) >= {min_diff}"

            amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)
            vlc_amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_vlc_amt)

            summary_sql = f"""
            CREATE OR REPLACE TABLE sqldb.flag_34_summary AS
            WITH vch_grouped AS (
                SELECT 
                    trim(CAST("{c_vch}" AS VARCHAR)) AS _vch_num,
                    arbitrary({vlc_vch_expr}) AS _vlc_vou_no,
                    arbitrary({vlc_mh_expr}) AS _major_head,
                    arbitrary({ddo_expr}) AS _ddo_code,
                    arbitrary({date_expr}) AS _payment_date,
                    arbitrary({bt_expr}) AS _bill_type,
                    MAX({vlc_amt_clean_expr}) AS _vlc_amt_num,
                    round(SUM({amt_clean_expr}), 2) AS _pol_total_num,
                    count(*) AS _tx_count,
                    count(DISTINCT {acc_expr}) AS _benef_count
                FROM sqldb."{table_name}"
                WHERE "{c_vch}" IS NOT NULL 
                  AND trim(CAST("{c_vch}" AS VARCHAR)) != ''
                  AND lower(trim(CAST("{c_vch}" AS VARCHAR))) != 'nan'
                  AND "{c_vlc_amt}" IS NOT NULL
                  AND {vlc_amt_clean_expr} > 0
                  {excl_filter}
                GROUP BY trim(CAST("{c_vch}" AS VARCHAR))
            )
            SELECT 
                _vch_num AS "Voucher Number",
                _vlc_vou_no AS "VLC Voucher No",
                _major_head AS "Major Head",
                _ddo_code AS "DDO Code",
                _payment_date AS "Payment Date",
                _bill_type AS "Bill Type",
                round(_vlc_amt_num, 2) AS "VLC Voucher Amount (Rs)",
                round(_pol_total_num, 2) AS "POL Total Disbursed (Rs)",
                round((_vlc_amt_num - _pol_total_num), 2) AS "Difference (VLC - POL) (Rs)",
                round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 2) AS "Variance %",
                CASE 
                    WHEN _pol_total_num > _vlc_amt_num THEN 'EXCESS_POL_DISBURSEMENT (POL > VLC)'
                    WHEN _vlc_amt_num > _pol_total_num THEN 'TREASURY_DEDUCTION_OR_SHORTFALL (VLC > POL)'
                    ELSE 'RECONCILED'
                END AS "Discrepancy Type",
                CASE 
                    WHEN _pol_total_num > _vlc_amt_num THEN 'Unauthorized Electronic Payout / Bill Inflation'
                    WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 1.8 AND 2.2 THEN 'Likely IT-TDS (2%) or GST-TDS (2%)'
                    WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 3.7 AND 4.3 THEN 'Likely Combined IT-TDS (2%) + GST-TDS (2%)'
                    WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 0.8 AND 1.2 THEN 'Likely Labour Welfare Cess (1%) or IT-TDS (1%)'
                    WHEN round(abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0, 1) BETWEEN 4.7 AND 5.3 THEN 'Likely Combined TDS (4%) + Labour Cess (1%)'
                    ELSE 'Statutory Deduction / Recovery / Retained Drawal'
                END AS "Likely Cause",
                _tx_count AS "POL Transaction Count",
                _benef_count AS "Beneficiary Count",
                CASE 
                    WHEN _pol_total_num > _vlc_amt_num THEN 'CRITICAL REVIEW'
                    WHEN abs(_vlc_amt_num - _pol_total_num) >= 100000 THEN 'HIGH REVIEW'
                    ELSE 'MEDIUM / REVIEW'
                END AS "Risk Level",
                CASE 
                    WHEN _pol_total_num > _vlc_amt_num THEN 
                        'CRITICAL: POL electronic payout exceeds Treasury passed voucher by Rs. ' || printf('%,.2f', _pol_total_num - _vlc_amt_num) || '. Verify bank scroll and token approval.'
                    ELSE 
                        'Treasury deduction/difference of Rs. ' || printf('%,.2f', _vlc_amt_num - _pol_total_num) || ' (' || printf('%.2f', abs(_vlc_amt_num - _pol_total_num) / NULLIF(_vlc_amt_num, 0) * 100.0) || '% of voucher amount).'
                END AS "Audit Observation"
            FROM vch_grouped
            WHERE {diff_filter}
            ORDER BY abs(_vlc_amt_num - _pol_total_num) DESC;
            """
            con.execute(summary_sql)

            preview_df = con.execute("SELECT * FROM sqldb.flag_34_summary LIMIT 2500;").df()
            stats_row = con.execute('''
                SELECT 
                    count(*),
                    sum("POL Transaction Count"),
                    sum("Beneficiary Count"),
                    round(sum(abs("Difference (VLC - POL) (Rs)")), 2)
                FROM sqldb.flag_34_summary;
            ''').fetchone()
            if stats_row and stats_row[0] > 0:
                # DuckDB creates physical detail table with ultra-fast SIMD vectorized hash join (<0.1s)
                con.execute(f"""
                CREATE OR REPLACE TABLE sqldb.flag_34_detail AS
                SELECT 
                    row_number() OVER () AS rowid,
                    t.*,
                    s."VLC Voucher Amount (Rs)",
                    s."POL Total Disbursed (Rs)",
                    s."Difference (VLC - POL) (Rs)",
                    s."Discrepancy Type",
                    s."Likely Cause",
                    s."Risk Level",
                    s."Audit Observation"
                FROM sqldb.flag_34_summary s
                JOIN sqldb."{table_name}" t 
                  ON trim(CAST(t."{c_vch}" AS VARCHAR)) = trim(CAST(s."Voucher Number" AS VARCHAR));
                """)
            else:
                con.execute(f"""
                CREATE OR REPLACE TABLE sqldb.flag_34_detail AS
                SELECT row_number() OVER () AS rowid, t.*, 0.0 AS "Difference (VLC - POL) (Rs)"
                FROM sqldb."{table_name}" t LIMIT 0;
                """)
            con.close()
            con = None

            if stats_row and stats_row[0] > 0:
                total_cases = int(stats_row[0])
                total_detail_rows = int(stats_row[1] or 0)
                unique_accounts = int(stats_row[2] or 0)
                total_amount = float(stats_row[3] or 0.0)

                conn_sq = sqlite3.connect(db_name, timeout=30.0)
                cur_sq = conn_sq.cursor()
                try:
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_34_summary_vch" ON "flag_34_summary"("Voucher Number");')
                    cur_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_pol_vch_{table_name}" ON "{table_name}"("{c_vch}");')
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_34_detail_vch" ON "flag_34_detail"("Voucher Number");')
                    conn_sq.commit()
                except Exception:
                    pass
                finally:
                    conn_sq.close()

                if not preview_df.empty and "DDO Code" in preview_df.columns:
                    try:
                        import ddo_helper
                        preview_df["DDO Name"] = preview_df["DDO Code"].apply(ddo_helper.get_ddo_name)
                        cols_p = list(preview_df.columns)
                        if "DDO Name" in cols_p:
                            cols_p.remove("DDO Name")
                            idx = cols_p.index("DDO Code") + 1
                            cols_p.insert(idx, "DDO Name")
                            preview_df = preview_df[cols_p]
                    except Exception:
                        pass

                return {
                    "flagged_df": preview_df,
                    "detail_df": None,
                    "has_detail": True,
                    "total_cases": total_cases,
                    "detail_rows": total_detail_rows,
                    "total_detail_rows": total_detail_rows,
                    "unique_accounts": unique_accounts,
                    "unique_vouchers": total_cases,
                    "total_amount": total_amount,
                    "error": None
                }
            else:
                return {
                    "flagged_df": pd.DataFrame(),
                    "detail_df": None,
                    "has_detail": False,
                    "total_cases": 0,
                    "detail_rows": 0,
                    "total_detail_rows": 0,
                    "unique_accounts": 0,
                    "unique_vouchers": 0,
                    "total_amount": 0.0,
                    "error": None
                }
        except Exception as e:
            pass
        finally:
            if con is not None:
                try: con.close()
                except Exception: pass
                con = None

    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name, apply_exclusions=True)
        if df is None or df.empty:
            return {
                "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                "total_cases": 0, "detail_rows": 0, "unique_accounts": 0,
                "unique_vouchers": 0, "total_amount": 0.0, "error": None
            }

        con = None
        try:
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.register("df_source", df)
            cols = _resolve_columns(list(df.columns))
            if cols is None:
                return {"error": "Required columns (Voucher Number, Amount Paid) not found in database."}

            res = _run_duckdb_flag_34(con, "df_source", cols, custom_params)
            return res
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
    except Exception as e:
        return {"error": f"Check 34 failed: {str(e)}"}
