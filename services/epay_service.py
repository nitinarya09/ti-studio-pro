# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Epay Service
Handles headless e-payment download automation, opening voucher and account folders,
e-payment verified status analysis, duplicate detection, and Voucher Downloader (VouD).
"""
import os
import sys
import json
import re
import shutil
import sqlite3
import threading
import traceback
import subprocess
import pandas as pd
from services.common import (
    BASE_DIR, EXE_DIR, get_real_desktop, get_all_desktop_dirs, clean_df_for_json,
    resolve_user_data_dir, is_managed_voud_excel_path, WindowBridgeProxy
)


class MockEpayPanel:
    def __init__(self, api, flag_num):
        self.api = api
        self.flag_num = int(flag_num)
        self.is_mock = True

    def log(self, text, color=None):
        self.api._push_call("onEpayProgress", {"message": text, "color": color})

    def show_info(self, title, text):
        self.api._push_call("onEpayFinished", {"title": title, "message": text})

    def show_error(self, title, text):
        self.api._push_call("onEpayError", {"title": title, "message": text})


class MockEpayApp:
    def __init__(self, api, total_records):
        self.api = api
        self.is_mock = True
        self.stop_requested = False
        self.pause_requested = False
        self.total_records = total_records

        self.success_count = 0
        self.skip_count = 0
        self.fail_count = 0
        self.processed_count = 0

    def log(self, text, color=None):
        self.api._push_call("onEpayLog", {"text": text, "color": color})

        total_match = re.search(r"Downloading\s+\d+/(\d+)", text)
        if total_match:
            self.total_records = int(total_match.group(1))

        comp_match = re.search(r"Saved:\s*(\d+),\s*Skipped:\s*(\d+),\s*Failed:\s*(\d+)", text)
        if comp_match:
            saved, skipped, failed = int(comp_match.group(1)), int(comp_match.group(2)), int(comp_match.group(3))
            self.success_count = saved
            self.skip_count = skipped
            self.fail_count = failed
            self.processed_count = saved + skipped + failed
            self.total_records = self.processed_count

            self.api._push_call("onEpayStats", {
                "success": self.success_count,
                "skipped": self.skip_count,
                "failed": self.fail_count,
                "progress": 100.0,
                "processed": self.processed_count,
                "total": self.total_records,
                "current": "Completed!"
            })

    def custom_print(self, *args, **kwargs):
        msg = " ".join(str(x) for x in args)
        color = "#cbd5e1"
        if "successfully" in msg.lower() or "✅" in msg:
            color = "#34d399"
            self.success_count += 1
            self.processed_count += 1
        elif "skipping" in msg.lower() or "no records" in msg.lower() or "no data" in msg.lower() or "skipped" in msg.lower():
            color = "#fbbf24"
            self.skip_count += 1
            self.processed_count += 1
        elif "error" in msg.lower() or "failed" in msg.lower() or "not found" in msg.lower() or "❌" in msg:
            color = "#f87171"
            self.fail_count += 1
            self.processed_count += 1
        elif "starting" in msg.lower() or "resolving" in msg.lower() or "⏳" in msg or "⚡" in msg:
            color = "#38bdf8"

        self.log(msg, color)
        pct = (self.processed_count / self.total_records) * 100 if self.total_records > 0 else 0
        self.api._push_call("onEpayStats", {
            "success": self.success_count,
            "skipped": self.skip_count,
            "failed": self.fail_count,
            "progress": pct,
            "processed": self.processed_count,
            "total": self.total_records,
            "current": f"Processing record... ({self.processed_count} of {self.total_records})"
        })

    def update_stats(self, success, skipped, failed, processed, total, current_msg=""):
        self.success_count = success
        self.skip_count = skipped
        self.fail_count = failed
        self.processed_count = processed
        if total > 0:
            self.total_records = total
        pct = (self.processed_count / self.total_records) * 100.0 if self.total_records > 0 else 0.0
        if pct > 100.0:
            pct = 100.0
        self.api._push_call("onEpayStats", {
            "success": self.success_count,
            "skipped": self.skip_count,
            "failed": self.fail_count,
            "progress": pct,
            "processed": self.processed_count,
            "total": self.total_records,
            "current": current_msg or f"Processing record ({self.processed_count} of {self.total_records})"
        })

    def show_info(self, title, text):
        self.api._push_call("onEpayFinishedMsg", {"title": title, "message": text})

    def show_error(self, title, text):
        self.api._push_call("onEpayErrorMsg", {"title": title, "message": text})


def sync_sibling_folders(folder_a, folder_b):
    """
    Copies missing files between folder_a and folder_b (e.g. between an E-Pay folder
    containing epay_*.xls and a VouD folder containing *.pdf).
    Does not overwrite existing files; preserves timestamps.
    """
    if not folder_a or not folder_b or os.path.abspath(folder_a) == os.path.abspath(folder_b):
        return
    if not (os.path.isdir(folder_a) and os.path.isdir(folder_b)):
        return

    import shutil
    try:
        files_a = {f for f in os.listdir(folder_a) if os.path.isfile(os.path.join(folder_a, f))}
        files_b = {f for f in os.listdir(folder_b) if os.path.isfile(os.path.join(folder_b, f))}

        for f in files_b:
            if f not in files_a:
                src = os.path.join(folder_b, f)
                dst = os.path.join(folder_a, f)
                try:
                    shutil.copy2(src, dst)
                    files_a.add(f)
                except Exception:
                    pass

        for f in files_a:
            if f not in files_b:
                src = os.path.join(folder_a, f)
                dst = os.path.join(folder_b, f)
                try:
                    shutil.copy2(src, dst)
                    files_b.add(f)
                except Exception:
                    pass
    except Exception as ex:
        print(f"Error syncing sibling folders {folder_a} <-> {folder_b}: {ex}")


def extract_voucher_token(folder_or_suf):
    """
    Robustly extracts the numeric voucher token from any folder name, composite voucher string,
    or suffix, correctly handling:
    - Composite names: {sr}_{try}_{mh}_{mfy}_{vch} (e.g. '1_330_8009_102025-26_0075' -> '75')
    - Standard names: {sr}_{try}_{mh}_{mon}_{yr}_{vch} (e.g. '1_330_8009_10_2025_0075' -> '75')
    - Legacy / amount-appended names: {sr}_{try}_{mh}_{mon}_{yr}_{vch}_{amt} (e.g. '1_330_8009_10_2025_0075_300000' -> '75')
    - Short form: {sr}_{vch} (e.g. '347688_0075' -> '75')
    - Plain voucher number: '0075' -> '75'
    """
    if not folder_or_suf:
        return ""
    s = str(folder_or_suf).strip()
    s = os.path.basename(s) if ("/" in s or "\\" in s) else s

    m_sr = re.match(r"^\d+_(.+)$", s)
    rest = m_sr.group(1) if m_sr else s

    m_comp = re.search(r"\d{6}-\d{2}_(\d+)", rest)
    if m_comp:
        return m_comp.group(1).lstrip("0") or "0"

    parts = rest.split("_")
    if not parts:
        return ""

    if len(parts) >= 5 and parts[-1].isdigit() and parts[-2].isdigit():
        amt_cand = int(parts[-1])
        vch_cand = parts[-2]
        if amt_cand >= 100 and len(vch_cand) <= 5:
            return vch_cand.lstrip("0") or "0"

    last = parts[-1]
    if last.isdigit():
        return last.lstrip("0") or "0"

    for p in reversed(parts):
        if p.isdigit():
            return p.lstrip("0") or "0"

    return last


def sync_treasury_sibling_folders(treasury_dir):
    """
    Scans treasury_dir for subdirectories sharing the same serial number prefix (e.g. '2226689_0051'
    and '2226689_030_2245_102023-24_0051') or voucher number token and synchronizes files between all siblings.
    Returns the count of synced folder pairs.
    """
    if not treasury_dir or not os.path.isdir(treasury_dir):
        return 0

    import re
    synced_pairs = 0
    synced_pair_keys = set()
    try:
        subdirs = [d for d in os.listdir(treasury_dir) if os.path.isdir(os.path.join(treasury_dir, d))]
        by_sr = {}
        by_vch = {}
        for d in subdirs:
            full_path = os.path.join(treasury_dir, d)
            m = re.match(r"^(\d+)_(.+)$", d)
            if m:
                sr = m.group(1)
                suf = m.group(2)
                by_sr.setdefault(sr, []).append((d, full_path, suf))
                vch_token = extract_voucher_token(suf)
                if len(vch_token) >= 2 or (vch_token != "0" and len(suf) > 2):
                    by_vch.setdefault(vch_token, []).append((d, full_path, suf))

        # 1. Sync siblings sharing same SrNo prefix ONLY IF they belong to the exact same voucher
        for sr, folders in by_sr.items():
            if len(folders) > 1:
                for i in range(len(folders)):
                    for j in range(i + 1, len(folders)):
                        d1_name, d1_path, suf1 = folders[i]
                        d2_name, d2_path, suf2 = folders[j]
                        vch1 = extract_voucher_token(suf1)
                        vch2 = extract_voucher_token(suf2)
                        if vch1 and vch2 and vch1 == vch2:
                            pair_key = tuple(sorted([os.path.abspath(d1_path), os.path.abspath(d2_path)]))
                            if pair_key not in synced_pair_keys:
                                sync_sibling_folders(d1_path, d2_path)
                                synced_pair_keys.add(pair_key)
                                synced_pairs += 1

        # 2. Sync siblings sharing same voucher token across different Sr prefixes (e.g. VouD vs E-Pay) ONLY IF they have the exact same full structured voucher suffix
        for vch_t, folders in by_vch.items():
            if len(folders) > 1:
                for i in range(len(folders)):
                    for j in range(i + 1, len(folders)):
                        d1_name, d1_path, suf1 = folders[i]
                        d2_name, d2_path, suf2 = folders[j]
                        if os.path.abspath(d1_path) == os.path.abspath(d2_path):
                            continue
                        v1 = extract_voucher_token(suf1)
                        v2 = extract_voucher_token(suf2)
                        if not (v1 and v2 and v1 == v2):
                            continue
                        is_struct1 = ("_" in suf1 and len(suf1.split("_")) >= 3)
                        is_struct2 = ("_" in suf2 and len(suf2.split("_")) >= 3)
                        if not (is_struct1 and is_struct2 and suf1.lower() == suf2.lower()):
                            continue
                        try:
                            files1 = set(os.listdir(d1_path))
                            files2 = set(os.listdir(d2_path))
                            has_pdf1 = any(f.lower().endswith('.pdf') for f in files1)
                            has_pdf2 = any(f.lower().endswith('.pdf') for f in files2)
                            has_epay1 = any(f.lower().startswith('epay_') for f in files1)
                            has_epay2 = any(f.lower().startswith('epay_') for f in files2)
                            common_files = (files1.intersection(files2)) - {"SUCCESS.marker"}
                            if common_files or (has_pdf1 and has_epay2) or (has_pdf2 and has_epay1):
                                pair_key = tuple(sorted([os.path.abspath(d1_path), os.path.abspath(d2_path)]))
                                if pair_key not in synced_pair_keys:
                                    sync_sibling_folders(d1_path, d2_path)
                                    synced_pair_keys.add(pair_key)
                                    synced_pairs += 1
                        except Exception:
                            pass
    except Exception as ex:
        print(f"Error syncing treasury sibling folders in {treasury_dir}: {ex}")
    return synced_pairs


def expand_voucher_rows(checked_rows):
    """
    Expands summary rows containing multiple duplicate vouchers (e.g. from Flag 4)
    into individual distinct voucher rows with sequential unique SrNos, ensuring
    each voucher downloads into its own isolated folder without cross-pollution.
    """
    if not checked_rows:
        return []
    
    expanded = []
    comp_pat = re.compile(r"(\d{3})\s*/\s*(\d{4})\s*/\s*(\d{2})(\d{4})-\d{2}\s*/\s*(\d+)")
    seq_sr = 1
    
    for row in checked_rows:
        if not isinstance(row, dict):
            continue
        vch_str = ""
        for k in ["Voucher_Numbers", "voucher_numbers", "Voucher_Number", "voucher_number", "Voucher_No", "voucher_no"]:
            if k in row and row[k] and ("," in str(row[k]) or ";" in str(row[k])):
                vch_str = str(row[k])
                break
        if not vch_str and "Voucher_Numbers" in row and row["Voucher_Numbers"]:
            vch_str = str(row["Voucher_Numbers"])
            
        if vch_str and ("," in vch_str or ";" in vch_str or comp_pat.search(vch_str)):
            delims = re.split(r"[,;]+", vch_str)
            raw_vchs = [v.strip() for v in delims if v.strip()]
            for rv in raw_vchs:
                new_row = dict(row)
                new_row.pop("Voucher_Numbers", None)
                new_row.pop("voucher_numbers", None)
                m = comp_pat.search(rv)
                if m:
                    new_row["Treasury"] = m.group(1)
                    new_row["Major_Head"] = m.group(2)
                    new_row["Month"] = int(m.group(3))
                    new_row["Year"] = int(m.group(4))
                    new_row["Voucher_No"] = m.group(5)
                    new_row["Voucher_Number"] = rv
                else:
                    new_row["Voucher_Number"] = rv
                    clean_v = "".join(c for c in rv if c.isalnum() or c in ("-", "_"))
                    new_row["Voucher_No"] = clean_v
                
                if "Duplicate_Amount" in new_row and ("Amount_Paid" not in new_row or not new_row.get("Amount_Paid")):
                    new_row["Amount_Paid"] = new_row["Duplicate_Amount"]
                    new_row["Amount"] = new_row["Duplicate_Amount"]
                    
                if "Beneficiary_Names" in new_row and ("Party_Name" not in new_row or not new_row.get("Party_Name")):
                    new_row["Party_Name"] = new_row["Beneficiary_Names"]
                    
                new_row["SrNo"] = seq_sr
                new_row["_sr_val"] = seq_sr
                new_row["_fallback_sr"] = seq_sr
                seq_sr += 1
                expanded.append(new_row)
        else:
            new_row = dict(row)
            if "SrNo" not in new_row and "sr_no" not in new_row and "s_no" not in new_row:
                new_row["SrNo"] = seq_sr
                new_row["_sr_val"] = seq_sr
                new_row["_fallback_sr"] = seq_sr
                seq_sr += 1
            expanded.append(new_row)
            
    return expanded


class EpayService:
    def __init__(self, api):
        self.api = api
        self._current_epay_runner = None
        self._epay_analysis_stop_event = None
        self._duplicate_stop_event = None
        self._current_epay_analysis_results = None
        self._scraping_thread = None
        self._stop_scraping_event = None

    @property
    def _settings(self):
        return self.api._settings

    @_settings.setter
    def _settings(self, val):
        if hasattr(self.api, "_settings"):
            self.api._settings = val

    @property
    def _window(self):
        return self.api._window

    @property
    def _push_call(self):
        return self.api._push_call

    # ── E-Payment Downloader ──────────────────────────────────────────────
    def start_epay_download(self, flag_num, checked_rows, min_amount=0, max_workers=5):
        flag_num = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
        try:
            try:
                max_workers = int(max_workers)
            except Exception:
                max_workers = 5

            is_all = (checked_rows is None) or \
                     (isinstance(checked_rows, dict) and checked_rows.get("all_flagged")) or \
                     (isinstance(checked_rows, list) and len(checked_rows) == 0)

            df = None
            if is_all:
                res = self.api._current_results.get(flag_num)
                if res and isinstance(res, dict):
                    df = res.get("detail_df")
                    if df is None or getattr(df, "empty", True):
                        df = res.get("flagged_df")

                import merge_logic
                db_path = self.api.get_active_db_path() if hasattr(self.api, "get_active_db_path") else merge_logic.DB_NAME
                if (df is None or getattr(df, "empty", True)) and db_path and os.path.exists(db_path):
                    try:
                        conn = sqlite3.connect(db_path, timeout=10.0)
                        tbl_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (f"flag_{flag_num}_detail",)).fetchone()
                        if tbl_exists:
                            df = pd.read_sql_query(f'SELECT * FROM "flag_{flag_num}_detail"', conn)
                        conn.close()
                    except Exception as ex:
                        print(f"Error reading flag detail table for epay download: {ex}")

                if (df is None or getattr(df, "empty", True)) and hasattr(self.api, "audit_service"):
                    try:
                        det_res = self.api.audit_service.get_flag_detail_rows(flag_num, offset=0, limit=9999999)
                        if det_res and det_res.get("rows"):
                            df = pd.DataFrame(det_res["rows"])
                    except Exception as ex:
                        print(f"Error reconstructing detail rows for epay download: {ex}")
            else:
                if isinstance(checked_rows, list):
                    df = pd.DataFrame(checked_rows)
                    # Check if required voucher columns (Date of Payment, Voucher Number) are present
                    cols_lower = [str(c).lower() for c in df.columns]
                    has_vch = any("voucher" in c or "vch" in c for c in cols_lower)
                    has_date = any("date" in c for c in cols_lower)
                    if (not has_vch or not has_date) and hasattr(self.api, "audit_service"):
                        acc_col = next((c for c in df.columns if "account" in str(c).lower() or "acc" in str(c).lower() or "ddo" in str(c).lower() or "party" in str(c).lower()), df.columns[0] if len(df.columns) > 0 else None)
                        if acc_col:
                            checked_accs = df[acc_col].astype(str).tolist()
                            det_res = self.api.audit_service.get_flag_detail_rows(flag_num, offset=0, limit=9999999, checked_accounts=checked_accs)
                            if det_res and det_res.get("rows"):
                                df = pd.DataFrame(det_res["rows"])

            if df is None or getattr(df, "empty", True):
                return {"error": "No flagged records available for E-Payment download."}

            if "SrNo" not in df.columns and "sr_no" not in df.columns and "s_no" not in df.columns:
                if "_sr_val" in df.columns:
                    df["SrNo"] = df["_sr_val"]
                elif "_fallback_sr" in df.columns:
                    df["SrNo"] = df["_fallback_sr"]
                else:
                    df["SrNo"] = [i + 1 for i in range(len(df))]

            if min_amount > 0:
                columns = list(df.columns)
                norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}
                amt_col = next((norm_map[cand] for cand in ["amountpaid", "amount", "amtpaid"] if cand in norm_map), None)
                if not amt_col:
                    amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
                if amt_col:
                    try:
                        amt_numeric = pd.to_numeric(
                            df[amt_col].astype(str).str.replace("₹", "").str.replace(",", "").str.strip(),
                            errors="coerce"
                        ).fillna(0.0)
                        df = df[amt_numeric >= min_amount].copy()
                    except Exception:
                        pass

            if df.empty:
                return {"error": f"No records found with amount >= {min_amount}"}

            from epayment_downloader import run_epay_automation
            import epayment_downloader
            mock_app = MockEpayApp(self.api, len(df))
            epayment_downloader.print = mock_app.custom_print

            threading.Thread(
                target=run_epay_automation,
                args=(mock_app, df, f"flag_{flag_num}"),
                kwargs={"max_workers": max_workers},
                daemon=True
            ).start()

            self._current_epay_runner = mock_app
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def _open_directory_in_os(self, path):
        try:
            if not os.path.exists(path):
                os.makedirs(path, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            return True
        except Exception as e:
            print(f"Error opening directory {path}: {e}")
            return False

    def _get_active_treasury_search_dirs(self, row_data=None):
        """
        Returns strictly scoped search directories for the target treasury and active workspace.
        Resolves both active workspace directory and row-specific treasury directory,
        while maintaining strict isolation against unrelated districts.
        """
        from services.treasury_helper import TreasuryResolver
        
        row_code = ""
        row_aliases = set()
        if row_data:
            row_code, row_aliases = TreasuryResolver.extract_treasury_from_row(row_data)

        # Active workspace treasury
        curr_tr = (
            getattr(self.api, "_current_treasury", "") or 
            getattr(self.api, "current_treasury", "") or 
            self._settings.get("current_treasury") or 
            ""
        ).strip()
        active_code = TreasuryResolver.normalize_code(curr_tr) if curr_tr else ""
        active_aliases = TreasuryResolver.get_aliases(active_code) if active_code else set()

        # Database fallback if both row_code and active_code are empty
        if not row_code and not active_code and hasattr(self.api, "db") and hasattr(self.api.db, "get_connection"):
            try:
                con = self.api.db.get_connection()
                r = con.execute("SELECT DISTINCT Voucher_Number FROM ddo_payments WHERE Voucher_Number IS NOT NULL LIMIT 1").fetchone()
                if r and r[0]:
                    row_code, row_aliases = TreasuryResolver.extract_treasury_from_row({"Voucher_Number": r[0]})
            except Exception:
                pass

        target_codes = {c for c in [active_code, row_code] if c}
        all_aliases = active_aliases | row_aliases

        search_dirs = []
        seen = set()

        def add_candidate_dir(d):
            if d and os.path.exists(d) and d not in seen:
                if not target_codes or any(TreasuryResolver.is_directory_for_treasury(d, c) for c in target_codes):
                    search_dirs.append(d)
                    seen.add(d)

        # 1. Primary: Active Workspace Treasury Directory (e.g. D:\TI STUDIO DATA\nitin\Sagar)
        if hasattr(self.api, "workspace") and hasattr(self.api.workspace, "_get_treasury_dir"):
            try:
                tr_dir = self.api.workspace._get_treasury_dir()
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
                        r_dir = self.api.workspace._get_treasury_dir(treasury_name=row_tname)
                        add_candidate_dir(r_dir)
                except Exception:
                    pass

        # 2. Configured storage root / downloader_folder: scan all user directories for matching aliases
        for cfg_key in ["downloader_folder", "storage_root"]:
            cfg_dir = self._settings.get(cfg_key)
            if cfg_dir and os.path.exists(cfg_dir):
                for a in all_aliases:
                    add_candidate_dir(os.path.join(cfg_dir, a))
                try:
                    for u in os.listdir(cfg_dir):
                        u_full = os.path.join(cfg_dir, u)
                        if os.path.isdir(u_full):
                            for a in all_aliases:
                                add_candidate_dir(os.path.join(u_full, a))
                except Exception:
                    pass

        # 3. VouD output_dir ONLY if it belongs to one of the target treasuries
        base_dir = getattr(self.api, "_base_dir", "") or os.getcwd()
        voud_cfg_candidates = [
            os.path.join(self._get_voud_runtime_dir(create=False), "config.json"),
            os.path.join(base_dir, "web", "voud", "config.json"),
            os.path.join(base_dir, "POL Analyser", "VouD", "config.json"),
        ]
        for cfg_file in voud_cfg_candidates:
            if os.path.exists(cfg_file):
                try:
                    with open(cfg_file, "r", encoding="utf-8") as f:
                        cfg_data = json.load(f)
                        out_d = cfg_data.get("output_dir")
                        if out_d and os.path.exists(out_d):
                            if not target_codes or any(TreasuryResolver.is_directory_for_treasury(out_d, c) for c in target_codes):
                                add_candidate_dir(out_d)
                except Exception:
                    pass

        # 4. Read-only legacy Desktop directories across user profiles matching aliases
        for d in get_all_desktop_dirs():
            ti_dir = os.path.join(d, "TI Studio")
            if os.path.exists(ti_dir):
                for a in all_aliases:
                    add_candidate_dir(os.path.join(ti_dir, a))
                try:
                    for u in os.listdir(ti_dir):
                        u_full = os.path.join(ti_dir, u)
                        if os.path.isdir(u_full):
                            for a in all_aliases:
                                add_candidate_dir(os.path.join(u_full, a))
                except Exception:
                    pass

        return search_dirs

    def open_epay_folder(self, row_data, fallback_sr=None):
        try:
            from services.treasury_helper import TreasuryResolver
            if not isinstance(row_data, dict):
                row_data = {}
            columns = list(row_data.keys())
            norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}
            
            sr_col = next((norm_map[cand] for cand in ["srno", "sr_no", "sno", "s_no", "serial", "serialno", "serialnumber"] if cand in norm_map), None)
            if not sr_col:
                sr_col = next((c for c in columns if "sr" in c.lower() or "serial" in c.lower()), None)
            
            sr_val = ""
            if sr_col:
                sr_val = str(row_data.get(sr_col, "")).strip()
            if not sr_val:
                sr_val = str(row_data.get("_fallback_sr") or row_data.get("_sr_val") or fallback_sr or "").strip()
            if sr_val.endswith(".0"):
                sr_val = sr_val[:-2]

            # Exclude voucher count / summary / non-identifier columns from matching as a voucher number
            ignore_vch_names = {
                "distinctvouchers", "voucherscount", "totalvouchers", "vouchercount", 
                "vchcount", "distinctvoucher", "count", "occurrences", "totalpayments",
                "voucherdate", "vchdate", "voucherstatus", "vchstatus", "vouchertype",
                "vchtype", "voucheramount", "vchamount", "voucheramt", "vchamt",
                "voucherpath", "vchpath", "voucherfolder", "vchfolder", "voucherflag",
                "vchflag", "vouchermode", "vchmode", "vouchermonth", "vchmonth",
                "voucheryear", "vchyear"
            }
            # Collect ALL voucher columns, prioritizing structured full-voucher columns (e.g. VOUCHER_NUMBER)
            # ahead of bare voucher columns (e.g. VOUCHER_NO) so Detail View rows with both columns retain
            # their full structured voucher identity (Treasury/MH/MMYYYY-YY/VchNo).
            vch_cols = []
            seen_cols = set()
            for cand in ["vouchernumber", "vchnumber", "vouchernumbers", "vchnumbers", "voucherno", "vchno"]:
                if cand in norm_map and cand not in ignore_vch_names:
                    col_name = norm_map[cand]
                    if col_name not in seen_cols:
                        vch_cols.append(col_name)
                        seen_cols.add(col_name)
            for c in columns:
                c_norm = c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", "")
                if c in seen_cols or c_norm in ignore_vch_names:
                    continue
                if ("voucher" in c.lower() or "vch" in c.lower()) and not any(
                    bad in c_norm for bad in ("count", "date", "status", "type", "amount", "amt", "path", "folder", "flag", "mode", "desc", "remark", "head", "month", "year")
                ):
                    vch_cols.append(c)
                    seen_cols.add(c)

            # Collect candidate voucher identifiers (structured composite IDs first, then bare tokens)
            struct_candidates = []
            bare_candidates = []
            for vch_col in vch_cols:
                vch_raw = str(row_data.get(vch_col, "")).strip()
                if not vch_raw or vch_raw.lower() in ("none", "nan", "nat"):
                    continue
                for item in vch_raw.split(","):
                    item = item.strip()
                    if not item or item.lower() in ("none", "nan", "nat"):
                        continue
                    if "/" in item or "\\" in item:
                        norm_item = item.replace("\\", "/").replace("/", "_")
                        clean_composite = "".join(c for c in norm_item if c.isalnum() or c in ("-", "_"))
                        if clean_composite:
                            struct_candidates.append(clean_composite)
                        parts = item.replace("\\", "/").split("/")
                        if len(parts) >= 4:
                            clean_item = "".join(c for c in parts[3].strip() if c.isalnum())
                            if clean_item:
                                bare_candidates.append(clean_item)
                                bare_candidates.append(clean_item.lstrip("0") or "0")
                                try:
                                    bare_candidates.append(f"{int(clean_item):04d}")
                                except Exception:
                                    pass
                    else:
                        clean_item = "".join(c for c in item if c.isalnum() or c in ("-", "_"))
                        if clean_item:
                            if "_" in clean_item and len(clean_item.split("_")) >= 3:
                                struct_candidates.append(clean_item)
                            else:
                                bare_candidates.append(clean_item)
                                bare_candidates.append(clean_item.lstrip("0") or "0")
                                try:
                                    bare_candidates.append(f"{int(clean_item):04d}")
                                except Exception:
                                    pass

            vch_candidates = struct_candidates + bare_candidates

            # Deduplicate candidates while preserving order
            seen_cands = set()
            clean_candidates = []
            for vc in vch_candidates:
                if vc and vc not in seen_cands:
                    seen_cands.add(vc)
                    clean_candidates.append(vc)

            clean_vch = clean_candidates[0] if clean_candidates else ""

            acc_col = next((norm_map[cand] for cand in ["accountnumber", "accountno", "accno", "accnumber", "account_no", "account_number"] if cand in norm_map), None)
            if not acc_col:
                acc_col = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
            acc_val = str(row_data.get(acc_col, "")).strip() if acc_col else ""
            clean_acc = "".join(c for c in acc_val if c.isalnum())

            amt_col = next((norm_map[cand] for cand in ["amountpaid", "amount", "amtpaid", "amt", "totalamount"] if cand in norm_map), None)
            if not amt_col:
                amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
            amt_val = str(row_data.get(amt_col, "")).strip() if amt_col else ""
            clean_amt = amt_val.replace("₹", "").replace(",", "").strip()
            if clean_amt.endswith(".0"):
                clean_amt = clean_amt[:-2]

            row_code, _ = TreasuryResolver.extract_treasury_from_row(row_data) if row_data else ("", set())
            curr_tr = (
                getattr(self.api, "_current_treasury", "") or 
                getattr(self.api, "current_treasury", "") or 
                self._settings.get("current_treasury") or 
                ""
            ).strip()
            active_code = TreasuryResolver.normalize_code(curr_tr) if curr_tr else ""
            target_codes = {c for c in [active_code, row_code] if c}

            search_dirs = self._get_active_treasury_search_dirs(row_data)

            # Auto-sync sibling folders (e.g. split E-Pay vs Voucher folders) in all search directories
            for sdir in search_dirs:
                sync_treasury_sibling_folders(sdir)

            matching_paths = []

            # 1. Exact match by sr_val + voucher candidate
            if sr_val:
                for vch_cand in (clean_candidates or ([clean_vch] if clean_vch else [])):
                    for sdir in search_dirs:
                        cand1 = os.path.join(sdir, f"{sr_val}_{vch_cand}")
                        if os.path.exists(cand1) and TreasuryResolver.verify_folder_treasury(cand1, target_codes):
                            if cand1 not in matching_paths:
                                matching_paths.append(cand1)
                        folder_target = f"{sr_val}_{vch_cand}".lower()
                        if os.path.basename(sdir).lower() == folder_target and TreasuryResolver.verify_folder_treasury(sdir, target_codes):
                            if sdir not in matching_paths:
                                matching_paths.append(sdir)

            # 2. Match by sr_val prefix with matching voucher token
            if sr_val:
                sr_prefix = f"{sr_val}_"
                for sdir in search_dirs:
                    try:
                        for item in os.listdir(sdir):
                            full_cand = os.path.join(sdir, item)
                            if os.path.isdir(full_cand) and item.startswith(sr_prefix):
                                if not TreasuryResolver.verify_folder_treasury(full_cand, target_codes):
                                    continue
                                rem = item[len(sr_prefix):].lower()
                                rem_vch = extract_voucher_token(rem)
                                for vc in (clean_candidates or ([clean_vch] if clean_vch else [])):
                                    vc_low = vc.lower()
                                    vc_unpad = vc_low.lstrip("0") or "0"
                                    if rem == vc_low or rem_vch == vc_unpad or rem.endswith(f"_{vc_low}"):
                                        if full_cand not in matching_paths:
                                            matching_paths.append(full_cand)
                                        break
                    except Exception:
                        pass

            # 3. Match by voucher number token (ONLY for structured voucher candidate or folders matching same sr_prefix)
            vch_search_list = clean_candidates or ([clean_vch] if clean_vch else [])
            for vch_cand in vch_search_list:
                vch_low = vch_cand.lower()
                vch_unpad = vch_low.lstrip("0") or "0"
                is_struct_cand = ("_" in vch_low and len(vch_low.split("_")) >= 3)
                for sdir in search_dirs:
                    try:
                        for item in os.listdir(sdir):
                            full_cand = os.path.join(sdir, item)
                            if os.path.isdir(full_cand):
                                if not TreasuryResolver.verify_folder_treasury(full_cand, target_codes):
                                    continue
                                item_low = item.lower()
                                if sr_val and item.startswith(f"{sr_val}_"):
                                    rem_item_vch = extract_voucher_token(item_low)
                                    if rem_item_vch == vch_unpad or item_low.endswith(f"_{vch_low}"):
                                        if full_cand not in matching_paths:
                                            matching_paths.append(full_cand)
                                elif is_struct_cand and (item_low.endswith(f"_{vch_low}") or item_low == vch_low):
                                    if full_cand not in matching_paths:
                                        matching_paths.append(full_cand)
                    except Exception:
                        pass

            # 4. Match by sr_val + amount
            if sr_val and clean_amt:
                amt_folder = f"{sr_val}_{clean_amt}".lower()
                for sdir in search_dirs:
                    try:
                        for item in os.listdir(sdir):
                            full_cand = os.path.join(sdir, item)
                            if os.path.isdir(full_cand) and item.lower() == amt_folder:
                                if TreasuryResolver.verify_folder_treasury(full_cand, target_codes):
                                    if full_cand not in matching_paths:
                                        matching_paths.append(full_cand)
                    except Exception:
                        pass

            # 5. Match by account number within active treasury files (fallback ONLY if no match found yet and folder's voucher matches)
            if not matching_paths and clean_acc:
                vch_token = extract_voucher_token(clean_vch.lower()) if clean_vch else ""
                for sdir in search_dirs:
                    try:
                        for item in os.listdir(sdir):
                            full_cand = os.path.join(sdir, item)
                            if os.path.isdir(full_cand):
                                if not TreasuryResolver.verify_folder_treasury(full_cand, target_codes):
                                    continue
                                item_low = item.lower()
                                rem_item_vch = extract_voucher_token(item_low)
                                if vch_token and rem_item_vch != vch_token:
                                    continue
                                if sr_val and not item.startswith(f"{sr_val}_") and not (rem_item_vch == vch_token):
                                    continue
                                for f in os.listdir(full_cand):
                                    if clean_acc in f and (not clean_amt or clean_amt in f):
                                        if full_cand not in matching_paths:
                                            matching_paths.append(full_cand)
                                        break
                    except Exception:
                        pass

            # Cross-sync matching sibling folders ONLY IF they belong to the same serial number or same structured voucher
            if len(matching_paths) > 1:
                for i in range(len(matching_paths)):
                    for j in range(i + 1, len(matching_paths)):
                        p1 = matching_paths[i]
                        p2 = matching_paths[j]
                        b1 = os.path.basename(p1)
                        b2 = os.path.basename(p2)
                        same_sr = False
                        if sr_val:
                            s_pref = f"{sr_val}_"
                            same_sr = (b1.startswith(s_pref) and b2.startswith(s_pref))
                        same_struct = False
                        m1 = re.match(r"^\d+_(.+)$", b1)
                        m2 = re.match(r"^\d+_(.+)$", b2)
                        if m1 and m2:
                            s1, s2 = m1.group(1), m2.group(1)
                            if len(s1.split("_")) >= 3 and s1.lower() == s2.lower():
                                same_struct = True
                        if same_sr or same_struct:
                            v1 = extract_voucher_token(b1)
                            v2 = extract_voucher_token(b2)
                            if v1 and v2 and v1 == v2:
                                sync_sibling_folders(p1, p2)

            # Select target path to open: prioritize folder with both PDFs and E-Pay files, then most files
            target_path = None
            if matching_paths:
                def _score_folder(p):
                    try:
                        fls = [f for f in os.listdir(p) if os.path.isfile(os.path.join(p, f))]
                        has_pdf = any(f.lower().endswith(".pdf") for f in fls)
                        has_epay = any(f.lower().startswith("epay_") for f in fls)
                        both = has_pdf and has_epay
                        return (both, has_pdf, len(fls), -len(os.path.basename(p)))
                    except Exception:
                        return (False, False, 0, 0)
                matching_paths.sort(key=_score_folder, reverse=True)
                target_path = matching_paths[0]

            if target_path and os.path.exists(target_path):
                self._open_directory_in_os(target_path)
                return {"success": True}

            active_name = TreasuryResolver.get_canonical_name(active_code) if active_code else curr_tr
            row_name = TreasuryResolver.get_canonical_name(row_code) if row_code else ""

            if active_name and row_name and active_name.lower() != row_name.lower():
                tr_label = f"{active_name} (Row belongs to {row_code} - {row_name})"
            elif active_name:
                tr_label = active_name
            elif row_name:
                tr_label = row_name
            else:
                tr_label = "the active treasury"

            vch_label = clean_vch or (f"SrNo {sr_val}" if sr_val else "this row")
            return {
                "success": False,
                "not_downloaded": True,
                "message": f"Voucher {vch_label} status files are not downloaded in {tr_label} yet."
            }

        except Exception as e:
            return {"success": False, "message": f"Error opening folder: {str(e)}"}

    def open_account_folder(self, account_val):
        try:
            raw_acc = str(account_val or "").strip()
            clean_acc = "".join(c for c in raw_acc if c.isalnum())
            if not clean_acc:
                return {"success": False, "message": "Invalid account number."}

            search_dirs = self._get_active_treasury_search_dirs()
            curr_tr = self._settings.get("current_treasury") or "active treasury"

            matching_folders = []
            for sdir in search_dirs:
                try:
                    for root, dirs, files in os.walk(sdir):
                        for f in files:
                            if clean_acc in f:
                                if root not in matching_folders:
                                    matching_folders.append(root)
                                break
                        if len(matching_folders) >= 5:
                            break
                except Exception:
                    pass
                if matching_folders:
                    break

            if matching_folders:
                target_dir = matching_folders[0]
                self._open_directory_in_os(target_dir)
                return {"success": True, "message": f"Opened folder for account {clean_acc}"}
            else:
                return {
                    "success": False,
                    "not_downloaded": True,
                    "message": f"No downloaded files found for Account {clean_acc} in {curr_tr} yet."
                }

        except Exception as e:
            return {"success": False, "message": f"Error opening account folder: {str(e)}"}

    def stop_epay_download(self):
        try:
            if self._current_epay_runner:
                self._current_epay_runner.stop_requested = True
                self._current_epay_runner.pause_requested = False
                return {"status": "stopped"}
        except Exception as e:
            return {"error": str(e)}
        return {"error": "No epay download running"}

    def pause_epay_download(self):
        try:
            if self._current_epay_runner:
                self._current_epay_runner.pause_requested = True
                return {"status": "paused"}
        except Exception as e:
            return {"error": str(e)}
        return {"error": "No epay download running"}

    def resume_epay_download(self):
        try:
            if self._current_epay_runner:
                self._current_epay_runner.pause_requested = False
                return {"status": "resumed"}
        except Exception as e:
            return {"error": str(e)}
        return {"error": "No epay download running"}

    def stop_epay_analysis(self):
        try:
            if self._epay_analysis_stop_event:
                self._epay_analysis_stop_event.set()
                return {"status": "stopped"}
        except Exception as e:
            return {"error": str(e)}
        return {"error": "No epay analysis running"}

    def stop_duplicate_detection(self):
        try:
            if self._duplicate_stop_event:
                self._duplicate_stop_event.set()
                return {"status": "stopped"}
        except Exception as e:
            return {"error": str(e)}
        return {"error": "No duplicate detection running"}

    def start_epay_analysis_thread(self, flag_num, checked_rows=None):
        flag_num = int(flag_num) if str(flag_num).isdigit() else str(flag_num)
        try:
            result = self.api._current_results.get(flag_num)
            
            # 1. Fallback: try restoring from session_flags.json on disk if not in memory
            if not result:
                try:
                    treasury_dir = self.api.workspace._get_treasury_dir()
                    flags_file = os.path.join(treasury_dir, "session_flags.json") if treasury_dir else None
                    if flags_file and os.path.exists(flags_file):
                        with open(flags_file, "r", encoding="utf-8") as f:
                            s_flags = json.load(f)
                            flag_payload = s_flags.get(str(flag_num)) or s_flags.get(flag_num)
                            if flag_payload and isinstance(flag_payload, dict):
                                result = flag_payload
                                self.api._current_results[flag_num] = result
                except Exception as ex:
                    print(f"Error checking session_flags.json for flag {flag_num}: {ex}")

            audit_svc = getattr(self.api, "audit", None) or getattr(self.api, "audit_service", None)

            # 2. Fallback: try running flag analysis on-demand against SQLite DB if still missing
            if not result:
                try:
                    import merge_logic
                    if os.path.exists(merge_logic.DB_NAME) and audit_svc:
                        comp_res = audit_svc._run_flag_function(
                            flag_num, merge_logic.DB_NAME, merge_logic.TABLE_NAME
                        )
                        if comp_res and isinstance(comp_res, dict) and not comp_res.get("error"):
                            result = comp_res
                            self.api._current_results[flag_num] = result
                except Exception as ex:
                    print(f"Error computing flag {flag_num} on demand: {ex}")

            df = None
            if result and isinstance(result, dict):
                # If detail_df is available and non-empty (e.g. Flag 16 has transactions in detail_df and summary in flagged_df),
                # use detail_df so date, IFSC, account, and voucher details are fully available.
                df = result.get("detail_df")
                if df is None or getattr(df, "empty", True):
                    df = result.get("flagged_df")
                if df is None or getattr(df, "empty", True):
                    df = result.get("verified_df")
                if df is None or getattr(df, "empty", True):
                    df = result.get("df")
                    
                if df is None or getattr(df, "empty", True):
                    for key in ("detail", "flagged", "rows", "data"):
                        raw_data = result.get(key)
                        if raw_data and isinstance(raw_data, list) and len(raw_data) > 0 and isinstance(raw_data[0], dict):
                            try:
                                df = pd.DataFrame(raw_data)
                                break
                            except Exception:
                                pass

                # Fallback: check SQLite payments.db for cached detail or summary tables
                if df is None or getattr(df, "empty", True):
                    import merge_logic
                    db_path = merge_logic.DB_NAME
                    if os.path.exists(db_path):
                        try:
                            conn = sqlite3.connect(db_path, timeout=10.0)
                            for t_name in (f"flag_{flag_num}_detail", f"flag_{flag_num}_summary"):
                                tbl_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (t_name,)).fetchone()
                                if tbl_exists:
                                    df = pd.read_sql_query(f'SELECT * FROM "{t_name}"', conn)
                                    if not df.empty:
                                        break
                            conn.close()
                        except Exception as ex:
                            print(f"Error reading SQLite flag tables for epay analysis: {ex}")

            # 3. Fallback / Filter: if user checked specific rows, construct or filter df
            if checked_rows and isinstance(checked_rows, list) and len(checked_rows) > 0:
                if df is not None and not getattr(df, "empty", True):
                    try:
                        checked_vchs = set()
                        checked_accs = set()
                        for r in checked_rows:
                            if not isinstance(r, dict):
                                continue
                            for k, v in r.items():
                                k_low = k.lower().replace(" ", "").replace("_", "")
                                if "voucher" in k_low or "vch" in k_low:
                                    v_str = str(v).strip()
                                    if v_str and v_str not in ("nan", "None", ""):
                                        checked_vchs.add(v_str)
                                        clean_v = v_str.split(".")[0].strip().lstrip("0")
                                        if clean_v: checked_vchs.add(clean_v)
                                if "account" in k_low or "acc" in k_low:
                                    a_str = str(v).strip()
                                    if a_str and a_str not in ("nan", "None", ""):
                                        checked_accs.add(a_str)
                                        clean_a = a_str.split(".")[0].strip().lstrip("0")
                                        if clean_a: checked_accs.add(clean_a)
                        
                        vch_col = next((c for c in df.columns if "voucher" in c.lower() or "vch" in c.lower()), None)
                        acc_col = next((c for c in df.columns if "account" in c.lower() or "acc" in c.lower()), None)
                        
                        filtered_df = pd.DataFrame()
                        if vch_col and checked_vchs:
                            vch_series_orig = df[vch_col].astype(str).str.strip()
                            vch_series_clean = vch_series_orig.str.split(".").str[0].str.strip().str.lstrip("0")
                            mask = vch_series_orig.isin(checked_vchs) | vch_series_clean.isin(checked_vchs)
                            filtered_df = df[mask]
                        
                        if filtered_df.empty and acc_col and checked_accs:
                            # If df only has summary info, retrieve detail rows for checked accounts
                            cols_lower = [str(c).lower() for c in df.columns]
                            has_vch = any("voucher" in c or "vch" in c for c in cols_lower)
                            has_date = any("date" in c for c in cols_lower)
                            if (not has_vch or not has_date) and audit_svc:
                                det_res = audit_svc.get_flag_detail_rows(flag_num, offset=0, limit=9999999, checked_accounts=list(checked_accs))
                                if det_res and det_res.get("rows"):
                                    filtered_df = pd.DataFrame(det_res["rows"])
                            
                            if filtered_df.empty:
                                acc_series_orig = df[acc_col].astype(str).str.strip()
                                acc_series_clean = acc_series_orig.str.split(".").str[0].str.strip().str.lstrip("0")
                                mask = acc_series_orig.isin(checked_accs) | acc_series_clean.isin(checked_accs)
                                filtered_df = df[mask]

                        if not filtered_df.empty:
                            df = filtered_df
                    except Exception as filter_err:
                        print(f"Error filtering checked rows in epay analysis: {filter_err}")
                else:
                    # Construct DataFrame directly from checked_rows
                    try:
                        df = pd.DataFrame(checked_rows)
                        cols_lower = [str(c).lower() for c in df.columns]
                        has_vch = any("voucher" in c or "vch" in c for c in cols_lower)
                        has_date = any("date" in c for c in cols_lower)
                        if (not has_vch or not has_date) and audit_svc:
                            acc_col = next((c for c in df.columns if "account" in c.lower() or "acc" in c.lower() or "ddo" in c.lower() or "party" in c.lower()), df.columns[0] if len(df.columns) > 0 else None)
                            if acc_col:
                                checked_accs = df[acc_col].astype(str).tolist()
                                try:
                                    det_res = audit_svc.get_flag_detail_rows(flag_num, offset=0, limit=9999999, checked_accounts=checked_accs)
                                    if det_res and isinstance(det_res, dict) and isinstance(det_res.get("rows"), list) and len(det_res["rows"]) > 0:
                                        det_df = pd.DataFrame(det_res["rows"])
                                        if not det_df.empty:
                                            df = det_df
                                except Exception as det_err:
                                    print(f"Error enriching checked_rows from audit detail: {det_err}")
                    except Exception as df_err:
                        print(f"Error constructing DataFrame from checked_rows: {df_err}")

            if df is None or getattr(df, "empty", True):
                return {"error": "No flagged records are available for E-Payment Analysis."}
                
            if self._epay_analysis_stop_event is None:
                self._epay_analysis_stop_event = threading.Event()
            self._epay_analysis_stop_event.clear()

            thread = threading.Thread(
                target=self._epay_analysis_worker, args=(flag_num, df), daemon=True
            )
            thread.start()
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def _epay_analysis_worker(self, flag_num, df):
        try:
            from epay_analyser_flag_4 import run_epay_analysis
            
            def progress_cb(percent, message):
                self._push_call("onEpayAnalysisProgress", {"percent": percent, "message": message})
                
            analysis_results = run_epay_analysis(
                df, f"flag_{flag_num}", progress_callback=progress_cb, stop_event=self._epay_analysis_stop_event
            )
            self._current_epay_analysis_results = analysis_results
            self.api._current_epay_analysis_results = analysis_results
            
            verified_records, verified_columns = clean_df_for_json(analysis_results.get("verified_df", pd.DataFrame()))
            
            import merge_logic
            amt_val = analysis_results.get("summary", {}).get("verified_amount", 0.0)
            formatted_amt = merge_logic.format_indian_currency(amt_val)
            
            data = {
                "flagged": verified_records,
                "flagged_columns": verified_columns,
                "summary": {
                    "total_groups": int(analysis_results.get("summary", {}).get("total_groups", 0)),
                    "verified_groups": int(analysis_results.get("summary", {}).get("verified_groups", 0)),
                    "cleared_groups": int(analysis_results.get("summary", {}).get("cleared_groups", 0)),
                    "verified_amount": float(amt_val),
                    "verified_amount_formatted": f"₹{formatted_amt}"
                }
            }
            self._push_call("onEpayAnalysisComplete", data)
        except Exception as e:
            self._push_call("onEpayAnalysisError", {"message": str(e)})
            traceback.print_exc()

    def start_duplicate_detection(self, flag_num):
        flag_num = int(flag_num)
        try:
            result = self.api._current_results.get(flag_num)
            if not result:
                try:
                    treasury_dir = self.api.workspace._get_treasury_dir()
                    flags_file = os.path.join(treasury_dir, "session_flags.json") if treasury_dir else None
                    if flags_file and os.path.exists(flags_file):
                        with open(flags_file, "r", encoding="utf-8") as f:
                            s_flags = json.load(f)
                            flag_payload = s_flags.get(str(flag_num)) or s_flags.get(flag_num)
                            if flag_payload and isinstance(flag_payload, dict):
                                result = flag_payload
                                self.api._current_results[flag_num] = result
                except Exception as ex:
                    print(f"Error checking session_flags.json for flag {flag_num}: {ex}")

            df = None
            if result:
                df = result.get("flagged_df")
                if df is None: df = result.get("verified_df")
                if df is None: df = result.get("df")
                if df is None or getattr(df, "empty", True):
                    raw_data = result.get("flagged") or result.get("rows")
                    if raw_data and isinstance(raw_data, list) and len(raw_data) > 0:
                        try:
                            df = pd.DataFrame(raw_data)
                        except Exception:
                            pass
                
            if df is None or getattr(df, "empty", True):
                if self._current_epay_analysis_results:
                    df = self._current_epay_analysis_results.get("verified_df")

            if df is None or getattr(df, "empty", True):
                if flag_num == 4:
                    from flag_4 import run_analysis
                    import merge_logic
                    res_f4 = run_analysis(merge_logic.DB_NAME, merge_logic.TABLE_NAME)
                    df = res_f4.get("flagged_df")
                    
            if df is None or getattr(df, "empty", True):
                return {"error": "No records are available for Duplicate Voucher Detection."}
                
            if self._duplicate_stop_event is None:
                self._duplicate_stop_event = threading.Event()
            self._duplicate_stop_event.clear()

            thread = threading.Thread(
                target=self._duplicate_detection_worker, args=(flag_num, df), daemon=True
            )
            thread.start()
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def _duplicate_detection_worker(self, flag_num, df):
        try:
            from duplicate_detector import run_duplicate_detection
            import settings_manager

            workers_val = settings_manager.get_setting("flag_4", "parallel_workers", 4)
            try:
                max_workers = int(workers_val)
                if max_workers < 1: max_workers = 1
                if max_workers > 16: max_workers = 16
            except Exception:
                max_workers = 4

            def progress_cb(percent, message):
                self._push_call("onDuplicateDetectionProgress", {"percent": percent, "message": message})

            res = run_duplicate_detection(
                df, max_workers=max_workers, progress_callback=progress_cb, stop_event=self._duplicate_stop_event
            )
            self._push_call("onDuplicateDetectionComplete", res)
        except Exception as e:
            self._push_call("onDuplicateDetectionError", {"message": str(e)})
            traceback.print_exc()

    @staticmethod
    def expand_voucher_rows(checked_rows):
        return expand_voucher_rows(checked_rows)


    # ── VouD Downloader Bridge ────────────────────────────────────────────
    def _get_voud_template_dir(self):
        base_dir = getattr(self.api, "_base_dir", "") or BASE_DIR
        voud_dir = os.path.join(base_dir, "web", "voud")
        if not os.path.exists(voud_dir):
            voud_dir = os.path.join(base_dir, "POL Analyser", "VouD")
        return voud_dir

    def _get_voud_runtime_dir(self, create=True):
        return resolve_user_data_dir(
            "voud", settings=self._settings, legacy_base=EXE_DIR, create=create
        )

    def _sync_voud_session_manager(self):
        try:
            from services.voucher_session_manager import session_manager
            session_manager.sync_storage_paths(self._settings)
        except Exception:
            pass

    def _is_bundled_voud_path(self, path_val):
        base_dir = getattr(self.api, "_base_dir", "") or BASE_DIR
        extra_dirs = (
            os.path.join(base_dir, "web", "voud"),
            os.path.join(base_dir, "POL Analyser", "VouD"),
            os.path.join(EXE_DIR, "_internal", "web", "voud"),
            os.path.join(EXE_DIR, "web", "voud"),
        )
        return is_managed_voud_excel_path(path_val, extra_dirs=extra_dirs, settings=self._settings)

    def _normalize_voud_config(self, config, create=True):
        """Ensure VouD config uses active USER_DATA excel_path, treasury output_dir, and synced session paths."""
        self._sync_voud_session_manager()
        normalized = dict(config or {}) if isinstance(config, dict) else {}
        config_path, runtime_excel_path, _ = self._get_voud_paths(create=create)
        if self._is_bundled_voud_path(normalized.get("excel_path", "")):
            normalized["excel_path"] = runtime_excel_path
        try:
            if self.api and getattr(self.api, "workspace", None):
                active_out = self.api.workspace._get_treasury_dir()
                if active_out:
                    normalized["output_dir"] = active_out
                cur_tr = (
                    self._settings.get("current_treasury")
                    or getattr(self.api, "_current_treasury", "")
                    or ""
                )
                if cur_tr:
                    normalized["treasury"] = cur_tr
        except Exception:
            pass
        return normalized, config_path

    def _get_voud_paths(self, create=True):
        runtime_dir = self._get_voud_runtime_dir(create=create)
        template_dir = self._get_voud_template_dir()
        config_path = os.path.join(runtime_dir, "config.json")
        excel_path = os.path.join(runtime_dir, "vouchers_to_download.xlsx")
        tpl_excel = os.path.join(template_dir, "vouchers_to_download.xlsx")
        tpl_cfg = os.path.join(template_dir, "config.json")

        if create:
            if not os.path.exists(excel_path) and os.path.isfile(tpl_excel):
                try:
                    shutil.copy2(tpl_excel, excel_path)
                except Exception:
                    pass
            if not os.path.exists(config_path) and os.path.isfile(tpl_cfg):
                try:
                    with open(tpl_cfg, "r", encoding="utf-8") as f:
                        seeded = json.load(f)
                    if not isinstance(seeded, dict):
                        seeded = {}
                    if self._is_bundled_voud_path(seeded.get("excel_path", "")):
                        seeded["excel_path"] = excel_path
                    if self.api and getattr(self.api, "workspace", None):
                        try:
                            seeded["output_dir"] = self.api.workspace._get_treasury_dir()
                        except Exception:
                            pass
                    with open(config_path, "w", encoding="utf-8") as f:
                        json.dump(seeded, f, indent=4)
                except Exception:
                    pass
        return config_path, excel_path, template_dir

    def launch_voud_downloader(self, checked_rows):
        try:
            self._sync_voud_session_manager()
            config_path, excel_path, _ = self._get_voud_paths(create=True)
            
            expanded_rows = expand_voucher_rows(checked_rows)
            df = pd.DataFrame(expanded_rows)
            if "SrNo" not in df.columns and "sr_no" not in df.columns and "s_no" not in df.columns:
                if "_sr_val" in df.columns:
                    df["SrNo"] = df["_sr_val"]
                elif "_fallback_sr" in df.columns:
                    df["SrNo"] = df["_fallback_sr"]
                else:
                    df["SrNo"] = [i + 1 for i in range(len(df))]
            config = {}
            if os.path.exists(config_path):
                try:
                    with open(config_path, "r", encoding="utf-8") as f:
                        config = json.load(f)
                except Exception:
                    pass
            
            tr_val = (
                self._settings.get("current_treasury") or
                self._settings.get("treasury_name") or
                getattr(self.api, "_current_treasury", "") or
                getattr(self.api, "current_treasury", "") or
                ""
            )
            if tr_val:
                config["treasury"] = tr_val
            if "Treasury_Name" not in df.columns and "treasury" not in df.columns and tr_val:
                df["Treasury_Name"] = tr_val

            df.to_excel(excel_path, index=False)
            
            config["excel_path"] = excel_path
            if self.api and getattr(self.api, "workspace", None):
                try:
                    config["output_dir"] = self.api.workspace._get_treasury_dir()
                except Exception:
                    pass
            startup_user = self._settings.get("username", "Operator") or "Operator"
            if "username" not in config or not config["username"]:
                config["username"] = startup_user
                
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4)
                
            if self._window:
                self._window.evaluate_js("""
                    switchTab('voucher_downloader');
                    var iframe = document.getElementById('voud-iframe');
                    if (iframe && iframe.contentWindow && typeof iframe.contentWindow.loadVoudConfig === 'function') {
                        iframe.contentWindow.loadVoudConfig();
                    }
                """)
            elif hasattr(self, "api") and getattr(self.api, "ipc", None) and hasattr(self.api, "evaluate_js"):
                self.api.evaluate_js("switchTab('voucher_downloader')")
            
            return {"status": "success"}
        except Exception as e:
            return {"error": str(e)}

    def load_saved_config(self):
        self._sync_voud_session_manager()
        config_path, _, template_dir = self._get_voud_paths(create=True)
        config = {}
        loaded_from_runtime = False
        for idx, cand_cfg in enumerate((config_path, os.path.join(template_dir, "config.json"))):
            if os.path.exists(cand_cfg):
                try:
                    with open(cand_cfg, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        config = loaded
                        loaded_from_runtime = (idx == 0)
                        break
                except Exception as e:
                    print(f"Failed to read config cache: {e}")
        
        raw_excel = config.get("excel_path", "")
        raw_out = config.get("output_dir", "")
        raw_tr = config.get("treasury", "")
        config, runtime_cfg_path = self._normalize_voud_config(config, create=True)

        creds = self.api.workspace.load_credentials()
        config["username"] = creds.get("username", "")
        config["password"] = creds.get("password", "")

        config["output_dir"] = self.api.workspace._get_treasury_dir()

        # Persist healed config when stale managed paths (e.g. legacy Desktop paths) were normalized
        if (
            not loaded_from_runtime
            or config.get("excel_path", "") != raw_excel
            or config.get("output_dir", "") != raw_out
            or config.get("treasury", "") != raw_tr
        ):
            try:
                to_persist = {k: v for k, v in config.items() if k != "password"}
                with open(runtime_cfg_path, "w", encoding="utf-8") as f:
                    json.dump(to_persist, f, indent=4)
            except Exception:
                pass
        return config

    def save_config(self, config):
        try:
            normalized, config_path = self._normalize_voud_config(config, create=True)
            u_val = normalized.get("username", "")
            p_val = normalized.get("password", "")
            if u_val and p_val:
                self.api.workspace.save_credentials(u_val, p_val)

            cached_config = normalized.copy()
            if "password" in cached_config:
                del cached_config["password"]
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(cached_config, f, indent=4)
        except Exception as e:
            print(f"Failed to save configuration cache: {e}")

    def get_voucher_download_dir(self):
        # 1. Active treasury dir from workspace
        try:
            tr_dir = self.api.workspace._get_treasury_dir()
            if tr_dir and os.path.exists(tr_dir):
                return tr_dir
        except Exception:
            pass

        # 2. Config file output_dir
        config_path, _, template_dir = self._get_voud_paths(create=False)
        for cand_cfg in (config_path, os.path.join(template_dir, "config.json")):
            if os.path.exists(cand_cfg):
                try:
                    with open(cand_cfg, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                        out_d = cfg.get("output_dir")
                        if out_d and os.path.exists(out_d):
                            return out_d
                except Exception:
                    pass

        # 3. Default fallback under configured storage_root/USER_DATA or runtime dir
        try:
            tr_dir = self.api.workspace._get_treasury_dir()
            if tr_dir:
                os.makedirs(tr_dir, exist_ok=True)
                return tr_dir
        except Exception:
            pass

        fallback = self._get_voud_runtime_dir(create=True)
        return fallback

    def open_voucher_download_folder(self, custom_path=None):
        target = str(custom_path or "").strip().strip("'\"")
        if not target or target in [".", "./", ".\\", "downloads", "./downloads", ".\\downloads"]:
            target = self.get_voucher_download_dir()
        target = os.path.abspath(os.path.normpath(target))
        if not os.path.exists(target):
            try:
                os.makedirs(target, exist_ok=True)
            except Exception:
                pass
        try:
            if sys.platform == "win32":
                os.startfile(target)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", target])
            return {"status": "opened", "path": target}
        except Exception as e:
            return {"error": str(e)}

    def start_automation(self, config):
        return self.start_scraping(config)

    def start_scraping(self, config):
        if self._scraping_thread and self._scraping_thread.is_alive():
            return False

        normalized_config, _ = self._normalize_voud_config(config, create=True)
        self.save_config(normalized_config)
        self._stop_scraping_event = threading.Event()

        def _push_voud_event(func_name, payload=None):
            if hasattr(self, "api") and self.api:
                if hasattr(self.api, "_push_call"):
                    self.api._push_call(func_name, payload if payload is not None else {})
                    return
                if hasattr(self.api, "evaluate_js"):
                    arg_json = json.dumps(payload if payload is not None else {})
                    self.api.evaluate_js(f"{func_name}({arg_json});")
                    return
            if self._window:
                arg_json = json.dumps(payload if payload is not None else {})
                self._window.evaluate_js(f"if (typeof {func_name} === 'function') {func_name}({arg_json});")

        self._push_voud_event = _push_voud_event

        def scraper_worker():
            try:
                from services.common import load_voud_scraper
                scraper = load_voud_scraper()

                def log_callback(msg, tag):
                    _push_voud_event("voudPushLog", {"message": str(msg), "tag": str(tag or "info")})

                def progress_callback(stats):
                    _push_voud_event("voudUpdateProgress", {
                        "current": int(stats.get("current", 0)),
                        "total": int(stats.get("total", 0)),
                        "success": int(stats.get("success", 0)),
                        "fail": int(stats.get("fail", 0)),
                    })

                scraper.run_scraper(
                    config=normalized_config,
                    log_callback=log_callback,
                    progress_callback=progress_callback,
                    stop_event=self._stop_scraping_event
                )
                try:
                    out_d = normalized_config.get("output_dir")
                    if out_d and os.path.exists(out_d):
                        sync_treasury_sibling_folders(out_d)
                except Exception:
                    pass
            except Exception as e:
                _push_voud_event("voudPushLog", {"message": f"Critical error: {e}", "tag": "error"})
            finally:
                self._scraping_thread = None
                _push_voud_event("voudSetRunning", {"running": False})

        self._scraping_thread = threading.Thread(target=scraper_worker, daemon=True)
        self._scraping_thread.start()
        return True

    def stop_automation(self):
        return self.stop_scraping()

    def stop_scraping(self):
        if hasattr(self, "_stop_scraping_event") and self._stop_scraping_event:
            self._stop_scraping_event.set()
        push_fn = getattr(self, "_push_voud_event", None)
        if callable(push_fn):
            push_fn("voudPushLog", {"message": "🛑 Stop requested. Waiting for active Playwright workers to exit cleanly...", "tag": "warning"})
        elif hasattr(self, "api") and self.api and hasattr(self.api, "_push_call"):
            self.api._push_call("voudPushLog", {"message": "🛑 Stop requested. Waiting for active workers to exit...", "tag": "warning"})
        elif self._window:
            self._window.evaluate_js('voudPushLog({"message": "🛑 Stop requested. Waiting for active workers to exit...", "tag": "warning"});')
        return True

    def get_voucher_session_status(self):
        try:
            self._sync_voud_session_manager()
            from services.voucher_session_manager import session_manager
            return session_manager.get_status()
        except Exception as e:
            return {"status": "idle", "error": str(e)}

    def logout_voucher_session(self):
        try:
            self._sync_voud_session_manager()
            from services.voucher_session_manager import session_manager
            def log_cb(msg, tag="info"):
                if hasattr(self, "api") and self.api and hasattr(self.api, "_push_call"):
                    self.api._push_call("voudPushLog", {"message": str(msg), "tag": str(tag)})
                elif self._window:
                    arg_json = json.dumps({"message": str(msg), "tag": str(tag)})
                    self._window.evaluate_js(f"if (typeof voudPushLog === 'function') voudPushLog({arg_json});")
            res = session_manager.safe_logout(log_cb=log_cb, silent=False)
            return {"status": "logged_out", "success": res}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def load_vouchers_from_excel(self, file_path):
        try:
            excel_df = None
            try:
                excel_df = pd.read_excel(file_path)
            except Exception as e_xl:
                try:
                    excel_df = pd.read_excel(file_path, engine="xlrd")
                except Exception:
                    try:
                        html_dfs = pd.read_html(file_path)
                        if html_dfs:
                            excel_df = html_dfs[0]
                    except Exception:
                        try:
                            excel_df = pd.read_csv(file_path, on_bad_lines='skip')
                        except Exception:
                            raise e_xl

            if excel_df is None or excel_df.empty:
                return {"error": "Excel file content is empty or unreadable"}
                
            records = excel_df.to_dict("records")
            return {"records": records}
        except Exception as e:
            return {"error": str(e)}

    def stop_voucher_download(self):
        try:
            stopped = self.stop_scraping()
            if hasattr(self, "_current_voucher_runner") and self._current_voucher_runner:
                self._current_voucher_runner.stop_requested = True
            return {"status": "stopped"} if stopped else {"error": "No voucher download running"}
        except Exception as e:
            return {"error": str(e)}
