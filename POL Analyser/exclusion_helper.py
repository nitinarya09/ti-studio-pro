# -*- coding: utf-8 -*-
"""
TI Studio Pro — Centralized Global Party Exclusion Helper
Provides high-speed, uniform party and beneficiary exclusion across all
audit checks (DuckDB SIMD and Pandas in-memory analysis).
"""

import re
import os
import pandas as pd


def get_exclusion_keywords():
    """Returns the list of active exclusion keywords from settings_manager."""
    try:
        import settings_manager
        kws = settings_manager.get_setting("global_exclusions", "party_name_keywords")
        if kws and isinstance(kws, (list, tuple, set)):
            return [str(k).strip() for k in kws if str(k).strip()]
    except Exception:
        pass
    return []


def is_exclusions_enabled():
    """Checks whether global exclusions are enabled (defaults to True)."""
    try:
        import settings_manager
        enabled = settings_manager.get_setting("global_exclusions", "enabled")
        if enabled is not None:
            if isinstance(enabled, str):
                return enabled.strip().lower() in ("true", "1", "yes")
            return bool(enabled)
    except Exception:
        pass
    return True


def get_exclusion_regex():
    """Returns compiled regex pattern string for DuckDB / Python or None."""
    if not is_exclusions_enabled():
        return None
    kws = get_exclusion_keywords()
    if not kws:
        return None
    clean_kws = []
    for k in kws:
        ks = str(k).strip()
        if not ks:
            continue
        esc = re.escape(ks)
        if len(ks) <= 4 and re.fullmatch(r"[A-Za-z0-9]+", ks):
            clean_kws.append(rf"\b{esc}\b")
        else:
            clean_kws.append(esc)
    return ("(?i)(" + "|".join(clean_kws) + ")") if clean_kws else None


def duck_clean_acc_expr(col_name: str, alias: str = "") -> str:
    """DuckDB expression stripping spaces, hyphens, and trailing .0 from account strings."""
    ref = f'{alias}."{col_name}"' if alias else f'"{col_name}"'
    return f"trim(regexp_replace(regexp_replace(CAST({ref} AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0+$', ''))"


def duck_clean_amount_expr(col_name: str, alias: str = "") -> str:
    """DuckDB expression safely casting numeric or comma/currency-formatted strings to DOUBLE."""
    ref = f'{alias}."{col_name}"' if alias else f'"{col_name}"'
    cleaned = f"NULLIF(replace(replace(replace(trim(CAST({ref} AS VARCHAR)), ',', ''), '₹', ''), ' ', ''), '')"
    return f"TRY_CAST({cleaned} AS DOUBLE)"


def sqlite_clean_acc_expr(col_ref: str) -> str:
    """SQLite expression stripping spaces, hyphens, and trailing .0 from account strings."""
    base = f"replace(replace(trim(CAST({col_ref} AS TEXT)), '-', ''), ' ', '')"
    return f"(CASE WHEN substr({base}, length({base}) - 1) = '.0' THEN substr({base}, 1, length({base}) - 2) ELSE {base} END)"


def duck_major_head_clause(major_heads, table_cols, mh_col=None, vch_col=None, alias: str = "") -> str:
    """
    Build DuckDB Major Head filter stripping '.0' and falling back to Voucher_Number
    when Major_Head column is missing, NULL, or blank for a row.
    """
    if not major_heads:
        return ""
    if isinstance(major_heads, str):
        clean_mhs = [x.strip().upper() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]
    else:
        clean_mhs = [str(x).strip().upper() for x in major_heads if str(x).strip() and str(x).strip().upper() != "ALL"]
    if not clean_mhs:
        return ""

    resolved_mh = mh_col if (mh_col and mh_col in table_cols) else next(
        (c for c in table_cols if str(c).lower().replace(" ", "_") in ("major_head", "mh")), None
    )
    resolved_vch = vch_col if (vch_col and vch_col in table_cols) else next(
        (c for c in table_cols if str(c).lower().replace(" ", "_") in ("voucher_number", "vouchernumber", "voucher_no")), None
    )

    mh_ref = f'{alias}."{resolved_mh}"' if (resolved_mh and alias) else (f'"{resolved_mh}"' if resolved_mh else None)
    vch_ref = f'{alias}."{resolved_vch}"' if (resolved_vch and alias) else (f'"{resolved_vch}"' if resolved_vch else None)

    mh_clauses = []
    for mh in clean_mhs:
        mh_clean = str(mh).strip().upper().replace("'", "''")
        if not mh_clean:
            continue
        if mh_clean.endswith(".0"):
            mh_clean = mh_clean[:-2]
        mh_norm_expr = f"regexp_replace(upper(trim(CAST({mh_ref} AS VARCHAR))), '\\.0+$', '')" if mh_ref else None
        vch_cond = f"(CAST({vch_ref} AS VARCHAR) LIKE '%/{mh_clean}/%' OR CAST({vch_ref} AS VARCHAR) LIKE '{mh_clean}/%')" if vch_ref else None
        if mh_norm_expr and vch_cond:
            mh_clauses.append(
                f"({mh_norm_expr} = '{mh_clean}' OR (({mh_ref} IS NULL OR trim(CAST({mh_ref} AS VARCHAR)) = '') AND {vch_cond}))"
            )
        elif mh_norm_expr:
            mh_clauses.append(f"{mh_norm_expr} = '{mh_clean}'")
        elif vch_cond:
            mh_clauses.append(vch_cond)
    return (" AND (" + " OR ".join(mh_clauses) + ")") if mh_clauses else ""


def duck_ym_expr(col_date: str, alias: str = "") -> str:
    """DuckDB expression extracting 'YYYY-MM' across DD/MM/YYYY, YYYY-MM-DD, timestamps, and DD-Mon-YYYY."""
    ref = f'{alias}."{col_date}"' if alias else f'"{col_date}"'
    raw = f"trim(CAST({ref} AS VARCHAR))"
    parsed_dt = (
        f"COALESCE("
        f"TRY_STRPTIME({raw}, '%d/%m/%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y-%m-%d')::DATE, "
        f"TRY_STRPTIME({raw}, '%d-%m-%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y/%m/%d')::DATE, "
        f"TRY_STRPTIME({raw}, '%d-%b-%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y-%m-%d %H:%M:%S')::DATE, "
        f"TRY_STRPTIME({raw}, '%d/%m/%Y %H:%M:%S')::DATE, "
        f"TRY_CAST({ref} AS DATE))"
    )
    regex_fallback = (
        f"CASE "
        f"WHEN regexp_matches({raw}, '^[0-9]{{4}}[-/.]') THEN "
        f"  regexp_extract({raw}, '^([0-9]{{4}})[-/.]([0-9]{{1,2}})', 1) || '-' || lpad(regexp_extract({raw}, '^([0-9]{{4}})[-/.]([0-9]{{1,2}})', 2), 2, '0') "
        f"WHEN regexp_matches({raw}, '^[0-9]{{1,2}}[-/.]') THEN "
        f"  regexp_extract({raw}, '^[0-9]{{1,2}}[-/.]([0-9]{{1,2}})[-/.]([0-9]{{4}})', 2) || '-' || lpad(regexp_extract({raw}, '^[0-9]{{1,2}}[-/.]([0-9]{{1,2}})[-/.]([0-9]{{4}})', 1), 2, '0') "
        f"ELSE '' END"
    )
    return f"COALESCE(strftime({parsed_dt}, '%Y-%m'), {regex_fallback})"


def apply_duckdb_exclusions(con, table_name_or_ref, acc_col, name_col, alias: str = ""):
    """
    Applies global party exclusions directly in a DuckDB connection.
    Excludes both:
    1. All accounts linked to any transaction with an excluded party name.
    2. Any transaction directly matching an excluded party name.
    
    Returns a SQL WHERE clause fragment to append to queries, e.g.:
    " AND _acc_norm NOT IN (SELECT _acc FROM _excluded_accs) AND NOT regexp_matches(...) "
    or "" if exclusions are disabled / empty.
    """
    if not is_exclusions_enabled():
        return ""
    regex_pattern = get_exclusion_regex()
    if not regex_pattern or not name_col:
        return ""

    try:
        acc_expr = f"trim(regexp_replace(regexp_replace(CAST(\"{acc_col}\" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0+$', ''))" if acc_col else "''"
        acc_expr_q = duck_clean_acc_expr(acc_col, alias=alias) if acc_col else "''"
        name_ref = f'{alias}."{name_col}"' if alias else f'"{name_col}"'
        
        con.execute("DROP TABLE IF EXISTS _distinct_parties;")
        con.execute("DROP TABLE IF EXISTS _excluded_accs;")
        
        con.execute(f"""
        CREATE TEMP TABLE _distinct_parties AS
        SELECT DISTINCT "{name_col}" as _name, {acc_expr} as _acc
        FROM {table_name_or_ref}
        WHERE "{name_col}" IS NOT NULL AND trim(CAST("{name_col}" AS VARCHAR)) != '';

        CREATE TEMP TABLE _excluded_accs AS
        SELECT DISTINCT _acc
        FROM _distinct_parties
        WHERE _acc IS NOT NULL AND _acc != ''
          AND regexp_matches(_name, $${regex_pattern}$$);
        """)

        where_clauses = [f"NOT regexp_matches(CAST({name_ref} AS VARCHAR), $${regex_pattern}$$)"]
        if acc_col:
            where_clauses.append(f"{acc_expr_q} NOT IN (SELECT _acc FROM _excluded_accs WHERE _acc IS NOT NULL)")

        return " AND (" + " AND ".join(where_clauses) + ")"
    except Exception as e:
        print(f"[exclusion_helper] DuckDB exclusion error: {e}")
        return ""


def filter_dataframe_exclusions(df, acc_col=None, name_col=None):
    """
    In-memory pandas filtering using compiled regex.
    Excludes any row where Party_Name matches an exclusion keyword,
    AND excludes all rows for any account that has at least one matching transaction.
    """
    if df is None or df.empty or not is_exclusions_enabled():
        return df

    kws = get_exclusion_keywords()
    if not kws:
        return df

    # Find party name column if not passed
    if not name_col:
        for c in df.columns:
            if c.lower().replace(" ", "_") in ("party_name", "partyname", "beneficiary_name", "name"):
                name_col = c
                break
    if not name_col or name_col not in df.columns:
        return df

    # Find account number column if not passed
    if not acc_col:
        for c in df.columns:
            if c.lower().replace(" ", "_") in ("account_number", "accountnumber", "account_no", "acc_number", "acc_no"):
                acc_col = c
                break

    try:
        regex_pattern = get_exclusion_regex()
        if not regex_pattern:
            return df
        pattern = re.compile(regex_pattern)

        unique_names = df[name_col].dropna().unique()
        matched_names = set(n for n in unique_names if pattern.search(str(n)))

        if not matched_names:
            return df

        # Row mask directly matching party names
        direct_match_mask = df[name_col].isin(matched_names)

        if acc_col and acc_col in df.columns:
            # Accounts with at least one matching transaction
            matching_rows = df[direct_match_mask]
            excluded_accs = set(matching_rows[acc_col].dropna().astype(str).str.strip())
            excluded_accs.discard("")
            excluded_accs.discard("nan")
            excluded_accs.discard("None")

            acc_series = df[acc_col].astype(str).str.strip()
            total_exclude_mask = direct_match_mask | acc_series.isin(excluded_accs)
            return df[~total_exclude_mask].copy().reset_index(drop=True)
        else:
            return df[~direct_match_mask].copy().reset_index(drop=True)
    except Exception as e:
        print(f"[exclusion_helper] DataFrame exclusion error: {e}")
        return df
