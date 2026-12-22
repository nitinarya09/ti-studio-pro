# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Export Service
Handles Excel and CSV exports with group-based zebra stripes, formula totals,
and arbitrary selection exports from the floating table dock.
"""
import os
import sys
import re
import subprocess
import json
import shutil
import threading
import traceback
import datetime
import tempfile
import zipfile
import sqlite3
import csv
import io
import pandas as pd
from services.common import (
    get_all_desktop_dirs, get_real_desktop, BASE_DIR, EXE_DIR,
    ANALYSER_DIR, PAYROLL_DIR, ensure_app_paths, resolve_user_data_dir,
)

ensure_app_paths([ANALYSER_DIR])


def _import_export_helper():
    """Import export_helper using frozen PYZ first or ANALYSER_DIR in dev mode."""
    try:
        import export_helper
        return export_helper
    except ImportError:
        ensure_app_paths([ANALYSER_DIR])
        import export_helper
        return export_helper


class ExportService:
    def __init__(self, api):
        self.api = api
        self._export_cancelled = threading.Event()

    def cancel_export(self):
        print("[ExportService] Cancel export signal received from user.")
        self._export_cancelled.set()
        return {"status": "cancelled", "message": "Export cancelled by user."}

    def get_export_status(self):
        return {"cancelled": self._export_cancelled.is_set()}

    def _eval_js(self, js_code):
        """Invoke frontend JS callback via API IPC bridge (Desktop + Web Server), falling back to window."""
        if not js_code:
            return
        ipc = getattr(self.api, "ipc", None) if self.api else None
        if self._window is not None:
            try:
                if ipc is not None and getattr(ipc, "_window", None) is None and hasattr(ipc, "set_window"):
                    ipc.set_window(self._window)
                if ipc is not None and hasattr(self.api, "evaluate_js") and getattr(ipc, "_window", None) is self._window:
                    self.api.evaluate_js(js_code)
                    return
                self._window.evaluate_js(js_code)
                return
            except Exception:
                pass
        try:
            if self.api and hasattr(self.api, "evaluate_js"):
                self.api.evaluate_js(js_code)
        except Exception:
            pass

    @property
    def _current_results(self):
        return self.api._current_results

    @property
    def _window(self):
        return getattr(self.api, "_window", None)

    def _get_flag_group_cols(self, flag_num):
        try:
            if hasattr(self.api, "audit") and hasattr(self.api.audit, "_get_flag_group_cols"):
                return self.api.audit._get_flag_group_cols(flag_num)
        except Exception:
            pass
        return ["account"]

    FLAG_METADATA_MAP = {
        1: ("Single Acc, Multi Beneficiary", "HIGH REVIEW"),
        2: ("Single Acc, Multi Party Codes", "HIGH REVIEW"),
        3: ("Single Account-Multi Payments", "MEDIUM / REVIEW"),
        4: ("Duplicate Amount Across Bills", "HIGH REVIEW"),
        5: ("Multiple Bills in Same Account", "MEDIUM / REVIEW"),
        6: ("Splitting of Bills", "HIGH REVIEW"),
        7: ("Multiple DPF/GPF Bills", "HIGH REVIEW"),
        8: ("TA Bill Anomalies", "LOW / REVIEW"),
        9: ("Medical Bill Anomalies", "MEDIUM / REVIEW"),
        10: ("Pay Bills (Diff. Name)", "MEDIUM / REVIEW"),
        11: ("Pay Bills (Multiple Payments)", "HIGH REVIEW"),
        12: ("High Value Pay Bills", "MEDIUM / REVIEW"),
        13: ("Pay Bills (Double Payments)", "HIGH REVIEW"),
        14: ("Pay Bill (Multi Party Code)", "HIGH REVIEW"),
        15: ("Pay Bill (Multi DDO)", "HIGH REVIEW"),
        16: ("Same Payment in Different Vouchers", "HIGH REVIEW"),
        17: ("Multi Vouchers (Same Beneficiaries)", "HIGH REVIEW"),
        18: ("Detail Head (VLC - Higher Amount)", "HIGH REVIEW"),
        19: ("Scheme Head (VLC - Higher Amount)", "HIGH REVIEW"),
        20: ("Dynamic DDO Anomaly (Z-Score & IQR)", "HIGH REVIEW"),
        21: ("March Rush Spending Spikes (GFR Rule 290)", "CRITICAL REVIEW"),
        22: ("Ghost Employee Cross-Audit (PayRoll vs POL)", "CRITICAL REVIEW"),
        23: ("Near-Duplicate Amount (Permutations)", "HIGH REVIEW"),
        32: ("FVC Labour Payments (Detail Head 02)", "HIGH REVIEW"),
        33: ("Disaster Relief Duplicate Payouts (MH 2245)", "CRITICAL REVIEW"),
        34: ("VLC vs POL Amount Reconciliation", "HIGH REVIEW")
    }

    def _get_flag_display_title(self, flag_num):
        try:
            f_int = int(flag_num)
            if f_int in self.FLAG_METADATA_MAP:
                return self.FLAG_METADATA_MAP[f_int][0]
        except Exception:
            pass
        if str(flag_num).startswith("custom_"):
            try:
                import custom_rules_manager
                rule = custom_rules_manager.get_custom_rule(str(flag_num))
                if rule and rule.get("name"):
                    return rule["name"]
            except Exception:
                pass
            return f"Custom Rule {flag_num}"
        return f"Flag {flag_num}"

    def _get_flag_risk_level(self, flag_num):
        try:
            f_int = int(flag_num)
            if f_int in self.FLAG_METADATA_MAP:
                return self.FLAG_METADATA_MAP[f_int][1]
        except Exception:
            pass
        return "HIGH REVIEW"

    def _get_flag_full_name(self, flag_num):
        if str(flag_num).startswith("custom_"):
            try:
                import custom_rules_manager
                rule = custom_rules_manager.get_custom_rule(str(flag_num))
                if rule and rule.get("name"):
                    clean = "".join(c for c in rule["name"] if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
                    return f"Custom_{clean}"
            except Exception:
                pass
            return f"Custom_Rule_{flag_num}"
        try:
            flag_num = int(flag_num)
            name_map = {
                1: "Flag_01_Single_Acc_Multi_Beneficiary",
                2: "Flag_02_Single_Acc_Multi_Party_Codes",
                3: "Flag_03_Single_Account_Multi_Payments",
                4: "Flag_04_Duplicate_Amount_Across_Bills",
                5: "Flag_05_Multiple_Bills_In_Same_Account",
                6: "Flag_06_Splitting_of_Bills",
                7: "Flag_07_Multiple_DPF_GPF_Bills",
                8: "Flag_08_TA_Bill_Anomalies",
                9: "Flag_09_Medical_Bill_Anomalies",
                10: "Flag_10_Pay_Bills_Diff_Name",
                11: "Flag_11_Pay_Bills_Multiple_Payments",
                12: "Flag_12_High_Value_Pay_Bills",
                13: "Flag_13_Pay_Bills_Double_Payments",
                14: "Flag_14_Pay_Bill_Multi_Party_Code",
                15: "Flag_15_Pay_Bill_Multi_DDO",
                16: "Flag_16_Same_Payment_Different_Vouchers",
                17: "Flag_17_Multi_Vouchers_Same_Beneficiaries",
                18: "Flag_18_Detail_Head_VLC_Higher_Amount",
                19: "Flag_19_Scheme_Head_VLC_Higher_Amount",
                20: "Flag_20_Dynamic_DDO_Anomaly_Statistical",
                21: "Flag_21_March_Rush_Spending_Spikes",
                22: "Flag_22_Ghost_Employee_Cross_Audit",
                23: "Flag_23_Near_Duplicate_Amount_Permutations",
                32: "Flag_32_FVC_Labour_Payments",
                33: "Flag_33_Disaster_Relief_Duplicate_Payments",
                34: "Flag_34_VLC_POL_Amount_Reconciliation"
            }
            return name_map.get(flag_num, f"Flag_{flag_num}_Results")
        except Exception:
            return f"Flag_{flag_num}_Results"

    def _get_active_db_path(self):
        """Resolves the active POL SQLite database path for this user session and treasury."""
        if self.api is not None and hasattr(self.api, "get_active_db_path"):
            try:
                p = self.api.get_active_db_path()
                if p and os.path.exists(p) and os.path.getsize(p) > 0:
                    return p
            except Exception:
                pass
        try:
            if self.api and hasattr(self.api, "workspace") and self.api.workspace:
                tdir = self.api.workspace._get_treasury_dir()
                if tdir:
                    tp = os.path.join(tdir, "payments.db")
                    if os.path.exists(tp) and os.path.getsize(tp) > 0:
                        return tp
        except Exception:
            pass
        try:
            import merge_logic
            cand = getattr(merge_logic, "DB_NAME", None)
            if cand and os.path.exists(cand) and os.path.getsize(cand) > 0:
                return cand
        except Exception:
            pass
        direct = os.path.join(getattr(self.api, "_base_dir", ""), "POL Analyser", "payments.db") if (self.api and hasattr(self.api, "_base_dir")) else ""
        if direct and os.path.exists(direct) and os.path.getsize(direct) > 0:
            return direct
        if self.api is not None and hasattr(self.api, "get_active_db_path"):
            try:
                return self.api.get_active_db_path()
            except Exception:
                pass
        return direct or "payments.db"

    def _get_candidate_dbs(self):
        """Returns prioritized candidate database paths, putting the active workspace DB first."""
        dbs = []
        act = self._get_active_db_path()
        if act and act not in dbs:
            dbs.append(act)
        try:
            if self.api and hasattr(self.api, "workspace") and self.api.workspace:
                tdir = self.api.workspace._get_treasury_dir()
                if tdir:
                    tp = os.path.join(tdir, "payments.db")
                    if tp not in dbs:
                        dbs.append(tp)
        except Exception:
            pass
        try:
            import merge_logic
            cand = getattr(merge_logic, "DB_NAME", None)
            if cand and cand not in dbs:
                dbs.append(cand)
        except Exception:
            pass
        direct = os.path.join(getattr(self.api, "_base_dir", ""), "POL Analyser", "payments.db") if (self.api and hasattr(self.api, "_base_dir")) else ""
        if direct and direct not in dbs:
            dbs.append(direct)
        return dbs

    def _attach_flag1_memo_sheets(self, sheets_dict, flag_num, flagged_df, detail_df, mask_sensitive=False):
        """For Check 1, return the exact 4-sheet layout matching single_acc_multi_bene_cleaned.xlsx."""
        try:
            if str(flag_num).strip() != "1" or flagged_df is None or flagged_df.empty:
                return sheets_dict
            import flag_1 as _flag_1_mod
            if hasattr(_flag_1_mod, "build_flag1_memo_package"):
                clean_sum_df, clean_rec_df, kpi_df, rem_rec_df = _flag_1_mod.build_flag1_memo_package(
                    flagged_df, detail_df, mask_account=bool(mask_sensitive)
                )
                ordered = {
                    "Clean_Records": clean_rec_df if clean_rec_df is not None else sheets_dict.get("Detail View"),
                    "Clean_Account_Summary": clean_sum_df if clean_sum_df is not None else sheets_dict.get("Summary View"),
                    "Removed_Records_Audit": rem_rec_df if rem_rec_df is not None else clean_rec_df.iloc[0:0] if clean_rec_df is not None else None,
                    "Cleaning_Summary": kpi_df,
                }
                for k, v in sheets_dict.items():
                    if k not in ordered:
                        ordered[k] = v
                return ordered
            memo_df, review_df = _flag_1_mod.build_flag1_treasury_memo_sheets(
                flagged_df, detail_df, mask_account=bool(mask_sensitive)
            )
            ordered = {}
            if memo_df is not None and not memo_df.empty:
                ordered["Final Treasury Memo"] = memo_df
            for k, v in sheets_dict.items():
                ordered[k] = v
            if review_df is not None and not review_df.empty:
                ordered["Institutional & Firm Review"] = review_df
            return ordered
        except Exception as exc:
            print(f"[ExportService] Flag 1 memo sheet builder notice: {exc}")
            return sheets_dict

    def _prune_export_columns(self, df, flag_num=None):
        """
        Strips internal helper columns (starting with '_') and non-applicable empty columns
        (such as 12 empty VLC_* columns for standard POL checks) to reduce exported file size by up to 35%.
        """
        if df is None or (hasattr(df, "empty") and df.empty):
            return df

        try:
            fn = int(flag_num) if str(flag_num).isdigit() else 0
        except Exception:
            fn = 0
        is_vlc = fn in (18, 19, 20, 32, 33, 34)
        vlc_cols = {
            'VLC_MONTH', 'VLC_YEAR', 'VLC_SEC_MHCD', 'VLC_VOU_NO', 'VLC_GNCD',
            'VLC_GHCD', 'VLC_SHCD', 'VLC_DHCD', 'VLC_SDCD', 'VLC_AMOUNT', 'VLC_REFUND', 'VLC_DDO_CD'
        }

        cols_to_keep = []
        for c in df.columns:
            if str(c).startswith("_") or str(c).lower() == "rowid":
                continue
            if c in vlc_cols or str(c).upper().startswith("VLC_"):
                if not is_vlc:
                    try:
                        if not df[c].notna().any():
                            continue
                    except Exception:
                        continue
            cols_to_keep.append(c)

        return df[cols_to_keep]

    def _load_flag_dfs(self, flag_num, detail_limit=None):
        """
        Retrieves (flagged_df, detail_df) for a given flag_num from:
        1. self._current_results in memory
        2. SQLite DB tables: flag_{flag_num}_summary and flag_{flag_num}_detail
        Optional detail_limit caps detail rows loaded (crucial for fast Excel exports).
        """
        try:
            flag_id = int(flag_num)
        except (ValueError, TypeError):
            flag_id = str(flag_num)

        flagged_df = None
        detail_df = None

        # 1. Try in-memory cached results
        res = self._current_results.get(flag_id)
        if res is None:
            res = self._current_results.get(str(flag_num))

        if res and isinstance(res, dict):
            flagged_df = res.get("flagged_df")
            detail_df = res.get("detail_df")
            if detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty):
                detail_df = res.get("full_detail_df")
            if detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty):
                detail_df = res.get("raw_flagged_df")

        if detail_limit and isinstance(detail_limit, int) and detail_limit > 0:
            if detail_df is not None and hasattr(detail_df, "__len__") and len(detail_df) > detail_limit:
                detail_df = detail_df.iloc[:detail_limit]

        # 2. Try SQLite DB fallback if either is missing or empty
        candidate_dbs = self._get_candidate_dbs()

        for db_path in candidate_dbs:
            if (flagged_df is None or (hasattr(flagged_df, "empty") and flagged_df.empty) or
                detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and db_path and os.path.exists(db_path):
                try:
                    self._ensure_physical_detail_table(flag_num, db_path)
                    conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=15.0)
                    if flagged_df is None or (hasattr(flagged_df, "empty") and flagged_df.empty):
                        sum_tbl = f"flag_{flag_num}_summary"
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (sum_tbl,)).fetchone():
                            flagged_df = pd.read_sql_query(f'SELECT * FROM "{sum_tbl}"', conn)
                    if detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty):
                        det_tbl = f"flag_{flag_num}_detail"
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (det_tbl,)).fetchone():
                            if detail_limit and isinstance(detail_limit, int) and detail_limit > 0:
                                detail_df = pd.read_sql_query(f'SELECT * FROM "{det_tbl}" LIMIT {detail_limit}', conn)
                            else:
                                detail_df = pd.read_sql_query(f'SELECT * FROM "{det_tbl}"', conn)
                    conn.close()
                except Exception as e:
                    print(f"[ExportService] Error loading flag {flag_num} from SQLite ({db_path}): {e}")

        # Fallback to restored in-memory JSON list if DataFrames are still absent
        if (flagged_df is None or (hasattr(flagged_df, "empty") and flagged_df.empty)) and res and isinstance(res, dict):
            if "flagged" in res and isinstance(res["flagged"], (list, tuple)) and len(res["flagged"]) > 0:
                try: flagged_df = pd.DataFrame(res["flagged"])
                except Exception: pass
        if (detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and res and isinstance(res, dict):
            if "detail" in res and isinstance(res["detail"], (list, tuple)) and len(res["detail"]) > 0:
                try:
                    raw_det = res["detail"][:detail_limit] if (detail_limit and isinstance(detail_limit, int) and detail_limit > 0) else res["detail"]
                    detail_df = pd.DataFrame(raw_det)
                except Exception: pass

        # 3. Align detail order with summary order if both exist (skip if already aligned in SQLite)
        if flagged_df is not None and detail_df is not None:
            if hasattr(flagged_df, "empty") and not flagged_df.empty and hasattr(detail_df, "empty") and not detail_df.empty:
                if "_sort_rank" not in detail_df.columns:
                    try:
                        if hasattr(self.api, "audit") and hasattr(self.api.audit, "_align_detail_df_group_order"):
                            detail_df = self.api.audit._align_detail_df_group_order(flagged_df, detail_df, flag_num)
                    except Exception:
                        pass

        return flagged_df, detail_df

    def _extract_detail_df_from_res(self, res):
        """Safely retrieves the detail DataFrame without ambiguous boolean evaluation."""
        if not (res and isinstance(res, dict)):
            return None
        for k in ("detail_df", "full_detail_df", "raw_flagged_df"):
            df = res.get(k)
            if df is not None:
                if hasattr(df, "empty"):
                    if not df.empty:
                        return df
                else:
                    return df
        return None

    def _ensure_physical_detail_table(self, flag_num, db_path=None):
        """
        If flag_{flag_num}_detail is a slow SQLite VIEW or missing while flag_{flag_num}_summary exists,
        auto-materializes it into a physical table using DuckDB in ~0.1s.
        Never drops an existing view until the replacement table is verified in DuckDB.
        """
        if not db_path:
            candidate_dbs = self._get_candidate_dbs()
            for cp in candidate_dbs:
                if cp and os.path.exists(cp):
                    db_path = cp
                    break

        if not db_path or not os.path.exists(db_path):
            return

        det_tbl = f"flag_{flag_num}_detail"
        sum_tbl = f"flag_{flag_num}_summary"
        con = None
        try:
            conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=5.0)
            row = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (det_tbl,)).fetchone()
            if row and row[0] == 'table':
                has_rows = conn.execute(f'SELECT 1 FROM "{det_tbl}" LIMIT 1').fetchone()
                if has_rows:
                    conn.close()
                    return  # Already a non-empty physical table

            sum_row = conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (sum_tbl,)).fetchone()
            if not sum_row:
                conn.close()
                return
            sum_has_rows = conn.execute(f'SELECT 1 FROM "{sum_tbl}" LIMIT 1').fetchone()
            if not sum_has_rows:
                conn.close()
                return

            import duckdb
            import merge_logic
            raw_table = getattr(merge_logic, "TABLE_NAME", "ddo_payments")

            raw_row = conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (raw_table,)).fetchone()
            if not raw_row:
                conn.close()
                return

            raw_cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{raw_table}")').fetchall()]
            sum_cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{sum_tbl}")').fetchall()]
            conn.close()

            vch_col = next((c for c in raw_cols if c.upper().replace(' ', '_') in ('VOUCHER_NUMBER', 'VOUCHERNUMBER', 'VOU_NO', 'VOUCHER_NO', 'VOUCHER')), None)
            acc_col = next((c for c in raw_cols if c.upper().replace(' ', '_') in ('ACCOUNT_NUMBER', 'ACCOUNTNUMBER', 'ACC_NO', 'ACCOUNT')), None)
            amt_col = next((c for c in raw_cols if c.upper().replace(' ', '_') in ('AMOUNT_PAID', 'AMOUNTPAID', 'AMOUNT', 'AMT_PAID')), None)
            bt_col = next((c for c in raw_cols if c.upper().replace(' ', '_') in ('BILL_TYPE', 'BILLTYPE', 'TYPE_OF_BILL')), None)
            code_col = next((c for c in raw_cols if c.upper().replace(' ', '_') in ('PARTY_CODE', 'PARTYCODE', 'BENEFICIARY_CODE', 'CODE')), None)

            s_acc_col = next((c for c in sum_cols if c.upper().replace(' ', '_') in ('_ACC_NORM', 'ACCOUNT_NUMBER', 'ACCOUNTNUMBER', 'ACC_NO', 'ACCOUNT')), None)
            s_vch_col = next((c for c in sum_cols if c.upper().replace(' ', '_') in ('VOUCHER_NUMBER', 'VOUCHERNUMBER', 'VOU_NO', 'VOUCHER_NO', 'VOUCHER')), None)

            con = duckdb.connect()
            db_clean = os.path.abspath(db_path).replace('\\', '/')
            con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")

            try:
                fn = int(flag_num) if str(flag_num).isdigit() else 0
            except Exception:
                fn = 0

            built_temp = False
            if fn == 4 and acc_col and s_acc_col and amt_col and "Duplicate_Amount" in sum_cols:
                bt_excl = ""
                if bt_col:
                    bt_excl = f"""
                    AND (
                        t."{bt_col}" IS NULL
                        OR (
                            lower(trim(CAST(t."{bt_col}" AS VARCHAR))) NOT LIKE 'pay bill%'
                            AND lower(trim(CAST(t."{bt_col}" AS VARCHAR))) NOT LIKE 'pension%'
                            AND lower(trim(CAST(t."{bt_col}" AS VARCHAR))) NOT LIKE 'वेतन%'
                        )
                    )
                    """
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                WITH ranked_sum AS (
                    SELECT ROW_NUMBER() OVER () AS _s_rank, *
                    FROM sqldb."{sum_tbl}"
                )
                SELECT 
                    row_number() OVER () AS rowid,
                    s._s_rank AS _sort_rank,
                    s._s_rank AS _sum_rank,
                    s."Duplicate_Amount" AS _dup_amt,
                    t.*
                FROM ranked_sum s
                JOIN sqldb."{raw_table}" t
                  ON trim(regexp_replace(regexp_replace(CAST(t."{acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) =
                     trim(regexp_replace(regexp_replace(CAST(s."{s_acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', ''))
                 AND ROUND(TRY_CAST(t."{amt_col}" AS DOUBLE), 2) = ROUND(TRY_CAST(s."Duplicate_Amount" AS DOUBLE), 2)
                WHERE 1=1 {bt_excl}
                ORDER BY s._s_rank ASC;
                """)
                built_temp = True
            elif fn == 2 and acc_col and s_acc_col and code_col and "Party Code" in sum_cols:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{sum_tbl}" s
                JOIN sqldb."{raw_table}" t
                  ON trim(regexp_replace(regexp_replace(CAST(t."{acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) =
                     trim(regexp_replace(regexp_replace(CAST(s."{s_acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', ''))
                 AND trim(CAST(t."{code_col}" AS VARCHAR)) = trim(CAST(s."Party Code" AS VARCHAR));
                """)
                built_temp = True
            elif fn == 5 and acc_col and s_acc_col and bt_col and "Bill Type" in sum_cols:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{sum_tbl}" s
                JOIN sqldb."{raw_table}" t
                  ON trim(regexp_replace(regexp_replace(CAST(t."{acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) =
                     trim(regexp_replace(regexp_replace(CAST(s."{s_acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', ''))
                 AND upper(trim(CAST(t."{bt_col}" AS VARCHAR))) = upper(trim(CAST(s."Bill Type" AS VARCHAR)));
                """)
                built_temp = True
            elif fn == 20 and vch_col and s_vch_col:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{raw_table}" t
                INNER JOIN (SELECT DISTINCT "{s_vch_col}" FROM sqldb."{sum_tbl}") s
                   ON trim(CAST(t."{vch_col}" AS VARCHAR)) = trim(CAST(s."{s_vch_col}" AS VARCHAR));
                """)
                built_temp = True
            elif fn == 34 and vch_col and s_vch_col:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT 
                    row_number() OVER () AS rowid,
                    t.*,
                    s."VLC Voucher Amount (Rs)",
                    s."POL Total Disbursed (Rs)",
                    s."Difference (VLC - POL) (Rs)",
                    s."Discrepancy Type",
                    s."Likely Cause",
                    s."Risk Level",
                    s."Audit Observation"
                FROM sqldb."{sum_tbl}" s
                JOIN sqldb."{raw_table}" t 
                  ON trim(CAST(t."{vch_col}" AS VARCHAR)) = trim(CAST(s."{s_vch_col}" AS VARCHAR));
                """)
                built_temp = True
            elif fn == 18 and acc_col and s_acc_col:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{raw_table}" t
                INNER JOIN (SELECT DISTINCT "{s_acc_col}", "Detail Head" FROM sqldb."{sum_tbl}") s
                   ON trim(CAST(t."{acc_col}" AS VARCHAR)) = trim(CAST(s."{s_acc_col}" AS VARCHAR))
                  AND trim(CAST(t."VLC_DHCD" AS VARCHAR)) = trim(CAST(s."Detail Head" AS VARCHAR));
                """)
                built_temp = True
            elif fn == 19 and acc_col and s_acc_col:
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{raw_table}" t
                INNER JOIN (SELECT DISTINCT "{s_acc_col}", "Scheme Head" FROM sqldb."{sum_tbl}") s
                   ON trim(CAST(t."{acc_col}" AS VARCHAR)) = trim(CAST(s."{s_acc_col}" AS VARCHAR))
                  AND trim(CAST(t."VLC_SHCD" AS VARCHAR)) = trim(CAST(s."Scheme Head" AS VARCHAR));
                """)
                built_temp = True
            elif acc_col and s_acc_col:
                from services.common import get_intrinsic_bill_type_sql
                bt_clause = get_intrinsic_bill_type_sql(fn, bt_col, alias="t")
                con.execute(f"""
                CREATE TEMP TABLE _mat_det AS
                SELECT row_number() OVER () AS rowid, t.*
                FROM sqldb."{raw_table}" t
                INNER JOIN (SELECT DISTINCT "{s_acc_col}" FROM sqldb."{sum_tbl}") s
                   ON trim(regexp_replace(regexp_replace(CAST(t."{acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) =
                      trim(regexp_replace(regexp_replace(CAST(s."{s_acc_col}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', ''))
                WHERE 1=1 {bt_clause};
                """)
                built_temp = True

            if built_temp:
                conn_rw = sqlite3.connect(db_path, timeout=30.0)
                row_chk = conn_rw.execute("SELECT type FROM sqlite_master WHERE name=?", (det_tbl,)).fetchone()
                if row_chk and row_chk[0]:
                    conn_rw.execute(f'DROP {row_chk[0].upper()} IF EXISTS "{det_tbl}"')
                conn_rw.commit()
                conn_rw.close()

                con.execute(f'CREATE OR REPLACE TABLE sqldb."{det_tbl}" AS SELECT * FROM _mat_det;')
                con.close()
                con = None

                # Create index on physical table in SQLite
                conn_idx = sqlite3.connect(db_path, timeout=30.0)
                try:
                    if vch_col and fn in (20, 34):
                        conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{det_tbl}_vch" ON "{det_tbl}"("{vch_col}");')
                    elif acc_col:
                        conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{det_tbl}_acc" ON "{det_tbl}"("{acc_col}");')
                    conn_idx.commit()
                except Exception:
                    pass
                finally:
                    conn_idx.close()
                print(f"[ExportService] Auto-materialized {det_tbl} to physical table in SQLite.")
            else:
                con.close()
                con = None
        except Exception as e_mat:
            if con is not None:
                try: con.close()
                except Exception: pass
            print(f"[ExportService] Notice: could not auto-materialize {det_tbl}: {e_mat}")

    def _get_flag_counts(self, flag_num):
        """Returns (summary_count, detail_count) in <1ms without loading any rows into pandas."""
        s_cnt = 0
        d_cnt = 0
        res = self._current_results.get(flag_num) or self._current_results.get(str(flag_num))
        if res and isinstance(res, dict):
            # Check if this flag explicitly completed with 0 results or error
            if res.get("total_cases") == 0 and res.get("total_detail_rows") == 0:
                return 0, 0
            if "error" in res and res["error"]:
                return 0, 0

            if "total_cases" in res and res["total_cases"] is not None:
                try: s_cnt = int(res["total_cases"])
                except Exception: pass
            elif "total_flagged_rows" in res and res["total_flagged_rows"] is not None:
                try: s_cnt = int(res["total_flagged_rows"])
                except Exception: pass

            s_df = res.get("flagged_df")
            if s_cnt == 0 and s_df is not None and hasattr(s_df, "__len__"):
                s_cnt = len(s_df)
            elif s_cnt == 0 and "flagged" in res and isinstance(res["flagged"], (list, tuple)):
                s_cnt = len(res["flagged"])

            if "total_detail_rows" in res and res["total_detail_rows"] is not None:
                try: d_cnt = int(res["total_detail_rows"])
                except Exception: pass
            elif "detail_rows" in res and res["detail_rows"] is not None:
                try: d_cnt = int(res["detail_rows"])
                except Exception: pass

            d_df = self._extract_detail_df_from_res(res)
            if d_cnt == 0 and d_df is not None and hasattr(d_df, "__len__"):
                d_cnt = len(d_df)
            elif d_cnt == 0 and "detail" in res and isinstance(res["detail"], (list, tuple)):
                d_cnt = len(res["detail"])

            if s_cnt > 0 or d_cnt > 0:
                return s_cnt, d_cnt

            if s_df is not None and getattr(s_df, "empty", False):
                return 0, 0

        candidate_dbs = self._get_candidate_dbs()

        for db_path in candidate_dbs:
            if db_path and os.path.exists(db_path):
                try:
                    conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=5.0)
                    s_tbl = f"flag_{flag_num}_summary"
                    d_tbl = f"flag_{flag_num}_detail"
                    s_row = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (s_tbl,)).fetchone()
                    if s_row:
                        s_cnt = conn.execute(f'SELECT count(*) FROM "{s_tbl}"').fetchone()[0]

                    if s_cnt == 0:
                        conn.close()
                        return 0, 0

                    d_row = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (d_tbl,)).fetchone()
                    if d_row:
                        if d_row[0] == 'table':
                            d_cnt = conn.execute(f'SELECT count(*) FROM "{d_tbl}"').fetchone()[0]
                        else:
                            # d_tbl is a VIEW! Avoid evaluating full unindexed view join
                            try:
                                fn = int(flag_num) if str(flag_num).isdigit() else 0
                            except Exception:
                                fn = 0
                            if fn == 20:
                                d_cnt = s_cnt
                            elif fn == 34:
                                cur_sum = conn.execute(f'SELECT sum("POL Transaction Count") FROM "{s_tbl}"')
                                r_sum = cur_sum.fetchone()
                                d_cnt = int(r_sum[0]) if (r_sum and r_sum[0] is not None) else s_cnt
                            else:
                                d_cnt = s_cnt
                    conn.close()
                    if s_cnt > 0 or d_cnt > 0:
                        return s_cnt, d_cnt
                except Exception:
                    pass
        return s_cnt, d_cnt

    def _stream_table_to_csv(self, conn, table_name, target_csv_path, flag_num=None, cancel_check=None, mask_sensitive=False):
        """Streams an entire SQLite table to CSV with chunking (<20MB RAM) and column pruning."""
        # Ensure that if table_name is an unindexed SQLite VIEW, it is materialized first
        is_view = False
        try:
            v_check = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (table_name,)).fetchone()
            is_view = bool(v_check and v_check[0] == 'view')
        except Exception:
            pass

        if is_view and flag_num:
            try:
                import merge_logic
                db_p = self._get_active_db_path() or getattr(merge_logic, "DB_NAME", None) or os.path.join(self.api._base_dir, "POL Analyser", "payments.db")
                self._ensure_physical_detail_table(flag_num, db_p)
            except Exception:
                pass

        cur = conn.cursor()
        cur.execute(f'PRAGMA table_info("{table_name}")')
        col_info = cur.fetchall()
        all_cols = [c[1] for c in col_info]

        try:
            fn = int(flag_num) if str(flag_num).isdigit() else 0
        except Exception:
            fn = 0
        is_vlc = fn in (18, 19, 20, 32, 33, 34)
        vlc_cols = {
            'VLC_MONTH', 'VLC_YEAR', 'VLC_SEC_MHCD', 'VLC_VOU_NO', 'VLC_GNCD',
            'VLC_GHCD', 'VLC_SHCD', 'VLC_DHCD', 'VLC_SDCD', 'VLC_AMOUNT', 'VLC_REFUND', 'VLC_DDO_CD'
        }

        cols_to_keep = []
        for c in all_cols:
            if str(c).startswith("_") or str(c).lower() == "rowid":
                continue
            if not is_vlc and (c in vlc_cols or str(c).upper().startswith("VLC_")):
                continue
            cols_to_keep.append(c)

        from services.privacy_masker import classify_columns, is_full_unmasked_duplicate_column, mask_cell
        raw_keep = [c for c in cols_to_keep if not (mask_sensitive and is_full_unmasked_duplicate_column(c))]
        mask_kinds = classify_columns(raw_keep) if mask_sensitive else [""] * len(raw_keep)
        quoted_cols = ', '.join([f'"{c}"' for c in raw_keep])
        cur.execute(f'SELECT {quoted_cols} FROM "{table_name}"')

        with open(target_csv_path, 'w', newline='', encoding='utf-8', buffering=1048576) as f:
            writer = csv.writer(f)
            writer.writerow(raw_keep)
            while True:
                if cancel_check and cancel_check():
                    break
                chunk = cur.fetchmany(50000)
                if not chunk:
                    break
                if mask_sensitive:
                    writer.writerows([
                        [mask_cell(v, mask_kinds[idx]) for idx, v in enumerate(row)]
                        for row in chunk
                    ])
                else:
                    writer.writerows(chunk)
        cur.close()

    def _get_flag_detail_row_count(self, flag_num):
        """Quickly check row count of detail table in memory or SQLite in 5ms without loading all rows into pandas."""
        try:
            res = self._current_results.get(flag_num) or self._current_results.get(str(flag_num))
            if res and isinstance(res, dict):
                det = self._extract_detail_df_from_res(res)
                if det is not None:
                    return len(det)
                if "total_detail_rows" in res and res["total_detail_rows"] is not None:
                    try: return int(res["total_detail_rows"])
                    except Exception: pass
                if "total_cases" in res and res["total_cases"] is not None:
                    try: return int(res["total_cases"])
                    except Exception: pass
            import merge_logic
            db_path = self._get_active_db_path() or getattr(merge_logic, "DB_NAME", None) or os.path.join(self.api._base_dir, "POL Analyser", "payments.db")
            if os.path.exists(db_path):
                conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=5.0)
                tbl = f"flag_{flag_num}_detail"
                row = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (tbl,)).fetchone()
                if row:
                    if row[0] == 'view':
                        sum_tbl = f"flag_{flag_num}_summary"
                        s_row = conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (sum_tbl,)).fetchone()
                        if s_row:
                            cnt = conn.execute(f'SELECT count(*) FROM "{sum_tbl}"').fetchone()[0]
                            conn.close()
                            return cnt
                        conn.close()
                        return 0
                    cnt = conn.execute(f'SELECT count(*) FROM "{tbl}"').fetchone()[0]
                    conn.close()
                    return cnt
                conn.close()
        except Exception:
            pass
        return 0

    def export_to_excel(self, flag_num, data_key="flagged", checked_accounts=None, large_format_choice=None, mask_sensitive=None):
        from services.privacy_masker import resolve_mask_flag
        mask_on = resolve_mask_flag(mask_sensitive, self.api)
        try:
            flag_num = int(flag_num)
        except (ValueError, TypeError):
            flag_num = str(flag_num)
        try:
            if flag_num == 0:
                filepath = self.api.save_file_dialog("Merged_POL_Data.xlsx")
                if not filepath:
                    return None
                if not filepath.lower().endswith((".xlsx", ".xls")):
                    filepath += ".xlsx"
                import merge_logic
                active_db = self._get_active_db_path() or merge_logic.DB_NAME
                df = merge_logic.get_cached_df(active_db, merge_logic.TABLE_NAME, apply_exclusions=False)
                if df is None or df.empty:
                    return {"error": "No data to export."}
                sheets_dict = {"Merged Data": df}
                group_cols = ["account"]
            else:
                full_name = self._get_flag_full_name(flag_num)

                # Instant check (<5ms) for large datasets > 1,000,000 rows before doing heavy DataFrame loading
                if not large_format_choice:
                    total_det_rows = self._get_flag_detail_row_count(flag_num)
                    if total_det_rows > 1000000:
                        return {
                            "prompt_large_dataset": True,
                            "flag_num": flag_num,
                            "data_key": data_key,
                            "total_rows": total_det_rows,
                            "flag_title": full_name
                        }

                # If user chose single_csv, delegate immediately to CSV export for detail
                if large_format_choice == "single_csv":
                    return self.export_to_csv(flag_num, data_key="detail", checked_accounts=checked_accounts, mask_sensitive=mask_on)

                group_cols = self._get_flag_group_cols(flag_num)
                flagged_df, detail_df = self._load_flag_dfs(flag_num)
                if (flagged_df is None or flagged_df.empty) and (detail_df is None or detail_df.empty):
                    return {"error": "No analysis result cached. Run the flag first."}

                checked_set = None
                if checked_accounts:
                    checked_set = set(str(x).strip() for x in checked_accounts if str(x).strip())
                    if flagged_df is not None and not flagged_df.empty:
                        if hasattr(self.api, "audit") and hasattr(self.api.audit, "_filter_detail_dataframe"):
                            flagged_df = self.api.audit._filter_detail_dataframe(flagged_df, checked_set, flag_num)
                        else:
                            acc_col = next((c for c in flagged_df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                            if acc_col:
                                flagged_df = flagged_df[flagged_df[acc_col].astype(str).str.strip().isin(checked_set)]
                    if detail_df is not None and not detail_df.empty:
                        if hasattr(self.api, "audit") and hasattr(self.api.audit, "_filter_detail_dataframe"):
                            detail_df = self.api.audit._filter_detail_dataframe(detail_df, checked_set, flag_num)
                        else:
                            acc_col_det = next((c for c in detail_df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                            if acc_col_det:
                                detail_df = detail_df[detail_df[acc_col_det].astype(str).str.strip().isin(checked_set)]

                # Align detail only if selection filter was applied (already aligned by _load_flag_dfs)
                if checked_set and flagged_df is not None and detail_df is not None:
                    try:
                        detail_df = self.api.audit._align_detail_df_group_order(flagged_df, detail_df, flag_num)
                    except Exception:
                        pass

                sheets_dict = {}
                if flagged_df is not None and not flagged_df.empty:
                    sheets_dict["Summary View"] = self._prune_export_columns(flagged_df, flag_num)
                if detail_df is not None and not detail_df.empty:
                    sheets_dict["Detail View"] = self._prune_export_columns(detail_df, flag_num)
                sheets_dict = self._attach_flag1_memo_sheets(sheets_dict, flag_num, flagged_df, detail_df, mask_sensitive=mask_on)

                if not sheets_dict:
                    return {"error": "No data to export."}

                filepath = self.api.save_file_dialog(f"{full_name}.xlsx")
                if not filepath:
                    return None
                if not filepath.lower().endswith((".xlsx", ".xls")):
                    filepath += ".xlsx"

            def _do_export(target_path=filepath, sheets=sheets_dict, grp_cols=group_cols, mask_flag=mask_on, fnum=flag_num):
                try:
                    export_helper = _import_export_helper()
                    if str(fnum).strip() == "1" and hasattr(export_helper, "write_flag1_reference_workbook") and "Clean_Account_Summary" in sheets:
                        export_helper.write_flag1_reference_workbook(
                            target_path,
                            sheets.get("Clean_Records"),
                            sheets.get("Clean_Account_Summary"),
                            sheets.get("Removed_Records_Audit"),
                            sheets.get("Cleaning_Summary"),
                            summary_view_df=sheets.get("Summary View"),
                            detail_view_df=sheets.get("Detail View"),
                            mask_sensitive=mask_flag,
                        )
                    else:
                        export_helper.stream_to_excel(target_path, sheets, group_by_cols=grp_cols, mask_sensitive=mask_flag)
                    
                    fp_json = json.dumps(target_path)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},'excel')"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    err_msg = f"Excel export failed: {ex}"
                    err_json = json.dumps(err_msg)
                    self._eval_js(
                        f"if(typeof onExportError==='function')onExportError({err_json})"
                    )
                finally:
                    # Immediately release references and force OS memory trimming
                    try:
                        del sheets
                    except Exception:
                        pass
                    import gc
                    gc.collect()
                    try:
                        from infrastructure.db_manager import trim_process_memory
                        trim_process_memory()
                    except Exception:
                        pass

            threading.Thread(target=_do_export, daemon=True).start()
            return {"started": True}
        except Exception as e:
            return {"error": str(e)}

    def export_to_csv(self, flag_num, data_key="flagged", checked_accounts=None, return_thread=False, mask_sensitive=None):
        from services.privacy_masker import resolve_mask_flag
        mask_on = resolve_mask_flag(mask_sensitive, self.api)
        try:
            flag_num = int(flag_num)
        except (ValueError, TypeError):
            flag_num = str(flag_num)
        try:
            if flag_num == 0:
                full_name = "Merged_POL_Data"
                filepath = self.api.save_file_dialog("Merged_POL_Data.csv")
                if not filepath:
                    return None
                if not filepath.lower().endswith(".csv"):
                    filepath += ".csv"
            else:
                full_name = self._get_flag_full_name(flag_num)
                default_zip_name = f"{full_name}.zip"
                filepath = self.api.save_file_dialog(default_zip_name)
                if not filepath:
                    return None
                if filepath.lower().endswith(".csv"):
                    filepath = filepath[:-4] + ".zip"
                elif not filepath.lower().endswith(".zip"):
                    filepath += ".zip"

            def _do_export():
                try:
                    import merge_logic
                    db_path = self._get_active_db_path() or getattr(merge_logic, "DB_NAME", None)
                    if not db_path or not os.path.exists(db_path):
                        for cp in [
                            os.path.join(self.api.workspace._get_treasury_dir(), "payments.db") if (hasattr(self.api, "workspace") and self.api.workspace and self.api.workspace._get_treasury_dir()) else None,
                            os.path.join(self.api._base_dir, "POL Analyser", "payments.db") if hasattr(self.api, "_base_dir") else None,
                        ]:
                            if cp and os.path.exists(cp):
                                db_path = cp
                                break
                    det_tbl = f"flag_{flag_num}_detail"
                    sum_tbl = f"flag_{flag_num}_summary"

                    exported_direct = False
                    if flag_num == 0 and db_path and os.path.exists(db_path):
                        conn = None
                        try:
                            tbl = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
                            conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
                            row = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (tbl,)).fetchone()
                            if row:
                                cur = conn.cursor()
                                cur.arraysize = 50000
                                cur.execute(f'SELECT * FROM "{tbl}"')
                                headers = [d[0] for d in cur.description]
                                with open(filepath, 'w', newline='', encoding='utf-8', buffering=1048576) as f:
                                    writer = csv.writer(f)
                                    writer.writerow(headers)
                                    while True:
                                        if self._export_cancelled.is_set():
                                            break
                                        chunk = cur.fetchmany(50000)
                                        if not chunk:
                                            break
                                        writer.writerows(chunk)
                                if not self._export_cancelled.is_set():
                                    exported_direct = True
                        except Exception as e_sql:
                            print(f"[ExportService] Direct SQLite CSV stream for merged table failed: {e_sql}")
                        finally:
                            if conn is not None:
                                try:
                                    conn.close()
                                except Exception:
                                    pass

                    has_in_memory = False
                    res_mem = None
                    try:
                        res_mem = self._current_results.get(flag_num) if hasattr(self, "_current_results") else None
                        if res_mem is None and hasattr(self, "_current_results"):
                            res_mem = self._current_results.get(str(flag_num))
                        if res_mem and isinstance(res_mem, dict):
                            f_df = res_mem.get("flagged_df")
                            d_df = res_mem.get("detail_df")
                            if f_df is not None and not (hasattr(f_df, "empty") and f_df.empty) and d_df is not None and not (hasattr(d_df, "empty") and d_df.empty):
                                has_in_memory = True
                    except Exception:
                        pass

                    if flag_num != 0 and db_path and os.path.exists(db_path) and not checked_accounts and not has_in_memory:
                        try:
                            self._ensure_physical_detail_table(flag_num, db_path)
                            conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
                            has_sum = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (sum_tbl,)).fetchone())
                            has_det = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (det_tbl,)).fetchone())

                            expect_det = True
                            if res_mem and isinstance(res_mem, dict) and "has_detail" in res_mem:
                                expect_det = bool(res_mem.get("has_detail"))

                            if has_sum and (has_det or not expect_det):
                                with zipfile.ZipFile(filepath, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                                    # 1. Summary CSV
                                    if has_sum:
                                        cur_sum = conn.cursor()
                                        cur_sum.arraysize = 50000
                                        # Exclude internal helper columns with leading underscore
                                        cur_sum.execute(f'SELECT * FROM "{sum_tbl}" LIMIT 0')
                                        from services.privacy_masker import classify_columns, is_full_unmasked_duplicate_column, mask_cell
                                        s_headers = [d[0] for d in cur_sum.description if not str(d[0]).startswith('_') and str(d[0]).lower() != 'rowid' and not (mask_on and is_full_unmasked_duplicate_column(d[0]))]
                                        s_kinds = classify_columns(s_headers) if mask_on else [""] * len(s_headers)
                                        s_cols = ', '.join([f'"{h}"' for h in s_headers])
                                        cur_sum.execute(f'SELECT {s_cols} FROM "{sum_tbl}"')
                                        with zf.open(f"{full_name}_Summary.csv", 'w') as bf:
                                            with io.TextIOWrapper(bf, encoding='utf-8-sig', newline='') as tf:
                                                swriter = csv.writer(tf)
                                                swriter.writerow(s_headers)
                                                while True:
                                                    if self._export_cancelled.is_set():
                                                        break
                                                    schunk = cur_sum.fetchmany(50000)
                                                    if not schunk:
                                                        break
                                                    if mask_on:
                                                        swriter.writerows([[mask_cell(v, s_kinds[i]) for i, v in enumerate(row)] for row in schunk])
                                                    else:
                                                        swriter.writerows(schunk)

                                    # 2. Detail CSV
                                    if has_det and not self._export_cancelled.is_set():
                                        cur_det = conn.cursor()
                                        cur_det.arraysize = 50000
                                        cur_det.execute(f'SELECT * FROM "{det_tbl}" LIMIT 0')
                                        fn = int(flag_num) if str(flag_num).isdigit() else 0
                                        is_vlc = fn in (18, 19, 20, 32, 33, 34)
                                        vlc_cols = {
                                            'VLC_MONTH', 'VLC_YEAR', 'VLC_SEC_MHCD', 'VLC_VOU_NO', 'VLC_GNCD',
                                            'VLC_GHCD', 'VLC_SHCD', 'VLC_DHCD', 'VLC_SDCD', 'VLC_AMOUNT', 'VLC_REFUND', 'VLC_DDO_CD'
                                        }
                                        from services.privacy_masker import classify_columns, is_full_unmasked_duplicate_column, mask_cell
                                        d_headers = [d[0] for d in cur_det.description if not str(d[0]).startswith('_') and str(d[0]).lower() != 'rowid' and not (mask_on and is_full_unmasked_duplicate_column(d[0]))]
                                        if not is_vlc:
                                            has_vlc_data = False
                                            try:
                                                chk_vlc = conn.execute(f'SELECT 1 FROM "{det_tbl}" WHERE VLC_SEC_MHCD IS NOT NULL LIMIT 1').fetchone()
                                                has_vlc_data = bool(chk_vlc)
                                            except Exception:
                                                has_vlc_data = False
                                            if not has_vlc_data:
                                                d_headers = [h for h in d_headers if h not in vlc_cols and not str(h).upper().startswith("VLC_")]
                                        d_kinds = classify_columns(d_headers) if mask_on else [""] * len(d_headers)
                                        d_cols = ', '.join([f'"{h}"' for h in d_headers])
                                        cur_det.execute(f'SELECT {d_cols} FROM "{det_tbl}"')
                                        with zf.open(f"{full_name}_Detail.csv", 'w') as bf:
                                            with io.TextIOWrapper(bf, encoding='utf-8-sig', newline='') as tf:
                                                dwriter = csv.writer(tf)
                                                dwriter.writerow(d_headers)
                                                while True:
                                                    if self._export_cancelled.is_set():
                                                        break
                                                    dchunk = cur_det.fetchmany(50000)
                                                    if not dchunk:
                                                        break
                                                    if mask_on:
                                                        dwriter.writerows([[mask_cell(v, d_kinds[i]) for i, v in enumerate(row)] for row in dchunk])
                                                    else:
                                                        dwriter.writerows(dchunk)

                                conn.close()
                                if not self._export_cancelled.is_set():
                                    exported_direct = True
                            else:
                                conn.close()
                        except Exception as e_sql:
                            print(f"[ExportService] Direct SQLite ZIP stream failed: {e_sql}")

                    if self._export_cancelled.is_set():
                        if os.path.exists(filepath):
                            try: os.remove(filepath)
                            except Exception: pass
                        self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                        return

                    if not exported_direct:
                        if flag_num == 0:
                            active_db = self._get_active_db_path() or merge_logic.DB_NAME
                            df = merge_logic.get_cached_df(active_db, merge_logic.TABLE_NAME, apply_exclusions=False)
                            if df is None or df.empty:
                                self._eval_js('if(typeof onExportError==="function")onExportError("No data to export.")')
                                return
                            export_helper = _import_export_helper()
                            export_helper.stream_to_csv_text(filepath, {"Merged Data": df}, "CSV", mask_sensitive=mask_on)
                        else:
                            flagged_df, detail_df = self._load_flag_dfs(flag_num)
                            if (flagged_df is None or flagged_df.empty) and (detail_df is None or detail_df.empty):
                                self._eval_js('if(typeof onExportError==="function")onExportError("No analysis result cached.")')
                                return
                            if checked_accounts:
                                checked_set = set(str(x).strip() for x in checked_accounts if str(x).strip())
                                if flagged_df is not None and not flagged_df.empty:
                                    if hasattr(self.api, "audit") and hasattr(self.api.audit, "_filter_detail_dataframe"):
                                        flagged_df = self.api.audit._filter_detail_dataframe(flagged_df, checked_set, flag_num)
                                    else:
                                        acc_col = next((c for c in flagged_df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                                        if acc_col:
                                            flagged_df = flagged_df[flagged_df[acc_col].astype(str).str.strip().isin(checked_set)].copy()
                                if detail_df is not None and not detail_df.empty:
                                    if hasattr(self.api, "audit") and hasattr(self.api.audit, "_filter_detail_dataframe"):
                                        detail_df = self.api.audit._filter_detail_dataframe(detail_df, checked_set, flag_num)
                                    else:
                                        acc_col_det = next((c for c in detail_df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                                        if acc_col_det:
                                            detail_df = detail_df[detail_df[acc_col_det].astype(str).str.strip().isin(checked_set)].copy()

                            from services.privacy_masker import mask_dataframe
                            with zipfile.ZipFile(filepath, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                                if flagged_df is not None and not flagged_df.empty:
                                    clean_sum = mask_dataframe(self._prune_export_columns(flagged_df, flag_num), mask_sensitive=mask_on)
                                    with zf.open(f"{full_name}_Summary.csv", 'w') as bf:
                                        with io.TextIOWrapper(bf, encoding='utf-8-sig', newline='') as tf:
                                            clean_sum.to_csv(tf, index=False, encoding='utf-8-sig')
                                if detail_df is not None and not detail_df.empty and not self._export_cancelled.is_set():
                                    clean_det = mask_dataframe(self._prune_export_columns(detail_df, flag_num), mask_sensitive=mask_on)
                                    with zf.open(f"{full_name}_Detail.csv", 'w') as bf:
                                        with io.TextIOWrapper(bf, encoding='utf-8-sig', newline='') as tf:
                                            clean_det.to_csv(tf, index=False, encoding='utf-8-sig')

                    if self._export_cancelled.is_set():
                        if os.path.exists(filepath):
                            try: os.remove(filepath)
                            except Exception: pass
                        self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                        return

                    fp_json = json.dumps(filepath)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},'csv')"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    err_json = json.dumps(str(ex))
                    self._eval_js(
                        f"if(typeof onExportError==='function')onExportError({err_json})"
                    )

            t = threading.Thread(target=_do_export, daemon=True)
            t.start()
            self._last_csv_thread = t
            result = {"started": True}
            if return_thread:
                result["_thread"] = t
            return result
        except Exception as e:
            return {"error": str(e)}

    def export_to_parquet(self, flag_num, data_key="detail", checked_accounts=None, mask_sensitive=None):
        """
        Exports high-throughput columnar Parquet file with ZSTD compression.
        Yields up to 90% storage reduction and loads 50x faster into PowerBI/Excel/DuckDB.
        """
        try:
            from services.privacy_masker import (
                mask_dataframe, mask_pyarrow_batch_dict, resolve_mask_flag
            )
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            try:
                flag_num = int(flag_num)
            except (ValueError, TypeError):
                flag_num = str(flag_num)

            if flag_num == 0:
                default_name = "Merged_POL_Data.parquet"
            else:
                full_name = self._get_flag_full_name(flag_num)
                default_name = f"{full_name}_{data_key.capitalize()}.parquet"

            filepath = self.api.save_file_dialog(default_name)
            if not filepath:
                return None
            if not filepath.lower().endswith(".parquet"):
                filepath += ".parquet"

            def _do_parquet_export():
                try:
                    if flag_num == 0:
                        import merge_logic
                        cand_db = self._get_active_db_path()
                        db_path = cand_db if isinstance(cand_db, str) and cand_db else (getattr(merge_logic, "DB_NAME", None) or os.path.join(self.api._base_dir, "POL Analyser", "payments.db"))
                        tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
                        if not os.path.exists(db_path):
                            self._eval_js('if(typeof onExportError==="function")onExportError("Database not found.")')
                            return
                        import sqlite3
                        import pyarrow as pa
                        import pyarrow.parquet as pq
                        con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
                        cur = con.cursor()
                        cur.execute(f'SELECT * FROM "{tbl_name}" LIMIT 0;')
                        col_names = [d[0] for d in cur.description if not d[0].startswith("_")]
                        cols_sql = ", ".join([f'"{c}"' for c in col_names])
                        cur.execute(f'SELECT {cols_sql} FROM "{tbl_name}";')
                        writer = None
                        while True:
                            chunk = cur.fetchmany(50000)
                            if not chunk:
                                break
                            batch_dict = {
                                col: [str(row[i]) if (row[i] is not None and not isinstance(row[i], (int, float))) else row[i] for row in chunk]
                                for i, col in enumerate(col_names)
                            }
                            if mask_on:
                                batch_dict = mask_pyarrow_batch_dict(batch_dict, mask_sensitive=True)
                            batch_table = pa.Table.from_pydict(batch_dict)
                            if writer is None:
                                writer = pq.ParquetWriter(filepath, batch_table.schema, compression="zstd")
                            writer.write_table(batch_table)
                        if writer:
                            writer.close()
                        con.close()
                    else:
                        flagged_df, detail_df = self._load_flag_dfs(flag_num)
                        target_df = detail_df if data_key == "detail" else flagged_df
                        if target_df is None or (hasattr(target_df, "empty") and target_df.empty):
                            self._eval_js('if(typeof onExportError==="function")onExportError("No data available to export.")')
                            return
                        if checked_accounts:
                            checked_set = set(str(x).strip() for x in checked_accounts)
                            acc_col = next((c for c in target_df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                            if acc_col:
                                target_df = target_df[target_df[acc_col].astype(str).str.strip().isin(checked_set)].copy()
                        clean_df = mask_dataframe(self._prune_export_columns(target_df, flag_num), mask_sensitive=mask_on)
                        clean_df.to_parquet(filepath, engine="pyarrow", compression="zstd", index=False)
                    fp_json = json.dumps(filepath)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},'parquet')"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    err_json = json.dumps(str(ex))
                    self._eval_js(f"if(typeof onExportError==='function')onExportError({err_json})")
                finally:
                    import gc
                    gc.collect()
                    try:
                        from infrastructure.db_manager import trim_process_memory
                        trim_process_memory()
                    except Exception:
                        pass

            t = threading.Thread(target=_do_parquet_export, daemon=True)
            t.start()
            return {"started": True, "filepath": filepath}
        except Exception as e:
            return {"error": str(e)}

    def export_merged_payroll(self, format_type="excel", large_format_choice=None, mask_sensitive=None):
        """
        Exports all records from the merged payroll database (salary_data.db) to Excel or CSV.
        Supports:
        - Excel (.xlsx) streaming with zebra stripes and grouping (by ddo_code / office_name)
        - Fast CSV (.csv) streaming via direct SQLite chunking with utf-8-sig encoding
        - Cancellation support via self._export_cancelled
        - Large dataset (> 1M rows) warning / split selection prompt
        """
        try:
            from services.privacy_masker import (
                classify_columns, is_full_unmasked_duplicate_column, mask_cell, resolve_mask_flag
            )
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            format_type = str(format_type).lower().strip()
            if format_type not in ("excel", "csv", "xlsx"):
                format_type = "excel"
            if format_type == "xlsx":
                format_type = "excel"

            # 1. Locate payroll database (workspace-isolated first)
            try:
                import payroll_merge_logic
                tbl_name = payroll_merge_logic.TABLE_NAME
                db_path = None
                if self.api and hasattr(self.api, "get_active_payroll_db_path"):
                    cand = self.api.get_active_payroll_db_path()
                    if cand and os.path.exists(cand):
                        db_path = cand
                if not db_path:
                    db_path = payroll_merge_logic.DB_NAME
            except Exception:
                db_path = os.path.join(PAYROLL_DIR, "salary_data.db")
                tbl_name = "salary_data"

            if not os.path.exists(db_path):
                return {"error": "Merged Payroll database not found. Please merge files first."}

            # 2. Check total row count in SQLite (< 5ms)
            try:
                conn_cnt = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=10.0)
                cur_cnt = conn_cnt.cursor()
                cur_cnt.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (tbl_name,))
                if not cur_cnt.fetchone():
                    conn_cnt.close()
                    return {"error": f"Payroll table '{tbl_name}' does not exist in database."}
                total_rows = cur_cnt.execute(f'SELECT count(*) FROM "{tbl_name}"').fetchone()[0]
                conn_cnt.close()
            except Exception as e_cnt:
                return {"error": f"Error accessing payroll database: {e_cnt}"}

            if total_rows == 0:
                return {"error": "Payroll database contains 0 records. Nothing to export."}

            # 3. Prompt if dataset exceeds Excel's 1,000,000 sheet limit and user didn't choose yet
            if format_type == "excel" and total_rows > 1000000 and not large_format_choice:
                return {
                    "prompt_large_dataset": True,
                    "format": "payroll_merged",
                    "total_rows": total_rows,
                    "flag_title": "Merged Payroll Database"
                }

            if large_format_choice == "single_csv":
                format_type = "csv"

            # 4. Prompt Save File Dialog
            if format_type == "csv":
                default_filename = "Merged_Payroll_Data.csv"
                filepath = self.api.save_file_dialog(default_filename)
                if not filepath:
                    return None
                if not filepath.lower().endswith(".csv"):
                    filepath += ".csv"
            else:
                default_filename = "Merged_Payroll_Data.xlsx"
                filepath = self.api.save_file_dialog(default_filename)
                if not filepath:
                    return None
                if not filepath.lower().endswith((".xlsx", ".xls")):
                    filepath += ".xlsx"

            self._export_cancelled.clear()

            def _do_payroll_export():
                try:
                    if format_type == "csv":
                        conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=30.0)
                        cur = conn.cursor()
                        cur.arraysize = 50000
                        cur.execute(f'SELECT * FROM "{tbl_name}"')
                        raw_headers = [d[0] for d in cur.description]
                        raw_kinds = classify_columns(raw_headers) if mask_on else [""] * len(raw_headers)
                        keep_idx = [i for i, k in enumerate(raw_kinds) if k != "drop"]
                        headers = [raw_headers[i] for i in keep_idx]
                        out_kinds = [raw_kinds[i] for i in keep_idx]
                        with open(filepath, 'w', newline='', encoding='utf-8-sig', buffering=1048576) as f:
                            writer = csv.writer(f)
                            writer.writerow(headers)
                            while True:
                                if self._export_cancelled.is_set():
                                    break
                                chunk = cur.fetchmany(50000)
                                if not chunk:
                                    break
                                if mask_on:
                                    writer.writerows([
                                        [mask_cell(row[i], out_kinds[idx]) for idx, i in enumerate(keep_idx)]
                                        for row in chunk
                                    ])
                                else:
                                    writer.writerows(chunk)
                        conn.close()
                    else:
                        export_helper = _import_export_helper()

                        conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=30.0)
                        df = pd.read_sql_query(f'SELECT * FROM "{tbl_name}"', conn)
                        conn.close()

                        if self._export_cancelled.is_set():
                            self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                            return

                        group_cols = []
                        for candidate in ["ddo_code", "office_name", "employee_code"]:
                            if candidate in df.columns:
                                group_cols.append(candidate)
                                break

                        export_helper.stream_to_excel(
                            filepath,
                            {"Merged Payroll Data": df},
                            group_by_cols=group_cols or None,
                            mask_sensitive=mask_on,
                        )

                    if self._export_cancelled.is_set():
                        if os.path.exists(filepath):
                            try:
                                os.remove(filepath)
                            except Exception:
                                pass
                        self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                        return

                    fp_json = json.dumps(filepath)
                    fmt_json = json.dumps(format_type)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},{fmt_json})"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    if os.path.exists(filepath) and os.path.getsize(filepath) == 0:
                        try:
                            os.remove(filepath)
                        except Exception:
                            pass
                    err_msg = f"Payroll export failed: {ex}"
                    err_json = json.dumps(err_msg)
                    self._eval_js(
                        f"if(typeof onExportError==='function')onExportError({err_json})"
                    )

            threading.Thread(target=_do_payroll_export, daemon=True).start()
            return {"started": True}
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def export_epay_analysis_data(self, format_type, checked_rows, mask_sensitive=None):
        try:
            from services.privacy_masker import resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            if not checked_rows:
                return {"error": "No checked rows provided for export."}

            ext = ".xlsx" if format_type == "excel" else ".csv"
            default_name = f"EPay_Verification_Results{ext}"
            filepath = self.api.save_file_dialog(default_name)
            if not filepath:
                return None

            df_export = pd.DataFrame(checked_rows)

            def _do_epay_export():
                try:
                    import export_helper
                    acc_col = next((c for c in df_export.columns if "account" in str(c).lower() or "acc" in str(c).lower()), None)
                    group_cols = [acc_col] if acc_col else []
                    
                    sheets = {"E-Payment Results": df_export}
                    if format_type == "excel":
                        export_helper.stream_to_excel(filepath, sheets, group_by_cols=group_cols, mask_sensitive=mask_on)
                    else:
                        export_helper.stream_to_csv_text(filepath, sheets, "CSV", mask_sensitive=mask_on)
                        
                    fp_json = json.dumps(filepath)
                    fmt_json = json.dumps(format_type)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},{fmt_json})"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    err_json = json.dumps(f"Export failed: {ex}")
                    self._eval_js(
                        f"if(typeof onExportError==='function')onExportError({err_json})"
                    )

            threading.Thread(target=_do_epay_export, daemon=True).start()
            return {"started": True}
        except Exception as e:
            return {"error": str(e)}

    def export_custom_rows(self, columns, rows, default_name="Selected_Export", mask_sensitive=None):
        """Export arbitrary selected table rows (e.g. from table floating selection dock)."""
        try:
            from services.privacy_masker import resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            if not rows:
                return {"error": "No rows selected for export."}
            default_file = f"{default_name}.xlsx"
            filepath = self.api.save_file_dialog(default_file)
            if not filepath:
                return {"cancelled": True}
            if not filepath.lower().endswith((".xlsx", ".xls")):
                filepath += ".xlsx"

            # Clean column names from sort indicators or symbols
            cleaned_cols = []
            if columns and isinstance(columns, list):
                for c in columns:
                    if isinstance(c, str):
                        clean_c = c.replace("▲", "").replace("▼", "").replace("[🔍]", "").strip()
                        if clean_c and not clean_c.startswith("_") and clean_c not in ("📁", "e"):
                            cleaned_cols.append(clean_c)

            df_export = pd.DataFrame(rows)
            # Remove internal frontend properties
            internal_cols = [c for c in df_export.columns if str(c).startswith("_")]
            if internal_cols:
                df_export = df_export.drop(columns=internal_cols, errors="ignore")

            if cleaned_cols:
                for c in cleaned_cols:
                    if c not in df_export.columns:
                        df_export[c] = ""
                df_export = df_export[[c for c in cleaned_cols if c in df_export.columns]]

            def _do_custom_export(target_path=filepath, df=df_export, mask_flag=mask_on):
                try:
                    export_helper = _import_export_helper()
                    acc_col = next((c for c in df.columns if "account" in str(c).lower() or "acc" in str(c).lower()), None)
                    group_cols = [acc_col] if acc_col else []
                    sheets = {"Selected Records": df}
                    export_helper.stream_to_excel(target_path, sheets, group_by_cols=group_cols, mask_sensitive=mask_flag)
                    
                    fp_json = json.dumps(target_path)
                    self._eval_js(
                        f"if(typeof onExportComplete==='function')onExportComplete({fp_json},'excel')"
                    )
                except Exception as ex:
                    traceback.print_exc()
                    err_json = json.dumps(f"Export failed: {ex}")
                    self._eval_js(
                        f"if(typeof onExportError==='function')onExportError({err_json})"
                    )

            threading.Thread(target=_do_custom_export, daemon=True).start()
            return {"started": True, "filepath": filepath}
        except Exception as e:
            return {"error": str(e)}

    def export_selected_voucher_folders(self, checked_rows, target_dir=None):
        """
        Export downloaded voucher folders and files for selected rows into target_dir.
        Generates an Excel manifest summarizing all exported vouchers and their statuses.
        """
        try:
            if not checked_rows or not isinstance(checked_rows, list):
                return {"error": "No vouchers selected for export."}

            # If target_dir is not provided, prompt user via workspace directory dialog in desktop mode,
            # or auto-assign a staged export directory in web server mode / headless mode
            is_web = getattr(self.api, "is_web_mode", False) or getattr(self.api, "_window", None) is None
            if not target_dir:
                if not is_web and hasattr(self.api, "workspace") and hasattr(self.api.workspace, "select_folder"):
                    target_dir = self.api.workspace.select_folder()
                    if target_dir is None and getattr(self.api.workspace, "_window", None) is not None:
                        return {"cancelled": True}

            if not target_dir:
                from services.common import BASE_DIR
                export_base = None
                if hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):
                    export_base = self.api._settings.get("export_folder")
                if not export_base and hasattr(self.api, "workspace"):
                    uname = getattr(self.api, "_username", None) or (self.api._settings.get("username", "default") if hasattr(self.api, "_settings") else "default")
                    clean_user = "".join(c for c in str(uname or "default") if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "default"
                    export_base = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_user, "exports")
                if not export_base:
                    export_base = os.path.join(BASE_DIR, "USER_DATA", "workspaces", "default", "exports")

                os.makedirs(export_base, exist_ok=True)
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                sample_row = checked_rows[0] if checked_rows and isinstance(checked_rows, list) and len(checked_rows) > 0 else None
                tr_name = ""
                if sample_row:
                    from services.treasury_helper import TreasuryResolver
                    tr_name, _ = TreasuryResolver.extract_treasury_from_row(sample_row)
                if not tr_name:
                    tr_name = getattr(self.api, "_current_treasury", "") or (self.api._settings.get("current_treasury", "") if hasattr(self.api, "_settings") else "") or "Vouchers"
                clean_tr = "".join(c for c in str(tr_name) if c.isalnum() or c in ('_', '-')) or "Vouchers"
                target_dir = os.path.join(export_base, f"Exported_Vouchers_{clean_tr}_{ts}")

            if not os.path.exists(target_dir):
                try:
                    os.makedirs(target_dir, exist_ok=True)
                except Exception as e:
                    return {"error": f"Could not create destination directory: {e}"}

            # Determine treasury hint if available from rows
            sample_row = checked_rows[0] if checked_rows and isinstance(checked_rows, list) and len(checked_rows) > 0 else None
            treasury_hint = None
            if sample_row:
                from services.treasury_helper import TreasuryResolver
                treasury_hint, _ = TreasuryResolver.extract_treasury_from_row(sample_row)

            # Collect candidate search directories
            settings = getattr(self.api, "_settings", {}) or {}
            search_dirs = collect_voucher_search_dirs(self.api, settings, row_data=sample_row, treasury_hint=treasury_hint)
            resolver = VoucherFolderResolver(search_dirs=search_dirs, expected_treasury_code=treasury_hint)

            copied_count = 0
            missing_count = 0
            manifest_records = []
            copied_dest_folders = set()

            for idx, row in enumerate(checked_rows, 1):
                info = resolver.resolve(row, fallback_sr=idx)

                if info["found"] and info["path"]:
                    src_path = info["path"]
                    dst_folder_name = info.get("canonical_folder_name") or info.get("folder_name")
                    dst_path = os.path.join(target_dir, dst_folder_name)
                    os.makedirs(dst_path, exist_ok=True)

                    try:
                        if os.path.abspath(src_path) != os.path.abspath(dst_path):
                            shutil.copytree(src_path, dst_path, dirs_exist_ok=True)
                        for sib in info.get("sibling_paths", []):
                            if os.path.exists(sib) and os.path.abspath(sib) != os.path.abspath(dst_path):
                                shutil.copytree(sib, dst_path, dirs_exist_ok=True)

                        dst_files = [f for f in os.listdir(dst_path) if os.path.isfile(os.path.join(dst_path, f))]
                        if dst_folder_name not in copied_dest_folders:
                            copied_dest_folders.add(dst_folder_name)
                            copied_count += 1
                        status = "Exported"
                    except Exception as ex:
                        status = f"Copy Failed: {ex}"
                        dst_files = info.get("files", [])

                    manifest_records.append({
                        "Sr No": idx,
                        "Voucher No": info["voucher_no"],
                        "Party Name": info["party_name"],
                        "Account No": info["clean_acc"] or row.get("Account No", ""),
                        "Date of Payment": info["date_of_payment"],
                        "Amount Paid": info["amount_paid"],
                        "Export Status": status,
                        "Files Count": len(dst_files),
                        "Folder Name": dst_folder_name,
                        "Source Location": src_path
                    })
                else:
                    missing_count += 1
                    manifest_records.append({
                        "Sr No": idx,
                        "Voucher No": info["voucher_no"],
                        "Party Name": info["party_name"],
                        "Account No": info["clean_acc"] or row.get("Account No", ""),
                        "Date of Payment": info["date_of_payment"],
                        "Amount Paid": info["amount_paid"],
                        "Export Status": "Not Downloaded",
                        "Files Count": 0,
                        "Folder Name": "-",
                        "Source Location": "-"
                    })

            # Generate Styled Excel Manifest
            manifest_filename = "Exported_Vouchers_Manifest.xlsx"
            manifest_path = os.path.join(target_dir, manifest_filename)
            self._write_manifest_excel(manifest_path, manifest_records)

            # Package into ZIP archive for browser download and local archiving
            zip_path = None
            try:
                base_archive = target_dir.rstrip("/\\")
                zip_archive = shutil.make_archive(base_archive, "zip", root_dir=target_dir)
                zip_path = os.path.normpath(zip_archive)
            except Exception as ez:
                print(f"[ExportService] Warning creating voucher zip archive: {ez}")

            # Open the exported directory in OS only if in desktop GUI mode
            if not is_web and getattr(self.api, "_window", None) is not None:
                try:
                    os.startfile(target_dir)
                except Exception:
                    pass

            return {
                "success": True,
                "total": len(checked_rows),
                "copied_count": copied_count,
                "missing_count": missing_count,
                "target_dir": target_dir,
                "manifest_path": manifest_path,
                "zip_path": zip_path,
                "export_file": zip_path,
                "path": zip_path or manifest_path
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def _write_manifest_excel(self, filepath, records):
        """Generate a professionally styled Excel manifest using openpyxl."""
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
            from openpyxl.utils import get_column_letter

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Exported Vouchers"
            ws.views.sheetView[0].showGridLines = True

            headers = [
                "Sr No", "Voucher No", "Party Name", "Account No",
                "Date of Payment", "Amount Paid", "Export Status",
                "Files Count", "Folder Name", "Source Location"
            ]

            header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            center_align = Alignment(horizontal="center", vertical="center")
            left_align = Alignment(horizontal="left", vertical="center")
            right_align = Alignment(horizontal="right", vertical="center")

            thin_border = Border(
                left=Side(style="thin", color="E2E8F0"),
                right=Side(style="thin", color="E2E8F0"),
                top=Side(style="thin", color="E2E8F0"),
                bottom=Side(style="thin", color="E2E8F0")
            )

            ws.append(headers)
            ws.row_dimensions[1].height = 26
            for col_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = center_align

            zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
            success_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
            success_font = Font(name="Calibri", size=10, color="166534", bold=True)
            missing_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
            missing_font = Font(name="Calibri", size=10, color="991B1B", bold=True)
            regular_font = Font(name="Calibri", size=10, color="0F172A")

            for r_idx, rec in enumerate(records, start=2):
                ws.row_dimensions[r_idx].height = 20
                is_even = (r_idx % 2 == 0)
                row_fill = zebra_fill if is_even else None

                row_values = [
                    rec.get("Sr No", ""),
                    rec.get("Voucher No", ""),
                    rec.get("Party Name", ""),
                    rec.get("Account No", ""),
                    rec.get("Date of Payment", ""),
                    rec.get("Amount Paid", ""),
                    rec.get("Export Status", ""),
                    rec.get("Files Count", 0),
                    rec.get("Folder Name", ""),
                    rec.get("Source Location", "")
                ]
                ws.append(row_values)

                status_val = str(rec.get("Export Status", ""))

                for c_idx in range(1, len(headers) + 1):
                    cell = ws.cell(row=r_idx, column=c_idx)
                    cell.border = thin_border
                    cell.font = regular_font
                    if row_fill:
                        cell.fill = row_fill

                    if c_idx in (1, 5, 8):
                        cell.alignment = center_align
                    elif c_idx == 6:
                        cell.alignment = right_align
                    else:
                        cell.alignment = left_align

                    if c_idx == 7:
                        cell.alignment = center_align
                        if "Exported" in status_val:
                            cell.fill = success_fill
                            cell.font = success_font
                        else:
                            cell.fill = missing_fill
                            cell.font = missing_font

            for col in ws.columns:
                max_len = 0
                col_letter = get_column_letter(col[0].column)
                for cell in col:
                    val_str = str(cell.value or "")
                    if len(val_str) > max_len:
                        max_len = len(val_str)
                ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

            wb.save(filepath)
        except Exception as ex:
            traceback.print_exc()

    def _write_executive_summary_excel(self, filepath, manifest_records, treasury_name="Treasury"):
        import xlsxwriter
        wb = xlsxwriter.Workbook(filepath)
        ws = wb.add_worksheet("Executive Audit Summary")
        ws.set_tab_color('#1e3a8a')

        # Styles
        title_fmt = wb.add_format({
            'bold': True, 'font_size': 14, 'font_color': '#ffffff',
            'bg_color': '#1e3a8a', 'align': 'center', 'valign': 'vcenter'
        })
        sub_fmt = wb.add_format({
            'bold': True, 'font_size': 10, 'font_color': '#ffffff',
            'bg_color': '#1e3a8a', 'align': 'center', 'valign': 'vcenter'
        })
        hdr_fmt = wb.add_format({
            'bold': True, 'font_size': 10, 'font_color': '#ffffff',
            'bg_color': '#2563eb', 'border': 1, 'align': 'center', 'valign': 'vcenter'
        })
        cell_center = wb.add_format({'font_size': 10, 'align': 'center', 'valign': 'vcenter', 'border': 1})
        cell_left = wb.add_format({'font_size': 10, 'align': 'left', 'valign': 'vcenter', 'border': 1})
        cell_int = wb.add_format({'font_size': 10, 'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '#,##0'})
        cell_curr = wb.add_format({'font_size': 10, 'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '₹ #,##,##0.00'})
        cell_risk_crit = wb.add_format({'font_size': 10, 'align': 'center', 'valign': 'vcenter', 'bold': True, 'font_color': '#991b1b', 'bg_color': '#fee2e2', 'border': 1})
        cell_risk_high = wb.add_format({'font_size': 10, 'align': 'center', 'valign': 'vcenter', 'bold': True, 'font_color': '#9a3412', 'bg_color': '#ffedd5', 'border': 1})
        cell_risk_med = wb.add_format({'font_size': 10, 'align': 'center', 'valign': 'vcenter', 'bold': True, 'font_color': '#854d0e', 'bg_color': '#fef9c3', 'border': 1})
        cell_risk_low = wb.add_format({'font_size': 10, 'align': 'center', 'valign': 'vcenter', 'bold': True, 'font_color': '#166534', 'bg_color': '#dcfce7', 'border': 1})
        tot_label = wb.add_format({'font_size': 10, 'bold': True, 'align': 'right', 'valign': 'vcenter', 'bg_color': '#e2e8f0', 'border': 1})
        tot_int = wb.add_format({'font_size': 10, 'bold': True, 'align': 'right', 'valign': 'vcenter', 'bg_color': '#e2e8f0', 'border': 1, 'num_format': '#,##0'})
        tot_curr = wb.add_format({'font_size': 10, 'bold': True, 'align': 'right', 'valign': 'vcenter', 'bg_color': '#e2e8f0', 'border': 1, 'num_format': '₹ #,##,##0.00'})

        # Title Block
        ws.merge_range('A1:G1', 'TI STUDIO PRO — EXECUTIVE AUDIT RED-FLAG SUMMARY REPORT', title_fmt)
        ws.set_row(0, 28)

        gen_time = datetime.datetime.now().strftime("%d-%b-%Y %I:%M %p")
        ws.merge_range('A2:G2', f'District / Treasury: {str(treasury_name).upper()}  |  Generated: {gen_time}  |  Compliance: CAG / IFMIS Audit Rules', sub_fmt)
        ws.set_row(1, 20)

        # Headers
        headers = [
            "Sr No", "Check ID", "Audit Check Title", "Risk Level",
            "Flagged Cases", "Total Amount (INR)", "Exported Report File"
        ]
        ws.set_row(3, 24)
        for col_idx, h_text in enumerate(headers):
            ws.write(3, col_idx, h_text, hdr_fmt)

        # Rows
        row_idx = 4
        for r in manifest_records:
            ws.set_row(row_idx, 20)
            ws.write(row_idx, 0, r["sr"], cell_center)
            ws.write(row_idx, 1, f"Check {r['flag_id']}", cell_center)
            ws.write(row_idx, 2, r["title"], cell_left)

            risk = str(r.get("risk", "HIGH REVIEW")).upper()
            if "CRIT" in risk:
                ws.write(row_idx, 3, risk, cell_risk_crit)
            elif "HIGH" in risk:
                ws.write(row_idx, 3, risk, cell_risk_high)
            elif "MED" in risk:
                ws.write(row_idx, 3, risk, cell_risk_med)
            else:
                ws.write(row_idx, 3, risk, cell_risk_low)

            ws.write_number(row_idx, 4, int(r["cases"]), cell_int)
            ws.write_number(row_idx, 5, float(r["amount"]), cell_curr)
            ws.write(row_idx, 6, r["filename"], cell_left)
            row_idx += 1

        # Total Row
        ws.set_row(row_idx, 22)
        ws.merge_range(row_idx, 0, row_idx, 3, "TOTAL AUDIT EXPOSURE", tot_label)
        if manifest_records:
            start_r = 5  # Excel 1-based row index for row_idx 4
            end_r = row_idx  # Excel 1-based row index for row_idx - 1
            ws.write_formula(row_idx, 4, f"=SUM(E{start_r}:E{end_r})", tot_int)
            ws.write_formula(row_idx, 5, f"=SUM(F{start_r}:F{end_r})", tot_curr)
        else:
            ws.write_number(row_idx, 4, 0, tot_int)
            ws.write_number(row_idx, 5, 0.0, tot_curr)
        ws.write(row_idx, 6, "", tot_label)

        # Auto column widths
        widths = [8, 14, 45, 18, 18, 26, 42]
        for c_idx, w in enumerate(widths):
            ws.set_column(c_idx, c_idx, w)

        wb.close()

    def _write_executive_summary_csv(self, filepath, manifest_records, treasury_name="Treasury"):
        gen_time = datetime.datetime.now().strftime("%d-%b-%Y %I:%M %p")
        headers = ["Sr No", "Check ID", "Audit Check Title", "Risk Level", "Flagged Cases", "Total Amount (INR)", "Exported Report File"]
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(["TI STUDIO PRO — EXECUTIVE AUDIT RED-FLAG SUMMARY REPORT"])
            writer.writerow([f"District / Treasury: {str(treasury_name).upper()}", f"Generated: {gen_time}", "Compliance: CAG / IFMIS Audit Rules"])
            writer.writerow([])
            writer.writerow(headers)
            tot_cases = 0
            tot_amt = 0.0
            for r in manifest_records:
                tot_cases += int(r.get("cases", 0))
                tot_amt += float(r.get("amount", 0.0))
                writer.writerow([
                    r.get("sr", ""),
                    f"Check {r.get('flag_id', '')}",
                    r.get("title", ""),
                    r.get("risk", ""),
                    r.get("cases", 0),
                    f"{float(r.get('amount', 0.0)):.2f}",
                    r.get("filename", "")
                ])
            writer.writerow([])
            writer.writerow(["", "", "TOTAL AUDIT EXPOSURE", "", tot_cases, f"{tot_amt:.2f}", ""])

    def export_executive_summary(self, target_filepath=None):
        """
        Exports the standalone Executive Audit Summary Dossier (.xlsx)
        containing high-level exposure, check counts, and risk matrix.
        """
        try:
            raw_treasury = getattr(self.api, "_current_treasury", None) or (getattr(self.api, "_settings", None) or {}).get("current_treasury", "Audit")
            import re
            treasury = re.sub(r'[\\/*?:"<>|]', "_", str(raw_treasury)).strip() or "Audit"
            timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            default_name = f"Audit_Executive_Summary_{treasury}_{timestamp_str}.xlsx"

            if not target_filepath:
                target_filepath = self.api.save_file_dialog(default_name)
                if not target_filepath:
                    return {"cancelled": True}

            if not target_filepath.lower().endswith(".xlsx"):
                target_filepath += ".xlsx"

            manifest_records = []
            all_flags = list(range(1, 22)) + [32, 33]
            for f in all_flags:
                s_cnt, d_cnt = self._get_flag_counts(f)
                if s_cnt == 0 and d_cnt == 0:
                    continue

                display_title = self._get_flag_display_title(f)
                case_count = s_cnt or d_cnt
                total_amt = 0.0

                res = self._current_results.get(f) or self._current_results.get(str(f))
                if res and isinstance(res, dict) and "stats" in res:
                    stats = res["stats"]
                    if "total_amount" in stats and stats["total_amount"]:
                        try: total_amt = float(stats["total_amount"])
                        except Exception: pass
                    elif "total_flagged_amount" in stats and stats["total_flagged_amount"]:
                        try: total_amt = float(stats["total_flagged_amount"])
                        except Exception: pass
                    if "total_cases" in stats and stats["total_cases"]:
                        try: case_count = int(stats["total_cases"])
                        except Exception: pass
                elif res and isinstance(res, dict):
                    s_df = res.get("flagged_df")
                    if s_df is not None and hasattr(s_df, "columns"):
                        for c in ['Total_Disbursed', 'Amount_Paid', 'total_amount', 'Amount', 'Gross Amount']:
                            if c in s_df.columns:
                                try:
                                    total_amt = float(s_df[c].sum())
                                    break
                                except Exception:
                                    pass

                manifest_records.append({
                    "sr": len(manifest_records) + 1,
                    "flag_id": str(f),
                    "title": display_title,
                    "risk": self._get_flag_risk_level(f),
                    "cases": case_count,
                    "amount": total_amt,
                    "filename": f"Check_{f:02d}_{re.sub(r'[^A-Za-z0-9_]+', '_', display_title).strip('_')[:40]}.xlsx"
                })

            self._write_executive_summary_excel(target_filepath, manifest_records, treasury)
            return {"success": True, "path": target_filepath, "count": len(manifest_records)}
        except Exception as e:
            traceback.print_exc()
            return {"success": False, "error": str(e)}

    def export_all_red_flags_zip(self, target_filepath=None, only_with_flags=True, flags_list=None, export_format="excel", detail_cap=25000, return_thread=False, mask_sensitive=None):
        """
        Batch-exports all audit check reports plus Executive Summary manifest into a single ZIP archive.
        Supports:
        - 'excel': Formatted Excel Dossier with Summary View (100% findings) + Detail View (capped to detail_cap rows). Ultra-fast (~15-20s).
        - 'csv': High-speed raw streamed CSV archive. Exports 100% of ALL rows (even 10M+ rows) in chunks (<25MB RAM, ~35-50s).
        - 'excel_full': Complete Excel without row limits.
        """
        try:
            from services.privacy_masker import mask_dataframe, resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            raw_treasury = getattr(self.api, "_current_treasury", None) or (getattr(self.api, "_settings", None) or {}).get("current_treasury", "Audit")
            import re
            treasury = re.sub(r'[\\/*?:"<>|]', "_", str(raw_treasury)).strip() or "Audit"
            timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            fmt_clean = str(export_format or "excel").lower()
            if fmt_clean == "csv":
                default_zip_name = f"Audit_Red_Flags_CSV_Export_{treasury}_{timestamp_str}.zip"
            else:
                default_zip_name = f"Audit_Red_Flags_Export_{treasury}_{timestamp_str}.zip"

            if not target_filepath:
                target_filepath = self.api.save_file_dialog(default_zip_name)
                if not target_filepath:
                    return {"cancelled": True}

            if not target_filepath.lower().endswith(".zip"):
                target_filepath += ".zip"

            def _worker():
                export_helper = _import_export_helper()

                temp_dir = tempfile.mkdtemp(prefix="ti_audit_export_")
                self._export_cancelled.clear()
                manifest_records = []
                total_cases_all = 0
                total_amount_all = 0.0

                try:
                    if flags_list:
                        check_list = list(flags_list)
                    else:
                        check_list = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 32, 33, 34]
                        try:
                            if hasattr(self, "_current_results") and self._current_results:
                                for k in list(self._current_results.keys()):
                                    if str(k).startswith("custom_") and k not in check_list:
                                        check_list.append(k)
                        except Exception:
                            pass

                        try:
                            import settings_manager
                            check_list = [f for f in check_list if settings_manager.is_check_enabled(f)]
                        except Exception:
                            pass

                    total_checks = len(check_list)
                    completed_count = 0
                    progress_lock = threading.Lock()

                    def _notify_progress(cur_done, tot, title):
                        try:
                            pct = int((cur_done / max(1, tot)) * 100)
                            self._eval_js(
                                f"if(typeof onExportAllProgress==='function')onExportAllProgress("
                                f"{{current:{cur_done}, total:{tot}, flag:{json.dumps(title)}, percent:{pct}}})"
                            )
                        except Exception:
                            pass

                    def _export_single_flag(flag_num):
                        nonlocal completed_count
                        if self._export_cancelled.is_set():
                            return None
                        try:
                            display_title = self._get_flag_display_title(flag_num)
                            full_name = self._get_flag_full_name(flag_num)
                            group_cols = self._get_flag_group_cols(flag_num)

                            with progress_lock:
                                _notify_progress(completed_count, total_checks, f"Processing {display_title}…")

                            # Lightning-fast SQLite/memory pre-flight check (<1ms)
                            s_cnt, d_cnt = self._get_flag_counts(flag_num)
                            if only_with_flags and s_cnt == 0 and d_cnt == 0:
                                with progress_lock:
                                    completed_count += 1
                                    _notify_progress(completed_count, total_checks, display_title)
                                return None

                            case_count = 0
                            total_amt = 0.0

                            # Retrieve cached stats if available
                            res = self._current_results.get(flag_num) or self._current_results.get(str(flag_num))
                            if res and isinstance(res, dict) and "stats" in res:
                                stats = res["stats"]
                                if "total_amount" in stats and stats["total_amount"]:
                                    try: total_amt = float(stats["total_amount"])
                                    except Exception: pass
                                elif "total_flagged_amount" in stats and stats["total_flagged_amount"]:
                                    try: total_amt = float(stats["total_flagged_amount"])
                                    except Exception: pass
                                if "total_cases" in stats and stats["total_cases"]:
                                    try: case_count = int(stats["total_cases"])
                                    except Exception: pass

                            generated_files = []

                            if fmt_clean == "csv":
                                # ── HIGH-SPEED STREAMED CSV EXPORT ──
                                # Direct SQLite cursor fetch in 50k chunks: <25MB RAM, writes 2M rows in ~28s!
                                candidate_dbs = self._get_candidate_dbs()

                                conn = None
                                db_path = None
                                for cp in candidate_dbs:
                                    if cp and os.path.exists(cp):
                                        try:
                                            test_conn = sqlite3.connect(f"file:{os.path.abspath(cp)}?mode=ro", uri=True)
                                            if test_conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name LIKE 'flag_%'").fetchone():
                                                conn = test_conn
                                                db_path = cp
                                                break
                                            test_conn.close()
                                        except Exception:
                                            pass

                                if db_path:
                                    self._ensure_physical_detail_table(flag_num, db_path)

                                # 1. Summary CSV
                                sum_filename = f"{full_name}_Summary.csv"
                                sum_path = os.path.join(temp_dir, sum_filename)
                                sum_tbl = f"flag_{flag_num}_summary"
                                has_sum = False

                                if conn and conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (sum_tbl,)).fetchone():
                                    self._stream_table_to_csv(conn, sum_tbl, sum_path, flag_num=flag_num, cancel_check=lambda: self._export_cancelled.is_set(), mask_sensitive=mask_on)
                                    has_sum = os.path.exists(sum_path) and os.path.getsize(sum_path) > 0
                                elif res and isinstance(res, dict):
                                    s_df = res.get("flagged_df")
                                    if s_df is None and "flagged" in res and isinstance(res["flagged"], (list, tuple)) and len(res["flagged"]) > 0:
                                        try: s_df = pd.DataFrame(res["flagged"])
                                        except Exception: s_df = None
                                    if s_df is not None and not (hasattr(s_df, "empty") and s_df.empty):
                                        s_df = mask_dataframe(self._prune_export_columns(s_df, flag_num), mask_sensitive=mask_on)
                                        s_df.to_csv(sum_path, index=False, encoding='utf-8')
                                        has_sum = True

                                if has_sum:
                                    generated_files.append(sum_filename)

                                # 2. Detail CSV
                                det_filename = f"{full_name}_Detail.csv"
                                det_path = os.path.join(temp_dir, det_filename)
                                det_tbl = f"flag_{flag_num}_detail"
                                has_det = False

                                if conn and conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (det_tbl,)).fetchone():
                                    self._stream_table_to_csv(conn, det_tbl, det_path, flag_num=flag_num, cancel_check=lambda: self._export_cancelled.is_set(), mask_sensitive=mask_on)
                                    has_det = os.path.exists(det_path) and os.path.getsize(det_path) > 0
                                elif res and isinstance(res, dict):
                                    d_df = self._extract_detail_df_from_res(res)
                                    if d_df is None and "detail" in res and isinstance(res["detail"], (list, tuple)) and len(res["detail"]) > 0:
                                        try: d_df = pd.DataFrame(res["detail"])
                                        except Exception: d_df = None
                                    if d_df is not None and not (hasattr(d_df, "empty") and d_df.empty):
                                        d_df = mask_dataframe(self._prune_export_columns(d_df, flag_num), mask_sensitive=mask_on)
                                        d_df.to_csv(det_path, index=False, encoding='utf-8')
                                        has_det = True

                                if has_det and det_filename not in generated_files:
                                    generated_files.append(det_filename)

                                if not has_sum or not has_det:
                                    f_df, d_df_fallback = self._load_flag_dfs(flag_num)
                                    if not has_sum and f_df is not None and not (hasattr(f_df, "empty") and f_df.empty):
                                        f_df = mask_dataframe(self._prune_export_columns(f_df, flag_num), mask_sensitive=mask_on)
                                        f_df.to_csv(sum_path, index=False, encoding='utf-8')
                                        has_sum = True
                                        if sum_filename not in generated_files:
                                            generated_files.append(sum_filename)
                                    if not has_det and d_df_fallback is not None and not (hasattr(d_df_fallback, "empty") and d_df_fallback.empty):
                                        d_df_fallback = mask_dataframe(self._prune_export_columns(d_df_fallback, flag_num), mask_sensitive=mask_on)
                                        d_df_fallback.to_csv(det_path, index=False, encoding='utf-8')
                                        has_det = True
                                        if det_filename not in generated_files:
                                            generated_files.append(det_filename)

                                if conn:
                                    try: conn.close()
                                    except Exception: pass

                                if not generated_files:
                                    with progress_lock:
                                        completed_count += 1
                                        _notify_progress(completed_count, total_checks, display_title)
                                    return None

                                if case_count == 0:
                                    if res and isinstance(res, dict):
                                        if "total_flagged_rows" in res and res["total_flagged_rows"]:
                                            try: case_count = int(res["total_flagged_rows"])
                                            except Exception: pass
                                        elif "total_cases" in res and res["total_cases"]:
                                            try: case_count = int(res["total_cases"])
                                            except Exception: pass
                                    if case_count == 0:
                                        case_count = s_cnt or d_cnt

                                if total_amt == 0.0 and res and isinstance(res, dict):
                                    if "total_flagged_amount" in res and res["total_flagged_amount"]:
                                        try: total_amt = float(res["total_flagged_amount"])
                                        except Exception: pass

                                if total_amt == 0.0 and s_cnt > 0 and db_path and os.path.exists(db_path):
                                    try:
                                        conn_q = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
                                        tbl_to_sum = sum_tbl if s_cnt > 0 else det_tbl
                                        cur_q = conn_q.cursor()
                                        cur_q.execute(f'PRAGMA table_info("{tbl_to_sum}")')
                                        amt_col = next((c[1] for c in cur_q.fetchall() if any(kw in c[1].lower().replace("_", "").replace(" ", "") for kw in ["amountpaid", "netamount", "totalamount", "amount", "amt"])), None)
                                        if amt_col:
                                            row = cur_q.execute(f'SELECT SUM("{amt_col}") FROM "{tbl_to_sum}"').fetchone()
                                            if row and row[0] is not None:
                                                total_amt = float(row[0])
                                        conn_q.close()
                                    except Exception:
                                        pass

                                item_filename = ", ".join(generated_files)

                            else:
                                # ── EXCEL EXPORT (Dossier Mode or Full Mode) ──
                                effective_cap = None if fmt_clean == "excel_full" else (detail_cap or 25000)
                                flagged_df, detail_df = self._load_flag_dfs(flag_num, detail_limit=effective_cap)

                                has_flagged = flagged_df is not None and not (hasattr(flagged_df, "empty") and flagged_df.empty)
                                has_detail = detail_df is not None and not (hasattr(detail_df, "empty") and detail_df.empty)

                                if only_with_flags and not (has_flagged or has_detail):
                                    with progress_lock:
                                        completed_count += 1
                                        _notify_progress(completed_count, total_checks, display_title)
                                    return None

                                if case_count == 0:
                                    if has_flagged:
                                        case_count = len(flagged_df)
                                    elif has_detail:
                                        case_count = d_cnt or len(detail_df)

                                if total_amt == 0.0:
                                    for target_df in [detail_df, flagged_df]:
                                        if target_df is not None and not (hasattr(target_df, "empty") and target_df.empty):
                                            amt_col = next((c for c in target_df.columns if any(kw in c.lower().replace("_", "").replace(" ", "") for kw in ["amountpaid", "netamount", "totalamount", "amount", "amt"])), None)
                                            if amt_col:
                                                try:
                                                    total_amt = float(pd.to_numeric(target_df[amt_col], errors='coerce').fillna(0).sum())
                                                    if total_amt > 0:
                                                        break
                                                except Exception:
                                                    pass

                                if only_with_flags and case_count == 0:
                                    with progress_lock:
                                        completed_count += 1
                                        _notify_progress(completed_count, total_checks, display_title)
                                    return None

                                sheets_dict = {}
                                if has_flagged:
                                    sheets_dict["Summary View"] = self._prune_export_columns(flagged_df, flag_num)
                                if has_detail:
                                    detail_title = "Detail View"
                                    if effective_cap and d_cnt > effective_cap:
                                        detail_title = f"Detail View (Top {effective_cap:,})"
                                    sheets_dict[detail_title] = self._prune_export_columns(detail_df, flag_num)
                                sheets_dict = self._attach_flag1_memo_sheets(sheets_dict, flag_num, flagged_df, detail_df, mask_sensitive=mask_on)

                                if not sheets_dict:
                                    with progress_lock:
                                        completed_count += 1
                                        _notify_progress(completed_count, total_checks, display_title)
                                    return None

                                excel_filename = f"{full_name}.xlsx"
                                excel_path = os.path.join(temp_dir, excel_filename)

                                if self._export_cancelled.is_set():
                                    return None

                                if str(flag_num).strip() == "1" and hasattr(export_helper, "write_flag1_reference_workbook") and "Clean_Account_Summary" in sheets_dict:
                                    det_key = next((k for k in sheets_dict if str(k).startswith("Detail View")), None)
                                    export_helper.write_flag1_reference_workbook(
                                        excel_path,
                                        sheets_dict.get("Clean_Records"),
                                        sheets_dict.get("Clean_Account_Summary"),
                                        sheets_dict.get("Removed_Records_Audit"),
                                        sheets_dict.get("Cleaning_Summary"),
                                        summary_view_df=sheets_dict.get("Summary View"),
                                        detail_view_df=sheets_dict.get(det_key) if det_key else None,
                                        mask_sensitive=mask_on,
                                    )
                                else:
                                    export_helper.stream_to_excel(excel_path, sheets_dict, group_by_cols=group_cols, cancel_check=lambda: self._export_cancelled.is_set(), mask_sensitive=mask_on)
                                del sheets_dict
                                del flagged_df
                                del detail_df

                                generated_files.append(excel_filename)
                                item_filename = excel_filename

                            # Memory hygiene after each check
                            import gc
                            gc.collect()

                            item = {
                                "flag_id": str(flag_num),
                                "title": display_title,
                                "risk": self._get_flag_risk_level(flag_num),
                                "cases": case_count,
                                "amount": total_amt,
                                "filename": item_filename,
                                "files": generated_files
                            }

                            with progress_lock:
                                completed_count += 1
                                _notify_progress(completed_count, total_checks, display_title)

                            return item
                        except Exception as flag_ex:
                            print(f"[ExportService] Error exporting flag {flag_num}: {flag_ex}")
                            traceback.print_exc()
                            with progress_lock:
                                completed_count += 1
                                _notify_progress(completed_count, total_checks, f"Flag {flag_num}")
                            return None

                    # Gentle sequential processing: flat memory profile (<100MB), zero CPU thrashing on i3
                    for f in check_list:
                        if self._export_cancelled.is_set():
                            break
                        rec = _export_single_flag(f)
                        if rec:
                            manifest_records.append(rec)
                            total_cases_all += rec["cases"]
                            total_amount_all += rec["amount"]

                    if self._export_cancelled.is_set():
                        print("[ExportService] Export cancelled by user.")
                        shutil.rmtree(temp_dir, ignore_errors=True)
                        self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                        return

                    # Ensure manifest records are sorted in original check_list order
                    order_map = {str(f): idx for idx, f in enumerate(check_list)}
                    manifest_records.sort(key=lambda r: order_map.get(str(r["flag_id"]), 999))
                    for idx, r in enumerate(manifest_records):
                        r["sr"] = idx + 1

                    try:
                        from infrastructure.db_manager import trim_process_memory
                        trim_process_memory()
                    except Exception:
                        pass

                    # Generate Executive Summary (Excel + CSV for universal viewing)
                    summary_excel_name = "00_Audit_Executive_Summary.xlsx"
                    summary_excel_path = os.path.join(temp_dir, summary_excel_name)
                    self._write_executive_summary_excel(summary_excel_path, manifest_records, treasury)

                    summary_csv_name = "00_Audit_Executive_Summary.csv"
                    summary_csv_path = os.path.join(temp_dir, summary_csv_name)
                    self._write_executive_summary_csv(summary_csv_path, manifest_records, treasury)

                    # Packaging ZIP:
                    # CSV text files compress by 85% with ZIP_DEFLATED in ~9s.
                    # Excel files (.xlsx) are already zip archives, so ZIP_STORED is instant with 0% CPU waste.
                    zip_compression = zipfile.ZIP_DEFLATED if fmt_clean == "csv" else zipfile.ZIP_STORED
                    temp_zip_file = os.path.join(temp_dir, "completed_archive.zip")

                    with zipfile.ZipFile(temp_zip_file, 'w', compression=zip_compression) as zf:
                        if os.path.exists(summary_excel_path):
                            zf.write(summary_excel_path, arcname=summary_excel_name)
                        if fmt_clean == "csv" and os.path.exists(summary_csv_path):
                            zf.write(summary_csv_path, arcname=summary_csv_name)

                        for r in manifest_records:
                            for fname in r.get("files", []):
                                fpath = os.path.join(temp_dir, fname)
                                if os.path.exists(fpath):
                                    zf.write(fpath, arcname=fname)

                    if os.path.exists(target_filepath):
                        try:
                            os.remove(target_filepath)
                        except Exception:
                            pass
                    try:
                        shutil.move(temp_zip_file, target_filepath)
                    except Exception:
                        shutil.copy2(temp_zip_file, target_filepath)
                        try: os.remove(temp_zip_file)
                        except Exception: pass

                    # Notify frontend
                    self._eval_js(
                        f"if(typeof onExportAllComplete==='function')onExportAllComplete("
                        f"{{path:{json.dumps(target_filepath)}, files_count:{len(manifest_records)}, "
                        f"total_cases:{total_cases_all}, total_amount:{total_amount_all}, "
                        f"format:{json.dumps(fmt_clean)}}})"
                    )

                    # Reveal in Explorer
                    try:
                        import subprocess
                        subprocess.Popen(['explorer.exe', '/select,', os.path.normpath(target_filepath)])
                    except Exception:
                        pass

                except Exception as ex:
                    traceback.print_exc()
                    self._eval_js(
                        f"if(typeof onExportAllError==='function')onExportAllError({json.dumps(str(ex))})"
                    )
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    try:
                        from infrastructure.db_manager import trim_process_memory
                        trim_process_memory()
                    except Exception:
                        pass

            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            self._last_export_thread = t
            result = {"started": True, "target": target_filepath}
            if return_thread:
                result["_thread"] = t
            return result
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def export_entity_details(self, entity_type, entity_key, party_name=None, target_filepath=None, mask_sensitive=None):
        """
        Exports a complete 360-degree audit dossier for a searched entity into a styled Excel workbook.
        Includes:
        - Sheet 1: Dossier Summary (metrics, DDO breakdown, monthly breakdown, triggered red flags summary)
        - Sheet 2: All Transactions (complete records from ddo_payments with full columns and sum total)
        - Sheet 3: Audit Red Flags (all flagged detail rows where this entity was triggered)
        """
        try:
            from services.privacy_masker import mask_account_value, mask_dataframe, resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            raw_clean_key = "".join(c for c in str(entity_key) if c.isalnum() or c in ("_", "-"))
            clean_key = mask_account_value(raw_clean_key) if (mask_on and str(entity_type).lower() == "account") else raw_clean_key
            clean_party = ("_" + "".join(c for c in str(party_name) if c.isalnum() or c == "_")) if party_name else ""
            default_filename = f"OmniSearch_{entity_type.capitalize()}_{clean_key}{clean_party}_{timestamp_str}.xlsx"

            if not target_filepath:
                target_filepath = self.api.save_file_dialog(default_filename)
                if not target_filepath:
                    return {"cancelled": True}

            if not target_filepath.lower().endswith(".xlsx"):
                target_filepath += ".xlsx"

            def _worker():
                try:
                    export_helper = _import_export_helper()

                    db_path = self._get_active_db_path()
                    if not db_path or not os.path.exists(db_path):
                        try:
                            import merge_logic
                            candidate_db = getattr(merge_logic, "DB_NAME", None)
                            if candidate_db and os.path.exists(candidate_db):
                                db_path = candidate_db
                        except Exception:
                            pass
                    if not db_path or not os.path.exists(db_path):
                        p_dir = ANALYSER_DIR if (ANALYSER_DIR and os.path.exists(ANALYSER_DIR)) else os.path.join(BASE_DIR, "POL Analyser")
                        db_path = os.path.join(p_dir, "payments.db")
                    if not os.path.exists(db_path):
                        db_path = os.path.abspath("POL Analyser/payments.db")

                    self._eval_js(
                        f"if(typeof showExportSpinner==='function')showExportSpinner({json.dumps(f'Extracting transactions for {clean_key}…')});"
                    )

                    if not os.path.exists(db_path):
                        print(f"[ExportService] Error: db_path does not exist: {db_path}")
                        self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                        return

                    # 1. Fetch all matching transactions from ddo_payments
                    conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
                
                    # Determine query based on entity_type
                    e_type = str(entity_type).lower()
                    q_key = str(entity_key).strip()
                    
                    if e_type == "account":
                        sql = "SELECT * FROM ddo_payments WHERE trim(CAST(Account_Number AS TEXT)) = ? OR trim(CAST(Account_Number AS TEXT)) = ?"
                        params = [q_key, q_key.lstrip("0") if q_key.lstrip("0") else q_key]
                    elif e_type == "name":
                        q_words = [w.strip() for w in q_key.split() if w.strip()]
                        if len(q_words) > 1:
                            pat = "%" + "%".join(q_words) + "%"
                            sql = "SELECT * FROM ddo_payments WHERE lower(trim(CAST(Party_Name AS TEXT))) = lower(?) OR trim(CAST(Party_Name AS TEXT)) LIKE ? || '%' OR trim(CAST(Party_Name AS TEXT)) LIKE ?"
                            params = [q_key, q_key, pat]
                        else:
                            sql = "SELECT * FROM ddo_payments WHERE lower(trim(CAST(Party_Name AS TEXT))) = lower(?) OR trim(CAST(Party_Name AS TEXT)) LIKE ? || '%'"
                            params = [q_key, q_key]
                    elif e_type == "voucher":
                        sql = "SELECT * FROM ddo_payments WHERE trim(CAST(Voucher_Number AS TEXT)) LIKE ? || '%'"
                        params = [q_key]
                    elif e_type == "utr":
                        sql = "SELECT * FROM ddo_payments WHERE trim(CAST(UTR_Number AS TEXT)) = ?"
                        params = [q_key]
                    elif e_type == "ddo":
                        sql = "SELECT * FROM ddo_payments WHERE trim(CAST(VLC_DDO_CD AS TEXT)) = ? OR trim(CAST(Source_File AS TEXT)) LIKE '%' || ? || '%'"
                        params = [q_key, q_key]
                    else:
                        sql = "SELECT * FROM ddo_payments WHERE trim(CAST(Account_Number AS TEXT)) = ? OR trim(CAST(Party_Name AS TEXT)) LIKE ? || '%'"
                        params = [q_key, q_key]

                    tx_df = pd.read_sql_query(sql, conn, params=params)

                    # 2. Fetch triggered audit flags details
                    flag_rows = []
                    all_flag_tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name LIKE 'flag_%_detail'").fetchall()]
                    
                    for tbl in all_flag_tables:
                        try:
                            f_id = tbl.replace("flag_", "").replace("_detail", "")
                            cols = [c[1] for c in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                            acc_c = next((c for c in cols if "account" in c.lower() or "acc" in c.lower()), None)
                            name_c = next((c for c in cols if "name" in c.lower() or "party" in c.lower()), None)
                            vch_c = next((c for c in cols if "voucher" in c.lower() or "vch" in c.lower()), None)

                            f_sql = None
                            f_params = None
                            if e_type == "account" and acc_c:
                                f_sql = f'SELECT * FROM "{tbl}" WHERE trim(CAST("{acc_c}" AS TEXT)) = ?'
                                f_params = [q_key]
                            elif e_type == "name" and name_c:
                                q_words = [w.strip() for w in q_key.split() if w.strip()]
                                if len(q_words) > 1:
                                    pat = "%" + "%".join(q_words) + "%"
                                    f_sql = f'SELECT * FROM "{tbl}" WHERE lower(trim(CAST("{name_c}" AS TEXT))) = lower(?) OR trim(CAST("{name_c}" AS TEXT)) LIKE ?'
                                    f_params = [q_key, pat]
                                else:
                                    f_sql = f'SELECT * FROM "{tbl}" WHERE lower(trim(CAST("{name_c}" AS TEXT))) = lower(?)'
                                    f_params = [q_key]
                            elif e_type == "voucher" and vch_c:
                                f_sql = f'SELECT * FROM "{tbl}" WHERE trim(CAST("{vch_c}" AS TEXT)) LIKE ? || \'%\''
                                f_params = [q_key]
                            elif acc_c:
                                f_sql = f'SELECT * FROM "{tbl}" WHERE trim(CAST("{acc_c}" AS TEXT)) = ?'
                                f_params = [q_key]

                            if f_sql:
                                df_f = pd.read_sql_query(f_sql, conn, params=f_params)
                                if not df_f.empty:
                                    title = self._get_flag_display_title(f_id)
                                    risk = self._get_flag_risk_level(f_id)
                                    df_f.insert(0, "Audit_Risk", risk)
                                    df_f.insert(0, "Audit_Check_Title", title)
                                    df_f.insert(0, "Flag_ID", f_id)
                                    flag_rows.append(df_f)
                        except Exception:
                            pass

                    conn.close()

                    flag_findings_df = pd.concat(flag_rows, ignore_index=True) if flag_rows else pd.DataFrame()

                    if mask_on:
                        tx_df = mask_dataframe(tx_df, mask_sensitive=True)
                        flag_findings_df = mask_dataframe(flag_findings_df, mask_sensitive=True)
                    display_entity_key = mask_account_value(entity_key) if (mask_on and str(entity_type).lower() == "account") else str(entity_key)

                    # 3. Create Excel Workbook using xlsxwriter
                    import xlsxwriter
                    wb = xlsxwriter.Workbook(target_filepath)
                    
                    # Styles
                    header_fmt = wb.add_format({'bold': True, 'bg_color': '#1F4E79', 'font_color': '#FFFFFF', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter'})
                    title_fmt = wb.add_format({'bold': True, 'font_size': 14, 'font_color': '#1F4E79'})
                    section_fmt = wb.add_format({'bold': True, 'font_size': 11, 'bg_color': '#D9E1F2', 'border': 1, 'border_color': '#B4C6E7'})
                    lbl_fmt = wb.add_format({'bold': True, 'bg_color': '#F2F2F2', 'border': 1, 'border_color': '#D9D9D9'})
                    val_fmt = wb.add_format({'border': 1, 'border_color': '#D9D9D9'})
                    val_amt_fmt = wb.add_format({'bold': True, 'border': 1, 'border_color': '#D9D9D9', 'num_format': '₹#,##0.00'})
                    data_def = wb.add_format({'border': 1, 'border_color': '#E0E0E0', 'valign': 'vcenter'})
                    data_zebra = wb.add_format({'border': 1, 'border_color': '#E0E0E0', 'bg_color': '#F8FAFC', 'valign': 'vcenter'})
                    amt_fmt = wb.add_format({'border': 1, 'border_color': '#E0E0E0', 'num_format': '#,##0.00', 'valign': 'vcenter'})
                    amt_zebra = wb.add_format({'border': 1, 'border_color': '#E0E0E0', 'bg_color': '#F8FAFC', 'num_format': '#,##0.00', 'valign': 'vcenter'})
                    total_fmt = wb.add_format({'bold': True, 'bg_color': '#D9E1F2', 'border': 1, 'border_color': '#B4C6E7', 'num_format': '#,##0.00'})

                    # SHEET 1: Dossier Summary
                    ws_sum = wb.add_worksheet("Dossier Summary")
                    ws_sum.write(0, 0, f"TI Studio Pro — 360° Forensic Dossier: {clean_key}", title_fmt)
                    ws_sum.write(1, 0, f"Generated: {datetime.datetime.now().strftime('%d-%b-%Y %H:%M:%S')}")

                    tot_tx = len(tx_df)
                    amt_col_name = next((c for c in tx_df.columns if "amount" in c.lower()), "Amount_Paid") if not tx_df.empty else "Amount_Paid"
                    tot_amt = float(pd.to_numeric(tx_df[amt_col_name], errors='coerce').fillna(0).sum()) if not tx_df.empty else 0.0
                    ddo_col_name = next((c for c in tx_df.columns if "ddo" in c.lower() or "source" in c.lower()), "VLC_DDO_CD") if not tx_df.empty else "VLC_DDO_CD"
                    unique_ddos = [str(x) for x in tx_df[ddo_col_name].dropna().unique() if str(x).strip() and str(x).lower() not in ("nan", "none")] if not tx_df.empty else []
                    beneficiary = str(party_name or (tx_df["Party_Name"].mode().iloc[0] if not tx_df.empty and "Party_Name" in tx_df.columns and not tx_df["Party_Name"].empty else "N/A"))

                    ws_sum.merge_range(3, 0, 3, 3, "ENTITY IDENTIFICATION & PROFILE", section_fmt)
                    profile_rows = [
                        ("Search Entity Type", str(entity_type).capitalize()),
                        ("Identifier / Key", display_entity_key),
                        ("Beneficiary / Party Name", beneficiary),
                        ("Total Transactions", tot_tx),
                        ("Total Amount Disbursed", tot_amt),
                        ("Associated DDO Count", len(unique_ddos)),
                        ("Associated DDO Codes", ", ".join(unique_ddos) if unique_ddos else "None"),
                        ("Triggered Red Flags Count", len(flag_rows))
                    ]
                    for r_i, (k, v) in enumerate(profile_rows, start=4):
                        ws_sum.write(r_i, 0, k, lbl_fmt)
                        if k == "Total Amount Disbursed":
                            ws_sum.write(r_i, 1, v, val_amt_fmt)
                        else:
                            ws_sum.write(r_i, 1, str(v), val_fmt)

                    curr_row = len(profile_rows) + 6
                    ws_sum.merge_range(curr_row, 0, curr_row, 3, "DDO-WISE DISBURSEMENT BREAKDOWN", section_fmt)
                    curr_row += 1
                    ws_sum.write_row(curr_row, 0, ["DDO Code", "Transactions", "Amount Paid (₹)", "% Share"], header_fmt)
                    curr_row += 1
                    if not tx_df.empty and ddo_col_name in tx_df.columns:
                        ddo_grp = tx_df.groupby(ddo_col_name)[amt_col_name].agg(['count', 'sum']).reset_index()
                        for _, d_row in ddo_grp.iterrows():
                            d_code = str(d_row[ddo_col_name]).replace(".0", "")
                            d_cnt = int(d_row['count'])
                            d_sum = float(d_row['sum'])
                            d_share = (d_sum / tot_amt * 100) if tot_amt > 0 else 0.0
                            ws_sum.write(curr_row, 0, d_code, data_def)
                            ws_sum.write(curr_row, 1, d_cnt, data_def)
                            ws_sum.write(curr_row, 2, d_sum, amt_fmt)
                            ws_sum.write(curr_row, 3, f"{d_share:.1f}%", data_def)
                            curr_row += 1

                    curr_row += 2
                    ws_sum.merge_range(curr_row, 0, curr_row, 3, "TRIGGERED AUDIT RED FLAGS SUMMARY", section_fmt)
                    curr_row += 1
                    ws_sum.write_row(curr_row, 0, ["Flag ID", "Audit Check Title", "Risk Level", "Flagged Records"], header_fmt)
                    curr_row += 1
                    if flag_rows:
                        for f_df in flag_rows:
                            f_id = f_df["Flag_ID"].iloc[0]
                            f_title = f_df["Audit_Check_Title"].iloc[0]
                            f_risk = f_df["Audit_Risk"].iloc[0]
                            f_cnt = len(f_df)
                            ws_sum.write(curr_row, 0, f"Flag {f_id}", data_def)
                            ws_sum.write(curr_row, 1, f_title, data_def)
                            ws_sum.write(curr_row, 2, f_risk, data_def)
                            ws_sum.write(curr_row, 3, f_cnt, data_def)
                            curr_row += 1
                    else:
                        ws_sum.write(curr_row, 0, "None", data_def)
                        ws_sum.write(curr_row, 1, "No audit flags triggered for this entity", data_def)
                        ws_sum.write(curr_row, 2, "CLEAN", data_def)
                        ws_sum.write(curr_row, 3, 0, data_def)

                    ws_sum.set_column(0, 0, 24)
                    ws_sum.set_column(1, 1, 38)
                    ws_sum.set_column(2, 2, 22)
                    ws_sum.set_column(3, 3, 18)

                    # SHEET 2: All Transactions
                    ws_tx = wb.add_worksheet("All Transactions")
                    if not tx_df.empty:
                        cols = list(tx_df.columns)
                        ws_tx.write_row(0, 0, cols, header_fmt)
                        ws_tx.set_row(0, 24)

                        amt_c_idx = next((i for i, c in enumerate(cols) if "amount" in c.lower()), -1)
                        
                        for r_i, row in tx_df.iterrows():
                            row_style = data_zebra if r_i % 2 == 1 else data_def
                            amt_style = amt_zebra if r_i % 2 == 1 else amt_fmt
                            excel_r = r_i + 1
                            for c_i, c_name in enumerate(cols):
                                val = row[c_name]
                                if pd.isna(val) or val == "":
                                    ws_tx.write_blank(excel_r, c_i, "", row_style)
                                elif c_i == amt_c_idx:
                                    try: ws_tx.write_number(excel_r, c_i, float(val), amt_style)
                                    except Exception: ws_tx.write(excel_r, c_i, str(val), row_style)
                                else:
                                    s_val = str(val).strip()
                                    if s_val.endswith(".0"): s_val = s_val[:-2]
                                    ws_tx.write_string(excel_r, c_i, s_val, row_style)

                        # Total row
                        tot_r = len(tx_df) + 1
                        ws_tx.write(tot_r, 0, "TOTAL", total_fmt)
                        for c_i in range(1, len(cols)):
                            if c_i == amt_c_idx:
                                col_letter = xlsxwriter.utility.xl_col_to_name(amt_c_idx)
                                ws_tx.write_formula(tot_r, c_i, f"=SUM({col_letter}2:{col_letter}{tot_r})", total_fmt, tot_amt)
                            else:
                                ws_tx.write_blank(tot_r, c_i, "", total_fmt)

                        for c_i, c_name in enumerate(cols):
                            w = max(len(str(c_name)) + 4, 14)
                            ws_tx.set_column(c_i, c_i, min(w, 40))

                    # SHEET 3: Audit Red Flags
                    if not flag_findings_df.empty:
                        ws_flags = wb.add_worksheet("Audit Red Flags")
                        f_cols = list(flag_findings_df.columns)
                        ws_flags.write_row(0, 0, f_cols, header_fmt)
                        ws_flags.set_row(0, 24)
                        for r_i, row in flag_findings_df.iterrows():
                            row_style = data_zebra if r_i % 2 == 1 else data_def
                            excel_r = r_i + 1
                            for c_i, c_name in enumerate(f_cols):
                                val = row[c_name]
                                if pd.isna(val) or val == "":
                                    ws_flags.write_blank(excel_r, c_i, "", row_style)
                                else:
                                    s_val = str(val).strip()
                                    if s_val.endswith(".0"): s_val = s_val[:-2]
                                    ws_flags.write(excel_r, c_i, s_val, row_style)
                        for c_i, c_name in enumerate(f_cols):
                            ws_flags.set_column(c_i, c_i, min(max(len(str(c_name)) + 4, 14), 40))

                    wb.close()

                    del tx_df
                    del flag_findings_df
                    import gc
                    gc.collect()

                    self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                    self._eval_js(
                        f"if(typeof showExportDoneDialog==='function')showExportDoneDialog("
                        f"{json.dumps(os.path.basename(target_filepath))}, {json.dumps(target_filepath)}, 'Omni-Search Dossier');"
                    )

                    try:
                        import subprocess
                        subprocess.Popen(['explorer.exe', '/select,', os.path.normpath(target_filepath)])
                    except Exception:
                        pass
                except Exception as ex:
                    print(f"[ExportService] Error exporting entity details: {ex}")
                    traceback.print_exc()
                    self._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
                    self._eval_js(
                        f"if(typeof showToast==='function')showToast({json.dumps(f'Export failed: {ex}')}, 'error');"
                    )

            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            return {"started": True, "target": target_filepath}
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}


# ── Voucher Directory Discovery & Resolver Helpers ──────────────────────────

def collect_voucher_search_dirs(api, settings=None, row_data=None, treasury_hint=None):
    """
    Collects all potential directories where downloaded vouchers may reside,
    strictly scoped to the target treasury to prevent cross-district leakage:
    1. Active treasury workspace directory & workspace downloads directories
    2. TI STUDIO DATA directories across common drives (D:, C:, E:) matching aliases
    3. Scoped Desktop directories across all user profiles matching treasury aliases
    4. Downloads IFMIS_Downloads directory & subfolders
    5. VouD output_dir matching treasury aliases
    6. downloader_folder / storage_root directories matching treasury aliases
    """
    from services.treasury_helper import TreasuryResolver
    
    row_code = ""
    row_aliases = set()
    if row_data:
        row_code, row_aliases = TreasuryResolver.extract_treasury_from_row(row_data)

    active_tr = ""
    if treasury_hint:
        active_tr = treasury_hint
    elif hasattr(api, "workspace") and hasattr(api.workspace, "current_treasury"):
        active_tr = getattr(api.workspace, "current_treasury", "")
    if not active_tr and settings:
        active_tr = settings.get("current_treasury", "")
    if not active_tr and hasattr(api, "_current_treasury"):
        active_tr = getattr(api, "_current_treasury", "")

    active_code = TreasuryResolver.normalize_code(active_tr) if active_tr else ""
    active_aliases = TreasuryResolver.get_aliases(active_code) if active_code else set()

    canonical_code = {c for c in [active_code, row_code] if c}
    aliases = active_aliases | row_aliases

    search_dirs = []
    seen = set()

    def add_candidate_dir(d):
        if d and os.path.exists(d) and d not in seen:
            if not canonical_code or any(TreasuryResolver.is_directory_for_treasury(d, c) for c in canonical_code):
                search_dirs.append(d)
                seen.add(d)

    # 1. Primary: Active Workspace Treasury Directory (e.g. USER_DATA/workspaces/user/data/CHA)
    if hasattr(api, "workspace") and hasattr(api.workspace, "_get_treasury_dir"):
        try:
            try:
                tr_dir = api.workspace._get_treasury_dir(create=False)
            except TypeError:
                tr_dir = api.workspace._get_treasury_dir()
            if tr_dir and os.path.exists(tr_dir) and tr_dir not in seen:
                search_dirs.append(tr_dir)
                seen.add(tr_dir)
        except Exception:
            pass

        # Also add row treasury workspace dir if different from active workspace
        if row_code and row_code != active_code:
            try:
                row_tname = TreasuryResolver.get_canonical_name(row_code)
                if row_tname:
                    try:
                        r_dir = api.workspace._get_treasury_dir(treasury_name=row_tname, create=False)
                    except TypeError:
                        r_dir = api.workspace._get_treasury_dir(treasury_name=row_tname)
                    add_candidate_dir(r_dir)
            except Exception:
                pass

    # 2. User Workspace Directories (downloads, data, uploads)
    from services.common import BASE_DIR
    uname = getattr(api, "_username", None) or (settings.get("username", "") if settings else "")
    clean_username = "".join(c for c in str(uname or "default") if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "default"
    workspaces_base = os.path.join(BASE_DIR, "USER_DATA", "workspaces")
    
    # Check current user's workspace
    user_ws = os.path.join(workspaces_base, clean_username)
    for sub in ["downloads", "data", "uploads"]:
        sub_d = os.path.join(user_ws, sub)
        if os.path.exists(sub_d):
            add_candidate_dir(sub_d)
            for a in aliases:
                add_candidate_dir(os.path.join(sub_d, a))

    # Also scan other workspaces under USER_DATA/workspaces for matching treasury folders
    if os.path.exists(workspaces_base):
        try:
            for other_user in os.listdir(workspaces_base):
                other_ws = os.path.join(workspaces_base, other_user)
                if os.path.isdir(other_ws):
                    for sub in ["downloads", "data"]:
                        sub_d = os.path.join(other_ws, sub)
                        if os.path.exists(sub_d):
                            for a in aliases:
                                add_candidate_dir(os.path.join(sub_d, a))
        except Exception:
            pass

    # 3. TI STUDIO DATA directories across common drives (D:, C:, E:)
    for drive in ["D:\\", "C:\\", "E:\\"]:
        ti_data_root = os.path.join(drive, "TI STUDIO DATA")
        if os.path.exists(ti_data_root):
            for a in aliases:
                add_candidate_dir(os.path.join(ti_data_root, a))
            try:
                for sub_u in os.listdir(ti_data_root):
                    sub_u_full = os.path.join(ti_data_root, sub_u)
                    if os.path.isdir(sub_u_full):
                        for a in aliases:
                            add_candidate_dir(os.path.join(sub_u_full, a))
            except Exception:
                pass

    # 4. Standard System Downloads Directory (IFMIS_Downloads / VOUCHERS)
    try:
        user_dl = os.path.join(os.path.expanduser("~"), "Downloads")
        for sub_dl in [
            os.path.join(user_dl, "IFMIS_Downloads", "VOUCHERS"),
            os.path.join(user_dl, "IFMIS_Downloads"),
            os.path.join(user_dl, "VOUCHERS"),
            os.path.join(user_dl, "Vouchers"),
        ]:
            if os.path.exists(sub_dl):
                add_candidate_dir(sub_dl)
                for a in aliases:
                    add_candidate_dir(os.path.join(sub_dl, a))

        # Check all C:\Users\*\Downloads\IFMIS_Downloads
        c_users = "C:\\Users"
        if os.path.exists(c_users):
            for u in os.listdir(c_users):
                u_ifmis = os.path.join(c_users, u, "Downloads", "IFMIS_Downloads")
                if os.path.exists(u_ifmis):
                    add_candidate_dir(u_ifmis)
                    u_vch = os.path.join(u_ifmis, "VOUCHERS")
                    if os.path.exists(u_vch):
                        add_candidate_dir(u_vch)
                        for a in aliases:
                            add_candidate_dir(os.path.join(u_vch, a))
    except Exception:
        pass

    # 5. Scoped Desktop directories across all users matching aliases
    try:
        for d in get_all_desktop_dirs():
            ti_dir = os.path.join(d, "TI Studio")
            if os.path.exists(ti_dir):
                for a in aliases:
                    add_candidate_dir(os.path.join(ti_dir, a))
                try:
                    for u in os.listdir(ti_dir):
                        u_full = os.path.join(ti_dir, u)
                        if os.path.isdir(u_full):
                            for a in aliases:
                                add_candidate_dir(os.path.join(u_full, a))
                except Exception:
                    pass
            ti_data_d = os.path.join(d, "TI Studio Data")
            if os.path.exists(ti_data_d):
                for a in aliases:
                    add_candidate_dir(os.path.join(ti_data_d, a))
    except Exception:
        pass

    # 6. VouD config files ONLY if matching current treasury
    base_dir = getattr(api, "_base_dir", "") or os.getcwd()
    voud_runtime_dir = resolve_user_data_dir("voud", settings=settings, legacy_base=EXE_DIR, create=False)
    for cfg_file in [
        os.path.join(voud_runtime_dir, "config.json"),
        os.path.join(base_dir, "web", "voud", "config.json"),
        os.path.join(base_dir, "POL Analyser", "VouD", "config.json"),
    ]:
        if os.path.exists(cfg_file):
            try:
                with open(cfg_file, "r", encoding="utf-8") as f:
                    cfg_data = json.load(f)
                    out_d = cfg_data.get("output_dir")
                    if out_d and os.path.exists(out_d):
                        if TreasuryResolver.is_directory_for_treasury(out_d, canonical_code):
                            add_candidate_dir(out_d)
            except Exception:
                pass

    # 7. Fallback: downloader_folder / storage_root scoped to THIS treasury
    if settings:
        for cfg_key in ["downloader_folder", "storage_root", "export_folder"]:
            cfg_dir = settings.get(cfg_key)
            if cfg_dir and os.path.exists(cfg_dir):
                for a in aliases:
                    add_candidate_dir(os.path.join(cfg_dir, a))
                try:
                    for u in os.listdir(cfg_dir):
                        u_full = os.path.join(cfg_dir, u)
                        if os.path.isdir(u_full):
                            for a in aliases:
                                add_candidate_dir(os.path.join(u_full, a))
                except Exception:
                    pass

    return search_dirs


def compute_financial_year(month, year):
    """
    month: 1-12 or '01'-'12'
    year: 4 digits e.g. 2024
    Returns MMYYYY-YY, e.g. 082024-25, 022022-23
    """
    try:
        m = int(month)
        y = int(year)
    except Exception:
        return ""
    if m <= 3:
        fy_start = y - 1
        fy_end = str(y)[-2:]
    else:
        fy_start = y
        fy_end = str(y + 1)[-2:]
    return f"{str(m).zfill(2)}{fy_start}-{fy_end}"


def parse_voucher_folder_name(item_name, full_path=""):
    """
    Parses a voucher folder name into its metadata components:
    Canonical form: {sr}_{try}_{mh}_{mfy}_{vch} (e.g. 2846605_070_2015_062022-23_0011)
    7-part VouD form: {sr}_{try}_{mh}_{m}_{y}_{vch}_{amt} (e.g. 10_BUR_2403_03_2026_10_30982)
    6-part VouD form: {sr}_{try}_{mh}_{mfy}_{vch}_{amt} (e.g. 10288_060_8443_012025-26_0013_50000)
    Short form: {sr}_{vch} (e.g. 2953783_0579)
    """
    parts = item_name.split("_")
    is_canonical = False
    sr_no = None
    treasury = None
    major_head = None
    month_fy = None
    vchno = parts[-1] if parts else ""
    amount = None

    if len(parts) >= 7 and parts[0].isdigit():
        # e.g. 10_BUR_2403_03_2026_10_30982 or 2_054_2505_03_2026_9054_163300
        sr_no = parts[0]
        treasury = parts[1]
        major_head = parts[2]
        month_fy = compute_financial_year(parts[3], parts[4])
        vchno = parts[5]
        amount = parts[6]
        is_canonical = True
    elif len(parts) == 6 and parts[0].isdigit():
        # e.g. 10288_060_8443_012025-26_0013_50000
        sr_no = parts[0]
        treasury = parts[1]
        major_head = parts[2]
        month_fy = parts[3]
        vchno = parts[4]
        amount = parts[5]
        is_canonical = True
    elif len(parts) == 5 and parts[0].isdigit():
        # e.g. 1055111_270_2055_122025-26_0076
        sr_no = parts[0]
        treasury = parts[1]
        major_head = parts[2]
        month_fy = parts[3]
        vchno = parts[4]
        is_canonical = True
    elif len(parts) == 4 and not parts[0].isdigit():
        # e.g. BUR_2403_032025-26_0010
        treasury = parts[0]
        major_head = parts[1]
        month_fy = parts[2]
        vchno = parts[3]
        is_canonical = True
    elif len(parts) == 2 and parts[0].isdigit():
        # e.g. 3088030_1089
        sr_no = parts[0]
        vchno = parts[1]
    elif len(parts) > 2 and parts[0].isdigit():
        sr_no = parts[0]
        vchno = parts[-1]

    vch_unpad = vchno.lstrip("0") or "0" if vchno else ""
    vch_pad4 = vchno.zfill(4) if vchno else ""
    clean_vch = "_".join(parts[1:]) if len(parts) > 1 else item_name

    return {
        "name": item_name,
        "path": full_path,
        "is_canonical": is_canonical,
        "sr_no": sr_no,
        "treasury": treasury,
        "major_head": major_head,
        "month_fy": month_fy,
        "vchno": vchno,
        "vch_unpad": vch_unpad,
        "vch_pad4": vch_pad4,
        "clean_vch": clean_vch,
        "amount": amount
    }


class VoucherFolderResolver:
    """
    Scans and indexes downloaded voucher directories for fast O(1) matching
    by voucher number, serial number, and amount, enforcing strict multi-treasury isolation
    and canonical naming ({sr}_{try}_{mh}_{mfy}_{vch}).
    """
    def __init__(self, search_dirs=None, extra_dirs=None, expected_treasury_code=None):
        self.search_dirs = search_dirs or []
        if extra_dirs:
            for ed in extra_dirs:
                if ed and ed not in self.search_dirs:
                    self.search_dirs.append(ed)
        self.expected_treasury_code = expected_treasury_code
        self.exact_map = {}
        self.suffix_map = {}
        self.entries = []
        self.by_sr_vch = {}
        self.by_vch = {}
        self.canonical_by_sr_vch = {}
        self._build_index()

    def _build_index(self):
        seen_dirs = set()
        for sdir in self.search_dirs:
            if not sdir or not os.path.exists(sdir) or sdir in seen_dirs:
                continue
            seen_dirs.add(sdir)
            try:
                base = os.path.basename(sdir)
                meta_base = parse_voucher_folder_name(base, sdir)
                self._index_entry(base, sdir, meta_base)

                for item in os.listdir(sdir):
                    full_cand = os.path.join(sdir, item)
                    if os.path.isdir(full_cand):
                        meta = parse_voucher_folder_name(item, full_cand)
                        self._index_entry(item, full_cand, meta)
                        # Also index immediate children of non-voucher subdirectories (e.g. VOUCHERS, medical, TEST)
                        if not meta.get("is_canonical") and not meta.get("sr_no"):
                            try:
                                for sub_item in os.listdir(full_cand):
                                    sub_cand = os.path.join(full_cand, sub_item)
                                    if os.path.isdir(sub_cand):
                                        sub_meta = parse_voucher_folder_name(sub_item, sub_cand)
                                        self._index_entry(sub_item, sub_cand, sub_meta)
                            except Exception:
                                pass
            except Exception:
                pass

    def _index_entry(self, item_name, full_cand, meta):
        item_low = item_name.lower()
        if item_low not in self.exact_map or meta["is_canonical"]:
            self.exact_map[item_low] = full_cand

        if "_" in item_low:
            parts = item_low.split("_", 1)
            suf = parts[1]
            if suf not in self.suffix_map or meta["is_canonical"]:
                self.suffix_map[suf] = full_cand

        self.entries.append((item_low, full_cand, meta))

        sr_no = meta.get("sr_no")
        vch_unpad = meta.get("vch_unpad")
        if vch_unpad:
            self.by_vch.setdefault(vch_unpad, []).append((meta, full_cand))
            if sr_no:
                key = (sr_no, vch_unpad)
                self.by_sr_vch.setdefault(key, []).append((meta, full_cand))
                if meta["is_canonical"]:
                    self.canonical_by_sr_vch[key] = (meta, full_cand)

    def resolve(self, row_data, fallback_sr=None):
        from services.treasury_helper import TreasuryResolver
        from services.epay_service import sync_sibling_folders, extract_voucher_token

        if not isinstance(row_data, dict):
            row_data = {}
        columns = list(row_data.keys())
        norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}

        # Treasury code detection
        row_tr, _ = TreasuryResolver.extract_treasury_from_row(row_data)
        canonical_code = row_tr or self.expected_treasury_code

        # Sr No
        sr_col = next((norm_map[cand] for cand in ["srno", "sr_no", "sno", "s_no", "serial", "serialno", "serialnumber", "sr"] if cand in norm_map), None)
        sr_val = ""
        if sr_col:
            sr_val = str(row_data.get(sr_col, "")).strip()
        if not sr_val:
            sr_val = str(row_data.get("_fallback_sr") or row_data.get("_sr_val") or fallback_sr or "").strip()
        if sr_val.endswith(".0"):
            sr_val = sr_val[:-2]

        # Voucher No — prioritize structured full voucher columns (e.g. VOUCHER_NUMBER) ahead of bare VOUCHER_NO
        vch_val = ""
        vch_cols = []
        seen_vch_cols = set()
        for cand in ["vouchernumber", "vchnumber", "vouchernumbers", "vchnumbers", "voucherno", "vchno"]:
            if cand in norm_map and norm_map[cand] not in seen_vch_cols:
                vch_cols.append(norm_map[cand])
                seen_vch_cols.add(norm_map[cand])
        for c in columns:
            if c in seen_vch_cols:
                continue
            c_norm = c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", "")
            if ("voucher" in c.lower() or "vch" in c.lower()) and not any(
                bad in c_norm for bad in ("count", "date", "status", "type", "amount", "amt", "path", "folder", "flag", "mode", "desc", "remark", "head", "month", "year")
            ):
                vch_cols.append(c)
                seen_vch_cols.add(c)
        for vc in vch_cols:
            raw_v = str(row_data.get(vc, "")).strip()
            if raw_v and raw_v.lower() not in ("none", "nan", "nat"):
                vch_val = raw_v
                if "/" in raw_v or "\\" in raw_v or (raw_v.count("_") >= 2):
                    break
        clean_vch = "".join(c for c in vch_val.replace("\\", "_").replace("/", "_") if c.isalnum() or c in (" ", "_", "-")).strip()

        # Voucher number unpadded token
        vch_token = ""
        if clean_vch:
            vch_token = clean_vch.split("_")[-1].lstrip("0") or "0"
        elif vch_val:
            vch_token = "".join(c for c in vch_val if c.isdigit()).lstrip("0") or "0"

        # Account No
        acc_col = next((norm_map[cand] for cand in ["accountnumber", "accountno", "accno", "accnumber", "account_no", "account_number", "account"] if cand in norm_map), None)
        if not acc_col:
            acc_col = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
        acc_val = str(row_data.get(acc_col, "")).strip() if acc_col else ""
        clean_acc = "".join(c for c in acc_val if c.isalnum())

        # Amount
        amt_col = next((norm_map[cand] for cand in ["amountpaid", "amount", "amtpaid", "amt", "totalamount"] if cand in norm_map), None)
        if not amt_col:
            amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
        amt_val = str(row_data.get(amt_col, "")).strip() if amt_col else ""
        clean_amt = amt_val.replace("₹", "").replace(",", "").strip()
        if clean_amt.endswith(".0"):
            clean_amt = clean_amt[:-2]

        # Party Name
        party_col = next((norm_map[cand] for cand in ["partyname", "party_name", "beneficiaryname", "beneficiary_name", "party"] if cand in norm_map), None)
        if not party_col:
            party_col = next((c for c in columns if "party" in c.lower() or "beneficiary" in c.lower() or "name" in c.lower()), None)
        party_name = str(row_data.get(party_col, "")).strip() if party_col else ""

        # Date of Payment
        date_col = next((norm_map[cand] for cand in ["dateofpayment", "date_of_payment", "paymentdate", "payment_date", "date"] if cand in norm_map), None)
        if not date_col:
            date_col = next((c for c in columns if "date" in c.lower()), None)
        date_val = str(row_data.get(date_col, "")).strip() if date_col else ""
        if date_val and date_val.lower() not in ("none", "nan", "nat", "-"):
            m_iso = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', date_val)
            if m_iso:
                date_val = f"{int(m_iso.group(3)):02d}/{int(m_iso.group(2)):02d}/{int(m_iso.group(1)):04d}"
            elif re.match(r'^\d{1,2}-\d{1,2}-\d{4}', date_val):
                p = date_val.split('-')
                date_val = f"{int(p[0]):02d}/{int(p[1]):02d}/{p[2]}"

        # Major Head & Month/Year
        mh_col = next((norm_map[c] for c in ["majorhead", "major_head", "mh", "sec_mhcd"] if c in norm_map), None)
        row_mh = str(row_data.get(mh_col, "")).strip() if mh_col else ""
        month_col = next((norm_map[c] for c in ["month", "vlc_month"] if c in norm_map), None)
        row_m = row_data.get(month_col)
        year_col = next((norm_map[c] for c in ["year", "vlc_year"] if c in norm_map), None)
        row_y = row_data.get(year_col)

        # Expected canonical folder name from row data
        canonical_name_from_row = None
        v_num_full = str(row_data.get("Voucher_Number") or row_data.get("VOUCHER_NUMBER") or "")
        if "/" in v_num_full and len(v_num_full.split("/")) == 4:
            v_parts = v_num_full.split("/")
            canonical_name_from_row = f"{sr_val}_{v_parts[0]}_{v_parts[1]}_{v_parts[2]}_{v_parts[3]}"
        elif sr_val and canonical_code and row_mh and row_m and row_y and vch_token:
            mfy = compute_financial_year(row_m, row_y)
            if mfy:
                canonical_name_from_row = f"{sr_val}_{str(canonical_code).zfill(3)}_{row_mh}_{mfy}_{vch_token.zfill(4)}"

        matched_candidates = []

        # 1. Primary lookup by (sr_val, vch_token)
        if sr_val and vch_token:
            cands = self.by_sr_vch.get((sr_val, vch_token), [])
            for m, p in cands:
                if TreasuryResolver.verify_folder_treasury(p, canonical_code):
                    matched_candidates.append((m, p))

        # 2. Lookup by full clean_vch (exact or suffix match)
        if not matched_candidates and clean_vch:
            vch_low = clean_vch.lower()
            is_structured_vch = ("_" in clean_vch and len(clean_vch.split("_")) >= 3)

            if vch_low in self.exact_map:
                cand = self.exact_map[vch_low]
                if TreasuryResolver.verify_folder_treasury(cand, canonical_code):
                    meta = parse_voucher_folder_name(os.path.basename(cand), cand)
                    if not vch_token or meta["vch_unpad"] == vch_token:
                        if is_structured_vch or not sr_val or not meta["sr_no"] or meta["sr_no"] == sr_val:
                            matched_candidates.append((meta, cand))

            if not matched_candidates and vch_low in self.suffix_map:
                cand = self.suffix_map[vch_low]
                if TreasuryResolver.verify_folder_treasury(cand, canonical_code):
                    meta = parse_voucher_folder_name(os.path.basename(cand), cand)
                    if not vch_token or meta["vch_unpad"] == vch_token:
                        if is_structured_vch or not sr_val or not meta["sr_no"] or meta["sr_no"] == sr_val:
                            matched_candidates.append((meta, cand))

        # 3. Lookup by {sr_val}_{clean_vch}
        if not matched_candidates and sr_val and clean_vch:
            key = f"{sr_val}_{clean_vch}".lower()
            if key in self.exact_map:
                cand = self.exact_map[key]
                if TreasuryResolver.verify_folder_treasury(cand, canonical_code):
                    meta = parse_voucher_folder_name(os.path.basename(cand), cand)
                    if not vch_token or meta["vch_unpad"] == vch_token:
                        matched_candidates.append((meta, cand))

        # 4. Lookup by vch_token with strict validation
        if not matched_candidates and vch_token:
            for m, p in self.by_vch.get(vch_token, []):
                if not TreasuryResolver.verify_folder_treasury(p, canonical_code):
                    continue
                if sr_val and m.get("sr_no") and m["sr_no"] != sr_val:
                    continue
                if row_mh and m.get("major_head") and m["major_head"] != row_mh:
                    continue
                if clean_acc:
                    try:
                        acc_match = any(clean_acc in fn for fn in os.listdir(p))
                        if acc_match:
                            matched_candidates.append((m, p))
                            continue
                    except Exception:
                        pass
                if clean_amt:
                    try:
                        amt_match = any(clean_amt in fn for fn in os.listdir(p))
                        if amt_match:
                            matched_candidates.append((m, p))
                            continue
                    except Exception:
                        pass

        # 5. Lookup by {sr_val}_{clean_amt} ONLY if voucher matches
        if not matched_candidates and sr_val and clean_amt:
            amt_key = f"{sr_val}_{clean_amt}".lower()
            if amt_key in self.exact_map:
                cand = self.exact_map[amt_key]
                if TreasuryResolver.verify_folder_treasury(cand, canonical_code):
                    meta = parse_voucher_folder_name(os.path.basename(cand), cand)
                    if not vch_token or meta["vch_unpad"] == vch_token:
                        matched_candidates.append((meta, cand))

        # 6. Lookup by clean_acc inside files ONLY if candidate voucher matches
        if not matched_candidates and clean_acc:
            for item_low, full_cand, m in self.entries:
                if not TreasuryResolver.verify_folder_treasury(full_cand, canonical_code):
                    continue
                if vch_token and m["vch_unpad"] and m["vch_unpad"] != vch_token:
                    continue
                if sr_val and m.get("sr_no") and m["sr_no"] != sr_val:
                    continue
                try:
                    for f in os.listdir(full_cand):
                        if clean_acc in f and (not clean_amt or clean_amt in f):
                            matched_candidates.append((m, full_cand))
                            break
                    if matched_candidates:
                        break
                except Exception:
                    pass

        # Verify existence and collect files
        if matched_candidates:
            canonical_path = None
            sibling_paths = []
            seen_cand_paths = set()

            for m, p in matched_candidates:
                p_abs = os.path.abspath(p)
                if p_abs in seen_cand_paths:
                    continue
                seen_cand_paths.add(p_abs)
                if m.get("is_canonical") and not canonical_path:
                    canonical_path = p
                else:
                    sibling_paths.append(p)

            # Discover any other sibling folder sharing (sr_val, vch_token)
            if sr_val and vch_token:
                for sib_m, sib_p in self.by_sr_vch.get((sr_val, vch_token), []):
                    sib_abs = os.path.abspath(sib_p)
                    if sib_abs not in seen_cand_paths:
                        seen_cand_paths.add(sib_abs)
                        if sib_m.get("is_canonical") and not canonical_path:
                            canonical_path = sib_p
                        else:
                            sibling_paths.append(sib_p)

            primary_path = canonical_path if canonical_path else (sibling_paths[0] if sibling_paths else matched_candidates[0][1])
            if primary_path in sibling_paths:
                sibling_paths.remove(primary_path)

            if canonical_path:
                canonical_folder_name = os.path.basename(canonical_path)
            elif canonical_name_from_row:
                canonical_folder_name = canonical_name_from_row
            else:
                canonical_folder_name = os.path.basename(primary_path)

            for sib in sibling_paths:
                try:
                    sib_base = os.path.basename(sib)
                    prim_base = os.path.basename(primary_path)
                    v_sib = extract_voucher_token(sib_base)
                    v_prim = extract_voucher_token(prim_base)
                    if v_sib and v_prim and v_sib == v_prim:
                        same_sr = bool(sr_val and sib_base.startswith(f"{sr_val}_") and prim_base.startswith(f"{sr_val}_"))
                        is_struct = bool(len(clean_vch.split("_")) >= 3) if clean_vch else False
                        same_struct = bool(is_struct and clean_vch.lower() in sib_base.lower() and clean_vch.lower() in prim_base.lower())
                        if same_sr or same_struct or (not sr_val and not is_struct):
                            sync_sibling_folders(primary_path, sib)
                except Exception:
                    pass

            if sr_val:
                try:
                    parent_dir = os.path.dirname(primary_path)
                    cur_base = os.path.basename(primary_path)
                    sr_prefix = f"{sr_val}_"
                    for itm in os.listdir(parent_dir):
                        if itm != cur_base and itm.startswith(sr_prefix):
                            sib_path = os.path.join(parent_dir, itm)
                            if os.path.isdir(sib_path):
                                rem = itm[len(sr_prefix):].lower()
                                rem_vch = extract_voucher_token(rem)
                                if not vch_token or rem_vch == vch_token:
                                    sync_sibling_folders(primary_path, sib_path)
                                    sib_abs = os.path.abspath(sib_path)
                                    if sib_abs not in seen_cand_paths:
                                        seen_cand_paths.add(sib_abs)
                                        sibling_paths.append(sib_path)
                except Exception:
                    pass

            all_files_set = set()
            try:
                for f in os.listdir(primary_path):
                    if os.path.isfile(os.path.join(primary_path, f)):
                        all_files_set.add(f)
            except Exception:
                pass
            for sib in sibling_paths:
                try:
                    for f in os.listdir(sib):
                        if os.path.isfile(os.path.join(sib, f)):
                            all_files_set.add(f)
                except Exception:
                    pass

            files = sorted(list(all_files_set))

            return {
                "found": True,
                "path": primary_path,
                "canonical_path": canonical_path or primary_path,
                "sibling_paths": sibling_paths,
                "folder_name": canonical_folder_name,
                "canonical_folder_name": canonical_folder_name,
                "files_count": len(files),
                "files": files,
                "sr_val": sr_val,
                "clean_vch": clean_vch,
                "clean_amt": clean_amt,
                "clean_acc": clean_acc,
                "party_name": party_name,
                "voucher_no": vch_val or clean_vch,
                "date_of_payment": date_val,
                "amount_paid": amt_val
            }

        return {
            "found": False,
            "path": None,
            "canonical_path": None,
            "sibling_paths": [],
            "folder_name": None,
            "canonical_folder_name": None,
            "files_count": 0,
            "files": [],
            "sr_val": sr_val,
            "clean_vch": clean_vch,
            "clean_amt": clean_amt,
            "clean_acc": clean_acc,
            "party_name": party_name,
            "voucher_no": vch_val or clean_vch,
            "date_of_payment": date_val,
            "amount_paid": amt_val
        }
