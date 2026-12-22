# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Flag 16 / Rule ID: POL-RPT-001
REPEATED SAME-AMOUNT PAYMENT TO SAME BANK ACCOUNT ACROSS DIFFERENT VOUCHERS

Audit Objective:
Identifies potentially repeated or duplicate payments where the same bank account
received identical amounts multiple times through two or more DIFFERENT vouchers.
Excludes 'Pay Bills' to prevent salary-related false positives.
Account number is the primary identifier (name matching is NOT required).
"""

import os
import sys
import re
import math
import duckdb
import pandas as pd
import numpy as np
from datetime import datetime
import merge_logic
import export_helper
import sheet_filter
import settings_manager
import exclusion_helper
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QProgressBar, QTableView, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from flag_bill_type_base import PandasTableModel, AnalysisWorker

RULE_ID = "POL-RPT-001"
RULE_NAME = "Repeated Same-Amount Payment to Same Bank Account Across Different Vouchers"
RULE_SHORT_NAME = "Repeated Same-Amount Payments"


# ─────────────────────────────────────────────────────────────────────────────
# COLUMN RESOLVER
# ─────────────────────────────────────────────────────────────────────────────
def resolve_pol_columns(df_columns: list) -> dict:
    norm_map = {
        re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', str(c).strip().lower()).strip('_'): c
        for c in df_columns
    }

    targets = {
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "acc_no", "bank_account", "bank_account_no", "account_number_account_no"],
        "amount": ["amount_paid", "amountpaid", "amount", "amt_paid", "net_amount", "paid_amount", "amount_paid_rs"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "voucherno"],
        "name": ["party_name", "partyname", "beneficiary_name", "name", "beneficiary", "party_name_beneficiary_name"],
        "code": ["party_code", "partycode", "party_no", "party_id", "beneficiary_code", "code"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "voucherdate", "vch_date", "vdate", "date", "pay_date", "paymentdate", "date_of_payment_dd_mm_yyyy"],
        "bill_type": ["bill_type", "billtype", "type_of_bill", "bill_category"],
        "bill_ref": ["bill_reference_no", "billreferenceno", "bill_ref_no", "bill_reference_number", "bill_reference", "bill_ref", "billref_no", "billrefno"],
        "efile": ["efile_number", "efilenumber", "efile_no", "efileno", "e_file_number", "e_file_no"],
        "advice": ["advice_number", "advicenumber", "advice_no", "adviceno", "advice_number_advice_no"],
        "ifsc": ["ifsc_code", "ifsccode", "ifsc", "ifsc_no", "ifsc_code_ifsc_code"],
        "ddo": ["ddo_code", "ddocode", "ddo_cd", "vlc_ddo_cd", "ddo", "ddo_no"],
        "treasury": ["treasury", "treasury_code", "try_cd", "vlc_try_cd", "try"],
        "source_file": ["source_file", "sourcefile", "source", "filename", "file_name"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for cand in candidates:
            if cand in norm_map:
                resolved[key] = norm_map[cand]
                break

    return resolved


PAY_BILL_PATTERNS = ["PAY BILL", "PAY BILLS", "PAYBILL", "PAYBILLS", "वेतन बिल", "वेतन"]


# ─────────────────────────────────────────────────────────────────────────────
# NORMALIZATION UTILITIES
# ─────────────────────────────────────────────────────────────────────────────
def is_invalid_account(val) -> bool:
    """Checks if an account number is an invalid dummy placeholder or dummy sequence."""
    if val is None or pd.isna(val):
        return True
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2].strip()
    s = re.sub(r'[\s\-]+', '', s)
    s_upper = s.upper()
    if s_upper in ("", "0", "NA", "N/A", "NONE", "NULL", "NAN", "NIL", "-") or len(s) < 4:
        return True
    # Check dummy repeated sequences: all 0s, all 1s, or all Xs
    if s.strip('0') == "" or s.strip('1') == "" or s.upper().strip('X') == "":
        return True
    return False


def normalize_account_number(val) -> str | None:
    """
    Deterministic account number normalizer:
    - String representation, preserving leading zeroes.
    - Strips '.0' from Excel numeric conversions.
    - Strips harmless whitespace and hyphens.
    - Rejects blanks, dummy accounts, and known invalid placeholders (NA, NULL, 0, etc.).
    """
    if is_invalid_account(val):
        return None
    s = str(val).strip()
    if s.endswith(".0"):
        s = s[:-2].strip()
    return re.sub(r'[\s\-]+', '', s)


def mask_account_number(acc_str: str) -> str:
    """Masks first 2 and last 2 digits for privacy."""
    if not acc_str:
        return ""
    s = str(acc_str).strip()
    if len(s) <= 4:
        return "X" * len(s)
    return f"XX{s[2:-2]}XX"


def normalize_amount(val) -> float | None:
    """Extracts exact positive numeric amount."""
    if val is None or pd.isna(val):
        return None
    if isinstance(val, (int, float, np.integer, np.floating)):
        f = float(val)
        return round(f, 2) if f > 0 and not (np.isnan(f) or np.isinf(f)) else None
    s = str(val).strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "")
    try:
        f = float(s)
        return round(f, 2) if f > 0 and not (np.isnan(f) or np.isinf(f)) else None
    except (ValueError, TypeError):
        return None


def parse_date_safe(val):
    """Parses date string or Timestamp safely into datetime."""
    if val is None or pd.isna(val):
        return None
    if isinstance(val, (datetime, pd.Timestamp)):
        return val
    s = str(val).strip()
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    try:
        return pd.to_datetime(s, format="mixed", dayfirst=True)
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# EXTRACT DDO & TREASURY FROM VOUCHER STRING / SOURCE FILE (FALLBACK)
# ─────────────────────────────────────────────────────────────────────────────
def extract_ddo_and_try(row, col_map):
    col_ddo = col_map.get("ddo")
    col_try = col_map.get("treasury")
    col_vch = col_map.get("voucher")
    col_src = col_map.get("source_file")

    ddo = str(row[col_ddo]).strip() if col_ddo and pd.notna(row.get(col_ddo)) else ""
    try_cd = str(row[col_try]).strip() if col_try and pd.notna(row.get(col_try)) else ""

    # Try extracting Treasury from Voucher Number (e.g. '180/2014/012023-24/0001')
    if not try_cd and col_vch and pd.notna(row.get(col_vch)):
        parts = str(row[col_vch]).split('/')
        if len(parts) >= 4:
            try_cd = parts[0].strip()

    # Try extracting DDO from Source File (e.g. 'Raw_File_JBP_1802006001_Feb_2024.xlsx')
    if not ddo and col_src and pd.notna(row.get(col_src)):
        src = str(row[col_src])
        m = re.search(r'_(\d{8,10})_', src)
        if m:
            ddo = m.group(1)

    return ddo or "N/A", try_cd or "N/A"


# ─────────────────────────────────────────────────────────────────────────────
# CORE ANALYSIS FUNCTION
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name_or_df, table_name: str = "pol_data", custom_params: dict = None) -> dict:
    """
    Executes POL-RPT-001 audit rule using high-speed embedded DuckDB.
    Supports either:
      - (db_name, table_name) string paths / SQLite database files
      - Direct pandas DataFrame for in-memory / unit testing
    """
    custom_params = custom_params or {}
    min_vouchers = int(custom_params.get("min_vouchers", 2))
    min_amount = float(custom_params.get("min_amount", 0.0))
    high_risk_days = int(custom_params.get("high_risk_days", 7))
    mod_risk_days = int(custom_params.get("mod_risk_days", 30))

    con = duckdb.connect()
    import hardware_config
    hardware_config.configure_duckdb_connection(con)

    # 1. Attach or Register Table
    if isinstance(db_name_or_df, pd.DataFrame):
        df = db_name_or_df
        if df.empty:
            try:
                con.close()
            except Exception:
                pass
            return {
                "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                "total_cases": 0, "unique_accounts": 0, "total_amount": 0.0,
                "n_groups": 0, "rule_id": RULE_ID, "rule_name": RULE_NAME, "error": None
            }
        con.register("raw_table", df)
        table_ref = "raw_table"
        cols = list(df.columns)
    else:
        # SQLite DB path
        db_path = str(db_name_or_df)
        if not os.path.exists(db_path):
            try:
                con.close()
            except Exception:
                pass
            return {"error": f"Database file not found: {db_path}"}
        con.execute(f"ATTACH '{db_path}' AS sqldb (TYPE SQLITE);")
        table_ref = f"sqldb.{table_name}"
        cols = [r[1] for r in con.execute(f"PRAGMA table_info('{table_ref}')").fetchall()]

    col_map = resolve_pol_columns(cols)
    c_acc = col_map.get("account")
    c_amt = col_map.get("amount")
    c_vch = col_map.get("voucher")

    if not c_acc or not c_amt or not c_vch:
        try:
            con.close()
        except Exception:
            pass
        missing = [k for k, v in [("Account Number", c_acc), ("Amount Paid", c_amt), ("Voucher Number", c_vch)] if not v]
        return {"error": f"Required columns missing: {', '.join(missing)}"}

    c_name = col_map.get("name")
    c_code = col_map.get("code")
    c_date = col_map.get("date")
    c_bt = col_map.get("bill_type")
    c_bref = col_map.get("bill_ref")
    c_efile = col_map.get("efile")
    c_adv = col_map.get("advice")
    c_ifsc = col_map.get("ifsc")
    c_ddo = col_map.get("ddo")
    c_try = col_map.get("treasury")

    # SQL Column Expressions with NULL safety
    expr_name = f'CAST("{c_name}" AS VARCHAR)' if c_name else "NULL"
    expr_code = f'CAST("{c_code}" AS VARCHAR)' if c_code else "NULL"
    expr_date = f'CAST("{c_date}" AS VARCHAR)' if c_date else "NULL"
    expr_bt = f'CAST("{c_bt}" AS VARCHAR)' if c_bt else "NULL"
    expr_bref = f'CAST("{c_bref}" AS VARCHAR)' if c_bref else "NULL"
    expr_efile = f'CAST("{c_efile}" AS VARCHAR)' if c_efile else "NULL"
    expr_adv = f'CAST("{c_adv}" AS VARCHAR)' if c_adv else "NULL"
    expr_ifsc = f'CAST("{c_ifsc}" AS VARCHAR)' if c_ifsc else "NULL"
    
    # Extract DDO / Treasury from voucher string fallback (only when formatted like 180/2415/042026-27/0002)
    vch_has_slashes = f'(length("{c_vch}") - length(replace("{c_vch}", \'/\', \'\')) >= 3)'
    expr_ddo = f'CAST("{c_ddo}" AS VARCHAR)' if c_ddo else f'CASE WHEN {vch_has_slashes} THEN split_part(CAST("{c_vch}" AS VARCHAR), \'/\', 1) ELSE NULL END'
    expr_try = f'CAST("{c_try}" AS VARCHAR)' if c_try else f'CASE WHEN {vch_has_slashes} THEN split_part(CAST("{c_vch}" AS VARCHAR), \'/\', 1) ELSE NULL END'

    # Strict Pay Bill exclusion condition (Mandatory pre-filter)
    bt_cond = f'({expr_bt} IS NULL OR ({expr_bt} NOT ILIKE \'%Pay Bill%\' AND {expr_bt} NOT ILIKE \'%वेतन%\'))'

    # Custom per-flag Bill Type Exclusions (e.g. Grant, MPTC 66, Works)
    try:
        import settings_manager
        custom_excl_bt = settings_manager.get_setting("flag_16", "exclude_bill_types")
        if custom_excl_bt:
            if isinstance(custom_excl_bt, str):
                excl_bt_items = [x.strip() for x in custom_excl_bt.split(",") if x.strip()]
            elif isinstance(custom_excl_bt, list):
                excl_bt_items = [str(x).strip() for x in custom_excl_bt if str(x).strip()]
            else:
                excl_bt_items = []
            for item in excl_bt_items:
                safe_item = item.replace("'", "''").replace("%", "\\%")
                item_collapsed = re.sub(r'[\s\-_]+', '', item).replace("'", "''").replace("%", "\\%")
                if item_collapsed and item_collapsed != safe_item:
                    bt_cond += f" AND ({expr_bt} IS NULL OR ({expr_bt} NOT ILIKE '%{safe_item}%' AND regexp_replace(upper({expr_bt}), '[\\s\\-_]+', '', 'g') NOT ILIKE '%{item_collapsed}%'))"
                else:
                    bt_cond += f" AND ({expr_bt} IS NULL OR {expr_bt} NOT ILIKE '%{safe_item}%')"
    except Exception as e:
        print(f"Error applying custom bill type exclusions in Flag 16: {e}")

    # Global Exclusion Keywords integration
    excl_pattern = None
    excl_cte = ""
    excl_where_filter = ""
    try:
        import settings_manager
        if settings_manager.get_setting("global_exclusions", "enabled", True):
            excl_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords", [])
            clean_kws = [re.escape(str(k).strip()) for k in excl_kws if str(k).strip()]
            if clean_kws and c_name:
                excl_pattern = "|".join(clean_kws)
                excl_cte = f"""
    excluded_accounts AS (
        SELECT DISTINCT trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) as acc
        FROM {table_ref}
        WHERE "{c_acc}" IS NOT NULL 
          AND {expr_name} IS NOT NULL
          AND regexp_matches(CAST({expr_name} AS VARCHAR), '(?i)(' || ? || ')')
    ),"""
                excl_where_filter = f"""
          AND trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) NOT IN (SELECT acc FROM excluded_accounts WHERE acc IS NOT NULL)"""
    except Exception:
        excl_pattern = None
        excl_cte = ""
        excl_where_filter = ""

    query_params = [excl_pattern] if excl_pattern else []

    acc_clean_expr = exclusion_helper.duck_clean_acc_expr(c_acc)
    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(c_amt)

    # SQL Query: High-speed grouping, lead window interval, repeated references, and aggregations
    sql = f"""
    WITH {excl_cte}
    eligible AS (
        SELECT 
            {acc_clean_expr} as acc,
            {amt_clean_expr} as amt,
            trim(CAST("{c_vch}" AS VARCHAR)) as vch,
            {expr_date} as dt,
            COALESCE(
                TRY_CAST({expr_date} AS DATE),
                TRY_STRPTIME({expr_date}, '%d/%m/%Y'),
                TRY_STRPTIME({expr_date}, '%d-%m-%Y'),
                TRY_STRPTIME({expr_date}, '%Y-%m-%d'),
                TRY_STRPTIME({expr_date}, '%m/%d/%Y'),
                TRY_STRPTIME({expr_date}, '%d.%m.%Y')
            ) as parsed_dt,
            {expr_name} as party,
            {expr_code} as pcode,
            {expr_ddo} as ddo,
            {expr_try} as try_cd,
            {expr_bref} as bref,
            {expr_efile} as efile,
            {expr_adv} as adv,
            {expr_ifsc} as ifsc
        FROM {table_ref}
        WHERE {bt_cond}
          AND "{c_acc}" IS NOT NULL 
          AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 4
          AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
          AND ltrim(trim(regexp_replace(CAST("{c_acc}" AS VARCHAR), '\\.0$', '')), '0') != ''
          AND ltrim(trim(regexp_replace(CAST("{c_acc}" AS VARCHAR), '\\.0$', '')), '1') != ''
          AND ltrim(upper(trim(regexp_replace(CAST("{c_acc}" AS VARCHAR), '\\.0$', ''))), 'X') != ''
          AND "{c_amt}" IS NOT NULL
          AND {amt_clean_expr} >= {min_amount}
          AND trim(CAST("{c_vch}" AS VARCHAR)) != ''
          {excl_where_filter}
    ),
    candidate_keys AS (
        SELECT acc, amt
        FROM eligible
        GROUP BY acc, amt
        HAVING count(DISTINCT vch) >= {min_vouchers}
    ),
    intervals AS (
        SELECT 
            e.acc,
            e.amt,
            e.parsed_dt,
            date_diff('day', e.parsed_dt, LEAD(e.parsed_dt) OVER (PARTITION BY e.acc, e.amt ORDER BY e.parsed_dt)) as interval_days
        FROM eligible e
        JOIN candidate_keys k ON e.acc = k.acc AND e.amt = k.amt
        WHERE e.parsed_dt IS NOT NULL
    ),
    min_intervals AS (
        SELECT acc, amt, min(interval_days) as min_interval
        FROM intervals
        WHERE interval_days IS NOT NULL
        GROUP BY acc, amt
    ),
    repeated_bref AS (
        SELECT acc, amt, string_agg(DISTINCT bref, '; ') as bref_str
        FROM (
            SELECT acc, amt, bref
            FROM eligible
            WHERE bref IS NOT NULL AND trim(bref) != ''
            GROUP BY acc, amt, bref
            HAVING count(DISTINCT vch) >= 2
        )
        GROUP BY acc, amt
    ),
    repeated_efile AS (
        SELECT acc, amt, string_agg(DISTINCT efile, '; ') as efile_str
        FROM (
            SELECT acc, amt, efile
            FROM eligible
            WHERE efile IS NOT NULL AND trim(efile) != ''
            GROUP BY acc, amt, efile
            HAVING count(DISTINCT vch) >= 2
        )
        GROUP BY acc, amt
    ),
    repeated_adv AS (
        SELECT acc, amt, string_agg(DISTINCT adv, '; ') as adv_str
        FROM (
            SELECT acc, amt, adv
            FROM eligible
            WHERE adv IS NOT NULL AND trim(adv) != ''
            GROUP BY acc, amt, adv
            HAVING count(DISTINCT vch) >= 2
        )
        GROUP BY acc, amt
    ),
    summary AS (
        SELECT 
            e.acc as "Account Number",
            e.amt as "Amount",
            count(DISTINCT e.vch) as "Distinct Vouchers",
            count(DISTINCT e.vch) as "Vouchers Count",
            count(*) as "Total Payments",
            count(*) as "Occurrences",
            COALESCE(strftime(min(e.parsed_dt), '%d/%m/%Y'), min(e.dt), 'N/A') as "First Payment Date",
            COALESCE(strftime(max(e.parsed_dt), '%d/%m/%Y'), max(e.dt), 'N/A') as "Last Payment Date",
            concat(COALESCE(strftime(min(e.parsed_dt), '%d/%m/%Y'), min(e.dt), 'N/A'), ' to ', COALESCE(strftime(max(e.parsed_dt), '%d/%m/%Y'), max(e.dt), 'N/A')) as "Date Span",
            COALESCE(date_diff('day', min(e.parsed_dt), max(e.parsed_dt)), 0) as "Date Range (Days)",
            COALESCE(mi.min_interval, 9999) as "Min Interval (Days)",
            count(DISTINCT e.party) as unique_parties_count,
            string_agg(DISTINCT e.party, ' | ') as "Party Names",
            count(DISTINCT e.pcode) as unique_pcodes_count,
            string_agg(DISTINCT e.pcode, ', ') as "Party Codes",
            count(DISTINCT e.ddo) as "DDO Count",
            CASE WHEN count(DISTINCT e.ddo) > 1 THEN 'Yes' ELSE 'No' END as "Cross-DDO",
            count(DISTINCT e.try_cd) as "Treasury Count",
            CASE WHEN count(DISTINCT e.try_cd) > 1 THEN 'Yes' ELSE 'No' END as "Cross-Treasury",
            count(DISTINCT e.ifsc) as ifsc_count,
            string_agg(DISTINCT e.vch, ', ') as "Voucher Numbers",
            rb.bref_str,
            re.efile_str,
            ra.adv_str
        FROM eligible e
        JOIN candidate_keys k ON e.acc = k.acc AND e.amt = k.amt
        LEFT JOIN min_intervals mi ON e.acc = mi.acc AND e.amt = mi.amt
        LEFT JOIN repeated_bref rb ON e.acc = rb.acc AND e.amt = rb.amt
        LEFT JOIN repeated_efile re ON e.acc = re.acc AND e.amt = re.amt
        LEFT JOIN repeated_adv ra ON e.acc = ra.acc AND e.amt = ra.amt
        GROUP BY e.acc, e.amt, mi.min_interval, rb.bref_str, re.efile_str, ra.adv_str
    )
    SELECT * FROM summary
    ORDER BY "Amount" DESC, "Distinct Vouchers" DESC;
    """

    summary_df = con.execute(sql, query_params).df()

    if summary_df.empty:
        try:
            con.close()
        except Exception:
            pass
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "n_groups": 0,
            "rule_id": RULE_ID,
            "rule_name": RULE_NAME,
            "error": None
        }

    # Party Name Variations
    summary_df["Party Name Variations"] = np.where(
        summary_df["unique_parties_count"] > 1,
        summary_df["Party Names"],
        "None"
    )
    summary_df["Name Variation"] = np.where(
        summary_df["unique_parties_count"] > 1,
        "Yes",
        "No"
    )

    # Common References (Vectorized)
    bref_has = summary_df["bref_str"].fillna("").astype(str).str.strip().ne("") if "bref_str" in summary_df.columns else pd.Series(False, index=summary_df.index)
    efile_has = summary_df["efile_str"].fillna("").astype(str).str.strip().ne("") if "efile_str" in summary_df.columns else pd.Series(False, index=summary_df.index)
    adv_has = summary_df["adv_str"].fillna("").astype(str).str.strip().ne("") if "adv_str" in summary_df.columns else pd.Series(False, index=summary_df.index)

    def _combine_refs(b, e, a):
        r = []
        if b: r.append("Common Bill Ref")
        if e: r.append("Common e-File")
        if a: r.append("Common Advice")
        return ", ".join(r) if r else "None"

    summary_df["Common Reference"] = [_combine_refs(b, e, a) for b, e, a in zip(bref_has, efile_has, adv_has)]

    # Drop internal working columns
    summary_df.drop(columns=["bref_str", "efile_str", "adv_str", "unique_parties_count", "unique_pcodes_count", "ifsc_count"], inplace=True, errors="ignore")

    # Risk Scoring Algorithm (Vectorized with NumPy)
    min_int_vals = summary_df["Min Interval (Days)"].fillna(9999).to_numpy()
    vch_vals = summary_df["Distinct Vouchers"].fillna(0).to_numpy()
    cross_ddo_vals = (summary_df["Cross-DDO"] == "Yes").to_numpy()
    cross_try_vals = (summary_df["Cross-Treasury"] == "Yes").to_numpy()
    name_var_vals = (summary_df["Name Variation"] == "Yes").to_numpy()
    common_ref_vals = (summary_df["Common Reference"] != "None").to_numpy()

    score = np.zeros(len(summary_df), dtype=np.int32)
    score += np.where(min_int_vals <= high_risk_days, 40, np.where(min_int_vals <= mod_risk_days, 20, 0))
    score += np.where(vch_vals >= 5, 25, np.where(vch_vals >= 3, 15, 0))
    score += np.where(cross_ddo_vals, 20, 0)
    score += np.where(cross_try_vals, 15, 0)
    score += np.where(name_var_vals, 15, 0)
    score += np.where(common_ref_vals, 10, 0)
    score = np.clip(score, 0, 100)

    summary_df["Risk Score"] = score
    summary_df["Risk Level"] = np.where(score >= 70, "HIGH", np.where(score >= 40, "MEDIUM", "LOW"))

    # Audit Observations Generation (Fast itertuples)
    obs_cols = ["Account Number", "Amount", "Distinct Vouchers", "Min Interval (Days)", "Cross-DDO", "DDO Count", "Cross-Treasury", "Treasury Count", "Name Variation", "Common Reference"]
    obs_list = []
    for row in summary_df[obs_cols].itertuples(index=False):
        p = [f"Account {row[0]} received repeated exact payments of Rs. {row[1]:,.2f} across {row[2]} distinct vouchers."]
        if row[3] < 9999:
            p.append(f"Minimum interval between repeated payments was {row[3]} days.")
        if row[4] == "Yes":
            p.append(f"Involves multiple DDOs ({row[5]}).")
        if row[6] == "Yes":
            p.append(f"Involves multiple Treasuries ({row[7]}).")
        if row[8] == "Yes":
            p.append("Different beneficiary names were recorded for this account.")
        if row[9] != "None":
            p.append(f"Shares references: {row[9]}.")
        obs_list.append(" ".join(p))
    summary_df["Observation"] = obs_list
    summary_df["Audit Observation"] = obs_list
    summary_df["Recommended Verification"] = "Verify underlying vouchers, sanction orders and supporting bills to confirm payment validity."

    # Extract Detail Rows via DuckDB C++ SIMD Join
    detail_sql = f"""
    WITH {excl_cte}
    eligible AS (
        SELECT 
            *,
            {acc_clean_expr} as _d_norm_acc,
            {amt_clean_expr} as _d_norm_amt,
            trim(CAST("{c_vch}" AS VARCHAR)) as _d_norm_vch
        FROM {table_ref}
        WHERE {bt_cond}
          AND "{c_acc}" IS NOT NULL 
          AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 4
          AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
          AND "{c_amt}" IS NOT NULL
          AND {amt_clean_expr} >= {min_amount}
          AND trim(CAST("{c_vch}" AS VARCHAR)) != ''
          {excl_where_filter}
    ),
    candidate_keys AS (
        SELECT _d_norm_acc, _d_norm_amt
        FROM eligible
        GROUP BY _d_norm_acc, _d_norm_amt
        HAVING count(DISTINCT _d_norm_vch) >= {min_vouchers}
    )
    SELECT e.*
    FROM eligible e
    JOIN candidate_keys k ON e._d_norm_acc = k._d_norm_acc AND e._d_norm_amt = k._d_norm_amt
    ORDER BY e._d_norm_amt DESC, e._d_norm_acc ASC;
    """
    detail_df = con.execute(detail_sql, query_params).df()
    try:
        con.close()
    except Exception:
        pass
    con = None

    # Composite Key Mapping for exact risk assignment without overwrite
    summary_df["_key"] = summary_df["Account Number"].astype(str) + "||" + summary_df["Amount"].astype(str)
    summary_df["_comp_key"] = summary_df["Account Number"].astype(str) + "_" + summary_df["Amount"].astype(str)
    group_risk_map = summary_df.set_index("_comp_key")["Risk Level"].to_dict()
    detail_df["_group_key"] = detail_df["_d_norm_acc"].astype(str) + "_" + detail_df["_d_norm_amt"].astype(str)
    detail_df["_key"] = detail_df["_d_norm_acc"].astype(str) + "||" + detail_df["_d_norm_amt"].astype(str)
    detail_df["Risk Level"] = detail_df["_group_key"].map(group_risk_map).fillna("INFO")
    summary_df.drop(columns=["_comp_key"], inplace=True, errors="ignore")

    # Add standardized column aliases if missing from raw input
    if "Account Number" not in detail_df.columns and c_acc in detail_df.columns:
        detail_df["Account Number"] = detail_df[c_acc]
    if "Amount Paid" not in detail_df.columns and c_amt in detail_df.columns:
        detail_df["Amount Paid"] = detail_df[c_amt]
    if "Voucher Number" not in detail_df.columns and c_vch in detail_df.columns:
        detail_df["Voucher Number"] = detail_df[c_vch]
    if "Date of Payment" not in detail_df.columns and c_date and c_date in detail_df.columns:
        detail_df["Date of Payment"] = detail_df[c_date]
    if "IFSC Code" not in detail_df.columns and c_ifsc and c_ifsc in detail_df.columns:
        detail_df["IFSC Code"] = detail_df[c_ifsc]

    # Ensure DDO_Code and DDO_Name are present
    if "DDO_Code" not in detail_df.columns:
        c_src_det = next((c for c in detail_df.columns if c.lower().replace(" ", "_") in ("source_file", "source", "sourcefile")), None)
        if c_src_det:
            import ddo_helper
            detail_df["DDO_Code"] = detail_df[c_src_det].apply(ddo_helper.extract_ddo_code)
            detail_df["DDO_Name"] = detail_df["DDO_Code"].apply(ddo_helper.get_ddo_name)
    elif "DDO_Name" not in detail_df.columns:
        import ddo_helper
        detail_df["DDO_Name"] = detail_df["DDO_Code"].apply(ddo_helper.get_ddo_name)

    detail_df.drop(columns=["_d_norm_acc", "_d_norm_amt", "_d_norm_vch"], inplace=True, errors="ignore")

    # Rich Audit Calculations & Multi-Row Group Summary
    summary_df["Total_Cluster_Disbursed"] = (summary_df["Amount"] * summary_df["Total Payments"]).round(2)
    acc_totals = summary_df.groupby("Account Number")["Total_Cluster_Disbursed"].sum().to_dict()
    summary_df["Total_Account_Repeated"] = summary_df["Account Number"].map(acc_totals).round(2)
    summary_df["Cluster_Share_Pct"] = (summary_df["Total_Cluster_Disbursed"] / summary_df["Total_Account_Repeated"] * 100.0).round(2).apply(lambda s: f"{s:.2f}%")

    # Primary baseline anchor: sort within account by Total_Cluster_Disbursed descending, Distinct Vouchers descending
    summary_df = summary_df.sort_values(
        by=["Total_Account_Repeated", "Account Number", "Total_Cluster_Disbursed", "Distinct Vouchers"],
        ascending=[False, True, False, False]
    ).reset_index(drop=True)

    # Order columns logically
    primary_cols = [
        "Account Number", "Amount", "Total Payments", "Distinct Vouchers",
        "Cluster_Share_Pct", "Total_Cluster_Disbursed", "Risk Level", "Risk Score",
        "Min Interval (Days)", "Date Span", "Cross-DDO", "DDO Count", "Cross-Treasury", "Treasury Count",
        "Name Variation", "Party Names", "Party Codes", "Common Reference", "Voucher Numbers",
        "Observation", "Recommended Verification"
    ]
    all_s_cols = list(summary_df.columns)
    ordered_s_cols = [c for c in primary_cols if c in all_s_cols]
    for c in all_s_cols:
        if c not in ordered_s_cols and not str(c).startswith("_"):
            ordered_s_cols.append(c)
    for c in all_s_cols:
        if str(c).startswith("_") and c not in ordered_s_cols:
            ordered_s_cols.append(c)
    summary_df = summary_df[ordered_s_cols]

    # Align detail rows with summary account ordering
    acc_order = {acc: i for i, acc in enumerate(summary_df["Account Number"].astype(str).str.strip().unique())}
    if "Account Number" in detail_df.columns:
        detail_df["_sort_rank"] = detail_df["Account Number"].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)
        detail_df = detail_df.sort_values(by=["_sort_rank", "_key"], ascending=[True, True]).drop(columns=["_sort_rank"], errors="ignore").reset_index(drop=True)

    raw_flagged_df = detail_df.copy()
    total_cases = len(summary_df)
    unique_accounts = int(summary_df["Account Number"].nunique())
    total_amount = float(summary_df["Total_Cluster_Disbursed"].sum())
    total_payments = len(detail_df)

    return {
        "flagged_df": summary_df,
        "detail_df": detail_df,
        "raw_flagged_df": raw_flagged_df,
        "total_cases": total_cases,
        "unique_accounts": unique_accounts,
        "total_amount": total_amount,
        "total_payments": total_payments,
        "detail_rows": total_payments,
        "n_groups": total_cases,
        "rule_id": RULE_ID,
        "rule_name": RULE_NAME,
        "error": None
    }


def run_flag_16(db_name_or_df, table_name: str = "pol_data", custom_params: dict = None, **kwargs):
    """
    Convenience wrapper for testing and direct invocation.
    Supports unpacking kwargs into custom_params, and returns (flagged_df, detail_df).
    """
    params = custom_params.copy() if custom_params else {}
    params.update(kwargs)
    res = run_analysis(db_name_or_df, table_name, params)
    if "error" in res and res["error"]:
        raise ValueError(res["error"])
    return res.get("flagged_df", pd.DataFrame()), res.get("detail_df", pd.DataFrame())


# ─────────────────────────────────────────────────────────────────────────────
# UI WIDGET (PySide6)
# ─────────────────────────────────────────────────────────────────────────────
class Flag16UI(QWidget):
    FLAG_NUM = 16
    ACCENT = "#e05c5c"       # Coral/Red tone for repeated payment risks
    ACCENT_HOVER = "#c94a4a"

    def __init__(self, db: str = None, table: str = None, parent=None):
        super().__init__(parent)
        self._db = db or (getattr(merge_logic, "DB_NAME", "payments.db"))
        self._table = table or (getattr(merge_logic, "TABLE_NAME", "pol_data"))
        self._result = None
        self._current_view = "summary"
        self._filter_manager = None
        self.row_idx_map = []
        self._analysis_worker = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Header bar
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        lbl_title = QLabel(f"Flag {self.FLAG_NUM}: {RULE_SHORT_NAME}")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #ffffff;")
        lbl_sub = QLabel("Identifies identical amounts disbursed multiple times to the same bank account across distinct vouchers (Pay Bills excluded).")
        lbl_sub.setStyleSheet("font-size: 11px; color: #9ea3ad;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)

        self._settings_btn = QPushButton("⚙ Settings")
        self._settings_btn.setFixedWidth(95)
        self._settings_btn.setFixedHeight(32)
        self._settings_btn.setStyleSheet("""
            QPushButton {
                background-color: #2b303c;
                color: #e0e0e0;
                border: 1px solid #3d4452;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #383f4f;
            }
        """)
        self._settings_btn.clicked.connect(self._on_settings_click)
        btns_layout.addWidget(self._settings_btn)

        self._export_btn = QPushButton("Export ▾")
        self._export_btn.setFixedWidth(100)
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet("""
            QPushButton {
                background-color: #1f538d;
                color: white;
            }
            QPushButton:hover {
                background-color: #14375e;
            }
        """)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_click)
        btns_layout.addWidget(self._export_btn)

        self._view_toggle_btn = QPushButton("Next 🡢")
        self._view_toggle_btn.setFixedWidth(90)
        self._view_toggle_btn.setFixedHeight(32)
        self._view_toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: #2ca0df;
                color: white;
            }
            QPushButton:hover {
                background-color: #0288d1;
            }
        """)
        self._view_toggle_btn.setEnabled(False)
        self._view_toggle_btn.clicked.connect(self._toggle_view)
        btns_layout.addWidget(self._view_toggle_btn)

        self._rerun_btn = QPushButton("⟳  Re-run")
        self._rerun_btn.setFixedWidth(90)
        self._rerun_btn.setFixedHeight(32)
        self._rerun_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {self.ACCENT};
                color: #1a1d22;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {self.ACCENT_HOVER};
            }}
        """)
        self._rerun_btn.clicked.connect(self._run_analysis)
        btns_layout.addWidget(self._rerun_btn)

        hdr.addLayout(btns_layout)
        layout.addLayout(hdr)

        # Status label
        self._status_label = QLabel("Running analysis…")
        self._status_label.setStyleSheet("color: #9ea3ad; font-size: 12px;")
        self._status = self._status_label
        layout.addWidget(self._status_label)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {self.ACCENT}; }}")
        self._progress.setRange(0, 0)
        layout.addWidget(self._progress)

        # KPI Cards row
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(12)

        self._card_accounts = self._make_card(cards_layout, "FLAGGED ACCOUNTS", "0")
        self._card_cases = self._make_card(cards_layout, "REPEATED CLUSTERS", "0")
        self._card_payments = self._make_card(cards_layout, "TOTAL VOUCHERS", "0")
        self._card_amount = self._make_card(cards_layout, "TOTAL REPEATED DISBURSED", "₹0")
        layout.addLayout(cards_layout)

        # Table container
        self.tbl_frame = QFrame()
        self.tbl_frame.setObjectName("card")
        self.tbl_frame.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 10px;
            }
        """)
        tbl_layout = QVBoxLayout(self.tbl_frame)
        tbl_layout.setContentsMargins(6, 6, 6, 6)

        self._tree = QTableView()
        self._tree.setAlternatingRowColors(True)
        self._tree.horizontalHeader().setSectionsClickable(True)
        self._tree.horizontalHeader().setHighlightSections(True)
        self._tree.verticalHeader().setVisible(False)
        self._tree.verticalHeader().setDefaultSectionSize(28)
        self._tree.clicked.connect(self._on_table_cell_clicked)
        tbl_layout.addWidget(self._tree)
        layout.addWidget(self.tbl_frame, stretch=1)

        # Bottom buttons (in Raw view)
        self._bottom_widget = QWidget()
        bottom_layout = QHBoxLayout(self._bottom_widget)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(15)

        self._epay_btn = QPushButton("E-Payment Status")
        self._epay_btn.setFixedHeight(36)
        self._epay_btn.setEnabled(False)
        self._epay_btn.clicked.connect(self._initiate_epay_status)
        bottom_layout.addWidget(self._epay_btn)

        self._voucher_download_btn = QPushButton("Download Voucher")
        self._voucher_download_btn.setFixedHeight(36)
        self._voucher_download_btn.setEnabled(False)
        self._voucher_download_btn.clicked.connect(self._initiate_voucher_download)
        bottom_layout.addWidget(self._voucher_download_btn)

        bottom_layout.addStretch()
        layout.addWidget(self._bottom_widget)
        self._bottom_widget.hide()

    def _make_card(self, parent_layout, label, value) -> QLabel:
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 10px;
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 6, 10, 6)
        card_layout.setSpacing(2)

        lbl_title = QLabel(label)
        lbl_title.setStyleSheet("color: #9ea3ad; font-size: 10px;")
        lbl_title.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(lbl_title)

        lbl_val = QLabel(value)
        lbl_val.setStyleSheet(f"color: {self.ACCENT}; font-size: 16px; font-weight: bold;")
        lbl_val.setAlignment(Qt.AlignCenter)
        lbl_val.title_label = lbl_title
        card_layout.addWidget(lbl_val)

        parent_layout.addWidget(card)
        return lbl_val

    def _set_export_buttons_state(self, state):
        enabled = (state == "normal" or state is True)
        self._export_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        self._voucher_download_btn.setEnabled(enabled)

    def _on_settings_click(self):
        try:
            from settings_dialog import FlagSettingsDialog
            dialog = FlagSettingsDialog(self.FLAG_NUM, self)
            if dialog.exec():
                self._run_analysis()
        except Exception as e:
            QMessageBox.warning(self, "Settings", f"Could not load settings dialog: {e}")

    def _toggle_view(self):
        if not self._result or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            self._current_view = "raw"
            self._view_toggle_btn.setText("🡠 Back")
            self._bottom_widget.show()
            self._populate_tree(self._result["raw_flagged_df"])
        else:
            self._current_view = "summary"
            self._view_toggle_btn.setText("Next 🡢")
            self._bottom_widget.hide()
            self._populate_tree(self._result["flagged_df"])

    def _on_export_click(self):
        if not self._result or "flagged_df" not in self._result:
            QMessageBox.warning(self, "No Data", "There is no flagged data to export.")
            return

        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if "_selected" in summary_df.columns:
            selected_df = summary_df[summary_df["_selected"] == True]
        else:
            selected_df = summary_df

        if selected_df.empty:
            QMessageBox.warning(self, "No Selection", "No checked records selected for export.")
            return

        raw_df = self._result.get("raw_flagged_df", self._result.get("detail_df", pd.DataFrame()))
        if not raw_df.empty:
            if "_key" in selected_df.columns and "_key" in raw_df.columns:
                active_keys = set(selected_df["_key"].dropna().unique())
                raw_export_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
            else:
                raw_export_df = raw_df.copy()
        else:
            raw_export_df = pd.DataFrame()

        clean_summary = selected_df[[c for c in selected_df.columns if not str(c).startswith("_")]]
        clean_raw = raw_export_df[[c for c in raw_export_df.columns if not str(c).startswith("_")]] if not raw_export_df.empty else pd.DataFrame()

        from PySide6.QtWidgets import QFileDialog
        default_name = f"Flag16_Repeated_Payments_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Export Flag 16 Excel Report", default_name, "Excel Files (*.xlsx)")
        if not path:
            return

        try:
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                clean_summary.to_excel(writer, sheet_name="Grouped Summary", index=False)
                if not clean_raw.empty:
                    clean_raw.to_excel(writer, sheet_name="Raw Flagged Rows", index=False)
            QMessageBox.information(self, "Export Successful", f"Flag 16 report exported successfully to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", f"Failed to export Excel file:\n{str(e)}")

    def _toggle_all_selection(self, checked: bool):
        model = self._tree.model()
        if not model or not hasattr(model, "_df"):
            return

        model_df = model._df

        if self._current_view == "summary":
            orig_df = self._result["flagged_df"]
            raw_df = self._result["raw_flagged_df"]

            model_df["_selected"] = checked
            orig_df["_selected"] = checked

            if not raw_df.empty:
                raw_df["_selected"] = checked
        else:
            raw_df = self._result["raw_flagged_df"]
            summary_df = self._result["flagged_df"]

            model_df["_selected"] = checked
            raw_df.loc[model_df.index, "_selected"] = checked

            if not summary_df.empty:
                summary_df["_selected"] = checked

        model.layoutChanged.emit()

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_check_changed(self, row=None, orig_idx=None, checked=None):
        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        if row is None or orig_idx is None or checked is None:
            # Full sync fallback
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                raw_df = self._result["raw_flagged_df"]

                orig_df["_selected"] = model_df["_selected"]

                if not raw_df.empty and "_key" in orig_df.columns and "_key" in raw_df.columns:
                    sel_series = orig_df.set_index("_key")["_selected"]
                    raw_df["_selected"] = raw_df["_key"].map(sel_series).fillna(False)
            else:
                model_df = model._df
                raw_df = self._result["raw_flagged_df"]
                summary_df = self._result["flagged_df"]

                for r_idx, o_idx in enumerate(self.row_idx_map):
                    if o_idx is not None and not isinstance(o_idx, dict):
                        raw_df.at[o_idx, "_selected"] = model_df.at[o_idx, "_selected"]

                if not raw_df.empty and not summary_df.empty and "_key" in raw_df.columns and "_key" in summary_df.columns:
                    any_checked = raw_df.groupby("_key")["_selected"].any()
                    summary_df["_selected"] = summary_df["_key"].map(any_checked).fillna(False)
        else:
            # 1-click single-row key sync
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                raw_df = self._result["raw_flagged_df"]

                orig_df.at[orig_idx, "_selected"] = checked

                if "_key" in model_df.columns and "_key" in raw_df.columns:
                    key_val = str(model_df.at[orig_idx, "_key"]).strip()
                    if not raw_df.empty:
                        raw_df.loc[raw_df["_key"].astype(str).str.strip() == key_val, "_selected"] = checked
            else:
                model_df = model._df
                raw_df = self._result["raw_flagged_df"]
                summary_df = self._result["flagged_df"]

                raw_df.at[orig_idx, "_selected"] = checked

                if "_key" in model_df.columns and "_key" in summary_df.columns:
                    key_val = str(model_df.at[orig_idx, "_key"]).strip()
                    any_checked = raw_df.loc[raw_df["_key"].astype(str).str.strip() == key_val, "_selected"].any()
                    if not summary_df.empty:
                        summary_df.loc[summary_df["_key"].astype(str).str.strip() == key_val, "_selected"] = any_checked

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _run_analysis(self):
        self._current_view = "summary"
        self._view_toggle_btn.setText("Next 🡢")
        self._bottom_widget.hide()

        self._status_label.setText("⏳  Running analysis…")
        self._status_label.setStyleSheet("color: yellow; font-size: 12px;")
        self._set_export_buttons_state(False)
        self._rerun_btn.setEnabled(False)
        self._progress.show()
        self._progress.setRange(0, 0)

        self._analysis_worker = AnalysisWorker(lambda: run_analysis(self._db, self._table))
        self._analysis_worker.finished.connect(self._on_analysis_finished)
        self._analysis_worker.start()

    def _on_analysis_finished(self, r: dict):
        main_win = self.window()
        if hasattr(main_win, "end_progress_overlay"):
            main_win.end_progress_overlay()

        self._rerun_btn.setEnabled(True)
        self._progress.hide()

        if r.get("error"):
            self._status_label.setText(f"❌ Analysis failed: {r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r
        self._show_result(self._result)

    def _show_result(self, r: dict):
        if r.get("error"):
            self._status_label.setText(f"❌  {r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r

        for df_key in ["flagged_df", "raw_flagged_df", "detail_df"]:
            if df_key in r and isinstance(r[df_key], pd.DataFrame):
                r[df_key] = r[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        total_accounts = r.get("unique_accounts", 0)
        total_cases    = r.get("total_cases", 0)
        total_payments = r.get("total_payments", r.get("detail_rows", 0))
        total_amount   = r.get("total_amount", 0.0)

        self._card_accounts.setText(f"{total_accounts:,}")
        self._card_cases.setText(f"{total_cases:,}")
        self._card_payments.setText(f"{total_payments:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        df = r["flagged_df"]
        raw_df = r["raw_flagged_df"]

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        if df.empty:
            self._status_label.setText("No repeated same-amount payment records found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Found {total_payments:,} repeated payments across {total_accounts:,} accounts ({total_cases:,} clusters)"
        self._status_label.setText(status_text)
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")

        if not self._filter_manager:
            self._filter_manager = sheet_filter.SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)

        self._populate_tree(df)
        self._set_export_buttons_state(True)
        self._view_toggle_btn.setEnabled(True)

    def _populate_tree(self, df: pd.DataFrame):
        if self._result is None or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            if df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No records found."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "Account Number": 150, "Amount": 120, "Amount Paid": 120,
                "Total Payments": 110, "Distinct Vouchers": 120, "Cluster Share Pct": 120,
                "Total Cluster Disbursed": 160, "Total Account Repeated": 160,
                "Risk Level": 100, "Risk Score": 90, "Min Interval (Days)": 130,
                "Date Span": 160, "Cross-DDO": 90, "DDO Count": 90, "Cross-Treasury": 100,
                "Treasury Count": 100, "Name Variation": 110, "Party Names": 200, "Party Codes": 120,
                "Common Reference": 150, "Voucher Numbers": 180, "Observation": 260
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            acc_col = "Account Number" if "Account Number" in cols else ("Account_Number" if "Account_Number" in cols else "")
            amt_col = "Amount" if "Amount" in cols else ("Amount_Paid" if "Amount_Paid" in cols else "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            for idx, row in df.iterrows():
                acc = str(row.get(acc_col, "")).strip() if acc_col else ""

                # Insert blank separator between different account groups
                if acc_col and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col, "Total_Cluster_Disbursed", "Total Cluster Disbursed", "Total_Account_Repeated", "Total Account Repeated"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("Cluster_Share_Pct", "Cluster Share Pct", "Share_Pct"):
                        try:
                            if isinstance(val, (int, float)):
                                values.append(f"{float(val):.2f}%")
                            elif str(val).endswith("%"):
                                values.append(f"{float(str(val).replace('%', '')):.2f}%")
                            else:
                                values.append(f"{float(val):.2f}%")
                        except Exception:
                            values.append(val)
                    else:
                        values.append(val)

                row_data.append(values)
                self.row_idx_map.append(idx)

            model = PandasTableModel(
                df, row_data, headers, widths, self.row_idx_map,
                amount_col_idx=amt_col_idx,
                on_check_changed=self._on_check_changed
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)
            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

        else:  # raw detail view
            summary_df = self._result["flagged_df"]
            if self._filter_manager:
                try:
                    summary_df = self._filter_manager.get_filtered_df()
                except Exception:
                    pass

            if not summary_df.empty and "_selected" in summary_df.columns:
                summary_df = summary_df[summary_df["_selected"] == True]

            if summary_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No checked records found in summary view."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            raw_df = self._result["raw_flagged_df"]
            if "_key" in summary_df.columns and "_key" in raw_df.columns:
                active_keys = set(summary_df["_key"].dropna().unique())
                filtered_raw_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
            else:
                active_accounts = summary_df["Account Number"].dropna().astype(str).str.strip().tolist()
                seen_accounts = set(active_accounts)
                acc_c = next((c for c in raw_df.columns if "account" in str(c).lower()), None)
                if acc_c:
                    filtered_raw_df = raw_df[raw_df[acc_c].astype(str).str.strip().isin(seen_accounts)].copy()
                else:
                    filtered_raw_df = raw_df.copy()

            if filtered_raw_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No detail records for selected clusters."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in filtered_raw_df.columns if not str(c).startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Account_Number": 150, "Account Number": 150,
                "Amount_Paid": 120, "Amount Paid": 120, "Amount": 120,
                "Voucher_Number": 110, "Voucher No": 110, "Date_Of_Payment": 120, "Voucher Date": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            amt_col = next((c for c in cols if "amount" in c.lower() or "amt" in c.lower()), None)
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            row_data = []
            self.row_idx_map = []

            for idx, row in filtered_raw_df.iterrows():
                values = [""]
                for col in cols:
                    val = row[col]
                    if col == amt_col:
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    else:
                        values.append(val)
                row_data.append(values)
                self.row_idx_map.append(idx)

            model = PandasTableModel(
                filtered_raw_df, row_data, headers, widths, self.row_idx_map,
                amount_col_idx=amt_col_idx,
                on_check_changed=self._on_check_changed
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)
            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

    def _initiate_epay_status(self):
        try:
            from epay_status_dialog import EpayStatusDialog
            dlg = EpayStatusDialog(self._tree, self)
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, "E-Payment Status", f"Could not launch E-Payment dialog: {e}")

    def _initiate_voucher_download(self):
        try:
            from voucher_download_dialog import VoucherDownloadDialog
            dlg = VoucherDownloadDialog(self._tree, self)
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, "Download Voucher", f"Could not launch Voucher Download dialog: {e}")

    def _on_table_cell_clicked(self, index):
        pass


if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    window = Flag16UI()
    window.setWindowTitle("Flag 16: Repeated Same-Amount Non-Salary Payments Across Vouchers")
    window.resize(1200, 750)
    window.show()
    sys.exit(app.exec())


