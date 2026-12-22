import os
import re
import sqlite3
import datetime
from datetime import datetime, date
import pandas as pd
import numpy as np
import calendar
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                                QPushButton, QProgressBar, QTableView, QFrame,
                                QMessageBox, QDialog)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QAbstractTableModel
from PySide6.QtGui import QColor, QFont
try:
    import qss_style
except ImportError:
    qss_style = None
import export_helper
import sheet_filter
import merge_logic

# ─────────────────────────────────────────────────────────────────────────────
# HELPERS (UNMODIFIED)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {
        c.lower().replace(" ", "_").replace(".", ""): c
        for c in df_columns
    }

    targets = {
        "name"   : ["party_name", "partyname", "beneficiary_name", "payee_name", "payeename", "payee", "name"],
        "amount" : ["amount_paid", "amountpaid", "amount", "amt_paid"],
        "code"   : ["party_code", "partycode", "beneficiary_code", "code"],
        "account": ["account_number", "accountnumber", "account_no", "acc_number"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"],
        "date"   : ["date_of_payment", "dateofpayment", "payment_date", "trans_date", "transdate", "transaction_date", "voucher_date", "date", "bill_date"],
    }

    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm_map:
                resolved[key] = norm_map[candidate]
                break

    if "account" not in resolved or "amount" not in resolved or "name" not in resolved:
        return None
    return resolved


# ─────────────────────────────────────────────────────────────────────────────
_MONTH_NAME_MAP = {
    "JAN": "01", "JANUARY": "01", "FEB": "02", "FEBRUARY": "02",
    "MAR": "03", "MARCH": "03", "APR": "04", "APRIL": "04",
    "MAY": "05", "JUN": "06", "JUNE": "06", "JUL": "07", "JULY": "07",
    "AUG": "08", "AUGUST": "08", "SEP": "09", "SEPT": "09", "SEPTEMBER": "09",
    "OCT": "10", "OCTOBER": "10", "NOV": "11", "NOVEMBER": "11",
    "DEC": "12", "DECEMBER": "12",
}


def _norm_scope_token(val) -> str:
    """Strip whitespace and trailing .0 from numeric-like filter/cell strings."""
    if val is None:
        return ""
    s = str(val).strip().upper()
    if s in ("", "NAN", "NONE", "NULL", "NAT"):
        return ""
    return re.sub(r"\.0+$", "", s)


def _parse_fy_range(token: str):
    """Parse Financial Year tokens like '2025-26', '2025-2026', 'FY 2025-26' -> (2025, 2026)."""
    if not token:
        return None
    t = str(token).strip().upper()
    if t.startswith("FY"):
        t = t[2:].strip()
    m = re.match(r"^(\d{4})\s*[-/]\s*(\d{2}|\d{4})$", t)
    if not m:
        return None
    y1 = int(m.group(1))
    y2_raw = m.group(2)
    y2 = int(y2_raw) if len(y2_raw) == 4 else int(str(y1)[:2] + y2_raw)
    if y2 < y1:
        y2 += 100
    return (y1, y2)


def _normalize_month_tokens(values) -> list:
    """Normalize month filter tokens ('4', '04', '4.0', 'APR', 'April') -> zero-padded '04'."""
    out = []
    for v in (values or []):
        tok = _norm_scope_token(v)
        if not tok:
            continue
        if tok in _MONTH_NAME_MAP:
            norm = _MONTH_NAME_MAP[tok]
        elif tok.isdigit() and 1 <= int(tok) <= 12:
            norm = tok.zfill(2)
        else:
            norm = tok
        if norm not in out:
            out.append(norm)
    return out


def _pick_col_priority(cols, *names):
    """Return first matching column following the exact priority order of `names`."""
    col_map = {str(c).lower(): c for c in cols}
    for n in names:
        hit = col_map.get(n.lower())
        if hit is not None:
            return hit
    return None


def _duck_dt_expr(c_date: str) -> str:
    """SQL expression parsing DD/MM/YYYY, YYYY-MM-DD, DD-MM-YYYY, DD-Mon-YYYY, timestamps, or ISO dates into DuckDB DATE."""
    raw = f'trim(CAST("{c_date}" AS VARCHAR))'
    return (
        f"COALESCE("
        f"TRY_STRPTIME({raw}, '%d/%m/%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y-%m-%d')::DATE, "
        f"TRY_STRPTIME({raw}, '%d-%m-%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y/%m/%d')::DATE, "
        f"TRY_STRPTIME({raw}, '%d-%b-%Y')::DATE, "
        f"TRY_STRPTIME({raw}, '%Y-%m-%d %H:%M:%S')::DATE, "
        f"TRY_STRPTIME({raw}, '%d/%m/%Y %H:%M:%S')::DATE, "
        f'TRY_CAST("{c_date}" AS DATE))'
    )


def build_pandas_scope_mask(df: pd.DataFrame, scope_treasury=None, scope_year=None, scope_month=None) -> pd.Series:
    """
    Build a unified boolean mask for Treasury, Year (including Financial Years like
    '2025-26' and Date_Of_Payment fallback), and Month ('4', '04', 'Apr', Date_Of_Payment
    fallback) across any audit DataFrame.
    """
    mask = pd.Series(True, index=df.index)
    if df.empty:
        return mask

    cols = list(df.columns)
    date_col = _pick_col_priority(cols, "date_of_payment", "payment_date", "date", "voucher_date")
    parsed_dates = None

    def _get_dates():
        nonlocal parsed_dates
        if parsed_dates is None:
            if date_col and date_col in df.columns:
                parsed_dates = pd.to_datetime(df[date_col], format="mixed", dayfirst=True, errors="coerce")
            else:
                parsed_dates = pd.Series(pd.NaT, index=df.index)
        return parsed_dates

    if scope_treasury:
        tr_vals = {_norm_scope_token(v) for v in scope_treasury if _norm_scope_token(v)}
        tr_col = _pick_col_priority(cols, "treasury", "treasury_code", "try_code", "try")
        if tr_col and tr_vals:
            tr_s = df[tr_col].map(_norm_scope_token)
            mask &= tr_s.isin(tr_vals)

    yr_col = _pick_col_priority(cols, "year", "vlc_year", "yr")
    fy_col = _pick_col_priority(cols, "fin_year", "financial_year", "fy")
    mo_col = _pick_col_priority(cols, "month", "vlc_month", "mon")
    vlc_yr_col = _pick_col_priority(cols, "vlc_year")
    vlc_mo_col = _pick_col_priority(cols, "vlc_month")

    def _effective_year_int():
        yr_num = pd.Series(float("nan"), index=df.index, dtype="float64")
        if yr_col:
            cand = pd.to_numeric(df[yr_col].map(_norm_scope_token), errors="coerce")
            yr_num = yr_num.fillna(cand)
        if vlc_yr_col and vlc_yr_col != yr_col:
            cand = pd.to_numeric(df[vlc_yr_col].map(_norm_scope_token), errors="coerce")
            yr_num = yr_num.fillna(cand)
        if date_col:
            dt_s = _get_dates()
            yr_num = yr_num.fillna(dt_s.dt.year)
        return yr_num

    def _effective_month_norm():
        mo_s = pd.Series("", index=df.index, dtype="object")
        if mo_col:
            mo_s = pd.Series(_normalize_month_or_raw_series(df[mo_col]), index=df.index)
        if vlc_mo_col and vlc_mo_col != mo_col:
            empty_m = (mo_s == "")
            if empty_m.any():
                cand = pd.Series(_normalize_month_or_raw_series(df.loc[empty_m, vlc_mo_col]), index=df.index[empty_m])
                mo_s.loc[empty_m] = cand
        if date_col:
            empty_m = (mo_s == "")
            if empty_m.any():
                dt_s = _get_dates()
                cand_dt = dt_s.loc[empty_m].dt.month.apply(lambda m: f"{int(m):02d}" if pd.notna(m) else "")
                mo_s.loc[empty_m] = cand_dt
        return mo_s

    if scope_year:
        fy_tokens = []
        cal_tokens = []
        for y in scope_year:
            fy = _parse_fy_range(y)
            if fy:
                fy_tokens.append((_norm_scope_token(y), fy))
            else:
                yt = _norm_scope_token(y)
                if yt:
                    cal_tokens.append(yt)

        if fy_tokens or cal_tokens:
            if yr_col or fy_col or vlc_yr_col or date_col:
                yr_mask = pd.Series(False, index=df.index)
                eff_yr = _effective_year_int()
                eff_yr_str = eff_yr.apply(lambda v: str(int(v)) if pd.notna(v) else "")
                if cal_tokens:
                    yr_mask |= eff_yr_str.isin(set(cal_tokens))
                    if fy_col:
                        yr_mask |= df[fy_col].map(_norm_scope_token).isin(set(cal_tokens))
                if fy_tokens:
                    has_mo_or_dt = bool(mo_col or vlc_mo_col or date_col)
                    eff_mo_num = pd.to_numeric(_effective_month_norm(), errors="coerce") if has_mo_or_dt else pd.Series(float("nan"), index=df.index)
                    dt_s = _get_dates() if date_col else pd.Series(pd.NaT, index=df.index)
                    fy_col_norm = df[fy_col].map(_norm_scope_token) if fy_col else None
                    for raw_fy, (y1, y2) in fy_tokens:
                        this_fy = pd.Series(False, index=df.index)
                        if fy_col_norm is not None:
                            variants = {raw_fy, f"{y1}-{str(y2)[-2:]}", f"{y1}-{y2}"}
                            this_fy |= fy_col_norm.isin(variants)
                        if has_mo_or_dt:
                            if date_col:
                                d1 = pd.Timestamp(year=y1, month=4, day=1)
                                d2 = pd.Timestamp(year=y2, month=3, day=31)
                                this_fy |= (dt_s >= d1) & (dt_s <= d2)
                            this_fy |= ((eff_yr == y1) & (eff_mo_num >= 4) & (eff_mo_num <= 12)) | ((eff_yr == y2) & (eff_mo_num >= 1) & (eff_mo_num <= 3))
                        elif fy_col_norm is None:
                            this_fy |= eff_yr.isin([y1, y2])
                        yr_mask |= this_fy
                mask &= yr_mask

    if scope_month:
        mo_vals = set(_normalize_month_tokens(scope_month))
        if mo_vals and (mo_col or vlc_mo_col or date_col):
            eff_mo = _effective_month_norm()
            mask &= eff_mo.isin(mo_vals)

    return mask


def _normalize_month_or_raw_series(s: pd.Series) -> list:
    out = []
    for v in s:
        tok = _norm_scope_token(v)
        if not tok:
            out.append("")
        elif tok in _MONTH_NAME_MAP:
            out.append(_MONTH_NAME_MAP[tok])
        elif tok.isdigit() and 1 <= int(tok) <= 12:
            out.append(tok.zfill(2))
        else:
            out.append(tok)
    return out


def _clear_stale_flag4_sqlite(db_name: str):
    if not db_name or not os.path.exists(db_name):
        return
    try:
        conn_sq = sqlite3.connect(db_name, timeout=15.0)
        cur_sq = conn_sq.cursor()
        for tbl in ("flag_4_summary", "flag_4_detail"):
            row = cur_sq.execute("SELECT type FROM sqlite_master WHERE name=?", (tbl,)).fetchone()
            if row:
                cur_sq.execute(f'DROP {row[0].upper()} IF EXISTS "{tbl}"')
        conn_sq.commit()
        conn_sq.close()
    except Exception as e:
        print(f"[FLAG_4] Warning clearing stale SQLite tables: {e}")


def _scope_values(value) -> list:
    """Normalise a comma/semicolon separated setting into an upper-cased list."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items = [str(x).strip() for x in value]
    else:
        items = [x.strip() for x in str(value).replace(";", ",").split(",")]
    return [x.upper() for x in items if x and x.upper() != "ALL"]


def _scope_keywords(value) -> list:
    """Normalise keyword input, preserving case for display but matching case-insensitively."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items = [str(x).strip() for x in value]
    else:
        items = [x.strip() for x in str(value).replace(";", ",").split(",")]
    return [x for x in items if x]


def run_analysis(db_name: str, table_name: str, params: dict | None = None) -> dict:
    import settings_manager
    import exclusion_helper

    overrides = params if isinstance(params, dict) else {}

    def _cfg(key, default=None):
        """Run-time override wins, then the persisted per-flag setting."""
        if key in overrides and overrides[key] is not None:
            return overrides[key]
        val = settings_manager.get_setting("flag_4", key)
        return val if val is not None else default

    dev_raw = _cfg("amount_deviation")
    try:
        deviation = float(dev_raw) if dev_raw is not None and str(dev_raw).strip() != "" else 0.0
    except (ValueError, TypeError):
        deviation = 0.0

    min_amount = 0.0
    try:
        min_amount = float(_cfg("min_amount", 0.0) or 0.0)
    except (ValueError, TypeError):
        min_amount = 0.0

    major_heads = _cfg("major_heads")
    if not major_heads:
        single_mh = _cfg("major_head", "")
        if isinstance(single_mh, (list, tuple, set)):
            major_heads = [str(x).strip() for x in single_mh if str(x).strip() and str(x).strip().upper() != "ALL"]
        elif single_mh and str(single_mh).strip().upper() not in ("", "ALL"):
            major_heads = [x.strip() for x in str(single_mh).split(",") if x.strip() and x.strip().upper() != "ALL"]
        else:
            major_heads = []
    elif isinstance(major_heads, str):
        major_heads = [x.strip() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]

    bill_type = _cfg("filter_bill_type") or _cfg("bill_type", "")
    custom_excl_bt = _cfg("exclude_bill_types", "")

    # ── Detailed Filter Options (Audit Scope) ────────────────────────────
    # These must be applied at the source query, otherwise large datasets
    # (where detail_df is intentionally not materialised) silently ignore them.
    scope_treasury = _scope_values(_cfg("treasury", ""))
    scope_year = _scope_values(_cfg("year", ""))
    scope_month = _scope_values(_cfg("month", ""))
    scope_party = _scope_keywords(_cfg("filter_party_name", ""))
    scope_voucher = _scope_keywords(_cfg("filter_voucher_no", ""))
    try:
        scope_min_amount = float(str(_cfg("min_filter_amount", 0) or 0).replace(",", "").strip())
    except (ValueError, TypeError):
        scope_min_amount = 0.0
    try:
        scope_max_amount = float(str(_cfg("max_filter_amount", 0) or 0).replace(",", "").strip())
    except (ValueError, TypeError):
        scope_max_amount = 0.0

    # ── Attempt 1: High-Performance DuckDB SIMD Engine directly on SQLite ────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        con = None
        try:
            try:
                conn_clean = sqlite3.connect(db_name, timeout=15.0)
                for obj_name in ["flag_4_summary", "flag_4_detail"]:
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

            import duckdb

            con = duckdb.connect()
            try:
                import hardware_config
                con.execute(hardware_config.get_duckdb_pragmas())
            except Exception:
                import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            col_map = _resolve_columns(table_cols)
            if col_map and "account" in col_map and "amount" in col_map and "name" in col_map:
                c_acc = col_map["account"]
                c_amt = col_map["amount"]
                c_name = col_map["name"]
                c_bt = col_map.get("bill_type")
                c_vch = col_map.get("voucher")
                c_date = col_map.get("date")

                bt_filter = ""
                if c_bt:
                    bt_filter = f"""
                    AND (
                        "{c_bt}" IS NULL 
                        OR (
                            lower(trim(CAST("{c_bt}" AS VARCHAR))) NOT LIKE 'pay bill%'
                            AND lower(trim(CAST("{c_bt}" AS VARCHAR))) NOT LIKE 'pension%'
                            AND lower(trim(CAST("{c_bt}" AS VARCHAR))) NOT LIKE 'वेतन%'
                        )
                    )
                    """
                    if bill_type and str(bill_type).strip() and str(bill_type).strip().upper() != "ALL":
                        clean_bt = str(bill_type).strip().replace("'", "''").upper()
                        bt_filter += f" AND upper(trim(CAST(\"{c_bt}\" AS VARCHAR))) LIKE '%{clean_bt}%'"

                if c_bt and custom_excl_bt:
                    if isinstance(custom_excl_bt, str):
                        custom_bt_items = [x.strip().upper() for x in custom_excl_bt.split(",") if x.strip()]
                    else:
                        custom_bt_items = [str(x).strip().upper() for x in custom_excl_bt if str(x).strip()]
                    for item in custom_bt_items:
                        safe_item = item.replace("'", "''")
                        bt_filter += f" AND upper(CAST(\"{c_bt}\" AS VARCHAR)) NOT LIKE '%{safe_item}%'"

                mh_filter = exclusion_helper.duck_major_head_clause(major_heads, table_cols, vch_col=c_vch)

                # ── Detailed Filter Options (Audit Scope) → SQL clause ───────
                def _col(*names):
                    return _pick_col_priority(table_cols, *names)

                def _sql_clean_str(col_name):
                    return f'NULLIF(regexp_replace(upper(trim(CAST("{col_name}" AS VARCHAR))), \'\\.0+$\', \'\'), \'\')'

                def _duck_mo_from_col(col_name):
                    s = _sql_clean_str(col_name)
                    when_names = " ".join(
                        f"WHEN '{k}' THEN '{v}'" for k, v in _MONTH_NAME_MAP.items()
                    )
                    return f"(CASE {s} {when_names} ELSE CASE WHEN regexp_matches({s}, '^[0-9]{{1,2}}$') THEN lpad({s}, 2, '0') ELSE {s} END END)"

                scope_clauses = []
                tr_col = _col("treasury", "treasury_code", "try_code", "try")
                yr_col = _col("year", "vlc_year", "yr")
                fy_col = _col("fin_year", "financial_year", "fy")
                mo_col = _col("month", "vlc_month", "mon")
                vlc_yr_col = _col("vlc_year")
                vlc_mo_col = _col("vlc_month")
                dt_expr = _duck_dt_expr(c_date) if c_date else None

                if scope_treasury and tr_col:
                    tr_vals = [_norm_scope_token(v) for v in scope_treasury if _norm_scope_token(v)]
                    if tr_vals:
                        safe = ", ".join("'" + v.replace("'", "''") + "'" for v in tr_vals)
                        scope_clauses.append(f"{_sql_clean_str(tr_col)} IN ({safe})")

                # Effective Year & Effective Month expressions with Date_Of_Payment fallback
                yr_sources = []
                if yr_col:
                    yr_sources.append(_sql_clean_str(yr_col))
                if vlc_yr_col and vlc_yr_col != yr_col:
                    yr_sources.append(_sql_clean_str(vlc_yr_col))
                if dt_expr:
                    yr_sources.append(f"CAST(EXTRACT(YEAR FROM {dt_expr}) AS VARCHAR)")
                eff_yr_expr = ("COALESCE(" + ", ".join(yr_sources) + ")") if yr_sources else None

                mo_sources = []
                if mo_col:
                    mo_sources.append(_duck_mo_from_col(mo_col))
                if vlc_mo_col and vlc_mo_col != mo_col:
                    mo_sources.append(_duck_mo_from_col(vlc_mo_col))
                if dt_expr:
                    mo_sources.append(f"lpad(CAST(EXTRACT(MONTH FROM {dt_expr}) AS VARCHAR), 2, '0')")
                eff_mo_expr = ("COALESCE(" + ", ".join(mo_sources) + ")") if mo_sources else None

                if scope_year and (eff_yr_expr or fy_col):
                    yr_subs = []
                    has_mo_or_dt = bool(eff_mo_expr)
                    for raw_y in scope_year:
                        fy_rng = _parse_fy_range(raw_y)
                        if fy_rng:
                            y1, y2 = fy_rng
                            fy_parts = []
                            if fy_col:
                                v1 = f"{y1}-{str(y2)[-2:]}".replace("'", "''")
                                v2 = f"{y1}-{y2}".replace("'", "''")
                                v3 = _norm_scope_token(raw_y).replace("'", "''")
                                fy_parts.append(f"{_sql_clean_str(fy_col)} IN ('{v1}', '{v2}', '{v3}')")
                            if has_mo_or_dt:
                                conds = []
                                if dt_expr:
                                    conds.append(f"({dt_expr} BETWEEN DATE '{y1}-04-01' AND DATE '{y2}-03-31')")
                                if eff_yr_expr and eff_mo_expr:
                                    conds.append(
                                        f"((TRY_CAST({eff_yr_expr} AS INTEGER) = {y1} AND TRY_CAST({eff_mo_expr} AS INTEGER) BETWEEN 4 AND 12)"
                                        f" OR (TRY_CAST({eff_yr_expr} AS INTEGER) = {y2} AND TRY_CAST({eff_mo_expr} AS INTEGER) BETWEEN 1 AND 3))"
                                    )
                                if conds:
                                    fy_parts.append("(" + " OR ".join(conds) + ")")
                            elif not fy_col and eff_yr_expr:
                                fy_parts.append(f"TRY_CAST({eff_yr_expr} AS INTEGER) IN ({y1}, {y2})")
                            if fy_parts:
                                yr_subs.append("(" + " OR ".join(fy_parts) + ")")
                        else:
                            yn = _norm_scope_token(raw_y).replace("'", "''")
                            if yn:
                                cal_parts = []
                                if eff_yr_expr:
                                    cal_parts.append(f"{eff_yr_expr} = '{yn}'")
                                if fy_col:
                                    cal_parts.append(f"{_sql_clean_str(fy_col)} = '{yn}'")
                                if cal_parts:
                                    yr_subs.append("(" + " OR ".join(cal_parts) + ")")
                    if yr_subs:
                        scope_clauses.append("(" + " OR ".join(yr_subs) + ")")

                if scope_month and eff_mo_expr:
                    mo_vals = _normalize_month_tokens(scope_month)
                    if mo_vals:
                        safe_mos = ", ".join("'" + v.replace("'", "''") + "'" for v in mo_vals)
                        scope_clauses.append(f"{eff_mo_expr} IN ({safe_mos})")
                if scope_party and c_name:
                    likes = []
                    for kw in scope_party:
                        safe_kw = str(kw).upper().replace("'", "''")
                        likes.append(f'upper(CAST("{c_name}" AS VARCHAR)) LIKE \'%{safe_kw}%\'')
                    scope_clauses.append("(" + " OR ".join(likes) + ")")
                if scope_voucher and c_vch:
                    likes = []
                    for kw in scope_voucher:
                        safe_kw = str(kw).upper().replace("'", "''")
                        likes.append(f'upper(CAST("{c_vch}" AS VARCHAR)) LIKE \'%{safe_kw}%\'')
                    scope_clauses.append("(" + " OR ".join(likes) + ")")
                amt_expr = exclusion_helper.duck_clean_amount_expr(c_amt)
                acc_expr = exclusion_helper.duck_clean_acc_expr(c_acc)
                if scope_min_amount > 0:
                    scope_clauses.append(f'{amt_expr} >= {scope_min_amount}')
                if scope_max_amount > 0:
                    scope_clauses.append(f'{amt_expr} <= {scope_max_amount}')
                scope_filter = (" AND " + " AND ".join(scope_clauses)) if scope_clauses else ""


                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', c_acc, c_name)

                tol = max(0.0, float(deviation)) / 100.0

                date_select = (
                    f"{_duck_dt_expr(c_date)} AS _dt_sort,"
                    if c_date else "NULL AS _dt_sort,"
                )
                date_order = "f._dt_sort ASC NULLS LAST," if c_date else ""

                if tol == 0.0:
                    # ── Exact 0% Duplicate Engine (Vectorized DuckDB + Physical SQLite Detail Table) ──
                    vch_select = f', CAST("{c_vch}" AS VARCHAR) AS _vch_str' if c_vch else ''
                    vch_agg = "STRING_AGG(DISTINCT f._vch_str, ', ') AS \"Voucher_Numbers\"," if c_vch else "'' AS \"Voucher_Numbers\","
                    date_agg_earliest = "COALESCE(strftime(MIN(f._dt_sort), '%d/%m/%Y'), '') AS \"Earliest_Date\"," if c_date else "'' AS \"Earliest_Date\","
                    date_agg_latest = "COALESCE(strftime(MAX(f._dt_sort), '%d/%m/%Y'), '') AS \"Latest_Date\"" if c_date else "'' AS \"Latest_Date\""

                    con.execute("DROP TABLE IF EXISTS filtered_base;")
                    con.execute("DROP TABLE IF EXISTS exact_dups;")

                    sql_base = f"""
                    CREATE TEMP TABLE filtered_base AS
                    SELECT 
                        rowid,
                        {acc_expr} AS _acc_norm,
                        {amt_expr} AS _amt_norm,
                        SUBSTR(CAST("{c_name}" AS VARCHAR), 1, 50) AS _name_sub
                        {vch_select}
                        {', ' + date_select[:-1] if c_date else ''}
                    FROM sqldb."{table_name}"
                    WHERE "{c_acc}" IS NOT NULL 
                      AND length({acc_expr}) >= 4
                      AND upper({acc_expr}) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      AND "{c_amt}" IS NOT NULL 
                      AND {amt_expr} >= {min_amount}
                      {bt_filter}
                      {mh_filter}
                      {scope_filter}
                      {excl_filter};
                    """
                    con.execute(sql_base)

                    sql_dups = """
                    CREATE TEMP TABLE exact_dups AS
                    SELECT 
                        _acc_norm,
                        ROUND(_amt_norm, 2) AS _dup_amt,
                        COUNT(*) AS _dup_count,
                        SUM(_amt_norm) AS _tot_disb,
                        ROW_NUMBER() OVER (ORDER BY SUM(_amt_norm) DESC, COUNT(*) DESC, _acc_norm ASC, ROUND(_amt_norm, 2) DESC) AS _sum_rank
                    FROM filtered_base
                    GROUP BY _acc_norm, ROUND(_amt_norm, 2)
                    HAVING COUNT(*) > 1;
                    """
                    con.execute(sql_dups)

                    sql_sum = f"""
                    CREATE OR REPLACE TABLE sqldb.flag_4_summary AS
                    SELECT 
                        d._acc_norm AS "{c_acc}",
                        d._dup_amt AS "Duplicate_Amount",
                        d._dup_count AS "Duplicate_Count",
                        ROUND(d._tot_disb, 2) AS "Total_Disbursed",
                        STRING_AGG(DISTINCT f._name_sub, ' | ') AS "Beneficiary_Names",
                        {vch_agg}
                        {date_agg_earliest}
                        {date_agg_latest}
                    FROM exact_dups d
                    JOIN filtered_base f ON d._acc_norm = f._acc_norm AND ROUND(f._amt_norm, 2) = d._dup_amt
                    GROUP BY d._sum_rank, d._acc_norm, d._dup_amt, d._dup_count, d._tot_disb
                    ORDER BY d._sum_rank ASC;
                    """
                    con.execute(sql_sum)

                    sql_det = f"""
                    CREATE OR REPLACE TABLE sqldb.flag_4_detail AS
                    SELECT 
                        f.rowid AS rowid,
                        d._sum_rank AS _sort_rank,
                        d._sum_rank AS _sum_rank,
                        d._dup_amt AS _dup_amt,
                        t.*
                    FROM exact_dups d
                    JOIN filtered_base f ON d._acc_norm = f._acc_norm AND ROUND(f._amt_norm, 2) = d._dup_amt
                    JOIN sqldb."{table_name}" t ON t.rowid = f.rowid
                    ORDER BY d._sum_rank ASC, {date_order} f._amt_norm DESC, f.rowid ASC;
                    """
                    con.execute(sql_det)

                    summary_df = con.execute("SELECT * FROM sqldb.flag_4_summary LIMIT 2500;").df()
                    stats = con.execute(f'SELECT count(*), count(DISTINCT "{c_acc}"), round(sum("Total_Disbursed"), 2), sum("Duplicate_Count") FROM sqldb.flag_4_summary;').fetchone()

                    tot_cases = int(stats[0] or 0) if stats else 0
                    u_accs = int(stats[1] or 0) if stats else 0
                    tot_amt = float(stats[2] or 0.0) if stats else 0.0
                    tot_detail_rows = int(stats[3] or 0) if stats else 0

                    if 0 < tot_detail_rows <= 2500:
                        detail_df = con.execute("SELECT * FROM sqldb.flag_4_detail;").df()
                    elif tot_detail_rows == 0:
                        detail_df = con.execute("SELECT * FROM sqldb.flag_4_detail LIMIT 0;").df()
                    else:
                        detail_df = None

                    con.close()
                    con = None

                    try:
                        conn_sq = sqlite3.connect(db_name, timeout=30.0)
                        conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_4_summary_acc" ON "flag_4_summary"("{c_acc}");')
                        conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_4_detail_acc" ON "flag_4_detail"("{c_acc}");')
                        conn_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_4_detail_rank" ON "flag_4_detail"("_sort_rank");')
                        conn_sq.commit()
                        conn_sq.close()
                    except Exception as e:
                        print(f"[FLAG_4] Warning indexing detail table: {e}")

                    return {
                        "flagged_df": summary_df,
                        "detail_df": detail_df,
                        "has_detail": tot_detail_rows > 0,
                        "n_groups": tot_cases,
                        "n_party_names": u_accs,
                        "total_cases": tot_cases,
                        "total_flagged_rows": tot_cases,
                        "total_detail_rows": tot_detail_rows,
                        "detail_rows": tot_detail_rows,
                        "unique_accounts": u_accs,
                        "total_amount": tot_amt,
                        "error": None,
                    }
                else:
                    # ── Tolerance Duplicate Engine (tol > 0.0) ────────────────────
                    sql = f"""
                    CREATE TEMP TABLE filtered_base AS
                    SELECT rowid,
                           {date_select}
                           {acc_expr} AS _acc_norm,
                           {amt_expr} AS _amt_norm
                    FROM sqldb."{table_name}"
                    WHERE "{c_acc}" IS NOT NULL 
                      AND length({acc_expr}) >= 4
                      AND upper({acc_expr}) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      AND "{c_amt}" IS NOT NULL 
                      AND {amt_expr} >= {min_amount}
                      {bt_filter}
                      {mh_filter}
                      {scope_filter}
                      {excl_filter};

                    CREATE TEMP TABLE scored AS
                    SELECT *,
                           LAG(_amt_norm) OVER (PARTITION BY _acc_norm ORDER BY _amt_norm) as _prev_amt,
                           LEAD(_amt_norm) OVER (PARTITION BY _acc_norm ORDER BY _amt_norm) as _next_amt
                    FROM filtered_base;

                    CREATE TEMP TABLE candidate_rowids AS
                    SELECT rowid, _acc_norm, _amt_norm, _dt_sort
                    FROM scored
                    WHERE (_amt_norm - _prev_amt <= {tol} * _amt_norm) OR (_next_amt - _amt_norm <= {tol} * _amt_norm);

                    CREATE TEMP TABLE flagged_candidates AS
                    SELECT t.*, c._dt_sort, c._acc_norm, c._amt_norm
                    FROM sqldb."{table_name}" t
                    JOIN candidate_rowids c ON t.rowid = c.rowid
                    ORDER BY c._acc_norm ASC, c._amt_norm ASC;
                    """
                    con.execute(sql)
                    cand_df = con.execute("SELECT * FROM flagged_candidates;").df()

                    if cand_df.empty:
                        con.close()
                        con = None
                        _clear_stale_flag4_sqlite(db_name)
                        empty = pd.DataFrame()
                        return {
                            "flagged_df": empty, "detail_df": empty,
                            "n_groups": 0, "n_party_names": 0,
                            "total_cases": 0, "detail_rows": 0,
                            "total_amount": 0.0, "error": None
                        }

                    # Cluster candidate rows into contiguous duplicate groups
                    amt_series = cand_df["_amt_norm"]
                    acc_series = cand_df["_acc_norm"]
                    diff = amt_series - amt_series.shift(1)
                    is_new_grp = (acc_series != acc_series.shift(1)) | (diff > (tol * amt_series.abs()))
                    cand_df["_grp_id"] = np.cumsum(is_new_grp.to_numpy(dtype=bool))

                    grp_counts = cand_df["_grp_id"].value_counts()
                    valid_grps = set(grp_counts[grp_counts > 1].index)
                    detail_df = cand_df[cand_df["_grp_id"].isin(valid_grps)].copy()

                    if detail_df.empty:
                        con.close()
                        con = None
                        _clear_stale_flag4_sqlite(db_name)
                        empty = pd.DataFrame()
                        return {
                            "flagged_df": empty, "detail_df": empty,
                            "n_groups": 0, "n_party_names": 0,
                            "total_cases": 0, "detail_rows": 0,
                            "total_amount": 0.0, "error": None
                        }

                    # Build Summary View (1 row per duplicate case/group)
                    sum_records = []
                    grp_avg_map = {}
                    for gid, grp in detail_df.groupby("_grp_id"):
                        acc_val = grp[c_acc].iloc[0]
                        cnt = len(grp)
                        avg_amt = round(float(grp["_amt_norm"].mean()), 2)
                        grp_avg_map[gid] = avg_amt
                        tot_amt_grp = round(float(grp["_amt_norm"].sum()), 2)
                        names_str = " | ".join(sorted(list(set(str(n).strip() for n in grp[c_name].dropna().unique() if str(n).strip())))) if c_name in grp.columns else ""
                        vch_str = ", ".join(sorted(list(set(str(v).strip() for v in grp[c_vch].dropna().unique() if str(v).strip())))) if c_vch and c_vch in grp.columns else ""
                        dates_list = []
                        if "_dt_sort" in grp.columns:
                            valid_dts = grp["_dt_sort"].dropna().sort_values()
                            dates_list = [d.strftime('%d/%m/%Y') for d in valid_dts]
                        elif c_date and c_date in grp.columns:
                            dates_list = [str(d).strip() for d in grp[c_date].dropna() if str(d).strip()]
                        first_d = dates_list[0] if dates_list else ""
                        last_d = dates_list[-1] if dates_list else ""

                        sum_records.append({
                            "_grp_id": gid,
                            c_acc: acc_val,
                            "Duplicate_Amount": avg_amt,
                            "Duplicate_Count": cnt,
                            "Total_Disbursed": tot_amt_grp,
                            "Beneficiary_Names": names_str,
                            "Voucher_Numbers": vch_str,
                            "Earliest_Date": first_d,
                            "Latest_Date": last_d,
                        })

                    summary_df = pd.DataFrame(sum_records)
                    rank_map = {}
                    if not summary_df.empty:
                        summary_df = summary_df.sort_values(by=["Total_Disbursed", "Duplicate_Count"], ascending=[False, False]).reset_index(drop=True)
                        rank_map = {gid: idx + 1 for idx, gid in enumerate(summary_df["_grp_id"])}
                        summary_df.drop(columns=["_grp_id"], inplace=True, errors="ignore")

                    # Add _dup_amt and _sort_rank to detail_df before dropping helper columns
                    detail_df["_dup_amt"] = detail_df["_grp_id"].map(grp_avg_map)
                    detail_df["_sort_rank"] = detail_df["_grp_id"].map(rank_map).fillna(999999).astype(int)
                    detail_df["_sum_rank"] = detail_df["_sort_rank"]

                    # Sort detail rows by summary group rank, then chronologically ascending
                    if "_dt_sort" in detail_df.columns:
                        detail_df = detail_df.sort_values(by=["_sort_rank", "_dt_sort", "_amt_norm"], ascending=[True, True, False])
                    else:
                        detail_df = detail_df.sort_values(by=["_sort_rank", "_amt_norm"], ascending=[True, False])

                    drop_cols = ["_acc_norm", "_amt_norm", "_prev_amt", "_next_amt", "_dt_sort", "_grp_id"]
                    detail_df.drop(columns=[c for c in drop_cols if c in detail_df.columns], inplace=True, errors="ignore")
                    detail_df.reset_index(drop=True, inplace=True)

                    try:
                        con.register("_df_flag4_sum", summary_df)
                        con.execute("CREATE OR REPLACE TABLE sqldb.flag_4_summary AS SELECT * FROM _df_flag4_sum;")
                        con.register("_df_flag4_det", detail_df)
                        con.execute("CREATE OR REPLACE TABLE sqldb.flag_4_detail AS SELECT * FROM _df_flag4_det;")
                    except Exception as e_persist:
                        print(f"[FLAG_4] Notice persisting tol>0 tables via DuckDB: {e_persist}")
                    finally:
                        con.close()
                        con = None

                    tot_amt = float(summary_df["Total_Disbursed"].sum()) if not summary_df.empty else 0.0
                    n_names = int(detail_df[c_name].nunique()) if not detail_df.empty and c_name in detail_df.columns else 0

                    return {
                        "flagged_df": summary_df,
                        "raw_flagged_df": detail_df,
                        "detail_df": detail_df,
                        "has_detail": True,
                        "n_groups": len(summary_df),
                        "n_party_names": n_names,
                        "total_cases": len(summary_df),
                        "total_flagged_rows": len(summary_df),
                        "total_detail_rows": len(detail_df),
                        "detail_rows": len(detail_df),
                        "unique_accounts": int(summary_df[c_acc].nunique()) if not summary_df.empty and c_acc in summary_df.columns else 0,
                        "total_amount": tot_amt,
                        "error": None,
                    }
            if con is not None:
                con.close()
        except Exception as e:
            if con is not None:
                try: con.close()
                except Exception: pass
            print(f"[FLAG_4] DuckDB execution notice, falling back to Pandas: {e}")

    # ── Attempt 2: Fallback via merge_logic / cached DataFrame ───────────────
    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            return {
                "flagged_df"   : pd.DataFrame(),
                "detail_df"    : pd.DataFrame(),
                "n_groups"     : 0,
                "n_party_names": 0,
                "total_cases"  : 0,
                "detail_rows"  : 0,
                "total_amount" : 0.0,
                "error"        : None,
            }

        columns = list(df.columns)
        col_map = _resolve_columns(columns)
        if col_map is None:
            return {"error": (
                "Required columns (Account Number, Party Name, Amount Paid) not found.\n"
                f"Columns in database: {', '.join(columns)}"
            )}

        COL_ACC    = col_map["account"]
        COL_AMOUNT = col_map["amount"]
        COL_NAME   = col_map["name"]
        COL_BT     = col_map.get("bill_type")
        COL_VOUCHER = col_map.get("voucher")
        COL_DATE   = col_map.get("date")
    except Exception as e:
        return {"error": f"Error loading database from cache:\n{e}"}

    if df.empty:
        return {"error": "The database is empty. Please merge files first."}

    df = df.copy()

    # Normalise keys for comparison
    df["_acc_norm"]    = df[COL_ACC].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)
    df["_amount_norm"] = pd.to_numeric(
        df[COL_AMOUNT].astype(str).str.replace(",", "", regex=False).str.replace("₹", "", regex=False).str.replace(" ", "", regex=False),
        errors="coerce",
    )

    # Drop rows with invalid amounts or accounts
    df_clean = df.dropna(subset=["_amount_norm"]).copy()
    df_clean = df_clean[df_clean["_acc_norm"].str.len() >= 4].copy()
    invalid_accs = {'', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-'}
    df_clean = df_clean[~df_clean["_acc_norm"].str.upper().isin(invalid_accs)].copy()

    # Exclude Pay Bill and Pension bills completely
    if COL_BT:
        df_clean["_bt_norm"] = df_clean[COL_BT].fillna("").astype(str).str.strip().str.upper()
        exclude_mask = (
            df_clean["_bt_norm"].str.startswith("PAY BILL")
            | df_clean["_bt_norm"].str.startswith("PENSION")
            | df_clean["_bt_norm"].str.startswith("वेतन")
        )
        df_analysis = df_clean[~exclude_mask].copy()
    else:
        df_analysis = df_clean.copy()

    if COL_BT and custom_excl_bt:
        if isinstance(custom_excl_bt, str):
            custom_bt_items = [x.strip().upper() for x in custom_excl_bt.split(",") if x.strip()]
        elif isinstance(custom_excl_bt, list):
            custom_bt_items = [str(x).strip().upper() for x in custom_excl_bt if str(x).strip()]
        else:
            custom_bt_items = []
        if custom_bt_items:
            clean_patt = "|".join(re.escape(k) for k in custom_bt_items if k)
            c_mask = df_analysis["_bt_norm"].str.contains(clean_patt, case=False, na=False, regex=True)
            df_analysis = df_analysis[~c_mask].copy()

    # Apply Bill Type filter
    if COL_BT and bill_type and str(bill_type).strip().upper() != "ALL":
        bt_val = str(bill_type).strip().upper()
        if bt_val:
            df_analysis = df_analysis[df_analysis[COL_BT].astype(str).str.strip().str.upper().str.contains(bt_val, na=False)].copy()

    df_analysis = df_analysis[df_analysis["_amount_norm"] >= min_amount].copy()

    # Apply Party Exclusions
    df_analysis = exclusion_helper.filter_dataframe_exclusions(df_analysis, COL_ACC, COL_NAME)

    # Normalize Major Head (strip '.0' and fallback to Voucher_Number if Major_Head is blank/null)
    mh_col = next((c for c in df_analysis.columns if c.lower().replace(" ", "_") in ("major_head", "mh")), None)
    def _extract_mh(v_str):
        parts = str(v_str).split('/')
        return parts[1].strip().upper() if len(parts) >= 2 else ""

    if mh_col:
        mh_series = df_analysis[mh_col].map(_norm_scope_token)
        if COL_VOUCHER:
            empty_mh = (mh_series == "")
            if empty_mh.any():
                mh_series.loc[empty_mh] = df_analysis.loc[empty_mh, COL_VOUCHER].apply(_extract_mh)
        df_analysis["_mh_norm"] = mh_series
    elif COL_VOUCHER:
        df_analysis["_mh_norm"] = df_analysis[COL_VOUCHER].apply(_extract_mh)
    else:
        df_analysis["_mh_norm"] = ""

    if major_heads:
        mh_clean_list = [_norm_scope_token(m) for m in major_heads if _norm_scope_token(m) and _norm_scope_token(m) != "ALL"]
        if mh_clean_list:
            df_analysis = df_analysis[df_analysis["_mh_norm"].isin(mh_clean_list)].copy()

    # ── Detailed Filter Options (Audit Scope) ────────────────────────────
    if scope_treasury or scope_year or scope_month:
        tmy_mask = build_pandas_scope_mask(
            df_analysis,
            scope_treasury=scope_treasury,
            scope_year=scope_year,
            scope_month=scope_month,
        )
        df_analysis = df_analysis[tmy_mask].copy()
    if scope_party and COL_NAME in df_analysis.columns:
        party_mask = pd.Series(False, index=df_analysis.index)
        for kw in scope_party:
            party_mask |= df_analysis[COL_NAME].astype(str).str.upper().str.contains(
                str(kw).upper(), regex=False, na=False
            )
        df_analysis = df_analysis[party_mask].copy()
    if scope_voucher and COL_VOUCHER and COL_VOUCHER in df_analysis.columns:
        vch_mask = pd.Series(False, index=df_analysis.index)
        for kw in scope_voucher:
            vch_mask |= df_analysis[COL_VOUCHER].astype(str).str.upper().str.contains(
                str(kw).upper(), regex=False, na=False
            )
        df_analysis = df_analysis[vch_mask].copy()
    if scope_min_amount > 0:
        df_analysis = df_analysis[df_analysis["_amount_norm"] >= scope_min_amount].copy()
    if scope_max_amount > 0:
        df_analysis = df_analysis[df_analysis["_amount_norm"] <= scope_max_amount].copy()

    if df_analysis.empty:
        empty = pd.DataFrame()
        return {
            "flagged_df"   : empty,
            "detail_df"    : empty,
            "n_groups"     : 0,
            "n_party_names": 0,
            "total_cases"  : 0,
            "detail_rows"  : 0,
            "total_amount" : 0.0,
            "error"        : None,
        }

    # Find duplicates grouped by Account Number and Amount Paid with deviation tolerance
    df_sorted = df_analysis.sort_values(by=["_acc_norm", "_amount_norm"]).reset_index(drop=True)
    tol = max(0.0, float(deviation)) / 100.0

    if tol > 0.0:
        amt_series = df_sorted["_amount_norm"]
        acc_series = df_sorted["_acc_norm"]
        diff = amt_series - amt_series.shift(1)
        is_new_grp = (acc_series != acc_series.shift(1)) | (diff > (tol * amt_series.abs()))
        df_sorted["_grp_id"] = np.cumsum(is_new_grp.to_numpy(dtype=bool))
    else:
        acc_series = df_sorted["_acc_norm"]
        amt_series = df_sorted["_amount_norm"].round(2)
        is_new_grp = (acc_series != acc_series.shift(1)) | (amt_series != amt_series.shift(1))
        df_sorted["_grp_id"] = np.cumsum(is_new_grp.to_numpy(dtype=bool))

    grp_counts = df_sorted["_grp_id"].value_counts()
    valid_grps = set(grp_counts[grp_counts > 1].index)
    detail_df = df_sorted[df_sorted["_grp_id"].isin(valid_grps)].copy()

    if detail_df.empty:
        empty = pd.DataFrame()
        return {
            "flagged_df"   : empty,
            "detail_df"    : empty,
            "n_groups"     : 0,
            "n_party_names": 0,
            "total_cases"  : 0,
            "detail_rows"  : 0,
            "total_amount" : 0.0,
            "error"        : None,
        }

    # Build Summary DataFrame
    sum_records = []
    grp_avg_map = {}
    for gid, grp in detail_df.groupby("_grp_id"):
        acc_val = grp[COL_ACC].iloc[0]
        cnt = len(grp)
        avg_amt = round(float(grp["_amount_norm"].mean()), 2)
        grp_avg_map[gid] = avg_amt
        tot_amt_grp = round(float(grp["_amount_norm"].sum()), 2)
        names_str = " | ".join(sorted(list(set(str(n).strip() for n in grp[COL_NAME].dropna().unique() if str(n).strip())))) if COL_NAME in grp.columns else ""
        vch_str = ", ".join(sorted(list(set(str(v).strip() for v in grp[COL_VOUCHER].dropna().unique() if str(v).strip())))) if COL_VOUCHER and COL_VOUCHER in grp.columns else ""
        dates_list = []
        if COL_DATE and COL_DATE in grp.columns:
            dt_s = pd.to_datetime(grp[COL_DATE], format="mixed", dayfirst=True, errors="coerce").dropna().sort_values()
            dates_list = [d.strftime('%d/%m/%Y') for d in dt_s]
        first_d = dates_list[0] if dates_list else ""
        last_d = dates_list[-1] if dates_list else ""

        sum_records.append({
            "_grp_id": gid,
            COL_ACC: acc_val,
            "Duplicate_Amount": avg_amt,
            "Duplicate_Count": cnt,
            "Total_Disbursed": tot_amt_grp,
            "Beneficiary_Names": names_str,
            "Voucher_Numbers": vch_str,
            "Earliest_Date": first_d,
            "Latest_Date": last_d,
        })

    summary_df = pd.DataFrame(sum_records)
    rank_map = {}
    if not summary_df.empty:
        summary_df = summary_df.sort_values(by=["Total_Disbursed", "Duplicate_Count"], ascending=[False, False]).reset_index(drop=True)
        rank_map = {gid: idx + 1 for idx, gid in enumerate(summary_df["_grp_id"])}
        summary_df.drop(columns=["_grp_id"], inplace=True, errors="ignore")

    detail_df["_dup_amt"] = detail_df["_grp_id"].map(grp_avg_map)
    detail_df["_sort_rank"] = detail_df["_grp_id"].map(rank_map).fillna(999999).astype(int)
    detail_df["_sum_rank"] = detail_df["_sort_rank"]

    # Sort detail by summary group rank, then chronologically ascending
    if COL_DATE and COL_DATE in detail_df.columns:
        detail_df["_dt_sort"] = merge_logic.fast_vectorized_date_parse(detail_df[COL_DATE])
        detail_df = detail_df.sort_values(by=["_sort_rank", "_dt_sort", "_amount_norm"], ascending=[True, True, False])
        detail_df.drop(columns=["_dt_sort"], inplace=True, errors="ignore")
    else:
        detail_df = detail_df.sort_values(by=["_sort_rank", "_amount_norm"], ascending=[True, False])

    cols_to_drop = [c for c in ["_acc_norm", "_amount_norm", "_mh_norm", "_bt_norm", "_grp_id"] if c in detail_df.columns]
    detail_df = detail_df.drop(columns=cols_to_drop).reset_index(drop=True)

    tot_amt = float(summary_df["Total_Disbursed"].sum()) if not summary_df.empty else 0.0

    return {
        "flagged_df"        : summary_df,
        "raw_flagged_df"    : detail_df,
        "detail_df"         : detail_df,
        "has_detail"        : True,
        "n_groups"          : len(summary_df),
        "n_party_names"     : int(detail_df[COL_NAME].nunique()) if COL_NAME in detail_df.columns else 0,
        "total_cases"       : len(summary_df),
        "total_flagged_rows": len(summary_df),
        "total_detail_rows" : len(detail_df),
        "detail_rows"       : len(detail_df),
        "unique_accounts"   : int(summary_df[COL_ACC].nunique()) if not summary_df.empty and COL_ACC in summary_df.columns else 0,
        "total_amount"      : tot_amt,
        "error"             : None,
    }


# ─────────────────────────────────────────────────────────────────────────────
# TABLE MODEL WRAPPER FOR PANDAS DATAFRAMES IN QTABLEVIEW
# ─────────────────────────────────────────────────────────────────────────────
class Flag4PandasTableModel(QAbstractTableModel):
    def create_epay_folder_icon(self):
        from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
        from PySide6.QtCore import Qt
        
        pixmap = QPixmap(20, 20)
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        
        folder_color = QColor("#ffb300")
        painter.setBrush(folder_color)
        painter.setPen(Qt.NoPen)
        
        painter.drawRoundedRect(2, 3, 8, 4, 1, 1)
        painter.drawRoundedRect(2, 6, 16, 11, 1.5, 1.5)
        
        painter.setPen(QColor("#ffffff"))
        font = QFont("Arial", 8, QFont.Bold)
        painter.setFont(font)
        painter.drawText(2, 5, 16, 11, Qt.AlignCenter, "e")
        
        painter.end()
        return QIcon(pixmap)

    def __init__(self, df, display_rows, headers, widths, row_idx_map, amount_col_idx=None, on_check_changed=None, panel=None, show_folder_icon=False):
        super().__init__()
        self._df = df
        self.headers_list = list(headers)
        self.widths = list(widths)
        self.amount_col_idx = amount_col_idx
        self.on_check_changed = on_check_changed
        self.sort_col = None
        self.sort_desc = False
        self.active_filters = {}
        self.show_folder_icon = show_folder_icon
        self._folder_icon = None
        self._epay_icon = None
        if self.show_folder_icon in (True, "both"):
            from PySide6.QtWidgets import QApplication, QStyle
            self._folder_icon = QApplication.style().standardIcon(QStyle.SP_DirIcon)
        if self.show_folder_icon in (True, "both", "epay_only"):
            self._epay_icon = self.create_epay_folder_icon()

        self.panel = panel
        if self.panel is None and on_check_changed is not None:
            if hasattr(on_check_changed, "__self__"):
                self.panel = on_check_changed.__self__

        self.display_rows = []
        self.row_idx_map = []
        
        if df.empty or not display_rows:
            return
            
        groups = []
        current_group = []
        for d_row, o_idx in zip(display_rows, row_idx_map):
            if o_idx is None:
                if current_group:
                    groups.append(current_group)
                    current_group = []
            else:
                current_group.append((d_row, o_idx))
        if current_group:
            groups.append(current_group)

        cols = [c for c in df.columns if not c.startswith("_") and c != "Color Tag"]
        col_map = _resolve_columns(cols) or {}
        acc_col = col_map.get("account", "")
        amount_col = col_map.get("amount", "")
        
        for gp in groups:
            gp_orig_indices = [item[1] for item in gp]
            first_orig_idx = gp_orig_indices[0]
            acc_val = ""
            amt_val = ""
            if acc_col and acc_col in df.columns:
                acc_val = str(df.at[first_orig_idx, acc_col]).strip()
            if amount_col and amount_col in df.columns:
                amt_val = str(df.at[first_orig_idx, amount_col]).strip()
            
            header_label = "Select Group"
            
            header_row = [""] * len(display_rows[0])
            if len(header_row) > 1:
                header_row[1] = header_label
            else:
                header_row[0] = header_label
                
            if self.show_folder_icon in (True, "both"):
                header_row.insert(1, "")
                header_row.insert(2, "")
            elif self.show_folder_icon == "epay_only":
                header_row.insert(1, "")
                
            self.display_rows.append(header_row)
            self.row_idx_map.append({
                "type": "group_header",
                "indices": gp_orig_indices,
                "label": header_label
            })
            
            for d_row, o_idx in gp:
                r_item = list(d_row)
                if self.show_folder_icon in (True, "both"):
                    r_item.insert(1, "")
                    r_item.insert(2, "e")
                elif self.show_folder_icon == "epay_only":
                    r_item.insert(1, "e")
                self.display_rows.append(r_item)
                self.row_idx_map.append(o_idx)

        if self.show_folder_icon in (True, "both"):
            self.headers_list.insert(1, "📁")
            self.widths.insert(1, 35)
            self.headers_list.insert(2, "e")
            self.widths.insert(2, 30)
            if self.amount_col_idx is not None and self.amount_col_idx >= 1:
                self.amount_col_idx += 2
        elif self.show_folder_icon == "epay_only":
            self.headers_list.insert(1, "e")
            self.widths.insert(1, 35)
            if self.amount_col_idx is not None and self.amount_col_idx >= 1:
                self.amount_col_idx += 1

    def update_header_indicators(self, sort_col, sort_desc, active_filters):
        self.sort_col = sort_col
        self.sort_desc = sort_desc
        self.active_filters = active_filters

    def rowCount(self, parent=None):
        return len(self.display_rows)

    def columnCount(self, parent=None):
        return len(self.headers_list)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        
        row = index.row()
        col = index.column()
        orig_idx = self.row_idx_map[row] if row < len(self.row_idx_map) else None

        if self.show_folder_icon in (True, "both"):
            if col == 1:
                if not isinstance(orig_idx, dict) and orig_idx is not None:
                    if role == Qt.DecorationRole:
                        return self._folder_icon
                    if role == Qt.ToolTipRole:
                        return "Open downloaded voucher folder"
                    if role == Qt.DisplayRole:
                        return ""
                return None
            if col == 2:
                if not isinstance(orig_idx, dict) and orig_idx is not None:
                    if role == Qt.DecorationRole:
                        return self._epay_icon
                    if role == Qt.ToolTipRole:
                        return "Open downloaded E-Payment status folder"
                    if role == Qt.DisplayRole:
                        return ""
                else:
                    if role == Qt.DisplayRole:
                        return ""
                return None
        elif self.show_folder_icon == "epay_only":
            if col == 1:
                if not isinstance(orig_idx, dict) and orig_idx is not None:
                    if role == Qt.DecorationRole:
                        return self._epay_icon
                    if role == Qt.ToolTipRole:
                        return "Open downloaded E-Payment status folder"
                    if role == Qt.DisplayRole:
                        return ""
                else:
                    if role == Qt.DisplayRole:
                        return ""
                return None

        if role == Qt.DisplayRole:
            val = self.display_rows[row][col]
            return str(val) if val is not None else ""

        if role == Qt.CheckStateRole and col == 0:
            if orig_idx is None:
                return None
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                indices = orig_idx["indices"]
                if "_selected" in self._df.columns:
                    selected_states = [self._df.at[idx, "_selected"] for idx in indices if idx in self._df.index]
                    if all(selected_states):
                        return Qt.Checked
                    elif any(selected_states):
                        return Qt.PartiallyChecked
                    else:
                        return Qt.Unchecked
                return Qt.Checked
            
            if "_selected" in self._df.columns:
                is_sel = self._df.at[orig_idx, "_selected"]
                return Qt.Checked if is_sel else Qt.Unchecked
            return Qt.Checked

        if role == Qt.BackgroundRole:
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                return QColor("#22252a")
            if orig_idx is None:
                return QColor("#1a1d22")  # Group separator highlight
            
            if "Color Tag" in self._df.columns:
                color_tag = self._df.at[orig_idx, "Color Tag"]
                if color_tag == "verified_red":
                    return QColor("#4a1c1c")
                elif color_tag == "cleared_safe":
                    if "E-Pay Status" in self._df.columns:
                        epay_status = str(self._df.at[orig_idx, "E-Pay Status"]).strip().lower()
                        if "cleared" in epay_status:
                            return QColor("#1a331e")
                    else:
                        return QColor("#1a331e")
            return None

        if role == Qt.ForegroundRole:
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                return QColor("#4fc3f7")
            if self.show_folder_icon and col == 2 and not isinstance(orig_idx, dict) and orig_idx is not None:
                return QColor("#29b6f6")
            if orig_idx is None:
                return None
            if "Color Tag" in self._df.columns:
                color_tag = self._df.at[orig_idx, "Color Tag"]
                if color_tag == "verified_red":
                    return QColor("#ff8a80")
                elif color_tag == "cleared_safe":
                    if "E-Pay Status" in self._df.columns:
                        epay_status = str(self._df.at[orig_idx, "E-Pay Status"]).strip().lower()
                        if "cleared" in epay_status:
                            return QColor("#a5d6a7")
                    else:
                        return QColor("#a5d6a7")
            return None

        if role == Qt.FontRole:
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                font = QFont()
                font.setBold(True)
                return font
            if self.show_folder_icon and col == 2 and not isinstance(orig_idx, dict) and orig_idx is not None:
                font = QFont()
                font.setBold(True)
                return font
            return None

        if role == Qt.TextAlignmentRole:
            if col == self.amount_col_idx:
                return Qt.AlignRight | Qt.AlignVCenter
            return Qt.AlignLeft | Qt.AlignVCenter

        return None

    def _update_selected_in_all_dfs(self, idx, checked):
        if "_selected" in self._df.columns:
            self._df.at[idx, "_selected"] = checked
        panel = getattr(self, "panel", None)
        if panel is not None:
            if hasattr(panel, "_filter_manager") and panel._filter_manager is not None:
                fm_df = panel._filter_manager.original_df
                if fm_df is not None and "_selected" in fm_df.columns and idx in fm_df.index:
                    fm_df.at[idx, "_selected"] = checked
            if hasattr(panel, "_result") and isinstance(panel._result, dict):
                for key in ["flagged_df", "raw_flagged_df", "detail_df"]:
                    res_df = panel._result.get(key)
                    if res_df is not None and isinstance(res_df, pd.DataFrame):
                        if "_selected" in res_df.columns and idx in res_df.index:
                            res_df.at[idx, "_selected"] = checked

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid():
            return False
        
        row = index.row()
        col = index.column()
        orig_idx = self.row_idx_map[row] if row < len(self.row_idx_map) else None

        if role == Qt.CheckStateRole and col == 0 and orig_idx is not None:
            checked = (value == Qt.Checked.value or value == Qt.Checked)
            
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                indices = orig_idx["indices"]
                if "_selected" in self._df.columns:
                    for idx in indices:
                        if idx in self._df.index:
                            self._update_selected_in_all_dfs(idx, checked)
                    
                    self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1), [Qt.CheckStateRole])
                    
                    if self.on_check_changed:
                        try:
                            self.on_check_changed()
                        except Exception:
                            pass
                    return True
            
            elif "_selected" in self._df.columns:
                self._update_selected_in_all_dfs(orig_idx, checked)
                self.dataChanged.emit(index, index, [Qt.CheckStateRole])
                
                header_row = -1
                for r in range(row, -1, -1):
                    o = self.row_idx_map[r]
                    if isinstance(o, dict) and o.get("type") == "group_header":
                        header_row = r
                        break
                if header_row != -1:
                    header_index = self.index(header_row, 0)
                    self.dataChanged.emit(header_index, header_index, [Qt.CheckStateRole])
                
                if self.on_check_changed:
                    try:
                        self.on_check_changed()
                    except Exception:
                        pass
                return True
        return False

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            if section < len(self.headers_list):
                label = self.headers_list[section]
                clean_label = label.replace("  ▲", "").replace("  ▼", "").replace("  [🔍]", "")
                df_col = clean_label.replace(" ", "_")
                display_text = label
                if self.sort_col == df_col:
                    display_text += "  ▼" if self.sort_desc else "  ▲"
                if df_col in self.active_filters:
                    display_text += "  [🔍]"
                return display_text
        if orientation == Qt.Vertical:
            if section < len(self.row_idx_map):
                orig_idx = self.row_idx_map[section]
                if orig_idx is None or (isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header"):
                    return ""
            return str(section + 1)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        
        row = index.row()
        col = index.column()
        orig_idx = self.row_idx_map[row] if row < len(self.row_idx_map) else None

        if col == 0 and orig_idx is not None:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
        
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable


class AnalysisWorker(QThread):
    finished = Signal(object)

    def __init__(self, run_func):
        super().__init__()
        self.run_func = run_func

    def run(self):
        try:
            res = self.run_func()
            self.finished.emit(res)
        except Exception as e:
            self.finished.emit({"error": str(e)})
class EPayDownloadProgressDialog(QDialog):
    def __init__(self, parent, total_count):
        super().__init__(parent)
        self.setWindowTitle("E-Payment Downloader")
        self.setFixedSize(450, 160)
        if qss_style:
            self.setStyleSheet(qss_style.STYLE_SHEET)
        
        self.total_count = total_count
        self.cancelled = False
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        
        self.lbl_title = QLabel("Downloading E-Payment Status Reports...")
        self.lbl_title.setStyleSheet("color: #4fc3f7; font-size: 13px; font-weight: bold;")
        layout.addWidget(self.lbl_title)
        
        self.lbl_status = QLabel("Initializing downloads...")
        self.lbl_status.setStyleSheet("color: #e8c84a; font-size: 11px;")
        layout.addWidget(self.lbl_status)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, total_count)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(12)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #2d3139;
                border: 1px solid #1e2127;
                border-radius: 6px;
                text-align: center;
                color: white;
            }
            QProgressBar::chunk {
                background-color: #4fc3f7;
                border-radius: 6px;
            }
        """)
        layout.addWidget(self.progress_bar)
        
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.close_btn = QPushButton("Cancel / Close")
        self.close_btn.setFixedWidth(120)
        self.close_btn.setFixedHeight(28)
        self.close_btn.setStyleSheet("""
            QPushButton {
                background-color: #e05c5c;
                color: white;
                font-weight: bold;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #c62828;
            }
        """)
        self.close_btn.clicked.connect(self._on_close_clicked)
        btn_layout.addWidget(self.close_btn)
        
        layout.addLayout(btn_layout)
        
    def _on_close_clicked(self):
        self.cancelled = True
        self.reject()
        
    def closeEvent(self, event):
        self.cancelled = True
        super().closeEvent(event)
        
    def update_progress(self, msg, color=None):
        self.lbl_status.setText(msg)
        if color:
            self.lbl_status.setStyleSheet(f"color: {color}; font-size: 11px;")
            
        import re
        m = re.search(r"Downloading\s+(\d+)/(\d+)", msg)
        if m:
            curr = int(m.group(1))
            self.progress_bar.setValue(curr)


# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────
class Flag4UI(QWidget):
    FLAG_NUM = 4
    _ACCENT         = "#4fc3f7"          
    _ACCENT_HOVER   = "#0288d1"
    _EXPORT_COLOR   = "#1f538d"
    _EXPORT_HOVER   = "#14375e"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self._db     = db_name
        self._table  = table_name
        self._result = None
        self._filter_manager = None
        self._epay_analysis_results = None
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        QTimer.singleShot(100, self._run_analysis)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Header with cards & buttons
        hdr = QHBoxLayout()
        hdr.setSpacing(15)

        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._card_groups = self._make_card(cards_layout, "Duplicate Groups", "—")
        self._card_names  = self._make_card(cards_layout, "Party Names Involved", "—")
        self._card_rows   = self._make_card(cards_layout, "Total Flagged Rows",  "—")
        self._card_amount = self._make_card(cards_layout, "Total Amount (₹)", "—")

        hdr.addLayout(cards_layout, stretch=1)

        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)


        self._export_btn = QPushButton("Export ▾")
        self._export_btn.setFixedWidth(100)
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {self._EXPORT_COLOR};
                color: white;
            }}
            QPushButton:hover {{
                background-color: {self._EXPORT_HOVER};
            }}
        """)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_click)
        btns_layout.addWidget(self._export_btn)

        self._rerun_btn = QPushButton("⟳  Re-run")
        self._rerun_btn.setFixedWidth(90)
        self._rerun_btn.setFixedHeight(32)
        self._rerun_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {self._ACCENT};
                color: #1a1d22;
            }}
            QPushButton:hover {{
                background-color: {self._ACCENT_HOVER};
            }}
        """)
        self._rerun_btn.clicked.connect(self._run_analysis)
        btns_layout.addWidget(self._rerun_btn)

        self._settings_btn = QPushButton("⚙ Settings")
        self._settings_btn.setFixedWidth(90)
        self._settings_btn.setFixedHeight(32)
        self._settings_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d3139;
                color: white;
            }
            QPushButton:hover {
                background-color: #3e4451;
            }
        """)
        self._settings_btn.clicked.connect(self._on_settings_click)
        btns_layout.addWidget(self._settings_btn)

        hdr.addLayout(btns_layout)
        layout.addLayout(hdr)

        # Status Label
        self._status_label = QLabel("Running analysis…")
        self._status_label.setStyleSheet("color: #9ea3ad; font-size: 12px;")
        layout.addWidget(self._status_label)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {self._ACCENT}; }}")
        self._progress.setRange(0, 0)
        layout.addWidget(self._progress)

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
        tbl_layout.addWidget(self._tree)
        self._tree.clicked.connect(self._on_table_cell_clicked)
        layout.addWidget(self.tbl_frame, stretch=1)

        # Bottom buttons
        bottom = QHBoxLayout()
        bottom.setSpacing(15)



        self._epay_btn = QPushButton("E-Payment Status")
        self._epay_btn.setFixedHeight(36)
        self._epay_btn.setEnabled(False)
        self._epay_btn.clicked.connect(self._initiate_epay_status)
        bottom.addWidget(self._epay_btn)

        # Worker count control for e-payment downloads
        from PySide6.QtWidgets import QSpinBox
        epay_worker_lbl = QLabel("Workers:")
        epay_worker_lbl.setStyleSheet("color: #9ea3ad; font-size: 11px;")
        bottom.addWidget(epay_worker_lbl)
        self._epay_worker_spin = QSpinBox()
        self._epay_worker_spin.setMinimum(1)
        self._epay_worker_spin.setMaximum(10)
        self._epay_worker_spin.setValue(3)
        self._epay_worker_spin.setFixedWidth(55)
        self._epay_worker_spin.setFixedHeight(36)
        self._epay_worker_spin.setToolTip("Number of parallel browser workers for E-Payment status downloads (1-10)")
        bottom.addWidget(self._epay_worker_spin)

        self._voucher_download_btn = QPushButton("Download Voucher")
        self._voucher_download_btn.setFixedHeight(36)
        self._voucher_download_btn.setEnabled(False)
        self._voucher_download_btn.clicked.connect(self._initiate_voucher_download)
        bottom.addWidget(self._voucher_download_btn)

        self._epay_analysis_btn = QPushButton("E-Payment Analysis")
        self._epay_analysis_btn.setFixedHeight(36)
        self._epay_analysis_btn.setEnabled(False)
        self._epay_analysis_btn.setStyleSheet("""
            QPushButton {
                background-color: #2e7d32;
                color: white;
            }
            QPushButton:hover {
                background-color: #1b5e20;
            }
        """)
        self._epay_analysis_btn.clicked.connect(self._open_epay_analysis_view)
        bottom.addWidget(self._epay_analysis_btn)

        bottom.addStretch()
        layout.addLayout(bottom)

    def _make_card(self, parent_layout, label: str, value: str) -> QLabel:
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
        lbl_val.setStyleSheet(f"color: {self._ACCENT}; font-size: 16px; font-weight: bold;")
        lbl_val.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(lbl_val)

        parent_layout.addWidget(card)
        return lbl_val

    def _set_export_buttons_state(self, state):
        enabled = (state == "normal" or state == True)
        self._export_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        if hasattr(self, "_voucher_download_btn"):
            self._voucher_download_btn.setEnabled(enabled)
        if enabled:
            self._epay_analysis_btn.setEnabled(self._epay_analysis_results is not None)
        else:
            self._epay_analysis_btn.setEnabled(False)

    def _on_settings_click(self):
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(4, self)
        if dialog.exec():
            self._run_analysis()

    def _on_export_click(self):
        if not self._result or "flagged_df" not in self._result:
            QMessageBox.warning(self, "No Data", "There is no flagged data to export.")
            return
            
        df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                df = self._filter_manager.get_filtered_df()
            except Exception:
                pass
                
        if "_selected" in df.columns:
            selected_df = df[df["_selected"] == True]
            if selected_df.empty:
                ans = QMessageBox.question(
                    self,
                    "No Rows Selected",
                    "You have unchecked all rows. Do you want to export all rows instead?",
                    QMessageBox.Yes | QMessageBox.No
                )
                if ans != QMessageBox.Yes:
                    return
            else:
                df = selected_df
                
        export_helper.show_export_menu(
            self._export_btn, 
            df, 
            default_filename="Flag4_Duplicate_Amount", 
            group_by_cols=["Account_Number", "Amount_Paid"]
        )

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return
            
        df = self._result["flagged_df"]
        if df.empty or not self.row_idx_map:
            return
            
        if "_selected" in df.columns:
            for orig_idx in self.row_idx_map:
                if orig_idx is not None and not isinstance(orig_idx, dict):
                    df.at[orig_idx, "_selected"] = checked
                    
        model = self._tree.model()
        if model:
            model.layoutChanged.emit()
            
        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _run_analysis(self):
        self._epay_analysis_results = None
        self._status_label.setText("⏳  Running analysis…")
        self._status_label.setStyleSheet("color: yellow; font-size: 12px;")
        self._set_export_buttons_state("disabled")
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

    def _show_result(self, result: dict):
        if result.get("error"):
            self._status_label.setText(f"❌  {result['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        for df_key in ["flagged_df", "raw_flagged_df"]:
            if df_key in result and isinstance(result[df_key], pd.DataFrame):
                result[df_key] = result[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        n_groups = result["n_groups"]
        n_names  = result["n_party_names"]
        n_rows   = result["total_cases"]
        amount   = result["total_amount"]
        self._result = result
        df       = result["flagged_df"]
        
        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True

        self._card_groups.setText(f"{n_groups:,}")
        self._card_names.setText(f"{n_names:,}")
        self._card_rows.setText(f"{n_rows:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(amount)}")

        if n_rows == 0:
            self._status_label.setText("No duplicate payments found")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Details of Flagged Duplicate Payment ({n_rows:,} rows)"
        if n_rows > 1000:
            status_text += f" (Showing top 1,000 rows. Export to Excel to get all {n_rows:,} rows)"
        self._status_label.setText(status_text)
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")

        if not self._filter_manager:
            self._filter_manager = sheet_filter.SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)
            
        self._populate_tree(df)
        self._set_export_buttons_state("normal")

    def _populate_tree(self, df: pd.DataFrame):
        if len(df) > 1000:
            df = df.head(1000)

        if df.empty:
            model = Flag4PandasTableModel(pd.DataFrame(), [["No duplicate payment records found."]], ["Result"], [600], [])
            self._tree.setModel(model)
            self.row_idx_map = []
            return

        cols = [c for c in df.columns if not c.startswith("_")]
        headers = [col.replace("_", " ") for col in cols]

        _WIDTHS = {
            "SrNo"           : 55,
            "Party_Code"     : 90,
            "Party_Name"     : 200,
            "Account_Number" : 150,
            "Amount_Paid"    : 120,
            "IFSC_Code"      : 110,
            "Payment_Mode"   : 100,
            "Date_Of_Payment": 130,
            "Voucher_Number" : 180,
            "E-Pay Status"   : 180,
        }

        widths = [_WIDTHS.get(col, 130) for col in cols]

        # Put Checkbox column header "Select" as column 0
        headers.insert(0, "")
        widths.insert(0, 45)

        col_map    = _resolve_columns(cols) or {}
        acc_col    = col_map.get("account", "")
        amount_col = col_map.get("amount", "")
        amt_col_idx = cols.index(amount_col) + 1 if amount_col in cols else None

        prev_key  = None    
        row_data = []
        self.row_idx_map = []

        for idx, row in df.iterrows():
            curr_key = (
                str(row.get(acc_col,    "")).strip(),
                str(row.get(amount_col, "")).strip(),
            )

            if curr_key != prev_key:
                if prev_key is not None:
                    row_data.append([""] * (len(cols) + 1))
                    self.row_idx_map.append(None)
                prev_key = curr_key

            values = [""]
            for col in cols:
                val = row[col]
                if col == amount_col:
                    try:
                        values.append(f"₹{merge_logic.format_indian_currency(val)}")
                    except Exception:
                        values.append(val)
                else:
                    values.append(val)

            row_data.append(values)
            self.row_idx_map.append(idx)

        model = Flag4PandasTableModel(
            df, row_data, headers, widths, self.row_idx_map, 
            amount_col_idx=amt_col_idx, 
            on_check_changed=self._update_header_checkbox_state_safely,
            show_folder_icon="epay_only"
        )
        self.row_idx_map = model.row_idx_map
        self._tree.setModel(model)
        export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
        export_helper.auto_fit_columns(self._tree)

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _update_header_checkbox_state_safely(self):
        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_table_cell_clicked(self, index):
        col = index.column()
        if col == 1:
            row = index.row()
            model = self._tree.model()
            if not model or row >= len(model.row_idx_map):
                return
            orig_idx = model.row_idx_map[row]
            if orig_idx is None or isinstance(orig_idx, dict):
                return
            df = model._df
            row_data = df.loc[orig_idx]
            flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_unknown"
            export_helper.open_epay_folder_for_row(self, row_data, flag_name)

    def _get_checked_rows(self):
        if not self._result or self._result.get("error"):
            return pd.DataFrame()
        df = self._filter_manager.get_filtered_df() if self._filter_manager else self._result["flagged_df"]
        if "_selected" in df.columns:
            return df[df["_selected"] == True].copy()
        return df.copy()
    def _initiate_epay_status(self):
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for E-Payment Status check.")
            return
            
        import epayment_downloader
        filtered_df, ok = epayment_downloader.ask_min_amount_and_filter(self, df)
        if not ok or filtered_df is None:
            return
        flag_name = f"flag_{self.FLAG_NUM}"
        
        self._set_export_buttons_state("disabled")
        
        progress_dialog = EPayDownloadProgressDialog(self, len(filtered_df))
        
        class EPayWorker(QThread):
            progress = Signal(str, str)
            finished = Signal()
            
            def __init__(self, panel, df_data, name, num_workers=3):
                super().__init__()
                self.panel = panel
                self.df_data = df_data
                self.name = name
                self.num_workers = num_workers
                
            def run(self):
                try:
                    epayment_downloader.run_epay_automation(self.panel, self.df_data, self.name, num_workers=self.num_workers)
                    
                    if self.isInterruptionRequested():
                        return
                        
                    # Run analysis on the downloaded files
                    self.progress.emit("⏳ E-Payment Analysis: Running analysis on downloaded files...", "#e8c84a")
                    try:
                        analysis_results = run_epay_analysis(self.df_data, self.name)
                        if hasattr(self.panel, "_on_epay_analysis_complete") and not self.isInterruptionRequested():
                            QTimer.singleShot(0, self.panel, lambda: self.panel._on_epay_analysis_complete(analysis_results))
                    except Exception as ae:
                        print(f"Error in E-Payment Analysis: {ae}")
                        self.progress.emit(f"❌ E-Payment Analysis: Failed: {str(ae).splitlines()[0]}", "#e05c5c")
                except Exception as e:
                    print(f"Epay automation error: {e}")
                self.finished.emit()
                
        num_workers = self._epay_worker_spin.value() if hasattr(self, '_epay_worker_spin') else 3
        self._epay_worker = EPayWorker(self, filtered_df, flag_name, num_workers=num_workers)
        
        def on_epay_progress(msg, color):
            progress_dialog.update_progress(msg, color)
            self._status_label.setText(msg)
            self._status_label.setStyleSheet(f"color: {color}; font-size: 12px;")
            
        def on_epay_finished():
            if progress_dialog.isVisible():
                progress_dialog.accept()
                
            self._set_export_buttons_state("normal")
            if self._epay_worker:
                self._epay_worker.wait()
                self._epay_worker = None
            self._on_epay_progress_slot = None
            self._on_epay_finished_slot = None
            import gc
            gc.collect()
            
        self._on_epay_progress_slot = on_epay_progress
        self._on_epay_finished_slot = on_epay_finished
        
        self._epay_worker.progress.connect(on_epay_progress)
        self._epay_worker.finished.connect(on_epay_finished)
        
        def on_dialog_cancelled():
            if self._epay_worker and self._epay_worker.isRunning():
                self._epay_worker.requestInterruption()
                self._epay_worker.wait()
            self._status_label.setText("❌ E-Payment Status: Download cancelled by user.")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            self._set_export_buttons_state("normal")
            
        progress_dialog.rejected.connect(on_dialog_cancelled)
        
        self._epay_worker.start()
        progress_dialog.exec()

    def _on_epay_analysis_complete(self, results):
        self._epay_analysis_results = results
        self._set_export_buttons_state("normal")
        if results and "summary" in results:
            summary = results["summary"]
            msg = f"✅ E-Payment Analysis complete: {summary['verified_groups']} Red Flag groups found."
            self._status_label.setText(msg)
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")

    def _open_epay_analysis_view(self):
        if not self._result or "flagged_df" not in self._result:
            QMessageBox.warning(self, "No Data", "No flagged records are available for E-Payment Analysis.")
            return
            
        df = self._result["flagged_df"]
        if df.empty:
            QMessageBox.warning(self, "No Data", "No flagged records are available for E-Payment Analysis.")
            return
        
        self._status_label.setText("⏳ E-Payment Analysis: Running analysis on downloaded files...")
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")
        self.repaint()
        
        try:
            flag_name = f"flag_{self.FLAG_NUM}"
            analysis_results = run_epay_analysis(df, flag_name)
            self._epay_analysis_results = analysis_results
            
            summary = analysis_results["summary"]
            msg = f"✅ E-Payment Analysis complete: {summary['verified_groups']} Red Flag groups found."
            self._status_label.setText(msg)
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
        except Exception as ae:
            print(f"Error in E-Payment Analysis: {ae}")
            self._status_label.setText(f"❌ E-Payment Analysis: Failed: {str(ae).splitlines()[0]}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            QMessageBox.critical(self, "Analysis Error", f"Failed to run E-Payment status analysis:\n{ae}")
            return
        
        # Explicitly destroy any previous dialog instance before creating a new one
        # to prevent PySide6 from holding a dangling C++ reference to the old widget.
        if hasattr(self, "_epay_dialog") and self._epay_dialog is not None:
            try:
                self._epay_dialog.close()
            except Exception:
                pass
            self._epay_dialog = None
        
        # Store as an attribute on self to keep the Python object alive across calls
        # (prevents GC from destroying the widget while Qt still references it).
        self._epay_dialog = EPayAnalysisWindow(self, self._epay_analysis_results)
        self._epay_dialog.exec()
        # After exec() returns (dialog closed), clear the reference so memory is freed.
        self._epay_dialog = None

    def _initiate_voucher_download(self):
        import datetime
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for Voucher Download.")
            return

        cols = list(df.columns)
        vch_col = next((c for c in cols if c.lower() in ("voucher no", "voucher_no", "vch_no", "voucher no.", "vou no")), None)
        if not vch_col:
            vch_col = next((c for c in cols if "voucher" in c.lower()), None)
            
        if not vch_col:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Column Error", "Could not find a Voucher Number column in the data.")
            return

        amt_col = next((c for c in cols if c.lower() in ("amount", "amount paid", "amt", "amount_paid", "vch_amt", "voucher_amount")), None)
        if not amt_col:
            amt_col = next((c for c in cols if "amount" in c.lower() or "amt" in c.lower()), None)

        sr_col = next((c for c in cols if c.lower() in ("srno", "sr_no", "s.no.", "sno", "serial", "s.no")), None)

        download_records = []
        for index, row in df.iterrows():
            val = str(row.get(vch_col, "")).strip()
            if not val:
                continue
                
            sr_no = str(row.get(sr_col, index + 1)).strip() if sr_col else str(index + 1)
            amount_val = str(row.get(amt_col, "0")).strip() if amt_col else "0"
            
            parts = val.split('/')
            if len(parts) >= 4:
                treasury = parts[0]
                major_head = parts[1]
                date_part = parts[2]
                voucher_no = parts[3]
                
                if len(date_part) >= 6:
                    month = date_part[:2]
                    fin_year_str = date_part[2:]
                    try:
                        start_year = int(fin_year_str[:4])
                        if month in ("01", "02", "03", "1", "2", "3"):
                            year = str(start_year + 1)
                        else:
                            year = str(start_year)
                            
                        import calendar
                        last_day = calendar.monthrange(int(year), int(month))[1]
                        from_date = f"01/01/{year}"
                        to_date = f"{last_day:02d}/{month}/{year}"
                        
                        download_records.append({
                            "Treasury Name": treasury,
                            "From Date": from_date,
                            "To Date": to_date,
                            "Major Head": major_head,
                            "Voucher Number": voucher_no,
                            "SrNo": sr_no,
                            "Month": month,
                            "Year": year,
                            "Amount Paid": amount_val
                        })
                    except Exception as e:
                        print(f"Date parsing error: {e}")
            else:
                tr_col = next((c for c in cols if "treasury" in c.lower() or "try" in c.lower()), None)
                mh_col = next((c for c in cols if "major head" in c.lower() or "mh" in c.lower() or "major_head" in c.lower()), None)
                mo_col = next((c for c in cols if "month" in c.lower()), None)
                yr_col = next((c for c in cols if "year" in c.lower() or "yr" in c.lower()), None)
                
                tr_val = str(row.get(tr_col, "")).strip() if tr_col else ""
                mh_val = str(row.get(mh_col, "")).strip() if mh_col else ""
                mo_val = str(row.get(mo_col, datetime.datetime.now().month)).strip() if mo_col else ""
                yr_val = str(row.get(yr_col, datetime.datetime.now().year)).strip() if yr_col else ""
                
                if val and tr_val and mh_val:
                    download_records.append({
                        "Treasury Name": tr_val,
                        "Major Head": mh_val,
                        "Voucher Number": val,
                        "SrNo": sr_no,
                        "Month": mo_val,
                        "Year": yr_val,
                        "Amount Paid": amount_val
                    })

        if not download_records:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Parse Error", "Could not parse voucher numbers. Expected combined format: 090/2055/072025-26/0008")
            return

        df_for_downloader = pd.DataFrame(download_records)

        import vou_downloader

        # ── Try to reuse the existing downloader window ───────────────────────
        existing = getattr(self, "_downloader_popup", None)
        window_usable = False
        if existing is not None:
            try:
                _ = existing.windowTitle()   # raises RuntimeError if C++ object gone
                window_usable = True
            except RuntimeError:
                self._downloader_popup = None
                existing = None

        if window_usable:
            # ── Downloader window is alive (visible or hidden) ────────────────

            # Block if currently downloading
            worker = getattr(existing, "worker_thread", None)
            active_workers = getattr(existing, "active_workers_count", 0)
            thread_busy = (worker is not None and worker.is_alive() and active_workers > 0)
            if thread_busy:
                QMessageBox.warning(
                    self, "Download In Progress",
                    "The Voucher Downloader is still actively downloading.\n\n"
                    "Please wait for the current batch to finish before starting a new one."
                )
                existing.showNormal()
                existing.raise_()
                existing.activateWindow()
                return

            # Inject new data
            existing.preloaded_df = df_for_downloader
            if hasattr(existing, "excel_label"):
                existing.excel_label.setText(f"Preloaded Data: {len(df_for_downloader)} records")
                existing.excel_label.setStyleSheet("color: #10b981;")

            # Restore window to screen
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()

            # Check if the browser is idle (logged in, waiting for next batch)
            idle_session = (
                worker is not None
                and worker.is_alive()
                and active_workers == 0
            )

            if idle_session:
                # Browser is still open and logged in — inject batch directly
                # This path is the key "no login needed" reuse
                existing.start_thread(run_failed=False)
                self._status_label.setText(
                    f"Sending {len(df_for_downloader)} voucher(s) to active browser session..."
                )
                self._status_label.setStyleSheet("color: #10b981; font-size: 12px;")
            else:
                # Browser was closed after previous batch — need a new login
                # but window/settings are preserved
                existing.start_thread(run_failed=False)
            return

        # ── Fresh open — no existing (or destroyed) window ────────────────────
        try:
            popup = vou_downloader.VoucherAutomationGUI(
                preloaded_df=df_for_downloader,
                mode="voucher",
                flag_name=f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else None
            )
            popup.destroyed.connect(lambda: setattr(self, "_downloader_popup", None))
            popup.show()
            popup.activateWindow()
            self._downloader_popup = popup
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Integration Error", f"Failed to launch downloader:\n{e}")





# ─────────────────────────────────────────────────────────────────────────────
# E-PAYMENT STATUS ANALYSIS WINDOW
# ─────────────────────────────────────────────────────────────────────────────
class EPayAnalysisWindow(QDialog):
    _EXPORT_COLOR   = "#1f538d"
    _EXPORT_HOVER   = "#14375e"

    def __init__(self, parent_panel, results):
        # Use parent_panel as Qt parent so dialog is properly attached to the main window
        # and does not appear as a blank top-level window.
        super().__init__(parent_panel)
        self.parent_panel = parent_panel
        self.setWindowTitle("E-Payment Status Analysis Dashboard")
        self.resize(1100, 650)
        
        # Apply dark mode style sheet
        if qss_style:
            self.setStyleSheet(qss_style.STYLE_SHEET)
        
        self.results = results
        self.df = results["verified_df"].copy()
        self.summary = results["summary"]
        self._filter_manager = None
        self.row_idx_map = []  # Initialize before _populate_tree is called
        
        if "_selected" not in self.df.columns:
            self.df["_selected"] = True
        
        self._build_ui()
        QTimer.singleShot(100, self._init_filter)

    def _init_filter(self):
        self._filter_manager = sheet_filter.SheetFilterManager(self._tree, self.df, self._populate_tree)
        self._populate_tree(self.df)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        # Header / Title label
        title_lbl = QLabel("🚨 E-Payment Verification Results (Flag 4)")
        title_font = QFont()
        title_font.setPointSize(14)
        title_font.setBold(True)
        title_lbl.setFont(title_font)
        title_lbl.setStyleSheet("color: #ff5252;" if self.summary["verified_groups"] > 0 else "color: #4fc3f7;")
        layout.addWidget(title_lbl)

        # Cards frame
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._make_card(cards_layout, "Total Duplicate Groups", f"{self.summary['total_groups']:,}", "#4fc3f7")
        verified_color = "#ff5252" if self.summary["verified_groups"] > 0 else "#2e7d32"
        self._make_card(cards_layout, "Verified Fraud Groups (Success >= 2)", f"{self.summary['verified_groups']:,}", verified_color)
        self._make_card(cards_layout, "Cleared Groups (Safe)", f"{self.summary['cleared_groups']:,}", "#81c784")
        
        amt_str = merge_logic.format_indian_currency(self.summary['verified_amount'])
        self._make_card(cards_layout, "Verified Fraud Amount", f"₹{amt_str}", verified_color)
        
        layout.addLayout(cards_layout)

        # Middle controls layout
        controls = QHBoxLayout()
        controls.setSpacing(10)

        self._replace_btn = QPushButton("Replace with Flag 4")
        self._replace_btn.setFixedWidth(160)
        self._replace_btn.setFixedHeight(32)
        self._replace_btn.setStyleSheet("""
            QPushButton {
                background-color: #e05c5c;
                color: white;
            }
            QPushButton:hover {
                background-color: #c62828;
            }
        """)
        self._replace_btn.clicked.connect(self._on_replace_click)
        controls.addWidget(self._replace_btn)

        self._replace_red_btn = QPushButton("Replace only Red flags with Flag 4")
        self._replace_red_btn.setFixedWidth(240)
        self._replace_red_btn.setFixedHeight(32)
        self._replace_red_btn.setStyleSheet("""
            QPushButton {
                background-color: #b71c1c;
                color: white;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #880e4f;
            }
        """)
        self._replace_red_btn.clicked.connect(self._on_replace_red_only_click)
        controls.addWidget(self._replace_red_btn)

        controls.addStretch()
        layout.addLayout(controls)

        # Table container
        table_outer = QFrame()
        table_outer.setObjectName("card")
        table_outer.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 10px;
            }
        """)
        tbl_layout = QVBoxLayout(table_outer)
        tbl_layout.setContentsMargins(6, 6, 6, 6)

        self._tree = QTableView()
        self._tree.setAlternatingRowColors(True)
        self._tree.horizontalHeader().setSectionsClickable(True)
        self._tree.horizontalHeader().setHighlightSections(True)
        self._tree.verticalHeader().setVisible(False)
        self._tree.verticalHeader().setDefaultSectionSize(28)
        tbl_layout.addWidget(self._tree)
        layout.addWidget(table_outer, stretch=1)

        # Bottom Close button
        bottom = QHBoxLayout()
        bottom.addStretch()
        
        close_btn = QPushButton("Close Dashboard")
        close_btn.setFixedWidth(150)
        close_btn.setFixedHeight(36)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d3139;
                color: white;
            }
            QPushButton:hover {
                background-color: #3e4451;
            }
        """)
        close_btn.clicked.connect(self.reject)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

    def _make_card(self, parent_layout, label: str, value: str, color: str):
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
        lbl_val.setStyleSheet(f"color: {color}; font-size: 16px; font-weight: bold;")
        lbl_val.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(lbl_val)

        parent_layout.addWidget(card)

    def _toggle_all_selection(self, checked):
        if df := self.df:
            if df.empty or not self.row_idx_map:
                return
            if "_selected" in df.columns:
                for orig_idx in self.row_idx_map:
                    if orig_idx is not None and not isinstance(orig_idx, dict):
                        df.at[orig_idx, "_selected"] = checked
            model = self._tree.model()
            if model:
                model.layoutChanged.emit()
            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

    def _populate_tree(self, df: pd.DataFrame):
        if df.empty:
            model = Flag4PandasTableModel(pd.DataFrame(), [["No payment records found."]], ["Result"], [600], [])
            self._tree.setModel(model)
            self.row_idx_map = []
            return

        cols = [c for c in df.columns if not c.startswith("_") and c != "Color Tag"]
        headers = [col.replace("_", " ") for col in cols]

        _WIDTHS = {
            "SrNo"           : 55,
            "Party_Code"     : 90,
            "Party_Name"     : 200,
            "Account_Number" : 150,
            "Amount_Paid"    : 120,
            "IFSC_Code"      : 110,
            "Payment_Mode"   : 100,
            "Date_Of_Payment": 130,
            "Voucher_Number" : 180,
            "E-Pay Status"   : 180,
        }

        widths = [_WIDTHS.get(col, 130) for col in cols]

        # Put Checkbox column header "Select" as column 0
        headers.insert(0, "")
        widths.insert(0, 45)

        col_map    = _resolve_columns(cols) or {}
        acc_col    = col_map.get("account", "")
        amount_col = col_map.get("amount", "")
        amt_col_idx = cols.index(amount_col) + 1 if amount_col in cols else None

        prev_key  = None    
        row_data = []
        self.row_idx_map = []

        for idx, row in df.iterrows():
            curr_key = (
                str(row.get(acc_col,    "")).strip(),
                str(row.get(amount_col, "")).strip(),
            )

            if curr_key != prev_key:
                if prev_key is not None:
                    row_data.append([""] * (len(cols) + 1))
                    self.row_idx_map.append(None)
                prev_key = curr_key

            values = [""]
            for col in cols:
                val = row[col]
                if col == amount_col:
                    try:
                        values.append(f"₹{merge_logic.format_indian_currency(val)}")
                    except Exception:
                        values.append(val)
                else:
                    values.append(val)

            row_data.append(values)
            self.row_idx_map.append(idx)

        model = Flag4PandasTableModel(
            df, row_data, headers, widths, self.row_idx_map, 
            amount_col_idx=amt_col_idx, 
            on_check_changed=self._update_header_checkbox_state_safely
        )
        self.row_idx_map = model.row_idx_map
        self._tree.setModel(model)
        export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
        export_helper.auto_fit_columns(self._tree)

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _update_header_checkbox_state_safely(self):
        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()



    def _on_replace_click(self):
        ans = QMessageBox.question(
            self,
            "Confirm Replace",
            "Are you sure you want to replace the main Flag 4 data with E-Payment status analysis data?\n\nThis will show the E-Pay Status column and color-coded rows in the main dashboard.",
            QMessageBox.Yes | QMessageBox.No
        )
        if ans != QMessageBox.Yes:
            return
            
        parent = self.parent_panel
        if parent and hasattr(parent, "_result") and parent._result:
            parent._result["flagged_df"] = self.df.copy()
            if hasattr(parent, "_filter_manager") and parent._filter_manager:
                parent._filter_manager.update_data(self.df)
            parent._populate_tree(self.df)
            if hasattr(parent, "_status_label") and parent._status_label:
                parent._status_label.setText(f"✅ Flag 4 updated with E-Payment Status ({len(self.df)} rows)")
                parent._status_label.setStyleSheet("color: #ff5252; font-size: 12px;" if self.summary["verified_groups"] > 0 else "color: lightgreen; font-size: 12px;")
            QMessageBox.information(self, "Success", "Flag 4 dashboard has been updated successfully with E-Payment Status data.")
            self.accept()

    def _on_replace_red_only_click(self):
        ans = QMessageBox.question(
            self,
            "Confirm Replace",
            "Are you sure you want to replace the main Flag 4 data, leaving only Red flags (Potential Fraud) and No Records (Pending)?\n\nThis will remove all Cleared records from the view.",
            QMessageBox.Yes | QMessageBox.No
        )
        if ans != QMessageBox.Yes:
            return
            
        # Filter to keep only Red and Pending/No Records
        filtered_df = self.df[self.df["Color Tag"].isin(["verified_red", "pending", "no_record"])].copy()
        
        parent = self.parent_panel
        if parent and hasattr(parent, "_result") and parent._result:
            parent._result["flagged_df"] = filtered_df
            if hasattr(parent, "_filter_manager") and parent._filter_manager:
                parent._filter_manager.update_data(filtered_df)
            parent._populate_tree(filtered_df)
            if hasattr(parent, "_status_label") and parent._status_label:
                parent._status_label.setText(f"✅ Flag 4 updated (Only Red & No Records | {len(filtered_df)} rows)")
                parent._status_label.setStyleSheet("color: #ff5252; font-size: 12px;" if self.summary["verified_groups"] > 0 else "color: lightgreen; font-size: 12px;")
            QMessageBox.information(self, "Success", "Flag 4 dashboard has been updated. Cleared records have been removed.")
            self.accept()


def run_epay_analysis(df, flag_name):
    """
    Scans the downloaded E-Payment status reports, extracts UTR status information,
    and runs the Flag 4 verification logic (success count >= 2).
    Includes skipped files from success_summary.txt and correctly associates 
    multiple records in a group when contained in a single file.
    Only returns/displays rows that have actually been downloaded/analyzed.
    """
    from datetime import datetime
    
    # Resolve columns dynamically
    columns = list(df.columns)
    norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}
    
    acc_col = next((norm_map[cand] for cand in ["accountnumber", "accountno", "accno", "accnumber"] if cand in norm_map), None)
    amt_col = next((norm_map[cand] for cand in ["amountpaid", "amount", "amtpaid"] if cand in norm_map), None)
    utr_col = next((norm_map[cand] for cand in ["utrnumber", "utrno", "utr"] if cand in norm_map), None)
    date_col = next((norm_map[cand] for cand in ["dateofpayment", "paymentdate", "date", "paydate"] if cand in norm_map), None)
    ifsc_col = next((norm_map[cand] for cand in ["ifsccode", "ifsc"] if cand in norm_map), None)
    sr_col = next((norm_map[cand] for cand in ["srno", "sr_no", "sno", "s_no", "serial", "serialno", "serialnumber"] if cand in norm_map), None)
    
    if not acc_col:
        acc_col = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
    if not amt_col:
        amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
    if not utr_col:
        utr_col = next((c for c in columns if "utr" in c.lower()), None)
    if not date_col:
        date_col = next((c for c in columns if "date" in c.lower()), None)
    if not ifsc_col:
        ifsc_col = next((c for c in columns if "ifsc" in c.lower()), None)
    if not sr_col:
        sr_col = next((c for c in columns if "sr" in c.lower() or "serial" in c.lower()), None)
        
    if not acc_col or not amt_col or not utr_col or not date_col or not ifsc_col:
        raise ValueError(f"Could not resolve required columns. Found: {columns}")
        
    # Date parsing helper
    def parse_date(val):
        if pd.isna(val) or val is None:
            return None, None
        if isinstance(val, (pd.Timestamp, datetime)):
            return str(val.year), f"{val.month:02d}"
        val_str = str(val).strip()
        
        # Remove time suffix if present
        if " " in val_str:
            val_str = val_str.split(" ")[0]
            
        val_str = val_str.replace("-", "/").replace(".", "/")
        parts = val_str.split("/")
        
        month_map = {
            "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
            "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
            "january": "01", "february": "02", "march": "03", "april": "04",
            "june": "06", "july": "07", "august": "08", "september": "09", "october": "10",
            "november": "11", "december": "12"
        }
        
        if len(parts) == 3:
            p0, p1, p2 = parts[0], parts[1], parts[2]
            
            def normalize_year(y_str):
                try:
                    y_int = int(y_str)
                    if y_int < 100:
                        return str(2000 + y_int)
                    return str(y_int)
                except ValueError:
                    return None
            
            def normalize_month(m_str):
                try:
                    return f"{int(m_str):02d}"
                except ValueError:
                    clean_m = m_str.lower()
                    if clean_m in month_map:
                        return month_map[clean_m]
                    return None

            # Case 1: dd/mm/yyyy or dd/mmm/yyyy
            y = normalize_year(p2)
            m = normalize_month(p1)
            if y and m:
                return y, m
                
            # Case 2: yyyy/mm/dd or yyyy/mmm/dd
            y = normalize_year(p0)
            m = normalize_month(p1)
            if y and m:
                return y, m
                
        return None, None

    def normalize_utr(val):
        val = str(val).strip()
        if val.endswith('.0'):
            val = val[:-2]
        if val.isdigit():
            val = val.lstrip('0')
        return val

    account_success_counts = {}
    processed_success_utrs = set()

    # Resolve output directory using configured storage_root/downloader_folder first
    base_download_dir = None
    try:
        from services.common import resolve_user_treasury_dir, resolve_storage_root, load_runtime_settings
        g_data = load_runtime_settings()
        base_download_dir = g_data.get("downloader_folder") or resolve_user_treasury_dir(g_data, create=False)
        if not base_download_dir:
            base_download_dir = resolve_storage_root(g_data)
    except Exception:
        base_download_dir = None

    if not base_download_dir:
        try:
            from desktop_helper import get_real_desktop
            desktop_dir = get_real_desktop()
        except Exception:
            desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
        base_download_dir = os.path.join(desktop_dir, "TI Studio")

    summary_path = os.path.join(base_download_dir, flag_name, "success_summary.txt")
    
    # Map of (year, month, raw_ifsc, raw_acc, clean_amt) -> list of file paths
    key_to_files = {}
    
    # 1. Load success_summary.txt entries (includes skipped files)
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as sf:
                lines = sf.readlines()
                start_idx = 1 if lines and lines[0].startswith("Year") else 0
                for line in lines[start_idx:]:
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 6:
                        s_year = parts[0]
                        s_month = parts[1]
                        s_ifsc = parts[2]
                        s_acc = parts[3]
                        s_amt = parts[4]
                        s_path = parts[5]
                        if s_path and os.path.exists(s_path):
                            s_key = (s_year, s_month, s_ifsc, s_acc, s_amt)
                            if s_key not in key_to_files:
                                key_to_files[s_key] = []
                            if s_path not in key_to_files[s_key]:
                                key_to_files[s_key].append(s_path)
        except Exception as e:
            print(f"Error reading success summary: {e}")

    # 2. Load SQLite metadata entries from active database (never stale EXE_DIR DB)
    import sqlite3
    db_path = None
    try:
        import merge_logic
        db_path = getattr(merge_logic, "DB_NAME", None)
    except Exception:
        db_path = None
    if not db_path:
        import sys as _sys
        base_fallback = os.path.dirname(os.path.abspath(_sys.executable)) if getattr(_sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        db_path = os.path.join(base_fallback, "payments.db")
    try:
        conn = sqlite3.connect(db_path, timeout=30.0)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='epay_downloads_metadata'")
        if cursor.fetchone():
            cursor.execute("SELECT SrNo, FilePath FROM epay_downloads_metadata")
            for db_sr, fpath in cursor.fetchall():
                if fpath and os.path.exists(fpath):
                    matching_rows = df[df[sr_col].astype(str).str.strip() == str(db_sr).strip()] if sr_col else pd.DataFrame()
                    for _, row in matching_rows.iterrows():
                        raw_date = row[date_col]
                        year, month = parse_date(raw_date)
                        raw_ifsc = str(row[ifsc_col]).strip()
                        raw_acc = str(row[acc_col]).strip()
                        raw_amt = row[amt_col]
                        try:
                            clean_amt = str(raw_amt).replace("₹", "").replace(",", "").strip()
                            if clean_amt.endswith(".0"):
                                clean_amt = clean_amt[:-2]
                        except Exception:
                            clean_amt = str(raw_amt).strip()
                        
                        if year and month:
                           s_key = (year, month, raw_ifsc, raw_acc, clean_amt)
                           if s_key not in key_to_files:
                               key_to_files[s_key] = []
                           if fpath not in key_to_files[s_key]:
                               key_to_files[s_key].append(fpath)
        conn.close()
    except Exception as e:
        print(f"Error reading SQLite in analysis: {e}")

    # Filter df to keep only rows with successfully resolved status files (skipped or current)
    rows_to_keep = []
    for idx, row in df.iterrows():
        raw_date = row[date_col]
        year, month = parse_date(raw_date)
        raw_ifsc = str(row[ifsc_col]).strip()
        raw_acc = str(row[acc_col]).strip()
        raw_amt = row[amt_col]
        try:
            clean_amt = str(raw_amt).replace("₹", "").replace(",", "").strip()
            if clean_amt.endswith(".0"):
                clean_amt = clean_amt[:-2]
        except Exception:
            clean_amt = str(raw_amt).strip()
            
        if year and month:
            s_key = (year, month, raw_ifsc, raw_acc, clean_amt)
            if s_key in key_to_files:
                rows_to_keep.append(idx)
                
    df_filtered = df.loc[rows_to_keep].copy()

    # 3. Read all unique downloaded files and populate utr_status_map
    utr_status_map = {}
    all_files = set()
    for files_list in key_to_files.values():
        for f in files_list:
            all_files.add(f)
            
    for fpath in all_files:
        try:
            acc_num = os.path.basename(fpath).split('_')[0].strip()
            if acc_num not in account_success_counts:
                account_success_counts[acc_num] = {}

            excel_df = pd.read_excel(fpath)
            excel_cols = [str(c).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for c in excel_df.columns]
            utr_idx = next((i for i, c in enumerate(excel_cols) if "utr" in c), None)
            status_idx = next((i for i, c in enumerate(excel_cols) if "status" in c), None)
            amt_idx = next((i for i, c in enumerate(excel_cols) if "amount" in c or "amt" in c), None)
            
            if utr_idx is None or status_idx is None or amt_idx is None:
                header_row_idx = None
                for r_idx in range(min(10, len(excel_df))):
                    row_vals = [str(val).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for val in excel_df.iloc[r_idx]]
                    temp_utr_idx = next((i for i, c in enumerate(row_vals) if "utr" in c), None)
                    temp_status_idx = next((i for i, c in enumerate(row_vals) if "status" in c), None)
                    temp_amt_idx = next((i for i, c in enumerate(row_vals) if "amount" in c or "amt" in c), None)
                    if temp_utr_idx is not None and temp_status_idx is not None and temp_amt_idx is not None:
                        header_row_idx = r_idx
                        break
                
                if header_row_idx is not None:
                    headers = list(excel_df.iloc[header_row_idx])
                    excel_df = excel_df.iloc[header_row_idx + 1:].copy()
                    excel_df.columns = headers
                    excel_cols = [str(c).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for c in excel_df.columns]
                    utr_idx = next((i for i, c in enumerate(excel_cols) if "utr" in c), None)
                    status_idx = next((i for i, c in enumerate(excel_cols) if "status" in c), None)
                    amt_idx = next((i for i, c in enumerate(excel_cols) if "amount" in c or "amt" in c), None)
            
            if utr_idx is not None and status_idx is not None:
                utr_header = excel_df.columns[utr_idx]
                status_header = excel_df.columns[status_idx]
                amt_header = excel_df.columns[amt_idx] if amt_idx is not None else None
                
                for idx_row, row in excel_df.iterrows():
                    utr_val = str(row[utr_header]).strip()
                    status_val = str(row[status_header]).strip().lower()
                    norm_utr = normalize_utr(utr_val) if (utr_val and utr_val != "nan") else None
                    
                    if norm_utr:
                        utr_status_map[norm_utr] = status_val
                        
                    if "success" in status_val:
                        if amt_header is not None:
                            amt_val = str(row[amt_header]).replace("₹", "").replace(",", "").strip()
                            if amt_val.endswith(".0"):
                                amt_val = amt_val[:-2]
                        else:
                            amt_val = ""
                            
                        if amt_val:
                            if norm_utr:
                                success_key = (acc_num, norm_utr)
                            else:
                                success_key = (acc_num, amt_val, fpath, idx_row)
                                
                            if success_key not in processed_success_utrs:
                                processed_success_utrs.add(success_key)
                                if amt_val not in account_success_counts[acc_num]:
                                    account_success_counts[acc_num][amt_val] = 0
                                account_success_counts[acc_num][amt_val] += 1
        except Exception as e:
            print(f"Error reading Excel {fpath}: {e}")

    # 4. Process filtered rows
    result_df = df_filtered.copy()
    result_df["E-Pay Status"] = "⏳ Pending/No Data"
    result_df["Color Tag"] = "pending"
    
    result_df["_acc_clean"] = result_df[acc_col].astype(str).str.strip()
    def clean_amount(val):
        try:
            c_amt = str(val).replace("₹", "").replace(",", "").strip()
            if c_amt.endswith(".0"):
                c_amt = c_amt[:-2]
            return c_amt
        except Exception:
            return str(val).strip()
    result_df["_amt_clean"] = result_df[amt_col].apply(clean_amount)
    
    # Group by Account Number and Amount Paid
    grouped = result_df.groupby(["_acc_clean", "_amt_clean"])
    
    total_groups = len(grouped)
    verified_groups = 0
    cleared_groups = 0
    verified_amount = 0.0
    
    for (acc, amt), group in grouped:
        group_utrs = []
        success_count = 0
        failed_count = 0
        has_file = False
        
        for idx, row in group.iterrows():
            # Check if this row's key has a downloaded file
            raw_date = row[date_col]
            year, month = parse_date(raw_date)
            raw_ifsc = str(row[ifsc_col]).strip()
            row_key = (year, month, raw_ifsc, acc, amt)
            
            if row_key in key_to_files:
                has_file = True
                
            utr = str(row[utr_col]).strip()
            status = utr_status_map.get(normalize_utr(utr), "not found").lower()
            group_utrs.append((idx, utr, status))
            if "success" in status:
                success_count += 1
            elif "fail" in status:
                failed_count += 1
                
        # If the group has NO files downloaded, it remains pending (should not happen due to filtering, but kept as fallback)
        if not has_file:
            for idx, utr, status in group_utrs:
                result_df.at[idx, "E-Pay Status"] = "⏳ Pending/No Data"
                result_df.at[idx, "Color Tag"] = "pending"
            continue

        # If it has at least one downloaded file, run the flag logic (success_count >= 2)
        # Or if the downloaded status history for this account shows >= 2 successful payments of this amount!
        hist_success_count = account_success_counts.get(acc, {}).get(amt, 0)
        is_verified_fraud = (success_count >= 2) or (hist_success_count >= 2)
        
        if is_verified_fraud and success_count < 2:
            # Update individual row status representation for the table/group to show history match
            new_group_utrs = []
            for idx_g, utr_g, status_g in group_utrs:
                if "success" not in status_g:
                    new_group_utrs.append((idx_g, utr_g, "success (history match)"))
                else:
                    new_group_utrs.append((idx_g, utr_g, status_g))
            group_utrs = new_group_utrs
            success_count = max(success_count, hist_success_count)
            
        if is_verified_fraud:
            verified_groups += 1
            try:
                grp_sum = pd.to_numeric(group[amt_col].astype(str).str.replace("₹", "").str.replace(",", ""), errors="coerce").fillna(0).sum()
                verified_amount += grp_sum
            except Exception:
                pass
        else:
            cleared_groups += 1
            
        for idx, utr, status in group_utrs:
            if is_verified_fraud:
                result_df.at[idx, "E-Pay Status"] = "Potential Fraud"
                result_df.at[idx, "Color Tag"] = "verified_red"
            else:
                if success_count > 0 or failed_count > 0:
                    result_df.at[idx, "E-Pay Status"] = "Cleared"
                    result_df.at[idx, "Color Tag"] = "cleared_safe"
                else:
                    result_df.at[idx, "E-Pay Status"] = "no record available"
                    result_df.at[idx, "Color Tag"] = "no_record"
                    
    result_df = result_df.drop(columns=["_acc_clean", "_amt_clean"])
    
    return {
        "verified_df": result_df,
        "summary": {
            "total_groups": total_groups,
            "verified_groups": verified_groups,
            "cleared_groups": cleared_groups,
            "verified_amount": verified_amount
        }
    }

