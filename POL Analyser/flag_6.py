# -*- coding: utf-8 -*-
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
def _build_flag6_summary_and_detail(df_flagged_all, COL_ACC, COL_BT, COL_AMT, COL_NAME=None, COL_DATE=None, COL_VCH=None, ranges_list=None):
    if df_flagged_all is None or df_flagged_all.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    if not ranges_list:
        ranges_str = settings_manager.get_setting("flag_6", "ranges") or "19600-20000,49000-50000,245000-250000"
        ranges_list = []
        for r_part in ranges_str.split(","):
            parts = r_part.strip().split("-")
            if len(parts) == 2:
                try:
                    low = float(parts[0])
                    high = float(parts[1])
                    lbl = f"₹{merge_logic.format_indian_currency(low)} - ₹{merge_logic.format_indian_currency(high)}"
                    ranges_list.append((low, high, lbl))
                except Exception:
                    pass

    df_work = df_flagged_all.copy()
    if "_acc_norm" not in df_work.columns:
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    if "_amt_clean" not in df_work.columns:
        df_work["_amt_clean"] = pd.to_numeric(df_work[COL_AMT], errors="coerce").fillna(0)

    # Ensure Party_Name is explicitly retained
    if "Party_Name" not in df_work.columns:
        if COL_NAME and COL_NAME in df_work.columns:
            df_work["Party_Name"] = df_work[COL_NAME]
        else:
            df_work["Party_Name"] = ""

    def get_bracket(amt):
        for low, high, lbl in ranges_list:
            if low < amt < high:
                return lbl
        return "Other"

    df_work["_bracket_name"] = df_work["_amt_clean"].apply(get_bracket)
    df_work = df_work[df_work["_bracket_name"] != "Other"].copy()
    if df_work.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    df_work["_key"] = df_work["_acc_norm"] + "||" + df_work["_bracket_name"]
    df_work["_acc_clean"] = df_work["_acc_norm"]

    # Fast vectorized aggregation per (account, bracket)
    m_agg = df_work.groupby(["_acc_norm", "_bracket_name"]).agg(
        Tx_Count=("_amt_clean", "count"),
        Bracket_Total_Amount=("_amt_clean", "sum"),
        _best_idx=("_amt_clean", "idxmax")
    ).reset_index()

    acc_totals = df_work.groupby("_acc_norm")["_amt_clean"].sum().to_dict()
    acc_tx_cnts = df_work.groupby("_acc_norm")["_amt_clean"].count().to_dict()

    summary_df = df_work.loc[m_agg["_best_idx"]].copy().reset_index(drop=True)
    m_agg = m_agg.reset_index(drop=True)

    summary_df["Account Number"] = summary_df[COL_ACC]
    summary_df["Party Name"] = summary_df["Party_Name"]
    summary_df["Threshold_Bracket"] = m_agg["_bracket_name"]
    summary_df["Tx_Count"] = m_agg["Tx_Count"]
    summary_df["Bracket_Total_Amount"] = m_agg["Bracket_Total_Amount"].round(2)
    summary_df["Total_Split_Bills"] = summary_df["_acc_norm"].map(acc_tx_cnts)
    summary_df["Total_Account_Disbursed"] = summary_df["_acc_norm"].map(acc_totals).round(2)
    summary_df["Bracket_Share_Pct"] = (
        summary_df["Bracket_Total_Amount"] / summary_df["Total_Account_Disbursed"] * 100.0
    ).round(2).apply(lambda s: f"{s:.2f}%")
    summary_df["_key"] = summary_df["_acc_norm"] + "||" + summary_df["Threshold_Bracket"]

    # Sort summary:
    # Priority 1: Accounts with highest Total_Split_Bills descending
    # Priority 2: Accounts with highest Total_Account_Disbursed descending
    # Priority 3: Account Number ascending
    # Within account: Tx_Count descending, Bracket_Total_Amount descending
    summary_df = summary_df.sort_values(
        by=["Total_Split_Bills", "Total_Account_Disbursed", "Account Number", "Tx_Count", "Bracket_Total_Amount"],
        ascending=[False, False, True, False, False]
    ).reset_index(drop=True)

    flagged_keys = set(summary_df["_key"].unique())

    # Order visible summary columns
    primary_cols = [
        "Account Number", "Party Name", "Threshold_Bracket", "Bracket_Share_Pct",
        "Tx_Count", "Bracket_Total_Amount", COL_AMT
    ]
    if COL_VCH and COL_VCH in summary_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in summary_df.columns:
        primary_cols.append(COL_DATE)
    primary_cols.extend(["Total_Split_Bills", "Total_Account_Disbursed"])

    all_cols = list(summary_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    for c in all_cols:
        if str(c).startswith("_") and c not in ordered_cols:
            ordered_cols.append(c)
    summary_df = summary_df[ordered_cols]

    # Build detail_df
    detail_df = df_work[df_work["_key"].isin(flagged_keys)].copy()
    acc_order = {acc: i for i, acc in enumerate(summary_df["Account Number"].astype(str).str.strip().unique())}
    detail_df["_sort_rank"] = detail_df[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    if COL_DATE and COL_DATE in detail_df.columns:
        detail_df["_dt_sort"] = merge_logic.fast_vectorized_date_parse(detail_df[COL_DATE])
        detail_df = detail_df.sort_values(by=["_sort_rank", "_bracket_name", "_dt_sort"], ascending=[True, True, True]).drop(columns=["_sort_rank", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = detail_df.sort_values(by=["_sort_rank", "_bracket_name"], ascending=[True, True]).drop(columns=["_sort_rank"], errors="ignore").reset_index(drop=True)

    total_accounts = int(summary_df["Account Number"].nunique())
    total_payments = len(detail_df)
    total_amount = round(float(pd.to_numeric(detail_df[COL_AMT], errors="coerce").fillna(0).sum()), 2)

    return summary_df, detail_df, total_accounts, total_payments, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# PURE ANALYSIS FUNCTION  (no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis_flag6(db_name: str, table_name: str) -> dict:
    ranges_str = settings_manager.get_setting("flag_6", "ranges") or "19600-20000,49000-50000,245000-250000"
    ranges_list = []
    for r_part in ranges_str.split(","):
        parts = r_part.strip().split("-")
        if len(parts) == 2:
            try:
                low = float(parts[0])
                high = float(parts[1])
                lbl = f"₹{merge_logic.format_indian_currency(low)} - ₹{merge_logic.format_indian_currency(high)}"
                ranges_list.append((low, high, lbl))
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

                amt_clean_expr = exclusion_helper.duck_clean_amount_expr(COL_AMT)
                acc_clean_expr = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                range_conds = []
                for low, high, _ in ranges_list:
                    range_conds.append(f"({amt_clean_expr} > {low} AND {amt_clean_expr} < {high})")
                range_clause = " OR ".join(range_conds) if range_conds else "1=0"

                fast_sql = f"""
                SELECT *,
                       {acc_clean_expr} AS _acc_norm,
                       {amt_clean_expr} AS _amt_clean
                FROM sqldb."{table_name}"
                WHERE UPPER(TRIM(CAST("{COL_BT}" AS VARCHAR))) = 'FVC BILL'
                  AND ({range_clause})
                  {excl_filter};
                """
                df_flagged_all = con.execute(fast_sql).df()
                con.close()

                summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag6_summary_and_detail(
                    df_flagged_all, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, COL_VCH, ranges_list
                )

                return {
                    "flagged_df"     : summary_df,
                    "raw_flagged_df" : detail_df,
                    "detail_df"      : detail_df,
                    "acc_col"        : COL_ACC,
                    "total_cases"    : len(summary_df),
                    "detail_rows"    : len(detail_df),
                    "unique_accounts": total_accounts,
                    "unique_names"   : int(summary_df["Party Name"].nunique()) if "Party Name" in summary_df.columns else 0,
                    "total_accounts" : total_accounts,
                    "total_payments" : total_payments,
                    "total_amount"   : total_amount,
                    "error"          : None
                }
        except Exception as _e_duck:
            print(f"[flag_6] DuckDB attempt notice: {_e_duck}")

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
            return {"error": f"Required columns not found: {missing}.\nPlease ensure Bill_Type is available."}

        COL_ACC  = cols["account"]
        COL_BT   = cols["bill_type"]
        COL_AMT  = cols["amount"]
        COL_NAME = cols.get("name", "Party_Name")
        COL_DATE = cols.get("date", "Date_Of_Payment")
        COL_VCH  = cols.get("voucher", "Voucher_Number")

        # Apply party exclusions
        df = exclusion_helper.filter_dataframe_exclusions(df, COL_ACC, COL_NAME)

        # 1. Filter by Bill Type: exactly "FVC Bill"
        mask_bt = df[COL_BT].astype(str).str.strip().str.upper() == "FVC BILL"

        # 2. Filter by Amount ranges
        amt_series = pd.to_numeric(df[COL_AMT], errors="coerce").fillna(0)
        mask_amt = pd.Series(False, index=df.index)
        for low, high, _ in ranges_list:
            mask_amt |= ((amt_series > low) & (amt_series < high))

        df_flagged_all = df[mask_bt & mask_amt].copy()

        summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag6_summary_and_detail(
            df_flagged_all, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, COL_VCH, ranges_list
        )

        return {
            "flagged_df"     : summary_df,
            "raw_flagged_df" : detail_df,
            "detail_df"      : detail_df,
            "acc_col"        : COL_ACC,
            "total_cases"    : len(summary_df),
            "detail_rows"    : len(detail_df),
            "unique_accounts": total_accounts,
            "unique_names"   : int(summary_df["Party Name"].nunique()) if "Party Name" in summary_df.columns else 0,
            "total_accounts" : total_accounts,
            "total_payments" : total_payments,
            "total_amount"   : total_amount,
            "error"          : None
        }
    except Exception as e:
        empty = pd.DataFrame()
        return {
            "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
            "acc_col": None, "total_cases": 0, "detail_rows": 0,
            "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
            "total_payments": 0, "total_amount": 0.0, "error": f"Error running Flag 6 analysis:\n{e}"
        }


run_analysis = run_analysis_flag6


# ─────────────────────────────────────────────────────────────────────────────
# UI CLASS
# ─────────────────────────────────────────────────────────────────────────────
class Flag6UI(QWidget):
    FLAG_NUM = 6
    FLAG_TITLE   = "Splitting of Bills"
    SUBTITLE     = "Potential splitting of bills below statutory thresholds (19.6k-20k, 49k-50k, 245k-250k)"
    ACCENT       = "#ffb74d"   # orange accent
    ACCENT_HOVER = "#ffa726"
    FILENAME     = "Flag6_Splitting_of_Bills"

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
        self._c_accs = self._card_accounts
        self._card_names = self._make_card(cards_layout, "Unique Payees", "—")
        self._c_names = self._card_names
        self._card_cases = self._make_card(cards_layout, "Split Groups", "—")
        self._c_rows = self._card_cases
        self._card_amount = self._make_card(cards_layout, "Total Amount Paid (₹)", "—")
        self._c_amount = self._card_amount

        hdr.addLayout(cards_layout, stretch=1)

        # Buttons on the right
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

        # Bottom buttons (initially hidden)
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
            print(f"Error preparing export data for Flag 6: {e}")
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
            # Fallback vectorized full sync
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
            # Single-row high performance sync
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

        self._analysis_worker = AnalysisWorker(lambda: run_analysis_flag6(self._db, self._table))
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
            self._status_label.setText("No splitting of bills payment records found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Found {total_payments:,} split bill payments across {total_cases:,} threshold groups in {total_accounts:,} accounts"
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
                "Threshold_Bracket": 160, "Threshold Bracket": 160,
                "Bracket_Share_Pct": 120, "Bracket Share Pct": 120,
                "Tx_Count": 90, "Tx Count": 90,
                "Bracket_Total_Amount": 140, "Bracket Total Amount": 140,
                "Amount_Paid": 115, "Amount Paid": 115, "Amount": 115,
                "Total_Split_Bills": 120, "Total Split Bills": 120,
                "Total_Account_Disbursed": 150, "Total Account Disbursed": 150,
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
                    if col in (amt_col, "Bracket_Total_Amount", "Bracket Total Amount", "Total_Account_Disbursed", "Total Account Disbursed", "Total Amount Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("Bracket_Share_Pct", "Bracket Share Pct", "Share_Pct"):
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
            if "_key" in summary_df.columns and "_key" in raw_df.columns:
                active_keys = set(summary_df["_key"].dropna().unique())
                filtered_raw_df = raw_df[raw_df["_key"].isin(active_keys)].copy()
            else:
                active_accounts = summary_df["Account Number"].dropna().astype(str).str.strip().tolist()
                seen_accounts = set(active_accounts)
                filtered_raw_df = raw_df[raw_df["_acc_clean"].astype(str).str.strip().isin(seen_accounts)].copy()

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
                "Party Name"     : 180,
                "Account_Number" : 150,
                "Account Number" : 150,
                "Amount_Paid"    : 110,
                "Amount"         : 110,
                "IFSC_Code"      : 110,
                "Payment_Mode"   : 100,
                "Date_Of_Payment": 120,
                "Voucher Date"   : 120,
                "Source_File"    : 150,
            }

            widths = [_WIDTHS.get(col, 130) for col in cols]
            headers.insert(0, "")
            widths.insert(0, 45)

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            acc_col_name = "Account_Number" if "Account_Number" in cols else ("Account Number" if "Account Number" in cols else None)
            amt_col_name = "Amount_Paid" if "Amount_Paid" in cols else ("Amount Paid" if "Amount Paid" in cols else ("Amount" if "Amount" in cols else None))
            amount_col_idx = cols.index(amt_col_name) + 1 if amt_col_name in cols else None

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
                    if col in ("Amount_Paid", "Amount Paid", "Amount"):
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
                on_check_changed=self._on_check_changed,
                show_folder_icon="epay_only"
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)

            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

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
            flag_name = f"flag_{self.FLAG_NUM}"
            export_helper.open_epay_folder_for_row(self, row_data, flag_name)

    def _get_checked_rows(self):
        if not self._result or self._result.get("error"):
            return pd.DataFrame()
        raw_df = self._result.get("raw_flagged_df")
        summary_df = self._result.get("flagged_df")
        if raw_df is None or summary_df is None:
            return pd.DataFrame()

        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if not summary_df.empty and "_selected" in summary_df.columns:
            summary_df = summary_df[summary_df["_selected"] == True]

        if "_key" in summary_df.columns and "_key" in raw_df.columns:
            active_keys = set(summary_df["_key"].dropna().unique())
            filtered = raw_df[raw_df["_key"].isin(active_keys)].copy()
        else:
            acc_list = set(summary_df["Account Number"].dropna().astype(str).str.strip().unique())
            filtered = raw_df[raw_df["_acc_clean"].astype(str).str.strip().isin(acc_list)].copy()

        if "_selected" in filtered.columns:
            return filtered[filtered["_selected"] == True].copy()
        return filtered.copy()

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

        self._epay_worker.progress.connect(on_epay_progress)
        self._epay_worker.finished.connect(on_epay_finished)
        self._epay_worker.start()

    def _initiate_voucher_download(self):
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for Voucher Download.")
            return

        import downloader_service
        self._set_export_buttons_state(False)

        class VoucherWorker(QThread):
            progress = Signal(str, str)
            finished = Signal()

            def __init__(self, panel, df_data):
                super().__init__()
                self.panel = panel
                self.df_data = df_data

            def run(self):
                try:
                    downloader_service.download_vouchers(self.panel, self.df_data)
                except Exception as e:
                    print(f"Voucher download error: {e}")
                self.finished.emit()

        self._voucher_worker = VoucherWorker(self, df)

        def on_vch_progress(msg, color):
            self._status_label.setText(msg)
            self._status_label.setStyleSheet(f"color: {color}; font-size: 12px;")

        def on_vch_finished():
            self._set_export_buttons_state(True)
            if self._voucher_worker:
                self._voucher_worker.wait()
                self._voucher_worker = None

        self._voucher_worker.progress.connect(on_vch_progress)
        self._voucher_worker.finished.connect(on_vch_finished)
        self._voucher_worker.start()
