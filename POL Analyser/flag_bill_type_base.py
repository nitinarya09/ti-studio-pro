# -*- coding: utf-8 -*-
"""
flag_bill_type_base.py
══════════════════════
Shared base class for Flags 3-6.
Converted to PySide6.
"""

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QProgressBar, QTableView, QFrame, QMessageBox)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QAbstractTableModel
from PySide6.QtGui import QColor, QFont
import sqlite3
import pandas as pd
import os
import export_helper
import sheet_filter
import merge_logic


# ─────────────────────────────────────────────────────────────────────────────
# COLUMN RESOLVER  (same helper used across all flag files)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_columns(df_columns: list) -> dict:
    norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}
    out  = {}
    for key, candidates in {
        "account"  : ["account_number","accountnumber","account_no","acc_number"],
        "bill_type": ["bill_type","billtype","bill_category"],
        "name"     : ["party_name","partyname","beneficiary_name","name"],
        "amount"   : ["amount_paid","amountpaid","amount","amt_paid"],
        "voucher"  : ["voucher_number", "vouchernumber", "voucher_no", "voucherno"],
        "date"     : ["date_of_payment", "dateofpayment", "payment_date", "date"],
        "major_head": ["major_head", "majorhead", "mh", "major_head_code"]
    }.items():
        for c in candidates:
            if c in norm:
                out[key] = norm[c]
                break
    return out


# ─────────────────────────────────────────────────────────────────────────────
# PURE ANALYSIS FUNCTION
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# COMMON SYNTHESIS FUNCTION FOR SUMMARY & DETAIL (BILL TYPE CROSS CHECKS)
# ─────────────────────────────────────────────────────────────────────────────
def _build_bill_type_summary_and_detail(flagged_df_all, COL_ACC, COL_BT, COL_AMT, COL_NAME=None, COL_DATE=None, COL_VCH=None):
    if flagged_df_all is None or flagged_df_all.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    flagged_df_all["_acc_clean"] = flagged_df_all[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    flagged_df_all["_bt_clean"] = flagged_df_all[COL_BT].astype(str).str.strip().str.upper()

    summary_records = []
    for acc, grp in flagged_df_all.groupby("_acc_clean"):
        tot_acc_disbursed = round(float(pd.to_numeric(grp[COL_AMT], errors="coerce").fillna(0).sum()), 2)
        distinct_bts = int(grp["_bt_clean"].nunique())

        for bt, bt_rows in grp.groupby("_bt_clean"):
            tx_cnt = len(bt_rows)
            bt_tot_amt = round(float(pd.to_numeric(bt_rows[COL_AMT], errors="coerce").fillna(0).sum()), 2)
            share_pct = round((bt_tot_amt / tot_acc_disbursed) * 100.0, 2) if tot_acc_disbursed > 0 else 0.0

            # Exemplar transaction (highest amount)
            c_amounts = pd.to_numeric(bt_rows[COL_AMT], errors="coerce").fillna(0)
            best_idx = c_amounts.idxmax()
            exemplar_row = bt_rows.loc[best_idx].to_dict()

            rep = exemplar_row.copy()
            rep[COL_ACC] = grp[COL_ACC].iloc[0]
            rep[COL_BT] = bt_rows[COL_BT].iloc[0]
            if COL_NAME and COL_NAME in bt_rows.columns:
                rep[COL_NAME] = bt_rows[COL_NAME].iloc[0]
            rep["Bill_Type_Share_Pct"] = share_pct
            rep["Tx_Count"] = tx_cnt
            rep["Bill_Type_Total_Amount"] = bt_tot_amt
            rep["Distinct_Bill_Types_Count"] = distinct_bts
            rep["Total_Account_Disbursed"] = tot_acc_disbursed

            summary_records.append(rep)

    screen1_df = pd.DataFrame(summary_records)
    if screen1_df.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    # Sort summary: accounts with highest total disbursed first,
    # within account by largest bill type share / total amount descending, then tx_count descending
    screen1_df = screen1_df.sort_values(
        by=["Total_Account_Disbursed", COL_ACC, "Bill_Type_Total_Amount", "Tx_Count"],
        ascending=[False, True, False, False]
    ).reset_index(drop=True)

    # Primary column ordering
    primary_cols = [
        COL_ACC,
        COL_NAME if (COL_NAME and COL_NAME in screen1_df.columns) else "Party_Name",
        COL_BT,
        "Bill_Type_Share_Pct",
        "Tx_Count",
        COL_AMT,
        "Bill_Type_Total_Amount",
        "Distinct_Bill_Types_Count",
        "Total_Account_Disbursed"
    ]
    if COL_VCH and COL_VCH in screen1_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in screen1_df.columns:
        primary_cols.append(COL_DATE)

    all_cols = list(screen1_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    screen1_df = screen1_df[ordered_cols]

    # Tag flagged_df_all for detail sorting
    acc_order = {acc: i for i, acc in enumerate(screen1_df[COL_ACC].astype(str).str.strip().unique())}
    flagged_df_all["_sort_rank"] = flagged_df_all[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    bt_amt_map = {}
    for idx, r in screen1_df.iterrows():
        key = (str(r[COL_ACC]).strip(), str(r[COL_BT]).strip().upper())
        bt_amt_map[key] = r["Bill_Type_Total_Amount"]

    flagged_df_all["_bt_tot_amt"] = [
        bt_amt_map.get((str(a).strip(), str(b).strip().upper()), 0.0)
        for a, b in zip(flagged_df_all[COL_ACC], flagged_df_all[COL_BT])
    ]

    if COL_DATE and COL_DATE in flagged_df_all.columns:
        flagged_df_all["_dt_sort"] = merge_logic.fast_vectorized_date_parse(flagged_df_all[COL_DATE])
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "_bt_tot_amt", "_dt_sort"],
            ascending=[True, False, True]
        ).drop(columns=["_acc_clean", "_bt_clean", "_sort_rank", "_bt_tot_amt", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "_bt_tot_amt", COL_BT],
            ascending=[True, False, True]
        ).drop(columns=["_acc_clean", "_bt_clean", "_sort_rank", "_bt_tot_amt"], errors="ignore").reset_index(drop=True)

    total_cases = len(screen1_df)
    detail_rows = len(detail_df)
    unique_accounts = int(screen1_df[COL_ACC].nunique())
    unique_names = int(screen1_df[COL_NAME].nunique()) if COL_NAME and COL_NAME in screen1_df.columns else 0
    total_amount = round(float(pd.to_numeric(detail_df[COL_AMT], errors="coerce").fillna(0).sum()), 2)

    return screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount


def run_analysis(db_name: str, table_name: str,
                 kw_a: list[str], kw_b: list[str], flag_num: int = None) -> dict:
    if flag_num == 5:
        from flag_5 import run_analysis as run_flag5
        return run_flag5(db_name, table_name, kw_a, kw_b)
    import os
    # ── Attempt 1: High-Speed DuckDB Candidate Isolation directly on disk ────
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
                COL_NAME = cols.get("name", "")
                COL_DATE = cols.get("date", "")

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                # Determine threshold amounts if configured
                min_a = 0.0
                min_b = 0.0
                if flag_num in (5, 6, 7, 8):
                    import settings_manager
                    flag_key = f"flag_{flag_num}"
                    if flag_num == 5:
                        min_a = settings_manager.get_setting(flag_key, "min_pay_bill") or 0.0
                        min_b = settings_manager.get_setting(flag_key, "min_fvc_bill") or 0.0
                    elif flag_num == 6:
                        min_a = settings_manager.get_setting(flag_key, "min_pay_bill") or 0.0
                        min_b = settings_manager.get_setting(flag_key, "min_grant_scholarship") or 0.0
                    elif flag_num == 7:
                        min_a = settings_manager.get_setting(flag_key, "min_pension") or 0.0
                        min_b = settings_manager.get_setting(flag_key, "min_scholarship") or 0.0
                    elif flag_num == 8:
                        min_a = settings_manager.get_setting(flag_key, "min_pension") or 0.0
                        min_b = settings_manager.get_setting(flag_key, "min_fvc") or 0.0
                try:
                    min_a = float(min_a)
                except (ValueError, TypeError):
                    min_a = 0.0
                try:
                    min_b = float(min_b)
                except (ValueError, TypeError):
                    min_b = 0.0

                kw_a_conditions = " OR ".join([f'"{COL_BT}" ILIKE \'%{k.replace("\'", "\'\'")}%\'' for k in kw_a])
                kw_b_conditions = " OR ".join([f'"{COL_BT}" ILIKE \'%{k.replace("\'", "\'\'")}%\'' for k in kw_b])

                acc_clean_expr = exclusion_helper.duck_clean_acc_expr(COL_ACC)
                amt_clean_expr = exclusion_helper.duck_clean_amount_expr(COL_AMT)
                sql_cand = f"""
                CREATE TEMP TABLE raw_rows AS
                SELECT 
                    *,
                    {acc_clean_expr} AS _acc_norm,
                    {amt_clean_expr} AS _amt_num
                FROM sqldb."{table_name}"
                WHERE "{COL_ACC}" IS NOT NULL
                  AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                  AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  {excl_filter};

                CREATE TEMP TABLE accs_a AS
                SELECT DISTINCT _acc_norm
                FROM raw_rows
                WHERE ({kw_a_conditions}) AND _amt_num >= {min_a};

                CREATE TEMP TABLE accs_b AS
                SELECT DISTINCT _acc_norm
                FROM raw_rows
                WHERE ({kw_b_conditions}) AND _amt_num >= {min_b};

                CREATE TEMP TABLE candidate_accs AS
                SELECT _acc_norm FROM accs_a
                INTERSECT
                SELECT _acc_norm FROM accs_b;
                """
                con.execute(sql_cand)

                cand_count = con.execute("SELECT count(*) FROM candidate_accs;").fetchone()[0]
                if cand_count == 0:
                    con.close()
                    empty = pd.DataFrame(columns=table_cols)
                    return {
                        "flagged_df"     : empty,
                        "detail_df"      : empty,
                        "total_cases"    : 0,
                        "detail_rows"    : 0,
                        "unique_accounts": 0,
                        "unique_names"   : 0,
                        "total_amount"   : 0.0,
                        "error"          : None,
                    }

                sql_det = f"""
                SELECT r.*
                FROM raw_rows r
                JOIN candidate_accs c ON r._acc_norm = c._acc_norm;
                """
                detail_df_raw = con.execute(sql_det).df()
                con.close()

                if detail_df_raw.empty:
                    empty = pd.DataFrame(columns=table_cols)
                    return {
                        "flagged_df"     : empty,
                        "detail_df"      : empty,
                        "total_cases"    : 0,
                        "detail_rows"    : 0,
                        "unique_accounts": 0,
                        "unique_names"   : 0,
                        "total_amount"   : 0.0,
                        "error"          : None,
                    }

                screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount = _build_bill_type_summary_and_detail(
                    detail_df_raw, COL_ACC, COL_BT, COL_AMT, COL_NAME, COL_DATE, cols.get("voucher")
                )

                return {
                    "flagged_df"     : screen1_df,
                    "detail_df"      : detail_df,
                    "total_cases"    : total_cases,
                    "detail_rows"    : detail_rows,
                    "unique_accounts": unique_accounts,
                    "unique_names"   : unique_names,
                    "total_amount"   : total_amount,
                    "error"          : None,
                }
        except Exception as ex:
            import logging
            logging.getLogger("POL_Analyser").warning(f"[Flag BillTypeBase] DuckDB engine fallback to pandas: {ex}")

    # ── Attempt 2: In-Memory Pandas Fallback ──────────────────────────────────
    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "detail_df"      : pd.DataFrame(),
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_names"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        columns = list(df.columns)
        cols = _resolve_columns(columns)
        
        missing = [k for k in ("account","bill_type","amount") if k not in cols]
        if missing:
            return {"error": (
                f"Required columns not found: {missing}.\n"
                f"Columns in DB: {', '.join(columns)}\n"
            )}

        COL_ACC  = cols["account"]
        COL_BT   = cols["bill_type"]
        COL_AMT  = cols["amount"]
        COL_NAME = cols.get("name", "")

        # In-memory pandas matching for kw_a and kw_b
        mask_a = pd.Series(False, index=df.index)
        for k in kw_a:
            mask_a |= df[COL_BT].astype(str).str.contains(k, case=False, na=False)
            
        mask_b = pd.Series(False, index=df.index)
        for k in kw_b:
            mask_b |= df[COL_BT].astype(str).str.contains(k, case=False, na=False)

        if flag_num in (5, 6, 7, 8):
            import settings_manager
            flag_key = f"flag_{flag_num}"
            if flag_num == 5:
                min_a = settings_manager.get_setting(flag_key, "min_pay_bill") or 0.0
                min_b = settings_manager.get_setting(flag_key, "min_fvc_bill") or 0.0
            elif flag_num == 6:
                min_a = settings_manager.get_setting(flag_key, "min_pay_bill") or 0.0
                min_b = settings_manager.get_setting(flag_key, "min_grant_scholarship") or 0.0
            elif flag_num == 7:
                min_a = settings_manager.get_setting(flag_key, "min_pension") or 0.0
                min_b = settings_manager.get_setting(flag_key, "min_scholarship") or 0.0
            elif flag_num == 8:
                min_a = settings_manager.get_setting(flag_key, "min_pension") or 0.0
                min_b = settings_manager.get_setting(flag_key, "min_fvc") or 0.0
            
            try: min_a = float(min_a)
            except Exception: min_a = 0.0
            try: min_b = float(min_b)
            except Exception: min_b = 0.0

            amt_series = pd.to_numeric(df[COL_AMT], errors="coerce").fillna(0)
            mask_a &= (amt_series >= min_a)
            mask_b &= (amt_series >= min_b)

        accs_a = set(df.loc[mask_a, COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True))
        accs_b = set(df.loc[mask_b, COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True))
        
        candidate_accs = accs_a.intersection(accs_b)

        if not candidate_accs:
            empty = pd.DataFrame(columns=columns)
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_names"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        # Filter the DataFrame to rows belonging to matching accounts
        clean_acc_series = df[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_flagged = df[clean_acc_series.isin(candidate_accs)].copy()

        screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount = _build_bill_type_summary_and_detail(
            df_flagged, COL_ACC, COL_BT, COL_AMT, COL_NAME, cols.get("date"), cols.get("voucher")
        )

        return {
            "flagged_df"     : screen1_df,
            "detail_df"      : detail_df,
            "total_cases"    : total_cases,
            "detail_rows"    : detail_rows,
            "unique_accounts": unique_accounts,
            "unique_names"   : unique_names,
            "total_amount"   : total_amount,
            "error"          : None,
        }
    except Exception as e:
        return {"error": f"Error running in-memory analysis:\n{e}"}


# ─────────────────────────────────────────────────────────────────────────────
# TABLE MODEL WRAPPER FOR PANDAS DATAFRAMES IN QTABLEVIEW
# ─────────────────────────────────────────────────────────────────────────────
class PandasTableModel(QAbstractTableModel):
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

        import flag_bill_type_base
        cols = [c for c in df.columns if not c.startswith("_")]
        cm = flag_bill_type_base._resolve_columns(cols)
        acc_col = cm.get("account", "")
        
        for gp in groups:
            gp_orig_indices = [item[1] for item in gp]
            first_orig_idx = gp_orig_indices[0]
            acc_val = ""
            if acc_col and acc_col in df.columns:
                acc_val = str(df.at[first_orig_idx, acc_col]).strip()
            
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
            return None

        if role == Qt.ForegroundRole:
            if isinstance(orig_idx, dict) and orig_idx.get("type") == "group_header":
                return QColor("#4fc3f7")
            if self.show_folder_icon and col == 2 and not isinstance(orig_idx, dict) and orig_idx is not None:
                return QColor("#29b6f6")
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
                        self.on_check_changed(row, orig_idx, checked)
                    except Exception:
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
                
                # Check mapping for sort/filter icons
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


# ─────────────────────────────────────────────────────────────────────────────
# REUSABLE UI PANEL BASE CLASS
# ─────────────────────────────────────────────────────────────────────────────
class BillTypeFlagUI(QWidget):
    # Subclass must override these
    FLAG_NUM    = 0
    FLAG_TITLE  = "Untitled Flag"
    SUBTITLE    = ""
    KW_A: list  = []
    KW_B: list  = []
    ACCENT      = "#888888"
    ACCENT_HOVER= "#666666"
    FILENAME    = "Flag_export"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self.setCursor(Qt.ArrowCursor)
        self._db     = db_name
        self._table  = table_name
        self._result = None
        self._filter_manager = None
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        # Launch analysis via cancellable timer to ensure window initializes first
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

        # Action & Cards row combined
        hdr = QHBoxLayout()
        hdr.setSpacing(15)

        # Cards layout
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._c_accs   = self._make_card(cards_layout, "Account Numbers",   "—")
        self._c_names  = self._make_card(cards_layout, "Party Names",        "—")
        self._c_rows   = self._make_card(cards_layout, "Total Flagged Rows", "—")
        self._c_amount = self._make_card(cards_layout, "Total Amount (₹)",   "—")

        hdr.addLayout(cards_layout, stretch=1)

        # Buttons on the right
        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)


        self._export_btn = QPushButton("Export ▾")
        self._export_btn.setFixedWidth(100)
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #1f538d;
                color: white;
            }}
            QPushButton:hover {{
                background-color: #14375e;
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
                background-color: {self.ACCENT};
                color: #1a1d22;
            }}
            QPushButton:hover {{
                background-color: {self.ACCENT_HOVER};
            }}
        """)
        self._rerun_btn.clicked.connect(self._run_analysis)
        btns_layout.addWidget(self._rerun_btn)

        import settings_manager
        if hasattr(self, "FLAG_NUM") and f"flag_{self.FLAG_NUM}" in settings_manager.DEFAULT_SETTINGS:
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

        self._btns_layout = btns_layout
        hdr.addLayout(btns_layout)
        layout.addLayout(hdr)

        # Status label
        self._status = QLabel("Running analysis…")
        self._status.setStyleSheet("color: #9ea3ad; font-size: 12px;")
        layout.addWidget(self._status)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {self.ACCENT}; }}")
        self._progress.setRange(0, 0)  # Indeterminate state initially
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

        self._voucher_download_btn = QPushButton("Download Voucher")
        self._voucher_download_btn.setFixedHeight(36)
        self._voucher_download_btn.setEnabled(False)
        self._voucher_download_btn.clicked.connect(self._initiate_voucher_download)
        bottom.addWidget(self._voucher_download_btn)
        
        bottom.addStretch()
        layout.addLayout(bottom)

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
        enabled = (state == "normal" or state == True)
        self._export_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        if hasattr(self, "_voucher_download_btn"):
            self._voucher_download_btn.setEnabled(enabled)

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
                
        export_helper.show_export_menu(self._export_btn, df, default_filename=self.FILENAME, group_by_cols="Account_Number")

    def _on_settings_click(self):
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(self.FLAG_NUM, self)
        if dialog.exec():
            self._run_analysis()

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return
            
        df = self._result["flagged_df"]
        if df.empty or not self.row_idx_map:
            return
            
        # Toggle checkbox state for all rows in dataframe
        if "_selected" in df.columns:
            for orig_idx in self.row_idx_map:
                if orig_idx is not None and not isinstance(orig_idx, dict):
                    df.at[orig_idx, "_selected"] = checked
                    
        # Redraw checkboxes in table
        model = self._tree.model()
        if model:
            model.layoutChanged.emit()
            
        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def run_analysis_core(self):
        flag_num = getattr(self, "FLAG_NUM", None)
        return run_analysis(self._db, self._table, self.KW_A, self.KW_B, flag_num=flag_num)

    def _run_analysis(self):
        self._status.setText("⏳  Running analysis…")
        self._status.setStyleSheet("color: yellow; font-size: 12px;")
        self._set_export_buttons_state(False)
        self._rerun_btn.setEnabled(False)
        self._progress.show()
        self._progress.setRange(0, 0)
        
        main_win = self.window()

        # Threaded run
        self._analysis_worker = AnalysisWorker(self.run_analysis_core)
        self._analysis_worker.finished.connect(self._on_analysis_finished)
        self._analysis_worker.start()

    def _on_analysis_finished(self, r: dict):
        main_win = self.window()
        if hasattr(main_win, "end_progress_overlay"):
            main_win.end_progress_overlay()
            
        self._rerun_btn.setEnabled(True)
        self._progress.hide()

        if r.get("error"):
            self._status.setText(f"❌ Analysis failed: {r['error']}")
            self._status.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r
        self._show_result(self._result)

    def _show_result(self, r: dict):
        if getattr(self, "_startup_timer", None) is not None:
            self._startup_timer.stop()
        if r.get("error"):
            self._status.setText(f"{r['error']}")
            self._status.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        for df_key in ["flagged_df", "raw_flagged_df"]:
            if df_key in r and isinstance(r[df_key], pd.DataFrame):
                r[df_key] = r[df_key].drop(columns=["Payment_Mode", "Payment Mode", "payment_mode", "payment mode"], errors="ignore")

        self._c_accs.setText(f"{r['unique_accounts']:,}")
        self._c_names.setText(f"{r['unique_names']:,}")
        self._c_rows.setText(f"{r['total_cases']:,}")
        self._c_amount.setText(f"₹{merge_logic.format_indian_currency(r['total_amount'])}")

        self._result = r
        df = r["flagged_df"]
        
        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True

        if r["total_cases"] == 0:
            self._status.setText(f"No suspicious accounts found for '{self.FLAG_TITLE}' combination.")
            self._status.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        kw_a_str = " / ".join(self.KW_A)
        kw_b_str = " / ".join(self.KW_B)
        status_text = (
            f"Found {r['unique_accounts']} account(s) paid via both "
            f"'{kw_a_str}' and '{kw_b_str}' ({r['total_cases']:,} rows)"
        )
        if r["total_cases"] > 1000:
            status_text += f" (Showing top 1,000 rows. Export to Excel to get all {r['total_cases']:,} rows)"
            
        self._status.setText(status_text)
        self._status.setStyleSheet("color: #e8c84a; font-size: 12px;")

        # Setup column filtering
        if not self._filter_manager:
            self._filter_manager = sheet_filter.SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)
            
        self._populate_tree(df)
        self._set_export_buttons_state(True)

    def _populate_tree(self, df: pd.DataFrame):
        if len(df) > 1000:
            df = df.head(1000)

        if df.empty:
            # Display empty table
            model = PandasTableModel(pd.DataFrame(), [["No flagged records found."]], ["Result"], [600], [])
            self._tree.setModel(model)
            self.row_idx_map = []
            return

        cols = [c for c in df.columns if not c.startswith("_")]
        headers = [col.replace("_", " ") for col in cols]

        _WIDTHS = {
            "SrNo": 55, "Party_Code": 90, "Party_Name": 180,
            "Account_Number": 150, "Amount_Paid": 115,
            "Bill_Type": 120, "Bill_Reference_No": 200,
            "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 130,
        }
        widths = [_WIDTHS.get(col, 130) for col in cols]

        # Put Checkbox column header "Select" as column 0
        headers.insert(0, "")
        widths.insert(0, 45)

        cm = _resolve_columns(cols)
        acc_col = cm.get("account", "")
        amt_col = cm.get("amount", "")
        amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

        prev_acc = None
        row_data = []
        self.row_idx_map = []

        for idx, row in df.iterrows():
            curr_acc = str(row.get(acc_col, "")).strip()

            # Insert blank separator row between different accounts
            if curr_acc != prev_acc:
                if prev_acc is not None:
                    row_data.append([""] * (len(cols) + 1))
                    self.row_idx_map.append(None)
                prev_acc = curr_acc

            # Create row elements. The first cell is checkbox column placeholder.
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

        # Instantiate PandasTableModel and apply to table view
        model = PandasTableModel(
            df, row_data, headers, widths, self.row_idx_map, 
            amount_col_idx=amt_col_idx, 
            on_check_changed=self._update_header_checkbox_state_safely,
            show_folder_icon="epay_only"
        )
        self.row_idx_map = model.row_idx_map
        self._tree.setModel(model)

        # Setup header checkbox trigger
        export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)

        # Set column widths with auto-fit except Party Name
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
            
        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_base"
        
        # Disable export buttons during download
        self._set_export_buttons_state(False)
        
        # Run epay status process in background QThread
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
            self._status.setText(msg)
            self._status.setStyleSheet(f"color: {color}; font-size: 12px;")
            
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


