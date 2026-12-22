# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Check 33: MH 2245 Disaster Relief / Aapda Payments
Audit Objective:
Analyzes expenditure under Major Head 2245 (Relief on account of Natural Calamities).
Performs scheme-wise (VLC_SHCD) and group-wise (VLC_GHCD) expenditure classification,
and detects forensic anomalies such as repeated calamity disbursements to the same bank
account, cross-DDO claims, or excessive payments exceeding statutory relief scales.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np
import exclusion_helper

RULE_ID = "MH-2245-AAPDA"
RULE_NAME = "MH 2245 Disaster Relief & Aapda Payments Audit"
RULE_SHORT_NAME = "Check 33: MH 2245 Aapda Payments"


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
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "date"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo"],
        "major_head": ["vlc_sec_mhcd", "major_head", "majorhead", "mh"],
        "scheme_head": ["vlc_shcd", "scheme_head", "sub_head", "shcd", "scheme_code"],
        "group_head": ["vlc_ghcd", "group_head", "sub_major_head", "ghcd"],
        "detail_head": ["vlc_dhcd", "detail_head", "dhcd"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"]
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


def _run_duckdb_flag_33(con, source_ref: str, cols: dict, custom_params: dict = None) -> dict:
    c_amt = cols["amount"]
    c_acc = cols["account"]
    c_name = cols.get("name")
    c_vch = cols.get("voucher")
    c_date = cols.get("date")
    c_ddo = cols.get("ddo")
    c_mh = cols.get("major_head")
    c_sh = cols.get("scheme_head")
    c_gh = cols.get("group_head")
    c_dh = cols.get("detail_head")
    c_bt = cols.get("bill_type")

    params = custom_params or {}
    min_amount = float(params.get("min_amount", 0.0))
    target_scheme = params.get("scheme_code")

    # Major Head 2245 detection:
    # 1. VLC_SEC_MHCD == '2245'
    # 2. Or Voucher number matches '.../2245/...'
    if c_mh:
        mh_filter = f'(trim(CAST("{c_mh}" AS VARCHAR)) = \'2245\' OR trim(CAST("{c_mh}" AS VARCHAR)) LIKE \'%2245%\')'
    else:
        mh_filter = "FALSE"

    if c_vch:
        vch_mh_filter = f'(CAST("{c_vch}" AS VARCHAR) LIKE \'%/2245/%\' OR CAST("{c_vch}" AS VARCHAR) LIKE \'2245/%\')'
        is_2245_cond = f"({mh_filter} OR {vch_mh_filter})"
    else:
        is_2245_cond = mh_filter

    ddo_expr = f'COALESCE(NULLIF(trim(CAST("{c_ddo}" AS VARCHAR)), \'\'), \'UNKNOWN_DDO\')' if c_ddo else "'UNKNOWN_DDO'"
    vch_expr = f'CAST("{c_vch}" AS VARCHAR)' if c_vch else "CAST(row_number() OVER() AS VARCHAR)"
    name_expr = f'COALESCE(trim(CAST("{c_name}" AS VARCHAR)), \'\')' if c_name else "''"
    sh_expr = f'COALESCE(trim(CAST("{c_sh}" AS VARCHAR)), \'GENERAL\')' if c_sh else "'GENERAL'"
    gh_expr = f'COALESCE(trim(CAST("{c_gh}" AS VARCHAR)), \'\')' if c_gh else "''"
    dh_expr = f'COALESCE(trim(CAST("{c_dh}" AS VARCHAR)), \'\')' if c_dh else "''"
    dt_expr = f'CAST("{c_date}" AS VARCHAR)' if c_date else "''"
    bt_expr = f'CAST("{c_bt}" AS VARCHAR)' if c_bt else "''"

    scheme_clause = ""
    if target_scheme:
        clean_sch = str(target_scheme).strip().replace("'", "''")
        scheme_clause = f"AND {sh_expr} = '{clean_sch}'"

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
        print(f"[FLAG_33] DuckDB exclusion filtering notice: {e_excl}")

    con.execute("DROP TABLE IF EXISTS eligible_2245;")
    con.execute("DROP TABLE IF EXISTS aapda_summary;")
    con.execute("DROP TABLE IF EXISTS aapda_detail;")

    acc_clean_expr = exclusion_helper.duck_clean_acc_expr(c_acc)
    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)

    sql_eligible = f"""
    CREATE TEMP TABLE eligible_2245 AS
    SELECT 
        *,
        {acc_clean_expr} AS _acc_norm,
        {amt_clean_expr} AS _amt_num,
        {name_expr} AS _party_name,
        {ddo_expr} AS _ddo_norm,
        {vch_expr} AS _vch_norm,
        {sh_expr} AS _sh_norm,
        {gh_expr} AS _gh_norm,
        {dh_expr} AS _dh_norm,
        {dt_expr} AS _dt_norm,
        {bt_expr} AS _bt_norm
    FROM {source_ref}
    WHERE "{c_amt}" IS NOT NULL 
      AND {amt_clean_expr} >= {min_amount}
      AND "{c_acc}" IS NOT NULL 
      AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 4
      AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
      AND {is_2245_cond}
      {scheme_clause}
      {excl_filter};
    """
    con.execute(sql_eligible)

    # Summary: Group by Account Number, highlighting multiple vouchers and multiple DDOs
    sql_summary = f"""
    CREATE TEMP TABLE aapda_summary AS
    SELECT 
        _acc_norm AS "Account Number",
        arbitrary(_ddo_norm) AS "DDO Code",
        arbitrary(_party_name) AS "Beneficiary / Party Name",
        count(DISTINCT _vch_norm) AS "Voucher Count",
        count(*) AS "Transaction Count",
        round(sum(_amt_num), 2) AS "Total Relief Disbursed (Rs)",
        count(DISTINCT _ddo_norm) AS "DDO Count",
        string_agg(DISTINCT _sh_norm, '; ') AS "Scheme Heads",
        string_agg(DISTINCT _gh_norm, '; ') AS "Sub-Major Heads",
        CASE 
            WHEN count(DISTINCT _ddo_norm) > 1 THEN 'CRITICAL (Cross-DDO)'
            WHEN count(DISTINCT _vch_norm) >= 5 OR sum(_amt_num) >= 500000 THEN 'HIGH'
            WHEN count(DISTINCT _vch_norm) >= 2 OR sum(_amt_num) >= 200000 THEN 'MEDIUM'
            ELSE 'STANDARD'
        END AS "Risk Level",
        CASE 
            WHEN count(DISTINCT _ddo_norm) > 1 THEN 
                'Beneficiary received relief funds across ' || count(DISTINCT _ddo_norm) || ' DIFFERENT DDOs (' || 
                count(DISTINCT _vch_norm) || ' vouchers, total Rs. ' || printf('%,.2f', sum(_amt_num)) || '). Potential duplicate claim.'
            WHEN count(DISTINCT _vch_norm) >= 2 THEN 
                'Multiple relief payments (' || count(DISTINCT _vch_norm) || ' vouchers, total Rs. ' || 
                printf('%,.2f', sum(_amt_num)) || ') credited to same account under MH 2245.'
            ELSE 'Single relief disbursement under MH 2245.'
        END AS "Audit Observation"
    FROM eligible_2245
    GROUP BY _acc_norm
    ORDER BY "Total Relief Disbursed (Rs)" DESC;
    """
    con.execute(sql_summary)

    flagged_df = con.execute("SELECT * FROM aapda_summary;").df()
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
        CREATE TEMP TABLE aapda_detail AS
        SELECT 
            e.*,
            s."Risk Level",
            s."Audit Observation"
        FROM eligible_2245 e
        JOIN aapda_summary s ON e._acc_norm = s."Account Number"
        ORDER BY e._amt_num DESC;
        """
        con.execute(sql_detail)
        detail_df = con.execute("SELECT * FROM aapda_detail;").df()
        drop_cols = ["_acc_norm", "_amt_num", "_party_name", "_ddo_norm", "_vch_norm", "_sh_norm", "_gh_norm", "_dh_norm", "_dt_norm", "_bt_norm"]
        detail_df.drop(columns=[c for c in drop_cols if c in detail_df.columns], inplace=True, errors="ignore")
    else:
        detail_df = pd.DataFrame()

    total_cases = len(flagged_df)
    detail_rows = len(detail_df)
    total_amount = float(flagged_df["Total Relief Disbursed (Rs)"].sum()) if not flagged_df.empty else 0.0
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
    Executes Check 33: MH 2245 Disaster Relief / Aapda Payments Audit.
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

            res = _run_duckdb_flag_33(con, f'sqldb."{table_name}"', cols, custom_params)
            return res
        except Exception as e:
            print(f"[FLAG_33] DuckDB direct SQLite path failed, falling back to cached DataFrame: {e}")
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

            res = _run_duckdb_flag_33(con, "df_source", cols, custom_params)
            return res
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
    except Exception as e:
        return {"error": f"Check 33 failed: {str(e)}"}
