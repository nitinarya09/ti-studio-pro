# -*- coding: utf-8 -*-
import os
import re
import sqlite3
import pandas as pd
from flag_bill_type_base import _resolve_columns, PandasTableModel, AnalysisWorker
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QProgressBar, QTableView, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer

import export_helper
import sheet_filter
import merge_logic
import settings_manager
import indic_name_normalizer


# ─────────────────────────────────────────────────────────────────────────────
# COLUMN RESOLVER (EXTENDED WITH PARTY CODE)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_cols(df_columns: list) -> dict:
    cols = _resolve_columns(df_columns)
    norm_map = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}
    code_col = next(
        (norm_map[c] for c in ["party_code","partycode","code"] if c in norm_map),
        None
    )
    if code_col:
        cols["code"] = code_col
    return cols


# ─────────────────────────────────────────────────────────────────────────────
# COMMON SYNTHESIS FUNCTION FOR SUMMARY & DETAIL (CHECK 14)
# ─────────────────────────────────────────────────────────────────────────────
def _build_flag14_summary_and_detail(flagged_df_all, c_acc, c_code, c_amt, c_name=None, c_date=None, c_vch=None):
    if flagged_df_all is None or flagged_df_all.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    flagged_df_all["_acc_clean"] = flagged_df_all[c_acc].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    flagged_df_all["_code_clean"] = flagged_df_all[c_code].astype(str).str.strip()
    has_name = bool(c_name and c_name in flagged_df_all.columns)
    if has_name:
        flagged_df_all["_name_clean"] = flagged_df_all[c_name].astype(str).str.strip()
    else:
        flagged_df_all["_name_clean"] = ""

    # Pre-cluster accounts to determine whether multiple codes belong to the same person or different people
    acc_cluster_maps = {}
    valid_accs = set()

    for acc, grp in flagged_df_all.groupby("_acc_clean"):
        if has_name:
            name_counts = dict(grp["_name_clean"].value_counts())
            name_counts = {k: v for k, v in name_counts.items() if k and k not in ('', 'nan', 'None')}
        else:
            name_counts = {}

        if name_counts:
            c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts)
        else:
            c_res = {
                "clusters": [],
                "is_deviation": True,
                "distinct_count": int(grp["_code_clean"].nunique()),
                "max_deviation": 100.0 if int(grp["_code_clean"].nunique()) >= 2 else 0.0,
                "name_to_cluster": {}
            }

        try:
            filter_same = settings_manager.get_setting("flag_14", "filter_same_beneficiary", False)
        except Exception:
            filter_same = False

        # If names are available, and all party codes belong to the exact same beneficiary (0 deviation):
        if filter_same and name_counts and not c_res.get("is_deviation") and c_res.get("distinct_count", 1) <= 1:
            continue

        valid_accs.add(acc)

        name_to_cl = c_res.get("name_to_cluster", {})
        cl_by_id = {cl["cluster_id"]: cl for cl in c_res.get("clusters", [])}
        primary_cl = max(c_res.get("clusters", []), key=lambda cl: cl.get("tx_count", 1)) if c_res.get("clusters") else None
        primary_cid = primary_cl["cluster_id"] if primary_cl else 1
        primary_canonical = primary_cl["canonical_name"] if primary_cl else ""
        max_dev = c_res.get("max_deviation", 0.0)
        distinct_beneficiaries = c_res.get("distinct_count", 1)

        acc_cluster_maps[acc] = (name_to_cl, cl_by_id, primary_cid, primary_canonical, max_dev, distinct_beneficiaries)

    if not valid_accs:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    flagged_df_all = flagged_df_all[flagged_df_all["_acc_clean"].isin(valid_accs)].copy()

    # Tag rows with clusters and deviations
    row_clusters = []
    row_devs = []

    for idx, row in flagged_df_all.iterrows():
        acc = str(row.get("_acc_clean", "")).strip()
        n_clean = str(row.get("_name_clean", "")).strip()
        cl_info = acc_cluster_maps.get(acc)
        if cl_info:
            name_to_cl, cl_by_id, primary_cid, primary_canonical, m_dev, d_benef = cl_info
            cid = name_to_cl.get(n_clean, 1)
            cl_obj = cl_by_id.get(cid)
            c_name_val = cl_obj["canonical_name"] if cl_obj else n_clean
            if cid == primary_cid:
                row_clusters.append(f"Cluster {cid}: {c_name_val} (Primary Beneficiary)" if c_name_val else f"Cluster {cid} (Primary)")
                row_devs.append(0.0)
            else:
                row_clusters.append(f"Cluster {cid}: {c_name_val} [Doubtful Conflict]" if c_name_val else f"Cluster {cid} [Doubtful Conflict]")
                row_devs.append(round(indic_name_normalizer.calculate_name_deviation(n_clean, primary_canonical), 2))
        else:
            row_clusters.append("Cluster 1")
            row_devs.append(0.0)

    flagged_df_all["Beneficiary_Cluster"] = row_clusters
    flagged_df_all["Deviation"] = row_devs

    summary_records = []
    for acc, grp in flagged_df_all.groupby("_acc_clean"):
        tot_acc_disbursed = round(float(pd.to_numeric(grp[c_amt], errors="coerce").fillna(0).sum()), 2)
        distinct_codes = int(grp["_code_clean"].nunique())
        cl_info = acc_cluster_maps.get(acc, ({}, {}, 1, "", 0.0, 1))
        name_to_cl, cl_by_id, primary_cid, primary_canonical, max_dev, distinct_benef = cl_info

        for code, code_rows in grp.groupby("_code_clean"):
            tx_cnt = len(code_rows)
            code_tot_amt = round(float(pd.to_numeric(code_rows[c_amt], errors="coerce").fillna(0).sum()), 2)
            share_pct = round((code_tot_amt / tot_acc_disbursed) * 100.0, 2) if tot_acc_disbursed > 0 else 0.0

            # Exemplar transaction (highest amount)
            c_amounts = pd.to_numeric(code_rows[c_amt], errors="coerce").fillna(0)
            best_idx = c_amounts.idxmax()
            exemplar_row = code_rows.loc[best_idx].to_dict()

            # Party name for this code
            code_party_name = code_rows[c_name].iloc[0] if (has_name and c_name in code_rows.columns) else ""
            n_clean = str(code_rows["_name_clean"].iloc[0]).strip() if has_name else ""
            cid = name_to_cl.get(n_clean, 1)
            cl_obj = cl_by_id.get(cid)
            canonical_name = cl_obj["canonical_name"] if cl_obj else n_clean

            if cid == primary_cid:
                code_dev = 0.0
                cluster_label = f"Cluster {cid}: {canonical_name} (Primary Beneficiary)" if canonical_name else f"Cluster {cid} (Primary)"
            else:
                code_dev = round(indic_name_normalizer.calculate_name_deviation(n_clean, primary_canonical), 2)
                cluster_label = f"Cluster {cid}: {canonical_name} [Doubtful Conflict]" if canonical_name else f"Cluster {cid} [Doubtful Conflict]"

            rep = exemplar_row.copy()
            rep[c_acc] = grp[c_acc].iloc[0]
            rep[c_code] = code_rows[c_code].iloc[0]
            if has_name and c_name:
                rep[c_name] = code_party_name
            rep["Deviation"] = code_dev
            rep["Beneficiary_Cluster"] = cluster_label
            rep["Party_Share_Pct"] = share_pct
            rep["Tx_Count"] = tx_cnt
            rep["Code_Total_Amount"] = code_tot_amt
            rep["Distinct_Codes_Count"] = distinct_codes
            rep["Distinct_Beneficiaries_Count"] = distinct_benef
            rep["Total_Account_Disbursed"] = tot_acc_disbursed
            rep["_acc_max_dev"] = max_dev

            summary_records.append(rep)

    screen1_df = pd.DataFrame(summary_records)
    if screen1_df.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    # Sort summary: Accounts with highest identity deviation first, then distinct beneficiaries, distinct codes, amount
    # within account: primary baseline first (highest code amount / tx count descending), followed by doubtful conflicts
    screen1_df = screen1_df.sort_values(
        by=["_acc_max_dev", "Distinct_Beneficiaries_Count", "Distinct_Codes_Count", "Total_Account_Disbursed", c_acc, "Code_Total_Amount", "Tx_Count", "Deviation"],
        ascending=[False, False, False, False, True, False, False, False]
    ).drop(columns=["_acc_max_dev"], errors="ignore").reset_index(drop=True)

    # Primary column ordering
    primary_cols = [
        c_acc,
        c_name if (has_name and c_name in screen1_df.columns) else "Party_Name",
        c_code,
        "Deviation",
        "Party_Share_Pct",
        "Tx_Count",
        c_amt,
        "Code_Total_Amount",
        "Beneficiary_Cluster",
        "Distinct_Codes_Count",
        "Distinct_Beneficiaries_Count",
        "Total_Account_Disbursed"
    ]
    if c_vch and c_vch in screen1_df.columns:
        primary_cols.append(c_vch)
    if c_date and c_date in screen1_df.columns:
        primary_cols.append(c_date)

    all_cols = list(screen1_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    screen1_df = screen1_df[ordered_cols]

    # Tag flagged_df_all with Code_Total_Amount for detail sorting
    acc_order = {acc: i for i, acc in enumerate(screen1_df[c_acc].astype(str).str.strip().unique())}
    flagged_df_all["_sort_rank"] = flagged_df_all[c_acc].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    code_amt_map = {}
    for idx, r in screen1_df.iterrows():
        key = (str(r[c_acc]).strip(), str(r[c_code]).strip())
        code_amt_map[key] = r["Code_Total_Amount"]

    flagged_df_all["_code_tot_amt"] = [
        code_amt_map.get((str(a).strip(), str(c).strip()), 0.0)
        for a, c in zip(flagged_df_all[c_acc], flagged_df_all[c_code])
    ]

    if c_date and c_date in flagged_df_all.columns:
        flagged_df_all["_dt_sort"] = merge_logic.fast_vectorized_date_parse(flagged_df_all[c_date])
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "_code_tot_amt", "_dt_sort"],
            ascending=[True, False, True]
        ).drop(columns=["_acc_clean", "_code_clean", "_name_clean", "_sort_rank", "_code_tot_amt", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "_code_tot_amt", c_code],
            ascending=[True, False, True]
        ).drop(columns=["_acc_clean", "_code_clean", "_name_clean", "_sort_rank", "_code_tot_amt"], errors="ignore").reset_index(drop=True)

    total_cases = len(screen1_df)
    detail_rows = len(detail_df)
    unique_accounts = int(screen1_df[c_acc].nunique())
    unique_codes = int(screen1_df[c_code].nunique())
    total_amount = round(float(pd.to_numeric(detail_df[c_amt], errors="coerce").fillna(0).sum()), 2)

    return screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_codes, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis_flag14(db_name: str, table_name: str) -> dict:
    # ── Attempt 1: High-Performance DuckDB SIMD Engine directly on SQLite ────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb
            import settings_manager
            min_party_codes = settings_manager.get_setting("flag_14", "min_party_codes", 2)
            try:
                min_party_codes = int(min_party_codes)
            except Exception:
                min_party_codes = 2

            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE, READ_ONLY);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_cols(table_cols)
            if cols and "account" in cols and "code" in cols and "amount" in cols and "bill_type" in cols:
                c_acc = cols["account"]
                c_code = cols["code"]
                c_amt = cols["amount"]
                c_bt = cols["bill_type"]
                c_name = cols.get("name")
                c_date = cols.get("date")
                c_vch = cols.get("voucher")

                excl_filter = ""
                try:
                    excl_enabled = settings_manager.get_setting("global_exclusions", "enabled")
                    excl_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
                    clean_kws = [re.escape(str(k).strip()) for k in excl_kws if str(k).strip()]
                    if excl_enabled and clean_kws and c_name:
                        regex_pattern = "(?i)(" + "|".join(clean_kws) + ")"
                        con.execute(f"""
                        CREATE TEMP TABLE _distinct_parties AS
                        SELECT DISTINCT "{c_name}", trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) as _acc
                        FROM sqldb."{table_name}"
                        WHERE "{c_name}" IS NOT NULL AND trim(CAST("{c_name}" AS VARCHAR)) != '';

                        CREATE TEMP TABLE _excluded_accs AS
                        SELECT DISTINCT _acc
                        FROM _distinct_parties
                        WHERE _acc IS NOT NULL AND _acc != ''
                          AND regexp_matches("{c_name}", $${regex_pattern}$$);
                        """)
                        excl_filter = f"""
                        AND trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) NOT IN (SELECT _acc FROM _excluded_accs WHERE _acc IS NOT NULL)
                        AND NOT regexp_matches(CAST("{c_name}" AS VARCHAR), $${regex_pattern}$$)
                        """
                except Exception as e_excl:
                    print(f"[FLAG_14] DuckDB exclusion filtering notice: {e_excl}")

                sql = f"""
                CREATE TEMP TABLE distinct_acc_codes AS
                SELECT 
                    trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) AS _acc_norm,
                    trim(CAST("{c_code}" AS VARCHAR)) AS _code_norm
                FROM sqldb."{table_name}"
                WHERE lower(trim(CAST("{c_bt}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                  AND "{c_acc}" IS NOT NULL 
                  AND length(trim(CAST("{c_acc}" AS VARCHAR))) >= 4
                  AND trim(CAST("{c_acc}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  AND "{c_code}" IS NOT NULL 
                  AND trim(CAST("{c_code}" AS VARCHAR)) != ''
                  {excl_filter}
                GROUP BY 1, 2;

                CREATE TEMP TABLE cand_accs AS
                SELECT _acc_norm
                FROM distinct_acc_codes
                GROUP BY _acc_norm
                HAVING count(DISTINCT _code_norm) >= {min_party_codes};

                SELECT *
                FROM sqldb."{table_name}"
                WHERE lower(trim(CAST("{c_bt}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                  AND trim(regexp_replace(regexp_replace(CAST("{c_acc}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) IN (SELECT _acc_norm FROM cand_accs);
                """
                detail_df_raw = con.execute(sql).df()
                con.close()

                if detail_df_raw.empty:
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty,
                        "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_codes": 0,
                        "total_amount": 0.0, "error": None
                    }

                screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_codes, total_amount = _build_flag14_summary_and_detail(
                    detail_df_raw, c_acc, c_code, c_amt, c_name, c_date, c_vch
                )

                return {
                    "flagged_df": screen1_df,
                    "detail_df": detail_df,
                    "total_cases": total_cases,
                    "detail_rows": detail_rows,
                    "unique_accounts": unique_accounts,
                    "unique_codes": unique_codes,
                    "total_amount": total_amount,
                    "error": None
                }
            con.close()
        except Exception as e:
            print(f"[flag_14] DuckDB attempt notice: {e}")

    # ── Attempt 2: Fallback via merge_logic / cached DataFrame ───────────────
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
                "unique_codes"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        columns = list(df.columns)
        cols = _resolve_cols(columns)
        
        missing = [k for k in ("account", "amount", "bill_type") if k not in cols]
        if missing or "code" not in cols:
            missing_cols = list(missing)
            if "code" not in cols:
                missing_cols.append("Party_Code")
            return {"error": (
                f"Required columns not found ({', '.join(missing_cols)}).\n"
                f"Columns in database: {', '.join(columns)}"
            )}

        COL_ACC  = cols["account"]
        COL_CODE = cols["code"]
        COL_AMT  = cols["amount"]
        COL_BT   = cols["bill_type"]
        COL_NAME = cols.get("name")
        COL_DATE = cols.get("date", "")
        COL_VCH  = cols.get("voucher", "")
    except Exception as e:
        return {"error": f"Error loading database from cache:\n{e}"}

    try:
        # First filter only Pay Bill and वेतन बिल (case-insensitive and stripped)
        df_filtered = df[df[COL_BT].astype(str).str.strip().str.lower().isin(['pay bill', 'वेतन बिल', 'pay bills'])].copy()
        
        if df_filtered.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_codes"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        df_filtered["_acc"]  = df_filtered[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_filtered["_code"] = df_filtered[COL_CODE].astype(str).str.strip()

        invalid_accs = {'', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-'}
        df_filtered = df_filtered[~df_filtered["_acc"].isin(invalid_accs) & (df_filtered["_acc"].str.len() >= 4)]
        df_filtered = df_filtered[df_filtered["_code"] != '']

        # Group by account and count unique codes within the filtered subset
        import settings_manager
        min_party_codes = settings_manager.get_setting("flag_14", "min_party_codes") or 2
        try:
            min_party_codes = int(min_party_codes)
        except Exception:
            min_party_codes = 2

        code_counts = df_filtered.groupby("_acc")["_code"].nunique()
        flagged_accs = set(code_counts[code_counts >= min_party_codes].index)

        if not flagged_accs:
            empty = pd.DataFrame()
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_codes"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        flagged_df_all = df_filtered[df_filtered["_acc"].isin(flagged_accs)].copy()

        screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_codes, total_amount = _build_flag14_summary_and_detail(
            flagged_df_all, COL_ACC, COL_CODE, COL_AMT, COL_NAME, COL_DATE, COL_VCH
        )

        return {
            "flagged_df"     : screen1_df,
            "detail_df"      : detail_df,
            "total_cases"    : total_cases,
            "detail_rows"    : detail_rows,
            "unique_accounts": unique_accounts,
            "unique_codes"   : unique_codes,
            "total_amount"   : total_amount,
            "error"          : None,
        }
    except Exception as e:
        return {"error": f"Error during in-memory analysis:\n{e}"}


# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────
class Flag14UI(QWidget):
    FLAG_NUM = 14
    FLAG_TITLE   = "Pay Bill (Multi Party Code)"
    SUBTITLE     = "Pay Bill / वेतन बिल accounts linked to more than one distinct Party Code"
    ACCENT       = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME     = "Flag18_Pay_Bill_Multi_PartyCode"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self._db = db_name
        self._table = table_name
        self._result = None
        self._filter_manager = None
        self._current_view = "summary"  # "summary" or "detail"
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

        self._c_accs   = self._make_card(cards_layout, "Account Numbers",   "—")
        self._c_names  = self._make_card(cards_layout, "Party Codes",        "—")
        self._c_rows   = self._make_card(cards_layout, "Total Flagged Rows", "—")
        self._c_amount = self._make_card(cards_layout, "Total Amount (₹)",   "—")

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
        self._tree.clicked.connect(self._on_table_cell_clicked)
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

    def _on_settings_click(self):
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(14, self)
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
            print(f"Error preparing raw flagged rows for Flag 18 export: {e}")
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
            detail_df = self._result["detail_df"]

            model_df["_selected"] = checked
            orig_df["_selected"] = checked

            if not detail_df.empty:
                cols = _resolve_cols(list(detail_df.columns))
                cols_s1 = _resolve_cols(list(orig_df.columns))
                if cols and cols_s1 and "code" in cols and "code" in cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_code_s1 = cols_s1["code"]
                    c_acc = cols["account"]
                    c_code = cols["code"]
                    
                    checked_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_code_s1].astype(str).str.strip()
                    detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_code].astype(str).str.strip()
                    detail_df.loc[detail_keys.isin(checked_keys), "_selected"] = checked
        else:  # detail view
            detail_df = self._result["detail_df"]
            orig_df = self._result["flagged_df"]

            model_df["_selected"] = checked
            detail_df.loc[model_df.index, "_selected"] = checked

            if not orig_df.empty:
                cols = _resolve_cols(list(detail_df.columns))
                cols_s1 = _resolve_cols(list(orig_df.columns))
                if cols and cols_s1 and "code" in cols and "code" in cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_code_s1 = cols_s1["code"]
                    c_acc = cols["account"]
                    c_code = cols["code"]
                    
                    checked_keys = model_df[c_acc].astype(str).str.strip() + "||" + model_df[c_code].astype(str).str.strip()
                    orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_code_s1].astype(str).str.strip()
                    orig_df.loc[orig_keys.isin(checked_keys), "_selected"] = checked

        model.layoutChanged.emit()

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_check_changed(self, row=None, orig_idx=None, checked=None):
        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        if row is None or orig_idx is None or checked is None:
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                detail_df = self._result["detail_df"]
                
                orig_df["_selected"] = model_df["_selected"]
                
                if not detail_df.empty:
                    cols = _resolve_cols(list(detail_df.columns))
                    if cols and "code" in cols:
                        c_acc = cols["account"]
                        c_code = cols["code"]
                        cols_s1 = _resolve_cols(list(orig_df.columns))
                        c_acc_s1 = cols_s1["account"]
                        c_code_s1 = cols_s1["code"]
                        
                        orig_df["_key"] = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_code_s1].astype(str).str.strip()
                        sel_series = orig_df.set_index("_key")["_selected"]
                        
                        detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_code].astype(str).str.strip()
                        detail_df["_selected"] = detail_keys.map(sel_series).fillna(False)
            else:  # detail view
                model_df = model._df
                detail_df = self._result["detail_df"]
                orig_df = self._result["flagged_df"]
                
                for r_idx, o_idx in enumerate(self.row_idx_map):
                    if o_idx is not None and not isinstance(o_idx, dict):
                        detail_df.at[o_idx, "_selected"] = model_df.at[o_idx, "_selected"]
                        
                if not detail_df.empty and not orig_df.empty:
                    cols = _resolve_cols(list(detail_df.columns))
                    cols_s1 = _resolve_cols(list(orig_df.columns))
                    if cols and cols_s1 and "code" in cols and "code" in cols_s1:
                        c_acc = cols["account"]
                        c_code = cols["code"]
                        c_acc_s1 = cols_s1["account"]
                        c_code_s1 = cols_s1["code"]
                        
                        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_code].astype(str).str.strip()
                        any_checked = detail_df.groupby("_key")["_selected"].any()
                        
                        orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_code_s1].astype(str).str.strip()
                        orig_df["_selected"] = orig_keys.map(any_checked).fillna(False)
        else:
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                detail_df = self._result["detail_df"]
                
                orig_df.at[orig_idx, "_selected"] = checked
                
                cols_s1 = _resolve_cols(list(model_df.columns))
                c_acc_s1 = cols_s1["account"]
                c_code_s1 = cols_s1["code"]
                
                acc_val = str(model_df.at[orig_idx, c_acc_s1]).strip()
                code_val = str(model_df.at[orig_idx, c_code_s1]).strip()
                
                if not detail_df.empty:
                    cols = _resolve_cols(list(detail_df.columns))
                    if cols and "code" in cols:
                        c_acc = cols["account"]
                        c_code = cols["code"]
                        mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                               (detail_df[c_code].astype(str).str.strip() == code_val)
                        detail_df.loc[mask, "_selected"] = checked
            else:  # detail view
                model_df = model._df
                detail_df = self._result["detail_df"]
                orig_df = self._result["flagged_df"]
                
                detail_df.at[orig_idx, "_selected"] = checked
                
                cols = _resolve_cols(list(model_df.columns))
                c_acc = cols["account"]
                c_code = cols["code"]
                
                acc_val = str(model_df.at[orig_idx, c_acc]).strip()
                code_val = str(model_df.at[orig_idx, c_code]).strip()
                
                acc_mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                           (detail_df[c_code].astype(str).str.strip() == code_val)
                any_checked = detail_df.loc[acc_mask, "_selected"].any()
                
                if not orig_df.empty:
                    cols_s1 = _resolve_cols(list(orig_df.columns))
                    if cols_s1 and "code" in cols_s1:
                        c_acc_s1 = cols_s1["account"]
                        c_code_s1 = cols_s1["code"]
                        match_mask = (orig_df[c_acc_s1].astype(str).str.strip() == acc_val) & \
                                     (orig_df[c_code_s1].astype(str).str.strip() == code_val)
                        if match_mask.any():
                            orig_df.loc[match_mask, "_selected"] = any_checked

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def run_analysis_core(self):
        return run_analysis_flag14(self._db, self._table)

    def _run_analysis(self):
        self._current_view = "summary"
        self._view_toggle_btn.setText("Next 🡢")

        self._status_label.setText("⏳  Running analysis…")
        self._status_label.setStyleSheet("color: yellow; font-size: 12px;")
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
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r
        self._show_result(self._result)

    def _show_result(self, r: dict):
        if r.get("error"):
            self._status_label.setText(f"{r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._c_accs.setText(f"{r['unique_accounts']:,}")
        self._c_names.setText(f"{r.get('unique_codes', 0):,}")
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
            self._status_label.setText("No suspicious accounts found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        self._status_label.setText(
            f"Details of Pay Bill Multi Party Code "
            f"({r['total_cases']:,} unique combos · {len(ddf):,} total rows)"
        )
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")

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
        if not cols_s1 or not cols_dd or "code" not in cols_s1 or "code" not in cols_dd:
            return pd.DataFrame()

        c_acc_s1 = cols_s1["account"]
        c_code_s1 = cols_s1["code"]
        c_acc = cols_dd["account"]
        c_code = cols_dd["code"]

        summary_clean = summary_df.copy()
        summary_clean["_key"] = summary_clean[c_acc_s1].astype(str).str.strip() + "||" + summary_clean[c_code_s1].astype(str).str.strip()
        
        if "_selected" in summary_clean.columns:
            active_keys = summary_clean[summary_clean["_selected"] == True]["_key"].tolist()
            active_accs = summary_clean[summary_clean["_selected"] == True][c_acc_s1].astype(str).str.strip().tolist()
        else:
            active_keys = summary_clean["_key"].tolist()
            active_accs = summary_clean[c_acc_s1].astype(str).str.strip().tolist()

        seen_keys = set(active_keys)

        detail_df = self._result["detail_df"].copy()
        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_code].astype(str).str.strip()
        
        filtered_detail = detail_df[detail_df["_key"].isin(seen_keys)].copy()
        filtered_detail["_acc_str"] = filtered_detail[c_acc].astype(str).str.strip()
        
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
            
        filtered_detail = filtered_detail.drop(columns=["_sort_cat", "_key", "_acc_str"])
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
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180,
                "Account_Number": 150, "Amount_Paid": 115,
                "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_cols(cols)
            acc_col = cm.get("account", "")
            amt_col = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            for idx, row in df.iterrows():
                acc = str(row.get(acc_col, ""))

                if acc != prev_acc:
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
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180,
                "Account_Number": 150, "Amount_Paid": 115,
                "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_cols(cols)
            acc_col  = cm.get("account", "")
            code_col = cm.get("code", "")
            amt_col  = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc  = None
            row_data  = []
            self.row_idx_map = []

            for idx, row in detail_df.iterrows():
                acc  = str(row.get(acc_col, "")).strip()

                # Blank separator between different accounts
                if acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc  = acc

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
        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_14"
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



