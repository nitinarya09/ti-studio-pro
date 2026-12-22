# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.3 — Check 23: Near-Duplicate Amount & Numeric Permutation Fraud Detection
Audit Objective:
Detects suspicious numeric permutations and amount doctoring on disbursements with 5 or more
digits (>= Rs. 10,000), where 4 significant digits match.

Fraud Schemes Identified:
1. Trailing Zero Append (10x / 100x Scale Inflation):
   Fraudsters append a '0' (or '00') at the end of an authorized bill amount,
   inflating e.g. Rs. 12,500 into Rs. 1,25,000 or Rs. 70,000 into Rs. 7,00,000.
2. Leading Digit Prepend (Padding Fraud):
   Fraudsters prefix a leading digit (e.g. '1', '2', '5') to pad the bill amount,
   inflating e.g. Rs. 1,20,000 into Rs. 11,20,000 or Rs. 50,000 into Rs. 2,50,000.
3. 4-Digit Significant Base Match with Digit Count Disparity:
   Two payments share the first 4 significant digits (e.g. Rs. 11,868 and Rs. 11,86,020)
   indicating transposition, duplicate split billing, or scale manipulation.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np

RULE_ID = "FORENSIC-PERMUTATION-023"
RULE_NAME = "Near-Duplicate Amount & Numeric Permutation Fraud (5+ Digits, 4-Digit Match)"
RULE_SHORT_NAME = "Check 23: Near-Duplicate Amounts (Permutations)"


def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {
        re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', str(c).strip().lower()).strip('_'): c
        for c in df_columns
    }

    targets = {
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "account"],
        "amount": ["amount_paid", "amountpaid", "amount", "amt_paid", "net_amount"],
        "name": ["party_name", "partyname", "beneficiary_name", "name"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "voucher"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "date"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for cand in candidates:
            if cand in norm_map:
                resolved[key] = norm_map[cand]
                break

    if "account" not in resolved or "amount" not in resolved:
        return None
    return resolved


def _run_duckdb_flag_23(con, source_ref: str, cols: dict, custom_params: dict = None) -> dict:
    c_acc = cols["account"]
    c_amt = cols["amount"]
    c_name = cols.get("name")
    c_vch = cols.get("voucher")
    c_date = cols.get("date")
    c_ddo = cols.get("ddo")
    c_bt = cols.get("bill_type")

    params = custom_params or {}
    min_amount = float(params.get("min_amount", 10000.0))

    acc_expr = f'trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), \'[\\s\\-]+\', \'\', \'g\'), \'\\.0$\', \'\'))'
    name_expr = f'COALESCE(trim(CAST("{c_name}" AS VARCHAR)), \'\')' if c_name else "''"
    vch_expr = f'COALESCE(trim(CAST("{c_vch}" AS VARCHAR)), \'\')' if c_vch else "''"
    ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
    date_expr = f'COALESCE(trim(CAST("{c_date}" AS VARCHAR)), \'\')' if c_date else "''"
    bt_expr = f'COALESCE(trim(CAST("{c_bt}" AS VARCHAR)), \'\')' if c_bt else "''"

    excl_filter = ""
    import exclusion_helper
    try:
        excl_filter = exclusion_helper.apply_duckdb_exclusions(con, source_ref, c_acc, c_name)
    except Exception as e_excl:
        print(f"[FLAG_23] DuckDB exclusion filtering notice: {e_excl}")

    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)
    amt_clean_p_expr = exclusion_helper.duck_clean_amount_expr(c_amt, alias="p")

    con.execute("DROP TABLE IF EXISTS eligible_amts;")
    con.execute("DROP TABLE IF EXISTS permutation_pairs;")
    con.execute("DROP TABLE IF EXISTS permutation_summary;")
    con.execute("DROP TABLE IF EXISTS permutation_detail;")

    # 1. Extract distinct (account, integer_amount) combinations >= min_amount (5+ digits)
    sql_eligible = f"""
    CREATE TEMP TABLE eligible_amts AS
    SELECT 
        {acc_expr} AS _acc,
        TRY_CAST(round({amt_clean_expr}) AS BIGINT) AS _amt_num,
        CAST(TRY_CAST(round({amt_clean_expr}) AS BIGINT) AS VARCHAR) AS _amt_str,
        count(*) AS _tx_count,
        round(sum({amt_clean_expr}), 2) AS _total_spent,
        min({vch_expr}) AS _sample_vch,
        min({date_expr}) AS _sample_date,
        arbitrary({name_expr}) AS _party_name,
        arbitrary({ddo_expr}) AS _ddo_code,
        string_agg(DISTINCT {bt_expr}, '; ') AS _bill_types
    FROM {source_ref}
    WHERE "{c_amt}" IS NOT NULL 
      AND {amt_clean_expr} >= {min_amount}
      AND "{c_acc}" IS NOT NULL 
      AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 6
      AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
      {excl_filter}
    GROUP BY {acc_expr}, TRY_CAST(round({amt_clean_expr}) AS BIGINT);
    """
    con.execute(sql_eligible)

    # 2. Join distinct amounts on the same account to detect permutations
    sql_pairs = f"""
    CREATE TEMP TABLE permutation_pairs AS
    SELECT 
        a._acc AS "Account Number",
        a._ddo_code AS "DDO Code",
        COALESCE(NULLIF(a._party_name, ''), b._party_name) AS "Beneficiary / Party Name",
        a._amt_num AS "Base Amount (Rs)",
        b._amt_num AS "Inflated / Permuted Amount (Rs)",
        round(b._amt_num * 1.0 / a._amt_num, 2) AS "Scale Ratio",
        CASE 
            WHEN b._amt_str = a._amt_str || '0' THEN 'Trailing Zero (10x Inflation)'
            WHEN b._amt_str = a._amt_str || '00' THEN 'Trailing Double-Zero (100x Inflation)'
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 2) = a._amt_str THEN 'Leading Digit ' || substr(b._amt_str, 1, 1) || ' Prepended'
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 1, length(a._amt_str)) = a._amt_str THEN 'Trailing Digit ' || substr(b._amt_str, -1) || ' Appended'
            WHEN instr(b._amt_str, a._amt_str) > 0 THEN 'Consecutive ' || length(a._amt_str) || '-Digit Core Match'
            WHEN length(a._amt_str) >= 4 AND substr(b._amt_str, 1, 4) = substr(a._amt_str, 1, 4) THEN '4-Digit Prefix Match (' || substr(a._amt_str, 1, 4) || ')'
            ELSE 'Numeric Permutation'
        END AS "Fraud Pattern Detected",
        CASE 
            WHEN b._amt_str = a._amt_str || '0' THEN 'Appended 0 (+10x)'
            WHEN b._amt_str = a._amt_str || '00' THEN 'Appended 00 (+100x)'
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 2) = a._amt_str THEN 'Prepended ' || substr(b._amt_str, 1, 1)
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 1, length(a._amt_str)) = a._amt_str THEN 'Appended ' || substr(b._amt_str, -1)
            WHEN instr(b._amt_str, a._amt_str) > 0 THEN 'Embedded consecutive ' || length(a._amt_str) || ' digits'
            WHEN length(a._amt_str) >= 4 AND substr(b._amt_str, 1, 4) = substr(a._amt_str, 1, 4) THEN 'Prefix ' || substr(a._amt_str, 1, 4) || ' with ' || printf('%.1f', b._amt_num * 1.0 / a._amt_num) || 'x inflation'
            ELSE 'Digits Permuted'
        END AS "Pattern Details",
        a._sample_vch AS "Base Voucher",
        b._sample_vch AS "Permuted Voucher",
        a._sample_date AS "Base Payment Date",
        b._sample_date AS "Permuted Payment Date",
        CASE 
            WHEN b._amt_str = a._amt_str || '0' OR b._amt_str = a._amt_str || '00' OR (b._amt_num * 1.0 / a._amt_num) >= 5.0 THEN 'CRITICAL REVIEW'
            ELSE 'HIGH REVIEW'
        END AS "Risk Level",
        CASE 
            WHEN b._amt_str = a._amt_str || '0' THEN 
                'CRITICAL: Exactly 10x inflation detected. Base Rs. ' || printf('%,d', a._amt_num) || ' appears alongside inflated Rs. ' || printf('%,d', b._amt_num) || ' (trailing zero added).'
            WHEN b._amt_str = a._amt_str || '00' THEN 
                'CRITICAL: Exactly 100x inflation detected. Base Rs. ' || printf('%,d', a._amt_num) || ' appears alongside inflated Rs. ' || printf('%,d', b._amt_num) || ' (double zero added).'
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 2) = a._amt_str THEN 
                'Leading digit ' || substr(b._amt_str, 1, 1) || ' prepended to amount: Rs. ' || printf('%,d', a._amt_num) || ' padded to Rs. ' || printf('%,d', b._amt_num) || ' (' || printf('%.1f', b._amt_num * 1.0 / a._amt_num) || 'x increase).'
            WHEN length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 1, length(a._amt_str)) = a._amt_str THEN 
                'Trailing digit ' || substr(b._amt_str, -1) || ' appended to amount: Rs. ' || printf('%,d', a._amt_num) || ' padded to Rs. ' || printf('%,d', b._amt_num) || '.'
            WHEN length(a._amt_str) >= 4 AND substr(b._amt_str, 1, 4) = substr(a._amt_str, 1, 4) THEN 
                '4-digit prefix ' || substr(a._amt_str, 1, 4) || ' match: Base Rs. ' || printf('%,d', a._amt_num) || ' appears alongside inflated Rs. ' || printf('%,d', b._amt_num) || ' (' || printf('%.1f', b._amt_num * 1.0 / a._amt_num) || 'x increase).'
            ELSE 
                'Consecutive ' || length(a._amt_str) || '-digit pattern match: Rs. ' || printf('%,d', a._amt_num) || ' appears embedded within Rs. ' || printf('%,d', b._amt_num) || ' disbursed to same account.'
        END AS "Audit Observation"
    FROM eligible_amts a
    JOIN eligible_amts b 
      ON a._acc = b._acc 
     AND a._amt_num < b._amt_num
    WHERE (
        -- 1. Trailing zero scale inflation: e.g. 12500 -> 125000 (+10x) or 12500 -> 1250000 (+100x)
        b._amt_str = a._amt_str || '0'
        OR b._amt_str = a._amt_str || '00'
        -- 2. Leading single digit prepended: e.g. 120000 -> 1120000 or 50000 -> 250000
        OR (length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 2) = a._amt_str)
        -- 3. Trailing single digit appended: e.g. 50000 -> 500008
        OR (length(b._amt_str) = length(a._amt_str) + 1 AND substr(b._amt_str, 1, length(a._amt_str)) = a._amt_str)
        -- 4. Consecutive 4+ digit substring shift: length(a) >= 4 and smaller amount is consecutive substring of larger amount (length diff <= 2)
        OR (length(a._amt_str) >= 4 AND length(b._amt_str) <= length(a._amt_str) + 2 AND instr(b._amt_str, a._amt_str) > 0)
        -- 5. 4-digit prefix match with significant scale increase (ratio >= 5.0 and length diff <= 3)
        OR (length(a._amt_str) >= 4 AND length(b._amt_str) <= length(a._amt_str) + 3 AND substr(b._amt_str, 1, 4) = substr(a._amt_str, 1, 4) AND (b._amt_num * 1.0 / a._amt_num) >= 5.0)
    )
    ORDER BY (b._amt_num - a._amt_num) DESC;
    """
    con.execute(sql_pairs)

    flagged_df = con.execute("SELECT * FROM permutation_pairs;").df()
    if not flagged_df.empty and "DDO Code" in flagged_df.columns:
        import ddo_helper
        flagged_df["DDO Name"] = flagged_df["DDO Code"].apply(ddo_helper.get_ddo_name)
        cols = list(flagged_df.columns)
        if "DDO Name" in cols:
            cols.remove("DDO Name")
            idx = cols.index("DDO Code") + 1
            cols.insert(idx, "DDO Name")
            flagged_df = flagged_df[cols]

    # 3. Build Detail Table: fetch the matching transaction records from source
    if not flagged_df.empty:
        # Collect distinct flagged accounts and amounts to filter detail
        sql_detail = f"""
        CREATE TEMP TABLE permutation_detail AS
        WITH flagged_entities AS (
            SELECT DISTINCT "Account Number" as _acc, "Base Amount (Rs)" as _flag_amt, 'BASE AMOUNT' as _role, "Fraud Pattern Detected" as _pat, "Risk Level" as _risk, "Audit Observation" as _obs
            FROM permutation_pairs
            UNION ALL
            SELECT DISTINCT "Account Number" as _acc, "Inflated / Permuted Amount (Rs)" as _flag_amt, 'INFLATED / PERMUTED' as _role, "Fraud Pattern Detected" as _pat, "Risk Level" as _risk, "Audit Observation" as _obs
            FROM permutation_pairs
        )
        SELECT 
            f._role AS "Permutation Role",
            f._pat AS "Pattern Detected",
            f._risk AS "Risk Level",
            p.*,
            f._obs AS "Audit Observation"
        FROM {source_ref} p
        INNER JOIN flagged_entities f
            ON {acc_expr} = f._acc
           AND TRY_CAST(round({amt_clean_p_expr}) AS BIGINT) = f._flag_amt
        ORDER BY f._acc, {amt_clean_p_expr} DESC;
        """
        con.execute(sql_detail)
        detail_df = con.execute("SELECT * FROM permutation_detail;").df()
    else:
        detail_df = pd.DataFrame()

    total_cases = len(flagged_df)
    detail_rows = len(detail_df)
    total_amount = float(flagged_df["Inflated / Permuted Amount (Rs)"].sum()) if not flagged_df.empty else 0.0
    unique_accounts = int(flagged_df["Account Number"].nunique()) if not flagged_df.empty else 0
    unique_vouchers = int(flagged_df["Base Voucher"].nunique() + flagged_df["Permuted Voucher"].nunique()) if not flagged_df.empty else 0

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
    Executes Check 23: Near-Duplicate Amount & Numeric Permutation Fraud Detection.
    Direct vectorized DuckDB SQLite engine with DataFrame fallback.
    """
    if isinstance(db_name, str) and os.path.isfile(db_name):
        con = None
        try:
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE, READ_ONLY);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_columns(table_cols)
            if cols is None:
                return {"error": "Required columns (Account Number, Amount Paid) not found in database."}

            res = _run_duckdb_flag_23(con, f'sqldb."{table_name}"', cols, custom_params)
            return res
        except Exception as e:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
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
                return {"error": "Required columns (Account Number, Amount Paid) not found in database."}

            res = _run_duckdb_flag_23(con, "df_source", cols, custom_params)
            return res
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
    except Exception as e:
        return {"error": f"Check 23 failed: {str(e)}"}
