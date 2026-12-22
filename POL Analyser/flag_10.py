# -*- coding: utf-8 -*-
import os
import sqlite3
import pandas as pd
from flag_bill_type_base import PandasTableModel, AnalysisWorker, _resolve_columns
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QProgressBar, QTableView, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
import export_helper
import sheet_filter
import merge_logic


# ─────────────────────────────────────────────────────────────────────────────
# COLUMN RESOLVER
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_cols(df_columns: list) -> dict | None:
    norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}
    targets = {
        "account": ["account_number", "accountnumber", "account_no", "acc_number"],
        "name"   : ["party_name", "partyname", "beneficiary_name", "name"],
        "amount" : ["amount_paid", "amountpaid", "amount", "amt_paid"],
        "bill_type": ["bill_type", "billtype", "bill_category"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "voucherno"],
        "date": ["date_of_payment", "dateofpayment", "payment_date", "date"]
    }
    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm:
                resolved[key] = norm[candidate]
                break
        if key not in resolved and key not in ("voucher", "date"):
            return None
    return resolved


# ─────────────────────────────────────────────────────────────────────────────
# COMMON SYNTHESIS FUNCTION FOR SUMMARY & DETAIL (CHECK 10)
# ─────────────────────────────────────────────────────────────────────────────
def _build_flag10_summary_and_detail(flagged_df_all, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE=None, COL_VCH=None):
    if flagged_df_all is None or flagged_df_all.empty or not flagged_acc_info:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    import indic_name_normalizer

    # Pre-map clusters for fast row tagging in detail_df
    acc_cluster_maps = {}
    for acc, c_res in flagged_acc_info.items():
        name_to_cl = c_res.get("name_to_cluster", {})
        cl_by_id = {cl["cluster_id"]: cl for cl in c_res.get("clusters", [])}
        primary_cl = max(c_res.get("clusters", []), key=lambda cl: cl.get("tx_count", 1))
        primary_cid = primary_cl["cluster_id"]
        primary_canonical = primary_cl["canonical_name"]
        acc_cluster_maps[acc] = (name_to_cl, cl_by_id, primary_cid, primary_canonical, c_res.get("max_deviation", 0.0))

    row_clusters = []
    row_devs = []

    for idx, row in flagged_df_all.iterrows():
        acc = str(row.get("_acc_norm", "")).strip()
        n_norm = str(row.get("_name_norm", "")).strip()
        cl_info = acc_cluster_maps.get(acc)
        if cl_info:
            name_to_cl, cl_by_id, primary_cid, primary_canonical, m_dev = cl_info
            cid = name_to_cl.get(n_norm, 1)
            cl_obj = cl_by_id.get(cid)
            c_name = cl_obj["canonical_name"] if cl_obj else n_norm
            if cid == primary_cid:
                row_clusters.append(f"Cluster {cid}: {c_name} (Primary Beneficiary)")
                row_devs.append(0.0)
            else:
                row_clusters.append(f"Cluster {cid}: {c_name} [Doubtful Conflict]")
                row_devs.append(round(indic_name_normalizer.calculate_name_deviation(n_norm, primary_canonical), 2))
        else:
            row_clusters.append("Cluster 1")
            row_devs.append(0.0)

    flagged_df_all["Beneficiary_Cluster"] = row_clusters
    flagged_df_all["Deviation"] = row_devs

    # Generate 1 representative transaction per distinct name entry type under each account group
    summary_records = []
    for acc, grp in flagged_df_all.groupby("_acc_norm"):
        c_res = flagged_acc_info.get(acc)
        if not c_res:
            continue

        tot_acc_disbursed = round(float(pd.to_numeric(grp[COL_AMOUNT], errors="coerce").fillna(0).sum()), 2)
        distinct_count = c_res.get("distinct_count", 2)
        max_dev = c_res.get("max_deviation", 0.0)
        name_to_cl = c_res.get("name_to_cluster", {})
        cl_by_id = {cl["cluster_id"]: cl for cl in c_res.get("clusters", [])}

        # Primary baseline cluster has the highest transaction count on this account
        primary_cluster = max(c_res.get("clusters", []), key=lambda cl: cl.get("tx_count", 1))
        primary_cid = primary_cluster["cluster_id"]
        primary_canonical = primary_cluster["canonical_name"]

        for raw_name_norm, name_rows in grp.groupby("_name_norm"):
            tx_cnt = len(name_rows)
            name_tot_amt = round(float(pd.to_numeric(name_rows[COL_AMOUNT], errors="coerce").fillna(0).sum()), 2)
            party_share = round((name_tot_amt / tot_acc_disbursed * 100.0) if tot_acc_disbursed > 0 else 0.0, 2)

            # Exemplar transaction for this specific name entry (highest amount)
            c_amounts = pd.to_numeric(name_rows[COL_AMOUNT], errors="coerce").fillna(0)
            best_idx = c_amounts.idxmax()
            exemplar_row = name_rows.loc[best_idx].to_dict()

            cid = name_to_cl.get(raw_name_norm, 1)
            cl_obj = cl_by_id.get(cid)
            canonical_name = cl_obj["canonical_name"] if cl_obj else raw_name_norm

            # Calculate semantic deviation relative to the primary account holder
            if cid == primary_cid:
                row_dev = 0.0
                cluster_label = f"Cluster {cid}: {canonical_name} (Primary Beneficiary)"
            else:
                row_dev = round(indic_name_normalizer.calculate_name_deviation(raw_name_norm, primary_canonical), 2)
                cluster_label = f"Cluster {cid}: {canonical_name} [Doubtful Conflict]"

            rep = exemplar_row.copy()
            rep[COL_ACC] = grp[COL_ACC].iloc[0]
            rep[COL_NAME] = name_rows[COL_NAME].iloc[0]  # The exact raw name of this entry type
            rep["Deviation"] = f"{row_dev:.2f}%"
            rep["Party_Share_Pct"] = f"{party_share:.2f}%"
            rep["Tx_Count"] = tx_cnt
            rep["Name_Total_Amount"] = name_tot_amt
            rep["Beneficiary_Cluster"] = cluster_label
            rep["Distinct_Beneficiaries_Count"] = distinct_count
            rep["Total_Account_Disbursed"] = tot_acc_disbursed
            rep["_acc_max_dev"] = max_dev
            rep["_is_primary"] = 1 if cid == primary_cid else 0

            summary_records.append(rep)

    screen1_df = pd.DataFrame(summary_records)
    if screen1_df.empty:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    # Sort screen1_df: Accounts where maximum difference is there are displayed first.
    # Within each account group, primary baseline anchor is Row 1 (_is_primary descending, Tx_Count descending, Name_Total_Amount descending),
    # followed by secondary / doubtful conflict entries.
    screen1_df = screen1_df.sort_values(
        by=["_acc_max_dev", "Distinct_Beneficiaries_Count", "Total_Account_Disbursed", COL_ACC, "_is_primary", "Tx_Count", "Name_Total_Amount"],
        ascending=[False, False, False, True, False, False, False]
    ).drop(columns=["_acc_max_dev", "_is_primary"], errors="ignore").reset_index(drop=True)

    # Clean and prioritize column layout in screen1_df
    primary_cols = [
        COL_ACC, COL_NAME, "Deviation", "Party_Share_Pct", "Tx_Count", COL_AMOUNT,
        "Name_Total_Amount", "Beneficiary_Cluster"
    ]
    if COL_VCH and COL_VCH in screen1_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in screen1_df.columns:
        primary_cols.append(COL_DATE)
    primary_cols.extend(["Distinct_Beneficiaries_Count", "Total_Account_Disbursed"])

    all_cols = list(screen1_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    screen1_df = screen1_df[ordered_cols]

    # Sort detail_df to match summary account order, then by deviation descending, cluster, and date
    acc_order = {acc: i for i, acc in enumerate(screen1_df[COL_ACC].astype(str).str.strip().unique())}
    flagged_df_all["_sort_rank"] = flagged_df_all[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    if COL_DATE and COL_DATE in flagged_df_all.columns:
        flagged_df_all["_dt_sort"] = merge_logic.fast_vectorized_date_parse(flagged_df_all[COL_DATE])
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "Deviation", "Beneficiary_Cluster", "_dt_sort"],
            ascending=[True, False, True, True]
        ).drop(columns=["_acc_norm", "_name_norm", "_sort_rank", "_dt_sort"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "Deviation", "Beneficiary_Cluster", COL_NAME],
            ascending=[True, False, True, True]
        ).drop(columns=["_acc_norm", "_name_norm", "_sort_rank"], errors="ignore").reset_index(drop=True)

    detail_primary_cols = [
        COL_ACC, COL_NAME, "Deviation", "Beneficiary_Cluster", COL_AMOUNT
    ]
    if COL_VCH and COL_VCH in detail_df.columns:
        detail_primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in detail_df.columns:
        detail_primary_cols.append(COL_DATE)

    det_all_cols = list(detail_df.columns)
    det_ordered = [c for c in detail_primary_cols if c in det_all_cols]
    for c in det_all_cols:
        if c not in det_ordered and not str(c).startswith("_"):
            det_ordered.append(c)
    detail_df = detail_df[det_ordered]

    total_cases = len(screen1_df)
    detail_rows = len(detail_df)
    unique_accounts = len(flagged_acc_info)
    unique_benef = screen1_df[COL_NAME].nunique()
    total_amount = round(float(detail_df[COL_AMOUNT].sum()), 2)

    return screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount


# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION  (filtered for Pay Bill and वेतन बिल)
# ─────────────────────────────────────────────────────────────────────────────
def run_analysis(db_name: str, table_name: str) -> dict:
    # ── Attempt 1: High-Speed DuckDB Candidate Isolation directly on disk ────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb
            import settings_manager
            import indic_name_normalizer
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
                COL_AMOUNT = cols["amount"]
                COL_BILL_TYPE = cols["bill_type"]
                COL_DATE = cols.get("date")
                COL_VCH = cols.get("voucher")

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                sql_cand = f"""
                CREATE TEMP TABLE distinct_acc_names AS
                SELECT 
                    trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) AS _acc_norm,
                    upper(trim(CAST("{COL_NAME}" AS VARCHAR))) AS _name_norm,
                    count(*) AS _cnt
                FROM sqldb."{table_name}"
                WHERE lower(trim(CAST("{COL_BILL_TYPE}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                  AND "{COL_ACC}" IS NOT NULL 
                  AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                  AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  AND "{COL_NAME}" IS NOT NULL 
                  AND trim(CAST("{COL_NAME}" AS VARCHAR)) != ''
                  {excl_filter}
                GROUP BY 1, 2;

                CREATE TEMP TABLE cand_accs AS
                SELECT _acc_norm
                FROM distinct_acc_names
                GROUP BY _acc_norm
                HAVING count(DISTINCT _name_norm) >= 2;

                SELECT d._acc_norm, d._name_norm, d._cnt
                FROM distinct_acc_names d
                JOIN cand_accs c ON d._acc_norm = c._acc_norm;
                """
                pairs_df = con.execute(sql_cand).df()

                if pairs_df.empty:
                    con.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty,
                        "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_benef": 0,
                        "total_amount": 0.0, "error": None
                    }

                raw_prefixes = settings_manager.get_setting("flag_10", "honorific_keywords", "sri, shri, shree, sh, smt, dr, ku, kumari")
                if isinstance(raw_prefixes, str):
                    kw_list = [k.strip().lower() for k in raw_prefixes.split(",") if k.strip()]
                elif isinstance(raw_prefixes, (list, set)):
                    kw_list = [str(k).strip().lower() for k in raw_prefixes if str(k).strip()]
                else:
                    kw_list = ["sri", "shri", "shree", "sh", "smt", "dr", "ku", "kumari"]

                configured_prefixes = set()
                for kw in kw_list:
                    configured_prefixes.add(kw)
                    if not kw.endswith("."):
                        configured_prefixes.add(kw + ".")

                flagged_acc_info = {}
                for acc, grp in pairs_df.groupby("_acc_norm"):
                    name_counts = dict(zip(grp["_name_norm"], grp["_cnt"]))
                    if len(name_counts) < 2:
                        continue
                    c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts, configured_prefixes)
                    if c_res.get("is_deviation"):
                        flagged_acc_info[acc] = c_res

                if not flagged_acc_info:
                    con.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty,
                        "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_benef": 0,
                        "total_amount": 0.0, "error": None
                    }

                con.register("flagged_acc_tbl", pd.DataFrame({"_acc_norm": list(flagged_acc_info.keys())}))
                sql_detail = f"""
                SELECT *,
                       trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) AS _acc_norm,
                       upper(trim(CAST("{COL_NAME}" AS VARCHAR))) AS _name_norm
                FROM sqldb."{table_name}"
                WHERE lower(trim(CAST("{COL_BILL_TYPE}" AS VARCHAR))) IN ('pay bill', 'वेतन बिल', 'pay bills')
                  AND trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) IN (SELECT _acc_norm FROM flagged_acc_tbl)
                {excl_filter};
                """
                detail_df_raw = con.execute(sql_detail).df()
                con.close()

                screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount = _build_flag10_summary_and_detail(
                    detail_df_raw, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH
                )

                return {
                    "flagged_df": screen1_df,
                    "detail_df": detail_df,
                    "total_cases": total_cases,
                    "detail_rows": detail_rows,
                    "unique_accounts": unique_accounts,
                    "unique_benef": unique_benef,
                    "total_amount": total_amount,
                    "error": None,
                }
        except Exception as e_duck:
            print(f"[flag_10] DuckDB attempt notice: {e_duck}")

    # ── Attempt 2: Fallback via merge_logic cache ────────────────────────────
    try:
        import merge_logic
        import settings_manager
        import indic_name_normalizer
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "detail_df"      : pd.DataFrame(),
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_benef"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        columns = list(df.columns)
        cols = _resolve_cols(columns)
        if cols is None:
            actual = ", ".join(columns)
            return {"error": (
                "Could not find required columns (Account Number, Party Name, Amount Paid, Bill Type).\n"
                f"Columns found in database: {actual}\n"
            )}

        COL_ACC       = cols["account"]
        COL_NAME      = cols["name"]
        COL_AMOUNT    = cols["amount"]
        COL_BILL_TYPE = cols["bill_type"]
        COL_DATE      = cols.get("date", "")
        COL_VCH       = cols.get("voucher", "")
    except Exception as e:
        return {"error": f"Error loading database from cache:\n{e}"}

    try:
        # Filter rows by bill type: "Pay Bill" and "वेतन बिल" (case-insensitive and stripped)
        df_pay = df[df[COL_BILL_TYPE].astype(str).str.strip().str.lower().isin(['pay bill', 'वेतन बिल', 'pay bills'])].copy()
        if df_pay.empty:
            empty = pd.DataFrame()
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_benef"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        # Normalise keys for comparison
        df_work = df_pay.copy()
        df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
        df_work["_name_norm"] = df_work[COL_NAME].astype(str).str.strip().str.upper()

        invalid_accs = {'', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-'}
        df_work = df_work[~df_work["_acc_norm"].isin(invalid_accs) & (df_work["_acc_norm"].str.len() >= 4)]
        df_work = df_work[df_work["_name_norm"] != '']

        raw_prefixes = settings_manager.get_setting("flag_10", "honorific_keywords", "sri, shri, shree, sh, smt, dr, ku, kumari")
        if isinstance(raw_prefixes, str):
            kw_list = [k.strip().lower() for k in raw_prefixes.split(",") if k.strip()]
        elif isinstance(raw_prefixes, (list, set)):
            kw_list = [str(k).strip().lower() for k in raw_prefixes if str(k).strip()]
        else:
            kw_list = ["sri", "shri", "shree", "sh", "smt", "dr", "ku", "kumari"]

        configured_prefixes = set()
        for kw in kw_list:
            configured_prefixes.add(kw)
            if not kw.endswith("."):
                configured_prefixes.add(kw + ".")

        flagged_acc_info = {}
        for acc, grp in df_work.groupby("_acc_norm"):
            name_counts = grp["_name_norm"].value_counts().to_dict()
            if len(name_counts) < 2:
                continue
            c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts, configured_prefixes)
            if c_res.get("is_deviation"):
                flagged_acc_info[acc] = c_res

        if not flagged_acc_info:
            empty = pd.DataFrame()
            return {
                "flagged_df"     : empty,
                "detail_df"      : empty,
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_benef"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        flagged_acc_set = set(flagged_acc_info.keys())
        detail_df_raw = df_work[df_work["_acc_norm"].isin(flagged_acc_set)].copy()

        screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount = _build_flag10_summary_and_detail(
            detail_df_raw, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH
        )

        return {
            "flagged_df"     : screen1_df,
            "detail_df"      : detail_df,
            "total_cases"    : total_cases,
            "detail_rows"    : detail_rows,
            "unique_accounts": unique_accounts,
            "unique_benef"   : unique_benef,
            "total_amount"   : total_amount,
            "error"          : None,
        }
    except Exception as e:
        return {"error": f"Error running analysis:\n{e}"}


# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────
class Flag10UI(QWidget):
    FLAG_NUM = 10
    FLAG_TITLE = "Pay Bills (Diff. Name)"
    SUBTITLE = "Deviation in Party names for accounts with bill type 'Pay Bill' and 'वेतन बिल'"
    ACCENT = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME = "Flag14_Pay_Bills_Diff_Name"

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
            print(f"Error preparing raw flagged rows for Flag 14 export: {e}")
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
                if cols and cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_name_s1 = cols_s1["name"]
                    c_acc = cols["account"]
                    c_name = cols["name"]
                    
                    checked_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                    detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
                    detail_df.loc[detail_keys.isin(checked_keys), "_selected"] = checked
        else:  # detail view
            detail_df = self._result["detail_df"]
            orig_df = self._result["flagged_df"]

            model_df["_selected"] = checked
            detail_df.loc[model_df.index, "_selected"] = checked

            if not orig_df.empty:
                cols = _resolve_cols(list(detail_df.columns))
                cols_s1 = _resolve_cols(list(orig_df.columns))
                if cols and cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_name_s1 = cols_s1["name"]
                    c_acc = cols["account"]
                    c_name = cols["name"]
                    
                    checked_keys = model_df[c_acc].astype(str).str.strip() + "||" + model_df[c_name].astype(str).str.strip().str.upper()
                    orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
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
                    if cols:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        cols_s1 = _resolve_cols(list(orig_df.columns))
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        
                        orig_df["_key"] = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                        sel_series = orig_df.set_index("_key")["_selected"]
                        
                        detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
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
                    if cols and cols_s1:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        
                        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
                        any_checked = detail_df.groupby("_key")["_selected"].any()
                        
                        orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                        orig_df["_selected"] = orig_keys.map(any_checked).fillna(False)
        else:
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                detail_df = self._result["detail_df"]
                
                orig_df.at[orig_idx, "_selected"] = checked
                
                cols_s1 = _resolve_cols(list(model_df.columns))
                c_acc_s1 = cols_s1["account"]
                c_name_s1 = cols_s1["name"]
                
                acc_val = str(model_df.at[orig_idx, c_acc_s1]).strip()
                name_val = str(model_df.at[orig_idx, c_name_s1]).strip().upper()
                
                if not detail_df.empty:
                    cols = _resolve_cols(list(detail_df.columns))
                    if cols:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                               (detail_df[c_name].astype(str).str.strip().str.upper() == name_val)
                        detail_df.loc[mask, "_selected"] = checked
            else:  # detail view
                model_df = model._df
                detail_df = self._result["detail_df"]
                orig_df = self._result["flagged_df"]
                
                detail_df.at[orig_idx, "_selected"] = checked
                
                cols = _resolve_cols(list(model_df.columns))
                c_acc = cols["account"]
                c_name = cols["name"]
                
                acc_val = str(model_df.at[orig_idx, c_acc]).strip()
                name_val = str(model_df.at[orig_idx, c_name]).strip().upper()
                
                acc_mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                           (detail_df[c_name].astype(str).str.strip().str.upper() == name_val)
                any_checked = detail_df.loc[acc_mask, "_selected"].any()
                
                if not orig_df.empty:
                    cols_s1 = _resolve_cols(list(orig_df.columns))
                    if cols_s1:
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        match_mask = (orig_df[c_acc_s1].astype(str).str.strip() == acc_val) & \
                                     (orig_df[c_name_s1].astype(str).str.strip().str.upper() == name_val)
                        if match_mask.any():
                            orig_df.loc[match_mask, "_selected"] = any_checked

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def run_analysis_core(self):
        return run_analysis(self._db, self._table)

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
        self._c_names.setText(f"{r['unique_benef']:,}")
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
            f"Details of Pay Bills Diff. Name "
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
        if not cols_s1 or not cols_dd:
            return pd.DataFrame()

        c_acc_s1 = cols_s1["account"]
        c_name_s1 = cols_s1["name"]
        c_acc = cols_dd["account"]
        c_name = cols_dd["name"]

        summary_clean = summary_df.copy()
        summary_clean["_key"] = summary_clean[c_acc_s1].astype(str).str.strip() + "||" + summary_clean[c_name_s1].astype(str).str.strip().str.upper()
        
        if "_selected" in summary_clean.columns:
            active_keys = summary_clean[summary_clean["_selected"] == True]["_key"].tolist()
        else:
            active_keys = summary_clean["_key"].tolist()

        seen_keys = set(active_keys)

        detail_df = self._result["detail_df"].copy()
        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
        
        filtered_detail = detail_df[detail_df["_key"].isin(seen_keys)].copy()
        
        filtered_detail["_sort_cat"] = pd.Categorical(
            filtered_detail["_key"],
            categories=list(dict.fromkeys(active_keys)),
            ordered=True
        )
        filtered_detail = filtered_detail.sort_values(by="_sort_cat").drop(columns=["_sort_cat", "_key"])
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
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Deviation": 90,
                "Party_Share_Pct": 105, "Party Share Pct": 105,
                "Tx_Count": 80, "Tx Count": 80,
                "Account_Number": 150, "Account Number": 150,
                "Amount_Paid": 115, "Amount Paid": 115,
                "Name_Total_Amount": 125, "Name Total Amount": 125,
                "Beneficiary_Cluster": 220, "Beneficiary Cluster": 220,
                "Distinct_Beneficiaries_Count": 115, "Distinct Beneficiaries Count": 115,
                "Total_Account_Disbursed": 135, "Total Account Disbursed": 135,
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
                    if col in (amt_col, "Name_Total_Amount", "Total_Account_Disbursed"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col == "Deviation":
                        try:
                            if isinstance(val, (int, float)):
                                values.append(f"{float(val):.2f}%")
                            elif str(val).endswith("%"):
                                values.append(f"{float(str(val).replace('%', '')):.2f}%")
                            else:
                                values.append(f"{float(val):.2f}%")
                        except Exception:
                            values.append(val)
                    elif col in ("Party_Share_Pct", "Share_Pct"):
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
            name_col = cm.get("name", "")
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
                    elif col == "Deviation":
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
        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_10"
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


