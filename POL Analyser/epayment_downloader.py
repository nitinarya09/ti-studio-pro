from services.epay_service import extract_voucher_token
# -*- coding: utf-8 -*-
import os
import sys
import time
import shutil
import sqlite3
import winreg
import ssl
import re
import socket
import random
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import urllib3
import pandas as pd
from datetime import datetime
from PySide6.QtWidgets import QMessageBox
from PySide6.QtCore import QTimer, QThread
from playwright.sync_api import sync_playwright

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class CustomTLSAdapter(requests.adapters.HTTPAdapter):
    def __init__(self, pool_connections=30, pool_maxsize=30, max_retries=3, *args, **kwargs):
        super().__init__(pool_connections=pool_connections, pool_maxsize=pool_maxsize, max_retries=max_retries, *args, **kwargs)

    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
            ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def create_pinned_getaddrinfo(working_ips, orig_getaddrinfo, treasury_host="mptreasury.gov.in"):
    """Return DNS override helpers that pin host resolution to one reachable IP per attempt.

    Pinning keeps multi-step cookie/session state (GET -> POST -> ExportReport) on a single
    backend server while supporting synchronized failover on connection errors.
    """
    ip_list = list(working_ips or [])
    state = {"idx": 0, "lock": threading.Lock()}
    host_target = str(treasury_host or "").strip().lower()

    def _get_active_ip():
        if not ip_list:
            return None
        with state["lock"]:
            return ip_list[state["idx"]]

    def _rotate_active_ip(failed_ip=None):
        if len(ip_list) <= 1:
            return _get_active_ip()
        with state["lock"]:
            current_ip = ip_list[state["idx"]]
            if failed_ip is None or current_ip == failed_ip:
                state["idx"] = (state["idx"] + 1) % len(ip_list)
            return ip_list[state["idx"]]

    def _pinned_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if host and str(host).strip().lower() == host_target and ip_list:
            active_ip = _get_active_ip()
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (active_ip, port))]
        return orig_getaddrinfo(host, port, family, type, proto, flags)

    return _pinned_getaddrinfo, _rotate_active_ip, _get_active_ip


# ─────────────────────────────────────────────────────────────────────────────
# FIREFOX PATH RESOLVER  (from open_website.py approach)
# Detects whether system Firefox is installed via Windows Registry.
# Used to decide browser priority — if Firefox is installed on this PC,
# Playwright's Firefox engine is tried first.
# ─────────────────────────────────────────────────────────────────────────────
def get_firefox_path():
    """Return path to system Firefox if installed, else None."""
    # 1. Registry – Local Machine
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe")
        path, _ = winreg.QueryValueEx(key, "")
        winreg.CloseKey(key)
        if os.path.exists(path):
            return path
    except Exception:
        pass

    # 2. Registry – Current User
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe")
        path, _ = winreg.QueryValueEx(key, "")
        winreg.CloseKey(key)
        if os.path.exists(path):
            return path
    except Exception:
        pass

    # 3. Standard installation paths
    for path in [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        os.path.expandvars(r"%LocalAppData%\Mozilla Firefox\firefox.exe"),
    ]:
        if os.path.exists(path):
            return path

    return None


# ─────────────────────────────────────────────────────────────────────────────
# UI MESSAGE HELPERS
# ─────────────────────────────────────────────────────────────────────────────
def safe_info_box(parent, title, text):
    if hasattr(parent, "is_mock"):
        parent.show_info(title, text)
    else:
        QTimer.singleShot(0, parent, lambda: QMessageBox.information(parent, title, text))

def safe_error_box(parent, title, text):
    if hasattr(parent, "is_mock"):
        parent.show_error(title, text)
    else:
        QTimer.singleShot(0, parent, lambda: QMessageBox.critical(parent, title, text))


# ─────────────────────────────────────────────────────────────────────────────
# AMOUNT CLEANER  (defined once, reused throughout)
# ─────────────────────────────────────────────────────────────────────────────
def _clean_amount(val):
    try:
        c = str(val).replace("₹", "").replace(",", "").strip()
        if c.endswith(".0"):
            c = c[:-2]
        return c
    except Exception:
        return str(val).strip()


def _parse_numeric_amount(val):
    """Parse float amount safely from formatted currency or numeric cells."""
    try:
        if val is None:
            return None
        s = str(val).replace("₹", "").replace(",", "").strip()
        if not s or s.lower() in ("nan", "none", "null", "nat"):
            return None
        return float(s)
    except Exception:
        return None


def _norm_party_tokens(name_str):
    """Normalize beneficiary/party name into clean alphanumeric tokens for matching."""
    if not name_str:
        return "", []
    cleaned = re.sub(r"[^a-z0-9\s]", " ", str(name_str).lower()).strip()
    compact = re.sub(r"\s+", " ", cleaned)
    stop_words = {"mr", "mrs", "ms", "shri", "smt", "sri", "sh", "ku", "dr", "ltd", "limited", "pvt", "private", "m", "s"}
    tokens = [t for t in compact.split() if len(t) >= 3 and t not in stop_words]
    if not tokens:
        tokens = [t for t in compact.split() if len(t) >= 2]
    return compact, tokens


def _party_matches(expected_party, candidate_party):
    """Flexible yet strict party comparison accounting for IFMIS vs bank abbreviations."""
    exp_compact, exp_tokens = _norm_party_tokens(expected_party)
    cand_compact, cand_tokens = _norm_party_tokens(candidate_party)
    if not exp_compact:
        return True
    if not cand_compact:
        return False
    if exp_compact in cand_compact or cand_compact in exp_compact:
        return True
    if exp_tokens and cand_tokens:
        overlap = set(exp_tokens).intersection(cand_tokens)
        if overlap:
            return True
    return False


def _extract_epay_xls_rows(raw_content: bytes):
    """Extract cell rows (and xlrd datemode if BIFF8) from downloaded BIFF8 .xls or HTML-as-XLS bytes."""
    if not raw_content:
        return [], 0
    if raw_content.startswith(b"\xd0\xcf\x11\xe0"):
        import xlrd
        wb = xlrd.open_workbook(file_contents=raw_content)
        sh = wb.sheet_by_index(0)
        rows = [sh.row_values(r) for r in range(sh.nrows)]
        return rows, getattr(wb, "datemode", 0)
    low_head = raw_content[:2048].lower()
    if b"<html" in low_head or b"<table" in low_head or b"<!doc" in low_head or b"<tr" in low_head:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(raw_content.decode("utf-8", errors="ignore"), "html.parser")
        rows = []
        for tr in soup.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if cells:
                rows.append(cells)
        return rows, 0
    return [], 0


def _resolve_select_filter_value(html_text: str, field_name: str, target_val: str) -> str:
    """Inspect IFMIS GET page select options for Year/Month and pick matching option value."""
    if not html_text or not target_val:
        return str(target_val or "").strip()
    try:
        sel_match = re.search(
            rf'<select[^>]*name=["\']?{re.escape(field_name)}["\']?[^>]*>(.*?)</select>',
            html_text,
            re.I | re.S,
        )
        if not sel_match:
            return str(target_val).strip()
        target_int = int(str(target_val).strip())
        for opt_val, opt_label in re.findall(
            r'<option[^>]*value=["\']?([^"\'>\s]*)["\']?[^>]*>([^<]*)',
            sel_match.group(1),
            re.I,
        ):
            v_clean = str(opt_val).strip()
            l_clean = str(opt_label).strip()
            if not v_clean:
                continue
            try:
                if int(v_clean) == target_int:
                    return v_clean
            except ValueError:
                pass
            try:
                if int(l_clean) == target_int:
                    return v_clean
            except ValueError:
                pass
    except Exception:
        pass
    return str(target_val).strip()


def verify_epay_xls_content(
    raw_content: bytes,
    expected_year: str,
    expected_month: str,
    expected_acc: str,
    expected_amount: str = "",
    expected_party: str = "",
):
    """
    Validate downloaded epay .xls against requested (Year, Month, Account, Amount, Party).
    Prevents server-side session interleaving / wrong-month reports from passing validation.
    """
    if not raw_content or len(raw_content) < 200:
        return False, "Downloaded XLS content is empty or truncated (<200 bytes)"

    clean_exp_acc = re.sub(r"[\s\-]+", "", str(expected_acc or "").strip()).rstrip(".")
    if clean_exp_acc.endswith(".0"):
        clean_exp_acc = clean_exp_acc[:-2]

    rows, datemode = ([], 0)
    try:
        rows, datemode = _extract_epay_xls_rows(raw_content)
    except Exception as parse_err:
        return False, f"Downloaded file could not be parsed as Excel/HTML: {parse_err}"

    if not rows:
        # Fallback byte-level account verification only when non-tabular content (should rarely happen)
        acc_bytes_ok = bool(
            clean_exp_acc and (
                clean_exp_acc.encode("utf-8") in raw_content
                or clean_exp_acc.encode("utf-16-le") in raw_content
            )
        )
        if not acc_bytes_ok:
            return False, f"Unparseable XLS and account {expected_acc} missing from content"
        return True, "OK"

    # 1. Inspect metadata banner rows (rows 0..4): "Year(YYYY):: 2026 , Month(MM):: 06 , Account No:: ..."
    banner_text = " | ".join(
        " ".join(str(c) for c in row if str(c).strip())
        for row in rows[:5]
    )
    m_yr = re.search(r"Year\s*\(\s*YYYY\s*\)\s*::\s*(\d{4})", banner_text, re.I)
    m_mo = re.search(r"Month\s*\(\s*MM\s*\)\s*::\s*(\d{1,2})", banner_text, re.I)
    m_acc = re.search(r"Account\s*No\s*::\s*([A-Za-z0-9\-\s]+)", banner_text, re.I)

    try:
        exp_yr_int = int(str(expected_year).strip())
        exp_mo_int = int(str(expected_month).strip())
    except Exception:
        exp_yr_int, exp_mo_int = None, None

    if m_yr and exp_yr_int is not None:
        got_yr = int(m_yr.group(1))
        if got_yr != exp_yr_int:
            return False, f"Wrong Year in XLS banner: expected {exp_yr_int}, got {got_yr}"

    if m_mo and exp_mo_int is not None:
        got_mo = int(m_mo.group(1))
        if got_mo != exp_mo_int:
            return False, f"Wrong Month in XLS banner: expected {exp_mo_int:02d}, got {got_mo:02d}"

    acc_verified = False
    if m_acc:
        got_acc = re.sub(r"[\s\-]+", "", m_acc.group(1)).strip()
        if got_acc == clean_exp_acc or (got_acc.lstrip("0") and got_acc.lstrip("0") == clean_exp_acc.lstrip("0")):
            acc_verified = True
        else:
            return False, f"Account mismatch in XLS banner: expected {clean_exp_acc}, got {got_acc}"

    if not acc_verified:
        all_text_flat = re.sub(r"[\s\-]+", "", " ".join(str(c) for r in rows for c in r))
        acc_verified = (
            clean_exp_acc in all_text_flat
            or clean_exp_acc.encode("utf-8") in raw_content
            or clean_exp_acc.encode("utf-16-le") in raw_content
        )
        if not acc_verified:
            return False, f"Downloaded XLS does not contain account {expected_acc}"

    # 2. Inspect header & data rows for Voucher Date / Amount / Party Name
    header_idx = None
    col_map = {}
    for idx, row in enumerate(rows[:10]):
        norm_cells = [re.sub(r"[^a-z0-9]", "", str(c).lower()) for c in row]
        if any("amount" in nc or "partyname" in nc or "utrno" in nc for nc in norm_cells):
            header_idx = idx
            for c_i, nc in enumerate(norm_cells):
                if "amount" in nc and "amt" not in col_map:
                    col_map["amt"] = c_i
                elif ("party" in nc or "beneficiary" in nc) and "party" not in col_map:
                    col_map["party"] = c_i
                elif ("voucherdate" in nc or nc == "date") and "date" not in col_map:
                    col_map["date"] = c_i
            break

    data_rows = rows[header_idx + 1:] if header_idx is not None else []
    data_rows = [r for r in data_rows if any(str(c).strip() for c in r)]
    if header_idx is not None and not data_rows:
        return False, "Downloaded XLS contains header but zero transaction rows"

    # Fallback date-month verification when Year/Month banner was absent
    if (not m_yr or not m_mo) and exp_yr_int and exp_mo_int and "date" in col_map and data_rows:
        date_idx = col_map["date"]
        parsed_ym = []
        for r in data_rows:
            if date_idx >= len(r):
                continue
            dv = r[date_idx]
            if isinstance(dv, (int, float)) and dv > 20000:
                try:
                    import xlrd
                    dt = xlrd.xldate_as_datetime(float(dv), datemode)
                    parsed_ym.append((dt.year, dt.month))
                except Exception:
                    pass
            else:
                ds = str(dv or "").strip().split()[0]
                m_d1 = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$", ds)
                m_d2 = re.match(r"^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})$", ds)
                if m_d1:
                    parsed_ym.append((int(m_d1.group(3)), int(m_d1.group(2))))
                elif m_d2:
                    parsed_ym.append((int(m_d2.group(1)), int(m_d2.group(2))))
        if parsed_ym and (exp_yr_int, exp_mo_int) not in parsed_ym:
            return False, f"No transaction date in XLS falls in {exp_mo_int:02d}/{exp_yr_int} (found {parsed_ym[:3]})"

    # Verify matching (Amount, Party) row exists when expected_amount is provided
    exp_amt_val = _parse_numeric_amount(expected_amount)
    if exp_amt_val is not None and exp_amt_val > 0 and "amt" in col_map and data_rows:
        amt_idx = col_map["amt"]
        party_idx = col_map.get("party")
        amt_matched_rows = []
        for r in data_rows:
            if amt_idx < len(r):
                r_amt = _parse_numeric_amount(r[amt_idx])
                if r_amt is not None and abs(r_amt - exp_amt_val) <= 0.05:
                    amt_matched_rows.append(r)
        if not amt_matched_rows:
            return False, f"No transaction row matched expected amount {expected_amount} in {exp_mo_int:02d}/{exp_yr_int}"
        if expected_party and str(expected_party).strip() and party_idx is not None:
            party_ok = any(
                party_idx < len(r) and _party_matches(expected_party, r[party_idx])
                for r in amt_matched_rows
            )
            if not party_ok:
                found_parties = [str(r[party_idx]).strip() for r in amt_matched_rows if party_idx < len(r)]
                return False, f"Amount {expected_amount} matched but Party '{expected_party}' did not match {found_parties[:2]}"

    return True, "OK"


# ─────────────────────────────────────────────────────────────────────────────
# MAIN AUTOMATION FUNCTION
# Opens the browser ONCE, then for each record:
#   navigate to form → fill → generate → download → go back to form → repeat
# ─────────────────────────────────────────────────────────────────────────────
def run_epay_automation(parent_panel, df, flag_name, retry_failed_only=False, max_workers=5):
    import ctypes
    try:
        # ES_CONTINUOUS (0x80000000) | ES_SYSTEM_REQUIRED (0x00000001)
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    except Exception:
        pass

    def log(msg):
        import builtins
        log_func = getattr(builtins, "log", print)
        try:
            log_func(msg)
        except Exception:
            print(msg)
        curr_thread = QThread.currentThread()
        if curr_thread and hasattr(curr_thread, "log_message"):
            curr_thread.log_message.emit(str(msg))
        else:
            if hasattr(parent_panel, "append_log"):
                QTimer.singleShot(0, parent_panel, lambda: parent_panel.append_log(str(msg)))

    def update_status(msg, color="#e8c84a"):
        if hasattr(parent_panel, "is_mock"):
            parent_panel.log(msg, color)
            return
        curr_thread = QThread.currentThread()
        if curr_thread and hasattr(curr_thread, "progress"):
            curr_thread.progress.emit(msg, color)
        else:
            if hasattr(parent_panel, "_status_label") and parent_panel._status_label:
                QTimer.singleShot(0, parent_panel, lambda: parent_panel._status_label.setText(msg))
                QTimer.singleShot(0, parent_panel, lambda: parent_panel._status_label.setStyleSheet(f"color: {color};"))
            elif hasattr(parent_panel, "_status") and parent_panel._status:
                QTimer.singleShot(0, parent_panel, lambda: parent_panel._status.setText(msg))
                QTimer.singleShot(0, parent_panel, lambda: parent_panel._status.setStyleSheet(f"color: {color};"))

    # Disable export buttons during download
    if hasattr(parent_panel, "_set_export_buttons_state"):
        QTimer.singleShot(0, parent_panel, lambda: parent_panel._set_export_buttons_state(False))

    update_status("⏳ E-Payment Status: Resolving columns...")

    # ── Column resolution ──────────────────────────────────────────────────────
    columns  = list(df.columns)
    norm_map = {c.lower().replace(" ","").replace("_","").replace(".","").replace("-",""): c for c in columns}

    date_col = next((norm_map[k] for k in ["dateofpayment","paymentdate","date","paydate"] if k in norm_map), None)
    ifsc_col = next((norm_map[k] for k in ["ifsccode","ifsc"] if k in norm_map), None)
    acc_col  = next((norm_map[k] for k in ["accountnumber","accountno","accno","accnumber"] if k in norm_map), None)
    amt_col  = next((norm_map[k] for k in ["amountpaid","amount","amtpaid"] if k in norm_map), None)
    party_col = next((norm_map[k] for k in ["partyname","beneficiaryname","payee","name"] if k in norm_map), None)

    if not date_col:  date_col  = next((c for c in columns if "date"    in c.lower()), None)
    if not ifsc_col:  ifsc_col  = next((c for c in columns if "ifsc"    in c.lower()), None)
    if not acc_col:   acc_col   = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
    if not amt_col:   amt_col   = next((c for c in columns if "amount"  in c.lower() or "amt" in c.lower()), None)
    if not party_col: party_col = next((c for c in columns if "party"   in c.lower() or "beneficiary" in c.lower()), None)

    missing = (["Date of Payment"] if not date_col else []) + \
              (["IFSC Code"]       if not ifsc_col else []) + \
              (["Account Number"]  if not acc_col  else []) + \
              (["Amount Paid"]     if not amt_col  else [])

    if missing:
        update_status(f"❌ Error: Missing columns: {', '.join(missing)}", "#e05c5c")
        if hasattr(parent_panel, "_set_export_buttons_state"):
            QTimer.singleShot(0, parent_panel, lambda: parent_panel._set_export_buttons_state(True))
        safe_error_box(parent_panel, "Column Error",
                       f"Could not find required columns:\n{', '.join(missing)}")
        return

    # ── Date parsing helper strictly assuming DD/MM/YYYY format ─────────────────
    def parse_date(val):
        if pd.isna(val) or val is None:
            return None, None
        val_str = str(val).strip()
        if not val_str or val_str.lower() in ("nan", "nat", "none"):
            return None, None
        # Strip time component if present (e.g. "11/02/2026 00:00:00" or "11/02/2026T00:00:00")
        val_str = val_str.split()[0].split("T")[0].strip()
        val_str = val_str.replace("-", "/").replace(".", "/")
        parts = [p.strip() for p in val_str.split("/") if p.strip()]
        if len(parts) == 3:
            p0, p1, p2 = parts[0], parts[1], parts[2]
            # Standard DD/MM/YYYY (e.g. 11/02/2026)
            if len(p2) == 4:
                try:
                    month_num = int(p1)
                    if 1 <= month_num <= 12:
                        return str(p2), f"{month_num:02d}"
                except ValueError:
                    pass
            # ISO YYYY/MM/DD (e.g. 2026/02/11)
            elif len(p0) == 4:
                try:
                    month_num = int(p1)
                    if 1 <= month_num <= 12:
                        return str(p0), f"{month_num:02d}"
                except ValueError:
                    pass
            # 2-digit year DD/MM/YY (e.g. 11/02/26)
            elif len(p2) == 2:
                year_str = f"20{p2}"
                try:
                    month_num = int(p1)
                    if 1 <= month_num <= 12:
                        return str(year_str), f"{month_num:02d}"
                except ValueError:
                    pass
        elif len(parts) == 2:
            # MM/YYYY (e.g. 02/2026)
            if len(parts[1]) == 4:
                try:
                    month_num = int(parts[0])
                    if 1 <= month_num <= 12:
                        return parts[1], f"{month_num:02d}"
                except ValueError:
                    pass
        if isinstance(val, (pd.Timestamp, datetime)):
            return str(val.year), f"{val.month:02d}"
        return None, None

    # ── Resolve username, treasury, output paths via shared common helpers ─────
    from services.common import load_runtime_settings, resolve_user_treasury_dir, _sanitize_folder_token
    try:
        from desktop_helper import get_all_desktop_dirs
    except Exception:
        def get_all_desktop_dirs():
            return []

    g = load_runtime_settings()
    username = g.get("username", "user") or "user"
    treasury_name = g.get("current_treasury", "Bhopal") or "Bhopal"
    clean_username = _sanitize_folder_token(username, default="user", allow_hyphen=False)
    treasury_dir = resolve_user_treasury_dir(g, username=username, treasury_name=treasury_name, create=True)
    summary_path = os.path.join(treasury_dir, "epay_success_summary.txt")
    failed_summary_path = os.path.join(treasury_dir, "epay_failed_summary.txt")

    # ── Resolve Sr. No. and Voucher columns ───────────────────────────────────
    sr_col  = next((norm_map[k] for k in ["srno","sr_no","sno","s_no","serial","serialno","serialnumber"] if k in norm_map), None)
    if not sr_col:  sr_col  = next((c for c in columns if "sr" in c.lower() or "serial" in c.lower()), None)
    vch_col = next((norm_map[k] for k in ["voucherno","vouchernumber","vchno","vchnumber"] if k in norm_map), None)
    if not vch_col: vch_col = next((c for c in columns if "voucher" in c.lower() or "vch" in c.lower()), None)

    # ── Deduplicate records by (year, month, IFSC, account, amount) ──────────
    unique_records = []
    seen_keys      = set()
    for idx, row in df.iterrows():
        raw_date = row[date_col]
        raw_ifsc = str(row[ifsc_col]).strip()
        raw_acc  = str(row[acc_col]).strip()
        raw_amt  = row[amt_col]
        clean_amt = _clean_amount(raw_amt)
        year, month = parse_date(raw_date)
        if year and month:
            dedup_key = (year, month, raw_ifsc, raw_acc, clean_amt)
            if dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                unique_records.append((idx, row, year, month, clean_amt, raw_acc, raw_ifsc))

    total_records = len(unique_records)

    # ── DNS bypass: resolve best IP for mptreasury.gov.in using Cloudflare DNS ──
    def _query_dns_server(hostname, dns_ip, port=53, timeout=1.5):
        """Direct UDP DNS query to specific nameserver (e.g. Cloudflare 127.0.2.2/3 or 1.1.1.1)."""
        import socket, struct, random
        try:
            txid = random.randint(0, 65535)
            header = struct.pack(">HHHHHH", txid, 0x0100, 1, 0, 0, 0)
            labels = b"".join(bytes([len(p)]) + p.encode() for p in hostname.split(".")) + b"\x00"
            question = labels + struct.pack(">HH", 1, 1)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(timeout)
            sock.sendto(header + question, (dns_ip, port))
            data, _ = sock.recvfrom(512)
            sock.close()
            ips = []
            offset = 12 + len(question)
            while offset < len(data) - 12:
                offset += 2
                rtype, rclass, ttl, rdlen = struct.unpack(">HHIH", data[offset:offset+10])
                offset += 10
                if rtype == 1 and rdlen == 4:
                    ips.append(".".join(str(b) for b in data[offset:offset+4]))
                offset += rdlen
            return ips
        except Exception:
            return []

    def _get_working_ips_for_host(hostname):
        """
        Finds working, connectable IPs for mptreasury.gov.in using:
        1. Cloudflare DNS specified for office environment: 127.0.2.2, 127.0.2.3
        2. Cloudflare Public DNS: 1.1.1.1, 1.0.0.1
        3. Verified fallback public IPs: 61.246.102.201, 61.0.175.204, 117.240.217.51
        4. Tests TCP connection on port 443 so only responsive IPs are used.
        """
        import socket
        # Query Cloudflare DNS (office custom local resolver first, then public Cloudflare)
        cloudflare_dns = ["127.0.2.2", "127.0.2.3", "1.1.1.1", "1.0.0.1"]
        discovered_ips = []
        for ns in cloudflare_dns:
            resolved = _query_dns_server(hostname, ns)
            for ip in resolved:
                if ip not in discovered_ips and not ip.startswith("127."):
                    discovered_ips.append(ip)

        # Verified public portal IPs as fallback
        stable_public_fallbacks = ["61.246.102.201", "61.0.175.204", "117.240.217.51"]
        candidates = []
        for ip in discovered_ips + stable_public_fallbacks:
            if ip not in candidates:
                candidates.append(ip)

        # Query local DNS as fallback
        local_ips = []
        try:
            addr_info = socket.getaddrinfo(hostname, 443, proto=socket.IPPROTO_TCP)
            local_ips = list(set(info[4][0] for info in addr_info))
        except Exception:
            pass
        for ip in local_ips:
            if ip not in candidates:
                candidates.append(ip)

        log(f"Resolving {hostname} across Cloudflare DNS (127.0.2.2/3, 1.1.1.1) and candidates: {candidates}")
        reachable_ips = []
        for ip in candidates:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(1.2)
                s.connect((ip, 443))
                s.close()
                reachable_ips.append(ip)
                log(f"✓ Reachable IP found for {hostname}: {ip}")
            except Exception:
                pass

        return reachable_ips

    TREASURY_HOST       = "mptreasury.gov.in"
    PORTAL_URL          = ("https://mptreasury.gov.in/MPCTP/portal.htm"
                           "?viewName=myEPaymentStatusReport&registered=N")
    working_ips         = _get_working_ips_for_host(TREASURY_HOST)
    _orig_getaddrinfo   = socket.getaddrinfo
    _epay_getaddrinfo, _rotate_active_ip, _get_active_ip = create_pinned_getaddrinfo(
        working_ips, _orig_getaddrinfo, TREASURY_HOST
    )
    real_ip             = _get_active_ip()
    host_resolver_rules = f"MAP {TREASURY_HOST} {real_ip}" if real_ip else None
    if not working_ips:
        log("No reachable IP found for DNS bypass. Using default system DNS resolution.")
    else:
        log(f"Active pinned DNS routing for {TREASURY_HOST}: primary={real_ip}, failover={working_ips[1:]} (All other hosts like IFMIS use default DNS)")

    # Targeted DNS Hook: Pin 'mptreasury.gov.in' to a single active Cloudflare IP with failover.
    # CRITICAL: Other hosts (e.g. IFMIS portal 'ifmisprod.mptreasury.gov.in') are NEVER intercepted!
    socket.getaddrinfo = _epay_getaddrinfo

    # ── Load success summary into set for instant O(1) skipping ────────────────
    summary_keys = set()
    candidate_summary_paths = [summary_path]
    try:
        for d in get_all_desktop_dirs():
            p = os.path.join(d, "TI Studio", clean_username, treasury_name, "epay_success_summary.txt")
            if p not in candidate_summary_paths:
                candidate_summary_paths.append(p)
    except Exception:
        pass

    for sp in candidate_summary_paths:
        if os.path.exists(sp):
            try:
                with open(sp, "r", encoding="utf-8") as sf:
                    for line in sf:
                        if line.startswith("Year"):
                            continue
                        pts = [p.strip() for p in line.split(",")]
                        if len(pts) >= 5:
                            summary_keys.add((pts[0], pts[1], pts[2], pts[3], pts[4]))
            except Exception as e:
                log(f"Error reading success summary from {sp}: {e}")

    def notify_stats(saved_cnt, skip_cnt, fail_cnt, proc_cnt, tot_cnt, current_msg=""):
        if hasattr(parent_panel, "update_stats"):
            try:
                parent_panel.update_stats(saved_cnt, skip_cnt, fail_cnt, proc_cnt, tot_cnt, current_msg)
            except Exception:
                pass

    # ── Build download queue (Instant O(1) Fast Skip) ─────────────────────────
    records_to_download = []
    skipped_count = 0
    invalid_date_count = 0

    for row_num, item in enumerate(unique_records, start=1):
        idx, row, year, month, clean_amt, raw_acc, raw_ifsc = item
        if not year or not month:
            invalid_date_count += 1
            continue
        s_key = (year, month, raw_ifsc, raw_acc, clean_amt)
        if s_key in summary_keys:
            skipped_count += 1
        else:
            records_to_download.append((row_num, item))

    skipped_count = skipped_count + invalid_date_count

    if skipped_count > 0:
        log(f"⚡ Fast-skipped {skipped_count} record(s) in <0.01s ({skipped_count - invalid_date_count} already downloaded, {invalid_date_count} invalid date).")
        notify_stats(0, skipped_count, 0, skipped_count, total_records, f"Skipped {skipped_count} existing records")

    if not records_to_download:
        notify_stats(0, skipped_count, 0, total_records, total_records, "Completed")
        update_status(f"✅ E-Payment Status: Completed! Saved: 0, Skipped: {skipped_count}, Failed: 0", "lightgreen")
        if hasattr(parent_panel, "_set_export_buttons_state"):
            QTimer.singleShot(0, parent_panel, lambda: parent_panel._set_export_buttons_state(True))
        safe_info_box(parent_panel, "Download Completed",
                      f"E-Payment Status reports download completed!\n\n"
                      f"Successfully Saved: 0\nSkipped: {skipped_count}\nFailed: 0\n\n"
                      f"Reports are saved in:\n{treasury_dir}")
        return

    # ── Detect system Firefox (determines browser priority) ───────────────────
    firefox_exe = get_firefox_path()
    if firefox_exe:
        log(f"System Firefox detected: {firefox_exe} — Firefox will be used first.")
    else:
        log("System Firefox not found — Chrome/Edge will be tried first.")

    # ── Counters ──────────────────────────────────────────────────────────────
    processed  = 0
    failed     = 0
    skipped_dl = 0

    update_status(f"⚡ E-Payment Status: Starting downloads for {len(records_to_download)} record(s)...")

    # Locks for thread-safe summary file, sqlite database writes, and per-account HTTP serialization
    write_lock = threading.RLock()
    account_locks = defaultdict(threading.Lock)
    mismatch_state = {"streak": 0, "cooldown_until": 0.0, "lock": threading.Lock()}
    processed_count_tracker = [0]
    failed_items_queue = []

    def _get_account_lock(acc_value):
        norm_acc = re.sub(r"\W+", "", str(acc_value or "")).lstrip("0") or str(acc_value or "").strip()
        with write_lock:
            return account_locks[norm_acc]

    def _record_failed_item(item_arg, disp_idx):
        nonlocal failed
        _, _, f_year, f_month, f_amt, f_acc, f_ifsc = item_arg
        failed += 1
        try:
            file_exists = os.path.exists(failed_summary_path)
            os.makedirs(os.path.dirname(failed_summary_path), exist_ok=True)
            with open(failed_summary_path, "a", encoding="utf-8") as ff:
                if not file_exists:
                    ff.write("Year, Month, IFSC Code, Account Number, Amount Paid, Date Failed\n")
                ff.write(
                    f"{f_year}, {f_month}, {f_ifsc}, {f_acc}, {f_amt}, "
                    f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                )
        except Exception as err_f:
            log(f"Row {disp_idx}: Error writing failed summary: {err_f}")

    def check_pause_and_stop():
        paused_notified = False
        while hasattr(parent_panel, "pause_requested") and parent_panel.pause_requested:
            if hasattr(parent_panel, "stop_requested") and parent_panel.stop_requested:
                break
            if not paused_notified:
                update_status("⏸ E-Payment Status: Paused by user", "#e8c84a")
                paused_notified = True
            time.sleep(0.4)
        return hasattr(parent_panel, "stop_requested") and parent_panel.stop_requested

    def _interruptible_sleep(seconds):
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            if check_pause_and_stop():
                return True
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        return check_pause_and_stop()

    def _wait_adaptive_cooldown():
        with mismatch_state["lock"]:
            wait_sec = mismatch_state["cooldown_until"] - time.monotonic()
        if wait_sec > 0:
            return _interruptible_sleep(min(wait_sec, 4.0))
        return check_pause_and_stop()

    def download_single_http_record(item_data, is_retry_pass=False):
        nonlocal processed, skipped_dl, failed
        display_idx, item = item_data
        idx, row, year, month, clean_amt, raw_acc, raw_ifsc = item
        summary_key = (year, month, raw_ifsc, raw_acc, clean_amt)

        if check_pause_and_stop():
            return

        # Stagger initial burst slightly so simultaneous threads do not flood portal sessions
        if _interruptible_sleep(random.uniform(0.15, 0.75)):
            return

        acc_lock = _get_account_lock(raw_acc)
        success_local = False
        skipped_local = False
        failed_local = False

        max_attempts = 4
        for attempt in range(1, max_attempts + 1):
            saved_paths_info = []  # Reset for each attempt to prevent stale entries
            if _wait_adaptive_cooldown():
                return

            attempted_ip = _get_active_ip()
            try:
                tag = f" [Retry {attempt}/{max_attempts}]" if (attempt > 1 or is_retry_pass) else ""
                update_status(f"⏳ E-Payment Status: [{display_idx}/{total_records}] Account: {raw_acc}{tag}")

                with acc_lock:
                    if check_pause_and_stop():
                        return
                    with requests.Session() as s:
                        s.mount("https://", CustomTLSAdapter(pool_connections=2, pool_maxsize=2, max_retries=1))
                        s.headers.update({
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                            "Cache-Control": "no-cache, no-store, must-revalidate",
                            "Pragma": "no-cache",
                        })

                        # Step 1: Initial GET to establish isolated session (connect timeout: 15s, read timeout: 45s)
                        resp_get = s.get(PORTAL_URL, timeout=(15, 45))
                        csrf_match = re.search(r'name=["\']CSRFCookieRequestId["\']\s+value=["\']([^"\']+)["\']', resp_get.text, re.I)
                        csrf_token = csrf_match.group(1) if csrf_match else ""

                        req_year = _resolve_select_filter_value(resp_get.text, "Year", str(year))
                        req_month = _resolve_select_filter_value(resp_get.text, "Month", str(month))

                        # Step 2: POST form payload (connect timeout: 15s, read timeout: 60s)
                        post_url = "https://mptreasury.gov.in/MPCTP/portal.htm?actionFlag=reportService&reportCode=13131313&action=generateReport&FromParaPage=TRUE&registered=N"
                        payload = {
                            "Year": req_year,
                            "Month": req_month,
                            "ifsc_code": raw_ifsc,
                            "accountNo": raw_acc,
                            "CSRFCookieRequestId": csrf_token,
                        }

                        resp_post = s.post(post_url, data=payload, headers={"Referer": PORTAL_URL}, timeout=(15, 60))
                        post_html = resp_post.text.lower()

                        excel_resp = None
                        if "exportformat=4" in post_html or "a href=" in post_html:
                            excel_link_match = re.search(r'href=["\']([^"\']*exportformat=4[^"\']*)["\']', resp_post.text, re.I)
                            if excel_link_match:
                                rel_url = excel_link_match.group(1)
                                if rel_url.startswith("http"):
                                    export_url = rel_url
                                elif rel_url.startswith("/"):
                                    export_url = f"https://{TREASURY_HOST}{rel_url}"
                                else:
                                    export_url = f"https://{TREASURY_HOST}/MPCTP/{rel_url}"
                            else:
                                export_url = "https://mptreasury.gov.in/MPCTP/portal.htm?actionFlag=reportService&reportCode=13131313&action=ExportReport&ExportFormat=4&registered=N"

                            excel_resp = s.get(export_url, headers={"Referer": post_url}, timeout=(15, 60))

                if excel_resp is not None:
                    if excel_resp.status_code == 200 and len(excel_resp.content) > 200:
                        # ── Content validation: verify Year, Month, Account, Amount & Party ──
                        raw_content = excel_resp.content
                        exp_party = str(row.get(party_col) or "").strip() if party_col else ""
                        is_valid_xls, fail_reason = verify_epay_xls_content(
                            raw_content,
                            expected_year=str(year),
                            expected_month=str(month),
                            expected_acc=raw_acc,
                            expected_amount=clean_amt,
                            expected_party=exp_party,
                        )
                        if not is_valid_xls:
                            with mismatch_state["lock"]:
                                mismatch_state["streak"] = min(mismatch_state["streak"] + 1, 8)
                                backoff_global = min(4.0, 0.5 * mismatch_state["streak"])
                                mismatch_state["cooldown_until"] = max(
                                    mismatch_state["cooldown_until"],
                                    time.monotonic() + backoff_global,
                                )
                            log(f"Row {display_idx}: Content validation failed ({fail_reason}). "
                                f"{'Retrying...' if attempt < max_attempts else 'Failed after all attempts.'}")
                            if attempt < max_attempts:
                                if _interruptible_sleep(min(6.0, 1.5 * attempt)):
                                    return
                                continue
                            else:
                                failed_local = True
                                break
                        with mismatch_state["lock"]:
                            mismatch_state["streak"] = 0


                        group_rows = df[
                            (df[date_col].apply(lambda d: parse_date(d)) == (summary_key[0], summary_key[1])) &
                            (df[ifsc_col].astype(str).str.strip() == str(summary_key[2]).strip()) &
                            (df[acc_col].astype(str).str.strip()  == str(summary_key[3]).strip())
                        ].copy()
                        group_rows = group_rows[
                            group_rows[amt_col].apply(_clean_amount) == str(summary_key[4])
                        ]

                        for row_idx, row_item in group_rows.iterrows():
                            # Determine sequential/consistent sr_val
                            if sr_col and row_item.get(sr_col):
                                sr_val = str(row_item[sr_col]).strip()
                            elif row_item.get("SrNo"):
                                sr_val = str(row_item["SrNo"]).strip()
                            elif row_item.get("s_no"):
                                sr_val = str(row_item["s_no"]).strip()
                            elif row_item.get("_sr_val"):
                                sr_val = str(row_item["_sr_val"]).strip()
                            elif row_item.get("_fallback_sr"):
                                sr_val = str(row_item["_fallback_sr"]).strip()
                            else:
                                sr_val = str(row_idx + 1 if isinstance(row_idx, int) else 1)
                            if sr_val.endswith(".0"):
                                sr_val = sr_val[:-2]

                            vch_val = str(row_item[vch_col]).strip() if vch_col else ""
                            clean_vch = "".join(
                                c for c in vch_val.replace("\\", "_").replace("/", "_")
                                if c.isalnum() or c in (" ", "_", "-")
                            ).strip()

                            # Check if an existing folder for this voucher already exists on disk (created by voucher downloader or previous run)
                            existing_folder = None
                            if clean_vch and os.path.exists(treasury_dir):
                                try:
                                    vch_low = clean_vch.lower()
                                    vch_unpad = clean_vch.lstrip("0") or "0"
                                    sr_prefix = f"{sr_val}_"
                                    is_structured = ("_" in clean_vch and len(clean_vch.split("_")) >= 3)
                                    for item in os.listdir(treasury_dir):
                                        item_path = os.path.join(treasury_dir, item)
                                        if os.path.isdir(item_path):
                                            item_low = item.lower()
                                            if item.startswith(sr_prefix):
                                                rem = item[len(sr_prefix):].lower()
                                                rem_vch = extract_voucher_token(rem)
                                                if rem == vch_low or rem_vch == vch_unpad or rem.endswith(f"_{vch_low}"):
                                                    existing_folder = item
                                                    break
                                            if is_structured and (item_low == vch_low or item_low.endswith(f"_{vch_low}")):
                                                existing_folder = item
                                                break
                                except Exception:
                                    pass

                            folder_suffix = existing_folder if existing_folder else f"{sr_val}_{clean_vch}"
                            out_dir = os.path.join(treasury_dir, folder_suffix)
                            out_path = os.path.join(out_dir, f"epay_{raw_acc}_{clean_amt}.xls")
                            saved_paths_info.append((row_idx, row_item, out_path))

                        target_paths = list(dict.fromkeys([x[2] for x in saved_paths_info]))
                        first_path = target_paths[0]
                        os.makedirs(os.path.dirname(first_path), exist_ok=True)

                        with open(first_path, "wb") as f_out:
                            f_out.write(excel_resp.content)

                        for other_path in target_paths[1:]:
                            os.makedirs(os.path.dirname(other_path), exist_ok=True)
                            shutil.copy2(first_path, other_path)

                        # Synchronize with any existing sibling folders for this record
                        try:
                            for _, r_item, spath in saved_paths_info:
                                s_v = str(r_item.get(sr_col) or r_item.get("SrNo") or r_item.get("s_no") or "").strip().split(".")[0]
                                if s_v:
                                    s_pref = f"{s_v}_"
                                    sp_dname = os.path.basename(os.path.dirname(spath))
                                    for itm in os.listdir(treasury_dir):
                                        if itm != sp_dname and itm.startswith(s_pref):
                                            sib_dir = os.path.join(treasury_dir, itm)
                                            if os.path.isdir(sib_dir):
                                                sib_file = os.path.join(sib_dir, os.path.basename(spath))
                                                if not os.path.exists(sib_file):
                                                    shutil.copy2(spath, sib_file)
                        except Exception:
                            pass

                        log(f"Row {display_idx}: ✅ Saved → {first_path} (+{len(target_paths)-1} copies)")
                        success_local = True
                        break  # Successful download, exit retry loop
                    else:
                        if "no record" in post_html or "no data" in post_html or "no match" in post_html:
                            log(f"Row {display_idx}: Skipped — no records found.")
                            skipped_local = True
                            break
                        else:
                            if attempt < max_attempts:
                                time.sleep(1.0 * attempt)
                                continue
                            log(f"Row {display_idx}: Failed to download Excel content.")
                            failed_local = True
                            break
                else:
                    if "no record" in post_html or "no data" in post_html or "no match" in post_html:
                        log(f"Row {display_idx}: Skipped — no records found.")
                        skipped_local = True
                        break
                    else:
                        if attempt < max_attempts:
                            if _interruptible_sleep(1.0 * attempt):
                                return
                            continue
                        log(f"Row {display_idx}: Report export link not found in HTTP response.")
                        failed_local = True
                        break

            except (requests.exceptions.Timeout, requests.exceptions.RequestException) as e_http:
                new_ip = _rotate_active_ip(attempted_ip)
                if attempt < max_attempts:
                    log(f"Row {display_idx}: read timeout on attempt {attempt}/{max_attempts} ({e_http}). Switching IP->{new_ip}, retrying in {attempt * 1.5}s...")
                    if _interruptible_sleep(1.5 * attempt):
                        return
                    continue
                else:
                    log(f"Row {display_idx}: error after {max_attempts} attempts ({e_http}).")
                    failed_local = True
                    break
            except Exception as e_gen:
                log(f"Row {display_idx}: general error ({e_gen}).")
                failed_local = True
                break

        with write_lock:
            if success_local:
                processed += 1
                for row_idx, row_item, r_out_path in saved_paths_info:
                    try:
                        file_exists = os.path.exists(summary_path)
                        os.makedirs(os.path.dirname(summary_path), exist_ok=True)
                        with open(summary_path, "a", encoding="utf-8") as sf:
                            if not file_exists:
                                sf.write("Year, Month, IFSC Code, Account Number, Amount Paid, File Path, Date Downloaded\n")
                            sf.write(f"{year}, {month}, {raw_ifsc}, {raw_acc}, {clean_amt}, "
                                     f"{r_out_path}, {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                    except Exception as err_s:
                        log(f"Row {display_idx}: Error writing success summary: {err_s}")

                    try:
                        sr_col_val = next((c for c in df.columns if "sr" in c.lower() or "serial" in c.lower()), None)
                        sr_no = str(row_item.get("SrNo") or row_item.get("s_no") or row_item.get("_sr_val") or (row_item[sr_col_val] if sr_col_val else row_idx)).strip()
                        if sr_no.endswith(".0"): sr_no = sr_no[:-2]
                        db_path = None
                        try:
                            import merge_logic
                            db_path = getattr(merge_logic, "DB_NAME", None)
                        except Exception:
                            db_path = None
                        if not db_path:
                            script_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else \
                                         os.path.dirname(os.path.abspath(__file__))
                            db_path = os.path.join(script_dir, "payments.db")
                        conn = sqlite3.connect(db_path, timeout=30.0)
                        cur = conn.cursor()
                        cur.execute("""CREATE TABLE IF NOT EXISTS epay_downloads_metadata
                                       (SrNo TEXT PRIMARY KEY, FilePath TEXT)""")
                        cur.execute("INSERT OR REPLACE INTO epay_downloads_metadata (SrNo, FilePath) VALUES (?,?)",
                                    (sr_no, r_out_path))
                        conn.commit()
                        conn.close()
                    except Exception as db_err:
                        log(f"Row {display_idx}: Error saving download metadata: {db_err}")

            elif skipped_local:
                skipped_dl += 1
            elif failed_local:
                if not is_retry_pass:
                    failed_items_queue.append(item_data)
                else:
                    _record_failed_item(item, display_idx)

            if not is_retry_pass:
                processed_count_tracker[0] += 1
                tot_skipped_now = skipped_count + skipped_dl
                tot_proc_now = processed_count_tracker[0] + skipped_count
                notify_stats(processed, tot_skipped_now, failed, tot_proc_now, total_records, f"Processed {tot_proc_now} of {total_records}")

    try:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(download_single_http_record, item) for item in records_to_download]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception:
                    pass
                if check_pause_and_stop():
                    for pending_f in futures:
                        pending_f.cancel()
    except Exception as e_pool:
        log(f"HTTP Pool error: {e_pool}")

    stopped_early = bool(check_pause_and_stop())
    retried_count = 0

    # Retry pass for any failed items
    if failed_items_queue and not stopped_early:
        log(f"🔄 Retrying {len(failed_items_queue)} failed record(s)...")
        for f_item in failed_items_queue:
            if check_pause_and_stop():
                stopped_early = True
                break
            retried_count += 1
            download_single_http_record(f_item, is_retry_pass=True)

    # Ensure Pass-1 failures not processed by Pass 2 (e.g. stopped early) are still counted and logged
    if retried_count < len(failed_items_queue):
        with write_lock:
            for f_item in failed_items_queue[retried_count:]:
                f_disp_idx, f_inner_item = f_item
                _record_failed_item(f_inner_item, f_disp_idx)

    # ── Final status ───────────────────────────────────────────────────────────
    total_skipped = skipped_count + skipped_dl
    tot_processed_final = min(total_records, processed + total_skipped + failed)
    if stopped_early:
        notify_stats(processed, total_skipped, failed, tot_processed_final, total_records, "Stopped by user")
        update_status(
            f"⏹️ E-Payment Status: Stopped by user! Saved: {processed}, "
            f"Skipped: {total_skipped}, Failed: {failed}",
            "#f59e0b"
        )
        safe_info_box(
            parent_panel, "Download Stopped",
            f"E-Payment Status download was stopped by user.\n\n"
            f"Processed Before Stop: {tot_processed_final} of {total_records}\n"
            f"Successfully Saved: {processed}\nSkipped: {total_skipped}\nFailed: {failed}\n\n"
            f"Reports saved so far are in:\n"
            f"{treasury_dir}"
        )
    else:
        notify_stats(processed, total_skipped, failed, total_records, total_records, "Completed!")
        update_status(
            f"✅ E-Payment Status: Completed! Saved: {processed}, "
            f"Skipped: {total_skipped}, Failed: {failed}",
            "lightgreen"
        )
        safe_info_box(
            parent_panel, "Download Completed",
            f"E-Payment Status reports download completed!\n\n"
            f"Successfully Saved: {processed}\nSkipped: {total_skipped}\nFailed: {failed}\n\n"
            f"Reports are saved in:\n"
            f"{treasury_dir}"
        )
    if hasattr(parent_panel, "_set_export_buttons_state"):
        QTimer.singleShot(0, parent_panel, lambda: parent_panel._set_export_buttons_state(True))

    try:
        socket.getaddrinfo = _orig_getaddrinfo
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
# AMOUNT FILTER HELPER
# ─────────────────────────────────────────────────────────────────────────────
def ask_min_amount_and_filter(parent_panel, df):
    """Shows a dialog to enter minimum amount for E-Payment check."""
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    amt_str, ok = QInputDialog.getText(
        parent_panel, "E-Payment Status Filter",
        "Enter minimum amount (e.g. 50000) to check e-payment reports:"
    )
    if not ok:
        return None, False
    try:
        min_amt = float(amt_str.replace("₹","").replace(",","").strip()) if amt_str.strip() else 0.0
    except ValueError:
        QMessageBox.warning(parent_panel, "Invalid Amount", "Please enter a valid numeric amount.")
        return None, False

    columns  = list(df.columns)
    norm_map = {c.lower().replace(" ","").replace("_","").replace(".","").replace("-",""): c for c in columns}
    amt_col  = next((norm_map[k] for k in ["amountpaid","amount","amtpaid"] if k in norm_map), None)
    if not amt_col:
        amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)

    if amt_col:
        try:
            amt_numeric = pd.to_numeric(
                df[amt_col].astype(str).str.replace("₹","").str.replace(",","").str.strip(),
                errors="coerce"
            ).fillna(0.0)
            filtered_df = df[amt_numeric >= min_amt].copy()
        except Exception:
            filtered_df = df.copy()
    else:
        filtered_df = df.copy()

    if filtered_df.empty:
        QMessageBox.information(parent_panel, "No Records Found",
                                f"No records found with amount >= {min_amt:,.2f}")
        return None, False
    return filtered_df, True


# ─────────────────────────────────────────────────────────────────────────────
# STANDALONE ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse
    import threading
    from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QLabel, QTextEdit, QWidget
    from PySide6.QtCore import QTimer

    parser = argparse.ArgumentParser()
    parser.add_argument("--data",         type=str, default=None)
    parser.add_argument("--flag",         type=str, default="flag_3")
    parser.add_argument("--all-selected", type=str, default="False")
    args, _ = parser.parse_known_args()

    qapp = QApplication(sys.argv)
    qapp.setStyleSheet("""
        QMainWindow, QDialog, QMessageBox, QInputDialog { background-color: #1e2229; }
        QLabel    { color: #e8eaed; font-family: 'Segoe UI'; font-size: 13px; background: transparent; }
        QTextEdit { background-color: #0f1117; color: #10b981; border: 1px solid #2d3139;
                    font-family: 'Consolas'; font-size: 11px; }
        QPushButton { background-color: #3b82f6; color: white; border: none; border-radius: 4px;
                      padding: 6px 16px; font-weight: bold; min-width: 75px; }
        QPushButton:hover    { background-color: #2563eb; }
        QPushButton:disabled { background-color: #2d3139; color: #6b7280; }
    """)

    preloaded_df = None
    if args.data and os.path.exists(args.data):
        try:
            preloaded_df = pd.read_json(args.data)
        except Exception as e:
            print(f"Error loading data: {e}")

    if preloaded_df is None or preloaded_df.empty:
        print("No input data provided.")
        sys.exit(1)

    if args.flag == "flag_4" and args.all_selected.lower() == "true":
        filtered_df, ok = ask_min_amount_and_filter(None, preloaded_df)
        if not ok:
            sys.exit(0)
    else:
        filtered_df = preloaded_df

    class StatusLabel(QLabel):
        def __init__(self, log_area):
            super().__init__()
            self.log_area = log_area
        def setText(self, text):
            super().setText(text)
            self.log_area.append(text)

    class EpayDownloaderWindow(QMainWindow):
        def __init__(self, df, flag_name):
            super().__init__()
            self.df = df; self.flag_name = flag_name
            self.setWindowTitle("E-Payment Status Downloader")
            self.resize(600, 400)
            layout = QVBoxLayout()
            self.lbl_title = QLabel(f"E-Payment Status Automation - {flag_name.upper()}")
            self.lbl_title.setStyleSheet("font-weight:bold;font-size:15px;color:#3b82f6;")
            layout.addWidget(self.lbl_title)
            self.log_area = QTextEdit(); self.log_area.setReadOnly(True)
            self._status_label = StatusLabel(self.log_area)
            self._status_label.setStyleSheet("color:#e8c84a;font-weight:600;margin-top:5px;")
            layout.addWidget(self._status_label)
            layout.addWidget(self.log_area)
            container = QWidget(); container.setLayout(layout)
            self.setCentralWidget(container)
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

        def _run(self):
            try:
                run_epay_automation(self, self.df, self.flag_name)
            except Exception as e:
                err_msg = str(e)
                QTimer.singleShot(0, self, lambda msg=err_msg: self._status_label.setText(f"Error: {msg}"))

    win = EpayDownloaderWindow(filtered_df, args.flag)
    win.show()
    sys.exit(qapp.exec())
