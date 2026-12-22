# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Check 32: FVC Labour / Wages Payments
Audit Objective:
Identifies disbursements under Fully Vouched Contingent (FVC) bills or Contingency heads
for Labour / Wages (Detail Head 02 / Mazdoor / Shramik / Samvida / Daily Wages).
Government accounting rules prohibit charging regular employment or unapproved labour
expenditure to contingent bills without specific sanction from the Finance Department.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np
import exclusion_helper

RULE_ID = "FVC-LABOUR-032"
RULE_NAME = "FVC Labour & Wages Payments (Detail Head 02 / Mazdoor Narration)"
RULE_SHORT_NAME = "Check 32: FVC Labour Payments"

DEFAULT_LABOUR_KEYWORDS = [
    "labour", "labor", "mazdoor", "majdoor", "shramik", "wages",
    "मजदूरी", "दैनिक वेतन", "संविदा", "muster roll", "muster", "casual labour",
    "daily wage", "daily wages", "manpower", "sweeper", "chaukidar", "chowkidar", "beldar"
]


def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {
        re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', str(c).strip().lower()).strip('_'): c
        for c in df_columns
    }

    targets = {
        "amount": ["amount_paid", "amountpaid", "amount", "amt_paid", "vlc_amount", "net_amount"],
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "account"],
        "name": ["party_name", "partyname", "beneficiary_name", "name"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "vlc_vou_no", "voucher"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "date"],
        "month": ["vlc_month", "month"],
        "year": ["vlc_year", "year"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo"],
        "detail_head": ["vlc_dhcd", "detail_head", "detail_head_code", "dhcd", "dh"],
        "major_head": ["vlc_sec_mhcd", "major_head", "majorhead", "mh"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for cand in candidates:
            if cand in norm_map:
                resolved[key] = norm_map[cand]
                break

    if "amount" not in resolved or "account" not in resolved:
        return None
    return resolved


def _run_duckdb_flag_32(con, source_ref: str, cols: dict, custom_params: dict = None) -> dict:
    c_amt = cols["amount"]
    c_acc = cols["account"]
    c_name = cols.get("name")
    c_vch = cols.get("voucher")
    c_bt = cols.get("bill_type")
    c_date = cols.get("date")
    c_month = cols.get("month")
    c_year = cols.get("year")
    c_ddo = cols.get("ddo")
    c_dh = cols.get("detail_head")
    c_mh = cols.get("major_head")

    params = custom_params or {}
    min_amount = float(params.get("min_amount", 0.0))
    # Canonical Check 32 rule: Financial Year cumulative total > Rs. 2,00,000 per account
    fy_threshold = float(params.get("fy_threshold", 200000.0))
    try:
        import settings_manager
        if "fy_threshold" not in params:
            saved_ft = settings_manager.get_setting("flag_32", "fy_threshold")
            if saved_ft not in (None, ""):
                fy_threshold = float(saved_ft)
    except Exception:
        pass
    user_kws = params.get("keywords")
    if user_kws:
        if isinstance(user_kws, str):
            kw_list = [k.strip().lower() for k in user_kws.split(",") if k.strip()]
        elif isinstance(user_kws, (list, set)):
            kw_list = [str(k).strip().lower() for k in user_kws if str(k).strip()]
        else:
            kw_list = DEFAULT_LABOUR_KEYWORDS
    else:
        kw_list = DEFAULT_LABOUR_KEYWORDS

    clean_kws = [re.escape(k) for k in kw_list if k]
    regex_kw = "(?i)(" + "|".join(clean_kws) + ")"

    # DDO / Voucher / Name expressions
    ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
    vch_expr = f'CAST("{c_vch}" AS VARCHAR)' if c_vch else "CAST(row_number() OVER() AS VARCHAR)"
    name_expr = f'COALESCE(trim(CAST("{c_name}" AS VARCHAR)), \'\')' if c_name else "''"
    bt_expr = f'COALESCE(trim(CAST("{c_bt}" AS VARCHAR)), \'\')' if c_bt else "''"
    dh_expr = f'COALESCE(trim(CAST("{c_dh}" AS VARCHAR)), \'\')' if c_dh else "''"
    dt_expr = f'CAST("{c_date}" AS VARCHAR)' if c_date else "''"

    # Matching conditions:
    # 1. VLC Detail Head is the wages head "02" (and its sub-heads such as 0201 / 02.001).
    #    The match is anchored: 102, 1202, 2202 and 2002 are NOT wages heads.
    # 2. Or Bill Type indicates FVC/Contingent and Name/Narration matches Labour keyword
    cond_dh = (
        f"({dh_expr} IN ('02', '2', '002') "
        f"OR regexp_matches({dh_expr}, '^(0*2[.][0-9]+|02[0-9]{{2}})$'))"
    )
    cond_kw = f"regexp_matches({name_expr}, $${regex_kw}$$)"
    cond_fvc = f"(lower({bt_expr}) LIKE '%fvc%' OR lower({bt_expr}) LIKE '%contingent%' OR lower({bt_expr}) LIKE '%fully vouched%')"

    match_filter = f"""
    (
        {cond_dh}
        OR ({cond_fvc} AND {cond_kw})
    )
    """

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
        print(f"[FLAG_32] DuckDB exclusion filtering notice: {e_excl}")

    # Financial Year expression (April–March rule) from Month/Year or Date_Of_Payment
    if c_month and c_year:
        _m_expr = f"""TRY_CAST(regexp_extract(CAST("{c_month}" AS VARCHAR), '(\\d+)', 1) AS INTEGER)"""
        _y_raw = f"""CAST("{c_year}" AS VARCHAR)"""
        _y_expr = f"""CASE
            WHEN regexp_matches({_y_raw}, '^\\d{{4}}-\\d{{2}}$') THEN TRY_CAST(substr({_y_raw}, 1, 4) AS INTEGER)
            ELSE TRY_CAST(regexp_extract({_y_raw}, '(\\d{{4}})', 1) AS INTEGER)
        END"""
        fy_my_expr = f"""CASE
            WHEN regexp_matches(trim({_y_raw}), '^\\d{{4}}-\\d{{2}}$') THEN 'FY ' || trim({_y_raw})
            WHEN {_m_expr} BETWEEN 1 AND 3 AND {_y_expr} BETWEEN 1990 AND 2100 THEN 'FY ' || ({_y_expr} - 1) || '-' || lpad(CAST(({_y_expr}) % 100 AS VARCHAR), 2, '0')
            WHEN {_m_expr} BETWEEN 4 AND 12 AND {_y_expr} BETWEEN 1990 AND 2100 THEN 'FY ' || {_y_expr} || '-' || lpad(CAST(({_y_expr} + 1) % 100 AS VARCHAR), 2, '0')
            ELSE NULL
        END"""
    else:
        fy_my_expr = "NULL"

    if c_date:
        _dt_parsed = f"""COALESCE(
            TRY_STRPTIME(trim(CAST("{c_date}" AS VARCHAR)), '%d/%m/%Y'),
            TRY_STRPTIME(trim(CAST("{c_date}" AS VARCHAR)), '%Y-%m-%d'),
            TRY_STRPTIME(trim(CAST("{c_date}" AS VARCHAR)), '%d-%m-%Y')
        )"""
        fy_dt_expr = f"""CASE
            WHEN {_dt_parsed} IS NOT NULL AND month({_dt_parsed}) BETWEEN 1 AND 3
                THEN 'FY ' || (year({_dt_parsed}) - 1) || '-' || lpad(CAST(year({_dt_parsed}) % 100 AS VARCHAR), 2, '0')
            WHEN {_dt_parsed} IS NOT NULL AND month({_dt_parsed}) BETWEEN 4 AND 12
                THEN 'FY ' || year({_dt_parsed}) || '-' || lpad(CAST((year({_dt_parsed}) + 1) % 100 AS VARCHAR), 2, '0')
            ELSE NULL
        END"""
    else:
        fy_dt_expr = "NULL"

    fy_expr = f"COALESCE({fy_my_expr}, {fy_dt_expr}, 'Unknown FY')"

    con.execute("DROP TABLE IF EXISTS eligible_labour;")
    con.execute("DROP TABLE IF EXISTS labour_summary;")
    con.execute("DROP TABLE IF EXISTS labour_detail;")

    acc_clean_expr = exclusion_helper.duck_clean_acc_expr(c_acc)
    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)

    sql_eligible = f"""
    CREATE TEMP TABLE eligible_labour AS
    SELECT 
        *,
        {acc_clean_expr} AS _acc_norm,
        {amt_clean_expr} AS _amt_num,
        {name_expr} AS _party_name,
        {ddo_expr} AS _ddo_norm,
        {vch_expr} AS _vch_norm,
        {bt_expr} AS _bt_norm,
        {dh_expr} AS _dh_norm,
        {dt_expr} AS _dt_norm,
        {fy_expr} AS _fy_norm,
        CASE 
            WHEN {cond_dh} AND {cond_fvc} THEN 'VLC DH 02 under FVC Bill'
            WHEN {cond_dh} THEN 'VLC Detail Head 02 (Wages)'
            WHEN {cond_fvc} AND {cond_kw} THEN 'FVC Bill with Labour Keyword'
            ELSE 'Labour Keyword in Narration/Party'
        END AS "Detection Reason"
    FROM {source_ref}
    WHERE "{c_amt}" IS NOT NULL 
      AND {amt_clean_expr} >= {min_amount}
      AND "{c_acc}" IS NOT NULL 
      AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 4
      AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
      {excl_filter}
      AND {match_filter};
    """
    con.execute(sql_eligible)

    # Summary: Group by (Financial Year, Account Number) exceeding cumulative threshold (> Rs. 2,00,000)
    sql_summary = f"""
    CREATE TEMP TABLE labour_summary AS
    SELECT 
        _fy_norm AS "Financial Year",
        _acc_norm AS "Account Number",
        arbitrary(_ddo_norm) AS "DDO Code",
        arbitrary(_party_name) AS "Beneficiary / Party Name",
        arbitrary("Detection Reason") AS "Primary Match Trigger",
        count(DISTINCT _vch_norm) AS "Voucher Count",
        count(*) AS "Transaction Count",
        round(sum(_amt_num), 2) AS "Total Amount (Rs)",
        count(DISTINCT _ddo_norm) AS "DDO Count",
        string_agg(DISTINCT _bt_norm, '; ') AS "Bill Types",
        string_agg(DISTINCT _dh_norm, '; ') AS "Detail Heads",
        CASE 
            WHEN sum(_amt_num) >= 500000 OR count(DISTINCT _vch_norm) >= 10 THEN 'HIGH'
            WHEN sum(_amt_num) > {fy_threshold} THEN 'MEDIUM'
            ELSE 'LOW'
        END AS "Risk Level",
        'Account received Rs. ' || printf('%,.2f', sum(_amt_num)) || ' in ' || _fy_norm ||
        ' across ' || count(DISTINCT _vch_norm) || ' vouchers under Detail Head 02 / wages (> Rs. ' ||
        printf('%,.0f', {fy_threshold}) || ').' AS "Audit Observation"
    FROM eligible_labour
    GROUP BY _fy_norm, _acc_norm
    HAVING round(sum(_amt_num), 2) > {fy_threshold}
    ORDER BY "Total Amount (Rs)" DESC;
    """
    con.execute(sql_summary)

    flagged_df = con.execute("SELECT * FROM labour_summary;").df()
    if not flagged_df.empty and "DDO Code" in flagged_df.columns:
        import ddo_helper
        flagged_df["DDO Name"] = flagged_df["DDO Code"].apply(ddo_helper.get_ddo_name)
        df_cols = list(flagged_df.columns)
        if "DDO Name" in df_cols:
            df_cols.remove("DDO Name")
            idx = df_cols.index("DDO Code") + 1
            df_cols.insert(idx, "DDO Name")
            flagged_df = flagged_df[df_cols]

    if not flagged_df.empty:
        sql_detail = f"""
        CREATE TEMP TABLE labour_detail AS
        SELECT 
            e.*,
            e._fy_norm AS "Financial Year",
            s."Risk Level",
            s."Audit Observation"
        FROM eligible_labour e
        JOIN labour_summary s ON e._acc_norm = s."Account Number" AND e._fy_norm = s."Financial Year"
        ORDER BY e._amt_num DESC;
        """
        con.execute(sql_detail)
        detail_df = con.execute("SELECT * FROM labour_detail;").df()
        drop_cols = ["_acc_norm", "_amt_num", "_party_name", "_ddo_norm", "_vch_norm", "_bt_norm", "_dh_norm", "_dt_norm", "_fy_norm"]
        detail_df.drop(columns=[c for c in drop_cols if c in detail_df.columns], inplace=True, errors="ignore")
    else:
        detail_df = pd.DataFrame()

    total_cases = len(flagged_df)
    detail_rows = len(detail_df)
    total_amount = float(flagged_df["Total Amount (Rs)"].sum()) if not flagged_df.empty else 0.0
    unique_accounts = int(flagged_df["Account Number"].nunique()) if not flagged_df.empty else 0
    unique_vouchers = int(detail_df[cols["voucher"]].nunique()) if not detail_df.empty and c_vch and cols["voucher"] in detail_df.columns else 0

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
    Executes Check 32: FVC Labour / Wages Payments.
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
                return {"error": "Required columns (Amount Paid, Account Number) not found in database."}

            res = _run_duckdb_flag_32(con, f'sqldb."{table_name}"', cols, custom_params)
            return res
        except Exception as e:
            print(f"[FLAG_32] DuckDB direct SQLite path failed, falling back to cached DataFrame: {e}")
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
                return {"error": "Required columns (Amount Paid, Account Number) not found in database."}

            res = _run_duckdb_flag_32(con, "df_source", cols, custom_params)
            return res
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
    except Exception as e:
        return {"error": f"Check 32 failed: {str(e)}"}
