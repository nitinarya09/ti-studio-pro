# -*- coding: utf-8 -*-
import os
import merge_logic
import sqlite3
import pandas as pd
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QProgressBar, QTableView, QFrame, QMessageBox)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from flag_bill_type_base import PandasTableModel, AnalysisWorker, _resolve_columns
import export_helper
import sheet_filter



# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION  (pure logic, no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name: str, table_name: str) -> dict:
    """
    Loads the database (utilising in-memory cache), groups by unique Account_Number,
    counts the number of payments and sums the total amount paid, filters to keep only
    accounts with at least 2 payments, and returns a result dict:

        {
            "flagged_df"     : DataFrame  – one row per unique Account Number, sorted by Number of Payments desc
            "raw_flagged_df" : DataFrame  - all columns of original records corresponding to flagged accounts
            "acc_col"        : str        - the resolved account number column name
            "total_accounts" : int        – distinct accounts count (flagged)
            "total_payments" : int        – total payments of flagged accounts
            "total_amount"   : float      – total amount disbursed for flagged accounts
            "error"          : str | None
        }
    """
    import settings_manager
    min_payments = settings_manager.get_setting("flag_3", "min_payments") or 2
    try:
        min_payments = int(min_payments)
    except Exception:
        min_payments = 2

    # ── Attempt 1: High-Speed DuckDB Candidate Isolation & Grouping ───────────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import re
            import duckdb
            import sqlite3

            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            norm_map = {c.lower().replace(" ", "_").replace(".", ""): c for c in table_cols}

            acc_col = None
            for candidate in ["account_number", "accountnumber", "account_no", "acc_no", "acc_number"]:
                if candidate in norm_map:
                    acc_col = norm_map[candidate]
                    break

            amount_col = None
            for candidate in ["amount_paid", "amountpaid", "amount", "amt_paid"]:
                if candidate in norm_map:
                    amount_col = norm_map[candidate]
                    break

            party_col = None
            for candidate in ["party_name", "partyname", "name", "beneficiary_name"]:
                if candidate in norm_map:
                    party_col = norm_map[candidate]
                    break

            c_bt = norm_map.get("bill_type") or norm_map.get("billtype")
            filter_bill_type = settings_manager.get_setting("flag_3", "filter_bill_type") or settings_manager.get_setting("flag_3", "bill_type")
            exclude_bill_types = settings_manager.get_setting("flag_3", "exclude_bill_types")

            bt_filter = ""
            if c_bt:
                if filter_bill_type and str(filter_bill_type).strip() and str(filter_bill_type).strip().upper() != "ALL":
                    clean_bt = str(filter_bill_type).strip().replace("'", "''").upper()
                    bt_filter += f" AND upper(trim(CAST(\"{c_bt}\" AS VARCHAR))) LIKE '%{clean_bt}%'"
                if exclude_bill_types:
                    if isinstance(exclude_bill_types, str):
                        excl_items = [x.strip() for x in exclude_bill_types.split(",") if x.strip()]
                    else:
                        excl_items = [str(x).strip() for x in exclude_bill_types if str(x).strip()]
                    for item in excl_items:
                        clean_item = str(item).strip().replace("'", "''").upper()
                        if clean_item:
                            bt_filter += f" AND upper(CAST(\"{c_bt}\" AS VARCHAR)) NOT LIKE '%{clean_item}%'"

            if acc_col and amount_col:
                excl_filter = ""
                try:
                    excl_enabled = settings_manager.get_setting("global_exclusions", "enabled")
                    excl_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
                    clean_kws = [re.escape(str(k).strip()) for k in excl_kws if str(k).strip()]
                    if excl_enabled and clean_kws and party_col:
                        regex_pattern = "(?i)(" + "|".join(clean_kws) + ")"
                        excl_filter = f"""
                        AND regexp_replace(CAST("{acc_col}" AS VARCHAR), '[^0-9A-Za-z]+', '', 'g') NOT IN (
                            SELECT DISTINCT regexp_replace(CAST("{acc_col}" AS VARCHAR), '[^0-9A-Za-z]+', '', 'g')
                            FROM sqldb."{table_name}"
                            WHERE regexp_matches(CAST("{party_col}" AS VARCHAR), $${regex_pattern}$$)
                        )
                        """
                except Exception:
                    pass

                import exclusion_helper
                amt_expr = exclusion_helper.duck_clean_amount_expr(amount_col)
                acc_expr = exclusion_helper.duck_clean_acc_expr(acc_col)
                sqlite_acc_expr = exclusion_helper.sqlite_clean_acc_expr(f't."{acc_col}"')
                party_expr = f'mode("{party_col}")' if party_col else "''"

                # 1. Directly create/replace flag_3_summary table in SQLite database via DuckDB
                summary_sql = f"""
                    CREATE OR REPLACE TABLE sqldb.flag_3_summary AS
                    SELECT 
                        ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, ROUND(SUM(COALESCE({amt_expr}, 0.0)), 2) DESC) AS _rank,
                        FIRST(CAST("{acc_col}" AS VARCHAR)) AS "Account Number",
                        {party_expr} AS "Party Name",
                        COUNT(*) AS "Total Payments",
                        ROUND(SUM(COALESCE({amt_expr}, 0.0)), 2) AS "Total Amount Paid",
                        {acc_expr} AS _acc_norm
                    FROM sqldb."{table_name}"
                    WHERE "{acc_col}" IS NOT NULL 
                      AND length({acc_expr}) >= 4
                      AND upper({acc_expr}) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      {bt_filter}
                      {excl_filter}
                    GROUP BY {acc_expr}
                    HAVING COUNT(*) >= {min_payments}
                    ORDER BY "Total Payments" DESC, "Total Amount Paid" DESC;
                """
                con.execute(summary_sql)

                # Fetch summary DataFrame into memory (compact: 91k rows, ~4MB)
                summary_df = con.execute('SELECT * FROM sqldb.flag_3_summary;').df()
                con.close()

                if summary_df is not None and not summary_df.empty:
                    # Index summary table on Account Number and _rank, and create zero-disk SQLite VIEW for detail rows ordered by rank
                    conn_sq = sqlite3.connect(db_name, timeout=30.0)
                    cur_sq = conn_sq.cursor()
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_3_summary_acc" ON "flag_3_summary"("Account Number");')
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_3_summary_acc_norm" ON "flag_3_summary"("_acc_norm");')
                    cur_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_3_summary_rank" ON "flag_3_summary"("_rank");')
                    row_det = cur_sq.execute("SELECT type FROM sqlite_master WHERE name='flag_3_detail'").fetchone()
                    if row_det:
                        cur_sq.execute(f"DROP {row_det[0].upper()} IF EXISTS 'flag_3_detail'")
                    
                    bt_join_filter = ""
                    if c_bt:
                        if filter_bill_type and str(filter_bill_type).strip() and str(filter_bill_type).strip().upper() != "ALL":
                            clean_bt = str(filter_bill_type).strip().replace("'", "''").upper()
                            bt_join_filter += f" AND UPPER(TRIM(CAST(t.\"{c_bt}\" AS VARCHAR))) LIKE '%{clean_bt}%'"
                        if exclude_bill_types:
                            if isinstance(exclude_bill_types, str):
                                excl_items = [x.strip() for x in exclude_bill_types.split(",") if x.strip()]
                            else:
                                excl_items = [str(x).strip() for x in exclude_bill_types if str(x).strip()]
                            for item in excl_items:
                                clean_item = str(item).strip().replace("'", "''").upper()
                                if clean_item:
                                    bt_join_filter += f" AND UPPER(CAST(t.\"{c_bt}\" AS VARCHAR)) NOT LIKE '%{clean_item}%'"

                    cur_sq.execute(f'''
                        CREATE VIEW "flag_3_detail" AS
                        SELECT t.rowid AS rowid, t.*
                        FROM "flag_3_summary" s
                        JOIN "{table_name}" t
                          ON (t."{acc_col}" = s."Account Number" OR {sqlite_acc_expr} = s."_acc_norm")
                        WHERE 1=1 {bt_join_filter}
                        ORDER BY s."_rank" ASC, t.rowid ASC;
                    ''')
                    conn_sq.commit()
                    conn_sq.close()

                    total_accounts = len(summary_df)
                    total_payments = int(summary_df["Total Payments"].sum())
                    total_amount = round(float(summary_df["Total Amount Paid"].sum()), 2)

                    return {
                        "flagged_df"        : summary_df,
                        "raw_flagged_df"    : None,
                        "detail_df"         : None,
                        "acc_col"           : acc_col,
                        "total_accounts"    : total_accounts,
                        "total_payments"    : total_payments,
                        "total_amount"      : total_amount,
                        "total_cases"       : total_accounts,
                        "unique_accounts"   : total_accounts,
                        "n_groups"          : total_accounts,
                        "has_detail"        : True,
                        "total_detail_rows" : total_payments,
                        "error"             : None,
                    }
                else:
                    conn_sq = sqlite3.connect(db_name, timeout=30.0)
                    cur_sq = conn_sq.cursor()
                    row_det = cur_sq.execute("SELECT type FROM sqlite_master WHERE name='flag_3_detail'").fetchone()
                    if row_det:
                        cur_sq.execute(f"DROP {row_det[0].upper()} IF EXISTS 'flag_3_detail'")
                    conn_sq.commit()
                    conn_sq.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df"        : empty,
                        "raw_flagged_df"    : empty,
                        "detail_df"         : empty,
                        "acc_col"           : acc_col,
                        "total_accounts"    : 0,
                        "total_payments"    : 0,
                        "total_amount"      : 0.0,
                        "total_cases"       : 0,
                        "unique_accounts"   : 0,
                        "n_groups"          : 0,
                        "has_detail"        : False,
                        "total_detail_rows" : 0,
                        "error"             : None,
                    }
        except Exception as e_duck:
            print(f"[Flag 3] DuckDB accelerated path fallback: {e_duck}")

    # ── Attempt 2: In-Memory Pandas Fallback ──────────────────────────────────
    try:
        df = merge_logic.get_cached_df(db_name, table_name, apply_exclusions=True)
        if df is None or df.empty:
            return {
                "flagged_df"        : pd.DataFrame(),
                "raw_flagged_df"    : pd.DataFrame(),
                "acc_col"           : None,
                "total_accounts"    : 0,
                "total_payments"    : 0,
                "total_amount"      : 0.0,
                "total_cases"       : 0,
                "unique_accounts"   : 0,
                "n_groups"          : 0,
                "has_detail"        : False,
                "total_detail_rows" : 0,
                "error"             : None,
            }

        columns = list(df.columns)
        norm_map = {c.lower().replace(" ", "_").replace(".", ""): c for c in columns}
        
        acc_col = None
        for candidate in ["account_number", "accountnumber", "account_no", "acc_no", "acc_number"]:
            if candidate in norm_map:
                acc_col = norm_map[candidate]
                break
                
        amount_col = None
        for candidate in ["amount_paid", "amountpaid", "amount", "amt_paid"]:
            if candidate in norm_map:
                amount_col = norm_map[candidate]
                break

        party_col = None
        for candidate in ["party_name", "partyname", "name", "beneficiary_name"]:
            if candidate in norm_map:
                party_col = norm_map[candidate]
                break

        if acc_col is None or amount_col is None:
            return {
                "flagged_df"        : pd.DataFrame(),
                "raw_flagged_df"    : pd.DataFrame(),
                "acc_col"           : None,
                "total_accounts"    : 0,
                "total_payments"    : 0,
                "total_amount"      : 0.0,
                "total_cases"       : 0,
                "unique_accounts"   : 0,
                "n_groups"          : 0,
                "has_detail"        : False,
                "total_detail_rows" : 0,
                "error"             : "Required columns (Account Number, Amount Paid) not found in the database.",
            }

        df_work = df.copy()
        df_work["_acc_clean"] = df_work[acc_col].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        invalid_accs = {'', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-'}
        df_work = df_work[~df_work["_acc_clean"].isin(invalid_accs) & (df_work["_acc_clean"].str.len() >= 4)]

        counts = df_work.groupby("_acc_clean")[acc_col].count()
        cand_accs = set(counts[counts >= min_payments].index)

        if not cand_accs:
            empty = pd.DataFrame()
            return {
                "flagged_df"        : empty,
                "raw_flagged_df"    : empty,
                "detail_df"         : empty,
                "acc_col"           : acc_col,
                "total_accounts"    : 0,
                "total_payments"    : 0,
                "total_amount"      : 0.0,
                "total_cases"       : 0,
                "unique_accounts"   : 0,
                "n_groups"          : 0,
                "has_detail"        : False,
                "total_detail_rows" : 0,
                "error"             : None,
            }

        df_flagged = df_work[df_work["_acc_clean"].isin(cand_accs)].copy()
        df_flagged["_amt_numeric"] = pd.to_numeric(df_flagged[amount_col], errors="coerce").fillna(0.0)

        agg_dict = {
            acc_col: "first",
            "_amt_numeric": ["count", "sum"]
        }
        if party_col and party_col in df_flagged.columns:
            agg_dict[party_col] = lambda s: s.mode().iloc[0] if not s.mode().empty else s.iloc[0]

        summary_grouped = df_flagged.groupby("_acc_clean").agg(agg_dict)
        summary_grouped.columns = [
            f"{c[0]}_{c[1]}" if isinstance(c, tuple) and c[1] else c[0]
            for c in summary_grouped.columns
        ]

        summary_df = pd.DataFrame()
        summary_df["Account Number"] = summary_grouped[f"{acc_col}_first" if f"{acc_col}_first" in summary_grouped.columns else acc_col]
        if party_col:
            p_col_res = [c for c in summary_grouped.columns if party_col in c]
            if p_col_res:
                summary_df["Party Name"] = summary_grouped[p_col_res[0]]
            else:
                summary_df["Party Name"] = ""
        else:
            summary_df["Party Name"] = ""

        summary_df["Total Payments"] = summary_grouped["_amt_numeric_count"].astype(int)
        summary_df["Total Amount Paid"] = summary_grouped["_amt_numeric_sum"].round(2)

        summary_df = summary_df.sort_values(by=["Total Payments", "Total Amount Paid"], ascending=[False, False]).reset_index(drop=True)

        total_accounts = len(summary_df)
        total_payments = int(summary_df["Total Payments"].sum())
        total_amount = round(float(summary_df["Total Amount Paid"].sum()), 2)

        return {
            "flagged_df"        : summary_df,
            "raw_flagged_df"    : None,
            "detail_df"         : None,
            "acc_col"           : acc_col,
            "total_accounts"    : total_accounts,
            "total_payments"    : total_payments,
            "total_amount"      : total_amount,
            "total_cases"       : total_accounts,
            "unique_accounts"   : total_accounts,
            "n_groups"          : total_accounts,
            "has_detail"        : True,
            "total_detail_rows" : total_payments,
            "error"             : None,
        }
    except Exception as e:
        return {
            "flagged_df"        : pd.DataFrame(),
            "raw_flagged_df"    : pd.DataFrame(),
            "acc_col"           : None,
            "total_accounts"    : 0,
            "total_payments"    : 0,
            "total_amount"      : 0.0,
            "total_cases"       : 0,
            "unique_accounts"   : 0,
            "n_groups"          : 0,
            "has_detail"        : False,
            "total_detail_rows" : 0,
            "error"             : f"Error running aggregation: {e}"
        }


# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────
class Flag3UI(QWidget):
    FLAG_NUM = 3
    FLAG_TITLE = "Single Account-Multiple Payments"
    SUBTITLE = "Grouped summary of accounts with multiple payments"
    ACCENT = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME = "Flag3_Single_Acc_Multi_Payments"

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
        card_layout.addWidget(lbl_val)

        parent_layout.addWidget(card)
        return lbl_val

    def _set_export_buttons_state(self, state):
        enabled = (state == "normal" or state == True)
        self._export_btn.setEnabled(enabled)
        self._view_toggle_btn.setEnabled(enabled)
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
            self._populate_tree(self._get_detail_df())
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

    def _get_detail_df(self):
        if not self._result or "flagged_df" not in self._result:
            return pd.DataFrame()

        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if summary_df.empty:
            return pd.DataFrame()

        raw_df = self._result.get("raw_flagged_df")
        if raw_df is None or (hasattr(raw_df, "empty") and raw_df.empty):
            try:
                import sqlite3
                conn = sqlite3.connect(self._db, timeout=10.0)
                raw_df = pd.read_sql_query('SELECT * FROM "flag_3_detail"', conn)
                conn.close()
            except Exception:
                raw_df = pd.DataFrame()

        if raw_df is None or raw_df.empty:
            return pd.DataFrame()
        acc_col = self._result.get("acc_col", "Account Number")
        party_col = next((c for c in raw_df.columns if c.lower().replace(" ", "_") in ("party_name", "partyname", "beneficiary_name", "name")), None)

        if "_selected" in summary_df.columns:
            active_summary = summary_df[summary_df["_selected"] == True]
        else:
            active_summary = summary_df

        if active_summary.empty:
            return pd.DataFrame()

        active_accs = active_summary["Account Number"].dropna().astype(str).str.strip().tolist()
        seen_accs = set(active_accs)

        raw_acc_col = acc_col if acc_col in raw_df.columns else "Account Number"
        filtered_raw = raw_df[raw_df[raw_acc_col].astype(str).str.strip().isin(seen_accs)].copy()

        if party_col and "Party Name" in active_summary.columns:
            active_keys = set(active_summary["Account Number"].astype(str).str.strip() + "||" + active_summary["Party Name"].astype(str).str.strip().str.upper())
            filtered_raw["_k"] = filtered_raw[raw_acc_col].astype(str).str.strip() + "||" + filtered_raw[party_col].astype(str).str.strip().str.upper()
            filtered_raw = filtered_raw[filtered_raw["_k"].isin(active_keys)].drop(columns=["_k"], errors="ignore")

        filtered_raw["_sort_cat"] = pd.Categorical(
            filtered_raw[raw_acc_col].astype(str).str.strip(),
            categories=list(dict.fromkeys(active_accs)),
            ordered=True
        )

        resolved_cols = _resolve_columns(list(filtered_raw.columns))
        col_date = resolved_cols.get("date")
        if col_date and col_date in filtered_raw.columns:
            filtered_raw["_date_sort"] = pd.to_datetime(
                filtered_raw[col_date],
                format="mixed",
                dayfirst=True,
                errors="coerce"
            )
            filtered_raw = filtered_raw.sort_values(by=["_sort_cat", "_date_sort"], ascending=[True, True]).drop(columns=["_sort_cat", "_date_sort"]).reset_index(drop=True)
        else:
            filtered_raw = filtered_raw.sort_values(by="_sort_cat").drop(columns=["_sort_cat"]).reset_index(drop=True)

        cols_to_export = [c for c in filtered_raw.columns if not c.startswith("_")]
        return filtered_raw[cols_to_export]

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
            detail_df = self._get_detail_df()
            export_data = {
                "Grouped Summary": summary_df,
                "Raw Flagged Rows": detail_df
            }
        except Exception as e:
            print(f"Error preparing raw flagged rows for Flag 3: {e}")
            export_data = summary_df

        export_helper.show_export_menu(self._export_btn, export_data, default_filename="Flag3_Single_Acc_Multi_Payments", group_by_cols="Account_Number")

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return

        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        model_df = model._df
        orig_df = self._result["flagged_df"]
        raw_df = self._result["raw_flagged_df"]

        model_df["_selected"] = checked
        orig_df["_selected"] = checked

        acc_col = self._result.get("acc_col", "Account Number")
        party_col = next((c for c in raw_df.columns if c.lower().replace(" ", "_") in ("party_name", "partyname", "beneficiary_name", "name")), None)
        raw_acc_col = acc_col if acc_col in raw_df.columns else "Account Number"

        if not raw_df.empty:
            if "Party Name" in orig_df.columns and party_col:
                checked_keys = orig_df[orig_df["_selected"] == True]["Account Number"].astype(str).str.strip() + "||" + orig_df[orig_df["_selected"] == True]["Party Name"].astype(str).str.strip().str.upper()
                raw_keys = raw_df[raw_acc_col].astype(str).str.strip() + "||" + raw_df[party_col].astype(str).str.strip().str.upper()
                raw_df.loc[raw_keys.isin(checked_keys), "_selected"] = checked
            else:
                acc_list = orig_df[orig_df["_selected"] == True]["Account Number"].dropna().astype(str).str.strip().tolist()
                raw_df.loc[raw_df[raw_acc_col].astype(str).str.strip().isin(acc_list), "_selected"] = checked

        model.layoutChanged.emit()

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_check_changed(self, row=None, orig_idx=None, checked=None):
        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        orig_df = self._result["flagged_df"]
        raw_df = self._result["raw_flagged_df"]
        acc_col = self._result.get("acc_col", "Account Number")
        party_col = next((c for c in raw_df.columns if c.lower().replace(" ", "_") in ("party_name", "partyname", "beneficiary_name", "name")), None)
        raw_acc_col = acc_col if acc_col in raw_df.columns else "Account Number"

        if row is None or orig_idx is None or checked is None:
            if self._current_view == "summary":
                model_df = model._df
                orig_df["_selected"] = model_df["_selected"]
                
                if not raw_df.empty:
                    if "Party Name" in orig_df.columns and party_col:
                        orig_df["_k"] = orig_df["Account Number"].astype(str).str.strip() + "||" + orig_df["Party Name"].astype(str).str.strip().str.upper()
                        sel_series = orig_df.set_index("_k")["_selected"]
                        raw_keys = raw_df[raw_acc_col].astype(str).str.strip() + "||" + raw_df[party_col].astype(str).str.strip().str.upper()
                        raw_df["_selected"] = raw_keys.map(sel_series).fillna(False)
                        orig_df.drop(columns=["_k"], inplace=True, errors="ignore")
                    else:
                        sel_series = orig_df.set_index("Account Number")["_selected"]
                        raw_df["_selected"] = raw_df[raw_acc_col].astype(str).str.strip().map(sel_series).fillna(False)
            else:  # raw view
                model_df = model._df
                for r_idx, o_idx in enumerate(self.row_idx_map):
                    if o_idx is not None and not isinstance(o_idx, dict):
                        raw_df.at[o_idx, "_selected"] = model_df.at[o_idx, "_selected"]
                        
                if not raw_df.empty and not orig_df.empty:
                    any_checked = raw_df.groupby(raw_df[raw_acc_col].astype(str).str.strip())["_selected"].any()
                    orig_df["_selected"] = orig_df["Account Number"].astype(str).str.strip().map(any_checked).fillna(False)
        else:
            if self._current_view == "summary":
                model_df = model._df
                orig_df.at[orig_idx, "_selected"] = checked
                
                acc_val = str(model_df.at[orig_idx, "Account Number"]).strip()
                party_val = str(model_df.at[orig_idx, "Party Name"]).strip().upper() if "Party Name" in model_df.columns else ""

                if not raw_df.empty:
                    if party_val and party_col:
                        mask = (raw_df[raw_acc_col].astype(str).str.strip() == acc_val) & (raw_df[party_col].astype(str).str.strip().str.upper() == party_val)
                        raw_df.loc[mask, "_selected"] = checked
                    else:
                        raw_df.loc[raw_df[raw_acc_col].astype(str).str.strip() == acc_val, "_selected"] = checked
            else:  # raw view
                model_df = model._df
                raw_df.at[orig_idx, "_selected"] = checked
                
                acc_val = str(model_df.at[orig_idx, raw_acc_col]).strip()
                acc_mask = raw_df[raw_acc_col].astype(str).str.strip() == acc_val
                any_checked = raw_df.loc[acc_mask, "_selected"].any()
                
                match_mask = orig_df["Account Number"].astype(str).str.strip() == acc_val
                if match_mask.any():
                    orig_df.loc[match_mask, "_selected"] = any_checked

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

        for df_key in ["flagged_df", "raw_flagged_df"]:
            if df_key in result and isinstance(result[df_key], pd.DataFrame):
                result[df_key] = result[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        total_accounts = result["total_accounts"]
        total_payments = result["total_payments"]
        total_amount   = result["total_amount"]
        
        self._result = result
        df             = result["flagged_df"]
        raw_df         = result.get("raw_flagged_df")
        
        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True

        if raw_df is not None and not raw_df.empty and "_selected" not in raw_df.columns:
            raw_df["_selected"] = True

        import merge_logic
        self._card_accounts.setText(f"{total_accounts:,}")
        self._card_payments.setText(f"{total_payments:,}")
        self._card_amount.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")

        if df.empty:
            self._status_label.setText("No records found in database")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        self._status_label.setText(f"Grouped summary of Single Account Multi Payments ({len(df):,} constituent payees across {total_accounts:,} accounts · {total_payments:,} total payments)")
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")

        if not self._filter_manager:
            self._filter_manager = sheet_filter.SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)

        self._populate_tree(df)
        self._set_export_buttons_state(True)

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

            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 200, "Account_Number": 150,
                "Amount_Paid": 120, "Deviation": 85, "Party_Share_Pct": 110,
                "Tx_Count": 85, "Name_Total_Amount": 135, "Beneficiary_Cluster": 220,
                "Total_Payments": 120, "Total_Amount_Paid": 150
            }
            widths = [45]
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            acc_col_name = "Account Number" if "Account Number" in cols else None
            amt_col_name = "Amount_Paid" if "Amount_Paid" in cols else ("Amount" if "Amount" in cols else None)
            amt_col_idx = cols.index(amt_col_name) + 1 if amt_col_name in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []
            import merge_logic

            for idx, row in df.iterrows():
                acc = str(row.get(acc_col_name, "")).strip() if acc_col_name else ""

                if acc_col_name and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col_name, "Name_Total_Amount", "Total_Amount_Paid"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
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
            detail_df = self._get_detail_df() if df.empty else df
            if detail_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No records found."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in detail_df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            headers.insert(0, "")

            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180,
                "Account_Number": 150, "Amount_Paid": 110,
                "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 120,
            }
            widths = [45]
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            acc_col = self._result.get("acc_col", "Account Number")
            acc_col_name = acc_col if acc_col in cols else ("Account Number" if "Account Number" in cols else None)
            amt_col_name = "Amount_Paid" if "Amount_Paid" in cols else ("Amount" if "Amount" in cols else None)
            amt_col_idx = cols.index(amt_col_name) + 1 if amt_col_name in cols else None

            import merge_logic
            for idx, row in detail_df.iterrows():
                acc = str(row.get(acc_col_name, "")).strip() if acc_col_name else ""

                if acc_col_name and acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col == amt_col_name:
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    else:
                        values.append(val)

                row_data.append(values)
                self.row_idx_map.append(idx)

            model = PandasTableModel(
                detail_df, row_data, headers, widths, self.row_idx_map,
                amount_col_idx=amt_col_idx,
                on_check_changed=self._on_check_changed,
                show_folder_icon="epay_only"
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)

            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

    def _get_raw_df(self):
        if not self._result or "raw_flagged_df" not in self._result:
            return pd.DataFrame()
            
        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass
        
        if not summary_df.empty and "_selected" in summary_df.columns:
            summary_df = summary_df[summary_df["_selected"] == True]
            
        if summary_df.empty:
            return pd.DataFrame()
            
        raw_df = self._result["raw_flagged_df"]
        active_accounts = summary_df["Account Number"].dropna().astype(str).str.strip().tolist()
        seen_accounts = set(active_accounts)
        
        filtered_raw_df = raw_df[raw_df["_acc_clean"].isin(seen_accounts)].copy()
        filtered_raw_df["_sort_cat"] = pd.Categorical(
            filtered_raw_df["_acc_clean"],
            categories=active_accounts,
            ordered=True
        )
        filtered_raw_df = filtered_raw_df.sort_values(by="_sort_cat").drop(columns=["_sort_cat"]).reset_index(drop=True)
        return filtered_raw_df



    def _get_checked_rows(self):
        if not self._result or "raw_flagged_df" not in self._result:
            return pd.DataFrame()
        raw_df = self._get_raw_df()
        if raw_df.empty:
            return pd.DataFrame()
        if "_selected" in raw_df.columns:
            return raw_df[raw_df["_selected"] == True].copy()
        return raw_df.copy()

    def _initiate_epay_status(self):
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for E-Payment Status check.")
            return
            
        import epayment_downloader
        filtered_df, ok = epayment_downloader.ask_min_amount_and_filter(self, df)
        if not ok or filtered_df is None:
            return
        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_3"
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


