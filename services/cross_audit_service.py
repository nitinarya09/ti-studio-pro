# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.3 — POL <-> PayRoll Cross-Audit & Comprehensive Reconciliation Service
Performs high-performance forensic cross-auditing and reconciliation between POL disbursements
and PayRoll establishment records using SIMD-vectorized DuckDB operations:
1. Explicit Dataset Provenance (Auditor-controlled POL + Payroll + VLC source selection)
2. Permanent Unified Master Dataset Generation (unified_audit_master)
3. Six Detail-Level Forensic Audit Checks (CR-01 to CR-06)
4. Multi-Sheet Professional CAG Audit Report Generation
"""
import os
import re
import glob
import json
import math
import sqlite3
import datetime
import threading
import pandas as pd
import numpy as np
import duckdb
from services.common import (
    clean_nans,
    clean_df_for_json,
    get_real_desktop,
    resolve_user_data_dir,
    resolve_configured_storage_root,
    resolve_default_export_dir,
)


class CrossAuditService:
    def __init__(self, api=None):
        self.api = api
        self._lock = threading.RLock()
        self._results_cache = {}      # {check_id: df}
        self._summary_stats = {}
        self._dataset_metadata = {}
        self._is_running = False
        self._custom_datasets = {"pol": [], "payroll": []}

    def _active_settings(self):
        return getattr(self.api, "_settings", None) if self.api else None

    def _get_recon_dir(self, create: bool = False) -> str:
        return resolve_user_data_dir(
            "reconciliation_sessions",
            settings=self._active_settings(),
            legacy_base=self._base_dir,
            create=create,
        )

    def _find_recon_db(self):
        meta_db = self._dataset_metadata.get("master_db") if isinstance(self._dataset_metadata, dict) else None
        if meta_db and os.path.exists(meta_db):
            return meta_db
        primary = os.path.join(self._get_recon_dir(create=False), "unified_reconciliation.db")
        if os.path.exists(primary):
            return primary
        legacy = os.path.join(self._base_dir, "USER_DATA", "reconciliation_sessions", "unified_reconciliation.db")
        if os.path.exists(legacy):
            return legacy
        return None

    def _push_call(self, func_name, data):
        if self.api and hasattr(self.api, "ipc") and hasattr(self.api.ipc, "push_call"):
            self.api.ipc.push_call(func_name, data)
        elif self.api and hasattr(self.api, "_push_call"):
            self.api._push_call(func_name, data)

    @property
    def _base_dir(self):
        if self.api and hasattr(self.api, "_base_dir") and self.api._base_dir:
            return self.api._base_dir
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def inspect_and_register_dataset(self, file_path: str, dataset_type: str = "pol"):
        """Inspects custom file and registers it in available datasets."""
        if not file_path or not os.path.exists(file_path):
            return {"error": "Selected file does not exist."}

        expected = "ddo_payments" if dataset_type == "pol" else "salary_data"
        cnt, extra, target_table = self._get_db_info(file_path, expected)
        
        folder_name = os.path.basename(os.path.dirname(file_path))
        file_name = os.path.basename(file_path)
        display_name = f"{folder_name} ({file_name})" if folder_name else file_name
        if extra and extra != "Available":
            display_name += f" — {extra}"

        entry = {
            "id": f"custom_{dataset_type}_{len(self._custom_datasets.get(dataset_type, []))+1}",
            "name": f"[Custom] {display_name}",
            "path": file_path,
            "records": cnt,
            "size_mb": round(os.path.getsize(file_path) / (1024*1024), 1),
            "target_table": target_table
        }
        
        if dataset_type not in self._custom_datasets:
            self._custom_datasets[dataset_type] = []
        self._custom_datasets[dataset_type] = [x for x in self._custom_datasets[dataset_type] if x["path"] != file_path]
        self._custom_datasets[dataset_type].insert(0, entry)
        return entry

    # ── Explicit Dataset Source Discovery ──────────────────────────────────
    def get_available_datasets(self) -> dict:
        """
        Inspects the environment, workspace, and external data storage directories
        (including D:\\TI STUDIO DATA and its subfolders) for all available POL and PayBill datasets.
        """
        pol_sources = []
        seen_pol = set()

        # 1. Custom registered POL datasets
        for cd in self._custom_datasets.get("pol", []):
            if cd["path"] not in seen_pol and os.path.exists(cd["path"]):
                seen_pol.add(cd["path"])
                pol_sources.append(cd)

        # 2. Candidate directories to scan for POL databases (configured storage_root first)
        from services.common import is_desktop_ti_studio_path
        scan_roots = []
        active_cfg = self._active_settings()
        configured_root = resolve_configured_storage_root(active_cfg)
        user_pol_dir = resolve_user_data_dir("pol_sessions", settings=active_cfg, legacy_base=self._base_dir, create=False)
        pol_candidates = [
            configured_root,
            user_pol_dir,
            os.path.join(self._base_dir, "POL Analyser"),
            os.path.join(self._base_dir, "USER_DATA", "pol_sessions"),
        ]
        if not configured_root or is_desktop_ti_studio_path(configured_root):
            pol_candidates.append(os.path.join(get_real_desktop(), "TI Studio"))
        for cand in pol_candidates:
            if cand and cand not in scan_roots:
                scan_roots.append(cand)

        if isinstance(active_cfg, dict):
            for k in ("storage_root", "downloader_folder"):
                v = active_cfg.get(k)
                if v and os.path.exists(v) and v not in scan_roots:
                    scan_roots.append(v)

        # Check settings.json for user-configured storage directories
        settings_file = os.path.join(self._base_dir, "settings.json")
        if os.path.exists(settings_file):
            try:
                with open(settings_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    for k in ("storage_root", "downloader_folder"):
                        v = cfg.get(k)
                        if v and os.path.exists(v) and v not in scan_roots:
                            scan_roots.append(v)
            except Exception: pass

        for s_root in scan_roots:
            if not os.path.exists(s_root): continue
            for root, dirs, files in os.walk(s_root):
                rel = os.path.relpath(root, s_root)
                if rel != "." and rel.count(os.sep) > 2:
                    continue
                for f in files:
                    if f.endswith((".db", ".sqlite")):
                        p = os.path.abspath(os.path.join(root, f))
                        if p in seen_pol: continue
                        cnt, trs, t_name = self._get_db_info(p, "ddo_payments")
                        if t_name and cnt > 0:
                            seen_pol.add(p)
                            folder_name = os.path.basename(root)
                            display_name = f"{folder_name} ({f})" if folder_name and folder_name.lower() not in ("pol analyser", "user_data") else f"Merged POL ({f})"
                            if trs and trs != "Available": display_name += f" — {trs}"
                            pol_sources.append({
                                "id": f"pol_{len(pol_sources)+1}",
                                "name": display_name,
                                "path": p,
                                "records": cnt,
                                "size_mb": round(os.path.getsize(p) / (1024*1024), 1)
                            })

        # Payroll Sources
        payroll_sources = []
        seen_pay = set()

        for cd in self._custom_datasets.get("payroll", []):
            if cd["path"] not in seen_pay and os.path.exists(cd["path"]):
                seen_pay.add(cd["path"])
                payroll_sources.append(cd)

        user_pay_dir = resolve_user_data_dir("payroll_sessions", settings=active_cfg, legacy_base=self._base_dir, create=False)
        scan_pay_roots = []
        pay_candidates = [
            configured_root,
            user_pay_dir,
            os.path.join(self._base_dir, "PayRoll Analyser"),
            os.path.join(self._base_dir, "USER_DATA", "payroll_sessions"),
        ]
        if not configured_root or is_desktop_ti_studio_path(configured_root):
            pay_candidates.append(os.path.join(get_real_desktop(), "TI Studio"))
        for cand in pay_candidates:
            if cand and cand not in scan_pay_roots:
                scan_pay_roots.append(cand)

        for s_root in scan_pay_roots:
            if not os.path.exists(s_root): continue
            for root, dirs, files in os.walk(s_root):
                rel = os.path.relpath(root, s_root)
                if rel != "." and rel.count(os.sep) > 2:
                    continue
                for f in files:
                    if f.endswith((".db", ".sqlite")):
                        p = os.path.abspath(os.path.join(root, f))
                        if p in seen_pay: continue
                        cnt, info, t_name = self._get_db_info(p, "salary_data")
                        if t_name and cnt > 0:
                            seen_pay.add(p)
                            folder_name = os.path.basename(root)
                            display_name = f"{folder_name} ({f})" if folder_name and folder_name.lower() not in ("payroll analyser", "user_data") else f"PayRoll ({f})"
                            payroll_sources.append({
                                "id": f"pay_{len(payroll_sources)+1}",
                                "name": display_name,
                                "path": p,
                                "records": cnt,
                                "size_mb": round(os.path.getsize(p) / (1024*1024), 1)
                            })

        # VLC Sources
        vlc_sources = []
        seen_vlc = set()
        user_vlc_dir = resolve_user_data_dir("vlc_extracts", settings=active_cfg, legacy_base=self._base_dir, create=False)
        for vlc_dir in (user_vlc_dir, os.path.join(self._base_dir, "USER_DATA", "vlc_extracts")):
            if vlc_dir and os.path.exists(vlc_dir):
                for f in sorted(os.listdir(vlc_dir), reverse=True):
                    if f.endswith(".db"):
                        p = os.path.abspath(os.path.join(vlc_dir, f))
                        if p in seen_vlc:
                            continue
                        seen_vlc.add(p)
                        cnt, _, _ = self._get_db_info(p, "vlc_compay")
                        vlc_sources.append({
                            "id": f"vlc_{f}",
                            "name": f"VLC Extract: {f}",
                            "path": p,
                            "records": cnt,
                            "size_mb": round(os.path.getsize(p) / (1024*1024), 1)
                        })

        return {
            "pol_sources": pol_sources,
            "pol_datasets": pol_sources,
            "payroll_sources": payroll_sources,
            "payroll_datasets": payroll_sources,
            "vlc_sources": vlc_sources,
            "vlc_datasets": vlc_sources,
            "has_active_reconciliation": "MASTER" in self._results_cache and not self._results_cache["MASTER"].empty
        }

    def _get_db_info(self, db_path, expected_table):
        try:
            if not os.path.exists(db_path):
                return 0, "Not Found", None
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30.0)
            cur = con.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

            target_table = None
            if expected_table in tables:
                target_table = expected_table
            else:
                for t in tables:
                    if expected_table == "ddo_payments" and t in ("ddo_payments", "payments"):
                        target_table = t
                        break
                    elif expected_table in ("salary_data", "payroll") and t in ("salary_data", "clean_salary_data", "master_employees", "salary_records"):
                        target_table = t
                        break

            if not target_table:
                con.close()
                return 0, "No target table", None

            # Instant count via max(rowid) fallback to count(*) in <3ms
            try:
                cnt = cur.execute(f"SELECT max(rowid) FROM \"{target_table}\"").fetchone()[0] or 0
            except Exception:
                cnt = cur.execute(f"SELECT count(*) FROM \"{target_table}\"").fetchone()[0] or 0

            extra = "Available"
            if expected_table == "ddo_payments":
                try:
                    cur.execute(f"SELECT DISTINCT Treasury_Code FROM \"{target_table}\" WHERE Treasury_Code IS NOT NULL LIMIT 2")
                    trs = [r[0] for r in cur.fetchall()]
                    if trs: extra = f"Treasury: {', '.join(trs)}"
                except Exception: pass

            con.close()
            return cnt, extra, target_table
        except Exception:
            return 0, "Empty / Unreadable", None

    # ── Database Resolution Helper ─────────────────────────────────────────
    def _resolve_pol_db(self, custom_path=None):
        if custom_path and os.path.exists(custom_path):
            return custom_path
        available = self.get_available_datasets()
        if available.get("pol_datasets"):
            return available["pol_datasets"][0]["path"]
        candidates = [
            os.path.join(self._base_dir, "POL Analyser", "payments.db"),
            os.path.join(self._base_dir, "payments.db"),
        ]
        user_pol_dirs = [
            resolve_user_data_dir("pol_sessions", settings=self._active_settings(), legacy_base=self._base_dir, create=False),
            os.path.join(self._base_dir, "USER_DATA", "pol_sessions"),
        ]
        for user_data_pol in reversed(user_pol_dirs):
            if user_data_pol and os.path.exists(user_data_pol):
                for s in sorted(os.listdir(user_data_pol), reverse=True):
                    p = os.path.join(user_data_pol, s, "payments.db")
                    if os.path.exists(p): candidates.insert(0, p)
        for c in candidates:
            if os.path.exists(c): return c
        return None

    def _resolve_payroll_db(self, custom_path=None):
        if custom_path and os.path.exists(custom_path):
            return custom_path
        available = self.get_available_datasets()
        if available.get("payroll_datasets"):
            return available["payroll_datasets"][0]["path"]
        candidates = [
            os.path.join(self._base_dir, "PayRoll Analyser", "salary_data.db"),
            os.path.join(self._base_dir, "salary_data.db"),
        ]
        user_pr_dirs = [
            resolve_user_data_dir("payroll_sessions", settings=self._active_settings(), legacy_base=self._base_dir, create=False),
            os.path.join(self._base_dir, "USER_DATA", "payroll_sessions"),
        ]
        for user_data_pr in reversed(user_pr_dirs):
            if user_data_pr and os.path.exists(user_data_pr):
                for s in sorted(os.listdir(user_data_pr), reverse=True):
                    p = os.path.join(user_data_pr, s, "payroll_dataset.db")
                    if os.path.exists(p): candidates.insert(0, p)
                    p2 = os.path.join(user_data_pr, s, "salary_data.db")
                    if os.path.exists(p2): candidates.insert(0, p2)
        for c in candidates:
            if os.path.exists(c): return c
        return None

    # ── Full Outer Cross-Reconciliation & Unified Master Builder ───────────
    def run_full_cross_reconciliation(self, pol_db=None, payroll_db=None, vlc_db=None, custom_params=None):
        """
        Vectorized execution building the permanent Unified Master Dataset
        and running all 6 detail-level forensic checks (CR-01 to CR-06).
        """
        with self._lock:
            if self._is_running:
                return {"error": "Cross-Reconciliation is already running in the background."}
            self._is_running = True

        threading.Thread(
            target=self._worker_cross_reconciliation,
            args=(pol_db, payroll_db, vlc_db, custom_params),
            daemon=True
        ).start()
        return {"status": "started", "message": "Cross-reconciliation analysis started in background."}

    def _worker_cross_reconciliation(self, pol_db=None, payroll_db=None, vlc_db=None, custom_params=None):
        con = None
        try:
            self._push_call("onCrossReconProgress", {"percent": 5, "message": "Validating dataset provenance..."})

            resolved_pol = self._resolve_pol_db(pol_db)
            resolved_pay = self._resolve_payroll_db(payroll_db)

            if not resolved_pol or not os.path.exists(resolved_pol):
                self._push_call("onCrossReconError", {"message": "POL database not found. Please specify a valid POL database."})
                return
            if not resolved_pay or not os.path.exists(resolved_pay):
                self._push_call("onCrossReconError", {"message": "PayBill database not found. Please specify a valid PayBill database."})
                return

            self._push_call("onCrossReconProgress", {"percent": 15, "message": "Attaching DuckDB SIMD Engine with Disk Spilling..."})

            # Dynamic memory allocation & disk-spill directory configuration
            session_recon_dir = self._get_recon_dir(create=True)
            duckdb_temp_dir = os.path.join(session_recon_dir, "duckdb_spill")
            os.makedirs(duckdb_temp_dir, exist_ok=True)
            clean_temp_dir = duckdb_temp_dir.replace('\\', '/')

            try:
                import psutil
                total_ram_gb = psutil.virtual_memory().total / (1024 ** 3)
                alloc_gb = max(4, min(int(total_ram_gb * 0.65), 12))
            except Exception:
                alloc_gb = 4

            con = duckdb.connect()
            con.execute(f"PRAGMA memory_limit='{alloc_gb}GB';")
            con.execute(f"SET temp_directory='{clean_temp_dir}';")
            con.execute("SET max_temp_directory_size='50GB';")
            con.execute("PRAGMA preserve_insertion_order=false;")

            clean_pol = os.path.abspath(resolved_pol).replace('\\', '/')
            clean_pay = os.path.abspath(resolved_pay).replace('\\', '/')

            con.execute(f"ATTACH '{clean_pol}' AS pol_db (TYPE SQLITE, READ_ONLY);")
            con.execute(f"ATTACH '{clean_pay}' AS pay_db (TYPE SQLITE, READ_ONLY);")

            # Check table existence and schemas
            all_tables = con.execute("SHOW ALL TABLES;").fetchall()
            pay_tables = [r[2] for r in all_tables if r[0] == 'pay_db']
            target_pay_table = next((t for t in ("salary_data", "salary_records", "clean_salary_data", "master_employees") if t in pay_tables), None)
            if not target_pay_table:
                con.close()
                self._push_call("onCrossReconError", {"message": "PayRoll database has no salary records table (expected 'salary_data' or 'salary_records')."})
                return

            pol_tables = [r[2] for r in all_tables if r[0] == 'pol_db']
            target_pol_table = next((t for t in ("ddo_payments", "payments") if t in pol_tables), None)
            if not target_pol_table:
                con.close()
                self._push_call("onCrossReconError", {"message": "POL database has no payments table (expected 'ddo_payments' or 'payments')."})
                return

            pol_cols = {r[0].lower(): r[0] for r in con.execute(f"DESCRIBE pol_db.\"{target_pol_table}\";").fetchall()}
            pay_cols = {r[0].lower(): r[0] for r in con.execute(f"DESCRIBE pay_db.\"{target_pay_table}\";").fetchall()}

            def get_pol_expr(col_key, default_sql="''"):
                if col_key in pol_cols:
                    return f"trim(CAST(\"{pol_cols[col_key]}\" AS VARCHAR))"
                return default_sql

            def get_pay_expr(col_key, default_sql="''"):
                if col_key in pay_cols:
                    return f"trim(CAST(\"{pay_cols[col_key]}\" AS VARCHAR))"
                return default_sql

            pol_mode_expr = get_pol_expr("payment_mode", "'NA'")
            pol_advice_expr = get_pol_expr("advice_number", "''")
            unknown_str = "'UNKNOWN'"
            pol_ddo_expr = f"COALESCE(NULLIF({get_pol_expr('vlc_ddo_cd', get_pol_expr('ddo_code', unknown_str))}, ''), 'UNKNOWN')"
            paybill_str = "'Paybill'"

            # Account number columns
            pay_acc_col = pay_cols.get("bank_a_c_no") or pay_cols.get("account_number") or pay_cols.get("bank_account_no") or "Bank_A_c_No"
            pol_acc_col = pol_cols.get("account_number") or pol_cols.get("bank_a_c_no") or pol_cols.get("acc_no") or "Account_Number"

            self._push_call("onCrossReconProgress", {"percent": 30, "message": "Constructing Unified Master Dataset (PayBill <-> POL Equi-Join)..."})

            # 1. Stage Cleaned Datasets in DuckDB Memory
            con.execute(f"""
            CREATE TEMP TABLE pay_stage AS
            SELECT 
                {get_pay_expr('bill_id')} as pay_bill_id,
                ltrim(regexp_replace(trim(CAST("{pay_acc_col}" AS VARCHAR)), '\\.0$', ''), '0') as pay_acc,
                {get_pay_expr('employee_code')} as pay_emp_code,
                {get_pay_expr('employee_name')} as pay_emp_name,
                {get_pay_expr('designation')} as pay_desig,
                {get_pay_expr('ddo_code')} as pay_ddo_code,
                {get_pay_expr('ddo_name', get_pay_expr('ddo_code'))} as pay_ddo_name,
                {get_pay_expr('month_year')} as pay_month_year,
                {get_pay_expr('bill_date')} as pay_bill_date,
                {get_pay_expr('bill_type', paybill_str)} as pay_bill_type,
                CASE 
                    WHEN regexp_matches(CAST({get_pay_expr('month_year')} AS VARCHAR), '^\\d{{4}}[-/]\\d{{2}}') 
                        THEN substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 1, 4) || '-' || substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 6, 2)
                    WHEN regexp_matches(CAST({get_pay_expr('month_year')} AS VARCHAR), '^\\d{{6}}$') 
                        THEN substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 1, 4) || '-' || substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 5, 2)
                    WHEN regexp_matches(CAST({get_pay_expr('month_year')} AS VARCHAR), '^\\d{{2}}[-/]\\d{{4}}') 
                        THEN substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 4, 4) || '-' || substr(CAST({get_pay_expr('month_year')} AS VARCHAR), 1, 2)
                    WHEN regexp_matches(CAST({get_pay_expr('bill_date')} AS VARCHAR), '^\\d{{2}}/\\d{{2}}/\\d{{4}}')
                        THEN substr(CAST({get_pay_expr('bill_date')} AS VARCHAR), 7, 4) || '-' || substr(CAST({get_pay_expr('bill_date')} AS VARCHAR), 4, 2)
                    ELSE NULL
                END as pay_ym,
                TRY_CAST(replace(replace(CAST(Gross_Salary AS VARCHAR), ',', ''), ' ', '') AS DOUBLE) as pay_gross,
                TRY_CAST(replace(replace(CAST(Total_Deduction AS VARCHAR), ',', ''), ' ', '') AS DOUBLE) as pay_deduction,
                TRY_CAST(replace(replace(CAST(Net_Salary AS VARCHAR), ',', ''), ' ', '') AS DOUBLE) as pay_net
            FROM pay_db."{target_pay_table}"
            WHERE "{pay_acc_col}" IS NOT NULL 
              AND trim(CAST("{pay_acc_col}" AS VARCHAR)) != ''
              AND trim(CAST("{pay_acc_col}" AS VARCHAR)) != '0';

            CREATE TEMP TABLE pol_stage AS
            SELECT 
                regexp_extract({get_pol_expr('bill_reference_no')}, '(\\d{{10,14}})') as pol_bill_id,
                ltrim(regexp_replace(trim(CAST("{pol_acc_col}" AS VARCHAR)), '\\.0$', ''), '0') as pol_acc,
                {get_pol_expr('party_code')} as pol_party_code,
                {get_pol_expr('party_name')} as pol_party_name,
                {get_pol_expr('voucher_number')} as pol_vch_no,
                {get_pol_expr('date_of_payment')} as pol_date,
                CASE 
                    WHEN regexp_matches(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), '^\\d{{2}}/\\d{{2}}/\\d{{4}}')
                        THEN substr(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), 7, 4) || '-' || substr(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), 4, 2)
                    WHEN regexp_matches(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), '^\\d{{4}}-\\d{{2}}')
                        THEN substr(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), 1, 7)
                    WHEN regexp_matches(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), '^\\d{{2}}-\\d{{2}}-\\d{{4}}')
                        THEN substr(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), 7, 4) || '-' || substr(CAST({get_pol_expr('date_of_payment')} AS VARCHAR), 4, 2)
                    ELSE NULL
                END as pol_ym,
                {get_pol_expr('ifsc_code')} as pol_ifsc,
                {pol_mode_expr} as pol_mode,
                {get_pol_expr('bill_reference_no')} as pol_bill_ref,
                {get_pol_expr('bill_type', paybill_str)} as pol_bill_type,
                {pol_advice_expr} as pol_advice,
                {get_pol_expr('utr_number')} as pol_utr,
                {pol_ddo_expr} as pol_ddo,
                TRY_CAST(replace(replace(CAST(Amount_Paid AS VARCHAR), ',', ''), ' ', '') AS DOUBLE) as pol_amount
            FROM pol_db."{target_pol_table}"
            WHERE "{pol_acc_col}" IS NOT NULL 
              AND trim(CAST("{pol_acc_col}" AS VARCHAR)) != ''
              AND trim(CAST("{pol_acc_col}" AS VARCHAR)) != '0';
            """)

            self._push_call("onCrossReconProgress", {"percent": 45, "message": "Executing High-Speed SIMD Equi-Joins & Forensic Rules..."})

            # 2. Unified Master Dataset Construction (Multi-Branch Equi-Join in ~2-4 seconds)
            master_sql = """
            CREATE TEMP TABLE temp_unified_master AS
            -- Branch 1: Salary Reconciliation by Account & Period (Rank-1 Best Period/Bill Match per Voucher)
            WITH matched_pairs AS (
                SELECT 
                    COALESCE(p.pay_bill_id, pol.pol_bill_id) as Bill_ID,
                    pol.pol_acc as Account_Number,
                    p.pay_acc as Registered_PayBill_Account,
                    pol.pol_acc as Disbursed_POL_Account,
                    p.pay_emp_name as PayBill_Employee_Name,
                    p.pay_emp_code as PayBill_Employee_Code,
                    pol.pol_party_name as POL_Payee_Name,
                    pol.pol_party_code as POL_Party_Code,
                    p.pay_desig as Designation,
                    p.pay_ddo_name as PayBill_DDO,
                    pol.pol_ddo as POL_DDO,
                    COALESCE(p.pay_month_year, pol.pol_ym) as PayBill_Month,
                    pol.pol_date as POL_Payment_Date,
                    p.pay_gross as PayBill_Gross,
                    p.pay_deduction as PayBill_Deduction,
                    p.pay_net as PayBill_Net_Salary,
                    pol.pol_amount as POL_Amount_Paid,
                    round(COALESCE(pol.pol_amount, 0) - COALESCE(p.pay_net, 0), 2) as Net_Difference,
                    pol.pol_utr as UTR_Number,
                    pol.pol_vch_no as POL_Voucher_No,
                    pol.pol_bill_ref as POL_Bill_Reference,
                    pol.pol_ifsc as IFSC_Code,
                    pol.pol_mode as Payment_Mode,
                    CASE 
                        WHEN pol.pol_amount > (p.pay_net + 1.0) 
                            THEN 'CR-02: EXCESS_TREASURY_DRAWAL'
                        WHEN abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) < 1.0 
                            THEN 'RECONCILED: REALIZED'
                        ELSE 'LONGITUDINAL_ACTIVITY'
                    END as Audit_Flag,
                    CASE 
                        WHEN pol.pol_amount > (p.pay_net + 1.0) 
                            THEN 'EXCESS DRAWAL: Treasury POL paid ₹' || CAST(pol.pol_amount AS VARCHAR) || ' exceeding Paybill net ₹' || CAST(p.pay_net AS VARCHAR) || ' by ₹' || CAST(round(pol.pol_amount - p.pay_net, 2) AS VARCHAR) || '.'
                        WHEN abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) < 1.0 
                            THEN 'EXACT MATCH: Paybill net ₹' || CAST(p.pay_net AS VARCHAR) || ' matches POL disbursement ₹' || CAST(pol.pol_amount AS VARCHAR)
                        ELSE 'Disbursement ₹' || CAST(COALESCE(pol.pol_amount, 0) AS VARCHAR) || ' recorded for account'
                    END as Audit_Finding,
                    ROW_NUMBER() OVER (
                        PARTITION BY pol.pol_vch_no, pol.pol_acc
                        ORDER BY 
                            CASE 
                                WHEN p.pay_bill_id IS NOT NULL AND pol.pol_bill_id IS NOT NULL AND length(p.pay_bill_id) >= 6 AND p.pay_bill_id = pol.pol_bill_id THEN 0
                                WHEN p.pay_ym IS NOT NULL AND pol.pol_ym IS NOT NULL AND p.pay_ym = pol.pol_ym THEN 1
                                WHEN abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) < 1.0 THEN 2
                                ELSE 3
                            END,
                            abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) ASC
                    ) as _match_rank
                FROM pay_stage p
                INNER JOIN pol_stage pol 
                   ON p.pay_acc = pol.pol_acc
                  AND (pol.pol_bill_type ILIKE '%pay%bill%' OR pol.pol_bill_ref ILIKE '%pay%bill%')
            )
            SELECT * EXCLUDE (_match_rank)
            FROM matched_pairs
            WHERE _match_rank = 1

            UNION ALL

            -- Branch 1B: Non-Salary / Contingency Payouts to Salaried Staff (CR-06)
            -- De-duplicated against distinct employee accounts to eliminate monthly Cartesian multiplication
            SELECT 
                pol.pol_bill_id as Bill_ID,
                pol.pol_acc as Account_Number,
                emp.pay_acc as Registered_PayBill_Account,
                pol.pol_acc as Disbursed_POL_Account,
                emp.pay_emp_name as PayBill_Employee_Name,
                emp.pay_emp_code as PayBill_Employee_Code,
                pol.pol_party_name as POL_Payee_Name,
                pol.pol_party_code as POL_Party_Code,
                emp.pay_desig as Designation,
                emp.pay_ddo_name as PayBill_DDO,
                pol.pol_ddo as POL_DDO,
                pol.pol_ym as PayBill_Month,
                pol.pol_date as POL_Payment_Date,
                NULL as PayBill_Gross,
                NULL as PayBill_Deduction,
                NULL as PayBill_Net_Salary,
                pol.pol_amount as POL_Amount_Paid,
                pol.pol_amount as Net_Difference,
                pol.pol_utr as UTR_Number,
                pol.pol_vch_no as POL_Voucher_No,
                pol.pol_bill_ref as POL_Bill_Reference,
                pol.pol_ifsc as IFSC_Code,
                pol.pol_mode as Payment_Mode,
                'CR-06: VENDOR_FUNDS_TO_STAFF' as Audit_Flag,
                'CONTINGENCY CREDIT: Salaried employee credited with non-salary/vendor voucher ' || COALESCE(pol.pol_vch_no, '') || ' under ' || COALESCE(pol.pol_bill_ref, '') || ' of ₹' || CAST(pol.pol_amount AS VARCHAR) || ' into personal salary account.' as Audit_Finding
            FROM pol_stage pol
            INNER JOIN (
                SELECT 
                    pay_acc,
                    first(pay_emp_name) as pay_emp_name,
                    first(pay_emp_code) as pay_emp_code,
                    first(pay_desig) as pay_desig,
                    first(pay_ddo_name) as pay_ddo_name
                FROM pay_stage
                GROUP BY pay_acc
            ) emp ON emp.pay_acc = pol.pol_acc
            WHERE pol.pol_bill_type NOT ILIKE '%pay%bill%'
              AND (pol.pol_bill_ref NOT ILIKE '%pay%bill%' OR pol.pol_bill_ref IS NULL)
              AND pol.pol_amount > 10000

            UNION ALL

            -- Branch 2: Diverted Salary Credit (Employee Name match within Same DDO, but Account redirected in POL)
            -- B-02: Enforce 1-to-1 period/voucher match with QUALIFY ROW_NUMBER() to eliminate ~12x Cartesian inflation
            SELECT 
                COALESCE(p.pay_bill_id, pol.pol_bill_id) as Bill_ID,
                pol.pol_acc as Account_Number,
                p.pay_acc as Registered_PayBill_Account,
                pol.pol_acc as Disbursed_POL_Account,
                p.pay_emp_name as PayBill_Employee_Name,
                p.pay_emp_code as PayBill_Employee_Code,
                pol.pol_party_name as POL_Payee_Name,
                pol.pol_party_code as POL_Party_Code,
                p.pay_desig as Designation,
                p.pay_ddo_name as PayBill_DDO,
                pol.pol_ddo as POL_DDO,
                COALESCE(p.pay_month_year, pol.pol_ym) as PayBill_Month,
                pol.pol_date as POL_Payment_Date,
                p.pay_gross as PayBill_Gross,
                p.pay_deduction as PayBill_Deduction,
                p.pay_net as PayBill_Net_Salary,
                pol.pol_amount as POL_Amount_Paid,
                round(COALESCE(pol.pol_amount, 0) - COALESCE(p.pay_net, 0), 2) as Net_Difference,
                pol.pol_utr as UTR_Number,
                pol.pol_vch_no as POL_Voucher_No,
                pol.pol_bill_ref as POL_Bill_Reference,
                pol.pol_ifsc as IFSC_Code,
                pol.pol_mode as Payment_Mode,
                'CR-01: GHOST_DIVERTED_ACCOUNT' as Audit_Flag,
                'SUSPECTED ACCOUNT DIVERSION: Employee ' || p.pay_emp_name || ' (Paybill Account ' || p.pay_acc || ') had treasury payout of ₹' || CAST(pol.pol_amount AS VARCHAR) || ' redirected to Account ' || pol.pol_acc || '.' as Audit_Finding
            FROM pay_stage p
            INNER JOIN pol_stage pol 
               ON upper(trim(p.pay_emp_name)) = upper(trim(pol.pol_party_name))
            WHERE length(trim(p.pay_emp_name)) > 5
              AND (p.pay_ddo_code = pol.pol_ddo OR p.pay_ddo_name = pol.pol_ddo)
              AND p.pay_acc != pol.pol_acc
              AND (pol.pol_bill_type ILIKE '%pay%bill%' OR pol.pol_bill_ref ILIKE '%pay%bill%')
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY pol.pol_vch_no, pol.pol_acc
                ORDER BY 
                    CASE 
                        WHEN p.pay_ym IS NOT NULL AND pol.pol_ym IS NOT NULL AND p.pay_ym = pol.pol_ym THEN 0
                        WHEN abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) < 1.0 THEN 1
                        ELSE 2
                    END,
                    abs(COALESCE(p.pay_net, 0) - COALESCE(pol.pol_amount, 0)) ASC
            ) = 1

            UNION ALL

            -- Branch 3: Off-the-Book Payout (POL Paybill voucher with no matching approved Paybill record)
            SELECT 
                pol.pol_bill_id as Bill_ID,
                pol.pol_acc as Account_Number,
                NULL as Registered_PayBill_Account,
                pol.pol_acc as Disbursed_POL_Account,
                NULL as PayBill_Employee_Name,
                NULL as PayBill_Employee_Code,
                pol.pol_party_name as POL_Payee_Name,
                pol.pol_party_code as POL_Party_Code,
                NULL as Designation,
                NULL as PayBill_DDO,
                pol.pol_ddo as POL_DDO,
                NULL as PayBill_Month,
                pol.pol_date as POL_Payment_Date,
                NULL as PayBill_Gross,
                NULL as PayBill_Deduction,
                NULL as PayBill_Net_Salary,
                pol.pol_amount as POL_Amount_Paid,
                pol.pol_amount as Net_Difference,
                pol.pol_utr as UTR_Number,
                pol.pol_vch_no as POL_Voucher_No,
                pol.pol_bill_ref as POL_Bill_Reference,
                pol.pol_ifsc as IFSC_Code,
                pol.pol_mode as Payment_Mode,
                'CR-04: OFF_THE_BOOK_PAYOUT' as Audit_Flag,
                'UNSANCTIONED SALARY DRAWAL: POL voucher drawn under Paybill classification without any approved Paybill entry in dataset.' as Audit_Finding
            FROM pol_stage pol
            WHERE NOT EXISTS (SELECT 1 FROM pay_stage p WHERE p.pay_acc = pol.pol_acc)
              AND (pol.pol_bill_type ILIKE '%pay%bill%' OR pol.pol_bill_ref ILIKE '%pay%bill%')

            UNION ALL

            -- Branch 4: Unrealized Paybill (Paybill passed with Net Salary, but no POL disbursement found)
            SELECT 
                p.pay_bill_id as Bill_ID,
                p.pay_acc as Account_Number,
                p.pay_acc as Registered_PayBill_Account,
                NULL as Disbursed_POL_Account,
                p.pay_emp_name as PayBill_Employee_Name,
                p.pay_emp_code as PayBill_Employee_Code,
                NULL as POL_Payee_Name,
                NULL as POL_Party_Code,
                p.pay_desig as Designation,
                p.pay_ddo_name as PayBill_DDO,
                NULL as POL_DDO,
                p.pay_month_year as PayBill_Month,
                NULL as POL_Payment_Date,
                p.pay_gross as PayBill_Gross,
                p.pay_deduction as PayBill_Deduction,
                p.pay_net as PayBill_Net_Salary,
                NULL as POL_Amount_Paid,
                -p.pay_net as Net_Difference,
                NULL as UTR_Number,
                NULL as POL_Voucher_No,
                NULL as POL_Bill_Reference,
                NULL as IFSC_Code,
                NULL as Payment_Mode,
                'CR-05: UNREALIZED_PAYBILL' as Audit_Flag,
                'UNREALIZED DUES: Paybill approved by DDO for ₹' || CAST(p.pay_net AS VARCHAR) || ', but no treasury payment cleared.' as Audit_Finding
            FROM pay_stage p
            WHERE NOT EXISTS (SELECT 1 FROM pol_stage pol WHERE pol.pol_acc = p.pay_acc)
              AND p.pay_net > 0;
            """
            con.execute(master_sql)

            self._push_call("onCrossReconProgress", {"percent": 70, "message": "Evaluating CR-03 Dual Salary & CR-06 Contingency Rules..."})

            # 3. Check CR-03: Dual Salary / Multiple Salary Drawals in Same Month (Optimized Two-Stage CTE)
            con.execute("""
            CREATE TEMP TABLE temp_cr03_dual_salary AS
            WITH pol_sal AS (
                SELECT 
                    pol_acc,
                    pol_party_name,
                    pol_amount,
                    pol_vch_no,
                    pol_date,
                    COALESCE(pol_ym, substr(pol_date, 4, 7)) as pay_month,
                    pol_ddo
                FROM pol_stage
                WHERE pol_bill_type ILIKE '%pay%bill%'
                  AND pol_amount > 5000
                  AND pol_party_name NOT ILIKE '%NPS%'
                  AND pol_party_name NOT ILIKE '%DIRECTOR%'
                  AND pol_party_name NOT ILIKE '%COMMISSIONER%'
                  AND pol_party_name NOT ILIKE '%SECRETARY%'
                  AND pol_party_name NOT ILIKE '%COLLECTOR%'
                  AND pol_party_name NOT ILIKE '%OFFICER%'
                  AND pol_party_name NOT ILIKE '%POST OFFICE%'
                  AND pol_party_name NOT ILIKE '%LIC%'
                  AND pol_party_name NOT ILIKE '%SOCIETY%'
                  AND pol_party_name NOT ILIKE '%BANK%'
                  AND pol_party_name NOT ILIKE '%TREASURY%'
                  AND pol_party_name NOT ILIKE '%MANAGER%'
                  AND pol_party_name NOT ILIKE '%CORP%'
                  AND pol_party_name NOT ILIKE '%GOVT%'
            ),
            multi_keys AS (
                SELECT pol_acc, pol_party_name, pay_month
                FROM pol_sal
                WHERE pay_month IS NOT NULL AND length(pay_month) >= 6
                GROUP BY pol_acc, pol_party_name, pay_month
                HAVING COUNT(DISTINCT pol_vch_no) > 1 OR COUNT(DISTINCT pol_ddo) > 1
            )
            SELECT 
                s.pol_acc as Account_Number,
                s.pol_party_name as PayBill_Employee_Name,
                s.pol_party_name as POL_Payee_Name,
                '' as PayBill_Employee_Code,
                s.pay_month as PayBill_Month,
                string_agg(DISTINCT s.pol_ddo, ', ') as POL_DDO,
                COUNT(DISTINCT s.pol_vch_no) as vouchers_in_month_count,
                COUNT(DISTINCT s.pol_ddo) as ddos_in_month_count,
                SUM(s.pol_amount) as total_salary_received_in_month,
                SUM(s.pol_amount) as POL_Amount_Paid,
                SUM(s.pol_amount) as Net_Difference,
                NULL as PayBill_Net_Salary,
                string_agg(s.pol_vch_no, ', ') as UTR_Number,
                string_agg(s.pol_vch_no, ', ') as voucher_numbers_list,
                'CR-03: DUAL_SALARY_DRAWAL' as Audit_Flag,
                'DUAL SALARY DRAWAL: Individual employee received ' || CAST(COUNT(DISTINCT s.pol_vch_no) AS VARCHAR) || ' separate salary payments totaling ₹' || CAST(SUM(s.pol_amount) AS VARCHAR) || ' across ' || CAST(COUNT(DISTINCT s.pol_ddo) AS VARCHAR) || ' DDO(s) in month ' || s.pay_month as Audit_Finding
            FROM pol_sal s
            INNER JOIN multi_keys k 
               ON s.pol_acc = k.pol_acc 
              AND s.pol_party_name = k.pol_party_name 
              AND s.pay_month = k.pay_month
            GROUP BY s.pol_acc, s.pol_party_name, s.pay_month;
            """)

            self._push_call("onCrossReconProgress", {"percent": 80, "message": "Persisting Unified Master Dataset into Workspace Session..."})

            # Persist master database for permanent session querying
            session_recon_dir = self._get_recon_dir(create=True)
            recon_db_path = os.path.join(session_recon_dir, "unified_reconciliation.db")

            con.execute(f"ATTACH '{recon_db_path.replace('\\', '/')}' AS recon_store (TYPE SQLITE);")
            con.execute("DROP TABLE IF EXISTS recon_store.unified_audit_master;")
            con.execute("CREATE TABLE recon_store.unified_audit_master AS SELECT * FROM temp_unified_master;")
            con.execute("DROP TABLE IF EXISTS recon_store.cr03_dual_salary;")
            con.execute("CREATE TABLE recon_store.cr03_dual_salary AS SELECT * FROM temp_cr03_dual_salary;")
            try:
                con.close()
            except Exception:
                pass
            con = None

            # Index SQLite tables for sub-millisecond retrieval and pagination
            with sqlite3.connect(recon_db_path, timeout=30.0) as s_con:
                s_con.execute("CREATE INDEX IF NOT EXISTS idx_uam_flag ON unified_audit_master(Audit_Flag);")
                s_con.execute("CREATE INDEX IF NOT EXISTS idx_uam_acc ON unified_audit_master(Account_Number);")
                s_con.execute("CREATE INDEX IF NOT EXISTS idx_cr03_acc ON cr03_dual_salary(Account_Number);")

                # Compute summary stats directly in SQL (sub-second execution without RAM bloat)
                s_cur = s_con.cursor()
                s_cur.execute("""
                SELECT 
                    COUNT(*) as total_unified,
                    COUNT(CASE WHEN Audit_Flag LIKE 'CR-%' THEN 1 END) as total_flagged,
                    COUNT(CASE WHEN Audit_Flag = 'CR-01: GHOST_DIVERTED_ACCOUNT' THEN 1 END) as cr01_count,
                    COALESCE(SUM(CASE WHEN Audit_Flag = 'CR-01: GHOST_DIVERTED_ACCOUNT' THEN POL_Amount_Paid END), 0.0) as cr01_amount,
                    COUNT(CASE WHEN Audit_Flag = 'CR-02: EXCESS_TREASURY_DRAWAL' THEN 1 END) as cr02_count,
                    COALESCE(SUM(CASE WHEN Audit_Flag = 'CR-02: EXCESS_TREASURY_DRAWAL' THEN abs(Net_Difference) END), 0.0) as cr02_variance,
                    COUNT(CASE WHEN Audit_Flag = 'CR-04: OFF_THE_BOOK_PAYOUT' THEN 1 END) as cr04_count,
                    COALESCE(SUM(CASE WHEN Audit_Flag = 'CR-04: OFF_THE_BOOK_PAYOUT' THEN POL_Amount_Paid END), 0.0) as cr04_amount,
                    COUNT(CASE WHEN Audit_Flag = 'CR-05: UNREALIZED_PAYBILL' THEN 1 END) as cr05_count,
                    COALESCE(SUM(CASE WHEN Audit_Flag = 'CR-05: UNREALIZED_PAYBILL' THEN PayBill_Net_Salary END), 0.0) as cr05_amount,
                    COUNT(CASE WHEN Audit_Flag = 'CR-06: VENDOR_FUNDS_TO_STAFF' THEN 1 END) as cr06_count,
                    COALESCE(SUM(CASE WHEN Audit_Flag = 'CR-06: VENDOR_FUNDS_TO_STAFF' THEN POL_Amount_Paid END), 0.0) as cr06_amount
                FROM unified_audit_master;
                """)
                sm = s_cur.fetchone()

                s_cur.execute("""
                SELECT COUNT(*), COALESCE(SUM(total_salary_received_in_month), 0.0)
                FROM cr03_dual_salary;
                """)
                sc3 = s_cur.fetchone()

                # Extract targeted working DataFrames for in-memory caching (capped at 50,000 to protect RAM)
                df_cr01 = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag = 'CR-01: GHOST_DIVERTED_ACCOUNT' LIMIT 50000;", s_con)
                df_cr02 = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag = 'CR-02: EXCESS_TREASURY_DRAWAL' LIMIT 50000;", s_con)
                df_cr03 = pd.read_sql_query("SELECT * FROM cr03_dual_salary LIMIT 50000;", s_con)
                df_cr04 = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag = 'CR-04: OFF_THE_BOOK_PAYOUT' LIMIT 50000;", s_con)
                df_cr05 = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag = 'CR-05: UNREALIZED_PAYBILL' LIMIT 50000;", s_con)
                df_cr06 = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag = 'CR-06: VENDOR_FUNDS_TO_STAFF' LIMIT 50000;", s_con)
                df_all = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag LIKE 'CR-%' LIMIT 50000;", s_con)
                df_master = pd.read_sql_query("SELECT * FROM unified_audit_master LIMIT 50000;", s_con)

                # Fetch top 2500 rows for immediate IPC display
                df_init_view = pd.read_sql_query("SELECT * FROM unified_audit_master WHERE Audit_Flag LIKE 'CR-%' LIMIT 2500;", s_con)
                if df_init_view.empty:
                    df_init_view = pd.read_sql_query("SELECT * FROM unified_audit_master LIMIT 2500;", s_con)

            stats = {
                "total_unified_records": int(sm[0]),
                "total_flagged_cases": int(sm[1]),
                "cr01_diverted_accounts": int(sm[2]),
                "cr01_amount": float(sm[3]),
                "cr02_excess_drawals": int(sm[4]),
                "cr02_variance": float(sm[5]),
                "cr03_dual_salaries": int(sc3[0]),
                "cr03_amount": float(sc3[1]),
                "cr04_off_the_book": int(sm[6]),
                "cr04_amount": float(sm[7]),
                "cr05_unrealized_bills": int(sm[8]),
                "cr05_amount": float(sm[9]),
                "cr06_vendor_to_staff": int(sm[10]),
                "cr06_amount": float(sm[11]),
            }
            self._summary_stats = stats
            self._dataset_metadata = {
                "pol_path": resolved_pol,
                "payroll_path": resolved_pay,
                "reconciled_at": datetime.datetime.now().strftime("%d-%b-%Y %H:%M:%S"),
                "master_db": recon_db_path
            }

            # Cache in memory
            self._results_cache = {
                "MASTER": df_master,
                "ALL": df_all,
                "CR_01": df_cr01,
                "CR_02": df_cr02,
                "CR_03": df_cr03,
                "CR_04": df_cr04,
                "CR_05": df_cr05,
                "CR_06": df_cr06,
            }

            try:
                from infrastructure.db_manager import trim_process_memory
                trim_process_memory()
            except Exception:
                pass

            # Safe IPC windowing
            clean_rows, clean_cols = clean_df_for_json(df_init_view, limit=2500)

            data = {
                "stats": stats,
                "metadata": self._dataset_metadata,
                "rows": clean_rows,
                "columns": clean_cols,
                "total_count": stats["total_flagged_cases"] if stats["total_flagged_cases"] > 0 else stats["total_unified_records"],
                "is_windowed": stats["total_flagged_cases"] > 2500,
                "error": None
            }

            self._push_call("onCrossReconProgress", {"percent": 100, "message": "Unified Master Dataset Created & Forensic Checks Complete!"})
            self._push_call("onCrossReconComplete", data)

        except Exception as e:
            import traceback
            traceback.print_exc()
            self._push_call("onCrossReconError", {"message": f"Cross-Reconciliation error: {str(e)}"})
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
            with self._lock:
                self._is_running = False

    # ── Paginated / Filtered Querying for UI ──────────────────────────────
    def get_reconciliation_page(self, check_id="ALL", offset=0, limit=2500, search=""):
        """Returns sliced records (up to 2,500) for safe IPC transmission."""
        recon_db_path = self._find_recon_db()

        # High-speed indexed SQLite path for multi-million row scalability
        if recon_db_path and os.path.exists(recon_db_path):
            try:
                table_map = {
                    "CR_03": ("cr03_dual_salary", "1=1", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "UTR_Number"]),
                    "MASTER": ("unified_audit_master", "1=1", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No", "UTR_Number"]),
                    "ALL": ("unified_audit_master", "Audit_Flag LIKE 'CR-%'", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No", "UTR_Number"]),
                    "CR_01": ("unified_audit_master", "Audit_Flag = 'CR-01: GHOST_DIVERTED_ACCOUNT'", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No"]),
                    "CR_02": ("unified_audit_master", "Audit_Flag = 'CR-02: EXCESS_TREASURY_DRAWAL'", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No"]),
                    "CR_04": ("unified_audit_master", "Audit_Flag = 'CR-04: OFF_THE_BOOK_PAYOUT'", ["Account_Number", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No"]),
                    "CR_05": ("unified_audit_master", "Audit_Flag = 'CR-05: UNREALIZED_PAYBILL'", ["Account_Number", "PayBill_Employee_Name", "PayBill_DDO"]),
                    "CR_06": ("unified_audit_master", "Audit_Flag = 'CR-06: VENDOR_FUNDS_TO_STAFF'", ["Account_Number", "PayBill_Employee_Name", "POL_Payee_Name", "POL_DDO", "POL_Voucher_No"]),
                }
                table, base_where, search_cols = table_map.get(check_id, table_map["ALL"])
                where_clause = base_where
                params = []

                if search and search.strip():
                    term = f"%{search.strip()}%"
                    or_part = " OR ".join([f"{c} LIKE ?" for c in search_cols])
                    where_clause += f" AND ({or_part})"
                    params.extend([term] * len(search_cols))

                with sqlite3.connect(recon_db_path, timeout=30.0) as con:
                    cur = con.cursor()
                    cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {where_clause};", params)
                    total_count = cur.fetchone()[0]

                    sql = f"SELECT * FROM {table} WHERE {where_clause} LIMIT {limit} OFFSET {offset};"
                    df_page = pd.read_sql_query(sql, con, params=params)

                rows, cols = clean_df_for_json(df_page, offset=0, limit=limit)
                return {
                    "rows": rows,
                    "columns": cols,
                    "total_count": total_count,
                    "offset": offset,
                    "limit": limit
                }
            except Exception:
                pass

        # In-memory DataFrame fallback
        df = self._results_cache.get(check_id, self._results_cache.get("ALL", pd.DataFrame()))
        if df is None or df.empty:
            return {"rows": [], "columns": [], "total_count": 0}

        df_filtered = df
        if search and search.strip():
            s = search.strip().lower()
            try:
                col_masks = [df[c].astype(str).str.lower().str.contains(s, regex=False, na=False).values for c in df.columns]
                if col_masks:
                    mask = np.column_stack(col_masks).any(axis=1)
                    df_filtered = df[mask]
            except Exception:
                mask = df.astype(str).apply(lambda row: row.str.lower().str.contains(s).any(), axis=1)
                df_filtered = df[mask]

        rows, cols = clean_df_for_json(df_filtered, offset=offset, limit=limit)
        return {
            "rows": rows,
            "columns": cols,
            "total_count": len(df_filtered),
            "offset": offset,
            "limit": limit
        }

    # ── Multi-Sheet Excel CAG Audit Report Exporter ───────────────────────
    def export_reconciliation_report(self, filepath=None, unmask_accounts=False, mask_sensitive=None):
        """Generates a professional multi-sheet CAG audit report."""
        from services.privacy_masker import (
            is_aadhaar_column, is_account_column, is_text_scan_column,
            mask_aadhaar_value, mask_account_value, mask_embedded_sensitive_text,
        )
        if mask_sensitive is not None:
            effective_mask = bool(mask_sensitive)
        else:
            effective_mask = not bool(unmask_accounts)
        recon_db_path = self._find_recon_db()
        has_db = bool(recon_db_path and os.path.exists(recon_db_path))

        if (not self._results_cache or "MASTER" not in self._results_cache) and not has_db:
            return {"error": "No reconciliation results to export. Please run analysis first."}

        target_file = filepath
        if not target_file:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            default_name = f"POL_PayBill_Cross_Audit_Report_{ts}.xlsx"
            if getattr(self, "api", None) and hasattr(self.api, "save_file_dialog"):
                target_file = self.api.save_file_dialog(default_name)
                if not target_file:
                    return {"cancelled": True}
            else:
                export_dir = resolve_default_export_dir(settings=self._active_settings(), create=True)
                target_file = os.path.join(export_dir, default_name)
        if not str(target_file).lower().endswith((".xlsx", ".xls")):
            target_file = f"{target_file}.xlsx"

        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
            from openpyxl.utils import get_column_letter
            from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

            wb = openpyxl.Workbook()
            wb.remove(wb.active)

            header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            kpi_title_font = Font(name="Calibri", size=11, bold=True, color="1E3A8A")
            kpi_val_font = Font(name="Calibri", size=15, bold=True, color="0F172A")

            # 1. Executive Summary Sheet
            ws_sum = wb.create_sheet(title="Executive Summary")
            ws_sum.views.sheetView[0].showGridLines = True

            ws_sum.cell(row=2, column=2, value="POL ⇄ PayBill Cross-Audit & Forensic Reconciliation Report").font = Font(name="Calibri", size=16, bold=True, color="1E3A8A")
            ws_sum.cell(row=3, column=2, value=f"Generated on: {datetime.datetime.now().strftime('%d %b %Y, %I:%M %p')} | TI Studio Pro v3.3").font = Font(name="Calibri", size=10, italic=True, color="64748B")

            kpis = [
                ("Total Unified Records Processed", f"{self._summary_stats.get('total_unified_records', 0):,}", "Master PayBill and POL combined records"),
                ("Total Forensic Anomalies Flagged", f"{self._summary_stats.get('total_flagged_cases', 0):,}", "High-risk audit findings requiring field explanation"),
                ("CR-01: Diverted Salary Credits (Ghost)", f"{self._summary_stats.get('cr01_diverted_accounts', 0):,}", f"Value: ₹{self._summary_stats.get('cr01_amount', 0):,.2f}"),
                ("CR-02: Excess / Inflated Treasury Drawals", f"{self._summary_stats.get('cr02_excess_drawals', 0):,}", f"Discrepancy: ₹{self._summary_stats.get('cr02_variance', 0):,.2f}"),
                ("CR-03: Dual Salary Drawals in Same Month", f"{self._summary_stats.get('cr03_dual_salaries', 0):,}", f"Total: ₹{self._summary_stats.get('cr03_amount', 0):,.2f}"),
                ("CR-04: Off-the-Book Payouts (No Paybill)", f"{self._summary_stats.get('cr04_off_the_book', 0):,}", f"Value: ₹{self._summary_stats.get('cr04_amount', 0):,.2f}"),
                ("CR-05: Unrealized Paybills (Pending)", f"{self._summary_stats.get('cr05_unrealized_bills', 0):,}", f"Value: ₹{self._summary_stats.get('cr05_amount', 0):,.2f}"),
                ("CR-06: Vendor Funds to Staff Accounts", f"{self._summary_stats.get('cr06_vendor_to_staff', 0):,}", f"Value: ₹{self._summary_stats.get('cr06_amount', 0):,.2f}"),
            ]

            row_idx = 5
            for title, val, sub in kpis:
                ws_sum.cell(row=row_idx, column=2, value=title).font = kpi_title_font
                ws_sum.cell(row=row_idx+1, column=2, value=val).font = kpi_val_font
                ws_sum.cell(row=row_idx+2, column=2, value=sub).font = Font(name="Calibri", size=9, color="64748B")
                row_idx += 4

            ws_sum.column_dimensions['B'].width = 50

            # 2. Detail Check Sheets (complete data — split automatically if exceeding Excel sheet row capacity)
            def get_sheet_df(check_key, table_name, where_clause):
                if has_db:
                    try:
                        with sqlite3.connect(recon_db_path, timeout=30.0) as s_con:
                            return pd.read_sql_query(f"SELECT * FROM {table_name} WHERE {where_clause};", s_con)
                    except Exception:
                        pass
                cached = self._results_cache.get(check_key)
                if cached is not None and not cached.empty:
                    return cached
                return pd.DataFrame()

            base_sheets = [
                ("CR-01 Diverted Accounts", get_sheet_df("CR_01", "unified_audit_master", "Audit_Flag = 'CR-01: GHOST_DIVERTED_ACCOUNT'")),
                ("CR-02 Excess Drawals", get_sheet_df("CR_02", "unified_audit_master", "Audit_Flag = 'CR-02: EXCESS_TREASURY_DRAWAL'")),
                ("CR-03 Dual Salaries", get_sheet_df("CR_03", "cr03_dual_salary", "1=1")),
                ("CR-04 Off-the-Book Payouts", get_sheet_df("CR_04", "unified_audit_master", "Audit_Flag = 'CR-04: OFF_THE_BOOK_PAYOUT'")),
                ("CR-05 Unrealized Paybills", get_sheet_df("CR_05", "unified_audit_master", "Audit_Flag = 'CR-05: UNREALIZED_PAYBILL'")),
                ("CR-06 Vendor to Staff", get_sheet_df("CR_06", "unified_audit_master", "Audit_Flag = 'CR-06: VENDOR_FUNDS_TO_STAFF'")),
                ("Unified Master Dataset", get_sheet_df("MASTER", "unified_audit_master", "1=1")),
            ]

            MAX_SHEET_ROWS = 1000000
            sheets = []
            for s_title, s_df in base_sheets:
                if s_df is None or s_df.empty:
                    continue
                n_rows = len(s_df)
                if n_rows > MAX_SHEET_ROWS:
                    num_parts = (n_rows + MAX_SHEET_ROWS - 1) // MAX_SHEET_ROWS
                    for p_idx in range(num_parts):
                        suffix = f" - Part {p_idx + 1}"
                        part_title = f"{s_title[:31 - len(suffix)]}{suffix}"
                        sheets.append((part_title, s_df.iloc[p_idx * MAX_SHEET_ROWS:(p_idx + 1) * MAX_SHEET_ROWS]))
                else:
                    sheets.append((s_title[:31], s_df))

            for s_title, export_df in sheets:
                if export_df is None or export_df.empty:
                    continue

                ws = wb.create_sheet(title=s_title)
                ws.views.sheetView[0].showGridLines = True

                headers = list(export_df.columns)
                clean_headers = [ILLEGAL_CHARACTERS_RE.sub('', str(h).replace("_", " ")) for h in headers]
                ws.append(clean_headers)

                for col_idx in range(1, len(clean_headers) + 1):
                    c = ws.cell(row=1, column=col_idx)
                    c.fill = header_fill
                    c.font = header_font
                    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

                col_types = []
                for h in headers:
                    hl = h.lower()
                    if is_account_column(h): col_types.append("account")
                    elif is_aadhaar_column(h): col_types.append("aadhaar")
                    elif any(kw in hl for kw in ["amount", "salary", "gross", "net", "deduction", "difference", "variance"]): col_types.append("currency")
                    elif is_text_scan_column(h): col_types.append("scan_text")
                    else: col_types.append("text")

                for row in export_df.itertuples(index=False):
                    clean_row = []
                    for c_idx, val in enumerate(row):
                        t = col_types[c_idx]
                        if val is None:
                            clean_row.append("")
                        elif t == "currency":
                            if isinstance(val, (int, float)) and not (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
                                clean_row.append(round(float(val), 2))
                            else:
                                val_s = str(val).replace(",", "").strip()
                                try: clean_row.append(round(float(val_s), 2))
                                except Exception: clean_row.append(ILLEGAL_CHARACTERS_RE.sub('', val_s))
                        elif t == "account":
                            val_str = str(val).strip()
                            if val_str.endswith(".0"): val_str = val_str[:-2]
                            if effective_mask:
                                val_str = str(mask_account_value(val_str))
                            clean_row.append(ILLEGAL_CHARACTERS_RE.sub('', val_str))
                        elif t == "aadhaar":
                            val_str = str(val).strip()
                            if effective_mask:
                                val_str = str(mask_aadhaar_value(val_str))
                            clean_row.append(ILLEGAL_CHARACTERS_RE.sub('', val_str))
                        elif t == "scan_text":
                            val_str = str(val) if str(val).lower() != "nan" else ""
                            if effective_mask and val_str:
                                val_str = mask_embedded_sensitive_text(val_str)
                            clean_row.append(ILLEGAL_CHARACTERS_RE.sub('', val_str))
                        else:
                            if isinstance(val, (int, float)) and not (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
                                clean_row.append(val)
                            else:
                                val_str = str(val) if str(val).lower() != "nan" else ""
                                clean_row.append(ILLEGAL_CHARACTERS_RE.sub('', val_str))
                    ws.append(clean_row)

                for col_idx, h in enumerate(clean_headers, 1):
                    col_letter = get_column_letter(col_idx)
                    max_len = len(h)
                    for r_idx in range(2, min(52, ws.max_row + 1)):
                        cell_val = ws.cell(row=r_idx, column=col_idx).value
                        if cell_val is not None: max_len = max(max_len, len(str(cell_val)))
                    ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 40)

            wb.save(target_file)
            return {
                "success": True,
                "filepath": target_file,
                "filename": os.path.basename(target_file),
                "message": f"Cross-Audit report exported successfully to {target_file}"
            }

        except Exception as e:
            return {"error": f"Failed to export reconciliation report: {str(e)}"}

    # ── Legacy Ghost Employee Compatibility ───────────────────────────────
    def run_ghost_employee_check(self, custom_params=None):
        """Maintains backward compatibility for quick single-check executions."""
        pol_db = self._resolve_pol_db(custom_params.get("pol_db") if custom_params else None)
        payroll_db = self._resolve_payroll_db(custom_params.get("payroll_db") if custom_params else None)

        if not pol_db or not os.path.exists(pol_db):
            return {"error": "POL payments database not found."}
        if not payroll_db or not os.path.exists(payroll_db):
            return {"error": "PayRoll salary database not found."}

        con = duckdb.connect()
        con.execute("PRAGMA memory_limit='1GB'; PRAGMA threads=4;")
        clean_pol = os.path.abspath(pol_db).replace('\\', '/')
        clean_pay = os.path.abspath(payroll_db).replace('\\', '/')

        try:
            con.execute(f"ATTACH '{clean_pol}' AS pol_db (TYPE SQLITE, READ_ONLY);")
            con.execute(f"ATTACH '{clean_pay}' AS pay_db (TYPE SQLITE, READ_ONLY);")

            all_tables = con.execute("SHOW ALL TABLES;").fetchall()
            pol_tables = [r[2] for r in all_tables if r[0] == 'pol_db']
            pay_tables = [r[2] for r in all_tables if r[0] == 'pay_db']

            if "ddo_payments" not in pol_tables:
                return {"error": "POL database has no 'ddo_payments' table."}

            target_pay_table = next((t for t in ("salary_data", "salary_records", "clean_salary_data", "master_employees") if t in pay_tables), None)
            if not target_pay_table:
                return {"error": "PayRoll database has no salary records table."}

            sql = f"""
            CREATE TEMP TABLE pol_payroll_matches AS
            WITH pol_non_salary AS (
                SELECT 
                    ltrim(regexp_replace(trim(CAST(Account_Number AS VARCHAR)), '\\.0$', ''), '0') as _acc,
                    trim(CAST(Party_Name AS VARCHAR)) as pol_party_name,
                    trim(CAST(Party_Code AS VARCHAR)) as pol_party_code,
                    trim(CAST(Voucher_Number AS VARCHAR)) as pol_vch_no,
                    TRY_CAST(replace(replace(CAST(Amount_Paid AS VARCHAR), ',', ''), ' ', '') AS DOUBLE) as pol_amount,
                    trim(CAST(COALESCE(Bill_Type, '') AS VARCHAR)) as pol_bill_type,
                    COALESCE(NULLIF(trim(CAST(VLC_DDO_CD AS VARCHAR)), ''), 'UNKNOWN') as pol_ddo
                FROM pol_db.ddo_payments
                WHERE Account_Number IS NOT NULL 
                  AND trim(CAST(Account_Number AS VARCHAR)) != ''
                  AND lower(trim(CAST(Account_Number AS VARCHAR))) != 'nan'
                  AND trim(CAST(Account_Number AS VARCHAR)) != '0'
            ),
            pay_emp AS (
                SELECT 
                    ltrim(regexp_replace(trim(CAST(Bank_A_c_No AS VARCHAR)), '\\.0$', ''), '0') as _acc,
                    trim(CAST(Employee_Name AS VARCHAR)) as payroll_emp_name,
                    trim(CAST(Employee_Code AS VARCHAR)) as payroll_emp_code,
                    trim(CAST(Designation AS VARCHAR)) as payroll_designation,
                    trim(CAST(COALESCE(ddo_name, ddo_code) AS VARCHAR)) as payroll_ddo
                FROM pay_db."{target_pay_table}"
                WHERE Bank_A_c_No IS NOT NULL 
                  AND trim(CAST(Bank_A_c_No AS VARCHAR)) != ''
                  AND trim(CAST(Bank_A_c_No AS VARCHAR)) != '0'
                GROUP BY 
                    ltrim(regexp_replace(trim(CAST(Bank_A_c_No AS VARCHAR)), '\\.0$', ''), '0'),
                    trim(CAST(Employee_Name AS VARCHAR)),
                    trim(CAST(Employee_Code AS VARCHAR)),
                    trim(CAST(Designation AS VARCHAR)),
                    trim(CAST(COALESCE(ddo_name, ddo_code) AS VARCHAR))
            )
            SELECT 
                p._acc as Account_Number,
                e.payroll_emp_name as Employee_Name,
                e.payroll_emp_code as Employee_Code,
                p.pol_party_name as POL_Beneficiary_Name,
                p.pol_party_code as POL_Party_Code,
                e.payroll_designation as Designation,
                e.payroll_ddo as PayRoll_DDO,
                p.pol_ddo as POL_DDO,
                p.pol_amount as POL_Payment_Amount,
                p.pol_bill_type as POL_Bill_Type,
                p.pol_vch_no as POL_Voucher_No
            FROM pol_non_salary p
            INNER JOIN pay_emp e ON p._acc = e._acc;
            """
            con.execute(sql)
            df = con.execute("SELECT * FROM pol_payroll_matches;").df()

            clean_rows, clean_cols = clean_df_for_json(df, limit=2500)
            return {
                "total_cases": len(df),
                "unique_accounts": int(df["Account_Number"].nunique()) if not df.empty else 0,
                "rows": clean_rows,
                "columns": clean_cols,
                "is_windowed": len(df) > 2500,
                "error": None
            }
        except Exception as e:
            return {"error": str(e)}
        finally:
            try:
                con.close()
            except Exception:
                pass
            con = None
            try:
                from infrastructure.db_manager import trim_process_memory
                trim_process_memory()
            except Exception:
                pass
