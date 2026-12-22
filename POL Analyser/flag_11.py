# -*- coding: utf-8 -*-
import os
import re
import datetime
import merge_logic
import sqlite3
import pandas as pd
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QProgressBar, QTableView, QFrame, QMessageBox)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from flag_bill_type_base import PandasTableModel, AnalysisWorker
import export_helper
import sheet_filter


# ─────────────────────────────────────────────────────────────────────────────
# COLUMN RESOLVER
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_columns(df_columns: list) -> dict | None:
    norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}
    targets = {
        "account"  : ["account_number", "accountnumber", "account_no", "acc_no", "acc_number"],
        "name"     : ["party_name", "partyname", "beneficiary_name", "name"],
        "amount"   : ["amount_paid", "amountpaid", "amount", "amt_paid"],
        "bill_type": ["bill_type", "billtype", "bill_category"],
        "date"     : ["date_of_payment", "dateofpayment", "payment_date", "voucher_date", "voucherdate", "date"],
        "voucher"  : ["voucher_number", "vouchernumber", "voucher_no", "voucherno"],
        "major_head": ["major_head", "majorhead", "mh", "major_head_code"]
    }
    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm:
                resolved[key] = norm[candidate]
                break
        if key not in resolved and key not in ("voucher", "major_head"):
            return None
    return resolved


# ─────────────────────────────────────────────────────────────────────────────
# COMMON SYNTHESIS FUNCTION FOR MULTI-ROW GROUP SUMMARY & DETAIL (CHECK 11)
# ─────────────────────────────────────────────────────────────────────────────
def _extract_month_year(date_val):
    if pd.isna(date_val) or date_val is None:
        return ""
    d_str = str(date_val).strip()
    if not d_str or d_str.lower() in ("nan", "nat", "none", "null"):
        return ""
    # Strip optional time component
    d_clean = re.split(r'[\sT]', d_str)[0].strip()
    m_iso = re.match(r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', d_clean)
    if m_iso:
        return f"{m_iso.group(1)}-{int(m_iso.group(2)):02d}"
    m_dmy = re.match(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})', d_clean)
    if m_dmy:
        return f"{m_dmy.group(3)}-{int(m_dmy.group(2)):02d}"
    try:
        dt = pd.to_datetime(d_str, dayfirst=True, errors="coerce")
        if pd.notna(dt):
            return f"{dt.year:04d}-{dt.month:02d}"
    except Exception:
        pass
    return ""


def _build_flag11_summary_and_detail(df_pay_flagged, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH=None, COL_BILL_TYPE=None, min_pay_bills=2):
    if df_pay_flagged is None or df_pay_flagged.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    df_work = df_pay_flagged.copy()
    if "_acc_norm" not in df_work.columns:
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    if "_amt_num" not in df_work.columns:
        df_work["_amt_num"] = pd.to_numeric(df_work[COL_AMOUNT], errors="coerce").fillna(0)
    
    if "_month_year" not in df_work.columns and COL_DATE and COL_DATE in df_work.columns:
        df_work["_month_year"] = df_work[COL_DATE].apply(_extract_month_year)
    elif "_month_year" not in df_work.columns:
        df_work["_month_year"] = ""

    df_work = df_work[df_work["_month_year"] != ""]
    df_work["_acc_clean"] = df_work["_acc_norm"]
    df_work["_key"] = df_work["_acc_norm"].astype(str) + "||" + df_work["_month_year"].astype(str)

    # Vectorized aggregation across accounts and double-payment months (sub-second execution!)
    m_agg = df_work.groupby(["_acc_norm", "_month_year"]).agg(
        Month_Tx_Count=("_amt_num", "count"),
        Month_Total_Amount=("_amt_num", "sum"),
        _best_idx=("_amt_num", "idxmax")
    ).reset_index()

    m_double = m_agg[m_agg["Month_Tx_Count"] >= min_pay_bills].copy()
    if m_double.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    # Extract exemplar rows (highest payment in that month) in a single vectorized index lookup
    summary_df = df_work.loc[m_double["_best_idx"]].copy().reset_index(drop=True)
    m_double = m_double.reset_index(drop=True)

    # Compute account totals and count of double-payment months
    acc_totals = df_work.groupby("_acc_norm")["_amt_num"].sum().to_dict()
    acc_double_cnts = m_double.groupby("_acc_norm").size().to_dict()

    summary_df["Account Number"] = summary_df[COL_ACC]
    if COL_NAME in summary_df.columns:
        summary_df["Party Name"] = summary_df[COL_NAME]
    summary_df["Month_Year"] = m_double["_month_year"]
    summary_df["Month_Tx_Count"] = m_double["Month_Tx_Count"]
    summary_df["Month_Total_Amount"] = m_double["Month_Total_Amount"].round(2)
    summary_df["Double_Month_Count"] = summary_df["_acc_norm"].map(acc_double_cnts)
    summary_df["Total_Account_Disbursed"] = summary_df["_acc_norm"].map(acc_totals).round(2)
    summary_df["Month_Share_Pct"] = (summary_df["Month_Total_Amount"] / summary_df["Total_Account_Disbursed"] * 100.0).round(2).apply(lambda s: f"{s:.2f}%")
    summary_df["_key"] = summary_df["_acc_norm"] + "||" + summary_df["Month_Year"]

    # Sort summary: Across accounts by Double_Month_Count descending, Total_Account_Disbursed descending, Account Number.
    # Within account: Month_Tx_Count descending, Month_Total_Amount descending, Month_Year descending.
    summary_df = summary_df.sort_values(
        by=["Double_Month_Count", "Total_Account_Disbursed", "Account Number", "Month_Tx_Count", "Month_Total_Amount", "Month_Year"],
        ascending=[False, False, True, False, False, False]
    ).reset_index(drop=True)

    flagged_keys = set(summary_df["_key"].unique())

    primary_cols = [
        "Account Number", "Party Name", "Month_Year", "Month_Tx_Count", "Month_Share_Pct",
        "Amount_Paid", "Month_Total_Amount"
    ]
    if COL_VCH and COL_VCH in summary_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in summary_df.columns:
        primary_cols.append(COL_DATE)
    primary_cols.extend(["Double_Month_Count", "Total_Account_Disbursed"])

    all_cols = list(summary_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    for c in all_cols:
        if str(c).startswith("_") and c not in ordered_cols:
            ordered_cols.append(c)
    summary_df = summary_df[ordered_cols]

    detail_df = df_work[df_work["_key"].isin(flagged_keys)].copy()

    acc_order = {acc: i for i, acc in enumerate(summary_df["Account Number"].astype(str).str.strip().unique())}
    detail_df["_sort_rank"] = detail_df[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    if COL_DATE and COL_DATE in detail_df.columns:
        detail_df["_dt_sort"] = merge_logic.fast_vectorized_date_parse(detail_df[COL_DATE])
        detail_df = detail_df.sort_values(by=["_sort_rank", "_month_year", "_dt_sort"], ascending=[True, False, True]).drop(columns=["_sort_rank", "_dt_sort", "_amt_num"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = detail_df.sort_values(by=["_sort_rank", "_month_year"], ascending=[True, False]).drop(columns=["_sort_rank", "_amt_num"], errors="ignore").reset_index(drop=True)

    total_accounts = int(summary_df["Account Number"].nunique())
    total_payments = len(detail_df)
    total_amount = round(float(pd.to_numeric(detail_df[COL_AMOUNT], errors="coerce").fillna(0).sum()), 2)

    return summary_df, detail_df, total_accounts, total_payments, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION  (pure logic, no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name: str, table_name: str) -> dict:
    # ── Attempt 1: High-Speed DuckDB Execution directly on disk ──────────────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        con = None
        try:
            import sqlite3
            try:
                conn_clean = sqlite3.connect(db_name, timeout=15.0)
                for obj_name in ["flag_11_summary", "flag_11_detail"]:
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
            import settings_manager
            import exclusion_helper

            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_columns(table_cols)
            if cols and "account" in cols and "name" in cols and "amount" in cols and "bill_type" in cols and "date" in cols:
                COL_ACC = cols["account"]
                COL_NAME = cols["name"]
                COL_AMOUNT = cols["amount"]
                COL_BILL_TYPE = cols["bill_type"]
                COL_DATE = cols["date"]
                COL_VCH = cols.get("voucher")

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                min_pay_bills = settings_manager.get_setting("flag_11", "min_pay_bills")
                try:
                    min_pay_bills = int(min_pay_bills) if min_pay_bills is not None else 2
                except (ValueError, TypeError):
                    min_pay_bills = 2

                mh_col = cols.get("major_head")
                major_heads = settings_manager.get_setting("flag_11", "major_heads") or settings_manager.get_setting("flag_11", "major_head")
                clean_mhs = []
                if major_heads:
                    if isinstance(major_heads, str):
                        clean_mhs = [x.strip().upper() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]
                    elif isinstance(major_heads, (list, tuple, set)):
                        clean_mhs = [str(x).strip().upper() for x in major_heads if str(x).strip() and str(x).strip().upper() != "ALL"]

                mh_clause = exclusion_helper.duck_major_head_clause(major_heads, table_cols, mh_col=mh_col, vch_col=COL_VCH)
                mh_clause_t = exclusion_helper.duck_major_head_clause(major_heads, table_cols, mh_col=mh_col, vch_col=COL_VCH, alias="t")
                excl_filter_t = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME, alias="t")
                acc_expr = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                acc_expr_t = exclusion_helper.duck_clean_acc_expr(COL_ACC, alias="t")
                amt_expr = exclusion_helper.duck_clean_amount_expr(COL_AMOUNT)
                ym_expr = exclusion_helper.duck_ym_expr(COL_DATE)
                ym_expr_t = exclusion_helper.duck_ym_expr(COL_DATE, alias="t")

                vch_field = f'first(p."{COL_VCH}") AS "{COL_VCH}",' if COL_VCH and COL_VCH in table_cols else ""
                vch_out = f'm."{COL_VCH}",' if COL_VCH and COL_VCH in table_cols else ""

                summary_sql = f"""
                CREATE OR REPLACE TABLE sqldb.flag_11_summary AS
                WITH pay_base AS (
                    SELECT 
                        {acc_expr} AS _acc_norm,
                        {ym_expr} AS _month_year,
                        {amt_expr} AS _amt_num,
                        "{COL_ACC}" AS "Account Number",
                        "{COL_NAME}" AS "Party Name",
                        {f'"{COL_VCH}" AS "{COL_VCH}",' if COL_VCH and COL_VCH in table_cols else ''}
                        "{COL_DATE}" AS "Date_Of_Payment",
                        "DDO_Code" AS "DDO_Code"
                    FROM sqldb."{table_name}"
                    WHERE lower(trim(CAST("{COL_BILL_TYPE}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                      AND "{COL_ACC}" IS NOT NULL 
                      AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                      AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      {excl_filter}
                      {mh_clause}
                ),
                acc_totals AS (
                    SELECT _acc_norm, round(sum(coalesce(_amt_num, 0.0)), 2) AS total_disbursed
                    FROM pay_base
                    GROUP BY 1
                ),
                month_agg AS (
                    SELECT 
                        p._acc_norm,
                        p._month_year,
                        count(*) AS "Month_Tx_Count",
                        round(sum(coalesce(p._amt_num, 0.0)), 2) AS "Month_Total_Amount",
                        max(p._amt_num) AS "Amount_Paid",
                        first(p."Account Number") AS "Account Number",
                        first(p."Party Name") AS "Party Name",
                        {vch_field}
                        first(p."Date_Of_Payment") AS "Date_Of_Payment",
                        first(p."DDO_Code") AS "DDO_Code"
                    FROM pay_base p
                    WHERE p._month_year != ''
                    GROUP BY p._acc_norm, p._month_year
                    HAVING count(*) >= {min_pay_bills}
                ),
                acc_double_counts AS (
                    SELECT _acc_norm, count(*) AS "Double_Month_Count"
                    FROM month_agg
                    GROUP BY 1
                )
                SELECT 
                    m."Account Number",
                    m."Party Name",
                    m._month_year AS "Month_Year",
                    m."Month_Tx_Count",
                    round((m."Month_Total_Amount" / nullif(t.total_disbursed, 0.0)) * 100.0, 2) || '%' AS "Month_Share_Pct",
                    m."Amount_Paid",
                    m."Month_Total_Amount",
                    {vch_out}
                    m."Date_Of_Payment",
                    d."Double_Month_Count",
                    t.total_disbursed AS "Total_Account_Disbursed",
                    m."DDO_Code",
                    m._acc_norm,
                    m._acc_norm || '||' || m._month_year AS _key
                FROM month_agg m
                JOIN acc_totals t ON m._acc_norm = t._acc_norm
                JOIN acc_double_counts d ON m._acc_norm = d._acc_norm
                ORDER BY d."Double_Month_Count" DESC, t.total_disbursed DESC, m."Account Number" ASC, m."Month_Tx_Count" DESC;
                """
                con.execute(summary_sql)

                summary_df = con.execute("SELECT * FROM sqldb.flag_11_summary LIMIT 2500;").df()
                stats_row = con.execute('''
                    SELECT 
                        count(DISTINCT "Account Number"),
                        sum("Month_Tx_Count"),
                        round(sum("Month_Total_Amount"), 2),
                        count(*)
                    FROM sqldb.flag_11_summary;
                ''').fetchone()
                if stats_row and stats_row[3] > 0:
                    total_accounts = int(stats_row[0] or 0)
                    total_payments = int(stats_row[1] or 0)
                    total_amount = float(stats_row[2] or 0.0)
                    total_cases = int(stats_row[3])

                    # DuckDB creates physical detail table with ultra-fast SIMD vectorized hash join (<0.1s)
                    # Matches both account number AND the specific flagged month so each transaction appears exactly ONCE!
                    con.execute(f"""
                    CREATE OR REPLACE TABLE sqldb.flag_11_detail AS
                    SELECT 
                        row_number() OVER () AS rowid,
                        t.*,
                        s."Month_Year",
                        s."Month_Tx_Count",
                        s."Month_Total_Amount",
                        s."Double_Month_Count",
                        s."Total_Account_Disbursed"
                    FROM sqldb."{table_name}" t
                    INNER JOIN (SELECT DISTINCT _acc_norm, "Month_Year", "Month_Tx_Count", "Month_Total_Amount", "Double_Month_Count", "Total_Account_Disbursed" FROM sqldb.flag_11_summary) s
                       ON {acc_expr_t} = s."_acc_norm"
                      AND {ym_expr_t} = s."Month_Year"
                    WHERE lower(trim(CAST(t."{COL_BILL_TYPE}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                      {excl_filter_t}
                      {mh_clause_t}
                    ORDER BY s."Double_Month_Count" DESC, s."Total_Account_Disbursed" DESC, t."{COL_ACC}", s."Month_Year", t.rowid;
                    """)
                    con.close()
                    con = None

                    conn_sq = sqlite3.connect(db_name, timeout=30.0)
                    try:
                        conn_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_11_summary_acc" ON "flag_11_summary"("_acc_norm");')
                        conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_11_detail_acc" ON "flag_11_detail"("{COL_ACC}");')
                        conn_sq.commit()
                    except Exception:
                        pass
                    finally:
                        conn_sq.close()

                    return {
                        "flagged_df"     : summary_df,
                        "raw_flagged_df" : None,
                        "detail_df"      : None,
                        "has_detail"     : True,
                        "total_detail_rows": total_payments,
                        "acc_col"        : COL_ACC,
                        "total_accounts" : total_accounts,
                        "total_payments" : total_payments,
                        "total_amount"   : total_amount,
                        "total_cases"    : total_cases,
                        "error"          : None
                    }
                else:
                    con.close()
                    con = None
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "raw_flagged_df": empty, "detail_df": None,
                        "acc_col": COL_ACC, "total_accounts": 0, "total_payments": 0, "total_amount": 0.0, "error": None
                    }
        except Exception as e_duck:
            print(f"[flag_11] DuckDB attempt notice: {e_duck}")
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    # ── Attempt 2: Fallback via merge_logic cache ────────────────────────────
    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "raw_flagged_df" : pd.DataFrame(),
                "acc_col"        : None,
                "total_accounts" : 0,
                "total_payments" : 0,
                "total_amount"   : 0.0,
                "error"          : None
            }
            
        columns = list(df.columns)
        cols = _resolve_columns(columns)
        if cols is None:
            actual = ", ".join(columns)
            return {
                "flagged_df"     : pd.DataFrame(),
                "raw_flagged_df" : pd.DataFrame(),
                "acc_col"        : None,
                "total_accounts" : 0,
                "total_payments" : 0,
                "total_amount"   : 0.0,
                "error"          : f"Could not find required columns (Account Number, Party Name, Amount Paid, Bill Type, Date Of Payment).\nColumns found: {actual}"
            }
            
        COL_ACC       = cols["account"]
        COL_NAME      = cols["name"]
        COL_AMOUNT    = cols["amount"]
        COL_BILL_TYPE = cols["bill_type"]
        COL_DATE      = cols["date"]
    except Exception as e:
        return {
            "flagged_df"     : pd.DataFrame(),
            "raw_flagged_df" : pd.DataFrame(),
            "acc_col"        : None,
            "total_accounts" : 0,
            "total_payments" : 0,
            "total_amount"   : 0.0,
            "error"          : f"Error loading database from cache:\n{e}"
        }
        
    try:
        # Filter rows by bill type: "Pay Bill" and "वेतन बिल" (case-insensitive and stripped)
        df_pay = df[df[COL_BILL_TYPE].astype(str).str.strip().str.lower().isin(['pay bill', 'वेतन बिल'])].copy()
        if df_pay.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "raw_flagged_df" : pd.DataFrame(),
                "acc_col"        : COL_ACC,
                "total_accounts" : 0,
                "total_payments" : 0,
                "total_amount"   : 0.0,
                "error"          : None
            }
            
        df_pay["_acc_str"] = df_pay[COL_ACC].astype(str).str.strip()
        
        # Super-fast vectorized date parsing using string split
        date_strs = df_pay[COL_DATE].astype(str).str.strip()
        slash_mask = date_strs.str.contains('/', na=False)
        
        # Default empty month-years
        month_years = pd.Series("", index=df_pay.index)
        
        if slash_mask.any():
            parts = date_strs[slash_mask].str.split('/')
            year = parts.str[2].str.strip()
            month = parts.str[1].str.strip().str.zfill(2)
            month_years.loc[slash_mask] = year + "-" + month
            
        dash_mask = date_strs.str.contains('-', na=False) & ~slash_mask
        if dash_mask.any():
            parts = date_strs[dash_mask].str.split('-')
            first_part = parts.str[0].str.strip()
            is_year = first_part.str.len() == 4
            
            year_first = dash_mask & is_year
            if year_first.any():
                parts_yf = date_strs[year_first].str.split('-')
                month_years.loc[year_first] = parts_yf.str[0].str.strip() + "-" + parts_yf.str[1].str.strip().str.zfill(2)
                
            day_first = dash_mask & ~is_year
            if day_first.any():
                parts_df = date_strs[day_first].str.split('-')
                month_years.loc[day_first] = parts_df.str[2].str.strip() + "-" + parts_df.str[1].str.strip().str.zfill(2)
                
        df_pay["_month_year"] = month_years
        
        # Group by Account and Month to count payments
        monthly_counts = df_pay.groupby(["_acc_str", "_month_year"]).size().reset_index(name="payment_count")
        
        import settings_manager
        min_pay_bills = settings_manager.get_setting("flag_11", "min_pay_bills")

        # Find accounts that have multiple payments (>=min_pay_bills) in a single month
        double_pmts = monthly_counts[monthly_counts["payment_count"] >= min_pay_bills]
        
        # Count double payment months per account
        double_counts_per_acc = double_pmts.groupby("_acc_str").size()
        
        # Filter flagged accounts
        flagged_accs = double_counts_per_acc[double_counts_per_acc >= 1].index.tolist()
        
        if not flagged_accs:
            return {
                "flagged_df"     : pd.DataFrame(),
                "raw_flagged_df" : pd.DataFrame(),
                "acc_col"        : COL_ACC,
                "total_accounts" : 0,
                "total_payments" : 0,
                "total_amount"   : 0.0,
                "error"          : None
            }
            
        df_pay_flagged = df_pay[df_pay["_acc_str"].isin(flagged_accs)].copy()
        COL_VCH = cols.get("voucher")
        summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag11_summary_and_detail(
            df_pay_flagged, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH, COL_BILL_TYPE, min_pay_bills
        )
        
        return {
            "flagged_df"     : summary_df,
            "raw_flagged_df" : detail_df,
            "detail_df"      : detail_df,
            "acc_col"        : COL_ACC,
            "total_accounts" : total_accounts,
            "total_payments" : total_payments,
            "total_amount"   : total_amount,
            "error"          : None
        }
    except Exception as e:
        return {
            "flagged_df"     : pd.DataFrame(),
            "raw_flagged_df" : pd.DataFrame(),
            "acc_col"        : None,
            "total_accounts" : 0,
            "total_payments" : 0,
            "total_amount"   : 0.0,
            "error"          : f"Error during double payments analysis: {e}"
        }


# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────
class Flag11UI(QWidget):
    FLAG_NUM = 11
    FLAG_TITLE = "Pay Bills (Multiple Payments)"
    SUBTITLE = "Multiple payments in a single month for account number with bill type 'Pay Bill' and 'वेतन बिल'"
    ACCENT = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME = "Flag15_Pay_Bills_Multiple_Payments"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self._db = db_name
        self._table = table_name
        self._result = None
        self._filter_manager = None
        self._current_view = "summary"  # "summary" or "raw"
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        QTimer.singleShot(100, self._run_analysis)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Action & Cards row combined
        hdr = QHBoxLayout()
        hdr.setSpacing(15)

        # Cards layout
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._card_accounts = self._make_card(cards_layout, "Unique Accounts", "—")
        self._card_payments = self._make_card(cards_layout, "Total Payments Count", "—")
        self._card_amount   = self._make_card(cards_layout, "Total Amount Paid (₹)", "—")

        hdr.addLayout(cards_layout, stretch=1)

        # Buttons on the right
        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)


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
        layout.addWidget(self._status_label)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {self.ACCENT}; }}")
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
        layout.addWidget(self.tbl_frame, stretch=1)

        self._bottom_widget = QWidget()
        bottom_layout = QHBoxLayout(self._bottom_widget)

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

        lbl = QLabel(label)
        lbl.setStyleSheet("color: #9ea3ad; font-size: 10px; font-weight: bold;")
        card_layout.addWidget(lbl)

        val = QLabel(value)
        val.setStyleSheet("color: #f0f0f0; font-size: 16px; font-weight: bold;")
        card_layout.addWidget(val)

        parent_layout.addWidget(card)
        return val

    def _set_export_buttons_state(self, enabled):
        self._export_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        if hasattr(self, "_voucher_download_btn"):
            self._voucher_download_btn.setEnabled(enabled)

    def _toggle_view(self):
        from PySide6.QtCore import QTimer
        if not self._result or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            self._summary_scroll_pos = self._tree.verticalScrollBar().value()
            self._current_view = "raw"
            self._view_toggle_btn.setText("🡠 Back")
            self._bottom_widget.show()

            self._progress.show()
            self._progress.setRange(0, 0)
            QTimer.singleShot(50, self._load_raw_data)
        else:
            self._current_view = "summary"
            self._view_toggle_btn.setText("Next 🡢")
            self._bottom_widget.hide()

            df = self._result["flagged_df"]
            if self._filter_manager:
                try:
                    df = self._filter_manager.get_filtered_df()
                except Exception:
                    pass
            self._populate_tree(df)
            if hasattr(self, '_summary_scroll_pos'):
                val = self._summary_scroll_pos
                QTimer.singleShot(50, lambda: self._tree.verticalScrollBar().setValue(val))

    def _load_raw_data(self):
        self._populate_tree(pd.DataFrame())
        self._progress.hide()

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
                summary_df = selected_df

        try:
            raw_df = self._result["raw_flagged_df"]
            if not raw_df.empty and "_key" in summary_df.columns and "_key" in raw_df.columns:
                active_keys = set(summary_df["_key"].dropna().unique())
                raw_flagged_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
                if "_selected" in raw_flagged_df.columns:
                    raw_flagged_df = raw_flagged_df[raw_flagged_df["_selected"] == True].copy()
            else:
                raw_flagged_df = raw_df.copy()

            cols_to_export = [c for c in raw_flagged_df.columns if not c.startswith("_")]
            raw_flagged_df = raw_flagged_df[cols_to_export]

            sum_export_cols = [c for c in summary_df.columns if not c.startswith("_")]
            export_summary = summary_df[sum_export_cols]

            export_data = {
                "Grouped Summary": export_summary,
                "Raw Flagged Rows": raw_flagged_df
            }
        except Exception as e:
            print(f"Error preparing export data for Flag 11: {e}")
            export_data = summary_df

        export_helper.show_export_menu(self._export_btn, export_data, default_filename=self.FILENAME, group_by_cols="Account_Number")

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return

        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        model_df = model._df

        if self._current_view == "summary":
            orig_df = self._result["flagged_df"]
            raw_df = self._result["raw_flagged_df"]

            model_df["_selected"] = checked
            orig_df["_selected"] = checked

            if not raw_df.empty:
                raw_df["_selected"] = checked

        else:  # raw view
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
            # Fallback vectorized full sync
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                raw_df = self._result["raw_flagged_df"]
                
                orig_df["_selected"] = model_df["_selected"]
                
                if not raw_df.empty and "_key" in orig_df.columns and "_key" in raw_df.columns:
                    sel_series = orig_df.set_index("_key")["_selected"]
                    raw_df["_selected"] = raw_df["_key"].map(sel_series).fillna(False)
            else:  # raw view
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
            # High-performance single-row sync
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                raw_df = self._result["raw_flagged_df"]
                
                orig_df.at[orig_idx, "_selected"] = checked
                
                if "_key" in model_df.columns and "_key" in raw_df.columns:
                    key_val = str(model_df.at[orig_idx, "_key"]).strip()
                    if not raw_df.empty:
                        raw_df.loc[raw_df["_key"].astype(str).str.strip() == key_val, "_selected"] = checked
            else:  # raw view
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

    def _show_result(self, result: dict):
        if result.get("error"):
            self._status_label.setText(f"❌  {result['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        for df_key in ["flagged_df", "raw_flagged_df", "detail_df"]:
            if df_key in result and isinstance(result[df_key], pd.DataFrame):
                result[df_key] = result[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        total_accounts = result["total_accounts"]
        total_payments = result["total_payments"]
        total_amount   = result["total_amount"]
        
        self._result = result
        df             = result["flagged_df"]
        raw_df         = result["raw_flagged_df"]
        
        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True

        if not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        self._card_accounts.setText(f"{total_accounts:,}")
        self._card_payments.setText(f"{total_payments:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        if df.empty:
            self._status_label.setText("No double payments in a single month records found for Pay Bill and वेतन बिल.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        self._status_label.setText(f"Details of Double Payments in Single Month ({total_accounts:,} accounts · {len(df):,} double months · {total_payments:,} total rows)")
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
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Account_Number": 150, "Account Number": 150,
                "Month_Year": 100, "Month Year": 100,
                "Month_Tx_Count": 105, "Month Tx Count": 105,
                "Month_Share_Pct": 110, "Month Share Pct": 110,
                "Amount_Paid": 115, "Amount Paid": 115, "Amount": 115,
                "Month_Total_Amount": 135, "Month Total Amount": 135,
                "Double_Month_Count": 130, "Double Month Count": 130,
                "Total_Account_Disbursed": 140, "Total Account Disbursed": 140,
                "Voucher_Number": 110, "Voucher No": 110, "Date_Of_Payment": 120, "Voucher Date": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            acc_col = "Account Number" if "Account Number" in cols else ("Account_Number" if "Account_Number" in cols else "")
            amt_col = "Amount_Paid" if "Amount_Paid" in cols else ("Amount Paid" if "Amount Paid" in cols else ("Amount" if "Amount" in cols else ""))
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            for idx, row in df.iterrows():
                acc = str(row.get(acc_col, "")).strip() if acc_col else ""

                if acc_col and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col, "Month_Total_Amount", "Total_Account_Disbursed", "Total Amount Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("Month_Share_Pct", "Month Share Pct", "Share_Pct"):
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

        else:  # raw view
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
            acc_col = self._result.get("acc_col")
            active_accounts = summary_df["Account Number"].dropna().astype(str).str.strip().tolist()
            seen_accounts = set(active_accounts)
            
            filtered_raw_df = raw_df[raw_df["_acc_clean"].astype(str).str.strip().isin(seen_accounts)].copy()
            filtered_raw_df["_sort_cat"] = pd.Categorical(
                filtered_raw_df["_acc_clean"].astype(str).str.strip(),
                categories=active_accounts,
                ordered=True
            )
            resolved_cols = _resolve_columns(list(filtered_raw_df.columns))
            col_date = resolved_cols.get("date") if resolved_cols else None
            if col_date and col_date in filtered_raw_df.columns:
                filtered_raw_df["_date_sort"] = pd.to_datetime(
                    filtered_raw_df[col_date],
                    format="mixed", dayfirst=True,
                    errors="coerce"
                )
                filtered_raw_df = filtered_raw_df.sort_values(by=["_sort_cat", "_date_sort"], ascending=[True, True]).drop(columns=["_sort_cat", "_date_sort"])
            else:
                filtered_raw_df = filtered_raw_df.sort_values(by="_sort_cat").drop(columns=["_sort_cat"])

            if filtered_raw_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No records found."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in filtered_raw_df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]

            _WIDTHS = {
                "SrNo"           : 55,
                "Party_Code"     : 90,
                "Party_Name"     : 180,
                "Account_Number" : 150,
                "Amount_Paid"    : 110,
                "IFSC_Code"      : 110,
                "Payment_Mode"   : 100,
                "Date_Of_Payment": 120,
                "Source_File"    : 150,
            }

            widths = [_WIDTHS.get(col, 130) for col in cols]
            headers.insert(0, "")
            widths.insert(0, 45)

            prev_acc = None
            row_data = []
            self.row_idx_map = []
            
            acc_col_name = acc_col if acc_col in cols else None
            amount_col_idx = cols.index("Amount_Paid") + 1 if "Amount_Paid" in cols else None
            
            for idx, row in filtered_raw_df.iterrows():
                acc = str(row.get(acc_col_name, "")) if acc_col_name else ""
                
                if acc_col_name and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc
                
                values = [""]
                for col in cols:
                    val = row[col]
                    if col == "Amount_Paid":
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
                amount_col_idx=amount_col_idx, 
                on_check_changed=self._on_check_changed
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)

            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()


    def _get_checked_rows(self):
        if not self._result or self._result.get("error"):
            return pd.DataFrame()

        df = self._result.get("raw_flagged_df")
        summary_df = self._result.get("flagged_df")
        if df is None or summary_df is None:
            return pd.DataFrame()

        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if not summary_df.empty and "_selected" in summary_df.columns:
            summary_df = summary_df[summary_df["_selected"] == True]

        if summary_df.empty:
            return pd.DataFrame()

        active_accounts = summary_df["Account Number"].dropna().astype(str).str.strip().tolist()
        df_selected = df[df["_acc_clean"].astype(str).str.strip().isin(active_accounts)].copy()
        if "_selected" in df_selected.columns:
            df_selected = df_selected[df_selected["_selected"] == True]
            
        return df_selected

    def _initiate_epay_status(self):
        df_selected = self._get_checked_rows()
        if df_selected.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for E-Payment Status check.")
            return

        import epayment_downloader
        filtered_df, ok = epayment_downloader.ask_min_amount_and_filter(self, df_selected)
        if not ok or filtered_df is None:
            return
        flag_name = f"flag_{self.FLAG_NUM}"

        self._set_export_buttons_state(False)

        class EPayWorker(QThread):
            progress = Signal(str, str)
            finished = Signal()
            
            def __init__(self, panel, df_data, name):
                super().__init__()
                self.panel = panel
                self.df_data = df_data
                self.name = name
                
            def run(self):
                try:
                    epayment_downloader.run_epay_automation(self.panel, self.df_data, self.name)
                except Exception as e:
                    print(f"Epay automation error: {e}")
                self.finished.emit()

        self._epay_worker = EPayWorker(self, filtered_df, flag_name)

        def on_epay_progress(msg, color):
            self._status_label.setText(msg)
            self._status_label.setStyleSheet(f"color: {color}; font-size: 12px;")

        def on_epay_finished():
            self._set_export_buttons_state(True)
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
        self._epay_worker.start()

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

        # -- Reuse existing downloader window if still alive ------------------
        existing = getattr(self, '_downloader_popup', None)
        window_usable = False
        if existing is not None:
            try:
                _ = existing.windowTitle()   # raises RuntimeError if C++ gone
                window_usable = True
            except RuntimeError:
                self._downloader_popup = None
                existing = None

        if window_usable:
            # Block if actively downloading
            worker = getattr(existing, 'worker_thread', None)
            active_workers = getattr(existing, 'active_workers_count', 0)
            thread_busy = (worker is not None and worker.is_alive() and active_workers > 0)
            if thread_busy:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, 'Download In Progress',
                    'The Voucher Downloader is still actively downloading.\n\n'
                    'Please wait for the current batch to finish.')
                existing.showNormal(); existing.raise_(); existing.activateWindow()
                return

            # Inject new data and restore window
            existing.preloaded_df = df_for_downloader
            if hasattr(existing, 'excel_label'):
                existing.excel_label.setText(f'Preloaded Data: {len(df_for_downloader)} records')
                existing.excel_label.setStyleSheet('color: #10b981;')
            existing.showNormal(); existing.raise_(); existing.activateWindow()

            # If idle browser session, inject batch directly (no re-login)
            idle = (worker is not None and worker.is_alive() and active_workers == 0)
            existing.start_thread(run_failed=False)
            if idle and hasattr(self, '_status_label'):
                self._status_label.setText(
                    f'Sending {len(df_for_downloader)} voucher(s) to active browser session...')
                self._status_label.setStyleSheet('color: #10b981; font-size: 12px;')
            return

        # -- Fresh open -------------------------------------------------------
        try:
            popup = vou_downloader.VoucherAutomationGUI(
                preloaded_df=df_for_downloader,
                mode="voucher",
                flag_name=f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else None
            )
            popup.destroyed.connect(lambda: setattr(self, '_downloader_popup', None))
            popup.show()
            popup.activateWindow()
            self._downloader_popup = popup
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Integration Error", f"Failed to launch downloader:\n{e}")


