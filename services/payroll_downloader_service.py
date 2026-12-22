# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.4 — Payroll / Paybill Downloader Service
Extracts Department-wise & Major Head-wise Salary Paybill Excel reports from MP IFMIS portal.
Supports:
1. Multi-month batch processing across (Start Month/Year -> End Month/Year).
2. Browser-based extraction & Fast Direct HTTP Streaming mode with multi-worker concurrency.
3. Integrated with VoucherSessionManager for persistent authentication, heartbeat, and auto session recovery.
4. Preserves TI Studio Pro file naming: PayBill_{mh}_{treasury}_{voucher_no}_{year}{month:02d}.xls
"""

import os
import sys
import re
import time
import json
import calendar
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from services.common import BASE_DIR, EXE_DIR, get_real_desktop
from services.voucher_session_manager import session_manager, USER_DATA_DIR, STATE_FILE_PATH

REPORT_URL = "https://ifmisprod.mptreasury.gov.in/IFMS/hrms.htm"
IFMIS_BASE_URL = "https://ifmisprod.mptreasury.gov.in/IFMS/"
_REPORT_LOCK = threading.Lock()

DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Origin': 'https://ifmisprod.mptreasury.gov.in',
    'Referer': 'https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358',
    'Content-Type': 'application/x-www-form-urlencoded',
    'Upgrade-Insecure-Requests': '1',
}


class PayrollDownloaderService:
    def __init__(self, api=None):
        self.api = api
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._is_running = False
        self._is_paused = False

        self.stats = {
            "total": 0,
            "current": 0,
            "success": 0,
            "skipped": 0,
            "failed": 0,
            "percent": 0.0
        }
        self.failed_tasks: List[Dict[str, Any]] = []

    def _push_log(self, text: str, color: Optional[str] = None):
        if self.api and hasattr(self.api, "_push_call"):
            clean_text = str(text).replace("\\", "\\\\").replace("'", "\\'")
            self.api._push_call("onPayrollDownloaderLog", {"text": clean_text, "color": color})

    def _push_stats(self, current_voucher: str = ""):
        pct = (self.stats["current"] / self.stats["total"] * 100.0) if self.stats["total"] > 0 else 0.0
        self.stats["percent"] = round(pct, 1)
        if self.api and hasattr(self.api, "_push_call"):
            self.api._push_call("onPayrollDownloaderProgress", {
                "current": self.stats["current"],
                "total": self.stats["total"],
                "success": self.stats["success"],
                "skipped": self.stats["skipped"],
                "failed": self.stats["failed"],
                "percent": self.stats["percent"],
                "current_voucher": current_voucher
            })

    def get_default_download_dir(self, treasury_code: str = "") -> str:
        try:
            treasury_dir = self.api.workspace._get_treasury_dir()
            if treasury_dir and os.path.exists(treasury_dir):
                p_dir = os.path.join(treasury_dir, "Paybills")
                os.makedirs(p_dir, exist_ok=True)
                return p_dir
        except Exception:
            pass

        base_downloads = os.path.join(EXE_DIR, "downloads", "Paybills")
        os.makedirs(base_downloads, exist_ok=True)
        return base_downloads

    def get_excel_sheet_names(self, filepath: str) -> List[str]:
        if not filepath or not os.path.exists(filepath):
            return []
        low = filepath.lower()
        if low.endswith(".csv"):
            return ["Default"]
        if low.endswith(".xlsx"):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(filepath, read_only=True)
                sheets = list(wb.sheetnames)
                try:
                    wb.close()
                except Exception:
                    pass
                return sheets
            except Exception:
                return ["Sheet1"]
        elif low.endswith(".xls"):
            try:
                import xlrd
                wb = xlrd.open_workbook(filepath, on_demand=True)
                sheets = list(wb.sheet_names())
                try:
                    wb.release_resources()
                except Exception:
                    pass
                return sheets
            except Exception:
                return ["Sheet1"]
        return ["Default"]

    def parse_voucher_excel(self, filepath: str, sheet_name: Optional[str] = None, filter_mh: Optional[str] = None) -> Dict[str, Any]:
        if not filepath or not os.path.exists(filepath):
            return {"error": "File does not exist."}
        try:
            from services.common import load_voud_scraper
            scraper = load_voud_scraper()
            resolve_treasury_code = scraper.resolve_treasury_code
            TREASURY_MAP = scraper.TREASURY_MAP
            TREASURY_IDS = scraper.TREASURY_IDS
            raw_rows = scraper.parse_excel_sheet(filepath, log_cb=self._push_log, sheet_name=sheet_name)
        except Exception as e:
            return {"error": f"Failed to parse spreadsheet: {e}"}

        vouchers = []
        treasuries = set()
        mhs = set()

        for idx, r in enumerate(raw_rows, 1):
            vou_no = str(r.get("voucher") or r.get("voucher_no") or "").strip()
            if not vou_no:
                continue

            mh_val = str(r.get("mh") or "").strip()
            if filter_mh and filter_mh.strip() and mh_val != filter_mh.strip():
                continue

            tr_val = str(r.get("treasury") or "").strip()
            ddo_val = str(r.get("ddo") or "").strip()
            tr_code = resolve_treasury_code(tr_val, ddo=ddo_val) if tr_val else ""

            if (not tr_code or tr_code == "ACD" or tr_code not in TREASURY_MAP.values()) and len(ddo_val) >= 3 and ddo_val[:3].isdigit():
                cand = ddo_val[:3]
                if cand in TREASURY_MAP.values() or any(cand in v for v in TREASURY_IDS.values()):
                    tr_code = cand
            if not tr_code and tr_val == "ACD":
                tr_code = "050"

            m_val = int(r.get("month") or 1)
            y_val = int(r.get("year") or datetime.datetime.now().year)
            amt_val = float(r.get("amount") or 0.0)

            v_item = {
                "s_no": idx,
                "voucher_no": vou_no,
                "treasury": tr_code or tr_val,
                "mh": mh_val,
                "month": m_val,
                "year": y_val,
                "amount": amt_val,
                "ddo": ddo_val,
                "status": "Pending"
            }
            vouchers.append(v_item)
            if v_item["treasury"]:
                treasuries.add(v_item["treasury"])
            if v_item["mh"]:
                mhs.add(v_item["mh"])

        return {
            "success": True,
            "filepath": filepath,
            "filename": os.path.basename(filepath),
            "sheet": sheet_name,
            "vouchers": vouchers,
            "total": len(vouchers),
            "treasuries": sorted(list(treasuries)),
            "major_heads": sorted(list(mhs))
        }

    def start_download(self, config: Dict[str, Any]) -> Dict[str, Any]:
        if self._worker_thread and self._worker_thread.is_alive():
            return {"error": "Payroll download is already running."}

        self._stop_event.clear()
        self._is_running = True
        self._is_paused = False
        self.failed_tasks.clear()

        # Reset stats
        self.stats = {"total": 0, "current": 0, "success": 0, "skipped": 0, "failed": 0, "percent": 0.0}

        def run():
            try:
                mode = config.get("download_mode", "criteria")
                if mode == "excel":
                    self._run_excel_downloader(config)
                else:
                    self._run_downloader(config)
            except Exception as e:
                self._push_log(f"❌ Critical error in payroll downloader: {e}", "#f87171")
            finally:
                self._is_running = False
                self.api._push_call("onPayrollDownloaderState", {"isRunning": False})
                session_manager.on_batch_finished(keep_alive=config.get("keep_alive", True), log_cb=self._push_log)

        self._worker_thread = threading.Thread(target=run, daemon=True, name="PayrollDownloaderWorker")
        self._worker_thread.start()
        self.api._push_call("onPayrollDownloaderState", {"isRunning": True})
        return {"status": "started"}

    def stop_download(self) -> Dict[str, Any]:
        if not self._is_running:
            return {"status": "not_running"}
        self._stop_event.set()
        self._push_log("🛑 Stop requested. Finishing current item and saving progress...", "#fbbf24")
        return {"status": "stopping"}

    def _generate_months(self, start_m: int, start_y: int, end_m: int, end_y: int) -> List[Tuple[str, str]]:
        months = []
        cur = datetime.datetime(start_y, start_m, 1)
        end = datetime.datetime(end_y, end_m, 1)
        while cur <= end:
            months.append((cur.strftime("%Y"), cur.strftime("%m")))
            dim = calendar.monthrange(cur.year, cur.month)[1]
            cur += datetime.timedelta(days=dim)
            cur = datetime.datetime(cur.year, cur.month, 1)
        return months

    def _run_downloader(self, config: Dict[str, Any]):
        username = config.get("username", "").strip()
        password = config.get("password", "").strip()
        treasury_full = config.get("treasury", "").strip()
        from services.common import load_voud_scraper
        scraper = load_voud_scraper()
        resolve_treasury_code, TREASURY_MAP = scraper.resolve_treasury_code, scraper.TREASURY_MAP
        treasury = resolve_treasury_code(treasury_full)
        if not treasury or treasury == "ACD" or treasury not in TREASURY_MAP.values():
            m_dig = re.search(r"\b(\d{3})\b", treasury_full)
            if m_dig:
                treasury = m_dig.group(1)
            elif "ACD" in treasury_full.upper():
                treasury = "050"
            else:
                treasury = treasury_full.split("-")[0].strip()[:3]
        dept = config.get("dept", "").strip()
        mhcd = config.get("mh", "").strip()
        start_month = int(config.get("start_month", 1))
        start_year = int(config.get("start_year", datetime.datetime.now().year))
        end_month = int(config.get("end_month", 12))
        end_year = int(config.get("end_year", datetime.datetime.now().year))
        fast_http = bool(config.get("fast_http", True))
        workers = int(config.get("workers", 4))
        retry_failed_only = bool(config.get("retry_failed_only", False))

        output_dir = config.get("output_dir", "").strip() or self.get_default_download_dir(treasury)
        os.makedirs(output_dir, exist_ok=True)

        if not username or not password:
            creds = self.api.workspace.load_credentials()
            username = username or creds.get("username", "")
            password = password or creds.get("password", "")

        if not username or not password:
            self._push_log("❌ Error: Portal Username and Password are required!", "#f87171")
            return

        session_manager.save_credentials(username, password)

        months_to_process = self._generate_months(start_month, start_year, end_month, end_year)
        self._push_log(f"🚀 Initializing Payroll Downloader for Treasury {treasury}, Dept {dept}, MH {mhcd} ({len(months_to_process)} months)...", "#38bdf8")
        self._push_log(f"📁 Output Directory: {output_dir}", "#94a3b8")
        self._push_log(f"⚡ Mode: {'Fast Direct HTTP (' + str(workers) + ' threads)' if fast_http else 'Browser Native Download'}", "#a78bfa")

        # Launch or reuse Playwright CDP Chrome instance
        from playwright.sync_api import sync_playwright
        login_portal = scraper.login_portal
        wait_and_get_locator = scraper.wait_and_get_locator

        cdp_url, chrome_proc, _ = session_manager.get_or_launch_cdp_browser(headful=True, log_cb=self._push_log)
        if not cdp_url:
            self._push_log("❌ Failed to connect to Chrome browser. Aborting.", "#f87171")
            return

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.connect_over_cdp(cdp_url)
            except Exception as conn_err:
                self._push_log(f"❌ Playwright CDP connection error: {conn_err}", "#f87171")
                return

            state_file = session_manager.get_valid_storage_state()
            ctx_args = {"accept_downloads": True, "no_viewport": True}
            if state_file:
                ctx_args["storage_state"] = state_file

            context = browser.new_context(**ctx_args)
            page = context.new_page()
            page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            # Perform portal login or reuse existing session
            self._push_log("Verifying IFMIS session authentication...", "#cbd5e1")
            active_page = login_portal(page, username, password, log_cb=self._push_log, stop_event=self._stop_event)
            if not active_page:
                self._push_log("❌ Authentication failed or was cancelled.", "#f87171")
                context.close()
                browser.close()
                return

            try:
                if "gethomepage" not in (active_page.url or "").lower():
                    self._push_log("Navigating browser to IFMIS Home...", "#cbd5e1")
                    active_page.goto(
                        "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage",
                        timeout=35000,
                        wait_until="domcontentloaded"
                    )
                    time.sleep(1.0)
            except Exception:
                pass

            session_manager.save_storage_state(context)
            session_manager.sync_cookies_to_http()

            # Initialize HTTP session if fast_http enabled
            http_session = None
            if fast_http:
                http_session = session_manager.get_http_session(max_workers=workers)

            # Process each month
            for m_idx, (year_str, month_str) in enumerate(months_to_process, 1):
                if self._stop_event.is_set():
                    break

                self._push_log(f"\n📅 Processing Month {m_idx}/{len(months_to_process)} → {month_str}/{year_str}...", "#60a5fa")

                try:
                    # Navigate to IFMIS report landing
                    active_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm", timeout=30000, wait_until="domcontentloaded")
                except Exception:
                    pass

                # Open report selection page
                try:
                    active_page.goto(
                        "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=treasuryMajorWiseVoucher&elementId=7052054",
                        timeout=40000,
                        wait_until="domcontentloaded"
                    )
                except Exception as e:
                    self._push_log(f"⚠️ Notice navigating to report URL: {e}", "#fbbf24")

                try:
                    active_page.wait_for_selector("#report", timeout=15000)
                except Exception:
                    # Fallback to navigating home and clicking Reports -> Salary Voucher Details
                    try:
                        active_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm", timeout=25000, wait_until="domcontentloaded")
                        mod_btn = active_page.locator("a[onclick*='moduleCode=1000147']")
                        if mod_btn.count() > 0:
                            mod_btn.first.click()
                            time.sleep(1.0)
                        elem_btn = active_page.locator("a[href*='elementId=7052054']")
                        if elem_btn.count() > 0:
                            elem_btn.first.click()
                        active_page.wait_for_selector("#report", timeout=15000)
                    except Exception as ex2:
                        self._push_log(f"⚠️ Could not load report dropdown for {month_str}/{year_str}: {ex2}. Skipping.", "#fbbf24")
                        continue

                # Select 'Treasury Wise Salary Voucher Details'
                report_dropdown = active_page.locator("#report")
                try:
                    active_page.wait_for_function("document.querySelectorAll('#report option').length > 1", timeout=8000)
                except Exception:
                    pass

                opt_val = None
                for i in range(report_dropdown.locator("option").count()):
                    txt = report_dropdown.locator("option").nth(i).inner_text().strip()
                    val = report_dropdown.locator("option").nth(i).get_attribute("value") or ""
                    if "Treasury Wise Salary Voucher Details" in txt or "Salary Voucher" in txt or val in ("2001", "2002"):
                        opt_val = val
                        break

                if opt_val:
                    report_dropdown.select_option(value=opt_val)
                    try:
                        active_page.evaluate(f"""() => {{
                            let rep = document.getElementById('report');
                            if (rep) {{
                                rep.value = '{opt_val}';
                                rep.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            }}
                        }}""")
                    except Exception:
                        pass
                else:
                    try:
                        report_dropdown.select_option(value="2001")
                    except Exception:
                        self._push_log("⚠️ 'Treasury Wise Salary Voucher Details' option not found in report dropdown.", "#fbbf24")
                        continue

                time.sleep(0.6)

                # Select Treasury
                try:
                    active_page.wait_for_selector("#treasuryCode", timeout=8000)
                    tr_loc = active_page.locator("#treasuryCode")
                    tr_opts = tr_loc.locator("option")
                    sel_tr = None
                    for i in range(tr_opts.count()):
                        t = tr_opts.nth(i).inner_text().strip()
                        v = tr_opts.nth(i).get_attribute("value") or ""
                        if t.startswith(treasury) or f"~{treasury}~" in v or v.startswith(f"{treasury}~") or f"-{treasury}-" in t or treasury in t:
                            sel_tr = v
                            break
                    if sel_tr:
                        tr_loc.select_option(value=sel_tr)
                        try:
                            active_page.evaluate(f"""() => {{
                                let tr = document.getElementById('treasuryCode');
                                if (tr) {{
                                    tr.value = '{sel_tr}';
                                    tr.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                }}
                            }}""")
                        except Exception:
                            pass
                except Exception as ex:
                    self._push_log(f"⚠️ Error selecting treasury code {treasury}: {ex}", "#fbbf24")

                time.sleep(0.4)

                # Select Financial Year & Month
                try:
                    active_page.wait_for_selector("#FinYear", timeout=6000)
                    active_page.locator("#FinYear").select_option(value=year_str)
                    time.sleep(0.3)
                    active_page.locator("#Month").select_option(value=month_str)
                except Exception as ex:
                    self._push_log(f"⚠️ Error selecting Year/Month: {ex}", "#fbbf24")

                time.sleep(0.5)

                # Wait for Head of Account (#HoA) to populate
                try:
                    active_page.wait_for_selector("#HoA", timeout=10000)
                    hoa_loc = active_page.locator("#HoA")
                    for _ in range(25):
                        if hoa_loc.locator("option").count() > 1:
                            break
                        time.sleep(0.3)

                    hoa_opts = hoa_loc.locator("option")
                    sel_hoa = None
                    for i in range(hoa_opts.count()):
                        val = hoa_opts.nth(i).get_attribute("value") or ""
                        txt = hoa_opts.nth(i).inner_text().strip()
                        if val == mhcd or mhcd in txt:
                            sel_hoa = val
                            break
                    if sel_hoa:
                        hoa_loc.select_option(value=sel_hoa)
                        self._push_log(f"✅ Selected Major Head: {sel_hoa}", "#34d399")
                    else:
                        hoa_loc.select_option(value=mhcd)
                except Exception as ex:
                    self._push_log(f"⚠️ Major Head selection notice: {ex}", "#fbbf24")

                time.sleep(0.8)

                # Wait for #voucherNumber options to load
                voucher_items = []
                try:
                    active_page.wait_for_selector("#voucherNumber", timeout=15000)
                    v_loc = active_page.locator("#voucherNumber")
                    for _ in range(60):
                        if self._stop_event.is_set():
                            break
                        cnt = v_loc.locator("option").count()
                        if cnt > 1:
                            # Verify if real values loaded
                            first_val = v_loc.locator("option").nth(1).get_attribute("value") or ""
                            if first_val and first_val != "-1" and first_val != "0":
                                break
                        time.sleep(0.5)

                    v_opts = v_loc.locator("option")
                    for i in range(v_opts.count()):
                        val = v_opts.nth(i).get_attribute("value") or ""
                        txt = v_opts.nth(i).inner_text().strip()
                        if val and val not in ("-1", "0", "") and txt != "--Select--":
                            bill_no = val.split("~")[0].strip() if "~" in val else val
                            # extract numeric voucher
                            v_match = re.search(r'(\d+)', txt)
                            v_no = v_match.group(1) if v_match else val
                            voucher_items.append({
                                "bill_no": bill_no,
                                "voucher_no": v_no,
                                "voucher_text": txt,
                                "raw_value": val,
                                "year": year_str,
                                "month": month_str,
                                "treasury": treasury,
                                "mh": mhcd,
                                "dept": dept
                            })
                except Exception as ex:
                    self._push_log(f"⚠️ Error reading vouchers for {month_str}/{year_str}: {ex}", "#fbbf24")

                self._push_log(f"📊 Discovered {len(voucher_items)} vouchers for {month_str}/{year_str}.", "#a78bfa")
                self.stats["total"] += len(voucher_items)
                self._push_stats()

                if not voucher_items:
                    continue

                # Filter vouchers by skip check
                tasks_to_download = []
                for item in voucher_items:
                    # Standard TI Studio naming
                    v_no = item["voucher_no"]
                    target_filename = f"PayBill_{mhcd}_{treasury}_{v_no}_{year_str}{month_str}.xls"
                    target_filepath = os.path.join(output_dir, target_filename)
                    marker_file = os.path.join(output_dir, f"{target_filename}.marker")

                    if (os.path.exists(target_filepath) and os.path.getsize(target_filepath) > 500) or os.path.exists(marker_file):
                        self.stats["skipped"] += 1
                        self.stats["current"] += 1
                        continue

                    item["target_filepath"] = target_filepath
                    item["marker_file"] = marker_file
                    tasks_to_download.append(item)

                self._push_stats()

                if not tasks_to_download:
                    self._push_log(f"✅ All vouchers for {month_str}/{year_str} already downloaded.", "#34d399")
                    continue

                # Execute downloads (Fast Direct HTTP vs Browser)
                if fast_http and http_session:
                    self._push_log(f"⚡ Downloading {len(tasks_to_download)} paybills via Fast HTTP Pool...", "#38bdf8")
                    self._download_batch_http(http_session, tasks_to_download, workers, output_dir)
                else:
                    self._push_log(f"🌐 Downloading {len(tasks_to_download)} paybills via Browser Click...", "#38bdf8")
                    self._download_batch_browser(active_page, context, tasks_to_download, output_dir)

            self._push_log(f"\n🏁 Payroll Download Complete! Succeeded: {self.stats['success']}, Skipped: {self.stats['skipped']}, Failed: {self.stats['failed']}", "#34d399")
            self.api._push_call("onPayrollDownloaderFinished", {
                "title": "Payroll Download Complete",
                "message": f"Successfully processed {self.stats['current']}/{self.stats['total']} vouchers across selected months."
            })

            context.close()
            browser.close()

    def _download_batch_http(self, session: requests.Session, tasks: List[Dict[str, Any]], max_workers: int, output_dir: str):
        def _fetch(task, w_id):
            if self._stop_event.is_set():
                return task, False, "Cancelled"

            local_session = session
            b_no = task.get("bill_no", "")
            target_path = task["target_filepath"]
            marker_path = task["marker_file"]

            # Report URL pattern
            gen_url = (
                f"https://ifmisprod.mptreasury.gov.in/IFMS/hrms.htm?actionFlag=retrievePayrollBillEmpDetails"
                f"&payrollBillId={b_no}&rndFlag=1&payrollBillEmpCode=&elementId=100013806&reportCode=161006&action=generateReport"
            )
            export_url = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=reportService&reportCode=161006&action=ExportReport&ExportFormat=4"

            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm",
                "Accept": "*/*"
            }

            for attempt in range(1, 4):
                if self._stop_event.is_set():
                    return task, False, "Cancelled"
                try:
                    # 1. Trigger report generation
                    r_gen = local_session.get(gen_url, headers=headers, timeout=25, verify=False, allow_redirects=True)
                    if r_gen.status_code in (301, 302, 303) or "j_username" in r_gen.text:
                        # Auto-recover session
                        self._push_log(f"⚠️ [Worker {w_id}] Session expired. Initiating auto-recovery...", "#fbbf24")
                        if session_manager.recover_session(log_cb=self._push_log):
                            local_session = session_manager.get_http_session()
                            continue
                        else:
                            return task, False, "Session expired"

                    time.sleep(0.8)

                    # 2. Export XLS stream
                    r_exp = local_session.get(export_url, headers=headers, timeout=30, verify=False, allow_redirects=True)
                    if r_exp.status_code == 200 and len(r_exp.content) >= 300:
                        with open(target_path, "wb") as f:
                            f.write(r_exp.content)
                        with open(marker_path, "w", encoding="utf-8") as mf:
                            mf.write("DONE")
                        return task, True, ""
                except Exception as ex:
                    time.sleep(1.0)

            return task, False, "Failed after 3 attempts"

        num_workers = max(1, min(max_workers, len(tasks), 10))
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            futures = {executor.submit(_fetch, t, idx % num_workers + 1): t for idx, t in enumerate(tasks)}
            for fut in as_completed(futures):
                if self._stop_event.is_set():
                    break
                task, ok, err = fut.result()
                self.stats["current"] += 1
                if ok:
                    self.stats["success"] += 1
                    self._push_log(f"✅ Downloaded: Vou #{task['voucher_no']} (Bill: {task['bill_no']}) → {os.path.basename(task['target_filepath'])}", "#34d399")
                else:
                    self.stats["failed"] += 1
                    self.failed_tasks.append(task)
                    self._push_log(f"❌ Failed: Vou #{task['voucher_no']} (Bill: {task['bill_no']}): {err}", "#f87171")
                self._push_stats(current_voucher=f"Vou #{task['voucher_no']}")

    def _download_batch_browser(self, page, context, tasks: List[Dict[str, Any]], output_dir: str):
        voucher_dropdown = page.locator("#voucherNumber")
        for task in tasks:
            if self._stop_event.is_set():
                break

            v_text = task["voucher_text"]
            v_no = task["voucher_no"]
            target_path = task["target_filepath"]
            marker_path = task["marker_file"]

            self._push_log(f"⏳ Selecting Voucher: {v_text}...", "#cbd5e1")
            try:
                voucher_dropdown.select_option(label=v_text)
            except Exception:
                try: voucher_dropdown.select_option(value=task["raw_value"])
                except Exception: pass

            time.sleep(0.5)

            # Click Show Report / Submit
            try:
                submit_btn = page.locator("#btnSubmit")
                with context.expect_page(timeout=25000) as new_page_info:
                    submit_btn.click()
                new_tab = new_page_info.value
                new_tab.wait_for_load_state("domcontentloaded", timeout=25000)

                # Find Excel export link/button
                excel_btn = None
                excel_xpaths = [
                    "//a[contains(text(),'Excel')]",
                    "//img[contains(@src,'excel')]",
                    "//img[contains(@src,'xls')]",
                    "//a[contains(@href,'xls')]",
                    "//a[contains(@href,'excel')]"
                ]
                for xp in excel_xpaths:
                    loc = new_tab.locator(f"xpath={xp}")
                    if loc.count() > 0 and loc.first.is_visible():
                        excel_btn = loc.first
                        break

                if excel_btn:
                    with new_tab.expect_download(timeout=25000) as download_info:
                        excel_btn.click(no_wait_after=True)
                    dl = download_info.value
                    dl.save_as(target_path)
                    with open(marker_path, "w", encoding="utf-8") as mf:
                        mf.write("DONE")
                    self.stats["success"] += 1
                    self._push_log(f"✅ Saved: Vou #{v_no} → {os.path.basename(target_path)}", "#34d399")
                else:
                    self.stats["failed"] += 1
                    self.failed_tasks.append(task)
                    self._push_log(f"⚠️ Excel export link not found for Vou #{v_no}", "#fbbf24")

                try: new_tab.close()
                except Exception: pass
            except Exception as e:
                self.stats["failed"] += 1
                self.failed_tasks.append(task)
                self._push_log(f"❌ Failed to download Vou #{v_no}: {e}", "#f87171")

            self.stats["current"] += 1
            self._push_stats(current_voucher=f"Vou #{v_no}")

    def _run_excel_downloader(self, config: Dict[str, Any]):
        username = config.get("username", "").strip()
        password = config.get("password", "").strip()
        fast_http = bool(config.get("fast_http", True))
        workers = int(config.get("workers", 4))

        vouchers = config.get("vouchers")
        if not vouchers and config.get("excel_path"):
            parsed = self.parse_voucher_excel(config.get("excel_path"), config.get("sheet_name"), config.get("filter_mh"))
            vouchers = parsed.get("vouchers", [])

        if not vouchers:
            self._push_log("❌ Error: No valid vouchers found to download.", "#f87171")
            return

        fallback_tr = config.get("treasury", "").split("-")[0].strip()[:3]
        for v in vouchers:
            if not v.get("treasury") and fallback_tr:
                v["treasury"] = fallback_tr

        default_tr = vouchers[0].get("treasury", "") or fallback_tr or "Default"
        output_dir = config.get("output_dir", "").strip() or self.get_default_download_dir(default_tr)
        os.makedirs(output_dir, exist_ok=True)

        if not username or not password:
            creds = self.api.workspace.load_credentials()
            username = username or creds.get("username", "")
            password = password or creds.get("password", "")

        if not username or not password:
            self._push_log("❌ Error: Portal Username and Password are required!", "#f87171")
            return

        session_manager.save_credentials(username, password)

        self.stats = {"total": len(vouchers), "current": 0, "success": 0, "skipped": 0, "failed": 0, "percent": 0.0}
        self._push_stats()
        self._push_log(f"🚀 Initializing Excel Paybill Downloader for {len(vouchers)} vouchers...", "#38bdf8")
        self._push_log(f"📁 Target Directory: {output_dir}", "#94a3b8")

        # 1. First pass: check which vouchers already exist on disk
        pending_vouchers = []
        for idx, v in enumerate(vouchers):
            v_no = v["voucher_no"]
            mh = v["mh"]
            tr = v["treasury"]
            yr = v["year"]
            mo = int(v["month"])

            # Standard TI Studio Pro file naming
            target_fn = f"PayBill_{mh}_{tr}_{v_no}_{yr}{mo:02d}.xls"
            target_fp = os.path.join(output_dir, target_fn)
            marker_fp = target_fp + ".marker"

            if os.path.exists(marker_fp) or (os.path.exists(target_fp) and os.path.getsize(target_fp) >= 300):
                self.stats["current"] += 1
                self.stats["skipped"] += 1
                v["status"] = "Skipped"
                self.api._push_call("onPayrollDownloaderItemUpdated", {"index": idx, "voucher_no": v_no, "status": "Skipped"})
                self._push_stats(current_voucher=f"Vou #{v_no}")
            else:
                v["target_filepath"] = target_fp
                v["marker_file"] = marker_fp
                v["index"] = idx
                pending_vouchers.append(v)

        if not pending_vouchers:
            self._push_log("🎉 All vouchers in the Excel sheet are already downloaded!", "#34d399")
            self.api._push_call("onPayrollDownloaderFinished", {
                "title": "Batch Completed",
                "message": f"All {len(vouchers)} vouchers already present in download directory."
            })
            return

        self._push_log(f"📋 {len(pending_vouchers)} vouchers pending extraction.", "#a78bfa")

        # Launch Playwright / CDP Chrome
        from playwright.sync_api import sync_playwright
        from services.common import load_voud_scraper
        scraper = load_voud_scraper()
        login_portal = scraper.login_portal
        search_voucher = scraper.search_voucher
        get_locator_in_frames = scraper.get_locator_in_frames
        resilient_wait_for = scraper.resilient_wait_for
        wait_for_page_ready = scraper.wait_for_page_ready
        resolve_treasury_code = scraper.resolve_treasury_code
        TREASURY_MAP = scraper.TREASURY_MAP
        TREASURY_IDS = scraper.TREASURY_IDS

        cdp_url, chrome_proc, _ = session_manager.get_or_launch_cdp_browser(headful=True, log_cb=self._push_log)
        if not cdp_url:
            self._push_log("❌ Failed to connect to Chrome browser. Aborting.", "#f87171")
            return

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.connect_over_cdp(cdp_url)
            except Exception as conn_err:
                self._push_log(f"❌ Playwright CDP connection error: {conn_err}", "#f87171")
                return

            state_file = session_manager.get_valid_storage_state()
            ctx_args = {"accept_downloads": True, "no_viewport": True}
            if state_file:
                ctx_args["storage_state"] = state_file

            context = browser.new_context(**ctx_args)
            page = context.new_page()
            page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            # Perform portal login or reuse existing session
            self._push_log("Verifying IFMIS session authentication...", "#cbd5e1")
            active_page = login_portal(page, username, password, log_cb=self._push_log, stop_event=self._stop_event)
            if not active_page:
                self._push_log("❌ Authentication failed or was cancelled.", "#f87171")
                context.close()
                browser.close()
                return

            # Ensure browser navigates to Approved Bills portal to seal session state
            try:
                if "rnd-toapprovedbillstreasurywise" not in (active_page.url or "").lower():
                    self._push_log("Navigating browser to Approved Bills Portal...", "#cbd5e1")
                    active_page.goto(
                        "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358",
                        timeout=35000,
                        wait_until="domcontentloaded"
                    )
                    time.sleep(1.0)
            except Exception as nav_e:
                self._push_log(f"Notice navigating to approved bills: {nav_e}", "#94a3b8")

            session_manager.save_storage_state(context)
            session_manager.sync_cookies_to_http()

            # Extract live treasury dropdown options from active portal page for 100% precision
            live_tr_options = {}
            try:
                live_tr_options = active_page.evaluate("""() => {
                    const opts = {};
                    document.querySelectorAll('#cmbTreasuryCodeName option').forEach(o => {
                        if (o.value && o.value !== '-1') {
                            opts[o.value.trim()] = o.text.trim();
                        }
                    });
                    return opts;
                }""")
            except Exception:
                pass

            http_session = None
            if fast_http:
                http_session = session_manager.get_http_session(max_workers=workers)
                if http_session:
                    http_session.verify = False

            self._push_log(f"📦 Processing {len(pending_vouchers)} pending vouchers via Approved Bills Portal...", "#38bdf8")

            # Helper to resolve treasury option value

            def resolve_treasury_option_val(raw_tr: str, ddo_val: str = None) -> str:
                code = resolve_treasury_code(raw_tr, ddo=ddo_val)
                if (not code or code == "ACD" or code not in TREASURY_MAP.values()) and ddo_val:
                    ddo_c = re.sub(r"[^\d]", "", str(ddo_val).strip())
                    if len(ddo_c) >= 3 and (ddo_c[:3] in TREASURY_MAP.values() or any(ddo_c[:3] in v for v in TREASURY_IDS.values())):
                        code = ddo_c[:3]
                if not code and (raw_tr == "ACD" or str(config.get("treasury")) == "ACD"):
                    code = "050"
                elif not code and config.get("treasury"):
                    code = resolve_treasury_code(config.get("treasury")) or str(config.get("treasury"))

                # 1. Match against live options extracted directly from browser DOM
                if live_tr_options:
                    for val, txt in live_tr_options.items():
                        if code and (f"~{code}~" in val or val.startswith(f"{code}~") or txt.startswith(f"{code} ") or txt.startswith(f"{code}-") or f"({code})" in txt):
                            return val
                        if code and f"-{code}-" in txt:
                            return val
                # 2. Match against pre-mapped TREASURY_IDS
                if code:
                    for k, v in TREASURY_IDS.items():
                        if f"~{code}~" in v or k.startswith(f"{code}-") or f"-{code}-" in k:
                            return v
                return code or str(raw_tr)

            def fetch_bill_meta_http(sess, tr_val, f_date, t_date, mh_code, vou_num):
                payload = {
                    "cmbTreasuryCodeName": str(tr_val or ""),
                    "cmbBillType": "-1",
                    "txtFrmBillDate": str(f_date or ""),
                    "txtToBillDate": str(t_date or ""),
                    "txtMajorHead": str(mh_code or ""),
                    "txtSerialNo": str(vou_num or ""),
                    "txtBillCntrlNo": "",
                    "txtBillRefNo": "",
                    "txtNetAmt": "",
                    "billStatus": "-1",
                    "helpHtml": "rnd/Process/Payment Processing.html",
                }
                page_url = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358"

                # Warm up Struts form context once per session
                if not getattr(sess, "_approved_bills_warmed", False):
                    try:
                        get_headers = dict(DEFAULT_HEADERS)
                        get_headers.pop('Content-Type', None)
                        g_resp = sess.get(page_url, headers=get_headers, timeout=25, verify=False, allow_redirects=False)
                        if g_resp.status_code == 200:
                            sess._approved_bills_warmed = True
                    except Exception:
                        pass

                try:
                    resp = sess.post(page_url, data=payload, headers=DEFAULT_HEADERS, timeout=30, verify=False, allow_redirects=False)
                    if resp.status_code in (301, 302, 303, 307):
                        return None, "Session expired"
                    if resp.status_code != 200:
                        return None, f"HTTP Status {resp.status_code}"

                    content_low = resp.text.lower()
                    if "j_username" in resp.text or "please login" in content_low or "session timeout" in content_low:
                        return None, "Session expired"
                    if "no record found" in content_low or "no records found" in content_low or "no results found" in content_low:
                        return None, "No Results Found"

                    soup = BeautifulSoup(resp.text, "html.parser")
                    table = soup.find("table", id="lstBillRegTxnVO") or soup.find("table", id="tblSrchRslt")
                    if not table:
                        ctrl_link = soup.find("a", onclick=re.compile(r"showBillDtlByCtrlNo", re.I))
                        if ctrl_link:
                            table = ctrl_link.find_parent("table")

                    matched_records = []
                    if table:
                        tbody = table.find("tbody")
                        rows = (tbody or table).find_all("tr")
                        for r in rows:
                            tds = r.find_all("td")
                            if len(tds) < 3:
                                continue
                            col0_html = str(tds[0])
                            m_ctrl = re.search(r"showBillDtlByCtrlNo\s*\(\s*['\"]?(\d{5,16})", col0_html)
                            b_ctrl = m_ctrl.group(1).strip() if m_ctrl else ""
                            if not b_ctrl:
                                m_alt = re.search(r"(\d{10,16})", tds[0].get_text(strip=True))
                                if m_alt:
                                    b_ctrl = m_alt.group(1).strip()

                            col1_html = str(tds[1]) if len(tds) > 1 else ""
                            col1_text = tds[1].get_text(strip=True) if len(tds) > 1 else ""
                            m_pid = re.search(r"payrollBillId=(\d{5,16})", col1_html)
                            if not m_pid:
                                m_pid = re.search(r"Pay\s*Bill/(\d{5,16})", col1_text, re.IGNORECASE)
                            if not m_pid:
                                m_pid = re.search(r"retrievePayrollBillEmpDetails\s*\(\s*['\"]?(\d{5,16})", col1_html)
                            pid = m_pid.group(1).strip() if m_pid else b_ctrl

                            ddo_code = tds[2].get_text(strip=True) if len(tds) > 2 else ""
                            vou_date = tds[3].get_text(strip=True) if len(tds) > 3 else ""
                            bill_type = tds[4].get_text(strip=True) if len(tds) > 4 else ""
                            vou_full_no = tds[5].get_text(strip=True) if len(tds) > 5 else ""
                            gross_amt = tds[6].get_text(strip=True) if len(tds) > 6 else ""
                            net_amt = tds[7].get_text(strip=True) if len(tds) > 7 else ""
                            major_head = tds[8].get_text(strip=True) if len(tds) > 8 else ""

                            if b_ctrl or pid:
                                matched_records.append({
                                    "bill_control_no": b_ctrl,
                                    "payroll_bill_id": pid or b_ctrl,
                                    "bill_type": bill_type,
                                    "ddo_code": ddo_code,
                                    "voucher_no": vou_full_no,
                                    "gross_amt": gross_amt,
                                    "net_amt": net_amt,
                                    "major_head": major_head
                                })

                    if matched_records:
                        target_clean = re.sub(r'^[0]+', '', str(vou_num).strip()) if vou_num else ""
                        if target_clean:
                            for rec in matched_records:
                                full_v = rec.get("voucher_no", "")
                                parts = re.split(r'[/_\-]', full_v)
                                if parts:
                                    last_part = re.sub(r'^[0]+', '', parts[-1].strip())
                                    if last_part and last_part == target_clean:
                                        return rec, None
                        for rec in matched_records:
                            if "pay bill" in rec.get("bill_type", "").lower():
                                return rec, None
                        return matched_records[0], None

                    # Fallback Regex Patterns
                    m_ctrl = re.search(r"showBillDtlByCtrlNo\s*\(\s*(?:'[^']+'\s*,\s*)?'(\d{5,16})'\s*\)", resp.text)
                    b_ctrl_fb = m_ctrl.group(1).strip() if m_ctrl else None
                    if not b_ctrl_fb:
                        m_ctrl_alt = re.search(r"billControlNo[\"']?\s*[:=,]\s*[\"']?(\d{5,16})", resp.text, re.IGNORECASE)
                        if m_ctrl_alt:
                            b_ctrl_fb = m_ctrl_alt.group(1).strip()
                    if b_ctrl_fb:
                        m_pid = re.search(r"payrollBillId=(\d{5,16})", resp.text)
                        if not m_pid:
                            m_pid = re.search(r"retrievePayrollBillEmpDetails\s*\(\s*['\"]?(\d{5,16})", resp.text)
                        pid_fb = m_pid.group(1).strip() if m_pid else b_ctrl_fb
                        return {
                            "bill_control_no": b_ctrl_fb,
                            "payroll_bill_id": pid_fb,
                            "bill_type": "Pay Bill"
                        }, None

                    return None, "No matching voucher row"
                except Exception as ex:
                    return None, str(ex)

            def download_paybill_xls_http(sess, bill_ctrl, pay_id, target_fp, marker_fp, yr, mo, v_no, tr, mh):
                pid = str(pay_id or bill_ctrl).strip()
                emp_url = (
                    f"https://ifmisprod.mptreasury.gov.in/IFMS/hrms.htm?actionFlag=retrievePayrollBillEmpDetails"
                    f"&payrollBillId={pid}&rndFlag=1&payrollBillEmpCode=&elementId=100013806&reportCode=161006&action=generateReport"
                )
                export_url = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=reportService&reportCode=161006&action=ExportReport&ExportFormat=4"

                try:
                    with _REPORT_LOCK:
                        h_emp = {
                            "User-Agent": DEFAULT_HEADERS.get("User-Agent", "Mozilla/5.0"),
                            "Referer": "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358",
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                        }
                        r1 = sess.get(emp_url, headers=h_emp, timeout=25, verify=False, allow_redirects=False)
                        if r1.status_code in (301, 302, 303, 307) or "j_username" in r1.text or "please login" in r1.text.lower():
                            return False, "session_expired"

                        time.sleep(1.0)  # Allow Jasper engine buffer to render

                        h_exp = {
                            "User-Agent": DEFAULT_HEADERS.get("User-Agent", "Mozilla/5.0"),
                            "Referer": emp_url,
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
                        }
                        r2 = sess.get(export_url, headers=h_exp, timeout=30, verify=False, allow_redirects=False)
                        if r2.status_code in (301, 302, 303, 307) or "j_username" in r2.text or "please login" in r2.text.lower():
                            return False, "session_expired"

                        if r2.status_code == 200 and len(r2.content) < 300 and ("generating" in r2.text.lower() or "please wait" in r2.text.lower()):
                            time.sleep(1.5)
                            r2 = sess.get(export_url, headers=h_exp, timeout=30, verify=False, allow_redirects=False)

                        if r2.status_code == 200 and len(r2.content) >= 300:
                            low_c = r2.content[:2000].lower()
                            if b"no data available" in low_c or b"data not available" in low_c:
                                return False, "blank"

                            os.makedirs(os.path.dirname(target_fp), exist_ok=True)
                            with open(target_fp, "wb") as f:
                                f.write(r2.content)
                            with open(marker_fp, "w", encoding="utf-8") as mf:
                                mf.write(f"DONE_FAST_HTTP\nBillCtrlNo: {bill_ctrl}\nPayrollBillId: {pid}\n")

                            # Flatten/clean if available
                            try:
                                from services.common import load_voud_scraper
                                clean_and_save_flat_paybill = load_voud_scraper().clean_and_save_flat_paybill
                                cleaned_fp = target_fp.replace(".xls", "_Cleaned.xlsx")
                                clean_and_save_flat_paybill(target_fp, cleaned_fp, yr, mo, v_no, tr, mh, self._push_log)
                            except Exception:
                                pass

                            return True, "success"
                        elif r2.status_code == 200 and len(r2.content) < 300:
                            return False, "blank"
                        return False, f"HTTP Status {r2.status_code}"
                except Exception as ex:
                    if "session" in str(ex).lower() or "redirect" in str(ex).lower():
                        return False, "session_expired"
                    return False, str(ex)

            vouchers_for_browser = []

            # ── Fast HTTP Extraction Loop (Probe & Run) ───────────────
            if fast_http and http_session and pending_vouchers:
                self._push_log("⚡ Probing Fast Direct HTTP voucher bill resolution mode...", "#38bdf8")

                # Test probe with the first pending voucher
                test_v = pending_vouchers[0]
                t_tr_val = resolve_treasury_option_val(test_v["treasury"], ddo_val=test_v.get("ddo"))
                t_mo = int(test_v["month"])
                t_yr = test_v["year"]
                t_f = f"01/{t_mo:02d}/{t_yr}"
                t_dim = calendar.monthrange(int(t_yr), int(t_mo))[1]
                t_t = f"{t_dim:02d}/{t_mo:02d}/{t_yr}"

                rec_test, err_test = fetch_bill_meta_http(
                    http_session, t_tr_val, t_f, t_t, test_v["mh"], test_v["voucher_no"]
                )

                if rec_test or (err_test != "Session expired" and getattr(http_session, "_approved_bills_warmed", False)):
                    self._push_log("✅ Direct HTTP search operational! Running Fast HTTP download pool...", "#34d399")

                    def _process_fast_voucher(v_item, worker_idx):
                        if self._stop_event.is_set():
                            return v_item, False, "Cancelled"

                        v_no = v_item["voucher_no"]
                        tr = v_item["treasury"]
                        mh = v_item["mh"]
                        yr = v_item["year"]
                        mo = int(v_item["month"])

                        from_date = f"01/{mo:02d}/{yr}"
                        dim = calendar.monthrange(int(yr), int(mo))[1]
                        to_date = f"{dim:02d}/{mo:02d}/{yr}"

                        tr_val = resolve_treasury_option_val(tr, ddo_val=v_item.get("ddo"))

                        self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": "Searching"})
                        rec, err = fetch_bill_meta_http(http_session, tr_val, from_date, to_date, mh, v_no)

                        if not rec:
                            return v_item, False, err or "Not found"

                        b_type = str(rec.get("bill_type") or "").strip()
                        if b_type and b_type.lower() != "pay bill":
                            self._push_log(f"ℹ️ Voucher #{v_no} is '{b_type}' (Non-Paybill). Skipping.", "#94a3b8")
                            return v_item, True, "Non-Paybill"

                        self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": "Downloading"})
                        b_ctrl = rec.get("bill_control_no", "")
                        p_id = rec.get("payroll_bill_id", "") or b_ctrl

                        ok, dl_err = download_paybill_xls_http(http_session, b_ctrl, p_id, v_item["target_filepath"], v_item["marker_file"], yr, mo, v_no, tr, mh)
                        if ok:
                            return v_item, True, "Success"
                        elif dl_err == "blank":
                            return v_item, True, "Blank"
                        return v_item, False, dl_err

                    num_workers = max(1, min(workers, len(pending_vouchers), 8))
                    with ThreadPoolExecutor(max_workers=num_workers) as executor:
                        future_to_voucher = {
                            executor.submit(_process_fast_voucher, v, idx % num_workers + 1): v
                            for idx, v in enumerate(pending_vouchers)
                        }
                        for fut in as_completed(future_to_voucher):
                            if self._stop_event.is_set():
                                break
                            v_item, success, outcome = fut.result()
                            v_no = v_item["voucher_no"]

                            self.stats["current"] += 1
                            if success:
                                if outcome == "Non-Paybill" or outcome == "Blank":
                                    self.stats["skipped"] += 1
                                    stat_label = "Skipped"
                                    self._push_log(f"⏭️ Vou #{v_no}: {outcome} (Skipped).", "#94a3b8")
                                else:
                                    self.stats["success"] += 1
                                    stat_label = "Success"
                                    self._push_log(f"✅ Vou #{v_no}: Saved Paybill XLS ({os.path.basename(v_item['target_filepath'])}).", "#34d399")
                                self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": stat_label})
                            else:
                                # Queued for browser fallback
                                vouchers_for_browser.append(v_item)
                                self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": "Browser Mode"})

                            self._push_stats(current_voucher=f"Vou #{v_no}")

                else:
                    self._push_log(
                        f"ℹ️ Direct HTTP search unsupported by portal session ({err_test or 'No Table'}). "
                        "Switching smoothly to Robust Headed Browser Mode...",
                        "#38bdf8"
                    )
                    vouchers_for_browser = list(pending_vouchers)

            else:
                vouchers_for_browser = list(pending_vouchers)

            # ── Browser Fallback / Headed Search Loop ─────────────────
            if vouchers_for_browser and not self._stop_event.is_set():
                self._push_log(f"\n🌐 Processing {len(vouchers_for_browser)} vouchers via Headed Browser on Approved Bills page...", "#38bdf8")

                for idx, v_item in enumerate(vouchers_for_browser):
                    if self._stop_event.is_set():
                        break

                    v_no = v_item["voucher_no"]
                    raw_tr = str(v_item.get("treasury") or "").strip()
                    row_ddo = str(v_item.get("ddo") or "").strip()
                    cfg_tr = str(config.get("treasury") or "").strip()

                    tr = resolve_treasury_code(raw_tr, ddo=row_ddo)
                    if not tr or tr == "ACD" or tr not in TREASURY_MAP.values():
                        if len(row_ddo) >= 3 and row_ddo[:3].isdigit() and (row_ddo[:3] in TREASURY_MAP.values() or any(row_ddo[:3] in v for v in TREASURY_IDS.values())):
                            tr = row_ddo[:3]
                        elif cfg_tr:
                            tr = resolve_treasury_code(cfg_tr) or cfg_tr
                        elif raw_tr == "ACD":
                            tr = "050"

                    mh = v_item["mh"]
                    yr = v_item["year"]
                    mo = int(v_item["month"])
                    expected_amt = float(v_item.get("amount") or 0.0)

                    target_fp = v_item["target_filepath"]
                    marker_fp = v_item["marker_file"]

                    # 1. Fast disk check: if already downloaded by an earlier row with same voucher number, skip!
                    if os.path.exists(target_fp) and os.path.getsize(target_fp) >= 300:
                        self.stats["current"] = min(self.stats["total"], self.stats["current"] + 1)
                        self.stats["skipped"] += 1
                        self._push_log(f"⏭️ Vou #{v_no}: Paybill Excel already exists on disk. Skipping redundant search.", "#94a3b8")
                        self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": "Skipped"})
                        self._push_stats(current_voucher=f"Vou #{v_no}")
                        continue

                    from_date = f"01/{mo:02d}/{yr}"
                    dim = calendar.monthrange(int(yr), int(mo))[1]
                    to_date = f"{dim:02d}/{mo:02d}/{yr}"

                    self._push_log(f"🔍 Browser search Vou #{v_no} (Try={tr}, MH={mh}, {mo}/{yr}, Amt=₹{expected_amt:,.2f})...", "#cbd5e1")
                    self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": "Downloading"})

                    success = False
                    is_non_paybill = False
                    try:
                        # Close any stale extra popup pages before starting a new search
                        for p in list(context.pages):
                            if p != active_page and not p.is_closed():
                                try: p.close(run_before_unload=False)
                                except Exception: pass

                        # Always navigate fresh to Approved Bills portal for a pristine Struts form & DOM
                        # (Matches proven IFMIS 365 Suite 3.8 voucher_scraper.py behavior)
                        try:
                            active_page.goto(
                                "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise",
                                timeout=45000,
                                wait_until="domcontentloaded"
                            )
                        except Exception as nav_e:
                            self._push_log(f"Notice navigating to approved bills: {nav_e}", "#94a3b8")

                        wait_for_page_ready(active_page, log_cb=self._push_log, timeout=30000)

                        search_voucher(
                            active_page, tr, from_date, to_date,
                            v_no, mh, log_cb=self._push_log, stop_event=self._stop_event,
                            ddo=row_ddo, fallback_treasury=cfg_tr
                        )

                        # Wait for search results
                        bill_link = None
                        record_found = False
                        no_records = False
                        start_wait = time.time()

                        while time.time() - start_wait < 15:
                            if self._stop_event.is_set():
                                break

                            # Check for "No records found" dialog or text
                            js_msg = None
                            try:
                                js_msg = active_page.evaluate("() => window._last_dialog_msg")
                            except Exception:
                                pass
                            if js_msg and ("no" in str(js_msg).lower() or "not found" in str(js_msg).lower()):
                                no_records = True
                                break

                            try:
                                body_text = active_page.inner_text("body").lower()
                                if "no records found to display" in body_text or "no record found" in body_text or "no records found" in body_text:
                                    if active_page.locator("a[onclick*='showBillDtlByCtrlNo']").count() == 0:
                                        no_records = True
                                        break
                            except Exception:
                                pass

                            # Check for links in results
                            # Priority 1: Check for explicit Pay Bill links in results table
                            pb_links = active_page.locator("a[onclick*='retrievePayrollBillEmpDetails'], a[onclick*='payrollBillId'], a:has-text('Pay Bill/')")
                            if pb_links.count() > 0 and pb_links.first.is_visible():
                                bill_link = pb_links.first
                                record_found = True
                                break

                            # Priority 2: Check standard showBillDtlByCtrlNo links
                            ctrl_links = active_page.locator("a[onclick*='showBillDtlByCtrlNo']")
                            if ctrl_links.count() > 0 and ctrl_links.first.is_visible():
                                best_link = None
                                try:
                                    table_rows = active_page.locator("#lstBillRegTxnVO tbody tr, #tblSrchRslt tr").all()
                                    for r in table_rows:
                                        r_text = r.inner_text().lower()
                                        r_link = r.locator("a[onclick*='showBillDtlByCtrlNo'], a[onclick*='retrievePayrollBillEmpDetails']")
                                        if r_link.count() > 0:
                                            if "pay bill" in r_text or "payroll" in r_text:
                                                best_link = r_link.first
                                                break
                                            if expected_amt > 0 and str(int(expected_amt)) in r_text.replace(",", ""):
                                                best_link = r_link.first
                                                break
                                except Exception:
                                    pass

                                bill_link = best_link or ctrl_links.first
                                record_found = True
                                break

                            # Priority 3: General table links
                            gen_links = active_page.locator("#lstBillRegTxnVO a, #tblSrchRslt a")
                            if gen_links.count() > 0 and gen_links.first.is_visible():
                                bill_link = gen_links.first
                                record_found = True
                                break

                            time.sleep(0.5)

                        if record_found and bill_link:
                            self._push_log(f"📄 Record found for Vou #{v_no}! Opening voucher/report...", "#38bdf8")

                            # Helper to export Paybill Excel from a report page (either bp or ep)
                            def export_from_report_page(r_page) -> bool:
                                try:
                                    # Navigate to Bill Detail tab if present
                                    bill_det_tab = get_locator_in_frames(r_page, "a:has-text('Bill Detail')")
                                    if bill_det_tab.count() == 0:
                                        bill_det_tab = get_locator_in_frames(r_page, "a[rel='tabContent1']")
                                    if bill_det_tab.count() == 0:
                                        tabs = get_locator_in_frames(r_page, "#tabmenu li a")
                                        if tabs.count() >= 2:
                                            bill_det_tab = tabs.nth(1)
                                    if bill_det_tab.count() > 0 and bill_det_tab.first.is_visible():
                                        try:
                                            bill_det_tab.first.click(timeout=10000)
                                            try: r_page.wait_for_load_state("networkidle", timeout=4000)
                                            except Exception: pass
                                        except Exception:
                                            pass

                                    # Locate Excel export link across frames
                                    excel_btn = None
                                    excel_selectors = [
                                        "a[href*='ExportFormat=4']",
                                        "a[onclick*='takeAction'][href*='ExportReport']",
                                        "a:has-text('Excel')",
                                        "a[href*='excel' i]",
                                        "a[href*='ExportReport']",
                                        "input[value*='Excel' i]"
                                    ]
                                    for sel in excel_selectors:
                                        loc = get_locator_in_frames(r_page, sel)
                                        if loc.count() > 0 and loc.first.is_visible():
                                            excel_btn = loc.first
                                            break

                                    if excel_btn is None:
                                        for frame in r_page.frames:
                                            for sel in excel_selectors:
                                                try:
                                                    floc = frame.locator(sel)
                                                    if floc.count() > 0 and floc.first.is_visible():
                                                        excel_btn = floc.first
                                                        break
                                                except Exception: pass
                                            if excel_btn: break

                                    if excel_btn:
                                        self._push_log(f"📥 Exporting Paybill Excel for Vou #{v_no}...", "#38bdf8")
                                        with r_page.expect_download(timeout=45000) as d_info:
                                            excel_btn.click()
                                        dl = d_info.value
                                        os.makedirs(os.path.dirname(target_fp), exist_ok=True)
                                        dl.save_as(target_fp)

                                        if os.path.exists(target_fp) and os.path.getsize(target_fp) > 100:
                                            with open(marker_fp, "w", encoding="utf-8") as mf:
                                                mf.write("DONE_BROWSER\n")
                                            # Flatten spreadsheet if helper is available
                                            try:
                                                from services.common import load_voud_scraper
                                                clean_and_save_flat_paybill = load_voud_scraper().clean_and_save_flat_paybill
                                                cleaned_fp = target_fp.replace(".xls", "_Cleaned.xlsx")
                                                clean_and_save_flat_paybill(target_fp, cleaned_fp, yr, mo, v_no, tr, mh, self._push_log)
                                            except Exception:
                                                pass
                                            return True
                                        else:
                                            self._push_log(f"⚠️ Downloaded file for Vou #{v_no} was empty.", "#f87171")
                                    else:
                                        self._push_log(f"⚠️ Excel export link not found in report window for Vou #{v_no}.", "#f87171")
                                except Exception as ex_dl:
                                    self._push_log(f"⚠️ Error downloading report: {ex_dl}", "#f87171")
                                return False

                            with context.expect_page(timeout=45000) as p_info:
                                bill_link.click(force=True)
                            bp = p_info.value
                            bp.wait_for_load_state("load", timeout=35000)
                            try: bp.wait_for_load_state("networkidle", timeout=6000)
                            except Exception: pass

                            try:
                                # Determine if bp is ALREADY the Employee Wise Report popup (clicked from Col 1)
                                is_report_win = False
                                bp_url = (bp.url or "").lower()
                                if "reportcode=161006" in bp_url or "retrievepayrollbillempdetails" in bp_url or "action=generatereport" in bp_url or "hrms.htm" in bp_url:
                                    is_report_win = True
                                else:
                                    try:
                                        if get_locator_in_frames(bp, "a[href*='ExportFormat=4'], a:has-text('Bill Detail'), a:has-text('Employee Wise Bill')").count() > 0:
                                            is_report_win = True
                                    except Exception:
                                        pass

                                if is_report_win:
                                    self._push_log(f"📄 Opened Employee Wise Report directly for Vou #{v_no}.", "#38bdf8")
                                    success = export_from_report_page(bp)
                                else:
                                    # bp is Voucher Details (1st popup): Wait up to 10s for Paybill / NPS tab
                                    tab2_btn = None
                                    for _ in range(20):
                                        if self._stop_event.is_set():
                                            break
                                        t2 = get_locator_in_frames(bp, "#tab2")
                                        if t2.count() == 0:
                                            t2 = bp.locator("a:has-text('Paybill'), a:has-text('NPS'), a:has-text('Pay Bill'), #tab2")
                                        if t2.count() > 0 and t2.first.is_visible():
                                            tab2_btn = t2.first
                                            break
                                        time.sleep(0.5)

                                    if tab2_btn:
                                        tab2_btn.click(timeout=15000)
                                        try: bp.wait_for_load_state("networkidle", timeout=5000)
                                        except Exception: pass

                                        # Locate 'Employee Wise Bill Details Report' inside 2nd tab
                                        emp_report_btn = None
                                        for _ in range(15):
                                            t_emp = get_locator_in_frames(bp, "text='Employee Wise Bill Details Report'")
                                            if t_emp.count() == 0:
                                                t_emp = get_locator_in_frames(bp, "a[onclick*='retrievePayrollBillEmpDetails']")
                                            if t_emp.count() > 0 and t_emp.first.is_visible():
                                                emp_report_btn = t_emp.first
                                                break
                                            time.sleep(0.5)

                                        if emp_report_btn:
                                            self._push_log(f"⏳ Opening Employee Wise Bill Details Report for Vou #{v_no}...", "#38bdf8")
                                            with context.expect_page(timeout=45000) as ep_info:
                                                emp_report_btn.click()
                                            ep = ep_info.value
                                            ep.wait_for_load_state("load", timeout=45000)
                                            try: ep.wait_for_load_state("networkidle", timeout=8000)
                                            except Exception: pass

                                            try:
                                                success = export_from_report_page(ep)
                                            finally:
                                                try: ep.close()
                                                except Exception: pass
                                        else:
                                            is_non_paybill = True
                                            self._push_log(f"ℹ️ Vou #{v_no}: 'Employee Wise Bill Details Report' not present in Paybill tab (Non-Paybill Voucher).", "#94a3b8")
                                    else:
                                        # Check if the opened popup is actually the report after delay
                                        if get_locator_in_frames(bp, "a[href*='ExportFormat=4'], a:has-text('Bill Detail')").count() > 0:
                                            success = export_from_report_page(bp)
                                        else:
                                            is_non_paybill = True
                                            self._push_log(f"ℹ️ Vou #{v_no}: Paybill tab not present in voucher details (Non-Paybill Voucher).", "#94a3b8")
                            finally:
                                try: bp.close()
                                except Exception: pass
                        elif no_records:
                            self._push_log(f"ℹ️ Vou #{v_no}: No record found on portal.", "#94a3b8")
                        else:
                            self._push_log(f"⚠️ Vou #{v_no}: Search timed out or results table did not appear.", "#f87171")

                    except Exception as direct_err:
                        self._push_log(f"⚠️ Search failed for Vou #{v_no}: {direct_err}", "#f87171")

                    self.stats["current"] = min(self.stats["total"], self.stats["current"] + 1)

                    if success:
                        self.stats["success"] += 1
                        self._push_log(f"✅ Saved Paybill XLS: {os.path.basename(target_fp)}", "#34d399")
                        item_stat = "Success"
                    elif is_non_paybill:
                        self.stats["skipped"] += 1
                        self._push_log(f"⏭️ Vou #{v_no}: Non-Paybill Voucher (Skipped).", "#94a3b8")
                        item_stat = "Skipped"
                    else:
                        self.stats["failed"] += 1
                        self.failed_tasks.append(v_item)
                        item_stat = "Failed"

                    self.api._push_call("onPayrollDownloaderItemUpdated", {"index": v_item["index"], "voucher_no": v_no, "status": item_stat})
                    self._push_stats(current_voucher=f"Vou #{v_no}")

            # Batch complete
            self._push_log("\n🏁 Excel-based Payroll Download batch completed!", "#34d399")
            self.api._push_call("onPayrollDownloaderFinished", {
                "title": "Batch Finished",
                "message": f"Processed {self.stats['current']}/{self.stats['total']} (Success: {self.stats['success']}, Failed: {self.stats['failed']}, Skipped: {self.stats['skipped']})."
            })
