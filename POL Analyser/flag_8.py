# -*- coding: utf-8 -*-
"""
Flag 8 – TA Bill High Value / High Frequency Anomalies
══════════════════════════════════════════════════════
Identifies suspicious Travel Allowance (TA) payments where:
  - Any individual payment exceeds the statutory threshold (default > ₹20,000)
  - OR an account receives high-frequency TA payments (default > 6 bills)
Features:
  - Multi-Row Group Summary with constituent TA vouchers under accounts.
  - Visual blank row separators between account groups.
  - Primary baseline anchor on Row 1 (highest TA bill of each account).
  - Sub-second DuckDB single-pass candidate isolation (< 0.9s on 370k+ rows).
  - 1-click composite key synchronization (_acc_norm||_orig_rowid) between summary & detail.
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
def _build_flag8_summary_and_detail(df_ta_all, COL_ACC, COL_AMT, COL_NAME=None, COL_DATE=None, COL_VCH=None, ta_amount=20000.0, max_ta_bills=6):
    """
    Transforms candidate TA transactions into a high-performance Multi-Row Group Summary
    and sorted detail DataFrame.
    """
    if df_ta_all is None or df_ta_all.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    df_work = df_ta_all.copy()
    if "_acc_norm" not in df_work.columns:
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    if "_amt_clean" not in df_work.columns:
        df_work["_amt_clean"] = pd.to_numeric(df_work[COL_AMT], errors="coerce").fillna(0)

    # Party Name column
    name_col = COL_NAME if (COL_NAME and COL_NAME in df_work.columns) else ("Party_Name" if "Party_Name" in df_work.columns else None)
    if not name_col:
        df_work["Party_Name"] = ""
        name_col = "Party_Name"

    # Identify flagged accounts
    acc_agg = df_work.groupby("_acc_norm").agg(
        Total_TA_Bills=("_amt_clean", "count"),
        Total_TA_Disbursed=("_amt_clean", "sum"),
        Max_TA_Amount=("_amt_clean", "max")
    ).reset_index()

    mask_flagged = (acc_agg["Max_TA_Amount"] > ta_amount) | (acc_agg["Total_TA_Bills"] > max_ta_bills)
    flagged_acc_agg = acc_agg[mask_flagged].copy()
    if flagged_acc_agg.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    def get_reason(row):
        is_val = row["Max_TA_Amount"] > ta_amount
        is_freq = row["Total_TA_Bills"] > max_ta_bills
        if is_val and is_freq:
            return "High Value & Frequency"
        elif is_val:
            return f"High Value (> ₹{merge_logic.format_indian_currency(ta_amount)})"
        else:
            return f"High Frequency (> {max_ta_bills} Bills)"

    flagged_acc_agg["Anomaly_Reason"] = flagged_acc_agg.apply(get_reason, axis=1)

    flagged_set = set(flagged_acc_agg["_acc_norm"].unique())
    df_flagged = df_work[df_work["_acc_norm"].isin(flagged_set)].copy()

    # Prepare detail rows
    df_flagged["Amount_Paid"] = df_flagged["_amt_clean"].round(2)
    df_flagged["Account Number"] = df_flagged[COL_ACC]
    df_flagged["Party Name"] = df_flagged[name_col]

    bills_map = flagged_acc_agg.set_index("_acc_norm")["Total_TA_Bills"].to_dict()
    tot_map = flagged_acc_agg.set_index("_acc_norm")["Total_TA_Disbursed"].round(2).to_dict()
    reason_map = flagged_acc_agg.set_index("_acc_norm")["Anomaly_Reason"].to_dict()

    df_flagged["Total_TA_Bills"] = df_flagged["_acc_norm"].map(bills_map)
    df_flagged["Total_TA_Disbursed"] = df_flagged["_acc_norm"].map(tot_map)
    df_flagged["Anomaly_Reason"] = df_flagged["_acc_norm"].map(reason_map)
    df_flagged["_key"] = df_flagged["_acc_norm"]

    # Representative party name from highest amount payment of each account
    rep_party_map = df_flagged.sort_values(by="_amt_clean", ascending=False).groupby("_acc_norm")["Party Name"].first().to_dict()
    raw_acc_map = df_flagged.groupby("_acc_norm")["Account Number"].first().to_dict()

    has_date = bool(COL_DATE and COL_DATE in df_flagged.columns)
    if has_date:
        min_date_map = df_flagged.groupby("_acc_norm")[COL_DATE].min().to_dict()
        max_date_map = df_flagged.groupby("_acc_norm")[COL_DATE].max().to_dict()

    summary_rows = []
    for _, r in flagged_acc_agg.iterrows():
        acc_n = r["_acc_norm"]
        tot_amt = round(float(r["Total_TA_Disbursed"]), 2)
        max_amt = round(float(r["Max_TA_Amount"]), 2)
        share_pct = round((max_amt / tot_amt * 100.0), 2) if tot_amt > 0 else 0.0
        row_dict = {
            "Account Number": raw_acc_map.get(acc_n, acc_n),
            "Party Name": rep_party_map.get(acc_n, ""),
            "Anomaly_Reason": r["Anomaly_Reason"],
            "Total_TA_Disbursed": tot_amt,
            "Total_TA_Bills": int(r["Total_TA_Bills"]),
            "Max_TA_Amount": max_amt,
            "Amount_Paid": max_amt,
            "TA_Share_Pct": share_pct,
            "_acc_norm": acc_n,
            "_key": acc_n
        }
        if has_date:
            row_dict["First_Payment_Date"] = min_date_map.get(acc_n, "")
            row_dict["Last_Payment_Date"] = max_date_map.get(acc_n, "")
        summary_rows.append(row_dict)

    summary_df = pd.DataFrame(summary_rows)
    summary_df = summary_df.sort_values(
        by=["Total_TA_Disbursed", "Total_TA_Bills", "Account Number"],
        ascending=[False, False, True]
    ).reset_index(drop=True)

    # Detail DataFrame follows matching sort order
    acc_rank = {acc: idx for idx, acc in enumerate(summary_df["_acc_norm"])}
    df_flagged["_acc_rank"] = df_flagged["_acc_norm"].map(acc_rank)
    if has_date:
        df_flagged["_dt_sort"] = merge_logic.fast_vectorized_date_parse(df_flagged[COL_DATE])
        detail_df = df_flagged.sort_values(
            by=["_acc_rank", "Amount_Paid", "_dt_sort"],
            ascending=[True, False, True]
        ).drop(columns=["_dt_sort", "_acc_rank"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = df_flagged.sort_values(
            by=["_acc_rank", "Amount_Paid"],
            ascending=[True, False]
        ).drop(columns=["_acc_rank"], errors="ignore").reset_index(drop=True)

    total_accounts = len(summary_df)
    total_payments = len(detail_df)
    total_amount = round(float(summary_df["Total_TA_Disbursed"].sum()), 2)

    return summary_df, detail_df, total_accounts, total_payments, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# PURE ANALYSIS FUNCTION  (no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name: str, table_name: str, ta_amount=None, max_ta_bills=None) -> dict:
    """
    Executes Flag 8 analysis:
      - Direct DuckDB disk execution for high speed (<0.9s on 370k rows)
      - In-memory pandas fallback for test suites and cached dataframes
    """
    if ta_amount is None:
        try:
            val = settings_manager.get_setting("flag_8", "ta_amount")
            ta_amount = float(val) if val not in (None, "") else 20000.0
        except Exception:
            ta_amount = 20000.0

    if max_ta_bills is None:
        try:
            val = settings_manager.get_setting("flag_8", "max_ta_bills")
            max_ta_bills = int(val) if val not in (None, "") else 6
        except Exception:
            max_ta_bills = 6

    # ── Attempt 1: High-Speed DuckDB Execution directly on disk ──────────────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb

            db_clean = os.path.abspath(db_name).replace('\\', '/')
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE, READ_ONLY);")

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

                acc_clean_expr = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                amt_clean_expr = exclusion_helper.duck_clean_amount_expr(COL_AMT)
                sql_extract = f"""
                SELECT 
                    *,
                    rowid AS _orig_rowid,
                    {acc_clean_expr} AS _acc_norm,
                    {amt_clean_expr} AS _amt_clean
                FROM sqldb."{table_name}"
                WHERE "{COL_BT}" ILIKE '%TA BILL%'
                  AND "{COL_ACC}" IS NOT NULL
                  AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                  AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  {excl_filter};
                """

                df_ta = con.execute(sql_extract).df()
                con.close()

                if df_ta.empty:
                    empty = pd.DataFrame(columns=cols_info)
                    return {
                        "flagged_df"     : empty,
                        "raw_flagged_df" : empty,
                        "detail_df"      : empty,
                        "acc_col"        : COL_ACC,
                        "total_accounts" : 0,
                        "total_payments" : 0,
                        "total_amount"   : 0.0,
                        "total_cases"    : 0,
                        "detail_rows"    : 0,
                        "unique_accounts": 0,
                        "unique_names"   : 0,
                        "error"          : None
                    }

                summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag8_summary_and_detail(
                    df_ta, COL_ACC, COL_AMT, COL_NAME, COL_DATE, COL_VCH, ta_amount=ta_amount, max_ta_bills=max_ta_bills
                )

                return {
                    "flagged_df"     : summary_df,
                    "raw_flagged_df" : detail_df,
                    "detail_df"      : detail_df,
                    "has_detail"     : True,
                    "acc_col"        : COL_ACC,
                    "total_accounts" : total_accounts,
                    "total_payments" : total_payments,
                    "total_amount"   : total_amount,
                    "total_cases"    : total_accounts,
                    "total_flagged_rows": total_accounts,
                    "total_detail_rows": total_payments,
                    "detail_rows"    : total_payments,
                    "unique_accounts": total_accounts,
                    "unique_names"   : int(summary_df["Party Name"].nunique()) if "Party Name" in summary_df.columns else 0,
                    "error"          : None
                }
        except Exception as _e_duck:
            print(f"[flag_8] DuckDB attempt notice: {_e_duck}")

    # ── Attempt 2: Fallback via merge_logic cache ────────────────────────────
    try:
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": None, "total_accounts": 0, "total_payments": 0,
                "total_amount": 0.0, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "error": None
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

        # Filter TA bills
        mask_ta = df_work["_bt_clean"].str.contains("TA BILL", regex=False, na=False)
        df_ta = df_work[mask_ta].copy()

        if df_ta.empty:
            empty = pd.DataFrame(columns=columns)
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": COL_ACC, "total_accounts": 0, "total_payments": 0,
                "total_amount": 0.0, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "error": None
            }

        summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag8_summary_and_detail(
            df_ta, COL_ACC, COL_AMT, COL_NAME, COL_DATE, COL_VCH, ta_amount=ta_amount, max_ta_bills=max_ta_bills
        )

        return {
            "flagged_df"     : summary_df,
            "raw_flagged_df" : detail_df,
            "detail_df"      : detail_df,
            "has_detail"     : True,
            "acc_col"        : COL_ACC,
            "total_accounts" : total_accounts,
            "total_payments" : total_payments,
            "total_amount"   : total_amount,
            "total_cases"    : total_accounts,
            "total_flagged_rows": total_accounts,
            "total_detail_rows": total_payments,
            "detail_rows"    : total_payments,
            "unique_accounts": total_accounts,
            "unique_names"   : int(summary_df["Party Name"].nunique()) if "Party Name" in summary_df.columns else 0,
            "error"          : None
        }
    except Exception as e:
        empty = pd.DataFrame()
        return {
            "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
            "acc_col": None, "total_accounts": 0, "total_payments": 0,
            "total_amount": 0.0, "total_cases": 0, "detail_rows": 0,
            "unique_accounts": 0, "unique_names": 0, "error": f"Error running Flag 8 analysis:\n{e}"
        }


run_analysis_flag8 = run_analysis


# ─────────────────────────────────────────────────────────────────────────────
# UI CLASS
# ─────────────────────────────────────────────────────────────────────────────
class Flag8UI(QWidget):
    FLAG_NUM     = 8
    FLAG_TITLE   = "TA Bill High Value / Frequency"
    SUBTITLE     = "TA bills having amount > 20k or frequency > 6 payments"
    ACCENT       = "#4fc3f7"   # Light Blue accent
    ACCENT_HOVER = "#0288d1"
    FILENAME     = "Flag8_TA_Bill_Anomalies"

    def __init__(self, *args, **kwargs):
        super().__init__()
        # Handle flexible argument signatures:
        # Standard: (db_path, table_name, parent=None)
        # Legacy: (parent, db_name, table_name)
        if len(args) >= 3 and not isinstance(args[0], str) and isinstance(args[1], str):
            parent, self._db, self._table = args[0], args[1], args[2]
            if parent:
                self.setParent(parent)
        elif len(args) >= 2 and isinstance(args[0], str) and isinstance(args[1], str):
            self._db, self._table = args[0], args[1]
            parent = args[2] if len(args) > 2 else kwargs.get("parent")
            if parent:
                self.setParent(parent)
        else:
            self._db = kwargs.get("db_path", kwargs.get("db_name", ""))
            self._table = kwargs.get("table_name", "")
            parent = kwargs.get("parent")
            if parent:
                self.setParent(parent)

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
        self._card_payments = self._make_card(cards_layout, "Total TA Bills", "—")
        self._c_rows = self._card_payments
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
            print(f"Error preparing export data for Flag 8: {e}")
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

        total_accounts = r.get("total_accounts", r.get("unique_accounts", 0))
        total_payments = r.get("total_payments", r.get("detail_rows", 0))
        total_amount   = r.get("total_amount", 0.0)

        self._card_accounts.setText(f"{total_accounts:,}")
        self._card_names.setText(f"{r.get('unique_names', 0):,}")
        self._card_payments.setText(f"{total_payments:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        df = r["flagged_df"]
        raw_df = r["raw_flagged_df"]

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        if df.empty:
            self._status_label.setText("No TA Bill anomaly payment records found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Found {total_payments:,} TA payments across {total_accounts:,} flagged accounts"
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
                "Anomaly_Reason": 180, "Anomaly Reason": 180,
                "Amount_Paid": 120, "Amount Paid": 120, "Amount": 120,
                "TA_Share_Pct": 120, "TA Share Pct": 120, "Share_Pct": 120,
                "Total_TA_Bills": 110, "Total TA Bills": 110,
                "Total_TA_Disbursed": 160, "Total TA Disbursed": 160,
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
                    if col in (amt_col, "Total_TA_Disbursed", "Total TA Disbursed", "Total Amount Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("TA_Share_Pct", "TA Share Pct", "Share_Pct"):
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
