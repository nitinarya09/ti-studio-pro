# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Audit Service
Handles Flag 1–19 (and VLC flags 21–23) execution, caching, settings, dashboard analytics,
and high-performance cursor-based streaming pagination (get_flag_page).
"""
import os
import re
import sys
import json
import threading
import traceback
import sqlite3
import time
import pandas as pd
import numpy as np
from services.common import clean_nans, clean_df_for_json
from infrastructure.db_manager import DBManager


def find_group_column(columns):
    if columns is None or len(columns) == 0:
        return None
    # 0. Group ID
    c = next((c for c in columns if str(c).lower().replace("_", "") in ("groupid", "group")), None)
    if c:
        return c
    # 1. Account
    c = next((c for c in columns if "account" in str(c).lower() or "acc" in str(c).lower()), None)
    if c:
        return c
    # 1.5 Voucher
    c = next((c for c in columns if "voucher" in str(c).lower() or "vch" in str(c).lower()), None)
    if c:
        return c
    # 2. DDO
    c = next((c for c in columns if "ddo" in str(c).lower()), None)
    if c:
        return c
    # 3. Party
    c = next((c for c in columns if "party" in str(c).lower()), None)
    if c:
        return c
    # 4. Head
    c = next((c for c in columns if "head" in str(c).lower()), None)
    if c:
        return c
    return columns[0] if len(columns) > 0 else None


def _find_clean_acc_col(df):
    if df is None:
        return None
    columns = list(df.columns) if hasattr(df, "columns") else list(df)
    for c in columns:
        cl = str(c).lower().replace(" ", "_").strip()
        if cl in ("account_number", "account_no", "account", "acc_no", "acc_num", "acc"):
            return c
    for c in columns:
        cl = str(c).lower().replace(" ", "_").strip()
        if ("account" in cl or "acc" in cl) and not any(k in cl for k in ["total", "sum", "disbursed", "distinct", "share", "pct", "dev", "count", "cnt", "code"]):
            return c
    return None


try:
    from infrastructure.db_manager import trim_process_memory
except Exception:
    def trim_process_memory():
        """Reclaims unused Python heap objects safely."""
        import gc
        gc.collect()


class AuditService:
    def __init__(self, api):
        self.api = api
        self._db_write_lock = threading.RLock()
        self._running_flags = set()
        self._running_flags_lock = threading.Lock()

    @property
    def _current_results(self):
        if self.api is not None and hasattr(self.api, "_current_results"):
            return self.api._current_results
        if not hasattr(self, "_fallback_results"):
            self._fallback_results = {}
        return self._fallback_results

    @property
    def _push_call(self):
        if self.api is not None and hasattr(self.api, "_push_call"):
            return self.api._push_call
        return lambda *args, **kwargs: None

    def get_hardware_profile(self):
        """Returns detected hardware specifications and adaptive performance profile."""
        try:
            import hardware_config
            return hardware_config.get_hardware_profile()
        except Exception:
            return {
                "cpu_count": 4,
                "total_ram_gb": 8.0,
                "tier": "entry",
                "tier_label": "Balanced Mode (4 Cores • 8GB RAM)",
                "tier_desc": "Optimized for 8GB RAM & 4-Core i3 laptops.",
                "max_batch_workers": 1,
                "duckdb_threads": 2,
                "duckdb_memory_limit": "4GB"
            }

    def get_system_resource_metrics(self):
        """Returns real-time CPU, RAM, and Disk metrics for status monitoring widget."""
        try:
            import hardware_config
            return hardware_config.get_system_resource_metrics()
        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Flag Analysis Dispatch ────────────────────────────────────────────
    def run_flag_analysis(self, flag_num, custom_params=None):
        clean_flag = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
        with self._running_flags_lock:
            if clean_flag in self._running_flags:
                return {"status": "already_running"}
            self._running_flags.add(clean_flag)
        thread = threading.Thread(
            target=self._analysis_worker, args=(clean_flag, custom_params), daemon=True
        )
        thread.start()
        return {"status": "started"}


    def _get_active_db_path(self):
        """
        Resolves the active POL SQLite database path for this user session and treasury.
        Guarantees correct database resolution in multi-user Web Server environments.
        """
        if self.api is not None and hasattr(self.api, "get_active_db_path"):
            try:
                p = self.api.get_active_db_path()
                if p and os.path.exists(p) and os.path.getsize(p) > 0:
                    return p
            except Exception:
                pass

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

    def _analysis_worker(self, flag_num, custom_params=None):
        acquired = self._db_write_lock.acquire(timeout=600.0)
        t0 = time.time()
        try:
            import merge_logic
            DB = self._get_active_db_path() if hasattr(self, '_get_active_db_path') else merge_logic.DB_NAME
            TABLE = merge_logic.TABLE_NAME

            if not os.path.exists(DB) or os.path.getsize(DB) == 0:
                self._push_call("onAnalysisError", {
                    "message": "No database loaded for analysis. Please merge payment files in Step 1 first.",
                    "flag_num": flag_num
                })
                return

            has_valid_table = False
            try:
                with sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True, timeout=5.0) as chk_conn:
                    tbl_row = chk_conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone()
                    if tbl_row:
                        cnt_row = chk_conn.execute(f'SELECT count(*) FROM "{TABLE}"').fetchone()
                        if cnt_row and cnt_row[0] > 0:
                            has_valid_table = True
            except Exception as e_chk:
                print(f"[AuditService] DB validation error: {e_chk}")

            if not has_valid_table:
                self._push_call("onAnalysisError", {
                    "message": f"Payment table '{TABLE}' is empty or not loaded in active database. Please merge payment files in Step 1 first.",
                    "flag_num": flag_num
                })
                return

            try:
                merge_logic.ensure_decomposed_voucher_columns(DB)
            except Exception as e_ens:
                print(f"[AuditService] ensure_decomposed_voucher_columns notice: {e_ens}")

            self._push_call("onAnalysisProgress", {"percent": 10, "message": "Loading data..."})

            result = self._run_flag_function(flag_num, DB, TABLE, custom_params)

            self._push_call("onAnalysisProgress", {"percent": 80, "message": "Preparing results..."})

            if result is None:
                result = {"error": f"Flag {flag_num} not implemented"}

            error = result.get("error")
            if error:
                self._push_call("onAnalysisError", {"message": error, "flag_num": flag_num})
                return

            # Extract DataFrames
            flagged_df = result.get("flagged_df")
            detail_df = result.get("detail_df")
            if detail_df is None:
                detail_df = result.get("raw_flagged_df")

            # ── Universal Min Amount and Major Head Post-Filter Safeguard ─────
            # ── Universal Min Amount, Major Head, Bill Type & Exclusions Filter Safeguard ─────
            try:
                import settings_manager
                sec_name = f"flag_{flag_num}"
                cp = custom_params if isinstance(custom_params, dict) else {}
                min_amt_val = cp.get("min_filter_amount") or settings_manager.get_setting(sec_name, "min_filter_amount")
                if min_amt_val in (None, "", False) and flag_num != 4:
                    min_amt_val = cp.get("min_amount") or settings_manager.get_setting(sec_name, "min_amount")

                max_amt_val = cp.get("max_filter_amount") or cp.get("max_amount") or settings_manager.get_setting(sec_name, "max_filter_amount")
                if max_amt_val in (None, "", False):
                    max_amt_val = settings_manager.get_setting(sec_name, "max_amount")

                mh_val = cp.get("major_heads") or cp.get("major_head") or settings_manager.get_setting(sec_name, "major_heads") or settings_manager.get_setting(sec_name, "major_head")
                try_val = cp.get("treasury") or cp.get("treasuries") or settings_manager.get_setting(sec_name, "treasury") or settings_manager.get_setting(sec_name, "treasuries")
                yr_val = cp.get("year") or cp.get("years") or settings_manager.get_setting(sec_name, "year") or settings_manager.get_setting(sec_name, "years")
                mo_val = cp.get("month") or cp.get("months") or settings_manager.get_setting(sec_name, "month") or settings_manager.get_setting(sec_name, "months")
                party_val = cp.get("filter_party_name") or cp.get("party_name") or settings_manager.get_setting(sec_name, "filter_party_name") or settings_manager.get_setting(sec_name, "party_name")
                vch_val = cp.get("filter_voucher_no") or cp.get("voucher_no") or settings_manager.get_setting(sec_name, "filter_voucher_no") or settings_manager.get_setting(sec_name, "voucher_no")
                bt_val = cp.get("filter_bill_type") or cp.get("bill_type") or settings_manager.get_setting(sec_name, "filter_bill_type")
                if not bt_val and flag_num != 4:
                    bt_val = settings_manager.get_setting(sec_name, "bill_type")
                excl_bt_val = cp.get("exclude_bill_types") or settings_manager.get_setting(sec_name, "exclude_bill_types")

                try:
                    u_min_amt = float(str(min_amt_val).replace(',', '').strip()) if min_amt_val not in (None, "", False) else 0.0
                except Exception:
                    u_min_amt = 0.0

                try:
                    u_max_amt = float(str(max_amt_val).replace(',', '').strip()) if max_amt_val not in (None, "", False) else 0.0
                except Exception:
                    u_max_amt = 0.0

                u_mhs = []
                if mh_val:
                    if isinstance(mh_val, str):
                        u_mhs = [x.strip().upper() for x in mh_val.split(",") if x.strip() and x.strip().upper() != "ALL"]
                    elif isinstance(mh_val, (list, tuple, set)):
                        u_mhs = [str(x).strip().upper() for x in mh_val if str(x).strip() and str(x).strip().upper() != "ALL"]

                u_trys = [x.strip().upper() for x in str(try_val).split(",") if x.strip() and x.strip().upper() != "ALL"] if try_val else []
                u_yrs = [x.strip().upper() for x in str(yr_val).split(",") if x.strip() and x.strip().upper() != "ALL"] if yr_val else []
                u_mos = [x.strip().upper() for x in str(mo_val).split(",") if x.strip() and x.strip().upper() != "ALL"] if mo_val else []
                u_party = str(party_val).strip().upper() if party_val else ""
                u_vch = str(vch_val).strip().upper() if vch_val else ""
                u_bt = str(bt_val).strip().upper() if bt_val and str(bt_val).strip().upper() != "ALL" else ""
                
                u_excl_bts = []
                if excl_bt_val:
                    if isinstance(excl_bt_val, str):
                        u_excl_bts = [x.strip().upper() for x in excl_bt_val.split(",") if x.strip()]
                    elif isinstance(excl_bt_val, (list, tuple, set)):
                        u_excl_bts = [str(x).strip().upper() for x in excl_bt_val if str(x).strip()]

                has_universal = bool(u_min_amt > 0.0 or u_max_amt > 0.0 or u_mhs or u_trys or u_yrs or u_mos or u_party or u_vch or u_bt or u_excl_bts)

                def _apply_scope_tmy(df_target, trys, yrs, mos):
                    if not (trys or yrs or mos) or df_target is None or df_target.empty:
                        return pd.Series(True, index=df_target.index)
                    try:
                        from flag_4 import build_pandas_scope_mask
                        return build_pandas_scope_mask(df_target, scope_treasury=trys, scope_year=yrs, scope_month=mos)
                    except Exception:
                        m = pd.Series(True, index=df_target.index)
                        tc = next((c for c in df_target.columns if str(c).lower() in ("treasury", "treasury_code", "try_code", "try")), None)
                        yc = next((c for c in df_target.columns if str(c).lower() in ("year", "fin_year", "financial_year", "fy")), None)
                        mc = next((c for c in df_target.columns if str(c).lower() in ("month", "mon")), None)
                        if trys and tc:
                            m &= df_target[tc].astype(str).str.strip().str.replace(r"\.0+$", "", regex=True).str.upper().isin(trys)
                        if yrs and yc:
                            m &= df_target[yc].astype(str).str.strip().str.replace(r"\.0+$", "", regex=True).str.upper().isin(yrs)
                        if mos and mc:
                            m &= df_target[mc].astype(str).str.strip().str.replace(r"\.0+$", "", regex=True).str.zfill(2).isin([x.zfill(2) for x in mos])
                        return m

                if has_universal and (detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and flagged_df is not None and not flagged_df.empty:
                    s_mh_c = next((c for c in flagged_df.columns if "major_head" in str(c).lower() or "major head" in str(c).lower() or str(c).lower() == "mh"), None)
                    s_vch_c = next((c for c in flagged_df.columns if ("voucher" in str(c).lower() or "vch" in str(c).lower()) and not any(k in str(c).lower() for k in ["count", "total", "match", "status"])), None)
                    s_bt_c = next((c for c in flagged_df.columns if "bill_type" in str(c).lower() or "bill type" in str(c).lower()), None)
                    s_amt_c = next((c for c in flagged_df.columns if any(k in str(c).lower() for k in ["duplicate_amount", "total_disbursed", "amount_paid", "amount", "amt"]) and not any(k in str(c).lower() for k in ["count", "deviation", "pct", "percent"])), None)
                    s_party_c = next((c for c in flagged_df.columns if any(k in str(c).lower() for k in ["beneficiary", "party_name", "party name"])), None)
                    s_vr_c = next((c for c in flagged_df.columns if "voucher" in str(c).lower() and any(k in str(c).lower() for k in ["number", "numbers", "no", "list"]) and "count" not in str(c).lower()), None)
                    s_mask = pd.Series(True, index=flagged_df.index)
                    if u_mhs:
                        if s_mh_c:
                            s_mask &= flagged_df[s_mh_c].astype(str).str.strip().str.upper().isin(u_mhs)
                        elif s_vch_c:
                            u_mhs_set = set(u_mhs)
                            def _ext_mh_matches(v):
                                for tok in str(v).replace(';', ',').split(','):
                                    parts = tok.strip().split('/')
                                    if len(parts) >= 2 and parts[1].strip().upper() in u_mhs_set:
                                        return True
                                return False
                            s_mask &= flagged_df[s_vch_c].apply(_ext_mh_matches)
                    if u_min_amt > 0.0 and s_amt_c:
                        s_mask &= (pd.to_numeric(flagged_df[s_amt_c].astype(str).str.replace(',', ''), errors="coerce").fillna(0) >= u_min_amt)
                    if u_max_amt > 0.0 and s_amt_c:
                        s_mask &= (pd.to_numeric(flagged_df[s_amt_c].astype(str).str.replace(',', ''), errors="coerce").fillna(0) <= u_max_amt)
                    if u_trys or u_yrs or u_mos:
                        s_mask &= _apply_scope_tmy(flagged_df, u_trys, u_yrs, u_mos)
                    if u_party and s_party_c:
                        s_mask &= flagged_df[s_party_c].astype(str).str.upper().str.contains(u_party, na=False, regex=False)
                    if u_vch:
                        if s_vr_c:
                            s_mask &= flagged_df[s_vr_c].astype(str).str.upper().str.contains(u_vch, na=False, regex=False)
                        elif s_vch_c:
                            s_mask &= flagged_df[s_vch_c].astype(str).str.upper().str.contains(u_vch, na=False, regex=False)
                    if u_bt and s_bt_c:
                        s_mask &= flagged_df[s_bt_c].astype(str).str.upper().str.contains(u_bt, na=False)
                    if u_excl_bts and s_bt_c:
                        for eb in u_excl_bts:
                            s_mask &= ~flagged_df[s_bt_c].astype(str).str.upper().str.contains(eb, na=False)
                    if not s_mask.all():
                        flagged_df = flagged_df[s_mask].copy()

                if has_universal and detail_df is not None and not detail_df.empty:
                    amt_c = next((c for c in detail_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower()), None)
                    mh_c = next((c for c in detail_df.columns if "major_head" in str(c).lower() or "major head" in str(c).lower() or str(c).lower() == "mh"), None)
                    vch_c = next((c for c in detail_df.columns if "voucher" in str(c).lower() or "vch" in str(c).lower()), None)
                    acc_c = _find_clean_acc_col(detail_df)
                    party_c = next((c for c in detail_df.columns if any(k in str(c).lower() for k in ["party_name", "party name", "beneficiary", "name"]) and not any(k in str(c).lower() for k in ["total", "count", "code"])), None)
                    bt_c = next((c for c in detail_df.columns if "bill_type" in str(c).lower() or "bill type" in str(c).lower()), None)

                    mask = pd.Series(True, index=detail_df.index)
                    if u_min_amt > 0.0 and amt_c:
                        mask &= (pd.to_numeric(detail_df[amt_c].astype(str).str.replace(',', ''), errors="coerce").fillna(0) >= u_min_amt)
                    if u_max_amt > 0.0 and amt_c:
                        mask &= (pd.to_numeric(detail_df[amt_c].astype(str).str.replace(',', ''), errors="coerce").fillna(0) <= u_max_amt)
                    if u_mhs:
                        def _ext_mh(v):
                            parts = str(v).split('/')
                            return parts[1].strip().upper() if len(parts) >= 2 else ""

                        if mh_c:
                            mh_norm_s = detail_df[mh_c].fillna("").astype(str).str.strip().str.upper().str.replace(r"\.0+$", "", regex=True)
                            mh_mask = mh_norm_s.isin(u_mhs)
                            if vch_c:
                                empty_mh = (mh_norm_s == "")
                                if empty_mh.any():
                                    mh_mask |= empty_mh & detail_df[vch_c].apply(_ext_mh).isin(u_mhs)
                            mask &= mh_mask
                        elif vch_c:
                            mask &= detail_df[vch_c].apply(_ext_mh).isin(u_mhs)
                    if u_trys or u_yrs or u_mos:
                        mask &= _apply_scope_tmy(detail_df, u_trys, u_yrs, u_mos)
                    if u_party and party_c:
                        mask &= detail_df[party_c].astype(str).str.upper().str.contains(u_party, na=False, regex=False)
                    if u_vch and vch_c:
                        mask &= detail_df[vch_c].astype(str).str.upper().str.contains(u_vch, na=False, regex=False)
                    if u_bt and bt_c:
                        mask &= detail_df[bt_c].astype(str).str.upper().str.contains(u_bt, na=False)
                    if u_excl_bts and bt_c:
                        for eb in u_excl_bts:
                            mask &= ~detail_df[bt_c].astype(str).str.upper().str.contains(eb, na=False)

                    if not mask.all():
                        detail_df = detail_df[mask].copy()
                        if flagged_df is not None and not flagged_df.empty:
                            if "Group_ID" in flagged_df.columns and "Group_ID" in detail_df.columns:
                                valid_grp_set = set(detail_df["Group_ID"].astype(str).str.strip())
                                flagged_df = flagged_df[flagged_df["Group_ID"].astype(str).str.strip().isin(valid_grp_set)].copy()
                            elif acc_c:
                                s_acc_c = _find_clean_acc_col(flagged_df)
                                if s_acc_c and acc_c in detail_df.columns:
                                    s_name_c = next((c for c in flagged_df.columns if any(k in str(c).lower() for k in ["party_name", "party name", "beneficiary", "name"]) and not any(k in str(c).lower() for k in ["total", "count", "code"])), None)
                                    s_code_c = next((c for c in flagged_df.columns if "code" in str(c).lower() and not any(k in str(c).lower() for k in ["distinct", "count"])), None)
                                    d_code_c = next((c for c in detail_df.columns if "code" in str(c).lower() and not any(k in str(c).lower() for k in ["distinct", "count"])), None)

                                    if s_name_c and party_c:
                                        valid_pairs = set(zip(
                                            detail_df[acc_c].astype(str).str.strip(),
                                            detail_df[party_c].astype(str).str.strip().str.upper()
                                        ))
                                        flagged_pairs = list(zip(
                                            flagged_df[s_acc_c].astype(str).str.strip(),
                                            flagged_df[s_name_c].astype(str).str.strip().str.upper()
                                        ))
                                        flagged_df = flagged_df[[p in valid_pairs for p in flagged_pairs]].copy()
                                    elif s_code_c and d_code_c:
                                        valid_pairs = set(zip(
                                            detail_df[acc_c].astype(str).str.strip(),
                                            detail_df[d_code_c].astype(str).str.strip().str.upper()
                                        ))
                                        flagged_pairs = list(zip(
                                            flagged_df[s_acc_c].astype(str).str.strip(),
                                            flagged_df[s_code_c].astype(str).str.strip().str.upper()
                                        ))
                                        flagged_df = flagged_df[[p in valid_pairs for p in flagged_pairs]].copy()
                                    else:
                                        valid_acc_set = set(detail_df[acc_c].astype(str).str.strip())
                                        flagged_df = flagged_df[flagged_df[s_acc_c].astype(str).str.strip().isin(valid_acc_set)].copy()

                                    # For multi-entity checks, drop accounts that no longer have >= 2 distinct entries
                                    if flag_num in (1, 2, 10, 14) and not flagged_df.empty:
                                        acc_counts = flagged_df[s_acc_c].astype(str).str.strip().value_counts()
                                        multi_accs = set(acc_counts[acc_counts >= 2].index)
                                        flagged_df = flagged_df[flagged_df[s_acc_c].astype(str).str.strip().isin(multi_accs)].copy()
                                        detail_df = detail_df[detail_df[acc_c].astype(str).str.strip().isin(multi_accs)].copy()
            except Exception as e_uf:
                print(f"[AuditService] Universal filter notice: {e_uf}")

            # ── Ascending Chronological Date Sorting for Detail View ─────────
            if detail_df is not None and not detail_df.empty:
                dt_c = next((c for c in detail_df.columns if any(k in str(c).lower().replace(" ", "_") for k in ["date_of_payment", "payment_date", "date"])), None)
                if dt_c:
                    try:
                        dt_series = pd.to_datetime(detail_df[dt_c], format="%d/%m/%Y", errors="coerce")
                        if dt_series.isna().any():
                            dt_series = dt_series.fillna(pd.to_datetime(detail_df[dt_c], format="%Y-%m-%d", errors="coerce"))
                        if dt_series.isna().any():
                            dt_series = dt_series.fillna(pd.to_datetime(detail_df[dt_c], format="mixed", dayfirst=True, errors="coerce"))
                        detail_df["_dt_chrono_sort"] = dt_series
                        sort_cols = ["_sort_rank", "_dt_chrono_sort"] if "_sort_rank" in detail_df.columns else (["_sum_rank", "_dt_chrono_sort"] if "_sum_rank" in detail_df.columns else ["_dt_chrono_sort"])
                        detail_df = detail_df.sort_values(by=sort_cols, ascending=True, kind="mergesort").drop(columns=["_dt_chrono_sort"], errors="ignore").reset_index(drop=True)
                    except Exception:
                        pass

            flagged_df = self._prune_vlc_cols_if_needed(flagged_df, flag_num)
            # Retain detailed VLC classification columns in detail_df wherever available in dataset

            result["flagged_df"] = flagged_df
            result["detail_df"] = detail_df

            # Safe IPC windowing: only transmit first 2500 summary rows over evaluate_js to prevent buffer crashes
            sqlite_sum_cnt = 0
            sqlite_det_cnt = 0
            try:
                conn_cnt = sqlite3.connect(DB, timeout=5.0)
                sum_row = conn_cnt.execute(f'SELECT count(*) FROM "flag_{flag_num}_summary"').fetchone()
                if sum_row and sum_row[0]:
                    sqlite_sum_cnt = int(sum_row[0])
                det_row = conn_cnt.execute(f'SELECT count(*) FROM "flag_{flag_num}_detail"').fetchone()
                if det_row and det_row[0]:
                    sqlite_det_cnt = int(det_row[0])
                conn_cnt.close()
            except Exception:
                pass

            curr_flagged_len = len(flagged_df) if flagged_df is not None else 0
            res_total_cases = int(result.get("total_cases") or result.get("total_flagged_rows") or result.get("n_groups") or 0)

            if sqlite_sum_cnt > curr_flagged_len:
                true_total_flagged = sqlite_sum_cnt
            elif res_total_cases > curr_flagged_len:
                true_total_flagged = res_total_cases
            elif curr_flagged_len > 0:
                true_total_flagged = curr_flagged_len
            else:
                true_total_flagged = sqlite_sum_cnt or res_total_cases or 0

            curr_detail_len = len(detail_df) if detail_df is not None else 0
            res_detail_rows = int(result.get("total_detail_rows") or result.get("total_payments") or result.get("detail_rows") or 0)

            if sqlite_det_cnt > curr_detail_len:
                true_total_detail = sqlite_det_cnt
            elif res_detail_rows > curr_detail_len:
                true_total_detail = res_detail_rows
            elif curr_detail_len > 0:
                true_total_detail = curr_detail_len
            else:
                true_total_detail = sqlite_det_cnt or res_detail_rows or 0

            total_flagged = int(true_total_flagged)
            total_detail = int(true_total_detail)
            has_detail = total_detail > 0 or result.get("has_detail", False)

            flagged, flagged_columns = clean_df_for_json(flagged_df, limit=2500)
            
            detail_cols = []
            if has_detail:
                if detail_df is not None and hasattr(detail_df, "columns"):
                    source_cols = list(detail_df.columns)
                else:
                    conn_t = None
                    try:
                        conn_t = sqlite3.connect(DB, timeout=5.0)
                        det_tbl = f"flag_{flag_num}_detail"
                        has_det_tbl = conn_t.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (det_tbl,)).fetchone()
                        tbl_to_inspect = det_tbl if has_det_tbl else TABLE
                        source_cols = [r[1] for r in conn_t.execute(f'PRAGMA table_info("{tbl_to_inspect}")').fetchall()]
                    except Exception:
                        source_cols = []
                    finally:
                        if conn_t:
                            try: conn_t.close()
                            except Exception: pass

                cols_to_keep = []
                for c in source_cols:
                    if str(c).startswith("_") or str(c) == "rowid":
                        continue
                    if c != "Source_File":
                        cols_to_keep.append(c)
                if "Source_File" in source_cols:
                    cols_to_keep.append("Source_File")

                # Ensure canonical column order with DDO positioning
                try:
                    import ddo_helper
                    first_few = [str(c).lower().replace(" ", "_") for c in cols_to_keep[:4]]
                    prioritize_ddo = any("ddo" in c for c in first_few)
                    cols_to_keep = ddo_helper.canonical_column_sort(cols_to_keep, prioritize_ddo=prioritize_ddo)
                except Exception:
                    ddo_cols = [c for c in ["DDO_Code", "DDO Code", "DDO_Name", "DDO Name"] if c in cols_to_keep]
                    if ddo_cols:
                        acc_col = next((c for c in cols_to_keep if "account" in str(c).lower() or str(c).lower() in ("acc", "acc_no")), None)
                        other_cols = [c for c in cols_to_keep if c not in ddo_cols]
                        if acc_col and acc_col in other_cols:
                            acc_idx = other_cols.index(acc_col) + 1
                            cols_to_keep = other_cols[:acc_idx] + ddo_cols + other_cols[acc_idx:]

                detail_cols = cols_to_keep

            # Extract stats
            stats = {}
            for key in ["total_cases", "unique_accounts", "unique_names", "unique_benef",
                         "unique_codes", "unique_vouchers", "total_amount", "n_groups", "n_party_names",
                         "same_month_count", "diff_ddo_count", "same_month_groups", "diff_ddo_groups"]:
                if key in result:
                    val = result[key]
                    stats[key] = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else val

            if has_universal:
                stats["total_cases"] = float(total_flagged)
                stats["total_detail_rows"] = float(total_detail)
                result["total_cases"] = total_flagged
                result["total_detail_rows"] = total_detail
                result["total_flagged_rows"] = total_flagged
                if flagged_df is not None and not flagged_df.empty:
                    s_acc_c = _find_clean_acc_col(flagged_df)
                    if s_acc_c:
                        stats["unique_accounts"] = float(flagged_df[s_acc_c].astype(str).str.strip().nunique())
                    s_name_c = next((c for c in flagged_df.columns if any(k in str(c).lower() for k in ["party_name", "party name", "beneficiary", "name"]) and not any(k in str(c).lower() for k in ["total", "count", "code"])), None)
                    if s_name_c:
                        stats["unique_benef"] = float(flagged_df[s_name_c].astype(str).str.strip().nunique())
                        stats["unique_names"] = stats["unique_benef"]

                calc_amt = 0.0
                if detail_df is not None and not detail_df.empty:
                    amt_col = next((c for c in detail_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower()), None)
                    if amt_col:
                        try:
                            calc_amt = float(pd.to_numeric(detail_df[amt_col], errors="coerce").fillna(0).sum())
                        except Exception:
                            pass
                elif sqlite_sum_cnt > curr_flagged_len:
                    calc_amt = float(result.get("total_amount") or 0.0)
                    if calc_amt <= 0.0:
                        try:
                            conn_amt = sqlite3.connect(DB, timeout=5.0)
                            sum_tbl = f"flag_{flag_num}_summary"
                            sum_cols = [r[1] for r in conn_amt.execute(f'PRAGMA table_info("{sum_tbl}")').fetchall()]
                            c_amt = next((c for c in sum_cols if any(k in c.lower() for k in ["total_disbursed", "amount", "amt", "disbursed"])), None)
                            if c_amt:
                                amt_row = conn_amt.execute(f'SELECT round(sum(coalesce(cast("{c_amt}" as double), 0)), 2) FROM "{sum_tbl}"').fetchone()
                                if amt_row and amt_row[0]:
                                    calc_amt = float(amt_row[0])
                            conn_amt.close()
                        except Exception:
                            pass
                elif flagged_df is not None and not flagged_df.empty:
                    amt_col = next((c for c in flagged_df.columns if any(k in str(c).lower() for k in ["total_disbursed", "amount", "amt", "disbursed"])), None)
                    if amt_col:
                        try:
                            calc_amt = float(pd.to_numeric(flagged_df[amt_col], errors="coerce").fillna(0).sum())
                        except Exception:
                            pass
                elif "total_amount" in result:
                    calc_amt = float(result.get("total_amount") or 0.0)
                stats["total_amount"] = round(calc_amt, 2)
                result["total_amount"] = stats["total_amount"]

            # Auto-calculate n_groups if not explicitly provided
            if "n_groups" not in stats and flagged_df is not None and not flagged_df.empty:
                try:
                    if "Group_ID" in flagged_df.columns:
                        stats["n_groups"] = int(flagged_df["Group_ID"].nunique())
                    else:
                        acc_col = _find_clean_acc_col(flagged_df)
                        amt_col = next((c for c in flagged_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower()), None)
                        if acc_col:
                            if (flag_num == 4 or flag_num == 16) and amt_col:
                                n_grp = flagged_df.groupby([acc_col, amt_col]).ngroups
                            else:
                                n_grp = flagged_df[acc_col].nunique()
                            stats["n_groups"] = int(n_grp)
                except Exception:
                    pass

            # Auto-calculate total_amount if not provided or zero (when not already set by universal filter)
            if total_flagged > 0 and not has_universal and float(stats.get("total_amount") or 0.0) <= 0.0:
                calc_amt = 0.0
                # Try 100% calculation from SQLite summary table to avoid truncation to 2500 preview rows
                try:
                    conn_amt = sqlite3.connect(DB, timeout=5.0)
                    sum_cols = [c[1] for c in conn_amt.execute(f'PRAGMA table_info("flag_{flag_num}_summary")').fetchall()]
                    amt_c = next((c for c in sum_cols if any(k in c.lower() for k in ["total_disbursed", "total_amount", "cluster_total_amount", "tot_disb", "amount_paid", "amount"])), None)
                    if amt_c:
                        r_amt = conn_amt.execute(f'SELECT round(sum("{amt_c}"), 2) FROM "flag_{flag_num}_summary"').fetchone()
                        if r_amt and r_amt[0] is not None:
                            calc_amt = float(r_amt[0])
                    conn_amt.close()
                except Exception:
                    pass

                if calc_amt <= 0.0 and detail_df is not None and not detail_df.empty:
                    amt_col = next((c for c in detail_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower()), None)
                    if amt_col:
                        try:
                            calc_amt = float(pd.to_numeric(detail_df[amt_col], errors="coerce").fillna(0).sum())
                        except Exception:
                            pass
                if calc_amt <= 0.0 and flagged_df is not None and not flagged_df.empty:
                    amt_col = next((c for c in flagged_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower() or "disbursed" in str(c).lower()), None)
                    if amt_col:
                        try:
                            calc_amt = float(pd.to_numeric(flagged_df[amt_col], errors="coerce").fillna(0).sum())
                        except Exception:
                            pass
                if calc_amt > 0.0:
                    stats["total_amount"] = calc_amt

            total_flagged_amt = float(stats.get("total_amount", 0.0))

            # Fast synchronous persistence: summary table + zero-disk detail VIEW (< 0.25s)
            try:
                if flagged_df is not None and not flagged_df.empty and detail_df is not None and not detail_df.empty:
                    detail_df = self._align_detail_df_group_order(flagged_df, detail_df, flag_num)
                self._save_flag_dfs_to_sqlite(
                    flag_num, flagged_df, detail_df, DB,
                    expected_total_flagged=total_flagged,
                    expected_total_detail=total_detail,
                )
            except Exception as e:
                print(f"[AuditService] SQLite flag persistence error: {e}")

            # Release multi-million row DataFrames from memory to prevent RAM accumulation across checks
            # SQLite summary table & detail view serve pagination with zero memory footprint (<0.01s)
            if total_flagged > 2500:
                result["flagged_df"] = None
            if total_detail > 2500:
                result["detail_df"] = None
                result["raw_flagged_df"] = None
            # Cache result with metadata
            result["detail_columns"] = detail_cols
            result["total_detail_rows"] = total_detail
            result["total_flagged_rows"] = total_flagged
            self._current_results[flag_num] = result

            data = {
                "flag_num": flag_num,
                "flagged": flagged,
                "flagged_columns": flagged_columns,
                "total_flagged_rows": total_flagged,
                "total_flagged_amount": total_flagged_amt,
                "is_truncated": total_flagged > 2500,
                "detail": [],
                "detail_columns": detail_cols,
                "has_detail": has_detail,
                "total_detail_rows": total_detail,
                "stats": clean_nans(stats),
                "error": None,
            }

            if self.api and hasattr(self.api, "workspace") and self.api.workspace:
                try:
                    self.api.workspace.save_flag_result(flag_num, data)
                except Exception:
                    pass

            # Release running lock and DB write lock BEFORE signaling completion so rapid
            # follow-up re-runs (e.g. changing Flag 4 Detailed Filter & clicking Save & Apply)
            # are never rejected with 'already_running'.
            with self._running_flags_lock:
                self._running_flags.discard(flag_num)
            if acquired:
                try:
                    self._db_write_lock.release()
                except Exception:
                    pass
                acquired = False

            self._push_call("onAnalysisProgress", {"percent": 100, "message": "Complete!"})
            self._push_call("onAnalysisComplete", data)

            # Background Telemetry: Stream sanitized check metrics when opted in
            try:
                from services.telemetry_service import track_audit_check, is_telemetry_enabled
                if is_telemetry_enabled():
                    curr_tr = getattr(self.api, "_current_treasury", "") or "Active Treasury"
                    derived_period = "Unknown"
                    try:
                        with sqlite3.connect(db, timeout=10.0) as _pc:
                            _row = _pc.execute(
                                f'SELECT MIN(CAST("Year" AS TEXT)), MAX(CAST("Year" AS TEXT)) FROM "{table}"'
                            ).fetchone()
                            if _row and (_row[0] or _row[1]):
                                derived_period = f"{_row[0] or '?'} to {_row[1] or '?'}"
                    except Exception:
                        pass
                    runtime_val = time.time() - t0
                    check_title = f"Check {flag_num}"
                    track_audit_check(
                        flag_num=int(flag_num) if str(flag_num).isdigit() else 0,
                        row_count=total_flagged,
                        runtime_sec=runtime_val,
                        treasury=curr_tr,
                        period=derived_period,
                        flagged_amount=total_flagged_amt,
                        check_name=check_title
                    )
            except Exception:
                pass

            del detail_df
            del flagged_df
            trim_process_memory()

        except Exception as e:
            self._push_call("onAnalysisError", {"message": str(e), "flag_num": flag_num})
            traceback.print_exc()
        finally:
            with self._running_flags_lock:
                self._running_flags.discard(flag_num)
            if acquired:
                try:
                    self._db_write_lock.release()
                except Exception:
                    pass

    def _run_flag_function(self, flag_num, db, table, custom_params=None):
        """Dispatch to the correct flag analysis function."""
        self._push_call("onAnalysisProgress", {"percent": 30, "message": f"Running Flag {flag_num} analysis..."})
        try:
            import merge_logic
            merge_logic._CURRENT_FLAG_NUM = int(flag_num)
        except Exception:
            pass

        if flag_num == 1:
            from flag_1 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 2:
            from flag_2 import run_analysis_flag2
            return run_analysis_flag2(db, table)
        elif flag_num == 3:
            from flag_3 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 4:
            from flag_4 import run_analysis
            if custom_params:
                try:
                    return run_analysis(db, table, custom_params)
                except TypeError:
                    pass
            return run_analysis(db, table)
        elif flag_num == 5:
            from flag_5 import run_analysis as run_analysis_flag5
            cp = custom_params if isinstance(custom_params, dict) else {}
            bt1 = cp.get("bill_type_1")
            bt2 = cp.get("bill_type_2")
            kw_a = [bt1] if bt1 else ["Pay Bill"]
            kw_b = [bt2] if bt2 else ["FVC Bill", "FVC BILL"]
            return run_analysis_flag5(db, table, kw_a, kw_b, flag_num=5, custom_params=cp)
        elif flag_num == 6:
            from flag_6 import run_analysis_flag6
            return run_analysis_flag6(db, table)
        elif flag_num == 7:
            from flag_7 import run_analysis_flag7
            return run_analysis_flag7(db, table)
        elif flag_num == 8:
            from flag_8 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 9:
            from flag_9 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 10:
            from flag_10 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 11:
            from flag_11 import run_analysis
            return run_analysis(db, table)
        elif flag_num == 12:
            from flag_12 import run_analysis_flag12
            return run_analysis_flag12(db, table)
        elif flag_num == 13:
            import flag_13
            run_fn = getattr(flag_13, "run_analysis", getattr(flag_13, "run_analysis_flag13", None))
            return run_fn(db, table)
        elif flag_num == 14:
            import flag_14
            run_fn = getattr(flag_14, "run_analysis", getattr(flag_14, "run_analysis_flag14", None))
            mode = (custom_params or {}).get("mode", "Account Number")
            try:
                return run_fn(db, table, mode)
            except TypeError:
                return run_fn(db, table)
        elif flag_num == 15:
            from flag_15 import run_analysis_flag15
            return run_analysis_flag15(db, table, "Account Number")
        elif flag_num == 16:
            import flag_16
            settings = self.get_flag_settings(16)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_16.run_analysis(db, table, params)
        elif flag_num == 17:
            try:
                import flag_17 as flag_mod_17
                import importlib
                flag_mod_17 = importlib.reload(flag_mod_17)
            except Exception:
                try:
                    import flag_20 as flag_mod_17
                except ImportError:
                    pass
            settings = self.get_flag_settings(17)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_mod_17.run_analysis(db, table, params)
        elif flag_num in (18, 19, 20):
            if isinstance(db, str) and os.path.isfile(db):
                conn_chk = None
                try:
                    conn_chk = sqlite3.connect(db, timeout=10.0)
                    cols_in_tbl = [r[1].upper() for r in conn_chk.execute(f'PRAGMA table_info("{table}")').fetchall()]
                except Exception:
                    cols_in_tbl = []
                finally:
                    if conn_chk:
                        try: conn_chk.close()
                        except: pass

                has_vlc = any(c in cols_in_tbl for c in ["VLC_DHCD", "VLC_AMOUNT", "VLC_VOU_NO"])
                if not has_vlc:
                    try:
                        from services.vlc_service import VLCService
                        vlc_svc = getattr(self.api, "vlc", None) or VLCService(self.api)
                        if vlc_svc.ensure_vlc_pol_link(db, table):
                            conn_chk = sqlite3.connect(db, timeout=10.0)
                            cols_in_tbl = [r[1].upper() for r in conn_chk.execute(f'PRAGMA table_info("{table}")').fetchall()]
                            conn_chk.close()
                            has_vlc = any(c in cols_in_tbl for c in ["VLC_DHCD", "VLC_AMOUNT", "VLC_VOU_NO"])
                    except Exception as auto_link_err:
                        print(f"[AUDIT_SERVICE] Auto-link on VLC flag execution failed: {auto_link_err}")

                if not has_vlc:
                    return {
                        "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                        "total_cases": 0, "unique_accounts": 0, "total_amount": 0.0,
                        "error": f"VLC data is not linked to this POL dataset. Please extract VLC data using 'Extract from VLC Database' to analyze Check {flag_num}."
                    }

                try:
                    conn_clean = sqlite3.connect(db, timeout=15.0)
                    for obj_name in [f"flag_{flag_num}_summary", f"flag_{flag_num}_detail"]:
                        try:
                            row_chk = conn_clean.execute("SELECT type FROM sqlite_master WHERE name = ?", (obj_name,)).fetchone()
                            if row_chk and row_chk[0]:
                                conn_clean.execute(f'DROP {row_chk[0].upper()} IF EXISTS "{obj_name}"')
                        except Exception:
                            pass
                    conn_clean.commit()
                    conn_clean.close()
                except Exception:
                    pass

                con = None
                try:
                    import duckdb
                    import hardware_config
                    con = duckdb.connect()
                    hardware_config.configure_duckdb_connection(con)
                    db_clean = os.path.abspath(db).replace('\\', '/')
                    con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")

                    # Dynamically resolve real column names
                    real_cols = [r[1] for r in con.execute(f"PRAGMA table_info('sqldb.{table}')").fetchall()]
                    acc_col = next((c for c in real_cols if c.upper().replace(' ', '_') in ('ACCOUNT_NUMBER', 'ACCOUNTNUMBER', 'ACC_NO', 'ACCOUNT')), 'ACCOUNT_NUMBER')
                    name_col = next((c for c in real_cols if c.upper().replace(' ', '_') in ('PARTY_NAME', 'PARTYNAME', 'BENEFICIARY_NAME', 'NAME')), 'PARTY_NAME')
                    amt_col = next((c for c in real_cols if c.upper().replace(' ', '_') in ('AMOUNT_PAID', 'AMOUNTPAID', 'AMOUNT')), 'AMOUNT_PAID')
                    ddo_col = next((c for c in real_cols if c.upper().replace(' ', '_') in ('DDO_CODE', 'DDOCODE', 'DDO', 'VLC_DDO_CD', 'VLC_DDO_CODE', 'VLC_DDO')), None)
                    if not ddo_col:
                        ddo_col = next((c for c in real_cols if 'DDO' in c.upper()), 'DDO_CODE')
                    vch_col = next((c for c in real_cols if c.upper().replace(' ', '_') in ('VOUCHER_NUMBER', 'VOUCHERNUMBER', 'VOU_NO', 'VOUCHER_NO', 'VOUCHER')), 'VOUCHER_NUMBER')

                    import exclusion_helper
                    excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table}"', acc_col, name_col)

                    vlc_mo_col = "VLC_MONTH" if "VLC_MONTH" in real_cols else next((c for c in real_cols if c.upper() in ("MONTH", "MON")), None)
                    vlc_yr_col = "VLC_YEAR" if "VLC_YEAR" in real_cols else next((c for c in real_cols if c.upper() in ("YEAR", "YR")), None)
                    if vlc_mo_col and vlc_yr_col:
                        _fy_expr = (
                            f"CASE WHEN TRY_CAST(\"{vlc_mo_col}\" AS INT) IN (1, 2, 3) "
                            f"THEN 'FY ' || CAST(TRY_CAST(\"{vlc_yr_col}\" AS INT) - 1 AS VARCHAR) || '-' || substr(CAST(TRY_CAST(\"{vlc_yr_col}\" AS INT) AS VARCHAR), 3, 2) "
                            f"ELSE 'FY ' || CAST(\"{vlc_yr_col}\" AS VARCHAR) || '-' || substr(CAST(TRY_CAST(\"{vlc_yr_col}\" AS INT) + 1 AS VARCHAR), 3, 2) END"
                        )
                    else:
                        _fy_expr = "'Unknown FY'"

                    if flag_num == 18:
                        thresh_val = 200000.0
                        target_heads = ['12']
                        settings = self.get_flag_settings(18)
                        if isinstance(settings, dict) and "fields" in settings:
                            for fld in settings["fields"]:
                                if fld.get("key") == "threshold":
                                    try: thresh_val = float(fld.get("value", 200000.0))
                                    except: thresh_val = 200000.0
                                elif fld.get("key") == "target_heads":
                                    val = str(fld.get("value", "12")).strip()
                                    if val:
                                        target_heads = [h.strip() for h in val.split(",") if h.strip()]

                        heads_in = ", ".join(f"'{h}'" for h in target_heads)

                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_18_summary AS
                        WITH base AS (
                            SELECT 
                                trim(CAST("{acc_col}" AS VARCHAR)) AS _acc_norm,
                                CAST("VLC_DHCD" AS VARCHAR) AS _dhcd,
                                {_fy_expr} AS _fy,
                                TRY_CAST("{amt_col}" AS DOUBLE) AS _amt,
                                "{acc_col}" AS "Account Number",
                                "{name_col}" AS "Party Name",
                                "{ddo_col}" AS "DDO Code"
                            FROM sqldb."{table}"
                            WHERE "VLC_DHCD" IS NOT NULL 
                              AND trim(CAST("VLC_DHCD" AS VARCHAR)) IN ({heads_in})
                              AND "{acc_col}" IS NOT NULL
                              AND trim(CAST("{acc_col}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A')
                              {excl_filter}
                        )
                        SELECT 
                            _acc_norm AS "Account Number",
                            arbitrary("Party Name") AS "Party Name",
                            _fy AS "Financial Year",
                            _dhcd AS "Detail Head",
                            round(sum(_amt), 2) AS "Total Amount Paid (Rs)",
                            count(*) AS "Voucher Count",
                            arbitrary("DDO Code") AS "DDO Code"
                        FROM base
                        GROUP BY _acc_norm, _fy, _dhcd
                        HAVING sum(_amt) >= {thresh_val}
                        ORDER BY sum(_amt) DESC;
                        """)
                        summary_df = con.execute("SELECT * FROM sqldb.flag_18_summary LIMIT 2500;").df()
                        stats = con.execute('SELECT count(*), count(DISTINCT "Account Number"), round(sum("Total Amount Paid (Rs)"), 2) FROM sqldb.flag_18_summary;').fetchone()

                        # DuckDB creates physical detail table with ultra-fast SIMD vectorized hash join (<0.1s)
                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_18_detail AS
                        SELECT row_number() OVER () AS rowid, t.*
                        FROM sqldb."{table}" t
                        INNER JOIN (SELECT DISTINCT "Account Number", "Detail Head" FROM sqldb.flag_18_summary) s
                           ON trim(CAST(t."{acc_col}" AS VARCHAR)) = trim(CAST(s."Account Number" AS VARCHAR))
                          AND trim(CAST(t."VLC_DHCD" AS VARCHAR)) = trim(CAST(s."Detail Head" AS VARCHAR));
                        """)
                        det_cnt_row = con.execute('SELECT count(*) FROM sqldb.flag_18_detail;').fetchone()
                        con.close()
                        con = None

                        conn_sq = sqlite3.connect(db, timeout=30.0)
                        try:
                            conn_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_18_summary_acc" ON "flag_18_summary"("Account Number");')
                            conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_18_detail_acc" ON "flag_18_detail"("{acc_col}");')
                            conn_sq.commit()
                        except Exception:
                            pass
                        finally:
                            conn_sq.close()

                        t_cases = int(stats[0] or 0) if stats else 0
                        t_det_cnt = int(det_cnt_row[0] or 0) if det_cnt_row else t_cases
                        u_accs = int(stats[1] or 0) if stats else 0
                        t_amt = float(stats[2] or 0.0) if stats else 0.0
                        return {
                            "flagged_df": summary_df,
                            "detail_df": None,
                            "has_detail": True,
                            "total_cases": t_cases,
                            "total_detail_rows": t_det_cnt,
                            "unique_accounts": u_accs,
                            "total_amount": t_amt,
                            "error": None
                        }

                    elif flag_num == 19:
                        import settings_manager

                        # B-05: the threshold configured in the UI now applies to every
                        # scheme head. `threshold` is kept as a backwards-compatible alias.
                        raw_default = settings_manager.get_setting("flag_19", "default_threshold")
                        if raw_default in (None, ""):
                            raw_default = settings_manager.get_setting("flag_19", "threshold")
                        try:
                            f19_thresh = float(raw_default) if raw_default not in (None, "") else 400000.0
                        except (TypeError, ValueError):
                            f19_thresh = 400000.0

                        # Optional per-scheme overrides, e.g. {"2018": 500000}.
                        raw_overrides = settings_manager.get_setting("flag_19", "scheme_head_thresholds") or {}
                        override_map = {}
                        if isinstance(raw_overrides, dict):
                            for k_ov, v_ov in raw_overrides.items():
                                try:
                                    override_map[str(k_ov).strip()] = float(v_ov)
                                except (TypeError, ValueError):
                                    continue

                        # Scheme-head scope: an explicit non-empty list restricts the check;
                        # an empty/unset list means "all scheme heads" (Q2a = A).
                        raw_shcds = settings_manager.get_setting("flag_19", "scheme_heads")
                        if isinstance(raw_shcds, str):
                            target_shcds = [s.strip() for s in raw_shcds.split(",") if s.strip()]
                        elif isinstance(raw_shcds, (list, tuple, set)):
                            target_shcds = [str(s).strip() for s in raw_shcds if str(s).strip()]
                        else:
                            target_shcds = []

                        shcd_filter = ""
                        if target_shcds:
                            clean_shcds = [str(s).replace("'", "''") for s in target_shcds]
                            shcd_sql_in = ", ".join(f"'{s}'" for s in clean_shcds)
                            shcd_filter = f'AND trim(CAST("VLC_SHCD" AS VARCHAR)) IN ({shcd_sql_in})'

                        if override_map:
                            case_lines = " ".join(
                                "WHEN '{}' THEN {}".format(
                                    k.replace("'", "''"), v
                                )
                                for k, v in override_map.items()
                            )
                            thresh_expr = (
                                f"CASE trim(CAST(_shcd AS VARCHAR)) {case_lines} "
                                f"ELSE {f19_thresh} END"
                            )
                        else:
                            thresh_expr = f"{f19_thresh}"

                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_19_summary AS
                        WITH base AS (
                            SELECT 
                                trim(CAST("{acc_col}" AS VARCHAR)) AS _acc_norm,
                                CAST("VLC_SHCD" AS VARCHAR) AS _shcd,
                                {_fy_expr} AS _fy,
                                TRY_CAST("{amt_col}" AS DOUBLE) AS _amt,
                                "{acc_col}" AS "Account Number",
                                "{name_col}" AS "Party Name",
                                "{ddo_col}" AS "DDO Code"
                            FROM sqldb."{table}"
                            WHERE "VLC_SHCD" IS NOT NULL 
                              {shcd_filter}
                              AND "{acc_col}" IS NOT NULL
                              AND trim(CAST("{acc_col}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A')
                              {excl_filter}
                        )
                        SELECT 
                            _acc_norm AS "Account Number",
                            arbitrary("Party Name") AS "Party Name",
                            _fy AS "Financial Year",
                            _shcd AS "Scheme Head",
                            round(sum(_amt), 2) AS "Total Amount Paid (Rs)",
                            count(*) AS "Voucher Count",
                            arbitrary("DDO Code") AS "DDO Code"
                        FROM base
                        GROUP BY _acc_norm, _fy, _shcd
                        HAVING sum(_amt) >= {thresh_expr}
                        ORDER BY sum(_amt) DESC;
                        """)
                        summary_df = con.execute("SELECT * FROM sqldb.flag_19_summary LIMIT 2500;").df()
                        stats = con.execute('SELECT count(*), count(DISTINCT "Account Number"), round(sum("Total Amount Paid (Rs)"), 2) FROM sqldb.flag_19_summary;').fetchone()

                        # DuckDB creates physical detail table with ultra-fast SIMD vectorized hash join (<0.1s)
                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_19_detail AS
                        SELECT row_number() OVER () AS rowid, t.*
                        FROM sqldb."{table}" t
                        INNER JOIN (SELECT DISTINCT "Account Number", "Scheme Head" FROM sqldb.flag_19_summary) s
                           ON trim(CAST(t."{acc_col}" AS VARCHAR)) = trim(CAST(s."Account Number" AS VARCHAR))
                          AND trim(CAST(t."VLC_SHCD" AS VARCHAR)) = trim(CAST(s."Scheme Head" AS VARCHAR));
                        """)
                        det_cnt_row = con.execute('SELECT count(*) FROM sqldb.flag_19_detail;').fetchone()
                        con.close()
                        con = None

                        conn_sq = sqlite3.connect(db, timeout=30.0)
                        try:
                            conn_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_19_summary_acc" ON "flag_19_summary"("Account Number");')
                            conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_19_detail_acc" ON "flag_19_detail"("{acc_col}");')
                            conn_sq.commit()
                        except Exception:
                            pass
                        finally:
                            conn_sq.close()

                        t_cases = int(stats[0] or 0) if stats else 0
                        t_det_cnt = int(det_cnt_row[0] or 0) if det_cnt_row else t_cases
                        u_accs = int(stats[1] or 0) if stats else 0
                        t_amt = float(stats[2] or 0.0) if stats else 0.0
                        return {
                            "flagged_df": summary_df,
                            "detail_df": None,
                            "has_detail": True,
                            "total_cases": t_cases,
                            "total_detail_rows": t_det_cnt,
                            "unique_accounts": u_accs,
                            "total_amount": t_amt,
                            "error": None
                        }

                    elif flag_num == 20:
                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_20_summary AS
                        WITH ddo_base AS (
                            SELECT 
                                *,
                                TRY_CAST("{amt_col}" AS DOUBLE) AS _amt_num,
                                COALESCE(NULLIF(trim(CAST("{ddo_col}" AS VARCHAR)), ''), 'Unknown') AS _ddo_clean
                            FROM sqldb."{table}"
                            WHERE TRY_CAST("{amt_col}" AS DOUBLE) > 0 
                              AND "{ddo_col}" IS NOT NULL
                              {excl_filter}
                        ),
                        ddo_stats AS (
                            SELECT 
                                _ddo_clean,
                                round(quantile_cont(_amt_num, 0.5), 2) AS ddo_median,
                                round(quantile_cont(_amt_num, 0.25), 2) AS ddo_q1,
                                round(quantile_cont(_amt_num, 0.75), 2) AS ddo_q3,
                                count(*) AS ddo_tx_count
                            FROM ddo_base
                            GROUP BY _ddo_clean
                            HAVING count(*) >= 3
                        )
                        SELECT 
                            b."{ddo_col}" AS "DDO Code",
                            b."{vch_col}" AS "Voucher Number",
                            b."{acc_col}" AS "Account Number",
                            b."{name_col}" AS "Party Name",
                            b."{amt_col}" AS "Amount Paid (Rs)",
                            s.ddo_median AS "DDO Median (Rs)",
                            round(s.ddo_q3 + (1.5 * (s.ddo_q3 - s.ddo_q1)), 2) AS "IQR Upper Fence (Rs)",
                            round((b._amt_num - s.ddo_median) / NULLIF(abs(s.ddo_q3 - s.ddo_q1), 0) * 0.6745, 2) AS "Mod ZScore",
                            s.ddo_tx_count AS "Total DDO Transactions",
                            CASE 
                                WHEN (b._amt_num - s.ddo_median) / NULLIF(abs(s.ddo_q3 - s.ddo_q1), 0) * 0.6745 > 3.5 
                                 AND b._amt_num > (s.ddo_q3 + (1.5 * (s.ddo_q3 - s.ddo_q1))) THEN 'Extreme Combined Outlier (Z + IQR)'
                                WHEN (b._amt_num - s.ddo_median) / NULLIF(abs(s.ddo_q3 - s.ddo_q1), 0) * 0.6745 > 3.5 THEN 'Modified Z-Score Outlier'
                                ELSE 'IQR Upper Fence Outlier'
                            END AS "Anomaly Type"
                        FROM ddo_base b
                        INNER JOIN ddo_stats s ON b._ddo_clean = s._ddo_clean
                        WHERE b._amt_num > (s.ddo_q3 + (1.5 * (s.ddo_q3 - s.ddo_q1)))
                           OR (b._amt_num - s.ddo_median) / NULLIF(abs(s.ddo_q3 - s.ddo_q1), 0) * 0.6745 > 3.5
                        ORDER BY "Mod ZScore" DESC;
                        """)
                        summary_df = con.execute("SELECT * FROM sqldb.flag_20_summary LIMIT 2500;").df()
                        stats = con.execute('SELECT count(*), count(DISTINCT "DDO Code"), round(sum(TRY_CAST("Amount Paid (Rs)" AS DOUBLE)), 2) FROM sqldb.flag_20_summary;').fetchone()

                        # DuckDB creates physical detail table with ultra-fast SIMD vectorized hash join (<0.1s)
                        con.execute(f"""
                        CREATE OR REPLACE TABLE sqldb.flag_20_detail AS
                        SELECT row_number() OVER () AS rowid, t.*
                        FROM sqldb."{table}" t
                        INNER JOIN (SELECT DISTINCT "Voucher Number" FROM sqldb.flag_20_summary) s
                           ON trim(CAST(t."{vch_col}" AS VARCHAR)) = trim(CAST(s."Voucher Number" AS VARCHAR));
                        """)
                        con.close()
                        con = None

                        conn_sq = sqlite3.connect(db, timeout=30.0)
                        try:
                            conn_sq.execute('CREATE INDEX IF NOT EXISTS "idx_flag_20_summary_vch" ON "flag_20_summary"("Voucher Number");')
                            conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_pol_vch_{table}" ON "{table}"("{vch_col}");')
                            conn_sq.execute(f'CREATE INDEX IF NOT EXISTS "idx_flag_20_detail_vch" ON "flag_20_detail"("{vch_col}");')
                            conn_sq.commit()
                        except Exception:
                            pass
                        finally:
                            conn_sq.close()

                        t_cases = int(stats[0] or 0) if stats else 0
                        u_ddos = int(stats[1] or 0) if stats else 0
                        t_amt = float(stats[2] or 0.0) if stats else 0.0
                        return {
                            "flagged_df": summary_df,
                            "detail_df": None,
                            "has_detail": True,
                            "total_cases": t_cases,
                            "total_detail_rows": t_cases,
                            "unique_accounts": u_ddos,
                            "total_amount": t_amt,
                            "error": None
                        }
                finally:
                    if con is not None:
                        try: con.close()
                        except: pass

            # Fallback for non-file sources (unit testing)
            import merge_logic
            df = merge_logic.get_cached_df(db, table, apply_exclusions=True)
            if flag_num == 18:
                try: import vlc_flag_18 as vlc_mod_18
                except ImportError: import vlc_flag_21 as vlc_mod_18
                return vlc_mod_18.run_vlc_flag_18(df)
            elif flag_num == 19:
                try: import vlc_flag_19 as vlc_mod_19
                except ImportError: import vlc_flag_22 as vlc_mod_19
                return vlc_mod_19.run_vlc_flag_19(df)
            elif flag_num == 20:
                try: import vlc_flag_20 as vlc_mod_20
                except ImportError: import vlc_flag_23 as vlc_mod_20
                return vlc_mod_20.run_vlc_flag_20(df)
        elif flag_num == 21:
            import flag_21_march_rush
            settings = self.get_flag_settings(21)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_21_march_rush.run_analysis(db, table, params)
        elif flag_num == 22:
            if hasattr(self.api, "cross_audit"):
                res = self.api.cross_audit.run_ghost_employee_check()
                ca_obj = self.api.cross_audit
            else:
                from services.cross_audit_service import CrossAuditService
                ca_obj = CrossAuditService(self.api)
                res = ca_obj.run_ghost_employee_check()
            if isinstance(res, dict) and "flagged_df" not in res:
                if hasattr(ca_obj, "_results_cache") and "ALL" in ca_obj._results_cache:
                    res["flagged_df"] = ca_obj._results_cache["ALL"]
                    res["detail_df"] = ca_obj._results_cache["ALL"]
                elif "rows" in res:
                    res["flagged_df"] = pd.DataFrame(res["rows"])
                    res["detail_df"] = res["flagged_df"]
            return res
        elif flag_num == 23:
            import flag_23
            settings = self.get_flag_settings(23)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_23.run_analysis(db, table, params)
        elif flag_num == 32:
            import flag_32
            try:
                from services.vlc_service import VLCService
                vlc_svc = getattr(self.api, "vlc", None) or VLCService(self.api)
                vlc_svc.ensure_vlc_pol_link(db, table, required_heads=("VLC_DHCD",))
            except Exception as vlc_err:
                print(f"[AUDIT_SERVICE] VLC auto-link for Flag 32 skipped/failed: {vlc_err}")
            settings = self.get_flag_settings(32)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_32.run_analysis(db, table, params)
        elif flag_num == 33:
            import flag_33
            try:
                from services.vlc_service import VLCService
                vlc_svc = getattr(self.api, "vlc", None) or VLCService(self.api)
                vlc_svc.ensure_vlc_pol_link(db, table, required_heads=("VLC_SHCD", "VLC_SEC_MHCD"))
            except Exception as vlc_err:
                print(f"[AUDIT_SERVICE] VLC auto-link for Flag 33 skipped/failed: {vlc_err}")
            settings = self.get_flag_settings(33)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_33.run_analysis(db, table, params)
        elif flag_num == 34:
            import flag_34
            try:
                from services.vlc_service import VLCService
                vlc_svc = getattr(self.api, "vlc", None) or VLCService(self.api)
                vlc_svc.ensure_vlc_pol_link(db, table)
            except Exception as vlc_err:
                print(f"[AUDIT_SERVICE] VLC auto-link for Flag 34 skipped/failed: {vlc_err}")
            settings = self.get_flag_settings(34)
            params = custom_params.copy() if custom_params else {}
            if isinstance(settings, dict) and "fields" in settings:
                for fld in settings["fields"]:
                    k = fld.get("key")
                    v = fld.get("value")
                    if k not in params and v is not None:
                        params[k] = v
            return flag_34.run_analysis(db, table, params)
        elif str(flag_num).startswith("custom_"):
            import custom_rules_manager
            return custom_rules_manager.execute_custom_rule(str(flag_num), db, table)
        elif str(flag_num) == "99" or flag_num == 99:
            return self.get_dashboard_data()
        else:
            return {"error": f"Unknown flag number: {flag_num}"}

    # ── Safe Streaming Pagination (Zero-Copy Cursor Slice) ─────────────────
    def get_flag_page(self, flag_num, view_type="flagged", offset=0, limit=500, search="", sort_by="", sort_desc=False):
        """
        High-performance, cursor-based streaming pagination with server-side search and sorting.
        Slices zero-copy view of DataFrame, preventing IPC buffer exhaustion.
        """
        try:
            flag_id = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
            res = self._current_results.get(flag_id) or self._current_results.get(str(flag_num))
            df = res.get("detail_df" if view_type == "detail" else "flagged_df") if (res and isinstance(res, dict)) else None
            tot_recs = int((res.get("total_detail_rows") if view_type == "detail" else res.get("total_flagged_rows")) or 0) if (res and isinstance(res, dict)) else 0
            
            import merge_logic
            db_path = self._get_active_db_path() or merge_logic.DB_NAME
            use_sqlite = False
            target_tbl = f"flag_{flag_id}_detail" if view_type == "detail" else f"flag_{flag_id}_summary"
            if db_path and os.path.exists(db_path):
                conn_chk = None
                try:
                    conn_chk = sqlite3.connect(db_path, timeout=5.0)
                    row_chk = conn_chk.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (target_tbl,)).fetchone()
                    if row_chk:
                        use_sqlite = (df is None or df.empty or (tot_recs > len(df)))
                except Exception:
                    pass
                finally:
                    if conn_chk is not None:
                        try:
                            conn_chk.close()
                        except Exception:
                            pass

            if use_sqlite or df is None or df.empty:
                if os.path.exists(db_path):
                    try:
                        offset = max(0, int(offset))
                    except (TypeError, ValueError):
                        offset = 0
                    try:
                        limit = max(0, int(limit))
                    except (TypeError, ValueError):
                        limit = 500
                    conn = None
                    try:
                        if view_type == "detail" and self.api and hasattr(self.api, "export") and self.api.export:
                            try:
                                self.api.export._ensure_physical_detail_table(flag_id, db_path)
                            except Exception:
                                pass
                        conn = sqlite3.connect(db_path, timeout=5.0)
                        tbl_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (target_tbl,)).fetchone()
                        if tbl_exists:
                            where_clauses = []
                            params = []
                            col_info = [r[1] for r in conn.execute(f'PRAGMA table_info("{target_tbl}")').fetchall()]
                            if search and str(search).strip():
                                s_term = f"%{str(search).strip().lower()}%"
                                sub_q = [
                                    f'LOWER(CAST("{c.replace(chr(34), chr(34)*2)}" AS TEXT)) LIKE ?'
                                    for c in col_info
                                    if not str(c).startswith("_")
                                    and str(c).lower() not in ("rowid", "srno")
                                    and not any(str(c).lower().endswith(x) for x in ("_amount", "_amt", "amount", "_refund"))
                                ]
                                if sub_q:
                                    where_clauses.append("(" + " OR ".join(sub_q) + ")")
                                    params.extend([s_term] * len(sub_q))
                            where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

                            order_sql = ""
                            if sort_by and sort_by in col_info:
                                direction = "DESC" if sort_desc else "ASC"
                                order_sql = f'ORDER BY "{str(sort_by).replace(chr(34), chr(34)*2)}" {direction}'
                            elif "_sort_rank" in col_info:
                                order_sql = 'ORDER BY "_sort_rank" ASC' + (', "rowid" ASC' if "rowid" in col_info else '')
                            elif "rowid" in col_info:
                                order_sql = 'ORDER BY "rowid" ASC'
                            else:
                                order_sql = ''

                            total_filtered = conn.execute(f'SELECT COUNT(*) FROM "{target_tbl}" {where_sql}', params).fetchone()[0]
                            sliced_df = pd.read_sql_query(f'SELECT * FROM "{target_tbl}" {where_sql} {order_sql} LIMIT {limit} OFFSET {offset}', conn, params=params)
                            rows, cols = clean_df_for_json(sliced_df)
                            return {
                                "status": "success",
                                "flag_num": flag_num,
                                "view_type": view_type,
                                "rows": rows,
                                "columns": cols,
                                "total": total_filtered,
                                "offset": offset,
                                "limit": limit
                            }
                    except Exception:
                        pass
                    finally:
                        if conn is not None:
                            try:
                                conn.close()
                            except Exception:
                                pass
                return {"rows": [], "columns": [], "total": 0, "offset": offset, "limit": limit}

            # Use DuckDB analytical pagination engine with pandas fallback
            try:
                db_mgr = DBManager()
                sliced_df, total_filtered = db_mgr.paginate_dataframe(
                    df, search=search, sort_by=sort_by, sort_desc=sort_desc, offset=offset, limit=limit
                )
                rows, cols = clean_df_for_json(sliced_df)
            except Exception:
                if search and str(search).strip():
                    s = str(search).strip().lower()
                    mask = pd.Series(False, index=df.index)
                    for c in df.columns:
                        if str(c).startswith("_"):
                            continue
                        col_s = df[c]
                        if col_s.dtype == "object" or pd.api.types.is_string_dtype(col_s):
                            mask |= col_s.fillna("").astype(str).str.lower().str.contains(s, regex=False)
                        else:
                            mask |= col_s.astype(str).str.contains(s, regex=False, na=False)
                    df_filtered = df[mask]
                else:
                    df_filtered = df

                if sort_by and sort_by in df_filtered.columns:
                    df_filtered = df_filtered.sort_values(by=sort_by, ascending=not sort_desc, kind="mergesort")

                total_filtered = len(df_filtered)
                rows, cols = clean_df_for_json(df_filtered, offset=offset, limit=limit)

            return {
                "status": "success",
                "flag_num": flag_num,
                "view_type": view_type,
                "rows": rows,
                "columns": cols,
                "total": total_filtered,
                "offset": offset,
                "limit": limit
            }
        except Exception as e:
            return {"error": str(e), "rows": [], "columns": [], "total": 0}

    # ── Detail Rows ───────────────────────────────────────────────────────
    def _get_flag_group_cols(self, flag_num):
        try:
            fn = int(flag_num)
            if fn in (4, 13, 16, 17, 23):
                return ["account", "amount"]
            elif fn == 5:
                return ["account", "date"]
            else:
                return ["account"]
        except Exception:
            return ["account"]

    def _align_detail_df_group_order(self, flagged_df, detail_df, flag_num=0):
        try:
            if flagged_df is None or flagged_df.empty or detail_df is None or detail_df.empty:
                return detail_df
            
            group_targets = self._get_flag_group_cols(flag_num)
            import export_helper
            s_cols = export_helper.resolve_group_cols(flagged_df, group_targets)
            d_cols = export_helper.resolve_group_cols(detail_df, group_targets)
            
            if not s_cols or not d_cols:
                return detail_df

            if "_dup_amt" in detail_df.columns and "Duplicate_Amount" in s_cols and len(d_cols) >= 2:
                d_cols = [d_cols[0], "_dup_amt"]

            def _make_key_series(df_obj, cols):
                if len(cols) == 1:
                    return df_obj[cols[0]].fillna('').astype(str).str.strip()
                return df_obj[cols[0]].fillna('').astype(str).str.strip().str.cat(
                    [df_obj[c].fillna('').astype(str).str.strip() for c in cols[1:]], sep="_"
                )

            s_keys = _make_key_series(flagged_df, s_cols)
            unique_s_keys = s_keys.drop_duplicates().tolist()
            if not unique_s_keys:
                return detail_df

            rank_map = {k: idx for idx, k in enumerate(unique_s_keys)}
            d_keys = _make_key_series(detail_df, d_cols)

            detail_df = detail_df.copy()
            detail_df["_sort_rank"] = d_keys.map(rank_map).fillna(999999).astype(int)

            date_col = next((c for c in detail_df.columns if c.lower().replace(" ", "_") in ("date_of_payment", "payment_date", "date")), None)
            if date_col:
                dt_series = pd.to_datetime(detail_df[date_col], format="%d/%m/%Y", errors="coerce")
                if dt_series.isna().any():
                    dt_series = dt_series.fillna(pd.to_datetime(detail_df[date_col], format="%Y-%m-%d", errors="coerce"))
                if dt_series.isna().any():
                    dt_series = dt_series.fillna(pd.to_datetime(detail_df[date_col], format="mixed", dayfirst=True, errors="coerce"))
                detail_df["_dt_sort"] = dt_series
                detail_df = detail_df.sort_values(by=["_sort_rank", "_dt_sort"], ascending=[True, True], kind="mergesort").drop(columns=["_dt_sort"], errors="ignore").reset_index(drop=True)
            else:
                detail_df = detail_df.sort_values(by=["_sort_rank"], ascending=[True], kind="mergesort").reset_index(drop=True)
            return detail_df
        except Exception as err:
            print(f"Error aligning detail group order: {err}")
            return detail_df

    def _save_flag_dfs_to_sqlite(self, flag_num, flagged_df, detail_df, db_path, expected_total_flagged=None, expected_total_detail=None):
        """
        Fast, zero-disk-bloat persistence for flag analysis results.
        1. Persists summary DataFrame (flag_{flag_num}_summary) via DuckDB or chunked SQLite in < 0.2s.
        2. Instead of duplicating millions of detail rows to disk, creates a lightweight SQLite VIEW
           (flag_{flag_num}_detail) joining ddo_payments directly (0 bytes on disk, 0 RAM, 0.003s).
        """
        if not db_path or not os.path.exists(db_path):
            return

        with self._db_write_lock:
            conn = None
            try:
                summary_table = f"flag_{flag_num}_summary"
                detail_table = f"flag_{flag_num}_detail"
                db_clean = os.path.abspath(db_path).replace("\\", "/")

                # 1. Save or Clear Summary Table (using DuckDB for sub-second, low-memory C++ streaming)
                has_summary = flagged_df is not None and not (hasattr(flagged_df, "empty") and flagged_df.empty)
                if has_summary:
                    # Preserve full pre-written DuckDB output only when the in-memory slice is truncated.
                    # Never skip overwriting when the new run legitimately produced fewer rows (e.g. filters).
                    try:
                        conn_chk = sqlite3.connect(db_path, timeout=5.0)
                        tbl_exists = conn_chk.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (summary_table,)).fetchone()
                        if tbl_exists:
                            existing_cnt = conn_chk.execute(f'SELECT COUNT(*) FROM "{summary_table}"').fetchone()[0]
                            is_truncated_slice = (
                                (expected_total_flagged is not None and expected_total_flagged > len(flagged_df))
                                or (expected_total_flagged is None and len(flagged_df) >= 2500 and existing_cnt > len(flagged_df))
                            )
                            if is_truncated_slice and (expected_total_flagged is None or existing_cnt >= expected_total_flagged):
                                has_summary = False
                        conn_chk.close()
                    except Exception:
                        pass
                elif expected_total_flagged == 0:
                    # Empty filtered result: drop any stale non-empty summary/detail tables so pagination cannot show old rows
                    try:
                        conn_clr = sqlite3.connect(db_path, timeout=15.0)
                        cur_clr = conn_clr.cursor()
                        for tbl in (summary_table, detail_table):
                            row_t = cur_clr.execute("SELECT type FROM sqlite_master WHERE name=?", (tbl,)).fetchone()
                            if row_t:
                                cnt_t = cur_clr.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                                if cnt_t > 0:
                                    cur_clr.execute(f'DROP {row_t[0].upper()} IF EXISTS "{tbl}"')
                        conn_clr.commit()
                        conn_clr.close()
                    except Exception:
                        pass

                acc_col = None
                if has_summary:
                    acc_col = next((c for c in flagged_df.columns if any(k in str(c).lower().replace("_", "").replace(" ", "") for k in ["accountnumber", "accountno", "accnumber", "account", "acc"])), None)
                    saved_via_duck = False
                    try:
                        import duckdb
                        import hardware_config
                        con = duckdb.connect()
                        hardware_config.configure_duckdb_connection(con)
                        con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")
                        con.register("_df_sum", flagged_df)
                        con.execute(f'CREATE OR REPLACE TABLE sqldb."{summary_table}" AS SELECT * FROM _df_sum;')
                        con.close()
                        saved_via_duck = True
                    except Exception:
                        pass

                    if not saved_via_duck:
                        conn_fallback = sqlite3.connect(db_path, timeout=30.0)
                        flagged_df.to_sql(summary_table, conn_fallback, if_exists="replace", index=False, chunksize=10000)
                        conn_fallback.close()

                    # Create index on summary account column
                    if acc_col:
                        try:
                            conn_idx = sqlite3.connect(db_path, timeout=30.0)
                            conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{summary_table}_acc" ON "{summary_table}"("{acc_col}")')
                            conn_idx.close()
                        except Exception:
                            pass

                # 2. Persist Detail Table: Save real detail records into SQLite
                if detail_df is not None and not (hasattr(detail_df, "empty") and detail_df.empty):
                    conn = sqlite3.connect(db_path, timeout=30.0)
                    cursor = conn.cursor()
                    # Safely drop any existing physical table or view for detail
                    row = cursor.execute("SELECT type FROM sqlite_master WHERE name=?", (detail_table,)).fetchone()
                    if row:
                        cursor.execute(f'DROP {row[0].upper()} IF EXISTS "{detail_table}"')
                    conn.commit()
                    cursor.close()
                    conn.close()
                    conn = None

                    saved_det_duck = False
                    try:
                        import duckdb
                        import hardware_config
                        con = duckdb.connect()
                        hardware_config.configure_duckdb_connection(con)
                        con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")
                        con.register("_df_det", detail_df)
                        order_insert = 'ORDER BY "_sort_rank" ASC' if "_sort_rank" in detail_df.columns else ''
                        con.execute(f'CREATE OR REPLACE TABLE sqldb."{detail_table}" AS SELECT * FROM _df_det {order_insert};')
                        con.close()
                        saved_det_duck = True
                    except Exception as ed:
                        print(f"[AuditService] DuckDB detail persistence fallback: {ed}")

                    if not saved_det_duck:
                        conn2 = sqlite3.connect(db_path, timeout=30.0)
                        detail_df.to_sql(detail_table, conn2, if_exists="replace", index=False, chunksize=10000)
                        conn2.close()

                    # Create index on detail table rank, account and group columns in a single connection
                    try:
                        conn_idx = sqlite3.connect(db_path, timeout=30.0)
                        if "_sort_rank" in detail_df.columns:
                            conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{detail_table}_rank" ON "{detail_table}"("_sort_rank")')
                        det_acc_col = next((c for c in detail_df.columns if any(k in str(c).lower().replace("_", "").replace(" ", "") for k in ["accountnumber", "accountno", "accnumber", "account", "acc"])), None)
                        if det_acc_col:
                            conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{detail_table}_acc" ON "{detail_table}"("{det_acc_col}")')
                        det_grp_col = next((c for c in detail_df.columns if "group" in str(c).lower()), None)
                        if det_grp_col and det_grp_col != det_acc_col:
                            conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{detail_table}_grp" ON "{detail_table}"("{det_grp_col}")')
                        conn_idx.close()
                    except Exception:
                        pass
                elif (detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and flag_num == 3:
                    try:
                        import merge_logic
                        conn_v = sqlite3.connect(db_path, timeout=30.0)
                        cur_v = conn_v.cursor()
                        view_exists = cur_v.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name='flag_3_detail'").fetchone()
                        if not view_exists:
                            import exclusion_helper
                            norm_acc_sql = exclusion_helper.sqlite_clean_acc_expr(f't."{acc_col or "Account_Number"}"')
                            cur_v.execute(f'''
                                CREATE VIEW "flag_3_detail" AS
                                SELECT t.rowid AS rowid, t.*
                                FROM "{merge_logic.TABLE_NAME}" t
                                JOIN "flag_3_summary" s ON {norm_acc_sql} = s."Account Number";
                            ''')
                            conn_v.commit()
                        conn_v.close()
                    except Exception:
                        pass
            except Exception as e:
                print(f"[AuditService] Error persisting flag {flag_num} DataFrames to SQLite: {e}")
            finally:
                if conn:
                    try: conn.close()
                    except Exception: pass

    def _prune_vlc_cols_if_needed(self, df, flag_id):
        if df is None or df.empty:
            return df
        fn = int(flag_id) if str(flag_id).isdigit() else 0
        is_vlc_check = fn in (18, 19, 20, 32, 33, 34)
        if not is_vlc_check:
            vlc_cols = [c for c in df.columns if str(c).upper().startswith("VLC_") or str(c).upper() in ("DHCD", "SHCD", "GNCD", "GHCD", "SDCD")]
            if vlc_cols:
                return df.drop(columns=vlc_cols, errors="ignore")
        return df

    def _save_flag_detail_to_sqlite(self, flag_num, detail_df, db_path):
        """Backward-compatible wrapper."""
        self._save_flag_dfs_to_sqlite(flag_num, None, detail_df, db_path)

    def _filter_detail_dataframe(self, full_df, checked_set, flag_num=0, group_col=None):
        if full_df is None or full_df.empty or not checked_set:
            return full_df

        acc_col = None
        if group_col:
            g_clean = group_col.lower().replace("_", "").replace(" ", "")
            for col in full_df.columns:
                if col.lower().replace("_", "").replace(" ", "") == g_clean:
                    acc_col = col
                    break
        if not acc_col:
            is_group_format = any(str(x).lower().startswith("group") for x in checked_set)
            if is_group_format:
                acc_col = next((col for col in full_df.columns if "group" in col.lower()), None)
        if not acc_col:
            acc_col = find_group_column(full_df.columns)
        if not acc_col:
            return full_df

        fn = int(flag_num) if str(flag_num).isdigit() else 0
        has_compound = (fn in (4, 13, 16, 23)) and any("_" in str(x) for x in checked_set)
        amt_col = "_dup_amt" if "_dup_amt" in full_df.columns else next((c for c in full_df.columns if "amount" in str(c).lower() or "amt" in str(c).lower()), None)

        def _norm_acc_val(val):
            s = str(val if val is not None else "").strip()
            s = re.sub(r"[\s\-]+", "", s)
            s = re.sub(r"\.0+$", "", s)
            return s

        if has_compound and amt_col:
            def _norm_amt(val):
                if pd.isnull(val):
                    return ""
                try:
                    clean = str(val).replace(",", "").replace("₹", "").strip()
                    f = float(clean)
                    return str(int(f)) if f.is_integer() else f"{round(f, 2):.2f}"
                except Exception:
                    return str(val).strip()

            s_acc = full_df[acc_col].map(_norm_acc_val).str.lstrip("0")
            s_amt = full_df[amt_col].apply(_norm_amt)
            compound_series = s_acc + "_" + s_amt

            norm_checked_compound = set()
            norm_checked_plain = set()
            for x in checked_set:
                parts = str(x).strip().split("_", 1)
                if len(parts) == 2:
                    a_part = _norm_acc_val(parts[0]).lstrip("0")
                    m_part = _norm_amt(parts[1])
                    norm_checked_compound.add(f"{a_part}_{m_part}")
                else:
                    norm_checked_plain.add(_norm_acc_val(x).lstrip("0"))

            mask = pd.Series(False, index=full_df.index)
            if norm_checked_compound:
                mask |= compound_series.isin(norm_checked_compound)
            if norm_checked_plain:
                mask |= s_acc.isin(norm_checked_plain)
            return full_df[mask].copy()
        else:
            s_acc = full_df[acc_col].map(_norm_acc_val)
            s_acc_lstrip = s_acc.str.lstrip("0")
            norm_checked = {_norm_acc_val(x) for x in checked_set}
            norm_checked_lstrip = {_norm_acc_val(x).lstrip("0") for x in checked_set}
            mask = s_acc.isin(norm_checked) | s_acc_lstrip.isin(norm_checked_lstrip)
            return full_df[mask].copy()

    def get_flag_detail_rows(self, flag_num, offset=0, limit=2500, checked_accounts=None, group_col=None):
        flag_id = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
        res = self._current_results.get(flag_id)
        if res is None:
            res = self._current_results.get(str(flag_num))

        checked_set = set(str(x).strip() for x in checked_accounts if str(x).strip()) if checked_accounts else None

        import settings_manager
        f_cfg = settings_manager.get_flag_settings(flag_id) or {}
        f_bt = str(f_cfg.get("filter_bill_type") or f_cfg.get("bill_type") or "").strip().upper()
        if f_bt == "ALL": f_bt = ""
        f_excl_bts = f_cfg.get("exclude_bill_types") or ""
        if isinstance(f_excl_bts, str):
            f_excl_list = [x.strip().upper() for x in f_excl_bts.split(",") if x.strip()]
        else:
            f_excl_list = [str(x).strip().upper() for x in f_excl_bts if str(x).strip()]

        def _apply_bt_filter(df_in):
            if df_in is None or df_in.empty or not (f_bt or f_excl_list):
                return df_in
            bt_c = next((c for c in df_in.columns if "bill_type" in str(c).lower() or "bill type" in str(c).lower()), None)
            if not bt_c:
                return df_in
            m = pd.Series(True, index=df_in.index)
            if f_bt:
                m &= df_in[bt_c].astype(str).str.upper().str.contains(f_bt, na=False)
            if f_excl_list:
                for eb in f_excl_list:
                    m &= ~df_in[bt_c].astype(str).str.upper().str.contains(eb, na=False)
            return df_in[m].copy()

        detail_df = None
        # Tier 1: In-memory cached results
        if res and isinstance(res, dict):
            full_df = res.get("full_detail_df")
            if full_df is None or (hasattr(full_df, "empty") and full_df.empty):
                full_df = res.get("detail_df")
            if full_df is None or (hasattr(full_df, "empty") and full_df.empty):
                full_df = res.get("raw_flagged_df")

            # NOTE: Never fall back to flagged_df (which is the summary table) for detail view!
            if full_df is not None and not (hasattr(full_df, "empty") and full_df.empty):
                if res.get("full_detail_df") is None:
                    res["full_detail_df"] = full_df
                if not checked_set:
                    detail_df = _apply_bt_filter(full_df)
                else:
                    detail_df = _apply_bt_filter(self._filter_detail_dataframe(full_df, checked_set, flag_id, group_col))

        # Tier 2 Fallback: Check active SQLite payments.db for cached flag_{flag_num}_detail table
        import merge_logic
        db_path = self._get_active_db_path() or merge_logic.DB_NAME
        if (detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and os.path.exists(db_path):
            try:
                if self.api and hasattr(self.api, "export") and self.api.export:
                    try:
                        self.api.export._ensure_physical_detail_table(flag_id, db_path)
                    except Exception:
                        pass
                conn = sqlite3.connect(db_path, timeout=10.0)
                detail_table = f"flag_{flag_num}_detail"
                table_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (detail_table,)).fetchone()
                if table_exists:
                    if checked_set:
                        cols = [col[1] for col in conn.execute(f'PRAGMA table_info("{detail_table}")').fetchall()]
                        target_col = None
                        if group_col:
                            g_clean = group_col.lower().replace("_", "").replace(" ", "")
                            target_col = next((col for col in cols if col.lower().replace("_", "").replace(" ", "") == g_clean), None)
                        if not target_col:
                            is_group_format = any(str(x).lower().startswith("group") for x in checked_set)
                            if is_group_format:
                                target_col = next((col for col in cols if "group" in col.lower()), None)
                        if not target_col:
                            target_col = next((col for col in cols if any(k in col.lower().replace("_", "").replace(" ", "") for k in ["accountnumber", "accountno", "accnumber", "account", "acc"])), None)
                        if not target_col:
                            target_col = next((col for col in cols if "voucher" in col.lower() or "vch" in col.lower()), None)
                        
                        if target_col:
                            is_acc_col = any(k in target_col.lower().replace("_", "").replace(" ", "") for k in ["accountnumber", "accountno", "accnumber", "account", "acc"])
                            is_compound_flag = (int(flag_num) in (4, 13, 16, 23)) if str(flag_num).isdigit() else False
                            if is_compound_flag and is_acc_col:
                                base_vals = list(set(str(x).strip().split("_")[0] for x in checked_set if str(x).strip()))
                            else:
                                base_vals = list(set(str(x).strip() for x in checked_set if str(x).strip()))

                            chunk_size = 450 if is_acc_col else 900
                            dfs = []
                            norm_acc_sql = None
                            if is_acc_col:
                                try:
                                    from exclusion_helper import sqlite_clean_acc_expr
                                    norm_acc_sql = sqlite_clean_acc_expr(f'"{target_col}"')
                                except Exception:
                                    norm_acc_sql = None
                            for i in range(0, len(base_vals), chunk_size):
                                chunk = base_vals[i:i + chunk_size]
                                placeholders = ",".join(["?"] * len(chunk))
                                if norm_acc_sql:
                                    clean_chunk = list(dict.fromkeys(
                                        re.sub(r"\.0+$", "", re.sub(r"[\s\-]+", "", str(v).strip()))
                                        for v in chunk if str(v).strip()
                                    ))
                                    ph_norm = ",".join(["?"] * len(clean_chunk))
                                    sql_q = f'SELECT * FROM "{detail_table}" WHERE "{target_col}" IN ({placeholders}) OR {norm_acc_sql} IN ({ph_norm})'
                                    q_params = chunk + clean_chunk
                                else:
                                    sql_q = f'SELECT * FROM "{detail_table}" WHERE "{target_col}" IN ({placeholders})'
                                    q_params = chunk
                                chunk_df = pd.read_sql_query(sql_q, conn, params=q_params)
                                if not chunk_df.empty:
                                    dfs.append(chunk_df)
                            conn.close()
                            if dfs:
                                raw_detail_df = pd.concat(dfs, ignore_index=True)
                                detail_df = _apply_bt_filter(self._filter_detail_dataframe(raw_detail_df, checked_set, flag_id, group_col))
                            else:
                                detail_df = pd.DataFrame()
                            total_cnt = len(detail_df)
                            rows, cols_res = clean_df_for_json(detail_df, offset=offset, limit=limit)
                            return {"rows": rows, "columns": cols_res, "total_rows": total_cnt, "offset": offset, "limit": limit}
                        else:
                            full_tbl_df = pd.read_sql_query(f'SELECT * FROM "{detail_table}"', conn)
                            conn.close()
                            detail_df = _apply_bt_filter(self._filter_detail_dataframe(full_tbl_df, checked_set, flag_id, group_col))
                            total_cnt = len(detail_df)
                            rows, cols_res = clean_df_for_json(detail_df, offset=offset, limit=limit)
                            return {"rows": rows, "columns": cols_res, "total_rows": total_cnt, "offset": offset, "limit": limit}
                    else:
                        col_names = [col[1] for col in conn.execute(f'PRAGMA table_info("{detail_table}")').fetchall()]
                        c_bt = next((c for c in col_names if "bill_type" in str(c).lower() or "bill type" in str(c).lower()), None)
                        where_clauses = []
                        params = []
                        if c_bt and f_bt:
                            where_clauses.append(f'upper(CAST("{c_bt}" AS TEXT)) LIKE ?')
                            params.append(f'%{f_bt}%')
                        if c_bt and f_excl_list:
                            for eb in f_excl_list:
                                where_clauses.append(f'upper(CAST("{c_bt}" AS TEXT)) NOT LIKE ?')
                                params.append(f'%{eb}%')
                        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

                        cnt_res = conn.execute(f'SELECT count(*) FROM "{detail_table}" {where_sql}', params).fetchone()
                        total_rows = int(cnt_res[0]) if cnt_res else 0
                        order_clause = ' ORDER BY "_sum_rank" ASC' if "_sum_rank" in col_names else ""
                        page_df = pd.read_sql_query(f'SELECT * FROM "{detail_table}" {where_sql} {order_clause} LIMIT {limit} OFFSET {offset}', conn, params=params)
                        conn.close()
                        rows, cols_res = clean_df_for_json(page_df, offset=0, limit=limit)
                        return {
                            "rows": rows,
                            "columns": cols_res,
                            "total_rows": total_rows,
                            "offset": offset,
                            "limit": limit,
                        }
                else:
                    conn.close()
            except Exception as e:
                print(f"Error querying SQLite flag detail table: {e}")

        # Tier 3 Fallback: Reconstruct from ddo_payments table using flagged accounts or checked_accounts
        if (detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty)) and os.path.exists(db_path):
            try:
                conn = sqlite3.connect(db_path, timeout=10.0)
                tbl_exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (merge_logic.TABLE_NAME,)
                ).fetchone()
                if tbl_exists:
                    target_accs = None
                    if checked_set:
                        target_accs = list(checked_set)
                    elif res and isinstance(res, dict) and res.get("flagged"):
                        flagged_list = res.get("flagged")
                        if isinstance(flagged_list, list) and len(flagged_list) > 0:
                            acc_key = find_group_column(list(flagged_list[0].keys()))
                            if acc_key:
                                target_accs = list(set(str(r[acc_key]).strip() for r in flagged_list if r.get(acc_key)))

                    if target_accs:
                        from services.common import get_intrinsic_bill_type_sql
                        cols = [c[1] for c in conn.execute(f"PRAGMA table_info({merge_logic.TABLE_NAME})").fetchall()]
                        acc_col = find_group_column(cols) or "Account_Number"
                        bt_col = next((c for c in cols if c.lower().replace(" ", "_") in ("bill_type", "billtype", "type_of_bill", "bill_category")), None)
                        bt_clause = get_intrinsic_bill_type_sql(flag_id, bt_col, alias="")
                        chunk_size = 900
                        dfs = []
                        for i in range(0, len(target_accs), chunk_size):
                            chunk = target_accs[i:i + chunk_size]
                            placeholders = ",".join(["?"] * len(chunk))
                            chunk_df = pd.read_sql_query(
                                f'SELECT * FROM "{merge_logic.TABLE_NAME}" WHERE "{acc_col}" IN ({placeholders}) {bt_clause}',
                                conn,
                                params=chunk
                            )
                            if not chunk_df.empty:
                                dfs.append(chunk_df)
                        if dfs:
                            detail_df = _apply_bt_filter(pd.concat(dfs, ignore_index=True))
                conn.close()
            except Exception as e:
                print(f"Error reconstructing detail rows from ddo_payments: {e}")

        detail_df = _apply_bt_filter(detail_df)
        if detail_df is None or (hasattr(detail_df, "empty") and detail_df.empty):
            return {"rows": [], "columns": [], "total_rows": 0, "offset": offset, "limit": limit}

        total_rows = len(detail_df)
        rows, cols = clean_df_for_json(detail_df, offset=offset, limit=limit)
        return {
            "rows": rows,
            "columns": cols,
            "total_rows": total_rows,
            "offset": offset,
            "limit": limit
        }

    def get_flag_more_rows(self, flag_num, view_type="flagged", offset=2500, limit=2500):
        flag_id = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
        offset = int(offset)
        limit = int(limit)

        if view_type == "detail":
            return self.get_flag_detail_rows(flag_id, offset=offset, limit=limit)

        res = self._current_results.get(flag_id)
        if res is None:
            res = self._current_results.get(str(flag_num))
        df = res.get("flagged_df") if (res and isinstance(res, dict)) else None
        tot_recs = int((res.get("total_flagged_rows") or 0)) if (res and isinstance(res, dict)) else 0

        import merge_logic
        db_path = self._get_active_db_path() or merge_logic.DB_NAME

        # Tier 2 Fallback: Check SQLite payments.db for cached flag_{flag_num}_summary table
        use_sqlite = (df is None or (hasattr(df, "empty") and df.empty) or (offset >= len(df)) or (tot_recs > len(df)))
        if use_sqlite and os.path.exists(db_path):
            try:
                table_name = f"flag_{flag_num}_summary"
                conn = sqlite3.connect(db_path, timeout=10.0)
                tbl_exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (table_name,)
                ).fetchone()
                if tbl_exists:
                    count_row = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()
                    total_rows = count_row[0] if count_row else 0
                    chunk_df = pd.read_sql_query(f'SELECT * FROM "{table_name}" LIMIT {limit} OFFSET {offset}', conn)
                    conn.close()
                    rows, cols = clean_df_for_json(chunk_df)
                    return {"rows": rows, "columns": cols, "total_rows": total_rows, "offset": offset, "limit": limit}
                conn.close()
            except Exception as e:
                print(f"Error querying SQLite flag summary table: {e}")

        # Tier 3 Fallback: Recompute on demand if missing from memory and SQLite
        if (df is None or (hasattr(df, "empty") and df.empty)) and db_path and os.path.exists(db_path):
            try:
                comp_res = self._run_flag_function(flag_num, db_path, merge_logic.TABLE_NAME)
                if comp_res and not comp_res.get("error"):
                    df = comp_res.get("flagged_df")
                    self._current_results[flag_num] = comp_res
            except Exception as e:
                print(f"Error computing flag {flag_num} summary on demand: {e}")

        if df is None or (hasattr(df, "empty") and df.empty):
            return {"rows": [], "columns": [], "total_rows": 0, "offset": offset, "limit": limit}

        total_rows = len(df)
        rows, cols = clean_df_for_json(df, offset=offset, limit=limit)
        return {"rows": rows, "columns": cols, "total_rows": total_rows, "offset": offset, "limit": limit}

    # ── Dashboard ─────────────────────────────────────────────────────────
    def get_dashboard_data(self):
        try:
            import merge_logic
            import re

            db_path = self._get_active_db_path() or getattr(merge_logic, 'DB_NAME', r'POL Analyser/payments.db')
            table_name = getattr(merge_logic, 'TABLE_NAME', 'ddo_payments')

            # Fast direct query path if database exists
            if os.path.exists(db_path):
                try:
                    conn = sqlite3.connect(db_path, timeout=30.0)
                    cur = conn.cursor()
                    cur.execute(f"PRAGMA table_info({table_name})")
                    cols = [r[1] for r in cur.fetchall()]
                    conn.close()

                    if cols:
                        norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in cols}
                        amt_col = next((norm[c] for c in ["amount_paid", "amountpaid", "amount", "amt_paid"] if c in norm), None)
                        acc_col = next((norm[c] for c in ["account_number", "accountnumber", "account_no", "acc_no"] if c in norm), None)
                        bt_col = next((norm[c] for c in ["bill_type", "billtype", "bill_category"] if c in norm), None)
                        date_col = next((norm[c] for c in ["date_of_payment", "dateofpayment", "payment_date", "date"] if c in norm), None)
                        ddo_col = next((norm[c] for c in ["vlc_ddo_cd", "ddo_code", "ddo", "source_file"] if c in norm), None)

                        if amt_col:
                            duckdb_success = False
                            total_amount, total_trans, unique_accs, unique_ddos = 0.0, 0, 0, 0
                            bar_rows, pie_rows, daily_rows = [], [], []

                            try:
                                import duckdb
                                con = duckdb.connect()
                                db_clean = os.path.abspath(db_path).replace('\\', '/')
                                try:
                                    import hardware_config
                                    hardware_config.configure_duckdb_connection(con)
                                    con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")

                                    acc_expr = f"APPROX_COUNT_DISTINCT({acc_col})" if acc_col else "0"
                                    ddo_expr = f"APPROX_COUNT_DISTINCT({ddo_col})" if ddo_col else "1"
                                    kpi_row = con.execute(f"""
                                        SELECT COALESCE(SUM({amt_col}), 0.0), COUNT(*), {acc_expr}, {ddo_expr}
                                        FROM sqldb.{table_name}
                                    """).fetchone()

                                    total_amount = float(kpi_row[0] or 0.0)
                                    total_trans = int(kpi_row[1] or 0)
                                    unique_accs = int(kpi_row[2] or 0)
                                    unique_ddos = int(kpi_row[3] or 0)

                                    if ddo_col:
                                        bar_rows = con.execute(f"""
                                            SELECT {ddo_col}, SUM({amt_col}) as total
                                            FROM sqldb.{table_name}
                                            WHERE {ddo_col} IS NOT NULL AND CAST({ddo_col} AS VARCHAR) != '' AND CAST({ddo_col} AS VARCHAR) != 'None'
                                            GROUP BY {ddo_col}
                                            ORDER BY total DESC
                                            LIMIT 5
                                        """).fetchall()

                                    if bt_col:
                                        pie_rows = con.execute(f"""
                                            SELECT {bt_col}, SUM({amt_col}) as total
                                            FROM sqldb.{table_name}
                                            WHERE {bt_col} IS NOT NULL AND CAST({bt_col} AS VARCHAR) != '' AND CAST({bt_col} AS VARCHAR) != 'None'
                                            GROUP BY {bt_col}
                                            ORDER BY total DESC
                                            LIMIT 6
                                        """).fetchall()

                                    if date_col:
                                        daily_rows = con.execute(f"""
                                            SELECT 
                                                substr({date_col}, 7, 4) || '-' || substr({date_col}, 4, 2) || '-' || substr({date_col}, 1, 2) as iso_date,
                                                {date_col},
                                                SUM({amt_col}) as total
                                            FROM sqldb.{table_name}
                                            WHERE length({date_col}) = 10 AND substr({date_col}, 3, 1) = '/' AND substr({date_col}, 6, 1) = '/'
                                            GROUP BY iso_date, {date_col}
                                            ORDER BY iso_date DESC
                                            LIMIT 30
                                        """).fetchall()

                                    duckdb_success = True
                                finally:
                                    try:
                                        con.close()
                                    except Exception:
                                        pass
                                    con = None
                            except Exception:
                                duckdb_success = False

                            if not duckdb_success:
                                conn = sqlite3.connect(db_path, timeout=30.0)
                                cur = conn.cursor()
                                acc_expr = f"COUNT(DISTINCT {acc_col})" if acc_col else "0"
                                ddo_expr = f"COUNT(DISTINCT {ddo_col})" if ddo_col else "1"
                                cur.execute(f"SELECT COALESCE(SUM({amt_col}), 0.0), COUNT(*), {acc_expr}, {ddo_expr} FROM {table_name}")
                                row = cur.fetchone()
                                total_amount = float(row[0] or 0.0)
                                total_trans = int(row[1] or 0)
                                unique_accs = int(row[2] or 0)
                                unique_ddos = int(row[3] or 0)

                                if ddo_col:
                                    cur.execute(f"""
                                        SELECT {ddo_col}, SUM({amt_col}) as total
                                        FROM {table_name}
                                        WHERE {ddo_col} IS NOT NULL AND {ddo_col} != '' AND {ddo_col} != 'None'
                                        GROUP BY {ddo_col}
                                        ORDER BY total DESC
                                        LIMIT 5
                                    """)
                                    bar_rows = cur.fetchall()

                                if bt_col:
                                    cur.execute(f"""
                                        SELECT {bt_col}, SUM({amt_col}) as total
                                        FROM {table_name}
                                        WHERE {bt_col} IS NOT NULL AND {bt_col} != '' AND {bt_col} != 'None'
                                        GROUP BY {bt_col}
                                        ORDER BY total DESC
                                        LIMIT 6
                                    """)
                                    pie_rows = cur.fetchall()

                                if date_col:
                                    cur.execute(f"""
                                        SELECT 
                                            substr({date_col}, 7, 4) || '-' || substr({date_col}, 4, 2) || '-' || substr({date_col}, 1, 2) as iso_date,
                                            {date_col},
                                            SUM({amt_col}) as total
                                        FROM {table_name}
                                        WHERE length({date_col}) = 10 AND substr({date_col}, 3, 1) = '/' AND substr({date_col}, 6, 1) = '/'
                                        GROUP BY iso_date, {date_col}
                                        ORDER BY iso_date DESC
                                        LIMIT 30
                                    """)
                                    daily_rows = cur.fetchall()

                                conn.close()

                            # Clean Bar Labels
                            bar_labels = []
                            bar_values = []
                            for d_val, t_val in bar_rows:
                                d_str = str(d_val).strip()
                                m = re.search(r'(\d{7,10})', d_str)
                                if m:
                                    label = f"DDO {m.group(1)}"
                                elif d_str.endswith('.xlsx') or d_str.endswith('.csv'):
                                    label = os.path.splitext(os.path.basename(d_str))[0]
                                else:
                                    label = d_str
                                bar_labels.append(label)
                                bar_values.append(float(t_val))

                            # Clean Pie Labels
                            pie_labels = []
                            pie_values = []
                            for b_val, t_val in pie_rows:
                                b_str = str(b_val).strip()
                                if b_str and b_str.lower() != 'none':
                                    pie_labels.append(b_str)
                                    pie_values.append(float(t_val))

                            # Clean Daily Trend Data (chronological order)
                            daily_rows.reverse()
                            line_labels = []
                            line_values = []
                            for iso_d, orig_d, t_val in daily_rows:
                                line_labels.append(str(orig_d))
                                line_values.append(float(t_val))

                            total_amount_fmt = merge_logic.format_indian_currency(total_amount)

                            return clean_nans({
                                "total_amount": total_amount,
                                "total_transactions": total_trans,
                                "unique_accounts": unique_accs,
                                "kpis": {
                                    "total_amount": total_amount,
                                    "total_amount_formatted": f"₹{total_amount_fmt}",
                                    "total_transactions": total_trans,
                                    "unique_accounts": unique_accs,
                                    "unique_ddos": unique_ddos
                                },
                                "bar": {
                                    "labels": bar_labels,
                                    "values": bar_values
                                },
                                "pie": {
                                    "labels": pie_labels,
                                    "values": pie_values
                                },
                                "line": {
                                    "labels": line_labels,
                                    "values": line_values
                                }
                            })
                except Exception as edb:
                    print(f"Direct DB query failed for dashboard, falling back to cached DataFrame: {edb}")

            # Fallback to cached DataFrame
            df = merge_logic.get_cached_df(self._get_active_db_path(), merge_logic.TABLE_NAME, apply_exclusions=False)
            if df is None or df.empty:
                return {"error": "No data loaded"}

            norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df.columns}
            amt_col = next((norm[c] for c in ["amount_paid", "amountpaid", "amount", "amt_paid"] if c in norm), None)
            acc_col = next((norm[c] for c in ["account_number", "accountnumber", "account_no", "acc_no"] if c in norm), None)
            bt_col = next((norm[c] for c in ["bill_type", "billtype", "bill_category"] if c in norm), None)
            date_col = next((norm[c] for c in ["date_of_payment", "dateofpayment", "payment_date", "date"] if c in norm), None)
            source_col = next((norm[c] for c in ["vlc_ddo_cd", "ddo_code", "ddo", "source_file", "sourcefile"] if c in norm), None)

            total_amount = float(df[amt_col].sum()) if amt_col else 0.0
            total_transactions = int(len(df))
            unique_accounts = int(df[acc_col].nunique()) if acc_col else 0
            unique_ddos = int(df[source_col].nunique()) if source_col else 1

            total_amount_fmt = merge_logic.format_indian_currency(total_amount)

            bar_labels = []
            bar_values = []
            if source_col and amt_col:
                top_ddos = df.groupby(source_col)[amt_col].sum().nlargest(5)
                for k, v in top_ddos.items():
                    k_str = str(k).strip()
                    m = re.search(r'(\d{7,10})', k_str)
                    label = f"DDO {m.group(1)}" if m else (os.path.splitext(os.path.basename(k_str))[0] if '.' in k_str else k_str)
                    bar_labels.append(label)
                    bar_values.append(float(v))

            pie_labels = []
            pie_values = []
            if bt_col and amt_col:
                top_bts = df.groupby(bt_col)[amt_col].sum().nlargest(6)
                pie_labels = [str(k) for k in top_bts.index if str(k).lower() != 'none' and str(k).strip()]
                pie_values = [float(top_bts[k]) for k in pie_labels]

            line_labels = []
            line_values = []
            if date_col and amt_col:
                try:
                    df_dates = df.dropna(subset=[date_col]).copy()
                    df_dates['_dt'] = pd.to_datetime(df_dates[date_col], format='%d/%m/%Y', errors='coerce')
                    daily = df_dates.dropna(subset=['_dt']).groupby('_dt')[amt_col].sum().sort_index()
                    if len(daily) > 30:
                        daily = daily.iloc[-30:]
                    line_labels = [d.strftime('%d/%m/%Y') for d in daily.index]
                    line_values = [float(v) for v in daily.values]
                except Exception:
                    daily = df.groupby(date_col)[amt_col].sum()
                    if len(daily) > 25:
                        daily = daily.iloc[-25:]
                    line_labels = [str(k) for k in daily.index]
                    line_values = [float(v) for v in daily.values]

            return clean_nans({
                "total_amount": total_amount,
                "total_transactions": total_transactions,
                "unique_accounts": unique_accounts,
                "kpis": {
                    "total_amount": total_amount,
                    "total_amount_formatted": f"₹{total_amount_fmt}",
                    "total_transactions": total_transactions,
                    "unique_accounts": unique_accounts,
                    "unique_ddos": unique_ddos
                },
                "bar": {
                    "labels": bar_labels,
                    "values": bar_values
                },
                "pie": {
                    "labels": pie_labels,
                    "values": pie_values
                },
                "line": {
                    "labels": line_labels,
                    "values": line_values
                }
            })
        except Exception as e:
            return {"error": str(e)}

    # ── Flag Settings ─────────────────────────────────────────────────────
    def get_flag_settings(self, flag_num):
        flag_num = int(flag_num)
        try:
            from services.common import ANALYSER_DIR, ensure_app_paths
            ensure_app_paths([ANALYSER_DIR])
            import settings_manager
            key = f"flag_{flag_num}"
            field_defs = self._get_flag_field_definitions(flag_num)
            fields = []
            for fd in field_defs:
                val = settings_manager.get_setting(key, fd["key"])
                fd["value"] = val if val is not None else fd.get("default", "")
                fields.append(fd)
            kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
            enabled = settings_manager.get_setting("global_exclusions", "enabled")
            if not isinstance(enabled, bool):
                enabled = True
            return {
                "fields": fields,
                "global_exclusion_count": len(kws),
                "global_exclusions_enabled": enabled
            }
        except Exception as e:
            return {"fields": [], "error": str(e)}

    def _get_major_head_options(self):
        if hasattr(self, "_cached_major_heads") and self._cached_major_heads:
            return self._cached_major_heads
        m_heads = [
            "2013", "2014", "2015", "2029", "2039", "2040", "2049", "2052", "2053", "2054", "2055",
            "2059", "2070", "2202", "2203", "2204", "2205", "2210", "2211", "2215", "2216", "2217",
            "2225", "2230", "2235", "2245", "2401", "2402", "2403", "2406", "2501", "2515", "2700",
            "2701", "2702", "2801", "2851", "3054", "3451", "3452", "3454", "3456", "3604", "4059",
            "4202", "4210", "4217", "4225", "4406", "4515", "4701", "4702", "4711", "5054", "8000",
            "8009", "8443", "8658"
        ]
        self._cached_major_heads = [{"label": mh, "value": mh} for mh in m_heads]
        return self._cached_major_heads

    def _get_flag_field_definitions(self, flag_num):
        mh_options = self._get_major_head_options()
        fn = int(flag_num) if str(flag_num).isdigit() else str(flag_num)

        standard_bill_types = [
            "1-st Pymnt", "Advnc76", "Advnc76B", "Arrear Before 2006", "CCD Refund",
            "CVP Bill", "DCRG Bill", "DPF/GPF", "FVC Bill", "GSTRefundWorks", "Grant",
            "Lapse", "MPTC 66", "Medical", "Pay Bill", "Pay Bill/Arrear", "Pension",
            "Refund", "RefundGST", "Scholarship", "TA Bill", "WorkID", "वेतन बिल"
        ]
        bt_options = [{"label": "All", "value": ""}] + [{"label": bt, "value": bt} for bt in standard_bill_types]

        if fn == 4:
            base_fields = [
                {"key": "min_amount", "label": "Minimum Amount (₹)", "type": "text", "default": "0"},
                {"key": "amount_deviation", "label": "Duplicate Amount Deviation Tolerance (%)", "type": "slider", "min": 0.0, "max": 5.0, "step": 0.1, "default": 0.0},
                {"key": "parallel_workers", "label": "Parallel Checking Threads", "type": "number", "min": 1, "max": 16, "default": 4},
                {"key": "major_heads", "label": "Filter by Major Head (Multi-Select)", "type": "multi_select", "options": mh_options, "default": []},
                {"key": "bill_type", "label": "Filter by Bill Type", "type": "select", "options": bt_options, "default": ""},
                {"key": "exclude_bill_types", "label": "Exclude Bill Types", "type": "bill_type_tags", "default": "", "placeholder": "e.g. Grant, MPTC 66, Works"}
            ]
        else:
            defs = {
                1:  [
                    {"key": "similarity_threshold", "label": "Name Similarity Threshold", "type": "slider", "min": 0.5, "max": 1.0, "step": 0.05, "default": 0.85},
                    {"key": "honorific_keywords", "label": "Ignored Honorific Keywords (comma-separated)", "type": "text", "default": "sri, shri, shree, sh, smt, dr, ku, kumari"}
                ],
                2:  [{"key": "min_party_codes", "label": "Min. Party Codes per Account", "type": "number", "min": 2, "max": 50, "default": 2}],
                3:  [{"key": "min_payments", "label": "Min. Payments per Account", "type": "number", "min": 2, "max": 100, "default": 2}],
                5:  [{"key": "min_pay_bill", "label": "Min. Pay Bill Amount (₹)", "type": "text", "default": "0"},
                     {"key": "min_fvc_bill", "label": "Min. FVC Amount (₹)", "type": "text", "default": "0"}],
                6:  [{"key": "ranges", "label": "Suspicious Amount Ranges", "type": "text", "default": "19600-20000, 49000-50000, 245000-250000"}],
                7:  [{"key": "min_gpf_bills", "label": "Min. GPF Bills per Account", "type": "number", "min": 1, "max": 50, "default": 2}],
                8:  [{"key": "ta_amount", "label": "TA Amount Threshold (₹)", "type": "text", "default": "20000.0"},
                     {"key": "max_ta_bills", "label": "Max Bills per Account", "type": "number", "min": 1, "max": 100, "default": 6}],
                9:  [{"key": "yearly_sum", "label": "Yearly Sum Threshold (₹)", "type": "text", "default": "100000.0"}],
                10: [
                    {"key": "similarity_threshold", "label": "Name Similarity Threshold", "type": "slider", "min": 0.5, "max": 1.0, "step": 0.05, "default": 0.85},
                    {"key": "honorific_keywords", "label": "Ignored Honorific Keywords (comma-separated)", "type": "text", "default": "sri, shri, shree, sh, smt, dr, ku, kumari"}
                ],
                11: [{"key": "min_pay_bills", "label": "Min. Pay Bills per Account", "type": "number", "min": 1, "max": 100, "default": 2}],
                12: [{"key": "high_amount", "label": "High Value Pay Bill (₹)", "type": "text", "default": "200000.0"},
                     {"key": "suspicious_count", "label": "Suspicious Count", "type": "number", "min": 1, "max": 50, "default": 4},
                     {"key": "suspicious_amount", "label": "Suspicious Cumulative Amount (₹)", "type": "text", "default": "300000.0"}],
                13: [{"key": "min_amount", "label": "Minimum Amount (₹)", "type": "text", "default": "0"}],
                14: [{"key": "min_party_codes", "label": "Min. Party Codes per Account", "type": "number", "min": 2, "max": 50, "default": 2}],
                15: [
                    {"key": "min_ddos", "label": "Min. DDOs per Account/Name", "type": "number", "min": 2, "max": 50, "default": 2},
                    {"key": "ddo_check_mode", "label": "DDO Check Mode", "type": "select", "options": [
                        {"label": "Alternating DDOs (e.g. A ➔ B ➔ A)", "value": "alternating"},
                        {"label": "Any Multiple DDOs (e.g. A ➔ B)", "value": "any"}
                    ], "default": "alternating"}
                ],
                16: [
                    {"key": "min_vouchers", "label": "Min. Distinct Vouchers", "type": "number", "min": 2, "max": 20, "default": 2},
                    {"key": "min_amount", "label": "Min. Amount (₹)", "type": "text", "default": "0"},
                    {"key": "high_risk_days", "label": "High-Risk Proximity Interval (Days)", "type": "number", "min": 1, "max": 90, "default": 7},
                    {"key": "mod_risk_days", "label": "Moderate-Risk Proximity Interval (Days)", "type": "number", "min": 1, "max": 180, "default": 30}
                ],
                17: [
                    {"key": "min_accounts_per_voucher", "label": "Min. Accounts per Voucher", "type": "number", "min": 2, "max": 50, "default": 2},
                    {"key": "min_vouchers_sharing_set", "label": "Min. Vouchers Sharing Same Account Set", "type": "number", "min": 2, "max": 50, "default": 2},
                    {"key": "same_ddo_only", "label": "DDO Scope", "type": "select", "options": [
                        {"label": "All Vouchers (Cross-DDO & Same DDO)", "value": "false"},
                        {"label": "Same DDO Only", "value": "true"}
                    ], "default": "false"}
                ],
                18: [
                    {"key": "threshold", "label": "Threshold Amount (₹)", "type": "text", "default": "200000"},
                    {"key": "target_heads", "label": "Detail Head Code(s) (default: 12)", "type": "text", "default": "12"}
                ],
                19: [
                    {"key": "default_threshold", "label": "Scheme Head Threshold (₹) — applies to every scheme", "type": "text", "default": "400000"},
                    {"key": "scheme_heads", "label": "Scheme Head Codes (comma-separated; blank = all)", "type": "text", "default": ""}
                ],
                20: [
                    {"key": "z_threshold", "label": "Modified Z-Score Threshold (default 3.5)", "type": "number", "min": 1.0, "max": 10.0, "step": 0.1, "default": 3.5},
                    {"key": "iqr_multiplier", "label": "IQR Outlier Multiplier (default 1.5)", "type": "number", "min": 0.5, "max": 5.0, "step": 0.1, "default": 1.5},
                    {"key": "min_ddo_transactions", "label": "Min. Transactions per DDO", "type": "number", "min": 2, "max": 50, "default": 3}
                ],
                21: [
                    {"key": "rush_start_day", "label": "March Rush Start Day (default 25)", "type": "number", "min": 1, "max": 31, "default": 25},
                    {"key": "rush_pct_threshold", "label": "Rush Share Threshold (% of annual spend)", "type": "number", "min": 5.0, "max": 90.0, "default": 25.0},
                    {"key": "min_rush_amount", "label": "Minimum Rush Amount (₹)", "type": "text", "default": "100000"}
                ],
                22: [
                    {"key": "min_matches", "label": "Min Matches", "type": "number", "min": 1, "max": 10, "default": 1}
                ],
                23: [
                    {"key": "min_amount", "label": "Minimum Amount (₹)", "type": "text", "default": "10000"}
                ],
                32: [
                    {"key": "min_amount", "label": "Minimum Amount (₹)", "type": "text", "default": "0"},
                    {"key": "keywords", "label": "Labour / Wages Narration Keywords", "type": "text", "default": "labour, labor, mazdoor, shramik, wages, मजदूरी, दैनिक वेतन, संविदा, muster roll, casual labour, daily wage, manpower"}
                ],
                33: [
                    {"key": "min_amount", "label": "Minimum Amount (₹)", "type": "text", "default": "0"},
                    {"key": "scheme_code", "label": "Filter by Scheme Head Code (optional)", "type": "text", "default": ""}
                ],
                34: [
                    {"key": "min_difference", "label": "Minimum Discrepancy Amount (₹)", "type": "text", "default": "1.0"},
                    {"key": "discrepancy_type", "label": "Discrepancy Filter", "type": "select", "options": [
                        {"label": "All Variances (Treasury Deductions & Excess)", "value": "all"},
                        {"label": "Excess POL Disbursement Only (POL > VLC - High Risk)", "value": "excess_pol"},
                        {"label": "Treasury Deduction / Shortfall Only (VLC > POL)", "value": "treasury_deduction"}
                    ], "default": "all"}
                ],
            }
            base_fields = list(defs.get(fn, []))

        # Append Detailed Filter Options (matching preview screen) to every check
        detailed_filter_fields = [
            {"key": "major_heads", "label": "Major Head(s) (Multi-Select)", "type": "multi_select", "options": mh_options, "default": [], "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "treasury", "label": "Treasury Code(s) (e.g. 180, 190)", "type": "text", "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "year", "label": "Year(s) (e.g. 2021, 2022)", "type": "text", "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "month", "label": "Month(s) (e.g. 04, 05)", "type": "text", "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "min_filter_amount", "label": "Min Amount Filter (₹)", "type": "text", "default": "0", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "max_filter_amount", "label": "Max Amount Filter (₹, 0 for no max)", "type": "text", "default": "0", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "filter_party_name", "label": "Party Name Keyword(s) to Include", "type": "text", "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "filter_voucher_no", "label": "Voucher No. Keyword(s) to Include", "type": "text", "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "filter_bill_type", "label": "Filter by Bill Type", "type": "select", "options": bt_options, "default": "", "section": "Detailed Filter Options (Audit Scope)"},
            {"key": "exclude_bill_types", "label": "Exclude Bill Types", "type": "bill_type_tags", "default": "", "placeholder": "e.g. Grant, MPTC 66, Works", "section": "Detailed Filter Options (Audit Scope)"}
        ]

        existing_keys = set(f.get("key") for f in base_fields)
        for df_field in detailed_filter_fields:
            if df_field["key"] not in existing_keys:
                base_fields.append(df_field)

        return base_fields

    def save_flag_settings(self, flag_num, values):
        flag_num = int(flag_num)
        try:
            import settings_manager
            key = f"flag_{flag_num}"
            for k, v in values.items():
                settings_manager.set_setting(key, k, v)
            self._current_results.pop(flag_num, None)
            self._drop_sqlite_flag_tables(flag_num)
            return True
        except Exception as e:
            return {"error": str(e)}

    # ── Global Exclusion Keywords ─────────────────────────────────────────
    def get_exclusion_keywords(self):
        try:
            import settings_manager
            kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
            enabled = settings_manager.get_setting("global_exclusions", "enabled")
            if not isinstance(enabled, bool):
                enabled = True
            return {"keywords": kws, "enabled": enabled}
        except Exception as e:
            return {"error": str(e)}

    def _drop_sqlite_flag_tables(self, flag_num=None):
        conn = None
        try:
            import merge_logic
            db_path = self._get_active_db_path() or getattr(merge_logic, 'DB_NAME', r'POL Analyser/payments.db')
            if db_path and os.path.exists(db_path):
                conn = sqlite3.connect(db_path, timeout=5.0)
                cur = conn.cursor()
                if flag_num:
                    fn = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
                    for t_name in [f"flag_{fn}_summary", f"flag_{fn}_detail"]:
                        r_type = cur.execute("SELECT type FROM sqlite_master WHERE name=?", (t_name,)).fetchone()
                        if r_type:
                            cur.execute(f'DROP {r_type[0].upper()} IF EXISTS "{t_name}"')
                else:
                    cur.execute("SELECT name, type FROM sqlite_master WHERE name LIKE 'flag_%_summary' OR name LIKE 'flag_%_detail'")
                    for row in cur.fetchall():
                        cur.execute(f'DROP {row[1].upper()} IF EXISTS "{row[0]}"')
                conn.commit()
        except Exception as e:
            print(f"[AuditService] Notice dropping SQLite tables on exclusion update: {e}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def save_exclusion_keywords(self, keywords, enabled=True):
        try:
            import settings_manager
            import merge_logic
            cleaned = list(dict.fromkeys(
                k.strip() for k in (keywords or []) if str(k).strip()
            ))
            settings_manager.set_setting("global_exclusions", "party_name_keywords", cleaned)
            settings_manager.set_setting("global_exclusions", "enabled", bool(enabled))
            merge_logic._DF_CACHE_RAW = None
            merge_logic._DF_CACHE_FILTERED = None
            merge_logic._DF_CACHE_EXCL_HASH = None
            self._current_results.clear()
            self._drop_sqlite_flag_tables(None)
            return {"keywords": cleaned, "enabled": bool(enabled), "count": len(cleaned)}
        except Exception as e:
            return {"error": str(e)}

    def reset_exclusion_keywords(self):
        try:
            import settings_manager
            import merge_logic
            default_kws = settings_manager.DEFAULT_SETTINGS.get("global_exclusions", {}).get("party_name_keywords", [])
            cleaned = list(dict.fromkeys(
                k.strip() for k in default_kws if str(k).strip()
            ))
            settings_manager.set_setting("global_exclusions", "party_name_keywords", cleaned)
            settings_manager.set_setting("global_exclusions", "enabled", True)
            merge_logic._DF_CACHE_RAW = None
            merge_logic._DF_CACHE_FILTERED = None
            merge_logic._DF_CACHE_EXCL_HASH = None
            self._current_results.clear()
            self._drop_sqlite_flag_tables(None)
            return {"keywords": cleaned, "enabled": True, "count": len(cleaned)}
        except Exception as e:
            return {"error": str(e)}

    def append_party_exclusions(self, party_names, flag_num=None):
        """
        Appends new party names/keywords to the global party exclusion database.
        Persists into settings_pro.json, clears in-memory caches, drops cached SQLite tables,
        and returns updated count.
        """
        try:
            import settings_manager
            import merge_logic
            import re

            if not party_names:
                return {"error": "No party names provided"}

            if isinstance(party_names, str):
                party_names = [p.strip() for p in re.split(r'[\r\n,]+', party_names) if p.strip()]
            elif isinstance(party_names, (list, tuple, set)):
                cleaned_input = []
                for p in party_names:
                    if p:
                        for sub_p in str(p).split('\n'):
                            if sub_p.strip():
                                cleaned_input.append(sub_p.strip())
                party_names = cleaned_input
            else:
                party_names = [str(party_names).strip()]

            if not party_names:
                return {"error": "No valid party names provided"}

            updated_kws, added_items = settings_manager.append_exclusion_keywords(party_names)

            # Invalidate all merge_logic caches
            merge_logic._DF_CACHE_RAW = None
            merge_logic._DF_CACHE_FILTERED = None
            merge_logic._DF_CACHE_EXCL_HASH = None

            # Drop SQLite cached tables for all flags so any check recalculates without excluded parties
            self._drop_sqlite_flag_tables(None)

            # Invalidate in-memory cached results across all checks
            self._current_results.clear()

            return {
                "success": True,
                "added": added_items,
                "added_count": len(added_items),
                "total_count": len(updated_kws)
            }
        except Exception as e:
            return {"error": str(e)}

    # ── Enabled Checks Management ─────────────────────────────────────────
    def get_enabled_checks(self):
        try:
            import settings_manager
            return settings_manager.get_all_checks_status()
        except Exception as e:
            return {"error": str(e)}

    def save_enabled_checks(self, checks_map):
        try:
            import settings_manager
            if isinstance(checks_map, dict):
                for k, v in checks_map.items():
                    settings_manager.set_check_enabled(k, bool(v))
            return {"success": True, "enabled_checks": settings_manager.get_all_checks_status()}
        except Exception as e:
            return {"error": str(e)}

    # ── Custom Rules Management ───────────────────────────────────────────
    def get_custom_rules(self):
        try:
            import custom_rules_manager
            return custom_rules_manager.load_custom_rules()
        except Exception as e:
            return [{"error": str(e)}]

    def save_custom_rule(self, rule_data):
        try:
            import custom_rules_manager
            return custom_rules_manager.save_or_update_rule(rule_data)
        except Exception as e:
            return {"error": str(e)}

    def delete_custom_rule(self, rule_id):
        try:
            import custom_rules_manager
            return {"success": custom_rules_manager.delete_custom_rule(rule_id)}
        except Exception as e:
            return {"error": str(e)}

    def test_custom_rule(self, rule_data):
        try:
            import custom_rules_manager
            import merge_logic
            return custom_rules_manager.test_custom_rule(rule_data, self._get_active_db_path(), merge_logic.TABLE_NAME)
        except Exception as e:
            return {"error": str(e)}

    def get_preset_recipes(self):
        try:
            import custom_rules_manager
            return getattr(custom_rules_manager, "PRESET_RECIPES", [])
        except Exception:
            return []

    # ── High-Risk Beneficiary Radar (Cross-Check Correlation) ─────────────────
    def get_high_risk_beneficiary_radar(self, min_checks=4, page=1, page_size=50, search="", risk_tier="all", sort_by="checks"):
        """
        Cross-correlates results across all audit check tables in payments.db and in-memory caches.
        Identifies beneficiaries flagged across multiple distinct checks with forensic risk scoring.
        """
        try:
            import sqlite3
            import math
            import merge_logic
            db_path = self._get_active_db_path() or getattr(merge_logic, 'DB_NAME', None) or os.path.join(self.api._base_dir, "POL Analyser", "payments.db")
            if not db_path or not os.path.exists(db_path):
                return {"kpis": {}, "rows": [], "total_rows": 0, "error": "Database not found. Please merge files and run checks first."}

            con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            try:
                tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'flag_%_summary';").fetchall()]

                entity_flags = {} # acc -> { "name": ..., "flags": set(), "amounts": {}, "ddos": set() }

                for tbl in tables:
                    parts = tbl.split('_')
                    flag_id = parts[1] # e.g. 1, 3, 19, custom
                    cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}");').fetchall()]
                    cols_lower = {c.lower(): c for c in cols}

                    acc_c = next((cols_lower[c] for c in cols_lower if "account" in c or "acc" in c), None)
                    amt_c = next((cols_lower[c] for c in cols_lower if "amount" in c or "total" in c), None)
                    name_c = next((cols_lower[c] for c in cols_lower if "party" in c or "name" in c or "beneficiary" in c), None)
                    ddo_c = next((cols_lower[c] for c in cols_lower if "ddo" in c), None)

                    if not acc_c:
                        continue

                    select_items = [f'"{acc_c}" as acc']
                    select_items.append(f'CAST("{amt_c}" AS REAL) as amt' if amt_c else '0.0 as amt')
                    select_items.append(f'"{name_c}" as name' if name_c else "'' as name")
                    select_items.append(f'"{ddo_c}" as ddo' if ddo_c else "'' as ddo")

                    sql = f'SELECT {", ".join(select_items)} FROM "{tbl}" WHERE "{acc_c}" IS NOT NULL AND length(trim(CAST("{acc_c}" AS TEXT))) >= 4;'
                    try:
                        rows = con.execute(sql).fetchall()
                        for r_acc, r_amt, r_name, r_ddo in rows:
                            acc_str = str(r_acc).strip()
                            if not acc_str or acc_str in ('0', '000000', 'NA', 'N/A', 'NONE'):
                                continue
                            if acc_str not in entity_flags:
                                entity_flags[acc_str] = {
                                    "name": str(r_name or '').strip(),
                                    "flags": set(),
                                    "amounts": {},
                                    "ddos": set()
                                }
                            entity_flags[acc_str]["flags"].add(flag_id)
                            entity_flags[acc_str]["amounts"][flag_id] = max(entity_flags[acc_str]["amounts"].get(flag_id, 0.0), float(r_amt or 0.0))
                            if r_name and (not entity_flags[acc_str]["name"] or entity_flags[acc_str]["name"].isdigit()):
                                entity_flags[acc_str]["name"] = str(r_name).strip()
                            if r_ddo:
                                entity_flags[acc_str]["ddos"].add(str(r_ddo).strip())
                    except Exception:
                        pass
            finally:
                con.close()

            # Cross-reference with in-memory results if any additional flags are held in RAM
            if hasattr(self.api, "_current_results") and self.api._current_results:
                for f_num, f_res in self.api._current_results.items():
                    if isinstance(f_res, dict):
                        f_df = f_res.get("flagged_df")
                        if f_df is not None and not getattr(f_df, "empty", True):
                            f_cols = {str(c).lower(): c for c in f_df.columns}
                            f_acc = next((f_cols[c] for c in f_cols if "account" in c or "acc" in c), None)
                            f_amt = next((f_cols[c] for c in f_cols if "amount" in c or "total" in c), None)
                            f_name = next((f_cols[c] for c in f_cols if "party" in c or "name" in c or "beneficiary" in c), None)
                            if f_acc:
                                for _, row in f_df.iterrows():
                                    acc_str = str(row[f_acc]).strip()
                                    if not acc_str or acc_str in ('0', '000000', 'NA', 'N/A'):
                                        continue
                                    if acc_str not in entity_flags:
                                        entity_flags[acc_str] = {
                                            "name": str(row.get(f_name, "")).strip() if f_name else "",
                                            "flags": set(),
                                            "amounts": {},
                                            "ddos": set()
                                        }
                                    entity_flags[acc_str]["flags"].add(str(f_num))
                                    if f_amt:
                                        try:
                                            amt_val = float(row[f_amt])
                                            entity_flags[acc_str]["amounts"][str(f_num)] = max(entity_flags[acc_str]["amounts"].get(str(f_num), 0.0), amt_val)
                                        except Exception:
                                            pass

            # Resolve DDO Names
            import ddo_helper

            radar_list = []
            min_checks_int = int(min_checks or 4)
            for acc, data in entity_flags.items():
                chk_cnt = len(data["flags"])
                if chk_cnt < min_checks_int:
                    continue

                tot_amt = sum(data["amounts"].values())
                tier = "CRITICAL" if (chk_cnt >= 6 or (chk_cnt >= 5 and tot_amt >= 2500000.0)) else ("HIGH" if chk_cnt >= 4 else "ELEVATED")

                sorted_flags = sorted(list(data["flags"]), key=lambda x: int(x) if str(x).isdigit() else 999)
                ddo_list = sorted(list(data["ddos"]))
                ddo_names = [ddo_helper.get_ddo_name(d) for d in ddo_list if ddo_helper.get_ddo_name(d)]

                radar_list.append({
                    "account": acc,
                    "party_name": data["name"] or "Unknown / Cash",
                    "check_count": chk_cnt,
                    "flags": sorted_flags,
                    "flags_display": [f"Check {f}" for f in sorted_flags],
                    "total_flagged_amount": round(tot_amt, 2),
                    "total_amount_formatted": f"₹{tot_amt:,.2f}",
                    "ddo_count": len(ddo_list),
                    "ddo_codes": ddo_list[:5],
                    "ddo_name": ddo_names[0] if ddo_names else "",
                    "risk_tier": tier
                })

            if sort_by == "amount":
                radar_list.sort(key=lambda x: (x["total_flagged_amount"], x["check_count"]), reverse=True)
            elif sort_by == "party":
                radar_list.sort(key=lambda x: str(x["party_name"]).lower())
            else:
                radar_list.sort(key=lambda x: (x["check_count"], x["total_flagged_amount"]), reverse=True)

            # Assign Rank
            for idx, item in enumerate(radar_list):
                item["rank"] = idx + 1

            # High-level KPIs
            critical_cnt = sum(1 for x in radar_list if x["risk_tier"] == "CRITICAL")
            high_cnt = sum(1 for x in radar_list if x["risk_tier"] == "HIGH")
            total_exp = sum(x["total_flagged_amount"] for x in radar_list)

            kpis = {
                "total_multi_flagged": len(radar_list),
                "critical_entities": critical_cnt,
                "high_risk_entities": high_cnt,
                "total_exposure": round(total_exp, 2),
                "total_exposure_formatted": f"₹{total_exp:,.2f}"
            }

            # Filter by search and risk tier
            filtered = radar_list
            if risk_tier and risk_tier.lower() != "all":
                rt_upper = risk_tier.upper()
                filtered = [x for x in filtered if x["risk_tier"] == rt_upper]

            if search and str(search).strip():
                s_q = str(search).strip().lower()
                filtered = [x for x in filtered if s_q in x["account"].lower() or s_q in x["party_name"].lower()]

            # Pagination
            page = max(1, int(page or 1))
            page_size = max(10, min(500, int(page_size or 100)))
            total_rows = len(filtered)
            start_idx = (page - 1) * page_size
            end_idx = start_idx + page_size
            page_rows = filtered[start_idx:end_idx]

            return {
                "kpis": kpis,
                "rows": page_rows,
                "total_rows": total_rows,
                "page": page,
                "page_size": page_size,
                "total_pages": max(1, math.ceil(total_rows / page_size))
            }
        except Exception as e:
            return {"error": f"Failed to compute high-risk beneficiary radar: {str(e)}", "rows": [], "kpis": {}}

    def export_high_risk_radar(self, min_checks=2, sort_by="checks", mask_sensitive=None):
        """Exports complete High-Risk Beneficiary Radar multi-check findings to Excel."""
        try:
            import datetime
            import pandas as pd
            from services.privacy_masker import mask_dataframe, resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            res = self.get_high_risk_beneficiary_radar(min_checks=min_checks, page=1, page_size=100000, risk_tier="all", sort_by=sort_by)
            if res.get("error"):
                return {"error": res["error"]}

            rows = res.get("rows", [])
            if not rows:
                return {"error": "No high-risk entities identified to export."}

            export_data = []
            for r in rows:
                export_data.append({
                    "Rank": r.get("rank"),
                    "Risk Tier": r.get("risk_tier"),
                    "Account Number": r.get("account"),
                    "Beneficiary / Party Name": r.get("party_name"),
                    "Distinct Checks Triggered": r.get("check_count"),
                    "Triggered Checks List": ", ".join(r.get("flags_display", [])),
                    "Total Flagged Amount (Rs)": r.get("total_flagged_amount"),
                    "DDO Count": r.get("ddo_count"),
                    "Primary DDO Name": r.get("ddo_name")
                })

            df = pd.DataFrame(export_data)
            df = mask_dataframe(df, mask_sensitive=mask_on)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            def_name = f"High_Risk_Beneficiary_Radar_{ts}.xlsx"
            filepath = self.api.save_file_dialog(def_name)
            if not filepath:
                return {"status": "cancelled"}

            if not filepath.lower().endswith(".xlsx"):
                filepath += ".xlsx"

            with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
                df.to_excel(writer, sheet_name="High-Risk Beneficiary Radar", index=False)

            return {
                "status": "success",
                "message": f"Successfully exported {len(df):,} high-risk entities to:\n{filepath}",
                "filepath": filepath,
                "total_rows": len(df)
            }
        except Exception as e:
            return {"error": f"Failed to export high-risk radar: {str(e)}"}


