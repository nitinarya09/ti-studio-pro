import pandas as pd
import polars as pl
import numpy as np
import math
import sqlite3
import warnings
import fastexcel  # Force PyInstaller to bundle fastexcel for Polars read_excel

# Suppress harmless Excel parsing formatting warnings
warnings.filterwarnings("ignore")
import os
import sys
import subprocess
import tempfile
import shutil
import re
import datetime
from concurrent.futures import ThreadPoolExecutor

# ── Database path ──────────────────────────────────────────────────────────────
# Always store the DB in the same folder as this script, regardless of what
# directory Python's working directory happens to be.  On Windows the cwd is
# often a system folder (e.g. C:\Windows\System32) that is read-only, which
# causes "unable to open database file".
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    try:
        from services.common import EXE_DIR, resolve_user_data_dir
        _DEFAULT_POL_DB_DIR = resolve_user_data_dir("pol_sessions", legacy_base=EXE_DIR, create=True)
    except Exception:
        _DEFAULT_POL_DB_DIR = os.path.dirname(os.path.abspath(sys.executable))
    DB_NAME = os.path.join(_DEFAULT_POL_DB_DIR, "payments.db")
else:
    DB_NAME = os.path.join(_SCRIPT_DIR, "payments.db")
TABLE_NAME  = "ddo_payments"

_DF_CACHE_RAW = None
_DF_CACHE_FILTERED = None
_DF_CACHE_EXCL_HASH = None
_DF_CACHE_DB_KEY = None
_CURRENT_FLAG_NUM = None   # tracks keyword list so cache reloads on change
_DF_CACHE_BY_DB = {}       # {normalized_db_path: {"raw": df_raw, "filtered": df_filtered, "excl_hash": hash, "mtime": mtime}}

# Pre-compiled regex patterns for high-throughput string operations
_RE_FY_1 = re.compile(r'^(\d{1,2})(\d{4})[-/](\d{2,4})$')
_RE_FY_2 = re.compile(r'^(\d{2})(\d{4})$')
_RE_COLLAPSE = re.compile(r'[\s\-_]+')


def fast_vectorized_date_parse(series):
    """Ultra-fast C-vectorized date parsing for large DataFrames."""
    if series is None or len(series) == 0:
        return series
    dt = pd.to_datetime(series, format="%d/%m/%Y", errors="coerce")
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="%Y-%m-%d", errors="coerce"))
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="%d-%m-%Y", errors="coerce"))
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="mixed", dayfirst=True, errors="coerce"))
    return dt


def _apply_global_exclusions(df: "pd.DataFrame") -> "pd.DataFrame":
    """
    Exclude entire account numbers from the dataset if ANY row for that account
    has a Party_Name containing one of the configured exclusion keywords, AND
    exclude any row directly matching an exclusion keyword.
    """
    if df is None or df.empty:
        return df

    try:
        import exclusion_helper
        return exclusion_helper.filter_dataframe_exclusions(df)
    except Exception as e:
        print(f"[merge_logic] Notice: exclusion_helper fallback: {e}")
        return df



def apply_bill_type_exclusions(df, flag_num=None, custom_exclusions=None):
    """
    Excludes rows whose Bill_Type matches any specified exclusion keywords or tags.
    Matching is case-insensitive and partial (substring).
    """
    if df is None or df.empty:
        return df

    bt_col = None
    for c in df.columns:
        c_clean = c.lower().replace(" ", "_").replace(".", "")
        if c_clean in ("bill_type", "billtype", "type_of_bill", "bill_category"):
            bt_col = c
            break

    if not bt_col:
        return df

    excl_list = []
    if flag_num:
        try:
            import settings_manager
            raw = settings_manager.get_setting(f"flag_{flag_num}", "exclude_bill_types")
            if raw:
                if isinstance(raw, str):
                    excl_list.extend([x.strip() for x in raw.split(",") if x.strip()])
                elif isinstance(raw, list):
                    excl_list.extend([str(x).strip() for x in raw if str(x).strip()])
        except Exception:
            pass

    if custom_exclusions:
        if isinstance(custom_exclusions, str):
            excl_list.extend([x.strip() for x in custom_exclusions.split(",") if x.strip()])
        elif isinstance(custom_exclusions, list):
            excl_list.extend([str(x).strip() for x in custom_exclusions if str(x).strip()])

    if not excl_list:
        return df

    bt_series_raw = df[bt_col].dropna().astype(str).str.upper()
    bt_series_collapsed = bt_series_raw.str.replace(r'[\s\-_]+', '', regex=True)

    matched_mask = pd.Series(False, index=df.index)
    for k in excl_list:
        k_str = str(k).strip().upper()
        if not k_str:
            continue
        # 1. Raw substring match (e.g. 'GRANT' matches 'GRANT-IN-AID', 'GRANT')
        matched_mask |= bt_series_raw.str.contains(re.escape(k_str), na=False)
        # 2. Whitespace/hyphen collapsed match (e.g. 'mptc66' matches 'MPTC 66', 'MPTC-66', 'MPTC66')
        k_collapsed = _RE_COLLAPSE.sub('', k_str)
        if k_collapsed:
            matched_mask |= bt_series_collapsed.str.contains(re.escape(k_collapsed), na=False)

    if matched_mask.any():
        return df[~matched_mask]
    return df


def decompose_voucher(val):
    """
    Parses raw voucher number (e.g. '180/4700/042021-22/0046') into:
    Treasury, Major_Head, Month, Year, Voucher_No
    Follows Indian Financial Year rule:
    e.g. 042021-22 -> Month: 04, Year: 2021 (month >= 4 -> start year)
    e.g. 022021-22 -> Month: 02, Year: 2022 (month < 4 -> end year)
    """
    if val is None or not isinstance(val, str):
        return None, None, None, None, None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None, None, None, None, None

    parts = s.split('/')
    if len(parts) >= 4:
        tr = parts[0].strip()
        mh = parts[1].strip()
        m_fy = parts[2].strip()
        vno = parts[3].strip()

        m = _RE_FY_1.match(m_fy)
        if m:
            m_int = int(m.group(1))
            month_str = f"{m_int:02d}"
            start_yr = int(m.group(2))
            end_yr_part = m.group(3)
            if len(end_yr_part) == 2:
                end_yr = (start_yr // 100) * 100 + int(end_yr_part)
            else:
                end_yr = int(end_yr_part)
            yr_str = str(start_yr if m_int >= 4 else end_yr)
            return tr, mh, month_str, yr_str, vno
        else:
            m2 = _RE_FY_2.match(m_fy)
            if m2:
                return tr, mh, m2.group(1), m2.group(2), vno
            return tr, mh, None, None, vno
    elif len(parts) == 3:
        return None, parts[0].strip(), None, None, parts[2].strip()
    elif len(parts) == 2:
        return None, parts[0].strip(), None, None, parts[1].strip()
    return None, None, None, None, s


def parse_voucher_decomposed(val):
    """Convenience helper returning decomposed voucher fields as a dict."""
    tr, mh, mo, yr, vn = decompose_voucher(val)
    return {
        "Treasury": tr,
        "Major_Head": mh,
        "Month": mo,
        "Year": yr,
        "Voucher_No": vn
    }


_DECOMPOSED_CHECKED = False
_DECOMPOSED_CHECKED_MTIMES = {}


def _sanitize_legacy_nul_bytes(db_name, table_name, c_list):
    """Strips embedded UTF-16LE NUL bytes in legacy pre-merged SQLite DBs in O(1) when already clean."""
    text_cols = [
        c for c in ("Bill_Type", "Account_Number", "Party_Name", "Voucher_Number",
                    "Bill_Reference_No", "DDO_Code", "DDO_Name")
        if c in c_list
    ]
    if not text_cols:
        return
    try:
        conn = sqlite3.connect(db_name, timeout=15.0)
        where_nul = " OR ".join(f'hex(CAST("{c}" AS BLOB)) LIKE \'%00%\'' for c in text_cols)
        has_nul = conn.execute(f'SELECT 1 FROM "{table_name}" WHERE {where_nul} LIMIT 1').fetchone()
        if has_nul:
            sel_cols = ", ".join(f'"{c}"' for c in text_cols)
            dirty_rows = conn.execute(f'SELECT rowid, {sel_cols} FROM "{table_name}" WHERE {where_nul}').fetchall()
            if dirty_rows:
                sets = ", ".join(f'"{c}" = ?' for c in text_cols)
                updates = []
                for row in dirty_rows:
                    rid = row[0]
                    cleaned = [
                        v.replace("\x00", "").strip() if isinstance(v, str) else v
                        for v in row[1:]
                    ]
                    updates.append(tuple(cleaned) + (rid,))
                conn.executemany(f'UPDATE "{table_name}" SET {sets} WHERE rowid = ?', updates)
                conn.commit()
        conn.close()
    except Exception as e:
        print(f"[merge_logic] NUL sanitize notice: {e}")


def ensure_decomposed_voucher_columns(db_name=DB_NAME, table_name=TABLE_NAME, force=False):
    """
    Checks if ddo_payments table has Treasury, Major_Head, Month, Year, Voucher_No,
    DDO_Code, and DDO_Name. If missing, enriches the table via high-speed migration.
    """
    global _DECOMPOSED_CHECKED, _DECOMPOSED_CHECKED_MTIMES
    if not os.path.exists(db_name):
        return False
    db_key = (os.path.normcase(os.path.abspath(db_name)), table_name)
    curr_mtime = os.path.getmtime(db_name)
    if not force and _DECOMPOSED_CHECKED_MTIMES.get(db_key) == curr_mtime:
        return True
    try:
        conn = sqlite3.connect(db_name, timeout=5.0)
        c_list = [r[1] for r in conn.execute(f'PRAGMA table_info("{table_name}");').fetchall()]
        conn.close()
        _sanitize_legacy_nul_bytes(db_name, table_name, c_list)

        # 1. Check and enrich DDO_Code and DDO_Name if missing or unpopulated
        needs_ddo = False
        if "DDO_Code" not in c_list or "DDO_Name" not in c_list:
            needs_ddo = True
        else:
            conn_chk = sqlite3.connect(db_name, timeout=5.0)
            has_val = conn_chk.execute(f'SELECT 1 FROM "{table_name}" WHERE DDO_Code IS NOT NULL AND DDO_Code != \'\' LIMIT 1').fetchone()
            conn_chk.close()
            if not has_val:
                needs_ddo = True

        if needs_ddo:
            import ddo_helper
            conn_ddo = sqlite3.connect(db_name, timeout=15.0)
            if "DDO_Code" not in c_list:
                try: conn_ddo.execute(f'ALTER TABLE "{table_name}" ADD COLUMN DDO_Code TEXT;')
                except Exception: pass
            if "DDO_Name" not in c_list:
                try: conn_ddo.execute(f'ALTER TABLE "{table_name}" ADD COLUMN DDO_Name TEXT;')
                except Exception: pass
            conn_ddo.commit()

            src_col = next((c for c in c_list if c.lower().replace(" ", "_") in ("source_file", "source")), None)
            if src_col:
                try: conn_ddo.execute(f'CREATE INDEX IF NOT EXISTS "idx_mig_ddo_src" ON "{table_name}"("{src_col}");')
                except Exception: pass

                distinct_srcs = conn_ddo.execute(f'SELECT DISTINCT "{src_col}" FROM "{table_name}" WHERE "{src_col}" IS NOT NULL').fetchall()
                for (s_val,) in distinct_srcs:
                    if s_val:
                        c_code, c_name = ddo_helper.resolve_ddo(s_val)
                        if c_code:
                            conn_ddo.execute(
                                f'UPDATE "{table_name}" SET DDO_Code = ?, DDO_Name = ? WHERE "{src_col}" = ? AND (DDO_Code IS NULL OR DDO_Code = \'\')',
                                (c_code, c_name, s_val)
                            )
                conn_ddo.commit()
                try: conn_ddo.execute('DROP INDEX IF EXISTS "idx_mig_ddo_src";')
                except Exception: pass

            # Fallback: check VLC_DDO_CD for any remaining empty rows
            if "VLC_DDO_CD" in c_list:
                distinct_vlc_ddos = conn_ddo.execute(f'SELECT DISTINCT VLC_DDO_CD FROM "{table_name}" WHERE (DDO_Code IS NULL OR DDO_Code = \'\') AND VLC_DDO_CD IS NOT NULL AND VLC_DDO_CD != \'\'').fetchall()
                for (vlc_code,) in distinct_vlc_ddos:
                    vlc_s = str(vlc_code).strip()
                    if vlc_s.endswith(".0"): vlc_s = vlc_s[:-2]
                    clean_code = ddo_helper.extract_ddo_code(vlc_s)
                    if clean_code:
                        clean_name = ddo_helper.get_ddo_name(clean_code)
                        conn_ddo.execute(
                            f'UPDATE "{table_name}" SET DDO_Code = ?, DDO_Name = ? WHERE VLC_DDO_CD = ? AND (DDO_Code IS NULL OR DDO_Code = \'\')',
                            (clean_code, clean_name, vlc_code)
                        )
                conn_ddo.commit()

            conn_ddo.close()

            # Refresh column list
            conn = sqlite3.connect(db_name, timeout=5.0)
            c_list = [r[1] for r in conn.execute(f'PRAGMA table_info("{table_name}");').fetchall()]
            conn.close()

        if all(col in c_list for col in ["Treasury", "Major_Head", "Month", "Year", "Voucher_No"]):
            _DECOMPOSED_CHECKED = True
            _DECOMPOSED_CHECKED_MTIMES[db_key] = os.path.getmtime(db_name) if os.path.exists(db_name) else curr_mtime
            return True

        v_col = next((c for c in c_list if c.lower().replace(" ", "_") in ("voucher_number", "raw_voucher_number", "voucher_no", "vch_no")), None)
        if not v_col:
            return False

        import duckdb
        db_clean = os.path.abspath(db_name).replace('\\', '/')
        con = duckdb.connect()
        con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")

        distinct_v = con.execute(f'SELECT DISTINCT "{v_col}" AS _vch_col FROM sqldb."{table_name}" WHERE "{v_col}" IS NOT NULL AND trim(CAST("{v_col}" AS VARCHAR)) != \'\'').df()

        records = []
        for v in distinct_v['_vch_col']:
            tr, mh, mo, yr, vn = decompose_voucher(v)
            records.append({'_vch_col': v, 'Treasury': tr, 'Major_Head': mh, 'Month': mo, 'Year': yr, 'Voucher_No': vn})

        map_df = pd.DataFrame(records)
        con.register("_voucher_map_tbl", map_df)

        new_cols_expr = []
        for c in c_list:
            new_cols_expr.append(f'p."{c}"')
            if c == v_col:
                new_cols_expr.append('m.Treasury')
                new_cols_expr.append('m.Major_Head')
                new_cols_expr.append('m.Month')
                new_cols_expr.append('m.Year')
                new_cols_expr.append('m.Voucher_No')

        select_clause = ",\n    ".join(new_cols_expr)
        con.execute(f"""
        CREATE OR REPLACE TABLE sqldb."{table_name}" AS
        SELECT {select_clause}
        FROM sqldb."{table_name}" p
        LEFT JOIN _voucher_map_tbl m ON p."{v_col}" = m._vch_col;
        """)
        con.close()

        conn_idx = sqlite3.connect(db_name, timeout=30.0)
        for col_name in ["Major_Head", "Treasury", "Month", "Year", "Voucher_No", "Bill_Type", "DDO_Code", "DDO_Name", "Amount_Paid"]:
            conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_{col_name.lower()}" ON "{table_name}" ("{col_name}");')
        conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_acc_amt" ON "{table_name}" ("Account_Number", "Amount_Paid");')
        conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_vch_amt" ON "{table_name}" ("Voucher_Number", "Amount_Paid");')
        conn_idx.close()
        _DECOMPOSED_CHECKED = True
        _DECOMPOSED_CHECKED_MTIMES[db_key] = os.path.getmtime(db_name) if os.path.exists(db_name) else curr_mtime
        return True
    except Exception as e:
        print(f"[merge_logic] ensure_decomposed_voucher_columns error: {e}")
        return False


def get_cached_df(db_name, table_name, force_reload=False, apply_exclusions=True, flag_num=None, columns=None):
    """
    Returns the cached DataFrame if available, otherwise loads it from the SQLite database.
    Uses DuckDB's multi-threaded C++ SQLite loader for lightning-fast reading on millions of rows.
    Ensures numeric columns like Amount_Paid are cast to numeric float64.
    Isolated per database path in _DF_CACHE_BY_DB for concurrent multi-auditor treasury sessions.
    """
    global _DF_CACHE_RAW, _DF_CACHE_FILTERED, _DF_CACHE_EXCL_HASH, _DF_CACHE_DB_KEY, _DF_CACHE_BY_DB

    target_db = db_name or DB_NAME
    db_key = os.path.normcase(os.path.abspath(target_db))
    curr_mtime = os.path.getmtime(target_db) if os.path.exists(target_db) else 0

    # Compute current exclusion keyword + enabled status hash to detect changes
    try:
        import settings_manager
        enabled = settings_manager.get_setting("global_exclusions", "enabled")
        kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
        excl_hash = hash((enabled, tuple(str(k).strip().upper() for k in kws)))
    except Exception:
        excl_hash = None

    entry = _DF_CACHE_BY_DB.get(db_key)
    if entry is not None:
        if curr_mtime != entry.get("mtime", 0):
            force_reload = True
        elif entry.get("excl_hash") != excl_hash:
            entry["filtered"] = None
            entry["excl_hash"] = excl_hash
    else:
        entry = {"raw": None, "filtered": None, "excl_hash": excl_hash, "mtime": curr_mtime}
        _DF_CACHE_BY_DB[db_key] = entry

    # Bridge only for tests that inject globals without a disk DB (or for the same DB key);
    # never bleed another treasury DB's _DF_CACHE_RAW/_DF_CACHE_FILTERED into a distinct real DB.
    allow_global_bridge = (not os.path.exists(target_db)) or (_DF_CACHE_DB_KEY == db_key)
    if allow_global_bridge:
        if _DF_CACHE_RAW is not None and (entry["raw"] is None or (not os.path.exists(target_db) and entry["raw"] is not _DF_CACHE_RAW)):
            entry["raw"] = _DF_CACHE_RAW
            entry["filtered"] = _DF_CACHE_FILTERED
            entry["excl_hash"] = excl_hash
        elif entry["filtered"] is None and _DF_CACHE_FILTERED is not None:
            entry["filtered"] = _DF_CACHE_FILTERED
        elif _DF_CACHE_FILTERED is not None and not os.path.exists(target_db) and entry["filtered"] is not _DF_CACHE_FILTERED:
            entry["filtered"] = _DF_CACHE_FILTERED

    # Ensure decomposed voucher columns and detect disk schema changes
    if entry["raw"] is not None and not force_reload:
        has_cached_vlc = any('VLC' in str(c).upper() or str(c).upper() == 'DHCD' for c in entry["raw"].columns)
        has_cached_mh = 'Major_Head' in entry["raw"].columns
        has_cached_ddo = 'DDO_Code' in entry["raw"].columns and 'DDO_Name' in entry["raw"].columns
        if (not has_cached_vlc or not has_cached_mh or not has_cached_ddo) and os.path.exists(target_db):
            _chk_conn = None
            try:
                _chk_conn = sqlite3.connect(target_db, timeout=30.0)
                _cur = _chk_conn.cursor()
                _cur.execute(f'PRAGMA table_info("{table_name}")')
                _disk_cols = [r[1] for r in _cur.fetchall()]
                _disk_has_vlc = any('VLC' in str(c).upper() or str(c).upper() == 'DHCD' for c in _disk_cols)
                _disk_has_mh = 'Major_Head' in _disk_cols
                _disk_has_ddo = 'DDO_Code' in _disk_cols and 'DDO_Name' in _disk_cols
                if (_disk_has_vlc and not has_cached_vlc) or (_disk_has_mh and not has_cached_mh) or (_disk_has_ddo and not has_cached_ddo):
                    force_reload = True
            except Exception:
                pass
            finally:
                if _chk_conn is not None:
                    try:
                        _chk_conn.close()
                    except Exception:
                        pass

    if entry["raw"] is None or force_reload:
        if not os.path.exists(target_db):
            return pd.DataFrame()
        try:
            ensure_decomposed_voucher_columns(target_db, table_name)
            df = None
            try:
                import duckdb
                import hardware_config
                con = duckdb.connect()
                hardware_config.configure_duckdb_connection(con)
                db_clean = os.path.abspath(target_db).replace('\\', '/')
                con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE, READ_ONLY);")
                try:
                    arrow_tbl = con.execute(f'SELECT * FROM sqldb."{table_name}"').to_arrow_table()
                    df = arrow_tbl.to_pandas(types_mapper=pd.ArrowDtype)
                except Exception:
                    df = con.execute(f'SELECT * FROM sqldb."{table_name}"').df()
                con.close()
            except Exception:
                conn = sqlite3.connect(target_db, timeout=30.0)
                df = pd.read_sql_query(f'SELECT * FROM "{table_name}"', conn)
                conn.close()

            # Cast Amount_Paid to numeric float64 safely and clean data
            if df is not None and not df.empty:
                if "Amount_Paid" in df.columns:
                    df["Amount_Paid"] = pd.to_numeric(df["Amount_Paid"], errors="coerce").fillna(0.0)
            entry["raw"] = df
            entry["filtered"] = None
            entry["excl_hash"] = excl_hash
            entry["mtime"] = curr_mtime
        except Exception as e:
            print(f"Error loading cache for {target_db}: {e}")
            entry["raw"] = None
            entry["filtered"] = None
            entry["excl_hash"] = None
            return pd.DataFrame()

    res_df = None
    if apply_exclusions:
        if entry["filtered"] is None and entry["raw"] is not None and not entry["raw"].empty:
            entry["filtered"] = _apply_global_exclusions(entry["raw"])
        res_df = entry["filtered"] if entry["filtered"] is not None else pd.DataFrame()
    else:
        res_df = entry["raw"]

    # Mirror to legacy global variables for backward compatibility
    _DF_CACHE_RAW = entry["raw"]
    _DF_CACHE_FILTERED = entry["filtered"]
    _DF_CACHE_EXCL_HASH = excl_hash
    _DF_CACHE_DB_KEY = db_key

    active_flag = flag_num if flag_num is not None else _CURRENT_FLAG_NUM
    if active_flag and res_df is not None and not res_df.empty:
        res_df = apply_bill_type_exclusions(res_df, flag_num=active_flag)

    if columns is not None and res_df is not None and not res_df.empty:
        valid_cols = [c for c in columns if c in res_df.columns]
        if valid_cols:
            return res_df[valid_cols]
    return res_df


def clear_memory_caches(db_name=None):
    """Explicitly purges in-memory cached DataFrames to reclaim system RAM (optionally for a specific DB)."""
    global _DF_CACHE_RAW, _DF_CACHE_FILTERED, _DF_CACHE_EXCL_HASH, _DF_CACHE_DB_KEY, _DF_CACHE_BY_DB
    if db_name:
        target_key = os.path.normcase(os.path.abspath(db_name))
        _DF_CACHE_BY_DB.pop(target_key, None)
        if _DF_CACHE_DB_KEY == target_key:
            _DF_CACHE_RAW = None
            _DF_CACHE_FILTERED = None
            _DF_CACHE_EXCL_HASH = None
            _DF_CACHE_DB_KEY = None
    else:
        _DF_CACHE_BY_DB.clear()
        _DF_CACHE_RAW = None
        _DF_CACHE_FILTERED = None
        _DF_CACHE_EXCL_HASH = None
        _DF_CACHE_DB_KEY = None
    import gc
    gc.collect()



def _read_file_raw_polars(file_path):
    """
    Reads an Excel or CSV file raw with NO header assumption using Polars.
    Returns a Polars DataFrame where row 0 contains the column header cells.
    Supports legacy .xls directly via the calamine engine and handles CSV encoding variations.
    """
    if file_path.lower().endswith('.csv'):
        raw_line_count = 0
        try:
            with open(file_path, 'rb') as fh:
                raw_line_count = max(0, sum(1 for _ in fh) - 1)  # minus header
        except Exception:
            raw_line_count = 0

        try:
            df = pl.read_csv(file_path, has_header=False, infer_schema_length=1000, ignore_errors=True, encoding="utf8-lossy")
            _log_csv_row_loss(df, raw_line_count, file_path)
            return df
        except Exception:
            try:
                import pandas as pd
                pdf = pd.read_csv(file_path, header=None, encoding="latin1", dtype=str, on_bad_lines='skip')
                out = pl.from_pandas(pdf)
                _log_csv_row_loss(out, raw_line_count, file_path)
                return out
            except Exception:
                import pandas as pd
                pdf = pd.read_csv(file_path, header=None, encoding="cp1252", dtype=str, on_bad_lines='skip')
                out = pl.from_pandas(pdf)
                _log_csv_row_loss(out, raw_line_count, file_path)
                return out
    else:
        return pl.read_excel(file_path, engine="calamine", has_header=False)



def _log_csv_row_loss(df, raw_line_count, file_path):
    """Warn when CSV parsing dropped rows, so silent data loss is visible in the log."""
    if df is None or raw_line_count <= 0:
        return
    try:
        parsed = len(df)
    except Exception:
        return
    if parsed < raw_line_count:
        dropped = raw_line_count - parsed
        print(f"[MERGE_LOGIC] WARNING: {os.path.basename(file_path)} — "
              f"{dropped} malformed row(s) skipped while parsing "
              f"({parsed} of {raw_line_count} read). These records were NOT merged.")

def _clean_date_value(val):
    """
    Cleans date values from the Date of Payment column and formats them to dd/mm/yyyy.
    Handles:
    - Nulls/NaNs (returns None)
    - datetime/Timestamp objects (swaps month and day because of mm-dd-yyyy parsing error)
    - Strings matching YYYY-MM-DD (swaps month and day)
    - Strings matching MM-DD-YYYY (swaps month and day)
    - Strings matching DD/MM/YYYY (keeps as is)
    """
    if pd.isna(val) or val is None:
        return None
    
    # If it is a datetime / Timestamp / date object
    if isinstance(val, (pd.Timestamp, datetime.datetime, datetime.date)):
        return f"{val.day:02d}/{val.month:02d}/{val.year:04d}"

    val_str = str(val).strip()
    if val_str == "" or val_str.lower() in ("nan", "nat", "none", "null"):
        return None

    # Strip optional time component: e.g. "2025-01-07 14:30:00" -> "2025-01-07"
    date_part = re.split(r'[\sT]', val_str)[0].strip()

    # 1. ISO format: YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    m_iso = re.match(r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$', date_part)
    if m_iso:
        y = int(m_iso.group(1))
        m = int(m_iso.group(2))
        d = int(m_iso.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{d:02d}/{m:02d}/{y:04d}"

    # 2. Standard Indian format: DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY
    m_dmy = re.match(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$', date_part)
    if m_dmy:
        p1 = int(m_dmy.group(1))
        p2 = int(m_dmy.group(2))
        y = int(m_dmy.group(3))
        if 1 <= p2 <= 12 and 1 <= p1 <= 31:
            return f"{p1:02d}/{p2:02d}/{y:04d}"
        elif 1 <= p1 <= 12 and 1 <= p2 <= 31:
            return f"{p2:02d}/{p1:02d}/{y:04d}"

    # Default fallback: try pandas to_datetime with dayfirst=True
    try:
        dt = pd.to_datetime(val_str, dayfirst=True, errors="coerce")
        if pd.notna(dt):
            return f"{dt.day:02d}/{dt.month:02d}/{dt.year:04d}"
    except Exception:
        pass

    return val_str


def _parallel_read_helper(file_path, cancel_callback=None):
    if cancel_callback and cancel_callback():
        return file_path, None, "Operation cancelled"
    try:
        df_raw = _read_file_raw_polars(file_path)
        return file_path, df_raw, None
    except Exception as e:
        return file_path, None, str(e)


# ── Unified Schema Definition & Column Alias Mapping ──────────────────────────
STANDARD_COLUMNS = [
    'SrNo', 'Account_Number', 'Party_Name', 'Amount_Paid', 'Date_Of_Payment',
    'Voucher_Number', 'Treasury', 'Major_Head', 'Month', 'Year', 'Voucher_No',
    'Bill_Type', 'IFSC_Code', 'Party_Code',
    'DDO_Code', 'DDO_Name',
    'Payment_Mode', 'Bill_Reference_No', 'Advice_Number', 'Cheque_Number', 'Efile_Number', 'UTR_Number',
    'Source_File'
]

COLUMN_ALIASES = {
    'SrNo': ['srno', 'sr_no', 'sno', 's_no', 'serial_no', 'serial_number'],
    'Party_Code': ['party_code', 'partycode', 'party_no', 'party_id', 'beneficiary_code', 'beneficiary_id', 'code'],
    'Party_Name': ['party_name', 'partyname', 'beneficiary_name', 'name', 'beneficiary', 'party_name_beneficiary_name'],
    'Voucher_Number': ['voucher_number', 'vouchernumber', 'voucher_no_full', 'full_voucher_number', 'full_voucher_no', 'voucher_num'],
    'Voucher_No': ['voucher_no', 'voucherno', 'vch_no', 'vchno', 'voucher_num_short'],
    'Treasury': ['treasury', 'treasury_code', 'try_code', 'try'],
    'Major_Head': ['major_head', 'majorhead', 'mh', 'major_head_code'],
    'Month': ['month', 'mo'],
    'Year': ['year', 'yr'],
    'Bill_Type': ['bill_type', 'billtype', 'type_of_bill', 'bill_category'],
    'Date_Of_Payment': ['date_of_payment', 'dateofpayment', 'payment_date', 'date', 'pay_date', 'paymentdate', 'date_of_payment_dd_mm_yyyy'],
    'Amount_Paid': ['amount_paid', 'amountpaid', 'amount', 'amt_paid', 'amt', 'net_amount', 'paid_amount', 'amount_paid_rs'],
    'IFSC_Code': ['ifsc_code', 'ifsccode', 'ifsc', 'ifsc_no', 'ifsc_code_ifsc_code'],
    'Account_Number': ['account_number', 'accountnumber', 'account_no', 'acc_no', 'acc_number', 'bank_account', 'bank_account_no', 'bank_account_number', 'account_number_account_no'],
    'Payment_Mode': ['payment_mode', 'paymentmode', 'mode_of_payment', 'payment_type', 'mode'],
    'Bill_Reference_No': ['bill_reference_no', 'billreferenceno', 'bill_ref_no', 'bill_reference_number', 'bill_reference', 'bill_ref', 'bill_ref_number', 'billref_no', 'billrefno'],
    'Advice_Number': ['advice_number', 'advicenumber', 'advice_no', 'adviceno', 'advice_number_advice_no'],
    'Cheque_Number': ['cheque_number', 'chequenumber', 'cheque_no', 'chequeno', 'cheque_number_cheque_no'],
    'Efile_Number': ['efile_number', 'efilenumber', 'efile_no', 'efileno', 'e_file_number', 'e_file_no'],
    'UTR_Number': ['utr_number', 'utrnumber', 'utr_no', 'utrno', 'utr_number_utr_no'],
    'DDO_Code': ['ddo_code', 'ddocode', 'ddo_cd', 'ddo_no', 'ddo', 'vlc_ddo_cd'],
    'DDO_Name': ['ddo_name', 'ddoname', 'ddo_desc', 'ddo_description'],
    'Source_File': ['source_file', 'sourcefile', 'original_file', 'file_name', 'filename']
}


def _normalize_col(name):
    """
    Normalizes a column header name to a lowercase snake_case representation.
    Removes punctuation, collapses consecutive underscores, strips null bytes and extra spaces.
    e.g., 'Amount Paid (Rs.)' -> 'amount_paid_rs'
    """
    s = str(name).replace('\x00', '').lower().strip()
    # Replace whitespace, punctuation, slashes, parenthesises, dashes with a single underscore
    s = re.sub(r'[\s\.\-\/\(\)\\\:\,]+', '_', s)
    # Strip leading/trailing underscores
    s = s.strip('_')
    # Collapse multiple consecutive underscores
    s = re.sub(r'_+', '_', s)
    return s


def _find_header_row(df_raw):
    """
    Scans the first 15 rows of the Excel sheet to find the header row.
    Returns the index of the row with the maximum number of matched standard columns or their aliases.
    Defaults to 0 if no row matches.
    """
    max_matches = 0
    best_row_idx = 0
    num_scan_rows = min(len(df_raw), 15)
    
    # Extract the first 15 rows as Python values for fast CPU scanning
    rows = df_raw.head(num_scan_rows).rows()
    for r, row_values in enumerate(rows):
        matched_standards = set()
        for val in row_values:
            if val is None or (isinstance(val, float) and math.isnan(val)):
                continue
            norm = _normalize_col(val)
            if not norm:
                continue
            for std_col, aliases in COLUMN_ALIASES.items():
                if std_col in matched_standards:
                    continue
                std_norm = _normalize_col(std_col)
                if norm == std_norm or norm in aliases:
                    matched_standards.add(std_col)
                    break
        match_count = len(matched_standards)
        if match_count > max_matches:
            max_matches = match_count
            best_row_idx = r
            
    # Require at least 3 matching columns to confidently identify a header row
    if max_matches >= 3:
        return best_row_idx
    return 0


def _safe_progress(callback, percent, status=None):
    if not callback:
        return
    import inspect
    try:
        sig = inspect.signature(callback)
        params = list(sig.parameters.values())
        if len(params) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in params):
            callback(percent, status)
        else:
            callback(percent)
    except Exception:
        try:
            callback(percent, status)
        except TypeError:
            callback(percent)


def _clean_single_file_polars(file_path):
    """Worker helper: reads, cleans, and standardizes a single POL file."""
    import ddo_helper
    filename = os.path.basename(file_path)
    try:
        df_raw = _read_file_raw_polars(file_path)
    except Exception as e:
        return None, {"filename": filename, "filepath": file_path, "reason": f"Could not read file: {e}"}

    if df_raw is None or len(df_raw) == 0:
        return None, {"filename": filename, "filepath": file_path, "reason": "File is completely empty"}

    # Check for "NO DATA AVAILABLE" indicators
    is_no_data = False
    rows = df_raw.head(20).rows()
    for row_values in rows:
        for val in row_values:
            if val is not None and not (isinstance(val, float) and math.isnan(val)):
                v_str = str(val).strip().lower()
                if "no data available" in v_str or "no records found" in v_str or "no data found" in v_str:
                    is_no_data = True
                    break
        if is_no_data:
            break
    if is_no_data:
        return None, None

    # Detect header row and map columns
    h_row = _find_header_row(df_raw)
    raw_header = [str(v).strip() if v is not None else "" for v in df_raw.row(h_row)]

    col_mapping = {}
    claimed_standards = set()
    claimed_col_indices = set()

    # Phase 1: Exact matches first
    for c_idx, raw_col in enumerate(raw_header):
        norm = _normalize_col(raw_col)
        if not norm:
            continue
        for std_col in STANDARD_COLUMNS:
            if std_col in claimed_standards:
                continue
            if norm == _normalize_col(std_col):
                col_mapping[df_raw.columns[c_idx]] = std_col
                claimed_standards.add(std_col)
                claimed_col_indices.add(c_idx)
                break

    # Phase 2: Alias matches for unclaimed columns
    for c_idx, raw_col in enumerate(raw_header):
        if c_idx in claimed_col_indices:
            continue
        norm = _normalize_col(raw_col)
        if not norm:
            continue
        for std_col, aliases in COLUMN_ALIASES.items():
            if std_col in claimed_standards:
                continue
            if norm in aliases or norm == _normalize_col(std_col):
                col_mapping[df_raw.columns[c_idx]] = std_col
                claimed_standards.add(std_col)
                claimed_col_indices.add(c_idx)
                break

    # Voucher promotion: if raw file only had Voucher_No (e.g. 'Voucher No'), promote it to Voucher_Number
    if 'Voucher_Number' not in col_mapping.values() and 'Voucher_No' in col_mapping.values():
        for k, v in col_mapping.items():
            if v == 'Voucher_No':
                col_mapping[k] = 'Voucher_Number'
                break

    if len(col_mapping) < 3:
        return None, {"filename": filename, "filepath": file_path, "reason": "Columns do not match expected payment schema (fewer than 3 columns mapped)"}

    # Determine default/fallback DDO code and name from filename
    fallback_ddo_code, fallback_ddo_name = ddo_helper.resolve_ddo(filename)

    # Initial scan of rows up to h_row to check for any top-level DDO section header
    initial_ddo_code, initial_ddo_name = "", ""
    for r_idx in range(h_row + 1):
        for cell_val in df_raw.row(r_idx):
            if cell_val is not None:
                c_code, c_name = ddo_helper.extract_ddo_info_from_text(str(cell_val))
                if c_code:
                    initial_ddo_code, initial_ddo_name = c_code, c_name
                    break
        if initial_ddo_code:
            break

    if not initial_ddo_code:
        initial_ddo_code = fallback_ddo_code
        initial_ddo_name = fallback_ddo_name
    elif not initial_ddo_name:
        initial_ddo_name = ddo_helper.get_ddo_name(initial_ddo_code)

    # Slice data rows
    df = df_raw.slice(h_row + 1)
    if df.is_empty():
        return None, {"filename": filename, "filepath": file_path, "reason": "No data rows below header"}

    first_col_name = df_raw.columns[0]
    first_col_values = df[first_col_name].to_list()

    # Track DDO code and DDO name per row (forward-filling section headers)
    cur_code = initial_ddo_code
    cur_name = initial_ddo_name
    row_ddo_codes = []
    row_ddo_names = []

    for cell_val in first_col_values:
        if cell_val is not None:
            s_val = str(cell_val).strip()
            c_code, c_name = ddo_helper.extract_ddo_info_from_text(s_val)
            if c_code:
                cur_code = c_code
                cur_name = c_name or ddo_helper.get_ddo_name(c_code)
        row_ddo_codes.append(cur_code)
        row_ddo_names.append(cur_name)

    df = df.with_columns([
        pl.Series("_detected_ddo_code", row_ddo_codes, dtype=pl.Utf8),
        pl.Series("_detected_ddo_name", row_ddo_names, dtype=pl.Utf8)
    ])

    col_str = pl.col(first_col_name).cast(pl.Utf8).str.strip_chars()

    # Drop junk rows
    filter_bank = col_str.str.contains(r">>", literal=True) | col_str.str.contains(r"(?i)>BANK", literal=False)
    filter_branch = col_str.str.contains(r"(?i)>>BRANCH", literal=False)
    filter_total = col_str.str.contains(r"(?i)^TOTAL", literal=False)
    filter_empty = pl.col(first_col_name).is_null() | (col_str == "") | (col_str == "NAN")

    df = df.filter(~(filter_bank | filter_branch | filter_total | filter_empty))
    if df.is_empty():
        return None, {"filename": filename, "filepath": file_path, "reason": "No data rows left after cleaning structural separators and totals"}

    # Project to standard schema
    selected_cols = list(col_mapping.keys())
    if "_detected_ddo_code" not in selected_cols:
        selected_cols.append("_detected_ddo_code")
    if "_detected_ddo_name" not in selected_cols:
        selected_cols.append("_detected_ddo_name")

    df = df.select(selected_cols).rename(col_mapping)

    # Set DDO_Code and DDO_Name
    if "DDO_Code" not in df.columns:
        df = df.with_columns(pl.col("_detected_ddo_code").alias("DDO_Code"))
    else:
        df = df.with_columns(
            pl.when(pl.col("DDO_Code").is_null() | (pl.col("DDO_Code").cast(pl.Utf8).str.strip_chars() == ""))
            .then(pl.col("_detected_ddo_code"))
            .otherwise(pl.col("DDO_Code"))
            .alias("DDO_Code")
        )

    if "DDO_Name" not in df.columns:
        df = df.with_columns(pl.col("_detected_ddo_name").alias("DDO_Name"))
    else:
        df = df.with_columns(
            pl.when(pl.col("DDO_Name").is_null() | (pl.col("DDO_Name").cast(pl.Utf8).str.strip_chars() == ""))
            .then(pl.col("_detected_ddo_name"))
            .otherwise(pl.col("DDO_Name"))
            .alias("DDO_Name")
        )

    df = df.drop(["_detected_ddo_code", "_detected_ddo_name"])

    for col in STANDARD_COLUMNS:
        if col not in df.columns:
            df = df.with_columns(pl.lit(None, dtype=pl.Utf8).alias(col))
        else:
            df = df.with_columns(pl.col(col).cast(pl.Utf8, strict=False))

    # Set Source_File to the active file being merged so raw files take priority during deduplication
    df = df.with_columns(pl.lit(filename).alias('Source_File'))

    return df.select(STANDARD_COLUMNS), None


def merge_and_save_to_sql(file_paths, progress_callback=None, cancel_callback=None, db_name=None):
    """
    Memory-optimized streaming merge: processes files in micro-batches (50 files),
    flushes each batch directly to DuckDB to keep RAM flat (< 1 GB), and writes
    the final deduplicated and indexed dataset to SQLite.
    """
    import duckdb
    import gc

    if cancel_callback and cancel_callback():
        raise InterruptedError("POL merge cancelled by user.")

    global _DECOMPOSED_CHECKED
    _DECOMPOSED_CHECKED = False

    _safe_progress(progress_callback, 5, "Initializing memory-safe merge pipeline...")

    # Initialize DuckDB streaming engine with strict 768MB RAM ceiling
    con_duck = duckdb.connect()
    con_duck.execute("PRAGMA memory_limit='768MB';")
    con_duck.execute("PRAGMA threads=4;")
    con_duck.execute("PRAGMA preserve_insertion_order=false;")

    export_pat = re.compile(
        r'^(flag_\d+.*|omnisearch_.*|executive_summary_.*|audit_summary_.*|high_risk_.*|radar_.*|voucher_.*_export.*)\.(xlsx|xls|csv)$',
        re.IGNORECASE
    )
    if len(file_paths) > 1:
        raw_candidates = [p for p in file_paths if not export_pat.match(os.path.basename(p))]
        if raw_candidates:
            file_paths = raw_candidates

    BATCH_SIZE = 50
    total_files = len(file_paths)
    skipped_files = []
    table_initialized = False

    ALL_COLUMNS = [
        'Account_Number', 'Party_Name', 'Amount_Paid', 'Date_Of_Payment',
        'Voucher_Number', 'Treasury', 'Major_Head', 'Month', 'Year', 'Voucher_No',
        'Bill_Type', 'IFSC_Code', 'Party_Code', 'DDO_Code', 'DDO_Name',
        'Payment_Mode', 'Bill_Reference_No', 'Advice_Number', 'Cheque_Number', 'Efile_Number', 'UTR_Number',
        'Source_File'
    ]

    try:
        # Process files in micro-batches
        for b_idx in range(0, total_files, BATCH_SIZE):
            if cancel_callback and cancel_callback():
                raise InterruptedError("POL merge cancelled by user.")

            batch_files = file_paths[b_idx: b_idx + BATCH_SIZE]
            batch_valid_dfs = []

            # Parallel read within the batch
            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = {executor.submit(_clean_single_file_polars, path): path for path in batch_files}
                for future in futures:
                    df_clean, err_dict = future.result()
                    if err_dict:
                        skipped_files.append(err_dict)
                    elif df_clean is not None:
                        batch_valid_dfs.append(df_clean)

            # Update live UI progress
            current_processed = min(b_idx + len(batch_files), total_files)
            progress_pct = 5 + int(70 * (current_processed / total_files))
            _safe_progress(progress_callback, progress_pct, f"Streaming files ({current_processed}/{total_files})...")

            if not batch_valid_dfs:
                continue

            # Merge current batch in memory and sanitize embedded NUL bytes from legacy .xls UTF-16LE cells
            batch_pl = pl.concat(batch_valid_dfs)
            str_cols = [c for c, dt in zip(batch_pl.columns, batch_pl.dtypes) if dt == pl.Utf8]
            if str_cols:
                batch_pl = batch_pl.with_columns([
                    pl.col(c).str.replace_all("\x00", "").str.strip_chars()
                    for c in str_cols
                ])

            # 1. Derive Bill_Type (preserve existing if already populated in merged data)
            if "Bill_Reference_No" in batch_pl.columns:
                bill_ref = pl.col("Bill_Reference_No").cast(pl.Utf8).str.strip_chars()
                is_dpf_gpf = bill_ref.str.to_uppercase().str.starts_with("DPF/GPF")
                is_pay_arr_s = bill_ref.str.to_uppercase().str.starts_with("PAY BILL/ARREARS")
                is_pay_arr = bill_ref.str.to_uppercase().str.starts_with("PAY BILL/ARREAR")
                split_part = bill_ref.str.split_exact("/", 0).struct.field("field_0").str.strip_chars()
                derived_bt = (
                    pl.when(is_dpf_gpf).then(bill_ref.str.slice(0, 7))
                    .when(is_pay_arr_s).then(bill_ref.str.slice(0, 16))
                    .when(is_pay_arr).then(bill_ref.str.slice(0, 15))
                    .otherwise(split_part)
                )
                if "Bill_Type" in batch_pl.columns:
                    has_bt = pl.col("Bill_Type").is_not_null() & (pl.col("Bill_Type").cast(pl.Utf8).str.strip_chars() != "")
                    batch_pl = batch_pl.with_columns(
                        pl.when(has_bt).then(pl.col("Bill_Type")).otherwise(derived_bt).alias("Bill_Type")
                    )
                else:
                    batch_pl = batch_pl.with_columns(derived_bt.alias("Bill_Type"))
            elif "Bill_Type" not in batch_pl.columns:
                batch_pl = batch_pl.with_columns(pl.lit(None).alias("Bill_Type"))

            # 2. Decompose Voucher_Number per-row cleanly (preserve existing if populated)
            if "Voucher_Number" in batch_pl.columns:
                def _safe_decompose_struct(v):
                    try:
                        res = decompose_voucher(v)
                        if isinstance(res, dict):
                            return {
                                "Treasury": res.get("Treasury"),
                                "Major_Head": res.get("Major_Head"),
                                "Month": res.get("Month"),
                                "Year": res.get("Year"),
                                "Voucher_No": res.get("Voucher_No"),
                            }
                        if isinstance(res, (tuple, list)) and len(res) >= 5:
                            return {
                                "Treasury": res[0],
                                "Major_Head": res[1],
                                "Month": str(res[2]) if res[2] is not None else None,
                                "Year": str(res[3]) if res[3] is not None else None,
                                "Voucher_No": res[4],
                            }
                    except Exception:
                        pass
                    return {"Treasury": None, "Major_Head": None, "Month": None, "Year": None, "Voucher_No": None}

                try:
                    decomposed = batch_pl["Voucher_Number"].map_elements(
                        _safe_decompose_struct,
                        return_dtype=pl.Struct([
                            pl.Field("Treasury", pl.Utf8),
                            pl.Field("Major_Head", pl.Utf8),
                            pl.Field("Month", pl.Utf8),
                            pl.Field("Year", pl.Utf8),
                            pl.Field("Voucher_No", pl.Utf8),
                        ])
                    )
                    for fld in ["Treasury", "Major_Head", "Month", "Year", "Voucher_No"]:
                        dec_expr = decomposed.struct.field(fld)
                        if fld in batch_pl.columns:
                            has_fld = pl.col(fld).is_not_null() & (pl.col(fld).cast(pl.Utf8).str.strip_chars() != "")
                            batch_pl = batch_pl.with_columns(
                                pl.when(has_fld).then(pl.col(fld)).otherwise(dec_expr).alias(fld)
                            )
                        else:
                            batch_pl = batch_pl.with_columns(dec_expr.alias(fld))
                except Exception as dec_err:
                    print(f"[MERGE_LOGIC] Warning decomposing Voucher_Number batch: {dec_err}")
                    for col_name in ["Treasury", "Major_Head", "Month", "Year", "Voucher_No"]:
                        if col_name not in batch_pl.columns:
                            batch_pl = batch_pl.with_columns(pl.lit(None).alias(col_name))

            # 3. Clean Date_Of_Payment
            if "Date_Of_Payment" in batch_pl.columns:
                batch_pl = batch_pl.with_columns(
                    pl.col("Date_Of_Payment").map_elements(_clean_date_value, return_dtype=pl.Utf8).alias("Date_Of_Payment")
                )

            # 4. Cast Amount_Paid to numeric
            if "Amount_Paid" in batch_pl.columns:
                batch_pl = batch_pl.with_columns(
                    pl.col("Amount_Paid")
                    .cast(pl.Utf8)
                    .str.replace_all(",", "")
                    .cast(pl.Float64, strict=False)
                    .fill_null(0.0)
                )

            # Align columns strictly
            for c in ALL_COLUMNS:
                if c not in batch_pl.columns:
                    batch_pl = batch_pl.with_columns(pl.lit(None).alias(c))
            batch_pl = batch_pl.select(ALL_COLUMNS)

            # Flush batch to DuckDB
            arrow_batch = batch_pl.to_arrow()
            con_duck.register("batch_view", arrow_batch)
            if not table_initialized:
                con_duck.execute("CREATE TABLE staging_payments AS SELECT * FROM batch_view;")
                table_initialized = True
            else:
                con_duck.execute("INSERT INTO staging_payments SELECT * FROM batch_view;")
            con_duck.unregister("batch_view")

            # Immediately release in-memory batch references
            del arrow_batch
            del batch_pl
            del batch_valid_dfs
            gc.collect()

        if not table_initialized:
            raise ValueError("No valid data could be merged from the selected files.")

        # Deduplication using DuckDB
        if cancel_callback and cancel_callback():
            raise InterruptedError("POL merge cancelled by user.")
        _safe_progress(progress_callback, 80, "Removing duplicate transactions and sorting...")

        con_duck.execute("""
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
                           (CASE WHEN Source_File NOT ILIKE '%merged%' AND Source_File NOT ILIKE '%flag_%' THEN 0 ELSE 1 END),
                           length(COALESCE(Party_Name, '')) DESC,
                           length(COALESCE(Party_Code, '')) DESC,
                           length(COALESCE(UTR_Number, '')) DESC
                   ) as _dup_rn
            FROM staging_payments
        )
        SELECT 
            ROW_NUMBER() OVER (ORDER BY Date_Of_Payment, Voucher_Number, Account_Number, Amount_Paid) AS SrNo,
            * EXCLUDE (_dup_rn)
        FROM numbered
        WHERE _dup_rn = 1;
        """)

        # Build into a temporary database and atomically swap it in at the end, so a
        # failure part-way through can never destroy the user's existing merged data.
        target_db = os.path.abspath(db_name) if db_name else DB_NAME
        os.makedirs(os.path.dirname(target_db), exist_ok=True)
        tmp_db_path = target_db + ".building"
        for stale in (tmp_db_path, tmp_db_path + "-wal", tmp_db_path + "-shm", tmp_db_path + "-journal"):
            if os.path.exists(stale):
                try:
                    os.remove(stale)
                except Exception:
                    pass

        # Write clean table into SQLite
        db_path_clean = os.path.abspath(tmp_db_path).replace('\\', '/')
        con_duck.execute(f"ATTACH '{db_path_clean}' AS sqldb (TYPE SQLITE);")
        con_duck.execute(f"DROP TABLE IF EXISTS sqldb.{TABLE_NAME};")
        con_duck.execute(f"CREATE TABLE sqldb.{TABLE_NAME} AS SELECT * FROM deduped_final;")

        # Total rows and preview
        total_rows = con_duck.execute(f"SELECT COUNT(*) FROM sqldb.{TABLE_NAME};").fetchone()[0]
        preview_df = con_duck.execute(f"SELECT * FROM sqldb.{TABLE_NAME} LIMIT 100;").df()
        con_duck.close()

        # Create SQLite indexes
        _safe_progress(progress_callback, 96, "Creating high-speed database indexes...")
        conn = sqlite3.connect(tmp_db_path, timeout=30.0)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA cache_size = -262144")   # 256MB cache

        index_cols = [
            "account_number", "party_name", "party_code", "bill_type",
            "voucher_number", "major_head", "treasury", "month", "year", "voucher_no",
            "ddo_code", "ddo_name", "amount_paid"
        ]
        for col_name in index_cols:
            conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{TABLE_NAME}_{col_name}" ON "{TABLE_NAME}" ("{col_name}");')

        conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{TABLE_NAME}_vch_party" ON "{TABLE_NAME}" ("Voucher_Number", "Party_Code");')
        conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{TABLE_NAME}_acc_party" ON "{TABLE_NAME}" ("Account_Number", "Party_Code");')
        conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{TABLE_NAME}_acc_amt" ON "{TABLE_NAME}" ("Account_Number", "Amount_Paid");')
        conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{TABLE_NAME}_vch_amt" ON "{TABLE_NAME}" ("Voucher_Number", "Amount_Paid");')
        conn.commit()
        # Fold the WAL back into the main temp file so the swap is a single complete file.
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.close()

        # Release cached references and run GC BEFORE replacing target_db so Windows
        # does not fail os.replace() with WinError 5 from lingering SQLite handles.
        clear_memory_caches(target_db)
        gc.collect()

        # Atomically replace the live database with retry/backoff (guards against brief
        # Windows Defender / Antivirus scan locks or lingering reader handles).
        _atomic_replace_db(tmp_db_path, target_db)

        _safe_progress(progress_callback, 100, "Database successfully loaded!")
        return total_rows, preview_df, skipped_files

    except Exception as e:
        target_db = os.path.abspath(db_name) if ('db_name' in locals() and db_name) else DB_NAME
        for stale in (target_db + ".building", target_db + ".building-wal",
                      target_db + ".building-shm", target_db + ".building-journal"):
            if os.path.exists(stale):
                try:
                    os.remove(stale)
                except Exception:
                    pass
        try:
            con_duck.close()
        except Exception:
            pass
        raise Exception(f"Failed to save to database: {e}")



def _atomic_replace_db(tmp_db_path, target_db, max_attempts=10):
    """
    Atomically swaps tmp_db_path into target_db with Windows-safe cleanup and retries.
    Handles brief WinError 5 (Access Denied) / WinError 32 (Sharing Violation) caused by
    Windows Defender scans, read-only flags, or lingering SQLite handles.
    """
    import gc
    import stat
    import time

    def _clear_readonly(p):
        try:
            if os.path.exists(p):
                mode = os.stat(p).st_mode
                if not (mode & stat.S_IWRITE):
                    os.chmod(p, mode | stat.S_IWRITE)
        except Exception:
            pass

    for side in (target_db, target_db + "-wal", target_db + "-shm", target_db + "-journal", tmp_db_path):
        _clear_readonly(side)

    for old_side in (target_db + "-wal", target_db + "-shm", target_db + "-journal"):
        if os.path.exists(old_side):
            try:
                os.remove(old_side)
            except Exception:
                pass

    last_err = None
    for attempt in range(max_attempts):
        try:
            os.replace(tmp_db_path, target_db)
            return
        except OSError as e:
            last_err = e
            winerr = getattr(e, "winerror", None)
            if not isinstance(e, PermissionError) and winerr not in (5, 32):
                raise
            if attempt >= max_attempts - 1:
                break
            _clear_readonly(target_db)
            _clear_readonly(tmp_db_path)
            gc.collect()
            delay = min(1.5, 0.25 * (attempt + 1))
            time.sleep(delay)

    raise PermissionError(
        f"{last_err}. Another process (such as a leftover TI_Studio_Pro.exe, antivirus scan, "
        f"or DB viewer) may be locking '{target_db}'. Close other instances and try merging again."
    ) from last_err


def get_database_info(db_name=None):
    """Returns row-count and column info for the current database."""
    target_db = db_name or DB_NAME
    if not target_db or not os.path.exists(target_db) or os.path.getsize(target_db) < 4096:
        return None
    conn = None
    try:
        conn = sqlite3.connect(f"file:{os.path.abspath(target_db)}?mode=ro", uri=True, timeout=5.0)
        cursor = conn.cursor()
        tables = [r[0] for r in cursor.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()]
        target_tbl = TABLE_NAME
        if target_tbl not in tables:
            for cand in ["payments", "merged_payments", "pol_payments"]:
                if cand in tables:
                    target_tbl = cand
                    break
            else:
                for t in tables:
                    if not t.startswith("_") and not t.startswith("sqlite_") and "summary" not in t and "metadata" not in t:
                        target_tbl = t
                        break

        if target_tbl in tables:
            cursor.execute(f'SELECT COUNT(*) FROM "{target_tbl}"')
            row_count = cursor.fetchone()[0]
            cursor.execute(f'PRAGMA table_info("{target_tbl}")')
            columns = [row[1] for row in cursor.fetchall()]
            return {"row_count": row_count, "columns": columns}
        return None
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def format_indian_currency(number):
    """
    Formats any number (int, float, or numeric string) into the Indian numbering system
    using the lakhs/crores accounting system.
    e.g., 10000000000 -> "1000,00,00,000" (1000 Crores)
          1000000000  -> "100,00,00,000"  (100 Crores)
          10000000    -> "1,00,00,000"    (1 Crore)
          100000      -> "1,00,000"       (1 Lakh)
    """
    try:
        if pd.isna(number) or number is None:
            return "0"
        val = int(round(float(number)))
    except Exception:
        return str(number)
        
    is_negative = val < 0
    s = str(abs(val))
    
    if len(s) <= 3:
        formatted = s
    else:
        last_three = s[-3:]
        remaining = s[:-3]
        out = []
        while len(remaining) > 2:
            out.append(remaining[-2:])
            remaining = remaining[:-2]
        if remaining:
            out.append(remaining)
        out.reverse()
        formatted = ",".join(out) + "," + last_three
        
    return f"-{formatted}" if is_negative else formatted