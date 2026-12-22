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
import indic_name_normalizer


# ─────────────────────────────────────────────────────────────────────────────
# SUMMARY & DETAIL BUILDER
# ─────────────────────────────────────────────────────────────────────────────
def _build_flag7_summary_and_detail(df_work, COL_ACC, COL_BT, COL_AMT, COL_NAME=None, COL_DATE=None, COL_VCH=None):
    if df_work is None or df_work.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    df_cleaned = df_work.copy()
    if "_acc_norm" not in df_cleaned.columns:
        df_cleaned["_acc_norm"] = df_cleaned[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    if "_amt_clean" not in df_cleaned.columns:
        df_cleaned["_amt_clean"] = pd.to_numeric(df_cleaned[COL_AMT], errors="coerce").fillna(0)

    # Ensure Party_Name is explicitly retained
    if "Party_Name" not in df_cleaned.columns:
        if COL_NAME and COL_NAME in df_cleaned.columns:
            df_cleaned["Party_Name"] = df_cleaned[COL_NAME]
        else:
            df_cleaned["Party_Name"] = ""

    df_cleaned["_acc_clean"] = df_cleaned["_acc_norm"]

    summary_records = []
    for acc, grp in df_cleaned.groupby("_acc_norm", sort=False):
        tot_amt = round(float(grp["_amt_clean"].sum()), 2)
        tot_bills = len(grp)

        name_col_to_use = "Party_Name" if "Party_Name" in grp.columns else (COL_NAME if COL_NAME in grp.columns else None)
        name_counts = grp[name_col_to_use].fillna("").astype(str).str.strip().value_counts().to_dict() if name_col_to_use else {}
        name_counts = {k: v for k, v in name_counts.items() if k}

        if name_counts:
            c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts)
            cl_by_id = {cl["cluster_id"]: cl for cl in c_res.get("clusters", [])}
            name_to_cl = c_res.get("name_to_cluster", {})
            primary_cl = max(
                c_res.get("clusters", [{"cluster_id": 1, "canonical_name": "", "tx_count": 1}]),
                key=lambda x: x.get("tx_count", 1)
            )
            primary_cid = primary_cl["cluster_id"]
            primary_canonical = primary_cl["canonical_name"]
        else:
            c_res = {"is_deviation": False, "max_deviation": 0.0}
            cl_by_id = {}
            name_to_cl = {}
            primary_cid = 1
            primary_canonical = ""

        party_iterator = grp.groupby(name_col_to_use) if name_col_to_use else [("", grp)]
        for p_name, p_rows in party_iterator:
            p_name_str = str(p_name).strip()
            tx_cnt = len(p_rows)
            p_tot_amt = round(float(p_rows["_amt_clean"].sum()), 2)
            share_pct = round((p_tot_amt / tot_amt) * 100.0, 2) if tot_amt > 0 else 0.0

            cid = name_to_cl.get(p_name_str, 1)
            cl_info = cl_by_id.get(cid, {})
            canonical_name = cl_info.get("canonical_name", p_name_str)

            if cid == primary_cid:
                dev = 0.0
            else:
                dev = c_res.get("max_deviation", 80.0)

            best_idx = p_rows["_amt_clean"].idxmax()
            exemplar = p_rows.loc[best_idx].to_dict()

            rep = exemplar.copy()
            rep["Account Number"] = grp[COL_ACC].iloc[0]
            rep["Party Name"] = p_name_str
            # Drop synonymous keys to avoid duplication
            rep.pop("Account_Number", None)
            rep.pop("Party_Name", None)
            rep["Deviation"] = f"{dev:.2f}%"
            rep["Party_Share_Pct"] = f"{share_pct:.2f}%"
            rep["Tx_Count"] = tx_cnt
            rep["Amount_Paid"] = exemplar.get(COL_AMT, 0)
            rep["Name_Total_Amount"] = p_tot_amt
            rep["Beneficiary_Cluster"] = canonical_name
            rep["Number_of_GPF_Bills"] = tot_bills
            rep["Total_Amount_Paid"] = tot_amt
            rep["_dev_num"] = dev
            rep["_share_num"] = share_pct
            rep["_acc_norm"] = acc
            rep["_key"] = acc + "||" + p_name_str

            summary_records.append(rep)

    summary_df = pd.DataFrame(summary_records)
    if summary_df.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0.0

    # Sort summary:
    # Across accounts: Total_Amount_Paid desc, Account Number asc
    # Within account: Primary baseline anchor (_dev_num asc) on Row 1, then Tx_Count desc, Name_Total_Amount desc
    summary_df = summary_df.sort_values(
        by=["Total_Amount_Paid", "Account Number", "_dev_num", "Tx_Count", "Name_Total_Amount"],
        ascending=[False, True, True, False, False]
    ).reset_index(drop=True)

    flagged_keys = set(summary_df["_key"].unique())

    primary_cols = [
        "Account Number", "Party Name", "Amount_Paid", "Tx_Count", "Deviation",
        "Party_Share_Pct", "Name_Total_Amount", "Beneficiary_Cluster",
        "Number_of_GPF_Bills", "Total_Amount_Paid"
    ]
    if COL_DATE and COL_DATE in summary_df.columns:
        primary_cols.append(COL_DATE)
    if COL_VCH and COL_VCH in summary_df.columns:
        primary_cols.append(COL_VCH)

    all_cols = list(summary_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    for c in all_cols:
        if str(c).startswith("_") and c not in ordered_cols:
            ordered_cols.append(c)
    summary_df = summary_df[ordered_cols]

    # Populate DDO_Code and DDO_Name if missing
    import ddo_helper
    if "DDO_Code" not in summary_df.columns or summary_df["DDO_Code"].isna().all():
        src_c = next((c for c in summary_df.columns if "source" in str(c).lower()), None)
        if src_c:
            summary_df["DDO_Code"] = summary_df[src_c].apply(ddo_helper.extract_ddo_code)
            summary_df["DDO_Name"] = summary_df["DDO_Code"].apply(ddo_helper.get_ddo_name)

    # Build detail_df
    df_cleaned["_key"] = df_cleaned["_acc_norm"] + "||" + df_cleaned["Party_Name"].astype(str).str.strip()
    detail_df = df_cleaned[df_cleaned["_key"].isin(flagged_keys)].copy()
    acc_order = {acc: i for i, acc in enumerate(summary_df["Account Number"].astype(str).str.strip().unique())}
    detail_df["_sort_rank"] = detail_df[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    if "DDO_Code" not in detail_df.columns or detail_df["DDO_Code"].isna().all():
        src_c = next((c for c in detail_df.columns if "source" in str(c).lower()), None)
        if src_c:
            detail_df["DDO_Code"] = detail_df[src_c].apply(ddo_helper.extract_ddo_code)
            detail_df["DDO_Name"] = detail_df["DDO_Code"].apply(ddo_helper.get_ddo_name)

    if COL_DATE and COL_DATE in detail_df.columns:
        detail_df["_dt_sort"] = merge_logic.fast_vectorized_date_parse(detail_df[COL_DATE])
        detail_df = detail_df.sort_values(by=["_sort_rank", "_dt_sort"], ascending=[True, True]).drop(columns=["_sort_rank", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = detail_df.sort_values(by=["_sort_rank"], ascending=[True]).drop(columns=["_sort_rank"], errors="ignore").reset_index(drop=True)

    total_accounts = int(summary_df["Account Number"].nunique())
    total_payments = len(detail_df)
    total_amount = round(float(pd.to_numeric(detail_df[COL_AMT], errors="coerce").fillna(0).sum()), 2)

    return summary_df, detail_df, total_accounts, total_payments, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION  (pure logic, no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis_flag7(db_name: str, table_name: str) -> dict:
    min_gpf_bills = settings_manager.get_setting("flag_7", "min_gpf_bills")
    try:
        min_gpf_bills = int(min_gpf_bills) if min_gpf_bills not in (None, "") else 2
    except (ValueError, TypeError):
        min_gpf_bills = 2

    # ── Attempt 1: High-Speed DuckDB Execution directly on disk ──────────────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb
            import exclusion_helper

            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE, READ_ONLY);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_columns(table_cols)
            if cols and "account" in cols and "bill_type" in cols and "amount" in cols:
                COL_ACC  = cols["account"]
                COL_BT   = cols["bill_type"]
                COL_AMT  = cols["amount"]
                COL_NAME = cols.get("name", "Party_Name")
                COL_DATE = cols.get("date", "Date_Of_Payment")
                COL_VCH  = cols.get("voucher", "Voucher_Number")

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                acc_clean_expr = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                amt_clean_expr = exclusion_helper.duck_clean_amount_expr(COL_AMT)
                sql_cand = f"""
                CREATE TEMP TABLE gpf_rows AS
                SELECT 
                    *,
                    {acc_clean_expr} AS _acc_norm,
                    {amt_clean_expr} AS _amt_clean
                FROM sqldb."{table_name}"
                WHERE "{COL_BT}" ILIKE '%DPF/GPF%'
                  AND "{COL_ACC}" IS NOT NULL
                  AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                  AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  {excl_filter};

                CREATE TEMP TABLE flagged_accs AS
                SELECT _acc_norm
                FROM gpf_rows
                GROUP BY _acc_norm
                HAVING count(*) >= {min_gpf_bills};
                """
                con.execute(sql_cand)

                flag_count = con.execute("SELECT count(*) FROM flagged_accs;").fetchone()[0]
                if flag_count == 0:
                    con.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df"     : empty,
                        "raw_flagged_df" : empty,
                        "detail_df"      : empty,
                        "acc_col"        : COL_ACC,
                        "total_cases"    : 0,
                        "detail_rows"    : 0,
                        "unique_accounts": 0,
                        "unique_names"   : 0,
                        "total_accounts" : 0,
                        "total_payments" : 0,
                        "total_amount"   : 0.0,
                        "error"          : None,
                    }

                sql_det = f"""
                SELECT g.*
                FROM gpf_rows g
                JOIN flagged_accs f ON g._acc_norm = f._acc_norm;
                """
                df_work = con.execute(sql_det).df()
                con.close()

                summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag7_summary_and_detail(
                    df_work, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, COL_VCH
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
                    "error"          : None,
                }
        except Exception as ex:
            import logging
            logging.getLogger("POL_Analyser").warning(f"[Flag 7] DuckDB engine fallback to pandas: {ex}")

    # ── Attempt 2: In-Memory Pandas Fallback ──────────────────────────────────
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

        gpf_mask = df[COL_BT].astype(str).str.contains("DPF/GPF", case=False, na=False)
        df_gpf = df[gpf_mask].copy()

        if df_gpf.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": COL_ACC, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
                "total_payments": 0, "total_amount": 0.0, "error": None
            }

        df_gpf["_acc_norm"] = df_gpf[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_gpf["_amt_clean"] = pd.to_numeric(df_gpf[COL_AMT], errors="coerce").fillna(0)

        gpf_counts = df_gpf.groupby("_acc_norm").size()
        flagged_accs = set(gpf_counts[gpf_counts >= min_gpf_bills].index)

        if not flagged_accs:
            empty = pd.DataFrame()
            return {
                "flagged_df": empty, "raw_flagged_df": empty, "detail_df": empty,
                "acc_col": COL_ACC, "total_cases": 0, "detail_rows": 0,
                "unique_accounts": 0, "unique_names": 0, "total_accounts": 0,
                "total_payments": 0, "total_amount": 0.0, "error": None
            }

        df_work = df_gpf[df_gpf["_acc_norm"].isin(flagged_accs)].copy()
        summary_df, detail_df, total_accounts, total_payments, total_amount = _build_flag7_summary_and_detail(
            df_work, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, COL_VCH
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
            "total_payments": 0, "total_amount": 0.0, "error": f"Error during in-memory analysis:\n{e}"
        }


run_analysis = run_analysis_flag7


# ─────────────────────────────────────────────────────────────────────────────
# UI CLASS
# ─────────────────────────────────────────────────────────────────────────────
class Flag7UI(QWidget):
    FLAG_NUM = 7
    FLAG_TITLE   = "Multiple DPF/GPF Bills – Same Account"
    SUBTITLE     = "Account received multiple DPF/GPF payments — potential duplicate GPF withdrawal or multi-person diversion"
    ACCENT       = "#4fc3f7"    # light blue
    ACCENT_HOVER = "#0288d1"
    FILENAME     = "Flag7_Multiple_DPF_GPF"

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

        self._card_accounts = self._make_card(cards_layout, "Flagged Accounts", "—")
        self._c_accs = self._card_accounts
        self._card_names = self._make_card(cards_layout, "Beneficiaries Involved", "—")
        self._c_names = self._card_names
        self._card_payments = self._make_card(cards_layout, "Total GPF Payments", "—")
        self._c_rows = self._card_payments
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
            print(f"Error preparing export data for Flag 7: {e}")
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

        self._analysis_worker = AnalysisWorker(lambda: run_analysis_flag7(self._db, self._table))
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
        self._card_payments.setText(f"{total_payments:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        df = r["flagged_df"]
        raw_df = r["raw_flagged_df"]

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        if df.empty:
            self._status_label.setText("No suspicious accounts with multiple DPF/GPF payments found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        status_text = f"Found {total_payments:,} DPF/GPF bill payments across {total_cases:,} payee groups in {total_accounts:,} accounts"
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
                "Deviation": 95,
                "Party_Share_Pct": 115, "Party Share Pct": 115,
                "Tx_Count": 90, "Tx Count": 90,
                "Amount_Paid": 115, "Amount Paid": 115, "Amount": 115,
                "Name_Total_Amount": 140, "Name Total Amount": 140,
                "Beneficiary_Cluster": 180, "Beneficiary Cluster": 180,
                "Number_of_GPF_Bills": 130, "Number of GPF Bills": 130,
                "Total_Amount_Paid": 140, "Total Amount Paid": 140,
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
                    if col in (amt_col, "Name_Total_Amount", "Name Total Amount", "Total_Amount_Paid", "Total Amount Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col in ("Deviation", "Party_Share_Pct", "Party Share Pct", "Share_Pct"):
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
