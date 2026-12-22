# -*- coding: utf-8 -*-
import os
import re
import sqlite3
import pandas as pd

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                                QPushButton, QProgressBar, QFrame, QTableView, 
                                QMessageBox, QInputDialog)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QColor

import merge_logic
import export_helper
from flag_bill_type_base import PandasTableModel, AnalysisWorker
import ddo_helper

import functools

@functools.lru_cache(maxsize=2048)
def clean_source_file(filename):
    if not isinstance(filename, str):
        return str(filename)
    base = os.path.basename(filename)
    base, _ = os.path.splitext(base)
    # Ignore month and year like _08_2024
    base_clean = re.sub(r'_\d{1,2}_\d{4}$', '', base)
    base_clean = re.sub(r'_\d{1,2}-\d{4}$', '', base_clean)
    base_clean = re.sub(r'_\d{6}$', '', base_clean)
    return base_clean.strip()

def is_alternating_sequence(seq):
    # Compress contiguous duplicates
    compressed = []
    prev = None
    for item in seq:
        if item != prev:
            compressed.append(item)
            prev = item
            
    unique_items = set(compressed)
    return len(compressed) > len(unique_items)

def _resolve_cols(df_columns: list) -> dict:
    norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}
    targets = {
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "acc_no"],
        "name"   : ["party_name", "partyname", "beneficiary_name", "name"],
        "amount" : ["amount_paid", "amountpaid", "amount", "amt", "amt_paid"],
        "bill_type": ["bill_type", "billtype", "bill_category"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "voucherno", "voucher no"],
        "date": ["date_of_payment", "dateofpayment", "date_of_pymt", "payment_date", "date"]
    }
    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm:
                resolved[key] = norm[candidate]
                break
    return resolved


def _build_flag15_summary_and_detail(df_flagged: pd.DataFrame, mode: str, COL_ACC: str, COL_NAME: str, COL_AMT: str, COL_BT: str, COL_SOURCE: str, COL_DATE: str = None, COL_VCH: str = None):
    if df_flagged is None or df_flagged.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    group_key = "_acc" if mode == "Account Number" else "_name_upper"
    summary_records = []

    # Ensure _ddo_code and _ddo_name are present
    if "_ddo_code" not in df_flagged.columns:
        if COL_SOURCE and COL_SOURCE in df_flagged.columns:
            df_flagged["_ddo_code"] = df_flagged[COL_SOURCE].apply(ddo_helper.extract_ddo_code)
        else:
            df_flagged["_ddo_code"] = ""
    if "_ddo_name" not in df_flagged.columns:
        df_flagged["_ddo_name"] = df_flagged["_ddo_code"].apply(ddo_helper.get_ddo_name)

    for key_val, grp in df_flagged.groupby(group_key, sort=False):
        tot_acc_disbursed = round(float(pd.to_numeric(grp[COL_AMT], errors="coerce").fillna(0).sum()), 2)
        distinct_ddos = grp["_ddo_code"].nunique()

        for ddo_code, ddo_rows in grp.groupby("_ddo_code", sort=False):
            ddo_name = ddo_rows["_ddo_name"].iloc[0] if ("_ddo_name" in ddo_rows.columns and ddo_rows["_ddo_name"].iloc[0]) else ddo_helper.get_ddo_name(ddo_code)
            if not ddo_name:
                ddo_name = f"DDO {ddo_code}" if ddo_code else "Unknown DDO"

            ddo_tot_amt = round(float(pd.to_numeric(ddo_rows[COL_AMT], errors="coerce").fillna(0).sum()), 2)
            tx_cnt = len(ddo_rows)
            share_pct = round((ddo_tot_amt / tot_acc_disbursed * 100.0), 2) if tot_acc_disbursed > 0 else 0.0

            # Exemplar row (highest amount)
            c_amounts = pd.to_numeric(ddo_rows[COL_AMT], errors="coerce").fillna(0)
            best_idx = c_amounts.idxmax()
            exemplar_row = ddo_rows.loc[best_idx].to_dict()

            rep = exemplar_row.copy()
            rep[COL_ACC] = grp[COL_ACC].iloc[0]
            rep["DDO_Code"] = ddo_code
            rep["DDO_Name"] = ddo_name
            if COL_NAME and COL_NAME in ddo_rows.columns:
                rep[COL_NAME] = ddo_rows[COL_NAME].iloc[0]
            rep["DDO_Share_Pct"] = f"{share_pct:.2f}%"
            rep["Tx_Count"] = tx_cnt
            rep["DDO_Total_Amount"] = ddo_tot_amt
            rep["Number_of_DDOs"] = distinct_ddos
            rep["Total_Account_Disbursed"] = tot_acc_disbursed

            summary_records.append(rep)

    screen1_df = pd.DataFrame(summary_records)
    if screen1_df.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    # Sort summary: accounts with most DDOs first, then total disbursed, then within account primary DDO first
    if mode == "Account Number":
        screen1_df = screen1_df.sort_values(
            by=["Number_of_DDOs", "Total_Account_Disbursed", COL_ACC, "DDO_Total_Amount", "Tx_Count"],
            ascending=[False, False, True, False, False]
        ).reset_index(drop=True)

        primary_cols = [
            COL_ACC, "DDO_Code", "DDO_Name", COL_NAME, "DDO_Share_Pct", "Tx_Count",
            COL_AMT, "DDO_Total_Amount", "Number_of_DDOs", "Total_Account_Disbursed"
        ]
    else:
        screen1_df = screen1_df.sort_values(
            by=["Number_of_DDOs", "Total_Account_Disbursed", COL_NAME, "DDO_Total_Amount", "Tx_Count"],
            ascending=[False, False, True, False, False]
        ).reset_index(drop=True)

        primary_cols = [
            COL_NAME, "DDO_Code", "DDO_Name", COL_ACC, "DDO_Share_Pct", "Tx_Count",
            COL_AMT, "DDO_Total_Amount", "Number_of_DDOs", "Total_Account_Disbursed"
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

    # Map detail rank
    detail_df = df_flagged.copy()
    detail_df["DDO_Code"] = detail_df["_ddo_code"]
    detail_df["DDO_Name"] = detail_df["_ddo_name"]

    if mode == "Account Number":
        rank_map = {acc: i for i, acc in enumerate(screen1_df[COL_ACC].astype(str).str.strip().unique())}
        detail_df["_rank"] = detail_df[COL_ACC].astype(str).str.strip().map(rank_map).fillna(999999).astype(int)
    else:
        rank_map = {name.upper(): i for i, name in enumerate(screen1_df[COL_NAME].astype(str).str.strip().str.upper().unique())}
        detail_df["_rank"] = detail_df[COL_NAME].astype(str).str.strip().str.upper().map(rank_map).fillna(999999).astype(int)

    if "_date_parsed" in detail_df.columns:
        detail_df = detail_df.sort_values(by=["_rank", "DDO_Code", "_date_parsed"], ascending=[True, True, True]).reset_index(drop=True)
    else:
        detail_df = detail_df.sort_values(by=["_rank", "DDO_Code"], ascending=[True, True]).reset_index(drop=True)

    drop_cols = ["_acc", "_name", "_source_clean", "_name_upper", "_date_parsed", "_rank", "_ddo_code", "_ddo_name"]
    detail_clean = detail_df.drop(columns=[c for c in drop_cols if c in detail_df.columns], errors="ignore")

    # Order detail columns nicely: Account Number, DDO_Code, DDO_Name, Party Name, Amount, ...
    det_first = [COL_ACC, "DDO_Code", "DDO_Name", COL_NAME] if mode == "Account Number" else [COL_NAME, "DDO_Code", "DDO_Name", COL_ACC]
    if COL_AMT and COL_AMT in detail_clean.columns:
        det_first.append(COL_AMT)
    if COL_VCH and COL_VCH in detail_clean.columns:
        det_first.append(COL_VCH)
    if COL_DATE and COL_DATE in detail_clean.columns:
        det_first.append(COL_DATE)
    ordered_det = [c for c in det_first if c in detail_clean.columns]
    for c in detail_clean.columns:
        if c not in ordered_det and not str(c).startswith("_"):
            ordered_det.append(c)
    detail_clean = detail_clean[ordered_det]

    total_cases = len(screen1_df)
    detail_rows = len(detail_clean)
    unique_accounts = int(detail_clean[COL_ACC].nunique()) if COL_ACC in detail_clean.columns else 0
    unique_names = int(detail_clean[COL_NAME].nunique()) if COL_NAME in detail_clean.columns else 0
    total_amount = round(float(pd.to_numeric(detail_clean[COL_AMT], errors="coerce").fillna(0).sum()), 2)

    return screen1_df, detail_clean, total_cases, detail_rows, unique_accounts, unique_names, total_amount


def run_analysis_flag15(db_name: str, table_name: str, mode: str) -> dict:
    import settings_manager
    min_ddos = settings_manager.get_setting("flag_15", "min_ddos") or 2
    try:
        min_ddos = int(min_ddos)
    except Exception:
        min_ddos = 2
    ddo_check_mode = settings_manager.get_setting("flag_15", "ddo_check_mode") or "alternating"

    # ── Attempt 1: High-Speed DuckDB Accelerated Candidate Extraction ──────────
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
            cols = _resolve_cols(table_cols)
            if cols and "account" in cols and "name" in cols and "amount" in cols and "bill_type" in cols:
                COL_ACC = cols["account"]
                COL_NAME = cols["name"]
                COL_AMT = cols["amount"]
                COL_BT = cols["bill_type"]
                COL_DATE = cols.get("date")
                COL_VCH = cols.get("voucher")

                c_ddo = next((c for c in table_cols if c.lower().replace(" ", "_") in ("ddo_code", "vlc_ddo_cd", "ddocode", "ddo_cd", "ddo")), None)
                c_src = next((c for c in table_cols if c.lower().replace(" ", "_") in ("source_file", "source", "sourcefile", "ddo_name")), None)
                ddo_target_col = c_ddo or c_src
                if ddo_target_col:
                    excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                    if mode == "Account Number":
                        group_sql_expr = f"regexp_replace(CAST(\"{COL_ACC}\" AS VARCHAR), '[^0-9A-Za-z]+', '', 'g')"
                    else:
                        group_sql_expr = f"upper(trim(CAST(\"{COL_NAME}\" AS VARCHAR)))"

                    ddo_sql_expr = ddo_helper.get_duckdb_ddo_code_expr(c_src or ddo_target_col, c_ddo)

                    sql_cand = f"""
                    CREATE TEMP TABLE cand_keys AS
                    SELECT {group_sql_expr} AS _grp_key, count(DISTINCT {ddo_sql_expr}) AS _src_cnt
                    FROM sqldb."{table_name}"
                    WHERE lower(trim(CAST("{COL_BT}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                      AND "{COL_ACC}" IS NOT NULL 
                      AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                      AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                      {excl_filter}
                    GROUP BY 1
                    HAVING count(DISTINCT {ddo_sql_expr}) >= {min_ddos};
                    """
                    con.execute(sql_cand)
                    cand_count = con.execute("SELECT count(*) FROM cand_keys;").fetchone()[0]

                    if cand_count > 0:
                        sql_detail = f"""
                        SELECT t.*, {group_sql_expr} AS _grp_key, {ddo_sql_expr} AS _ddo_code_extracted
                        FROM sqldb."{table_name}" t
                        JOIN cand_keys k ON {group_sql_expr} = k._grp_key
                        WHERE lower(trim(CAST(t."{COL_BT}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                        {excl_filter};
                        """
                        df_duck = con.execute(sql_detail).df()
                        con.close()

                        df_duck["_acc"] = df_duck[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
                        df_duck["_name"] = df_duck[COL_NAME].astype(str).str.strip()
                        df_duck["_name_upper"] = df_duck["_name"].str.upper()

                        df_duck["_ddo_code"] = df_duck["_ddo_code_extracted"].apply(ddo_helper.extract_ddo_code)
                        if c_src and c_src in df_duck.columns:
                            empty_mask = df_duck["_ddo_code"] == ""
                            if empty_mask.any():
                                df_duck.loc[empty_mask, "_ddo_code"] = df_duck.loc[empty_mask, c_src].apply(ddo_helper.extract_ddo_code)
                        df_duck["_ddo_name"] = df_duck["_ddo_code"].apply(ddo_helper.get_ddo_name)
                        df_duck["_source_clean"] = df_duck["_ddo_code"]

                        if COL_DATE and COL_DATE in df_duck.columns:
                            df_duck["_date_parsed"] = merge_logic.fast_vectorized_date_parse(df_duck[COL_DATE])

                        group_key = "_acc" if mode == "Account Number" else "_name_upper"

                        if ddo_check_mode == "any":
                            flagged_keys = set(df_duck[group_key].unique())
                        else:
                            flagged_keys = set()
                            if "_date_parsed" in df_duck.columns:
                                df_sorted = df_duck.sort_values(by=[group_key, "_date_parsed"], ascending=[True, True])
                            else:
                                df_sorted = df_duck.sort_values(by=[group_key], ascending=[True])

                            keys_arr = df_sorted[group_key].values
                            srcs_arr = df_sorted["_ddo_code"].values

                            prev_key = None
                            curr_seq = []
                            for k_val, src in zip(keys_arr, srcs_arr):
                                if k_val != prev_key:
                                    if prev_key is not None and is_alternating_sequence(curr_seq):
                                        flagged_keys.add(prev_key)
                                    prev_key = k_val
                                    curr_seq = [src]
                                else:
                                    curr_seq.append(src)
                            if prev_key is not None and is_alternating_sequence(curr_seq):
                                flagged_keys.add(prev_key)

                        if flagged_keys:
                            df_flagged = df_duck[df_duck[group_key].isin(flagged_keys)].copy()
                            screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount = _build_flag15_summary_and_detail(
                                df_flagged, mode, COL_ACC, COL_NAME, COL_AMT, COL_BT, ddo_target_col, COL_DATE, COL_VCH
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
                    else:
                        con.close()
                        empty = pd.DataFrame()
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
        except Exception as e_duck:
            print(f"[Flag 15] DuckDB accelerated extraction notice: {e_duck}")

    # ── Attempt 2: In-Memory Pandas Fallback ──────────────────────────────────
    try:
        df = merge_logic.get_cached_df(db_name, table_name, apply_exclusions=True)

        if df.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "detail_df"      : pd.DataFrame(),
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_names": 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        columns = list(df.columns)
        cols = _resolve_cols(columns)
        
        missing = [k for k in ("account", "name", "amount", "bill_type") if k not in cols]
        if missing:
            return {"error": (
                f"Required columns not found ({', '.join(missing)}).\n"
                f"Columns in database: {', '.join(columns)}"
            )}

        COL_ACC  = cols["account"]
        COL_NAME = cols["name"]
        COL_AMT  = cols["amount"]
        COL_BT   = cols["bill_type"]
        COL_DATE = cols.get("date", "")
        COL_VCH  = cols.get("voucher", "")
        c_ddo = next((c for c in df.columns if c.lower().replace(" ", "_") in ("ddo_code", "vlc_ddo_cd", "ddocode", "ddo_cd", "ddo")), None)
        c_src = next((c for c in df.columns if c.lower().replace(" ", "_") in ("source_file", "source", "sourcefile", "ddo_name")), None)
        COL_SOURCE = c_ddo or c_src or "Source_File"

        if COL_SOURCE not in df.columns and "Source_File" not in df.columns:
            return {"error": f"DDO or Source_File column not found in database.\nColumns: {', '.join(columns)}"}

    except Exception as e:
        return {"error": f"Error loading database:\n{e}"}

    try:
        # Filter for Pay Bill and वेतन बिल
        df_filtered = df[df[COL_BT].astype(str).str.strip().str.lower().isin(['pay bill', 'वेतन bil', 'वेतन बिल', 'pay bills'])].copy()

        if df_filtered.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_names": 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        df_filtered["_acc"]  = df_filtered[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_filtered["_name"] = df_filtered[COL_NAME].astype(str).str.strip()

        df_filtered["_ddo_code"] = df_filtered[COL_SOURCE].apply(ddo_helper.extract_ddo_code)
        if c_src and c_src in df_filtered.columns and c_src != COL_SOURCE:
            empty_m = df_filtered["_ddo_code"] == ""
            if empty_m.any():
                df_filtered.loc[empty_m, "_ddo_code"] = df_filtered.loc[empty_m, c_src].apply(ddo_helper.extract_ddo_code)
        df_filtered["_ddo_name"] = df_filtered["_ddo_code"].apply(ddo_helper.get_ddo_name)
        df_filtered["_source_clean"] = df_filtered["_ddo_code"]

        # Pre-parse Date column once vectorized (if present)
        if COL_DATE and COL_DATE in df_filtered.columns:
            df_filtered["_date_parsed"] = merge_logic.fast_vectorized_date_parse(df_filtered[COL_DATE])
            df_filtered = df_filtered.sort_values(by=["_date_parsed"], ascending=[True]).reset_index(drop=True)

        if mode == "Account Number":
            group_key = "_acc"
        else:
            df_filtered["_name_upper"] = df_filtered["_name"].str.upper()
            group_key = "_name_upper"

        # Group by key and count unique DDO codes
        ddo_counts = df_filtered.groupby(group_key)["_ddo_code"].nunique()
        candidate_keys = set(ddo_counts[ddo_counts >= min_ddos].index)

        if not candidate_keys:
            empty = pd.DataFrame()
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

        # Filter candidates dataframe for fast group iteration
        df_candidates = df_filtered[df_filtered[group_key].isin(candidate_keys)]

        if ddo_check_mode == "any":
            flagged_keys = candidate_keys
        else:
            flagged_keys = set()
            if "_date_parsed" in df_candidates.columns:
                df_sorted = df_candidates.sort_values(by=[group_key, "_date_parsed"], ascending=[True, True])
            else:
                df_sorted = df_candidates.sort_values(by=[group_key], ascending=[True])

            keys_arr = df_sorted[group_key].values
            srcs_arr = df_sorted["_ddo_code"].values

            prev_key = None
            curr_seq = []
            for k_val, src in zip(keys_arr, srcs_arr):
                if k_val != prev_key:
                    if prev_key is not None and is_alternating_sequence(curr_seq):
                        flagged_keys.add(prev_key)
                    prev_key = k_val
                    curr_seq = [src]
                else:
                    curr_seq.append(src)
            if prev_key is not None and is_alternating_sequence(curr_seq):
                flagged_keys.add(prev_key)

        if not flagged_keys:
            empty = pd.DataFrame()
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

        df_flagged = df_candidates[df_candidates[group_key].isin(flagged_keys)].copy()

        screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_names, total_amount = _build_flag15_summary_and_detail(
            df_flagged, mode, COL_ACC, COL_NAME, COL_AMT, COL_BT, COL_SOURCE, COL_DATE, COL_VCH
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
        return {"error": f"Error during analysis:\n{e}"}


class Flag15UI(QWidget):
    FLAG_NUM = 15
    FLAG_TITLE   = "Pay Bill (Multi DDO)"
    SUBTITLE     = "Pay Bill / वेतन बिल accounts or party names appearing in multiple DDO source files"
    ACCENT       = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME     = "Flag19_Pay_Bill_Multi_DDO"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self._db = db_name
        self._table = table_name
        self._result = None
        self._filter_manager = None
        self._current_view = "summary"  # "summary" or "detail"
        self._analysis_mode = "Account Number"
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        QTimer.singleShot(100, self._run_analysis)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Header card style
        hdr_card = QFrame()
        hdr_card.setObjectName("hdr_card")
        hdr_card.setStyleSheet("""
            QFrame#hdr_card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 12px;
            }
        """)
        hdr_layout = QVBoxLayout(hdr_card)
        hdr_layout.setContentsMargins(15, 12, 15, 12)
        hdr_layout.setSpacing(4)

        title_lbl = QLabel(self.FLAG_TITLE)
        t_font = QFont()
        t_font.setPointSize(14)
        t_font.setBold(True)
        title_lbl.setFont(t_font)
        title_lbl.setStyleSheet(f"color: {self.ACCENT};")
        hdr_layout.addWidget(title_lbl)

        sub_lbl = QLabel(self.SUBTITLE)
        sub_lbl.setStyleSheet("color: #9ea3ad; font-size: 11px;")
        hdr_layout.addWidget(sub_lbl)
        layout.addWidget(hdr_card)

        # Controls & Stats row
        ctrl_layout = QHBoxLayout()
        ctrl_layout.setSpacing(15)

        # Stats Cards
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._c_accs_title, self._c_accs = self._make_card(cards_layout, "Account Numbers", "0")
        self._c_names_title, self._c_names = self._make_card(cards_layout, "Unique DDOs", "0")
        self._c_rows_title, self._c_rows = self._make_card(cards_layout, "Total Flagged Rows", "0")
        self._c_amount_title, self._c_amount = self._make_card(cards_layout, "Total Flagged Amount", "₹0")

        ctrl_layout.addLayout(cards_layout)
        ctrl_layout.addStretch()

        # Action Buttons Layout
        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)


        self._export_btn = QPushButton("Export ")
        self._export_btn.setFixedWidth(100)
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet("""
            QPushButton {
                background-color: #2e7d32; color: white; font-weight: bold; border-radius: 4px;
            }
            QPushButton:hover { background-color: #1b5e20; }
            QPushButton:disabled { background-color: #3e4451; color: #777; }
        """)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_click)
        btns_layout.addWidget(self._export_btn)

        self._view_toggle_btn = QPushButton("Next ")
        self._view_toggle_btn.setFixedWidth(90)
        self._view_toggle_btn.setFixedHeight(32)
        self._view_toggle_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {self.ACCENT}; color: black; font-weight: bold; border-radius: 4px;
            }}
            QPushButton:hover {{ background-color: {self.ACCENT_HOVER}; color: white; }}
            QPushButton:disabled {{ background-color: #3e4451; color: #777; }}
        """)
        self._view_toggle_btn.setEnabled(False)
        self._view_toggle_btn.clicked.connect(self._toggle_view)
        btns_layout.addWidget(self._view_toggle_btn)

        self._rerun_btn = QPushButton("  Re-run")
        self._rerun_btn.setFixedWidth(90)
        self._rerun_btn.setFixedHeight(32)
        self._rerun_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #2d3139; color: #d1d5db; border: 1px solid #3e4451; font-weight: bold; border-radius: 4px;
            }}
            QPushButton:hover {{ background-color: #3e4451; }}
            QPushButton:disabled {{ background-color: #1e2127; color: #555; }}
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

        ctrl_layout.addLayout(btns_layout)
        layout.addLayout(ctrl_layout)

        # Status indicator
        status_frame = QFrame()
        status_frame.setStyleSheet("background-color: #181b20; border-radius: 6px;")
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(10, 4, 10, 4)

        self._status_label = QLabel("⏳ Initializing Analysis...")
        self._status_label.setStyleSheet("color: #9ea3ad; font-size: 11px;")
        status_layout.addWidget(self._status_label)

        self._progress = QProgressBar()
        self._progress.setFixedHeight(4)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet("""
            QProgressBar { background-color: #2d3139; border: none; border-radius: 2px; }
            QProgressBar::chunk { background-color: #4fc3f7; }
        """)
        self._progress.hide()
        status_layout.addWidget(self._progress)
        layout.addWidget(status_frame)

        # Table view
        self._tree = QTableView()
        self._tree.setAlternatingRowColors(True)
        self._tree.setStyleSheet("""
            QTableView {
                background-color: #1e2127;
                alternate-background-color: #252930;
                gridline-color: #2d3139;
                color: #e1e4ea;
                font-size: 11px;
                border: 1px solid #2d3139;
                border-radius: 6px;
            }
            QHeaderView::section {
                background-color: #17191d;
                color: #9ea3ad;
                padding: 6px;
                font-weight: bold;
                border: 1px solid #2d3139;
            }
        """)
        self._tree.verticalHeader().setVisible(False)
        self._tree.verticalHeader().setDefaultSectionSize(28)
        layout.addWidget(self._tree)
        self._tree.clicked.connect(self._on_table_cell_clicked)

        # E-Payment and Voucher Bottom widget
        self._bottom_widget = QWidget()
        bottom_layout = QHBoxLayout(self._bottom_widget)
        bottom_layout.setContentsMargins(0, 5, 0, 5)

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

    def _make_card(self, parent_layout, label, value) -> tuple[QLabel, QLabel]:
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
        return lbl_title, lbl_val

    def _set_export_buttons_state(self, state):
        enabled = (state == "normal" or state == True)
        self._export_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        if hasattr(self, "_voucher_download_btn"):
            self._voucher_download_btn.setEnabled(enabled)
        self._view_toggle_btn.setEnabled(enabled)

    def _on_settings_click(self):
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(19, self)
        if dialog.exec():
            self._run_analysis()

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
            print(f"Error preparing raw flagged rows for Flag 19 export: {e}")
            export_data = summary_df

        export_helper.show_export_menu(self._export_btn, export_data, default_filename=self.FILENAME, group_by_cols="Account_Number")

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return

        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        model_df = model._df
        orig_df = self._result["flagged_df"]
        detail_df = self._result["detail_df"]

        if self._current_view == "summary":
            model_df["_selected"] = checked
            orig_df["_selected"] = checked

            if not detail_df.empty:
                cols = _resolve_cols(list(detail_df.columns))
                cols_s1 = _resolve_cols(list(orig_df.columns))
                if cols and cols_s1:
                    key_col_s1 = cols_s1["account"] if self._analysis_mode == "Account Number" else cols_s1["name"]
                    key_col_dd = cols["account"] if self._analysis_mode == "Account Number" else cols["name"]
                    c_src = next((c for c in detail_df.columns if c.lower().replace(" ", "_") in ("source_file", "source", "ddo_name", "ddo")), None)
                    
                    if "DDO_Name" in orig_df.columns and c_src:
                        checked_keys = orig_df[orig_df["_selected"] == True][key_col_s1].astype(str).str.strip().str.upper() + "||" + orig_df[orig_df["_selected"] == True]["DDO_Name"].astype(str).str.strip()
                        detail_keys = detail_df[key_col_dd].astype(str).str.strip().str.upper() + "||" + detail_df[c_src].apply(clean_source_file).astype(str).str.strip()
                        detail_df.loc[detail_keys.isin(checked_keys), "_selected"] = checked
                    else:
                        checked_keys = orig_df[orig_df["_selected"] == True][key_col_s1].astype(str).str.strip().str.upper()
                        detail_keys = detail_df[key_col_dd].astype(str).str.strip().str.upper()
                        detail_df.loc[detail_keys.isin(checked_keys), "_selected"] = checked
        else:  # detail view
            model_df["_selected"] = checked
            detail_df.loc[model_df.index, "_selected"] = checked

            if not orig_df.empty:
                cols = _resolve_cols(list(detail_df.columns))
                cols_s1 = _resolve_cols(list(orig_df.columns))
                if cols and cols_s1:
                    key_col_s1 = cols_s1["account"] if self._analysis_mode == "Account Number" else cols_s1["name"]
                    key_col_dd = cols["account"] if self._analysis_mode == "Account Number" else cols["name"]
                    c_src = next((c for c in detail_df.columns if c.lower().replace(" ", "_") in ("source_file", "source", "ddo_name", "ddo")), None)

                    if "DDO_Name" in orig_df.columns and c_src:
                        checked_keys = model_df[model_df["_selected"] == True][key_col_dd].astype(str).str.strip().str.upper() + "||" + model_df[model_df["_selected"] == True][c_src].apply(clean_source_file).astype(str).str.strip()
                        orig_keys = orig_df[key_col_s1].astype(str).str.strip().str.upper() + "||" + orig_df["DDO_Name"].astype(str).str.strip()
                        orig_df.loc[orig_keys.isin(checked_keys), "_selected"] = checked
                    else:
                        checked_keys = model_df[model_df["_selected"] == True][key_col_dd].astype(str).str.strip().str.upper()
                        orig_keys = orig_df[key_col_s1].astype(str).str.strip().str.upper()
                        orig_df.loc[orig_keys.isin(checked_keys), "_selected"] = checked

        model.layoutChanged.emit()

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_check_changed(self, row=None, orig_idx=None, checked=None):
        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        orig_df = self._result["flagged_df"]
        detail_df = self._result["detail_df"]

        cols_s1 = _resolve_cols(list(orig_df.columns))
        cols_dd = _resolve_cols(list(detail_df.columns))
        if not cols_s1 or not cols_dd:
            return

        key_col_s1 = cols_s1["account"] if self._analysis_mode == "Account Number" else cols_s1["name"]
        key_col_dd = cols_dd["account"] if self._analysis_mode == "Account Number" else cols_dd["name"]
        c_src = next((c for c in detail_df.columns if c.lower().replace(" ", "_") in ("source_file", "source", "ddo_name", "ddo")), None)

        if row is None or orig_idx is None or checked is None:
            if self._current_view == "summary":
                model_df = model._df
                orig_df["_selected"] = model_df["_selected"]
                
                if not detail_df.empty:
                    if "DDO_Name" in orig_df.columns and c_src:
                        orig_df["_temp_k"] = orig_df[key_col_s1].astype(str).str.strip().str.upper() + "||" + orig_df["DDO_Name"].astype(str).str.strip()
                        sel_series = orig_df.set_index("_temp_k")["_selected"]
                        detail_keys = detail_df[key_col_dd].astype(str).str.strip().str.upper() + "||" + detail_df[c_src].apply(clean_source_file).astype(str).str.strip()
                        detail_df["_selected"] = detail_keys.map(sel_series).fillna(False)
                        orig_df.drop(columns=["_temp_k"], inplace=True, errors="ignore")
                    else:
                        sel_series = orig_df.set_index(orig_df[key_col_s1].astype(str).str.strip().str.upper())["_selected"]
                        detail_keys = detail_df[key_col_dd].astype(str).str.strip().str.upper()
                        detail_df["_selected"] = detail_keys.map(sel_series).fillna(False)
            else:  # detail view
                model_df = model._df
                
                for r_idx, o_idx in enumerate(self.row_idx_map):
                    if o_idx is not None and not isinstance(o_idx, dict):
                        detail_df.at[o_idx, "_selected"] = model_df.at[o_idx, "_selected"]
                        
                if not detail_df.empty and not orig_df.empty:
                    if "DDO_Name" in orig_df.columns and c_src:
                        detail_df["_temp_k"] = detail_df[key_col_dd].astype(str).str.strip().str.upper() + "||" + detail_df[c_src].apply(clean_source_file).astype(str).str.strip()
                        any_checked = detail_df.groupby("_temp_k")["_selected"].any()
                        orig_keys = orig_df[key_col_s1].astype(str).str.strip().str.upper() + "||" + orig_df["DDO_Name"].astype(str).str.strip()
                        orig_df["_selected"] = orig_keys.map(any_checked).fillna(False)
                        detail_df.drop(columns=["_temp_k"], inplace=True, errors="ignore")
                    else:
                        any_checked = detail_df.groupby(detail_df[key_col_dd].astype(str).str.strip().str.upper())["_selected"].any()
                        orig_keys = orig_df[key_col_s1].astype(str).str.strip().str.upper()
                        orig_df["_selected"] = orig_keys.map(any_checked).fillna(False)
        else:
            if self._current_view == "summary":
                model_df = model._df
                orig_df.at[orig_idx, "_selected"] = checked
                
                key_val = str(model_df.at[orig_idx, key_col_s1]).strip().upper()
                ddo_val = str(model_df.at[orig_idx, "DDO_Name"]).strip() if "DDO_Name" in model_df.columns else ""

                if not detail_df.empty:
                    if ddo_val and c_src:
                        mask = (detail_df[key_col_dd].astype(str).str.strip().str.upper() == key_val) & (detail_df[c_src].apply(clean_source_file).astype(str).str.strip() == ddo_val)
                        detail_df.loc[mask, "_selected"] = checked
                    else:
                        detail_df.loc[detail_df[key_col_dd].astype(str).str.strip().str.upper() == key_val, "_selected"] = checked
            else:  # detail view
                model_df = model._df
                detail_df.at[orig_idx, "_selected"] = checked
                
                key_val = str(model_df.at[orig_idx, key_col_dd]).strip().upper()
                ddo_val = clean_source_file(str(model_df.at[orig_idx, c_src])) if c_src and c_src in model_df.columns else ""

                if not orig_df.empty:
                    if ddo_val and "DDO_Name" in orig_df.columns:
                        det_mask = (detail_df[key_col_dd].astype(str).str.strip().str.upper() == key_val) & (detail_df[c_src].apply(clean_source_file).astype(str).str.strip() == ddo_val)
                        any_checked = detail_df.loc[det_mask, "_selected"].any()
                        sum_mask = (orig_df[key_col_s1].astype(str).str.strip().str.upper() == key_val) & (orig_df["DDO_Name"].astype(str).str.strip() == ddo_val)
                        if sum_mask.any():
                            orig_df.loc[sum_mask, "_selected"] = any_checked
                    else:
                        any_checked = detail_df.loc[detail_df[key_col_dd].astype(str).str.strip().str.upper() == key_val, "_selected"].any()
                        match_mask = (orig_df[key_col_s1].astype(str).str.strip().str.upper() == key_val)
                        if match_mask.any():
                            orig_df.loc[match_mask, "_selected"] = any_checked

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def run_analysis_core(self):
        return run_analysis_flag15(self._db, self._table, self._analysis_mode)

    def _run_analysis(self):
        choice, ok = QInputDialog.getItem(
            self,
            "Select Analysis Mode",
            "Choose which records to flag:",
            ["Account Number", "Party Name"],
            0,
            False
        )
        if not ok or not choice:
            self._status_label.setText("⚠️ Analysis canceled.")
            self._status_label.setStyleSheet("color: orange; font-size: 11px;")
            self._set_export_buttons_state(False)
            self._rerun_btn.setEnabled(True)
            self._progress.hide()
            return

        self._analysis_mode = choice
        self._current_view = "summary"
        self._view_toggle_btn.setText("Next 🡢")

        # Update card titles dynamically
        if self._analysis_mode == "Account Number":
            self._c_accs_title.setText("Flagged Accounts")
            self._c_names_title.setText("Unique DDOs")
        else:
            self._c_accs_title.setText("Flagged Parties")
            self._c_names_title.setText("Unique DDOs")

        self._status_label.setText("⏳  Running analysis…")
        self._status_label.setStyleSheet("color: yellow; font-size: 11px;")
        self._set_export_buttons_state(False)
        self._rerun_btn.setEnabled(False)
        self._progress.show()
        self._progress.setRange(0, 0)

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
            self._status_label.setText(f"❌ Analysis failed: {r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 11px;")
            return

        self._result = r
        self._show_result(self._result)

    def _show_result(self, r: dict):
        if r.get("error"):
            self._status_label.setText(f"{r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 11px;")
            return

        self._c_accs.setText(f"{r['unique_accounts']:,}" if self._analysis_mode == "Account Number" else f"{r['unique_names']:,}")
        self._c_names.setText(f"{r['flagged_df']['Number_of_DDOs'].nunique():,}" if not r['flagged_df'].empty and 'Number_of_DDOs' in r['flagged_df'].columns else "0")
        self._c_rows.setText(f"{r['total_cases']:,}")
        self._c_amount.setText(f"₹{merge_logic.format_indian_currency(r['total_amount'])}")

        self._result = r
        df   = r["flagged_df"]
        ddf  = r.get("detail_df", pd.DataFrame())

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not ddf.empty and "_selected" not in ddf.columns:
            ddf["_selected"] = True

        if r["total_cases"] == 0:
            self._status_label.setText("No multi-DDO records found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 11px;")
            self._populate_tree(pd.DataFrame())
            return

        self._status_label.setText(
            f"Details of Pay Bill Multi DDO "
            f"({r['total_cases']:,} unique items · {len(ddf):,} total rows)"
        )
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 11px;")

        if not self._filter_manager:
            from sheet_filter import SheetFilterManager
            self._filter_manager = SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)

        self._populate_tree(df)
        self._set_export_buttons_state("normal")

    def _get_detail_df(self):
        if not self._result or "detail_df" not in self._result or "flagged_df" not in self._result:
            return pd.DataFrame()

        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if summary_df.empty:
            return pd.DataFrame()

        cols_s1 = _resolve_cols(list(summary_df.columns))
        cols_dd = _resolve_cols(list(self._result["detail_df"].columns))
        if not cols_s1 or not cols_dd:
            return pd.DataFrame()

        key_col_s1 = cols_s1["account"] if self._analysis_mode == "Account Number" else cols_s1["name"]
        key_col_dd = cols_dd["account"] if self._analysis_mode == "Account Number" else cols_dd["name"]
        c_src = next((c for c in self._result["detail_df"].columns if c.lower().replace(" ", "_") in ("source_file", "source", "ddo_name", "ddo")), None)

        summary_clean = summary_df.copy()
        if "DDO_Name" in summary_clean.columns and c_src:
            summary_clean["_key"] = summary_clean[key_col_s1].astype(str).str.strip().str.upper() + "||" + summary_clean["DDO_Name"].astype(str).str.strip()
        else:
            summary_clean["_key"] = summary_clean[key_col_s1].astype(str).str.strip().str.upper()
        
        if "_selected" in summary_clean.columns:
            active_keys = summary_clean[summary_clean["_selected"] == True]["_key"].tolist()
            active_accs = summary_clean[summary_clean["_selected"] == True][key_col_s1].astype(str).str.strip().str.upper().tolist()
        else:
            active_keys = summary_clean["_key"].tolist()
            active_accs = summary_clean[key_col_s1].astype(str).str.strip().str.upper().tolist()

        seen_keys = set(active_keys)

        detail_df = self._result["detail_df"].copy()
        if "DDO_Name" in summary_clean.columns and c_src:
            detail_df["_key"] = detail_df[key_col_dd].astype(str).str.strip().str.upper() + "||" + detail_df[c_src].apply(clean_source_file).astype(str).str.strip()
        else:
            detail_df["_key"] = detail_df[key_col_dd].astype(str).str.strip().str.upper()
        
        filtered_detail = detail_df[detail_df["_key"].isin(seen_keys)].copy()
        filtered_detail["_acc_str"] = filtered_detail[key_col_dd].astype(str).str.strip().str.upper()
        
        filtered_detail["_sort_cat"] = pd.Categorical(
            filtered_detail["_acc_str"],
            categories=list(dict.fromkeys(active_accs)),
            ordered=True
        )
        
        COL_DATE = cols_dd.get("date", "")
        if COL_DATE and COL_DATE in filtered_detail.columns:
            filtered_detail["_temp_date"] = pd.to_datetime(filtered_detail[COL_DATE], errors='coerce', format="mixed", dayfirst=True)
            filtered_detail = (
                filtered_detail
                .sort_values(by=["_sort_cat", "_temp_date"], ascending=[True, True])
                .drop(columns=["_temp_date"])
            )
        else:
            filtered_detail = filtered_detail.sort_values(by="_sort_cat")
            
        filtered_detail = filtered_detail.drop(columns=["_sort_cat", "_key", "_acc_str"], errors="ignore")
        return filtered_detail

    def _populate_tree(self, df: pd.DataFrame):
        if self._result is None or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            if df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No flagged records found."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 200, "Party_Name(s)": 200,
                "Account_Number": 150, "Amount_Paid": 120, "Number_of_DDOs": 120,
                "DDO_Name": 220, "DDO_Share_Pct": 110, "Tx_Count": 85,
                "DDO_Total_Amount": 135, "Total_Account_Disbursed": 150
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_cols(cols)
            acc_col = cm.get("account", "")
            name_col = cm.get("name", "")
            amt_col = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            group_col = acc_col if self._analysis_mode == "Account Number" else name_col

            for idx, row in df.iterrows():
                group_val = str(row.get(group_col, "")).strip().upper()

                if group_val != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = group_val

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col, "DDO_Total_Amount", "Total_Account_Disbursed"):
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
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

        else:  # detail view
            detail_df = self._get_detail_df()
            if detail_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No checked records found in summary view."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in detail_df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 200,
                "Account_Number": 150, "Amount_Paid": 120, "Date_Of_Payment": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_cols(cols)
            acc_col  = cm.get("account", "")
            name_col = cm.get("name", "")
            amt_col  = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc  = None
            row_data  = []
            self.row_idx_map = []

            group_col = acc_col if self._analysis_mode == "Account Number" else name_col

            for idx, row in detail_df.iterrows():
                group_val = str(row.get(group_col, "")).strip().upper()

                if group_val != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc  = group_val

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
        return self._get_detail_df()

    def _get_checked_rows(self):
        if not self._result or "detail_df" not in self._result:
            return pd.DataFrame()
        raw_df = self._get_detail_df()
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
        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_15"
        self._set_export_buttons_state(False)

        from PySide6.QtCore import QThread, Signal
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
            self._status_label.setStyleSheet(f"color: {color}; font-size: 11px;")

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
            QMessageBox.critical(self, "Parse Error", "Could not parse voucher numbers. Expected combined format: 090/2055/072025-26/0008")
            return

        df_for_downloader = pd.DataFrame(download_records)

        import vou_downloader

        existing = getattr(self, '_downloader_popup', None)
        window_usable = False
        if existing is not None:
            try:
                _ = existing.windowTitle()
                window_usable = True
            except RuntimeError:
                self._downloader_popup = None
                existing = None

        if window_usable:
            worker = getattr(existing, 'worker_thread', None)
            active_workers = getattr(existing, 'active_workers_count', 0)
            thread_busy = (worker is not None and worker.is_alive() and active_workers > 0)
            if thread_busy:
                QMessageBox.warning(self, 'Download In Progress',
                    'The Voucher Downloader is still actively downloading.\n\n'
                    'Please wait for the current batch to finish.')
                existing.showNormal(); existing.raise_(); existing.activateWindow()
                return

            existing.preloaded_df = df_for_downloader
            if hasattr(existing, 'excel_label'):
                existing.excel_label.setText(f'Preloaded Data: {len(df_for_downloader)} records')
                existing.excel_label.setStyleSheet('color: #10b981;')
            existing.showNormal(); existing.raise_(); existing.activateWindow()

            idle = (worker is not None and worker.is_alive() and active_workers == 0)
            existing.start_thread(run_failed=False)
            if idle and hasattr(self, '_status_label'):
                self._status_label.setText(
                    f'Sending {len(df_for_downloader)} voucher(s) to active browser session...')
                self._status_label.setStyleSheet('color: #10b981; font-size: 11px;')
            return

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
            print(f"Error opening voucher downloader: {e}")

    def _toggle_view(self):
        from PySide6.QtCore import QTimer
        if not self._result or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            self._summary_scroll_pos = self._tree.verticalScrollBar().value()
            self._current_view = "detail"
            self._view_toggle_btn.setText("🡠 Back")
            self._populate_tree(self._result["detail_df"])
        else:
            self._current_view = "summary"
            self._view_toggle_btn.setText("Next 🡢")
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

    def _on_table_cell_clicked(self, index):
        if self._current_view == "detail":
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


