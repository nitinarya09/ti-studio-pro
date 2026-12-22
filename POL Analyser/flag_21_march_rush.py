# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Flag 21: March Rush & Year-End Spending Spike Detection
Audit Objective (GFR Rule 290):
Rush of expenditure, particularly in the closing months and final week of the financial year
(March 25-31), is regarded as a serious financial irregularity. This module identifies DDOs
and Major Heads exhibiting abnormal expenditure spikes in late March compared to their
rest-of-year disbursement pattern.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np
import exclusion_helper

RULE_ID = "GFR-290"
RULE_NAME = "March Rush & Year-End Spending Spike Detection"
RULE_SHORT_NAME = "March Rush (GFR 290)"


def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {
        re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', str(c).strip().lower()).strip('_'): c
        for c in df_columns
    }

    targets = {
        "amount": ["amount_paid", "amountpaid", "amount", "amt_paid", "net_amount", "vlc_amount"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "date", "pay_date"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "vlc_vou_no", "voucher"],
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "account"],
        "name": ["party_name", "partyname", "beneficiary_name", "name"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"],
        "major_head": ["vlc_sec_mhcd", "major_head", "majorhead", "mh"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for cand in candidates:
            if cand in norm_map:
                resolved[key] = norm_map[cand]
                break

    if "amount" not in resolved or "date" not in resolved:
        return None
    return resolved


def _run_duckdb_march_rush(con, source_ref: str, cols: dict, custom_params: dict = None) -> dict:
    c_amt = cols["amount"]
    c_date = cols["date"]
    c_ddo = cols.get("ddo")
    c_vch = cols.get("voucher")
    c_acc = cols.get("account")
    c_name = cols.get("name")
    c_bt = cols.get("bill_type")
    c_mh = cols.get("major_head")

    params = custom_params or {}
    rush_start_day = int(params.get("rush_start_day", 25))
    min_rush_amount = float(params.get("min_rush_amount", 100000.0))
    rush_pct_threshold = float(params.get("rush_pct_threshold", 25.0))
    exclude_pay_bills = params.get("exclude_pay_bills", True)
    if isinstance(exclude_pay_bills, str):
        exclude_pay_bills = exclude_pay_bills.strip().lower() in ("true", "1", "yes")

    # DDO expression
    ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
    vch_expr = f'CAST("{c_vch}" AS VARCHAR)' if c_vch else "CAST(row_number() OVER() AS VARCHAR)"
    acc_expr = f'CAST("{c_acc}" AS VARCHAR)' if c_acc else "''"
    name_expr = f'CAST("{c_name}" AS VARCHAR)' if c_name else "''"
    mh_expr = f'COALESCE(NULLIF(trim(CAST("{c_mh}" AS VARCHAR)), \'\'), \'\')' if c_mh else "''"

    # Bill type filter clause
    bt_clause = ""
    if exclude_pay_bills and c_bt:
        bt_clause = f"""
        AND (
            "{c_bt}" IS NULL 
            OR NOT (
                lower(trim(CAST("{c_bt}" AS VARCHAR))) LIKE 'pay bill%' 
                OR lower(trim(CAST("{c_bt}" AS VARCHAR))) LIKE 'pay bil%'
                OR lower(trim(CAST("{c_bt}" AS VARCHAR))) LIKE 'वेतन%'
            )
        )
        """

    con.execute("DROP TABLE IF EXISTS parsed_tx;")
    con.execute("DROP TABLE IF EXISTS ddo_annual_stats;")
    con.execute("DROP TABLE IF EXISTS march_rush_flagged;")
    con.execute("DROP TABLE IF EXISTS march_rush_detail;")

    excl_filter = ""
    try:
        excl_filter = exclusion_helper.apply_duckdb_exclusions(con, source_ref, c_acc, c_name)
    except Exception as _e_excl:
        print(f"[flag_21] Exclusion filter notice: {_e_excl}")

    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)

    sql_prep = f"""
    CREATE TEMP TABLE parsed_tx AS
    SELECT 
        *,
        {amt_clean_expr} AS _amt,
        {ddo_expr} AS _ddo,
        {vch_expr} AS _vch,
        {acc_expr} AS _acc,
        {name_expr} AS _name,
        {mh_expr} AS _mh,
        COALESCE(
            TRY_STRPTIME(CAST("{c_date}" AS VARCHAR), '%d/%m/%Y'),
            TRY_STRPTIME(CAST("{c_date}" AS VARCHAR), '%d-%m-%Y'),
            TRY_STRPTIME(CAST("{c_date}" AS VARCHAR), '%Y-%m-%d'),
            TRY_STRPTIME(CAST("{c_date}" AS VARCHAR), '%d.%m.%Y'),
            TRY_CAST(CAST("{c_date}" AS VARCHAR) AS DATE)
        ) AS _p_date
    FROM {source_ref}
    WHERE "{c_amt}" IS NOT NULL 
      AND {amt_clean_expr} > 0
      AND "{c_date}" IS NOT NULL
      {bt_clause}
      {excl_filter};
    """
    con.execute(sql_prep)

    sql_agg = f"""
    CREATE TEMP TABLE ddo_annual_stats AS
    SELECT 
        _ddo AS "DDO Code",
        count(DISTINCT _vch) AS "Total Vouchers (Year)",
        round(sum(_amt), 2) AS "Annual Expenditure (Rs)",
        
        -- March Month total
        count(DISTINCT CASE WHEN month(_p_date) = 3 THEN _vch ELSE NULL END) AS "March Vouchers",
        round(COALESCE(sum(CASE WHEN month(_p_date) = 3 THEN _amt ELSE 0 END), 0), 2) AS "March Expenditure (Rs)",
        
        -- March Rush (March 25-31)
        count(DISTINCT CASE WHEN month(_p_date) = 3 AND day(_p_date) >= {rush_start_day} THEN _vch ELSE NULL END) AS "Rush Vouchers",
        round(COALESCE(sum(CASE WHEN month(_p_date) = 3 AND day(_p_date) >= {rush_start_day} THEN _amt ELSE 0 END), 0), 2) AS "March Rush Amount (Rs)",
        
        -- Rest of Year (Apr-Feb)
        round(COALESCE(sum(CASE WHEN month(_p_date) != 3 THEN _amt ELSE 0 END), 0), 2) AS "Apr-Feb Expenditure (Rs)"
    FROM parsed_tx
    WHERE _p_date IS NOT NULL
    GROUP BY _ddo
    HAVING sum(CASE WHEN month(_p_date) = 3 AND day(_p_date) >= {rush_start_day} THEN _amt ELSE 0 END) >= {min_rush_amount};
    """
    con.execute(sql_agg)

    sql_flagged = f"""
    CREATE TEMP TABLE march_rush_flagged AS
    SELECT 
        "DDO Code",
        "March Rush Amount (Rs)",
        "March Expenditure (Rs)",
        "Annual Expenditure (Rs)",
        round(("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0), 2) AS "Rush Share (%)",
        round(("March Expenditure (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0), 2) AS "March Share (%)",
        "Rush Vouchers",
        "March Vouchers",
        "Total Vouchers (Year)",
        CASE 
            WHEN ("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0) >= 50.0 AND "March Rush Amount (Rs)" >= 2500000 THEN 'CRITICAL'
            WHEN ("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0) >= 30.0 OR "March Rush Amount (Rs)" >= 1000000 THEN 'HIGH'
            WHEN ("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0) >= {rush_pct_threshold} THEN 'MEDIUM'
            ELSE 'LOW'
        END AS "Risk Level",
        'Expenditure of Rs. ' || printf('%,.2f', "March Rush Amount (Rs)") || ' occurred in final week of March (' ||
        round(("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0), 1) || '% of total annual spending). Potential lapse avoidance under GFR 290.' AS "Audit Observation"
    FROM ddo_annual_stats
    WHERE (("March Rush Amount (Rs)" * 100.0) / NULLIF("Annual Expenditure (Rs)", 0)) >= {rush_pct_threshold}
    ORDER BY "March Rush Amount (Rs)" DESC;
    """
    con.execute(sql_flagged)
    flagged_df = con.execute("SELECT * FROM march_rush_flagged;").df()
    if not flagged_df.empty and "DDO Code" in flagged_df.columns:
        import ddo_helper
        flagged_df["DDO Name"] = flagged_df["DDO Code"].apply(ddo_helper.get_ddo_name)
        flagged_cols = list(flagged_df.columns)
        if "DDO Name" in flagged_cols:
            flagged_cols.remove("DDO Name")
            idx = flagged_cols.index("DDO Code") + 1
            flagged_cols.insert(idx, "DDO Name")
            flagged_df = flagged_df[flagged_cols]

    # Detail table: Extract individual transactions during the March Rush period for flagged DDOs
    if not flagged_df.empty:
        sql_detail = f"""
        CREATE TEMP TABLE march_rush_detail AS
        SELECT 
            t.*,
            f."Risk Level" AS "DDO Risk Level",
            f."Rush Share (%)" AS "DDO Rush Share (%)"
        FROM parsed_tx t
        JOIN march_rush_flagged f ON t._ddo = f."DDO Code"
        WHERE month(t._p_date) = 3 
          AND day(t._p_date) >= {rush_start_day}
        ORDER BY t._amt DESC;
        """
        con.execute(sql_detail)
        detail_df = con.execute("SELECT * FROM march_rush_detail;").df()
        if not detail_df.empty and "_ddo" in detail_df.columns:
            import ddo_helper
            detail_df["DDO Code"] = detail_df["_ddo"]
            detail_df["DDO Name"] = detail_df["_ddo"].apply(ddo_helper.get_ddo_name)
        # Clean helper columns
        drop_cols = ["_amt", "_ddo", "_vch", "_acc", "_name", "_mh", "_p_date"]
        detail_df.drop(columns=[c for c in drop_cols if c in detail_df.columns], inplace=True, errors="ignore")
    else:
        detail_df = pd.DataFrame()

    total_cases = len(flagged_df)
    detail_rows = len(detail_df)
    total_amount = float(flagged_df["March Rush Amount (Rs)"].sum()) if not flagged_df.empty else 0.0

    unique_vouchers = int(detail_df[cols["voucher"]].nunique()) if not detail_df.empty and c_vch and cols["voucher"] in detail_df.columns else 0
    unique_accounts = int(detail_df[cols["account"]].nunique()) if not detail_df.empty and c_acc and cols["account"] in detail_df.columns else 0

    return {
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": total_cases,
        "detail_rows": detail_rows,
        "unique_vouchers": unique_vouchers,
        "unique_accounts": unique_accounts,
        "total_amount": total_amount,
        "error": None
    }


def run_analysis(db_name: str, table_name: str, custom_params: dict = None) -> dict:
    """
    Detects March Rush spending spikes (GFR Rule 290).
    Direct vectorized DuckDB execution with DataFrame fallback.
    """
    # 1. Direct SQLite attach via DuckDB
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
                return {"error": "Required columns (Amount Paid, Date of Payment) not found in database."}

            res = _run_duckdb_march_rush(con, f'sqldb."{table_name}"', cols, custom_params)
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

    # 2. DataFrame fallback via merge_logic
    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name, apply_exclusions=True)
        if df is None or df.empty:
            return {
                "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                "total_cases": 0, "detail_rows": 0, "unique_vouchers": 0,
                "unique_accounts": 0, "total_amount": 0.0, "error": None
            }

        con = None
        try:
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.register("df_source", df)
            cols = _resolve_columns(list(df.columns))
            if cols is None:
                return {"error": "Required columns (Amount Paid, Date of Payment) not found in database."}

            res = _run_duckdb_march_rush(con, "df_source", cols, custom_params)
            return res
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
    except Exception as e:
        return {"error": f"March Rush analysis failed: {str(e)}"}
