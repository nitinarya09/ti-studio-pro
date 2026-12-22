# -*- coding: utf-8 -*-
"""
TI Studio Pro — VLC Data Linker Module
Handles parsing of PoL voucher strings, financial year conversion, VLC Excel file validation,
and high-performance matching between Merged PoL dataset and VLC dataset.
"""

import os
import re
import duckdb
import pandas as pd
import numpy as np


def format_int_or_clean(v):
    """
    Converts float values like 12.0 to integer 12.
    Converts string representations like '12.0' to '12', and '3.0, 6.0, 1.0' to '3, 6, 1'.
    Preserves true float values (e.g. 12.5).
    Returns None for NaN/nulls.
    """
    if pd.isna(v) or v is None:
        return None

    if isinstance(v, (int, np.integer)):
        return int(v)

    if isinstance(v, (float, np.floating)):
        if np.isnan(v) or np.isinf(v):
            return None
        if v == int(v):
            return int(v)
        return v

    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            fv = float(s)
            if fv == int(fv):
                return int(fv)
        except ValueError:
            pass
        if '.' in s:
            s = re.sub(r'\b(\d+)\.0+\b', r'\1', s)
        return s

    return v


def parse_pol_voucher(voucher_str):
    """
    Parses PoL voucher string into (major_head, month, fy_str, voucher_no).
    Example input: '140/2052/042023-24/0055'
    Extracts:
      Major Head = '2052'
      Month = '04'
      Financial Year = '2023-24'
      Voucher Number = '0055'
    Returns (None, None, None, None) if parsing fails.
    """
    if pd.isna(voucher_str) or not voucher_str:
        return None, None, None, None

    v_str = str(voucher_str).strip()
    parts = [p.strip() for p in v_str.split('/') if p.strip()]

    if len(parts) < 4:
        return None, None, None, None

    # Expected format: 140 / Major Head / Month+FY / Voucher Number
    major_head = parts[1]
    month_fy = parts[2]
    voucher_no = parts[3]

    # Parse month_fy: e.g. '042023-24' or '042023-2024'
    if len(month_fy) >= 6 and month_fy[:2].isdigit():
        month = month_fy[:2]
        fy_str = month_fy[2:]
    else:
        # Fallback regex if formatting varies
        match = re.match(r'^(\d{2})(\d{4}.*)$', month_fy)
        if match:
            month = match.group(1)
            fy_str = match.group(2)
        else:
            return None, None, None, None

    return major_head, month, fy_str, voucher_no


def convert_fy_to_calendar_year(month_str, fy_str):
    """
    Converts Financial Year + Month into Calendar Year.
    Rule:
      If Month is 01, 02, 03: Calendar Year = Ending Year of FY (e.g., 2024 for FY 2023-24)
      If Month is 04 to 12: Calendar Year = Starting Year of FY (e.g., 2023 for FY 2023-24)
    """
    try:
        m = int(month_str)
    except (ValueError, TypeError):
        return None

    if not fy_str:
        return None

    # Extract 4-digit start year from fy_str (e.g., '2023-24' or '2023-2024' -> 2023)
    start_year_match = re.search(r'(\d{4})', str(fy_str))
    if not start_year_match:
        return None

    start_year = int(start_year_match.group(1))

    if m in (1, 2, 3):
        return start_year + 1
    elif 4 <= m <= 12:
        return start_year
    else:
        return None


def _normalize_key(mh, month, year, vno):
    """
    Normalizes composite key (Major Head, Month, Year, Voucher Number) for flexible matching.
    """
    if mh is None or month is None or year is None or vno is None:
        return None

    try:
        # Clean Major Head
        mh_clean = str(mh).strip().lstrip('0')
        if not mh_clean:
            mh_clean = '0'

        # Clean Month (integer value)
        m_clean = str(int(month))

        # Clean Year (integer value)
        y_clean = str(int(year))

        # Clean Voucher Number (stripped leading zeros)
        vno_str = str(vno).strip()
        # Handle decimal floats like '55.0'
        if '.' in vno_str and vno_str.replace('.', '', 1).isdigit():
            vno_str = str(int(float(vno_str)))
        vno_clean = vno_str.lstrip('0')
        if not vno_clean:
            vno_clean = '0'

        return (mh_clean, m_clean, y_clean, vno_clean)
    except Exception:
        return None


def validate_vlc_columns(df):
    """
    Validates required VLC matching and display columns.
    Matching columns: Month (H), Year (I), Major Head (J), Voucher Number (K)
    Display columns: MONTH, YEAR, SEC_MHCD, VOU_NO, GNCD, GHCD, SHCD, DHCD, SDCD, AMOUNT, REFUND, DDO_CD
    Returns (is_valid, missing_columns, col_mapping)
    """
    # Column requirements mapping: normalized target -> expected names / fallbacks
    required_matches = {
        'MONTH': ['MONTH', 'Month', 'MON', 'Mon'],
        'YEAR': ['YEAR', 'Year', 'FIN_YEAR', 'YR'],
        'SEC_MHCD': ['SEC_MHCD', 'MAJOR_HEAD', 'MAJOR HEAD', 'Major Head', 'MHCD', 'MH'],
        'VOU_NO': ['VOU_NO', 'VOUCHER_NO', 'VOUCHER NUMBER', 'Voucher Number', 'VNO', 'VOUCHER_NUM', 'VOUCHER']
    }

    cols = list(df.columns)
    col_mapping = {}
    missing = []

    # Map matching columns by position fallback if header row has generic/positional names
    # Column H = idx 7, Column I = idx 8, Column J = idx 9, Column K = idx 10
    for target_key, candidate_names in required_matches.items():
        found_col = None
        for candidate in candidate_names:
            for actual_col in cols:
                if str(actual_col).strip().upper() == candidate.upper():
                    found_col = actual_col
                    break
            if found_col:
                break

        if not found_col:
            # Fallback by column position index if dataframe has enough columns
            pos_map = {'MONTH': 7, 'YEAR': 8, 'SEC_MHCD': 9, 'VOU_NO': 10}
            idx = pos_map[target_key]
            if len(cols) > idx:
                found_col = cols[idx]

        if found_col:
            col_mapping[target_key] = found_col
        else:
            missing.append(target_key)

    # Additional VLC display columns needed
    vlc_display_candidates = {
        'GNCD': ['GNCD', 'GRANT_NO', 'GRANT NO', 'GRANT', 'GN'],
        'GHCD': ['GHCD', 'GROUP_HEAD', 'GROUP HEAD', 'SUB_MAJOR_HEAD', 'GH'],
        'SHCD': ['SHCD', 'SCHEME_HEAD', 'SCHEME HEAD', 'SCHEME_CODE', 'SUB_HEAD', 'SH'],
        'DHCD': ['DHCD', 'DETAIL_HEAD', 'DETAIL HEAD', 'DETAIL_HEAD_CODE', 'DH'],
        'SDCD': ['SDCD', 'SUB_DETAIL_HEAD', 'SUB DETAIL HEAD', 'SD'],
        'AMOUNT': ['AMOUNT', 'NET_AMOUNT', 'AMT', 'VLC_AMOUNT', 'TOTAL_AMOUNT'],
        'REFUND': ['REFUND', 'REFUND_AMOUNT', 'REF_AMOUNT'],
        'DDO_CD': ['DDO_CD', 'DDO_CODE', 'DDO CODE', 'DDO']
    }
    for req, candidates in vlc_display_candidates.items():
        found_col = None
        for cand in candidates:
            for actual_col in cols:
                if str(actual_col).strip().upper() == cand.upper():
                    found_col = actual_col
                    break
            if found_col:
                break
        col_mapping[req] = found_col

    is_valid = len(missing) == 0
    return is_valid, missing, col_mapping


def link_pol_vlc_data(pol_df=None, vlc_file_path=None, progress_cb=None, sqlite_db_path=None, table_name="ddo_payments", cancel_callback=None, vlc_df=None):
    """
    Links PoL DataFrame or SQLite table with VLC Excel/CSV file or in-memory DataFrame using high-speed DuckDB SIMD matching.
    Pre-filters VLC records by PoL voucher keys to scale gracefully to 20M+ rows with minimal memory footprint.
    Preserves all PoL records.
    Filters output columns to specified PoL and VLC fields (prefixed with VLC_).
    """
    if cancel_callback and cancel_callback():
        raise InterruptedError("POL merge cancelled by user.")

    if progress_cb:
        progress_cb(10, "Inspecting VLC dataset...")

    has_file = bool(vlc_file_path and os.path.exists(vlc_file_path))
    has_df = vlc_df is not None and (not hasattr(vlc_df, 'empty') or not vlc_df.empty)

    if not has_file and not has_df:
        raise ValueError("Neither a valid vlc_file_path nor a non-empty vlc_df DataFrame was provided.")

    con = duckdb.connect()

    # Configure safety limits and disk spilling to prevent OutOfMemoryException
    try:
        import psutil
        avail_mem = psutil.virtual_memory().available
        mem_limit_gb = min(2, max(1, int(avail_mem * 0.4 / (1024**3))))
    except Exception:
        mem_limit_gb = 1

    con.execute(f"PRAGMA memory_limit='{mem_limit_gb}GB'; PRAGMA threads=4;")
    con.execute("PRAGMA preserve_insertion_order=false;")

    temp_dir = os.path.join(os.environ.get("TEMP", "."), "duckdb_vlc_spill")
    try:
        os.makedirs(temp_dir, exist_ok=True)
        temp_dir_clean = os.path.abspath(temp_dir).replace('\\', '/')
        con.execute(f"PRAGMA temp_directory='{temp_dir_clean}';")
    except Exception:
        pass

    # Determine POL source (Direct SQLite or In-Memory DataFrame)
    if sqlite_db_path and os.path.exists(sqlite_db_path) and (pol_df is None or (hasattr(pol_df, 'empty') and pol_df.empty)):
        db_clean = os.path.abspath(sqlite_db_path).replace('\\', '/')
        con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")
        pol_source = f'sqldb."{table_name}"'
        pol_cols = [c[0] for c in con.execute(f'SELECT * FROM {pol_source} LIMIT 0;').description]
    elif pol_df is not None and not pol_df.empty:
        con.register("pol_raw", pol_df)
        pol_source = "pol_raw"
        pol_cols = list(pol_df.columns)
    else:
        con.close()
        raise ValueError("No Merged PoL data available to link with VLC.")

    # Find voucher column in POL dataset
    pol_vno_col = None
    for col in pol_cols:
        if str(col).strip().lower().replace(' ', '_') in ('voucher_number', 'vouchernumber', 'vno', 'voucher_no'):
            pol_vno_col = col
            break
    if not pol_vno_col:
        pol_vno_col = 'Voucher_Number'

    # Determine VLC source (Direct In-Memory DataFrame, CSV, or Excel)
    if has_df:
        if vlc_df.empty:
            empty_stats = {
                "total_vlc": 0,
                "matched": 0,
                "unmatched": 0,
                "match_rate_pct": 0.0,
                "fvc_labour_count": 0,
                "fvc_labour_amount": 0.0,
                "aapda_count": 0,
                "aapda_amount": 0.0,
                "warning": "VLC DataFrame contains 0 data records."
            }
            if pol_df is not None and not pol_df.empty:
                con.close()
                return pol_df, empty_stats
            else:
                preview = con.execute(f"SELECT * FROM {pol_source} LIMIT 100;").df()
                con.close()
                return preview, empty_stats
        vlc_df_for_val = vlc_df
        con.register("vlc_raw", vlc_df)
        vlc_source = "vlc_raw"
    else:
        # Read preview/header from file for validation
        is_csv = vlc_file_path.lower().endswith('.csv')
        if is_csv:
            vlc_preview = None
            for enc in ('utf-8', 'latin1', 'cp1252'):
                try:
                    vlc_preview = pd.read_csv(vlc_file_path, nrows=50, encoding=enc)
                    break
                except Exception:
                    continue
            if vlc_preview is None:
                con.close()
                raise ValueError("Failed to read VLC CSV file.")
            if vlc_preview.empty:
                empty_stats = {
                    "total_vlc": 0,
                    "matched": 0,
                    "unmatched": 0,
                    "match_rate_pct": 0.0,
                    "fvc_labour_count": 0,
                    "fvc_labour_amount": 0.0,
                    "aapda_count": 0,
                    "aapda_amount": 0.0,
                    "warning": "VLC CSV file contains 0 data records."
                }
                if pol_df is not None and not pol_df.empty:
                    con.close()
                    return pol_df, empty_stats
                else:
                    preview = con.execute(f"SELECT * FROM {pol_source} LIMIT 100;").df()
                    con.close()
                    return preview, empty_stats

            vlc_df_for_val = vlc_preview
            clean_vlc_path = vlc_file_path.replace('\\', '/')
            vlc_source = f"read_csv('{clean_vlc_path}', header=true, quote='\"', all_varchar=true, ignore_errors=true)"
        else:
            try:
                vlc_df_excel = pd.read_excel(vlc_file_path, engine='calamine')
            except Exception:
                vlc_df_excel = pd.read_excel(vlc_file_path)
            if vlc_df_excel is None:
                con.close()
                raise ValueError("The uploaded VLC file could not be read.")
            if vlc_df_excel.empty:
                empty_stats = {
                    "total_vlc": 0,
                    "matched": 0,
                    "unmatched": 0,
                    "match_rate_pct": 0.0,
                    "fvc_labour_count": 0,
                    "fvc_labour_amount": 0.0,
                    "aapda_count": 0,
                    "aapda_amount": 0.0,
                    "warning": "VLC Excel file contains 0 data records."
                }
                if pol_df is not None and not pol_df.empty:
                    con.close()
                    return pol_df, empty_stats
                else:
                    preview = con.execute(f"SELECT * FROM {pol_source} LIMIT 100;").df()
                    con.close()
                    return preview, empty_stats

            vlc_df_for_val = vlc_df_excel
            con.register("vlc_raw", vlc_df_excel)
            vlc_source = "vlc_raw"

    if progress_cb:
        progress_cb(25, "Validating VLC columns...")

    is_valid, missing, col_map = validate_vlc_columns(vlc_df_for_val)
    if not is_valid:
        con.close()
        raise ValueError(f"VLC file is missing required column(s): {', '.join(missing)}")

    month_col = col_map['MONTH']
    year_col = col_map['YEAR']
    mh_col = col_map['SEC_MHCD']
    vno_col = col_map['VOU_NO']

    # Column expressions for display/code fields
    def _col_expr(key):
        actual = col_map.get(key)
        return f"NULLIF(trim(regexp_replace(CAST(v.\"{actual}\" AS VARCHAR), '\\\\.0$', '')), '')" if actual and actual in vlc_df_for_val.columns else "NULL"

    def _num_expr(key):
        actual = col_map.get(key)
        return f'TRY_CAST(v."{actual}" AS DOUBLE)' if actual and actual in vlc_df_for_val.columns else "0.0"

    expr_gn = _col_expr('GNCD')
    expr_gh = _col_expr('GHCD')
    expr_sh = _col_expr('SHCD')
    expr_dh = _col_expr('DHCD')
    expr_sd = _col_expr('SDCD')
    expr_ddo = _col_expr('DDO_CD')
    expr_amt = _num_expr('AMOUNT')
    expr_ref = _num_expr('REFUND')

    if progress_cb:
        progress_cb(40, "Indexing POL vouchers...")

    # Extract distinct voucher keys from POL dataset
    con.execute(f"""
    CREATE TEMP TABLE pol_keys AS
    SELECT DISTINCT
        ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 2), '\\.0$', ''), '0') as k_mh,
        TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) as k_m,
        CASE 
            WHEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) IN (1, 2, 3) 
            THEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER) + 1
            ELSE TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER)
        END as k_y,
        TRY_CAST(ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 4), '\\.0$', ''), '0') AS INTEGER) as k_vno,
        concat(
            ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 2), '\\.0$', ''), '0'),
            '_',
            CAST(TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) AS VARCHAR),
            '_',
            CAST(
                CASE 
                    WHEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) IN (1, 2, 3) 
                    THEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER) + 1
                    ELSE TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER)
                END AS VARCHAR
            ),
            '_',
            CAST(TRY_CAST(ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 4), '\\.0$', ''), '0') AS INTEGER) AS VARCHAR)
        ) as _norm_key
    FROM {pol_source}
    WHERE "{pol_vno_col}" IS NOT NULL 
      AND split_part("{pol_vno_col}", '/', 4) != ''
      AND TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) IS NOT NULL;
    """)

    if progress_cb:
        progress_cb(55, "Matching against VLC dataset...")

    # Pre-filter VLC records strictly to those matching POL vouchers, preventing massive 20M+ row memory explosion
    agg_sql = f"""
    CREATE TEMP TABLE vlc_agg AS
    WITH vlc_matched AS (
        SELECT 
            ltrim(regexp_replace(CAST(v."{mh_col}" AS VARCHAR), '\\.0$', ''), '0') as v_mh,
            TRY_CAST(v."{month_col}" AS INTEGER) as v_m,
            TRY_CAST(v."{year_col}" AS INTEGER) as v_y,
            TRY_CAST(v."{vno_col}" AS INTEGER) as v_vno,
            {expr_gn} as gn,
            {expr_gh} as gh,
            {expr_sh} as sh,
            {expr_dh} as dh,
            {expr_sd} as sd,
            {expr_ddo} as ddo,
            {expr_amt} as amt,
            {expr_ref} as ref
        FROM {vlc_source} v
        INNER JOIN pol_keys pk
            ON ltrim(regexp_replace(CAST(v."{mh_col}" AS VARCHAR), '\\.0$', ''), '0') = pk.k_mh
           AND TRY_CAST(v."{month_col}" AS INTEGER) = pk.k_m
           AND TRY_CAST(v."{year_col}" AS INTEGER) = pk.k_y
           AND TRY_CAST(v."{vno_col}" AS INTEGER) = pk.k_vno
    )
    SELECT 
        concat(v_mh, '_', CAST(v_m AS VARCHAR), '_', CAST(v_y AS VARCHAR), '_', CAST(v_vno AS VARCHAR)) as _norm_key,
        CAST(v_m AS VARCHAR) as VLC_MONTH,
        CAST(v_y AS VARCHAR) as VLC_YEAR,
        v_mh as VLC_SEC_MHCD,
        CAST(v_vno AS VARCHAR) as VLC_VOU_NO,
        string_agg(DISTINCT gn, ', ') as VLC_GNCD,
        string_agg(DISTINCT gh, ', ') as VLC_GHCD,
        string_agg(DISTINCT sh, ', ') as VLC_SHCD,
        string_agg(DISTINCT dh, ', ') as VLC_DHCD,
        string_agg(DISTINCT sd, ', ') as VLC_SDCD,
        string_agg(DISTINCT ddo, ', ') as VLC_DDO_CD,
        round(sum(COALESCE(amt, 0.0)), 2) as VLC_AMOUNT,
        round(sum(COALESCE(ref, 0.0)), 2) as VLC_REFUND
    FROM vlc_matched
    GROUP BY v_mh, v_m, v_y, v_vno;
    """
    if cancel_callback and cancel_callback():
        con.close()
        raise InterruptedError("POL merge cancelled by user.")
    con.execute(agg_sql)

    if progress_cb:
        progress_cb(75, "Joining VLC fields into POL dataset...")

    if cancel_callback and cancel_callback():
        con.close()
        raise InterruptedError("POL merge cancelled by user.")

    vlc_output_cols = [
        "VLC_MONTH", "VLC_YEAR", "VLC_SEC_MHCD", "VLC_VOU_NO",
        "VLC_GNCD", "VLC_GHCD", "VLC_SHCD", "VLC_DHCD", "VLC_SDCD",
        "VLC_AMOUNT", "VLC_REFUND", "VLC_DDO_CD"
    ]
    existing_to_exclude = ["_norm_key"] + [c for c in pol_cols if c.upper() in vlc_output_cols or c.upper().startswith("VLC_")]
    exclude_clause = ", ".join(f'"{c}"' for c in sorted(list(set(existing_to_exclude))))

    join_sql = f"""
    CREATE TEMP TABLE linked_result AS
    WITH pol_parsed AS (
        SELECT 
            *,
            concat(
                ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 2), '\\.0$', ''), '0'),
                '_',
                CAST(TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) AS VARCHAR),
                '_',
                CAST(
                    CASE 
                        WHEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 1, 2) AS INTEGER) IN (1, 2, 3) 
                        THEN TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER) + 1
                        ELSE TRY_CAST(substring(split_part("{pol_vno_col}", '/', 3), 3, 4) AS INTEGER)
                    END AS VARCHAR
                ),
                '_',
                CAST(TRY_CAST(ltrim(regexp_replace(split_part("{pol_vno_col}", '/', 4), '\\.0$', ''), '0') AS INTEGER) AS VARCHAR)
            ) as _norm_key
        FROM {pol_source}
    )
    SELECT 
        p.* EXCLUDE ({exclude_clause}),
        v.VLC_MONTH,
        v.VLC_YEAR,
        v.VLC_SEC_MHCD,
        v.VLC_VOU_NO,
        v.VLC_GNCD,
        v.VLC_GHCD,
        v.VLC_SHCD,
        v.VLC_DHCD,
        v.VLC_SDCD,
        v.VLC_AMOUNT,
        v.VLC_REFUND,
        v.VLC_DDO_CD
    FROM pol_parsed p
    LEFT JOIN vlc_agg v ON p._norm_key = v._norm_key;
    """
    con.execute(join_sql)

    if progress_cb:
        progress_cb(85, "Calculating match statistics...")

    total_pol_rows = int(con.execute("SELECT count(*) FROM linked_result;").fetchone()[0])
    matched_count = int(con.execute("SELECT count(VLC_VOU_NO) FROM linked_result;").fetchone()[0])
    match_rate = round(matched_count * 100.0 / total_pol_rows, 2) if total_pol_rows > 0 else 0.0

    stats = {
        'total_pol_rows': total_pol_rows,
        'matched_rows': matched_count,
        'unmatched_rows': total_pol_rows - matched_count,
        'match_rate_pct': match_rate
    }

    # If sqlite_db_path is provided, stream directly to SQLite to save memory
    if sqlite_db_path:
        if progress_cb:
            progress_cb(90, "Saving linked dataset directly to database...")
        db_path_clean = os.path.abspath(sqlite_db_path).replace('\\', '/')
        attached = [r[1] for r in con.execute("PRAGMA database_list;").fetchall()]
        if 'sqldb' not in attached:
            con.execute(f"ATTACH '{db_path_clean}' AS sqldb (TYPE SQLITE);")
        # Swap the table inside a transaction so a failure between DROP and CREATE
        # rolls back and leaves the existing POL table intact instead of destroying it.
        try:
            con.execute("BEGIN TRANSACTION;")
            con.execute(f"DROP TABLE IF EXISTS sqldb.{table_name};")
            con.execute(f"CREATE TABLE sqldb.{table_name} AS SELECT * FROM linked_result;")
            con.execute("COMMIT;")
        except Exception:
            try:
                con.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        con.execute("DETACH sqldb;")
        _recreate_sqlite_indexes(sqlite_db_path, table_name)

        preview_df = con.execute("SELECT * FROM linked_result LIMIT 100;").df()
        linked_df = preview_df
    else:
        if progress_cb:
            progress_cb(90, "Finalizing linked dataset...")
        linked_df = con.execute("SELECT * FROM linked_result;").df()

    if progress_cb:
        progress_cb(100, "VLC linking complete!")

    con.close()
    con = None
    try:
        from infrastructure.db_manager import trim_process_memory
        trim_process_memory()
    except Exception:
        pass
    return linked_df, stats


def _recreate_sqlite_indexes(sqlite_db_path, table_name):
    """Recreate essential SQLite query indexes using native sqlite3 after DuckDB DETACH."""
    import sqlite3 as _sq3

    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(table_name or "")):
        raise ValueError(f"Invalid SQLite table name: {table_name!r}")

    _sq_conn = None
    try:
        _sq_conn = _sq3.connect(sqlite_db_path, timeout=30.0)
        _sq_cur = _sq_conn.cursor()
        _existing_cols = {
            row[1] for row in _sq_cur.execute(f'PRAGMA table_info("{table_name}")').fetchall()
        }
        for idx_col in ["DDO_Code", "Amount_Paid", "Major_Head", "Voucher_No", "Date_Of_Payment", "Party_Name"]:
            if idx_col in _existing_cols:
                _sq_cur.execute(
                    f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_{idx_col.lower()}" ON "{table_name}" ("{idx_col}");'
                )
        _sq_conn.commit()
    except Exception as _e_idx:
        print(f"[vlc_logic] Notice: index recreation: {_e_idx}")
    finally:
        if _sq_conn is not None:
            _sq_conn.close()


def link_pol_and_vlc(pol_df=None, vlc_file_path=None, progress_callback=None, sqlite_db_path=None, table_name="ddo_payments", vlc_df=None):
    """
    Alias wrapper for link_pol_vlc_data ensuring backward compatibility.
    """
    return link_pol_vlc_data(
        pol_df=pol_df,
        vlc_file_path=vlc_file_path,
        progress_cb=progress_callback,
        sqlite_db_path=sqlite_db_path,
        table_name=table_name,
        vlc_df=vlc_df
    )


