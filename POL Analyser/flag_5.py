# -*- coding: utf-8 -*-
"""
Flag 5 – Pay Bill + FVC Bill on same account
═════════════════════════════════════════════
Identifies accounts that receive payments from both Pay Bills (salaries/allowances)
and FVC Bills (fully vouched contingencies/vendor procurement).
Features:
  - Multi-Row Group Summary with constituent bill type rows under accounts.
  - Visual blank row separators between account groups.
  - Sub-second DuckDB single-pass candidate isolation on 370k+ records.
  - 1-click composite key synchronization (_acc_norm||BILL_TYPE) between summary & detail.
  - Two-screen navigation (Next 🡢 / 🡠 Back).
  - Dual-sheet Excel export (Grouped Summary + Raw Flagged Rows).
  - Strict 2-decimal share percentage formatting (.2f%).
"""

import os
import sys
import merge_logic
import sqlite3
import pandas as pd
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QProgressBar, QTableView, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from flag_bill_type_base import PandasTableModel, AnalysisWorker, _resolve_columns
import export_helper
import sheet_filter
import settings_manager
import exclusion_helper


# ─────────────────────────────────────────────────────────────────────────────
# SUMMARY & DETAIL BUILDER
# ─────────────────────────────────────────────────────────────────────────────
def _build_flag5_summary_and_detail(df_flagged_all, COL_ACC, COL_BT, COL_AMT, COL_NAME=None, COL_DATE=None, COL_VCH=None):
    """
    Transforms candidate transactions into a high-performance Multi-Row Group Summary
    and sorted detail DataFrame.
    """
    if df_flagged_all is None or df_flagged_all.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    df_work = df_flagged_all.copy()
    if "_acc_norm" not in df_work.columns:
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    if "_amt_clean" not in df_work.columns:
        df_work["_amt_clean"] = pd.to_numeric(df_work[COL_AMT], errors="coerce").fillna(0)
    if "_bt_clean" not in df_work.columns:
        df_work["_bt_clean"] = df_work[COL_BT].astype(str).str.strip().str.upper()

    # Composite key for 1-click synchronization
    df_work["_key"] = df_work["_acc_norm"] + "||" + df_work["_bt_clean"]
    df_work["_acc_clean"] = df_work["_acc_norm"]

    name_col = COL_NAME if (COL_NAME and COL_NAME in df_work.columns) else ("Party_Name" if "Party_Name" in df_work.columns else None)
    if not name_col:
        df_work["Party_Name"] = ""
        name_col = "Party_Name"

    # Fast vectorized aggregation per (account, bill_type)
    m_agg = df_work.groupby(["_acc_norm", "_bt_clean"]).agg(
        Tx_Count=("_amt_clean", "count"),
        Bill_Type_Total_Amount=("_amt_clean", "sum"),
        _best_idx=("_amt_clean", "idxmax")
    ).reset_index()

    acc_totals = df_work.groupby("_acc_norm")["_amt_clean"].sum().to_dict()
    acc_bts_cnt = df_work.groupby("_acc_norm")["_bt_clean"].nunique().to_dict()

    summary_df = df_work.loc[m_agg["_best_idx"]].copy().reset_index(drop=True)
    m_agg = m_agg.reset_index(drop=True)

    summary_df["Account Number"] = summary_df[COL_ACC]
    summary_df["Party Name"] = summary_df[name_col]
    summary_df["Bill Type"] = summary_df[COL_BT]
    summary_df["Tx_Count"] = m_agg["Tx_Count"]
    summary_df["Bill_Type_Total_Amount"] = m_agg["Bill_Type_Total_Amount"].round(2)
    summary_df["Distinct_Bill_Types_Count"] = summary_df["_acc_norm"].map(acc_bts_cnt)
    summary_df["Total_Account_Disbursed"] = summary_df["_acc_norm"].map(acc_totals).round(2)
    summary_df["Bill_Type_Share_Pct"] = (
        summary_df["Bill_Type_Total_Amount"] / summary_df["Total_Account_Disbursed"] * 100.0
    ).round(2)
    summary_df["_key"] = summary_df["_acc_norm"] + "||" + summary_df["_bt_clean"]

    # Sort summary:
    # Primary: Accounts with highest Total_Account_Disbursed descending
    # Secondary: Account Number ascending
    # Within account: Bill_Type_Total_Amount descending, Tx_Count descending
    summary_df = summary_df.sort_values(
        by=["Total_Account_Disbursed", "Account Number", "Bill_Type_Total_Amount", "Tx_Count"],
        ascending=[False, True, False, False]
    ).reset_index(drop=True)

    flagged_keys = set(summary_df["_key"].unique())

    # Order visible summary columns
    primary_cols = [
        "Account Number", "Party Name", "Bill Type", "Bill_Type_Share_Pct",
        "Tx_Count", COL_AMT, "Bill_Type_Total_Amount",
        "Distinct_Bill_Types_Count", "Total_Account_Disbursed"
    ]
    if COL_VCH and COL_VCH in summary_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in summary_df.columns:
        primary_cols.append(COL_DATE)

    all_cols = list(summary_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    for c in all_cols:
        if str(c).startswith("_") and c not in ordered_cols:
            ordered_cols.append(c)
    summary_df = summary_df[ordered_cols]

    # Order detail_df by account rank, then bill_type total amount descending, then chronological/amount
    acc_order = {acc: i for i, acc in enumerate(summary_df["Account Number"].astype(str).str.strip().unique())}
    df_work["_sort_rank"] = df_work[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    bt_totals = summary_df.set_index(["_acc_norm", "_bt_clean"])["Bill_Type_Total_Amount"].to_dict()
    df_work["_bt_tot_amt"] = [
        bt_totals.get((str(a), str(b)), 0.0)
        for a, b in zip(df_work["_acc_norm"], df_work["_bt_clean"])
    ]

    if COL_DATE and COL_DATE in df_work.columns:
        df_work["_dt_sort"] = merge_logic.fast_vectorized_date_parse(df_work[COL_DATE])
        detail_df = df_work.sort_values(
            by=["_sort_rank", "_bt_tot_amt", "_dt_sort", "_amt_clean"],
            ascending=[True, False, True, False]
        ).drop(columns=["_sort_rank", "_bt_tot_amt", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = df_work.sort_values(
            by=["_sort_rank", "_bt_tot_amt", "_amt_clean"],
            ascending=[True, False, False]
        ).drop(columns=["_sort_rank", "_bt_tot_amt"], errors="ignore").reset_index(drop=True)

    total_cases = len(summary_df)
    detail_rows = len(detail_df)
    unique_accounts = int(summary_df["Account Number"].nunique())
    unique_names = int(summary_df["Party Name"].nunique()) if "Party Name" in summary_df.columns else 0
    total_amount = round(float(pd.to_numeric(detail_df[COL_AMT], errors="coerce").fillna(0).sum()), 2)

    return summary_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# PURE ANALYSIS FUNCTION  (no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name: str, table_name: str, kw_a=None, kw_b=None, flag_num: int = 5, custom_params: dict = None) -> dict:
    """
    Executes Flag 5 analysis:
      - Direct DuckDB disk execution for high speed (<1.5s on 370k rows)
      - In-memory pandas fallback for test suites and cached dataframes
    """
    if kw_a is None:
        kw_a = ["Pay Bill"]
    if kw_b is None:
        kw_b = ["FVC Bill", "FVC BILL"]

    cp = custom_params if isinstance(custom_params, dict) else {}
    min_pay_bill = 0.0
    min_fvc_bill = 0.0
    try:
        min_p = cp.get("min_pay_bill") if cp.get("min_pay_bill") not in (None, "") else settings_manager.get_setting("flag_5", "min_pay_bill")
        min_f = cp.get("min_fvc_bill") if cp.get("min_fvc_bill") not in (None, "") else settings_manager.get_setting("flag_5", "min_fvc_bill")
        min_pay_bill = float(str(min_p or 0.0).replace(",", "").strip() or 0.0)
        min_fvc_bill = float(str(min_f or 0.0).replace(",", "").strip() or 0.0)
    except Exception:
        pass

    # ── Attempt 1: High-Speed DuckDB Execution directly on disk ──────────────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb

            db_clean = os.path.abspath(db_name).replace('\\', '/')
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")

            cols_info = [r[1] for r in con.execute(f'PRAGMA table_info("sqldb.{table_name}");').fetchall()]
            resolved = _resolve_columns(cols_info)
            if resolved and "account" in resolved and "bill_type" in resolved and "amount" in resolved:
                COL_ACC  = resolved["account"]
                COL_BT   = resolved["bill_type"]
                COL_AMT  = resolved["amount"]
                COL_NAME = resolved.get("name", "Party_Name")
                COL_DATE = resolved.get("date", "Date_Of_Payment")
                COL_VCH  = resolved.get("voucher", "Voucher_Number")

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                kw_a_cond = " OR ".join([f'"{COL_BT}" ILIKE \'%{k.replace("\'", "\'\'")}%\'' for k in kw_a])
                kw_b_cond = " OR ".join([f'"{COL_BT}" ILIKE \'%{k.replace("\'", "\'\'")}%\'' for k in kw_b])

                vch_select = f'first(t."{COL_VCH}") AS "{COL_VCH}",' if COL_VCH and COL_VCH in cols_info else ""
                dt_select = f'first(t."{COL_DATE}") AS "{COL_DATE}",' if COL_DATE and COL_DATE in cols_info else ""
                vch_out = f'"{COL_VCH}",' if COL_VCH and COL_VCH in cols_info else ""
                dt_out = f'"{COL_DATE}",' if COL_DATE and COL_DATE in cols_info else ""
                party_expr = f'mode(t."{COL_NAME}")' if COL_NAME and COL_NAME in cols_info else "''"

                amt_expr_raw = exclusion_helper.duck_clean_amount_expr(COL_AMT)
                amt_expr_t = exclusion_helper.duck_clean_amount_expr(COL_AMT, alias="t")
                acc_expr_raw = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                acc_expr_t = exclusion_helper.duck_clean_acc_expr(COL_ACC, alias="t")

                summary_sql = f"""
                CREATE OR REPLACE TABLE sqldb.flag_5_summary AS
                WITH cand_accs AS (
                    SELECT 
                        {acc_expr_raw} AS _acc_norm,
                        count(DISTINCT upper(trim(CAST("{COL_BT}" AS VARCHAR)))) AS distinct_bts,
                        round(sum(coalesce({amt_expr_raw}, 0.0)), 2) AS total_disbursed
                    FROM sqldb."{table_name}"
                    WHERE "{COL_ACC}" IS NOT NULL AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                      AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      AND "{COL_BT}" IS NOT NULL
                      {excl_filter}
                    GROUP BY 1
                    HAVING max(case when ({kw_a_cond}) and {amt_expr_raw} >= {min_pay_bill} then 1 else 0 end) = 1
                       AND max(case when ({kw_b_cond}) and {amt_expr_raw} >= {min_fvc_bill} then 1 else 0 end) = 1
                ),
                bt_agg AS (
                    SELECT 
                        c._acc_norm,
                        c.distinct_bts AS "Distinct_Bill_Types_Count",
                        c.total_disbursed AS "Total_Account_Disbursed",
                        first(t."{COL_ACC}") AS "Account Number",
                        upper(trim(CAST(t."{COL_BT}" AS VARCHAR))) AS "Bill Type",
                        {party_expr} AS "Party Name",
                        count(*) AS "Tx_Count",
                        round(sum(coalesce({amt_expr_t}, 0.0)), 2) AS "Bill_Type_Total_Amount",
                        max(coalesce({amt_expr_t}, 0.0)) AS "Amount_Paid",
                        {vch_select}
                        {dt_select}
                        c.total_disbursed
                    FROM sqldb."{table_name}" t
                    JOIN cand_accs c ON {acc_expr_t} = c._acc_norm
                    WHERE ({kw_a_cond}) OR ({kw_b_cond})
                    GROUP BY c._acc_norm, c.distinct_bts, c.total_disbursed, upper(trim(CAST(t."{COL_BT}" AS VARCHAR)))
                )
                SELECT 
                    ROW_NUMBER() OVER (ORDER BY "Total_Account_Disbursed" DESC, _acc_norm, "Bill_Type_Total_Amount" DESC) AS _rank,
                    "Account Number",
                    "Party Name",
                    "Bill Type",
                    "Tx_Count",
                    "Bill_Type_Total_Amount",
                    round(("Bill_Type_Total_Amount" / nullif("Total_Account_Disbursed", 0.0)) * 100.0, 2) AS "Bill_Type_Share_Pct",
                    "Distinct_Bill_Types_Count",
                    "Total_Account_Disbursed",
                    "Amount_Paid",
                    {vch_out}
                    {dt_out}
                    _acc_norm
                FROM bt_agg
                ORDER BY _rank ASC;
                """
                con.execute(summary_sql)

                summary_df = con.execute('SELECT * FROM sqldb.flag_5_summary LIMIT 2500;').df()
                stats_row = con.execute('''
                    SELECT 
                        count(DISTINCT "Account Number"),
                        sum("Tx_Count"),
                        round(sum("Bill_Type_Total_Amount"), 2),
                        count(*)
                    FROM sqldb.flag_5_summary;
                ''').fetchone()
                con.close()

                if stats_row and stats_row[3] > 0:
                    unique_accounts = int(stats_row[0] or 0)
                    total_payments = int(stats_row[1] or 0)
                    total_amount = float(stats_row[2] or 0.0)
                    total_cases = int(stats_row[3])

                    conn_sq = sqlite3.connect(db_name, timeout=30.0)
                    cur_sq = conn_sq.cursor()
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_5_summary_acc" ON "flag_5_summary"("_acc_norm");')
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_5_summary_rank" ON "flag_5_summary"("_rank");')
                    row_det = cur_sq.execute("SELECT type FROM sqlite_master WHERE name='flag_5_detail'").fetchone()
                    if row_det:
                        cur_sq.execute(f"DROP {row_det[0].upper()} IF EXISTS 'flag_5_detail'")
                    sqlite_acc_expr = exclusion_helper.sqlite_clean_acc_expr(f't."{COL_ACC}"')
                    cur_sq.execute(f'''
                        CREATE VIEW "flag_5_detail" AS
                        SELECT t.rowid AS rowid, t.*
                        FROM "flag_5_summary" s
                        JOIN "{table_name}" t
                          ON (
                              t."{COL_ACC}" = s."_acc_norm"
                              OR t."{COL_ACC}" = s."Account Number"
                              OR {sqlite_acc_expr} = s."_acc_norm"
                          )
                         AND upper(trim(CAST(t."{COL_BT}" AS VARCHAR))) = s."Bill Type"
                        ORDER BY s."_rank" ASC, t.rowid ASC;
                    ''')
                    conn_sq.commit()
                    conn_sq.close()

                    return {
                        "flagged_df"        : summary_df,
                        "raw_flagged_df"    : None,
                        "detail_df"         : None,
                        "acc_col"           : COL_ACC,
                        "total_cases"       : total_cases,
                        "detail_rows"       : total_payments,
                        "unique_accounts"   : unique_accounts,
                        "unique_names"      : unique_accounts,
                        "total_accounts"    : unique_accounts,
                        "total_payments"    : total_payments,
                        "total_amount"      : total_amount,
                        "has_detail"        : True,
                        "total_detail_rows" : total_payments,
                        "error"             : None,
                    }
                else:
                    conn_sq = sqlite3.connect(db_name, timeout=30.0)
                    cur_sq = conn_sq.cursor()
                    row_det = cur_sq.execute("SELECT type FROM sqlite_master WHERE name='flag_5_detail'").fetchone()
                    if row_det:
                        cur_sq.execute(f"DROP {row_det[0].upper()} IF EXISTS 'flag_5_detail'")
                    conn_sq.commit()
                    conn_sq.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty, "raw_flagged_df": None,
                        "acc_col": COL_ACC, "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
                        "total_payments": 0, "total_amount": 0.0, "has_detail": False,
                        "total_detail_rows": 0, "error": None
                    }
        except Exception as _e_duck:
            print(f"[flag_5] DuckDB attempt notice: {_e_duck}")

    # ── Attempt 2: Fallback via merge_logic cache ────────────────────────────
    try:
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": None, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
                "total_payments": 0, "total_amount": 0.0, "error": None
            }

        columns = list(df.columns)
        cols = _resolve_columns(columns)
        missing = [k for k in ("account", "bill_type", "amount") if k not in cols]
        if missing:
            return {"error": f"Required columns not found: {missing}.\nPlease ensure Bill_Type and Account Number are available."}

        COL_ACC  = cols["account"]
        COL_BT   = cols["bill_type"]
        COL_AMT  = cols["amount"]
        COL_NAME = cols.get("name", "Party_Name")
        COL_DATE = cols.get("date", "Date_Of_Payment")
        COL_VCH  = cols.get("voucher", "Voucher_Number")

        df_work = df.copy()
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_work["_amt_clean"] = pd.to_numeric(df_work[COL_AMT], errors="coerce").fillna(0)
        df_work["_bt_clean"] = df_work[COL_BT].astype(str).str.strip().str.upper()

        # Exclude invalid accounts
        valid_acc = (df_work["_acc_norm"].str.len() >= 4) & (~df_work["_acc_norm"].isin(['', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-']))
        df_work = df_work[valid_acc].copy()

        # Build kw masks
        mask_a = pd.Series(False, index=df_work.index)
        for k in kw_a:
            mask_a |= df_work["_bt_clean"].str.contains(k.upper(), regex=False, na=False)
        mask_a &= (df_work["_amt_clean"] >= min_pay_bill)

        mask_b = pd.Series(False, index=df_work.index)
        for k in kw_b:
            mask_b |= df_work["_bt_clean"].str.contains(k.upper(), regex=False, na=False)
        mask_b &= (df_work["_amt_clean"] >= min_fvc_bill)

        accs_a = set(df_work.loc[mask_a, "_acc_norm"].unique())
        accs_b = set(df_work.loc[mask_b, "_acc_norm"].unique())
        cand_accs = accs_a.intersection(accs_b)

        if not cand_accs:
            empty = pd.DataFrame(columns=columns)
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": COL_ACC, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
                "total_payments": 0, "total_amount": 0.0, "error": None
            }

        df_cand = df_work[df_work["_acc_norm"].isin(cand_accs)].copy()

        summary_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount = _build_flag5_summary_and_detail(
            df_cand, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, COL_VCH
        )

        return {
            "flagged_df"     : summary_df,
            "raw_flagged_df" : detail_df,
            "detail_df"      : detail_df,
            "acc_col"        : COL_ACC,
            "total_cases"    : total_cases,
            "detail_rows"    : detail_rows,
            "unique_accounts": unique_accounts,
            "unique_names"   : unique_names,
            "total_accounts" : unique_accounts,
            "total_payments" : detail_rows,
            "total_amount"   : total_amount,
            "error"          : None
        }
    except Exception as e:
        empty = pd.DataFrame()
        return {
            "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
            "acc_col": None, "total_cases": 0, "detail_rows": 0,
            "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
            "total_payments": 0, "total_amount": 0.0, "error": f"Error running Flag 5 analysis:\n{e}"
        }


run_analysis_flag5 = run_analysis


# ─────────────────────────────────────────────────────────────────────────────
# UI CLASS
# ─────────────────────────────────────────────────────────────────────────────
class Flag5UI(QWidget):
    FLAG_NUM     = 5
    FLAG_TITLE   = "Pay Bill + FVC Bill"
    SUBTITLE     = "Account paid via both Pay Bill and FVC Bill"
    ACCENT       = "#4fc3f7"   # Light Blue accent
    ACCENT_HOVER = "#0288d1"
    FILENAME     = "Flag5_PayBill_FVCBill"
    KW_A         = ["Pay Bill"]
    KW_B         = ["FVC Bill", "FVC BILL"]

    def __init__(self, db_path: str, table_name: str, parent=None):
        super().__init__(parent)
        self._db = db_path
        self._table = table_name
        self._result = None
        self._current_view = "summary"
        self._filter_manager = None
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._run_analysis)
        self._startup_timer.start(100)

    def closeEvent(self, event):
        if getattr(self, "_startup_timer", None) is not None:
            self._startup_timer.stop()
        worker = getattr(self, "_analysis_worker", None)
        if worker is not None and worker.isRunning():
            worker.wait(2000)
        super().closeEvent(event)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Header action & KPI cards combined
        hdr = QHBoxLayout()
        hdr.setSpacing(15)

        # Cards layout
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._card_accounts = self._make_card(cards_layout, "Unique Accounts", "—")
        self._c_accs = self._card_accounts
        self._card_names = self._make_card(cards_layout, "Unique Payees", "—")
        self._c_names = self._card_names
        self._card_cases = self._make_card(cards_layout, "Conflict Groups", "—")
        self._c_rows = self._card_cases
        self._card_amount = self._make_card(cards_layout, "Total Disbursed (₹)", "—")
        self._c_amount = self._card_amount

        hdr.addLayout(cards_layout, stretch=1)

        # Action buttons on the right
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
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(self.FLAG_NUM, self)
        if dialog.exec():
            self._run_analysis()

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
            if not summary_df.empty and "_selected" in summary_df.columns:
                summary_df = summary_df[summary_df["_selected"] == True].copy()

            if not raw_df.empty and "_key" in raw_df.columns and "_key" in summary_df.columns:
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
            print(f"Error preparing export data for Flag 5: {e}")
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

        self._analysis_worker = AnalysisWorker(lambda: run_analysis(self._db, self._table, self.KW_A, self.KW_B))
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
        if getattr(self, "_startup_timer", None) is not None:
            self._startup_timer.stop()
        if r.get("error"):
            self._status_label.setText(f"❌  {r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r

        for df_key in ["flagged_df", "raw_flagged_df", "detail_df"]:
            if df_key in r and isinstance(r[df_key], pd.DataFrame):
                r[df_key] = r[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        total_accounts = r["unique_accounts"]
        total_payments = r["detail_rows"]
        total_amount   = r["total_amount"]
        total_cases    = r["total_cases"]

        self._card_accounts.setText(f"{total_accounts:,}")
        self._card_names.setText(f"{r.get('unique_names', 0):,}")
        self._card_cases.setText(f"{total_cases:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        df = r["flagged_df"]
        raw_df = r["raw_flagged_df"]

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        if df.empty:
            self._status_label.setText("No Pay Bill + FVC Bill conflict records found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Found {total_payments:,} transactions across {total_cases:,} bill-type groups in {total_accounts:,} accounts"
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
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Account_Number": 150, "Account Number": 150,
                "Bill_Type": 140, "Bill Type": 140,
                "Bill_Type_Share_Pct": 130, "Bill Type Share Pct": 130,
                "Tx_Count": 90, "Tx Count": 90,
                "Bill_Type_Total_Amount": 150, "Bill Type Total Amount": 150,
                "Amount_Paid": 120, "Amount Paid": 120, "Amount": 120,
                "Distinct_Bill_Types_Count": 140, "Distinct Bill Types Count": 140,
                "Total_Account_Disbursed": 160, "Total Account Disbursed": 160,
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

                # Insert blank separator between different account groups
                if acc_col and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col, "Bill_Type_Total_Amount", "Bill Type Total Amount", "Total_Account_Disbursed", "Total Account Disbursed", "Total Amount Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("Bill_Type_Share_Pct", "Bill Type Share Pct", "Share_Pct"):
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
                filtered_raw_df = raw_df[raw_df[acc_c].astype(str).str.strip().isin(seen_accounts)].copy() if acc_c else raw_df.copy()

            if filtered_raw_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No detail records match selected groups."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in filtered_raw_df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Account_Number": 150, "Account Number": 150,
                "Bill_Type": 140, "Bill Type": 140,
                "Amount_Paid": 120, "Amount Paid": 120, "Amount": 120,
                "Voucher_Number": 110, "Voucher No": 110, "Date_Of_Payment": 120, "Voucher Date": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            acc_col = next((c for c in cols if "account" in str(c).lower()), "")
            amt_col = next((c for c in cols if "amount" in str(c).lower()), "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            for idx, row in filtered_raw_df.iterrows():
                acc = str(row.get(acc_col, "")).strip() if acc_col else ""

                if acc_col and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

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
                on_check_changed=self._on_check_changed,
                show_folder_icon="both"
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)
            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

    def _on_table_cell_clicked(self, index):
        if not index.isValid():
            return
        if self._current_view == "raw":
            col = index.column()
            row = index.row()
            if col == 1:
                if row < len(self.row_idx_map):
                    orig_idx = self.row_idx_map[row]
                    if orig_idx is not None and self._result and "raw_flagged_df" in self._result:
                        df_raw = self._result["raw_flagged_df"]
                        if orig_idx in df_raw.index:
                            row_dict = df_raw.loc[orig_idx].to_dict()
                            pt = index.model()._last_click_pos if hasattr(index.model(), "_last_click_pos") else None
                            if pt and pt.x() > 22:
                                import downloader_service
                                downloader_service.open_voucher_folder_direct(row_dict)
                            else:
                                import epayment_downloader
                                epayment_downloader.open_epayment_folder_direct(row_dict)

    def _initiate_epay_status(self):
        import epayment_downloader
        raw_df = self._result.get("raw_flagged_df") if self._result else None
        if raw_df is None or raw_df.empty:
            QMessageBox.warning(self, "No Data", "No raw payment records available for E-Payment check.")
            return

        summary_df = self._result.get("flagged_df")
        if summary_df is not None and "_selected" in summary_df.columns:
            active_keys = set(summary_df.loc[summary_df["_selected"] == True, "_key"].dropna().unique())
            active_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
        else:
            active_df = raw_df.copy()

        if active_df.empty:
            QMessageBox.warning(self, "No Selection", "No records are currently selected for E-Payment check.")
            return

        epayment_downloader.download_epay_status(self, active_df)

    def _initiate_voucher_download(self):
        import downloader_service
        raw_df = self._result.get("raw_flagged_df") if self._result else None
        if raw_df is None or raw_df.empty:
            QMessageBox.warning(self, "No Data", "No raw payment records available for voucher download.")
            return

        summary_df = self._result.get("flagged_df")
        if summary_df is not None and "_selected" in summary_df.columns:
            active_keys = set(summary_df.loc[summary_df["_selected"] == True, "_key"].dropna().unique())
            active_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
        else:
            active_df = raw_df.copy()

        if active_df.empty:
            QMessageBox.warning(self, "No Selection", "No records are currently selected for voucher download.")
            return

        downloader_service.download_vouchers(self, active_df)
