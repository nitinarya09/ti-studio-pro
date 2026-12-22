#!/usr/bin/env python3
"""
Standalone IFMIS Vouchers Automation Scraper
Extracts vouchers without GUI dependencies using Playwright.
Downloads MPTC PDF, Party Details PDF, Attachments, and optional cleaned Paybills.
Supports both CLI usage and PyWebView GUI integration via callbacks.
"""

import os
import sys
import time
import re
import base64
import json
import calendar
import datetime
import argparse
import threading
from bs4 import BeautifulSoup

# --- Colorized Console Output Helpers ---
def log_info(msg):
    print(f"\033[94m[*] {msg}\033[0m")

def log_success(msg):
    print(f"\033[92m[+] {msg}\033[0m")

def log_warning(msg):
    print(f"\033[93m[!] {msg}\033[0m")

def log_error(msg):
    print(f"\033[91m[-] {msg}\033[0m")

# --- Import Lazy-loaded heavy engines ---
try:
    import pandas as pd
except ImportError:
    log_error("pandas is required. Please install it using 'pip install pandas'.")
    sys.exit(1)

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
except ImportError:
    log_error("playwright is required. Please install it using 'pip install playwright' and run 'playwright install'.")
    sys.exit(1)

try:
    import pypdf
except ImportError:
    pypdf = None

# --- Constants & Configuration ---
TREASURY_MAP = {
    "BAL": "010", "BAD": "020", "BET": "030", "BHI": "040", "BPL": "050",
    "VIN": "051", "VAL": "052", "CTB": "054", "CHA": "060", "CHI": "070",
    "DAM": "080", "DAT": "090", "DEW": "100", "DHA": "110", "DIN": "120",
    "GUN": "130", "GWL": "140", "MML": "141", "HAR": "150", "HOS": "160",
    "IND": "170", "INC": "171", "JBP": "180", "JBC": "181", "JHA": "190",
    "KAT": "200", "KHA": "210", "KAR": "220", "MAN": "230", "MND": "240",
    "MOR": "250", "NAR": "260", "NEE": "270", "PAN": "280", "RIS": "290",
    "RAJ": "300", "RAT": "310", "REW": "320", "SAG": "330", "SAT": "340",
    "SEH": "350", "SEO": "360", "SHA": "370", "SAJ": "380", "SHI": "390",
    "SHE": "400", "SID": "410", "TIK": "420", "UJJ": "430", "UMA": "440",
    "VID": "450", "ANU": "460", "ASH": "470", "BUR": "480", "ALI": "490",
    "SNG": "500", "AGR": "510", "NIW": "520", "ACD": "050", "MOE": "250",
}

TREASURY_IDS = {
    "010-BAL-BALAGHAT TREASURY": "18312~010~BALAGHAT TREASURY",
    "020-BAD-Barwani District Treasury": "18071~020~Barwani District Treasury",
    "030-BET-Betul District Treasury": "17863~030~Betul District Treasury",
    "040-BHI-Bhind Treasury": "17575~040~Bhind Treasury",
    "050-BPL-District Treasury Office Bhopal": "17472~050~District Treasury Office Bhopal",
    "051-VIN-Vindhyachal Treasury": "17465~051~Vindhyachal Treasury",
    "052-VAL-Vallabh Bhawan Treasury, Bhopal": "17470~052~Vallabh Bhawan Treasury, Bhopal",
    "054-CTB-Principal Treasury Officer Centre Treasury Bhopal": "50027814~054~Principal Treasury Officer Centre Treasury Bhopal",
    "060-CHA-Chhatarpur Treasury": "17081~060~Chhatarpur Treasury",
    "070-CHI-Chhindwara Treasury": "16858~070~Chhindwara Treasury",
    "080-DAM-Damoh Treasury": "16573~080~Damoh Treasury",
    "090-DAT-Datia Treasury": "16419~090~Datia Treasury",
    "100-DEW-Dewas Treasury": "16304~100~Dewas Treasury",
    "110-DHA-Dhar Treasury": "16117~110~Dhar Treasury",
    "120-DIN-Dindori Treasury": "15743~120~Dindori Treasury",
    "130-GUN-Guna Treasury": "15710~130~Guna Treasury",
    "140-GWL-Gwalior Gorkhi Treasury": "15549~140~Gwalior Gorkhi Treasury",
    "141-MML-Motimahal Gwalior Treasury": "15547~141~Motimahal Gwalior Treasury",
    "150-HAR-Harda Treasury": "15292~150~Harda Treasury",
    "160-HOS-Hoshangabad Treasury": "15182~160~Hoshangabad Treasury",
    "170-IND-Indore District Treasury": "14925~170~Indore District Treasury",
    "171-INC-Indore City Treasury": "14929~171~Indore City Treasury",
    "180-JBP-Jabalpur District Treasury": "14605~180~Jabalpur District Treasury",
    "181-JBP-Jabalpur City Treasury": "14593~181~Jabalpur City Treasury",
    "190-JHA-Jhabua Treasury": "14278~190~Jhabua Treasury",
    "200-KAT-Katni Treasury": "14080~200~Katni Treasury",
    "210-KHA-Khandva Treasury": "13880~210~Khandva Treasury",
    "220-KAR-Khargaun Treasury": "13688~220~Khargaun Treasury",
    "230-MAN-Mandla Treasury": "13412~230~Mandla Treasury",
    "240-MND-Mandsaur Treasury": "13136~240~Mandsaur Treasury",
    "250-MOE-Morena Treasury": "12959~250~Morena Treasury",
    "260-NAR-Narsinghpur Treasury": "12775~260~Narsinghpur Treasury",
    "270-NEE-Neemuch District Treasury": "12605~270~Neemuch District Treasury",
    "280-PAN-Panna Treasury": "12473~280~Panna Treasury",
    "290-RIS-Raisen Treasury": "12326~290~Raisen Treasury",
    "300-RAJ-Rajgarh Treasury": "12147~300~Rajgarh Treasury",
    "310-RAT-Ratlam Treasury": "11969~310~Ratlam Treasury",
    "320-REW-Rewa Treasury": "11741~320~Rewa Treasury",
    "330-SAG-Sagar Treasury": "11416~330~Sagar Treasury",
    "340-SAT-Satna Treasury": "11125~340~Satna Treasury",
    "350-SEH-Sehore Treasury": "10878~350~Sehore Treasury",
    "360-SEO-Seoni Treasury": "10703~360~Seoni Treasury",
    "370-SHA-Shahdol Treasury": "10460~370~Shahdol Treasury",
    "380-SAJ-Shajapur Treasury": "10266~380~Shajapur Treasury",
    "390-SHI-Shivpuri Treasury": "10120~390~Shivpuri Treasury",
    "400-SHE-Sheopur Treasury": "9963~400~Sheopur Treasury",
    "410-SID-Seedhi Treasury": "9855~410~Seedhi Treasury",
    "420-TIK-Tikamgarh Treasury": "9660~420~Tikamgarh Treasury",
    "430-UJJ-Ujjain Treasury": "9491~430~Ujjain Treasury",
    "440-UMA-Umaria Treasury": "9242~440~Umaria Treasury",
    "450-VID-Vidisha Treasury": "9123~450~Vidisha Treasury",
    "460-ANU-Anupur Treasury": "18665~460~Anupur Treasury",
    "470-ASH-Ashoknagar Treasury": "18483~470~Ashoknagar Treasury",
    "480-BUR-Burhanpur Treasury": "18393~480~Burhanpur Treasury",
    "490-ALI-Alirajpur Treasury": "8950~490~Alirajpur Treasury",
    "500-SNG-Singrauli Treasury": "8833~500~Singrauli Treasury",
    "510-AGR-Agar Malwa Treasury": "18736~510~Agar Malwa Treasury",
    "520-NIW-District Treasury Office Niwari": "50027813~520~District Treasury Office Niwari"
}

DEFAULT_HEADER_MAPPINGS = {
    "header_voucher": ['voucher no', 'voucher_no', 'vch no', 'vchno', 'vch_no', 'vch_num', 'voucher_num', 'voucherno', 'vouchernumber', 'sop_vch_no', 'vch', 'voucher', 'vou_no', 'vou'],
    "header_token": ['token_no', 'token no', 'tokennum', 'token'],
    "header_bill": ['bill_no', 'bill no', 'bill no.', 'billno', 'bill_number'],
    "header_treasury": ['treasury name', 'treasury_name', 'try_name', 'try_cd', 'treasury_cd', 'treasury_code', 'treasury', 'try', 'to_name', 'dist', 'district', 'treasury/to'],
    "header_mh": ['major head', 'major_head', 'mhcd', 'major', 'mh', 'm.h', 'head', 'head of account', 'scheme', 'majorhead'],
    "header_month": ['month', 'month_in', 'mon', 'mm'],
    "header_year": ['year', 'year_in', 'yr', 'yyyy', 'fin_year', 'financial_year'],
    "header_amount": ['amount', 'amt', 'sop_vch_amt', 'gross', 'net', 'bill_amt', 'bill_amount'],
    "header_ddo": ['ddo_cd', 'ddo_code', 'ddo code', 'ddocd', 'ddo'],
    "header_from_date": ['from', 'from_date', 'start_date', 'from date'],
    "header_to_date": ['to', 'to_date', 'end_date', 'to date'],
    "header_bill_type": ['bill type', 'bill_type', 'billtype', 'sna', 'sna/non-sna', 'sna_flag', 'sna flag'],
    "header_srno": ['srno', 'sr.no', 'sr_no', 'sno', 's_no', 'serial', 'serial_no', 'serialno', 'serialnumber', 'sr. no.', 's.no.']
}

_MANIFEST_LOCK = threading.Lock()


def extract_pdf_text(filepath, max_pages=3):
    """Extract readable text from first few pages of a PDF using pypdf (with fitz fallback)."""
    if not filepath or not os.path.exists(filepath):
        return ""
    texts = []
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(filepath)
            for pg in reader.pages[:max_pages]:
                try:
                    t = pg.extract_text() or ""
                    if t:
                        texts.append(t)
                except Exception:
                    pass
            if texts:
                return "\n".join(texts)
        except Exception:
            pass
    try:
        import fitz
        with fitz.open(filepath) as doc:
            for i in range(min(max_pages, len(doc))):
                t = doc[i].get_text() or ""
                if t:
                    texts.append(t)
        return "\n".join(texts)
    except Exception:
        return "\n".join(texts)


def is_spinner_or_error_pdf_text(text):
    """Return (is_bad, reason) when extracted PDF/DOM text matches IFMIS spinner, HelpDesk error, or login page."""
    if not text:
        return False, ""
    low = re.sub(r"\s+", " ", str(text).lower()).strip()
    if not low:
        return False, ""
    if "your request is in progress" in low and ("please wait" in low or "do not click" in low):
        return True, "loading_spinner"
    if "cannot be currently processed" in low or "please contact helpdesk" in low or ("alert" in low and "try again later" in low):
        return True, "ifmis_helpdesk_error"
    if "actionflag=logout" in low or ("login.jsp" in low and "password" in low):
        return True, "session_expired"
    return False, ""


# --- PDF & Excel Validation & Compression Helpers ---
def validate_downloaded_file(filepath, check_pdf_content=True):
    if not os.path.exists(filepath):
        return False
    size = os.path.getsize(filepath)
    if filepath.lower().endswith(".pdf"):
        if size < 2000:
            return False
        try:
            with open(filepath, "rb") as f:
                header = f.read(4)
            if header != b"%PDF":
                return False
        except Exception:
            return False
        if check_pdf_content:
            pdf_text = extract_pdf_text(filepath, max_pages=3)
            is_bad, _ = is_spinner_or_error_pdf_text(pdf_text)
            if is_bad:
                return False
        return True
    elif filepath.lower().endswith((".xls", ".xlsx")):
        if size < 500:
            return False
        try:
            with open(filepath, "rb") as f:
                header = f.read(1024)
            return (header.startswith(b"\xd0\xcf\x11\xe0") or 
                    header.startswith(b"PK\x03\x04") or 
                    b"<html" in header.lower() or 
                    b"<!doc" in header.lower() or 
                    b"<table" in header.lower())
        except Exception:
            return False
    elif size < 100:
        return False
    return True

def compress_pdf_file(filepath):
    if pypdf is None:
        return False
    try:
        if not os.path.exists(filepath):
            return False
        orig_size = os.path.getsize(filepath)
        if orig_size < 2000:
            return False
        
        reader = pypdf.PdfReader(filepath)
        orig_page_count = len(reader.pages)
        if orig_page_count == 0:
            return False
            
        writer = pypdf.PdfWriter()
        
        for page in reader.pages:
            new_page = writer.add_page(page)
            try:
                new_page.compress_content_streams()
            except Exception:
                pass
            
        try:
            writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        except Exception:
            pass
            
        temp_filepath = filepath + ".tmp"
        with open(temp_filepath, "wb") as f:
            writer.write(f)
            
        if os.path.exists(temp_filepath):
            is_valid = False
            try:
                test_reader = pypdf.PdfReader(temp_filepath)
                if len(test_reader.pages) == orig_page_count:
                    is_valid = True
            except Exception:
                is_valid = False
                
            new_size = os.path.getsize(temp_filepath)
            if is_valid and 2000 <= new_size < orig_size:
                os.replace(temp_filepath, filepath)
                return True
            else:
                try: os.remove(temp_filepath)
                except Exception: pass
        return False
    except Exception:
        return False

# --- Core Helper Functions mapping to Original Scraper ---
class SessionExpiredError(Exception):
    pass

class BrowserConnectionDeadError(Exception):
    pass

def setup_page_dialog_bypass(page):
    try:
        page.add_init_script("""
            if (!window._dialog_bypass_injected) {
                window._dialog_bypass_injected = true;
                window._last_dialog_msg = null;
                window.alert = function(msg) { window._last_dialog_msg = String(msg); console.log('Bypassed alert:', msg); return true; };
                window.confirm = function(msg) { window._last_dialog_msg = String(msg); console.log('Bypassed confirm:', msg); return true; };
                window.prompt = function(msg) { window._last_dialog_msg = String(msg); console.log('Bypassed prompt:', msg); return null; };
            }
        """)
    except Exception: pass

    dialog_msg = [None]
    def handle_dialog(dialog):
        try:
            dialog_msg[0] = dialog.message
        except Exception: pass
        try:
            dialog.accept()
        except Exception:
            try: dialog.dismiss()
            except Exception: pass

    try:
        page.on("dialog", handle_dialog)
    except Exception: pass
    return dialog_msg, handle_dialog

def _page_has_session_expired_dom(target_page):
    """Inspect a page and all of its frames for login, OTP, or session-expired indicators."""
    try:
        url = (target_page.url or "").lower()
    except Exception as e:
        if is_browser_connection_dead(e):
            raise
        url = ""

    # Explicit login / timeout / logout URLs
    if any(ind in url for ind in (
        "login.jsp", "sessionexpired", "session_expired", "sessiontimeout",
        "actionflag=logout", "actionflag=login", "getuseridforotp",
        "j_security_check", "signout"
    )):
        return True
    if any(ind in url for ind in ("login", "logout", "timeout", "expired")) and "validatelogin" not in url and "ifms.htm" not in url:
        return True

    # Check both top document and child frames (IFMIS often renders forms inside frames/iframes)
    frames_to_check = []
    try:
        frames_to_check = list(target_page.frames)
    except Exception:
        pass
    if target_page not in frames_to_check:
        frames_to_check.insert(0, target_page)

    login_selectors = (
        "input[name='j_username']",
        "input[name='j_password']",
        "#cpatchaTextBox",
        "input[name='cpatchaTextBox']",
        "form[action*='j_security_check']",
    )
    expired_indicators = (
        "session expired",
        "session has expired",
        "session timeout",
        "logged out",
        "please login again",
        "re-login",
        "login again",
        "invalid session",
        "user is already logged",
        "always make proper logout",
        "second factor authentication",
    )

    for frame in frames_to_check:
        for sel in login_selectors:
            try:
                if frame.locator(sel).count() > 0:
                    return True
            except Exception:
                pass
        try:
            body_txt = (frame.inner_text("body") or "").lower()
            if any(ind in body_txt for ind in expired_indicators):
                return True
        except Exception:
            pass
    return False


def is_session_expired(page):
    try:
        if page is None or page.is_closed():
            return False
        return _page_has_session_expired_dom(page)
    except Exception as e:
        if is_browser_connection_dead(e):
            raise BrowserConnectionDeadError(f"Browser connection dead during session check: {e}")
        return False


def is_context_session_expired(context, primary_page=None):
    """Check primary_page and every open popup/tab in context for session expiry."""
    pages_checked = set()
    candidates = []
    if primary_page is not None:
        candidates.append(primary_page)
    if context is not None:
        try:
            for cp in context.pages:
                candidates.append(cp)
        except Exception as e:
            if is_browser_connection_dead(e):
                raise BrowserConnectionDeadError(f"Browser connection dead during context check: {e}")
    for pg in candidates:
        if pg is None or id(pg) in pages_checked:
            continue
        pages_checked.add(id(pg))
        if is_session_expired(pg):
            return True
    return False

def is_browser_connection_dead(err):
    err_str = str(err).lower()
    return any(x in err_str for x in [
        "connection closed", "target closed", "browser has been closed",
        "channel closed", "disconnected", "not opened", "closed", "driver"
    ])

def resilient_click(page, locator, log_cb=None, max_retries=3, base_timeout=4000):
    for attempt in range(1, max_retries + 1):
        try:
            loc = page.locator(locator) if isinstance(locator, str) else locator
            loc.first.wait_for(state="visible", timeout=base_timeout)
            loc.first.click(timeout=base_timeout)
            return True
        except Exception as e:
            if is_browser_connection_dead(e):
                raise BrowserConnectionDeadError(f"Browser connection dead: {e}")
            if attempt == max_retries:
                raise e
            sleep_time = 2 ** attempt
            msg = f"Click failed: {e}. Retrying in {sleep_time}s..."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            time.sleep(sleep_time)
            base_timeout *= 1.5
    return False

def resilient_goto(page, url, log_cb=None, max_retries=3, base_timeout=30000):
    for attempt in range(1, max_retries + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=min(120000, base_timeout))
            return True
        except Exception as e:
            if is_browser_connection_dead(e):
                raise BrowserConnectionDeadError(f"Browser connection dead: {e}")
            if attempt == max_retries:
                raise e
            sleep_time = 2 ** attempt
            msg = f"Navigation failed: {e}. Retrying in {sleep_time}s..."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            time.sleep(sleep_time)
            base_timeout *= 1.5
    return False

def resilient_wait_for(page, locator, state="visible", log_cb=None, max_retries=3, base_timeout=4000):
    for attempt in range(1, max_retries + 1):
        try:
            loc = page.locator(locator) if isinstance(locator, str) else locator
            loc.first.wait_for(state=state, timeout=base_timeout)
            return True
        except Exception as e:
            if is_browser_connection_dead(e):
                raise BrowserConnectionDeadError(f"Browser connection dead: {e}")
            if attempt == max_retries:
                raise e
            sleep_time = 2 ** attempt
            msg = f"Wait failed: {e}. Retrying in {sleep_time}s..."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            time.sleep(sleep_time)
            base_timeout *= 1.5
    return False

def get_locator_in_frames(page, selector):
    if not page:
        return None
    selectors = [s.strip() for s in selector.split(",")] if (isinstance(selector, str) and "," in selector) else ([selector] if isinstance(selector, str) else selector)
    for sel in selectors:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                return loc.first
        except Exception:
            pass
        try:
            for frame in page.frames:
                try:
                    floc = frame.locator(sel)
                    if floc.count() > 0:
                        return floc.first
                except Exception:
                    pass
        except Exception:
            pass
    first_sel = selectors[0] if selectors else selector
    return page.locator(first_sel).first

def select_dropdown(page, selector, code, log_cb=None, ddo=None, fallback_code=None):
    code = str(code or "").strip().upper()
    resolved_num = None
    if code in TREASURY_MAP:
        resolved_num = TREASURY_MAP[code]
    elif code in TREASURY_MAP.values():
        resolved_num = code
    else:
        m_dig = re.search(r"\b(\d{1,4})\b", code)
        if m_dig:
            num = m_dig.group(1).zfill(3)
            resolved_num = num
        if not resolved_num:
            for k, v in TREASURY_IDS.items():
                if code in k.upper():
                    resolved_num = v.split("~")[1].strip()
                    break

    # If still not resolved, try DDO prefix (first 3 digits indicate treasury code)
    if not resolved_num and ddo:
        ddo_clean = re.sub(r"[^\d]", "", str(ddo).strip())
        if len(ddo_clean) >= 3:
            pfx = ddo_clean[:3]
            if pfx in TREASURY_MAP.values() or any(pfx in v for v in TREASURY_IDS.values()):
                resolved_num = pfx

    # If still not resolved, try fallback_code (e.g. from user config)
    if not resolved_num and fallback_code:
        fb = str(fallback_code).strip().upper()
        if fb in TREASURY_MAP:
            resolved_num = TREASURY_MAP[fb]
        elif fb in TREASURY_MAP.values():
            resolved_num = fb
        else:
            m_dig2 = re.search(r"\b(\d{1,4})\b", fb)
            if m_dig2:
                resolved_num = m_dig2.group(1).zfill(3)

    dropdown = page.locator(f"#{selector}")
    if dropdown.count() == 0:
        dropdown = page.locator(f"select[name*='{selector}' i], select#{selector}")
    if dropdown.count() == 0:
        return False

    try:
        dropdown.first.wait_for(state="attached", timeout=8000)
        page.wait_for_function(f"document.querySelectorAll('#{selector} option').length > 1", timeout=6000)
    except Exception:
        pass

    target_val = None
    target_txt = None

    # Match by resolved_num first
    if resolved_num:
        for opt in dropdown.locator("option").all():
            val = opt.get_attribute("value") or ""
            txt = opt.inner_text().strip()
            if txt.startswith(resolved_num) or f"~{resolved_num}~" in val or val.startswith(f"{resolved_num}~") or f"-{resolved_num}-" in txt or f"({resolved_num})" in txt:
                target_val = val
                target_txt = txt
                break

    # Fallback to direct text or value match with code
    if not target_val and code:
        for opt in dropdown.locator("option").all():
            val = opt.get_attribute("value") or ""
            txt = opt.inner_text().strip()
            if code in txt.upper() or code in val.upper():
                target_val = val
                target_txt = txt
                break

    if not target_val:
        if log_cb:
            log_cb(f"⚠️ Could not find matching dropdown option for Treasury code '{code}' (resolved '{resolved_num}').", "warning")
        return False

    try:
        dropdown.first.select_option(value=target_val)
    except Exception:
        pass

    # Ensure change event is dispatched
    try:
        page.evaluate("""([sel, val]) => {
            let el = document.getElementById(sel) || document.querySelector("select[name*='" + sel + "']");
            if (el) {
                el.value = val;
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }
        }""", [selector, target_val])
    except Exception:
        pass

    # Verify selection is not empty or -1
    try:
        cur = dropdown.first.evaluate("el => el.value")
        if cur and cur != "-1":
            if log_cb:
                log_cb(f"✅ Selected Treasury in #{selector}: {target_txt or cur}", "info")
            return True
    except Exception:
        pass

    return False

def wait_for_page_ready(page, timeout=30000, log_cb=None):
    """Wait for page load and domcontentloaded states."""
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout)
    except Exception as e:
        if log_cb:
            log_cb(f"Notice during wait_for_page_ready: {e}", "warning")


def _read_page_dom_metrics(target_page):
    """Inspect visible text, true max content width (including inner scrollable tables/divs), and height."""
    combined_text = []
    max_scroll_width = 0
    max_scroll_height = 0
    for target in [target_page] + list(getattr(target_page, "frames", [])):
        try:
            info = target.evaluate("""() => {
                const txt = (document.body && document.body.innerText) ? document.body.innerText : '';
                let maxW = Math.max(
                    document.documentElement ? (document.documentElement.scrollWidth || 0) : 0,
                    document.body ? (document.body.scrollWidth || 0) : 0
                );
                let maxH = Math.max(
                    document.documentElement ? (document.documentElement.scrollHeight || 0) : 0,
                    document.body ? (document.body.scrollHeight || 0) : 0
                );
                document.querySelectorAll('table, div, fieldset, form, iframe').forEach(el => {
                    const cs = window.getComputedStyle ? window.getComputedStyle(el) : null;
                    if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) return;
                    if (el.id === 'statusbar' || el.id === 'fadeBackground' || el.id === 'WzTtDiV') return;
                    if (el.tagName === 'IFRAME' && (el.id || '').toLowerCase().startsWith('target_upload')) return;
                    const sw = el.scrollWidth || 0;
                    const sh = el.scrollHeight || 0;
                    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                    const rr = rect ? Math.ceil(rect.right) : 0;
                    const rb = rect ? Math.ceil(rect.bottom) : 0;
                    if (sw > maxW) maxW = sw;
                    if (rr > maxW) maxW = rr;
                    if (sh > maxH) maxH = sh;
                    if (rb > maxH) maxH = rb;
                });
                return { text: txt, scrollWidth: maxW, scrollHeight: maxH };
            }""")
            if info:
                if info.get("text"):
                    combined_text.append(info["text"])
                sw = int(info.get("scrollWidth") or 0)
                sh = int(info.get("scrollHeight") or 0)
                if sw > max_scroll_width:
                    max_scroll_width = sw
                if sh > max_scroll_height:
                    max_scroll_height = sh
        except Exception:
            pass
    return "\n".join(combined_text), max_scroll_width, max_scroll_height


def _read_page_dom_state(target_page):
    """Inspect visible text and true max scrollWidth across page and child frames."""
    txt, max_w, _ = _read_page_dom_metrics(target_page)
    return txt, max_w


def wait_for_ifmis_content_ready(target_page, timeout_s=25.0, poll_interval=0.5):
    """
    Poll IFMIS popup/tab until the 'Please wait / Your Request is in progress' overlay clears.
    Returns one of: 'ready', 'helpdesk_error', 'spinner_timeout'.
    """
    deadline = time.time() + max(1.0, float(timeout_s))
    last_state = "ready"
    while time.time() < deadline:
        txt, _ = _read_page_dom_state(target_page)
        is_bad, reason = is_spinner_or_error_pdf_text(txt)
        if reason == "ifmis_helpdesk_error" or reason == "session_expired":
            return "helpdesk_error" if reason == "ifmis_helpdesk_error" else "session_expired"
        if reason == "loading_spinner":
            last_state = "spinner_timeout"
            time.sleep(poll_interval)
            continue
        if txt.strip():
            return "ready"
        last_state = "spinner_timeout"
        time.sleep(poll_interval)
    return last_state


def compute_mptc_pdf_options(page_text: str, scroll_width: int = 0) -> dict:
    """
    Choose Landscape A4 + fit-to-width scale for wide forms such as M.P.T.C. 24 (Pay Bill)
    to prevent right-margin clipping, while preserving Portrait for narrower MPTC forms.
    """
    low = (page_text or "").lower()
    is_mptc24 = ("m.p.t.c. 24" in low or "mptc 24" in low or "establishment pay bill" in low)
    if is_mptc24 or (scroll_width and int(scroll_width) > 760):
        target_w = max(int(scroll_width or 0), 1020)
        scale = min(1.0, max(0.40, round(1020.0 / float(target_w), 3)))
        return {
            "printBackground": True,
            "preferCSSPageSize": False,
            "landscape": True,
            "paperWidth": 8.27,
            "paperHeight": 11.69,
            "scale": scale,
            "marginTop": 0.3,
            "marginBottom": 0.3,
            "marginLeft": 0.3,
            "marginRight": 0.3,
        }
    return {
        "printBackground": True,
        "preferCSSPageSize": True,
        "landscape": False,
        "paperWidth": 8.27,
        "paperHeight": 11.69,
        "marginTop": 0.4,
        "marginBottom": 0.4,
        "marginLeft": 0.4,
        "marginRight": 0.4,
    }


def extract_ifmis_dom_metadata(html_content: str) -> dict:
    """
    Parse Bill Control No., Previous Bill Control No., Bill Ref No., and cmbChallanNum
    values from saved or live IFMIS Bill Detail DOM HTML.
    """
    meta = {
        "bill_control_no": "",
        "previous_bill_control_no": "",
        "bill_ref_no": "",
        "cmb_challan_nums": [],
        "cmb_challan_num": "",
    }
    if not html_content:
        return meta
    try:
        soup = BeautifulSoup(html_content, "html.parser")
        challans = []
        seen_ch = set()
        for el in soup.find_all(["input", "select", "textarea"]):
            name_id = f"{el.get('name', '')} {el.get('id', '')}".lower()
            if "cmbchallannum" in name_id:
                val = (el.get("value") or "").strip()
                if not val and el.name == "select":
                    sel = el.find("option", selected=True)
                    if sel:
                        val = (sel.get("value") or sel.get_text(strip=True) or "").strip()
                if val and val.lower() not in ("-1", "--select--", "select", "na") and val not in seen_ch:
                    seen_ch.add(val)
                    challans.append(val)
        meta["cmb_challan_nums"] = challans
        meta["cmb_challan_num"] = ", ".join(challans)

        full_text = soup.get_text(" ", strip=True)
        m_ctrl = re.search(r"Bill\s*Control\s*No\.?\s*[:\-]?\s*([0-9A-Z]+/\d{2}-\d{4}/\d+|[0-9A-Z/\-]{8,})", full_text, re.I)
        if m_ctrl:
            meta["bill_control_no"] = m_ctrl.group(1).strip()

        m_ref = re.search(r"Bill\s*Ref\s*No\.?\s*[:\-]?\s*([A-Za-z0-9_/\-]{5,})", full_text, re.I)
        if m_ref:
            meta["bill_ref_no"] = m_ref.group(1).strip()

        for lbl in soup.find_all(string=re.compile(r"Previous\s*Bill\s*Control\s*No", re.I)):
            td = lbl.find_parent("td")
            if td:
                nxt = td.find_next_sibling("td")
                if nxt:
                    pv = nxt.get_text(" ", strip=True)
                    if pv and pv not in ("*", "N/A", "-"):
                        meta["previous_bill_control_no"] = pv
                        break
    except Exception:
        pass
    return meta


def scrape_ifmis_bill_metadata(bill_page) -> dict:
    """Scrape Bill Control No. and live cmbChallanNum inputs across all frames of bill_page."""
    merged = {
        "bill_control_no": "",
        "previous_bill_control_no": "",
        "bill_ref_no": "",
        "cmb_challan_nums": [],
        "cmb_challan_num": "",
    }
    seen_ch = set()
    targets = [bill_page] + list(getattr(bill_page, "frames", []))
    for tgt in targets:
        try:
            html = tgt.content()
            parsed = extract_ifmis_dom_metadata(html)
            if parsed["bill_control_no"] and not merged["bill_control_no"]:
                merged["bill_control_no"] = parsed["bill_control_no"]
            if parsed["previous_bill_control_no"] and not merged["previous_bill_control_no"]:
                merged["previous_bill_control_no"] = parsed["previous_bill_control_no"]
            if parsed["bill_ref_no"] and not merged["bill_ref_no"]:
                merged["bill_ref_no"] = parsed["bill_ref_no"]
            for ch in parsed["cmb_challan_nums"]:
                if ch not in seen_ch:
                    seen_ch.add(ch)
                    merged["cmb_challan_nums"].append(ch)
        except Exception:
            pass
        # Also read live DOM .value properties (covers JS-populated fields not reflected in attributes)
        try:
            live_vals = tgt.evaluate("""() => {
                const out = [];
                document.querySelectorAll("input[name*='cmbChallanNum' i], input[id*='cmbChallanNum' i], select[name*='cmbChallanNum' i], select[id*='cmbChallanNum' i]").forEach(el => {
                    const v = (el.value || '').trim();
                    if (v && !['-1', 'select', '--select--', 'na'].includes(v.toLowerCase())) out.push(v);
                });
                return out;
            }""")
            for ch in (live_vals or []):
                if ch not in seen_ch:
                    seen_ch.add(ch)
                    merged["cmb_challan_nums"].append(ch)
        except Exception:
            pass
    merged["cmb_challan_num"] = ", ".join(merged["cmb_challan_nums"])
    return merged


def save_voucher_metadata_and_manifest(output_root, folder, row_data, bill_meta):
    """Write per-voucher metadata.json and thread-safely upsert Exported_Vouchers_Manifest.xlsx."""
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    folder_name = os.path.basename(folder)
    record = {
        "Sr_No": str(row_data.get("s_no", "")),
        "Voucher_Number": str(row_data.get("voucher_raw") or row_data.get("voucher") or ""),
        "Voucher_Token": str(row_data.get("voucher", "")),
        "Major_Head": str(row_data.get("mh", "")),
        "Treasury": str(row_data.get("treasury", "")),
        "Amount": row_data.get("amount", ""),
        "Month": row_data.get("month", ""),
        "Year": row_data.get("year", ""),
        "Bill_Control_No": (bill_meta or {}).get("bill_control_no", ""),
        "cmbChallanNum": (bill_meta or {}).get("cmb_challan_num", ""),
        "Previous_Bill_Control_No": (bill_meta or {}).get("previous_bill_control_no", ""),
        "Bill_Ref_No": (bill_meta or {}).get("bill_ref_no", ""),
        "Folder_Name": folder_name,
        "Downloaded_At": now_str,
    }
    try:
        meta_path = os.path.join(folder, "metadata.json")
        with open(meta_path, "w", encoding="utf-8") as mf:
            json.dump({**record, "cmb_challan_nums": (bill_meta or {}).get("cmb_challan_nums", [])}, mf, indent=2)
    except Exception:
        pass

    if not output_root:
        return
    manifest_path = os.path.join(output_root, "Exported_Vouchers_Manifest.xlsx")
    with _MANIFEST_LOCK:
        try:
            cols = [
                "Sr_No", "Voucher_Number", "Voucher_Token", "Major_Head", "Treasury",
                "Amount", "Month", "Year", "Bill_Control_No", "cmbChallanNum",
                "Previous_Bill_Control_No", "Bill_Ref_No", "Folder_Name", "Downloaded_At"
            ]
            if os.path.exists(manifest_path):
                try:
                    df_m = pd.read_excel(manifest_path, dtype=str)
                except Exception:
                    df_m = pd.DataFrame(columns=cols)
            else:
                df_m = pd.DataFrame(columns=cols)
            for c in cols:
                if c not in df_m.columns:
                    df_m[c] = ""
            df_m = df_m[cols].fillna("")
            row_df = pd.DataFrame([{c: str(record.get(c, "")) for c in cols}])
            mask = (df_m["Folder_Name"] == folder_name) | (
                (df_m["Sr_No"] == record["Sr_No"]) & (df_m["Voucher_Token"] == record["Voucher_Token"])
            )
            if mask.any():
                idx = df_m.index[mask][0]
                for c in cols:
                    df_m.at[idx, c] = str(record.get(c, ""))
            else:
                df_m = pd.concat([df_m, row_df], ignore_index=True)
            df_m.to_excel(manifest_path, index=False)
        except Exception:
            pass


def _hide_ifmis_overlays_and_expand_tabs(page_obj):
    """Hide IFMIS loading overlays and unclip ALL scrollable tab/table containers before PrintToPDF."""
    for tgt in [page_obj] + list(getattr(page_obj, "frames", [])):
        try:
            tgt.evaluate("""() => {
                try { if (typeof hideProgressbar === 'function') hideProgressbar(); } catch(e) {}
                const _tiHideOverlay = (el) => {
                    if (!el) return;
                    if (!el.hasAttribute('data-ti-orig-style')) {
                        el.setAttribute('data-ti-orig-style', el.getAttribute('style') || '');
                    }
                    el.style.display = 'none';
                    el.style.visibility = 'hidden';
                };
                document.querySelectorAll('#statusbar, #fadeBackground, #WzTtDiV').forEach(el => {
                    _tiHideOverlay(el);
                });
                document.querySelectorAll('[id*="progress" i], [id*="wait" i], [class*="progress" i]').forEach(el => {
                    if (el.querySelector('table, fieldset, form, input, select, a[onclick*="open"], a[href*="openSnction"], iframe:not([id^="target_upload"]), #tblFileUpload, #myTableattachmentRnd')) return;
                    _tiHideOverlay(el);
                });
                document.querySelectorAll('div, table, span').forEach(el => {
                    if (el.querySelector('table, fieldset, form, input, select, iframe:not([id^="target_upload"]), a[onclick*="open"], a[href*="openSnction"], #tblFileUpload, #myTableattachmentRnd')) return;
                    const txt = (el.innerText || '').trim().toLowerCase();
                    if (txt.length < 300 && txt.includes('please wait') && txt.includes('request is in progress') && el.children.length < 5) {
                        _tiHideOverlay(el);
                    }
                });
                document.querySelectorAll('iframe').forEach(ifr => {
                    if ((ifr.id || '').toLowerCase().startsWith('target_upload')) return;
                    const cs = window.getComputedStyle ? window.getComputedStyle(ifr) : null;
                    if (!cs || cs.display === 'none' || cs.visibility === 'hidden') return;
                    try {
                        const doc = ifr.contentDocument || (ifr.contentWindow && ifr.contentWindow.document);
                        if (doc && doc.body) {
                            const ih = Math.max(doc.body.scrollHeight || 0, doc.documentElement ? (doc.documentElement.scrollHeight || 0) : 0);
                            const iw = Math.max(doc.body.scrollWidth || 0, doc.documentElement ? (doc.documentElement.scrollWidth || 0) : 0);
                            if (ih > 0 || iw > 0) {
                                if (!ifr.hasAttribute('data-ti-orig-style')) {
                                    ifr.setAttribute('data-ti-orig-style', ifr.getAttribute('style') || '');
                                }
                                if (ih > 0) ifr.style.height = (ih + 24) + 'px';
                                if (iw > 0) ifr.style.width = Math.max(iw + 16, ifr.clientWidth || 0) + 'px';
                                ifr.style.overflow = 'visible';
                            }
                        }
                    } catch(e) {}
                });
                let style = document.getElementById('_ti_print_fit_css');
                if (!style) {
                    style = document.createElement('style');
                    style.id = '_ti_print_fit_css';
                    style.textContent = `
                        html, body, #pageContent, #content, #inContent, #BillCreateForm,
                        #divApprvdId, .tabcontentstyle, .tabcontent, [id^="tcontent"],
                        fieldset, .fieldGroupTag, .scrollablediv,
                        #fvcBillTbl, #tblFileUpload, #tblExcelUpload,
                        #wfNoAttach, #myTableattachmentRnd, #tblFileUpload table, #claimAmtSancAmt {
                            height: auto !important;
                            min-height: 0 !important;
                            max-height: none !important;
                            overflow: visible !important;
                            overflow-x: visible !important;
                            overflow-y: visible !important;
                        }
                        html, body, #pageContent, #content, #inContent, #BillCreateForm,
                        #divApprvdId, .tabcontentstyle {
                            width: max-content !important;
                            min-width: 100% !important;
                            max-width: none !important;
                        }
                        a[onclick*="openDocumentOnClick"],
                        a[href*="openSnctionViewWindow"],
                        a[onclick*="openSnctionViewWindow"] {
                            color: #0000ee !important;
                            text-decoration: underline !important;
                            display: inline !important;
                            visibility: visible !important;
                        }
                    `;
                    (document.head || document.documentElement).appendChild(style);
                }
                document.querySelectorAll('div, fieldset, form, table, td').forEach(el => {
                    if (el.id === 'statusbar' || el.id === 'fadeBackground' || el.id === 'WzTtDiV') return;
                    const cs = window.getComputedStyle ? window.getComputedStyle(el) : null;
                    if (!cs || cs.display === 'none') return;
                    const st = (el.getAttribute('style') || '').toLowerCase();
                    if (st.includes('overflow') || st.includes('height') || el.id === 'divApprvdId' || (el.id || '').startsWith('tcontent')) {
                        if (!el.hasAttribute('data-ti-orig-style')) {
                            el.setAttribute('data-ti-orig-style', el.getAttribute('style') || '');
                        }
                        el.style.overflow = 'visible';
                        el.style.overflowX = 'visible';
                        el.style.overflowY = 'visible';
                        el.style.height = 'auto';
                        el.style.minHeight = '0';
                        el.style.maxHeight = 'none';
                        if (el.tagName !== 'TABLE' && (st.includes('width') || el.id === 'divApprvdId' || (el.id || '').startsWith('tcontent'))) {
                            el.style.width = 'auto';
                            el.style.maxWidth = 'none';
                        }
                    }
                });
            }""")
        except Exception:
            pass


def _restore_page_after_pdf(page_obj):
    """Remove temporary print-expansion CSS/inline overrides so live DOM controls stay intact."""
    for tgt in [page_obj] + list(getattr(page_obj, "frames", [])):
        try:
            tgt.evaluate("""() => {
                const st = document.getElementById('_ti_print_fit_css');
                if (st) st.remove();
                document.querySelectorAll('[data-ti-orig-style]').forEach(el => {
                    const orig = el.getAttribute('data-ti-orig-style');
                    if (orig) el.setAttribute('style', orig);
                    else el.removeAttribute('style');
                    el.removeAttribute('data-ti-orig-style');
                });
            }""")
        except Exception:
            pass


def compute_tab_pdf_options(scroll_width: int, scroll_height: int = 0) -> dict:
    """
    Compute Landscape A4 CDP print options that fit the full width of wide IFMIS Tab 1/Tab 2
    tables cleanly (0px horizontal clipping) and avoid orphan trailing single-button pages.
    """
    target_w = max(int(scroll_width or 0), 1000)
    scale_w = min(1.0, max(0.35, round(1000.0 / float(target_w), 3)))
    scale = scale_w
    # If height slightly overflows a single Landscape page (e.g. only Close button spills to Page 2),
    # nudge scale down gently so compact Tab 2 pages fit cleanly on 1 page without squishing multi-page tabs.
    if scroll_height and (scroll_height * scale_w) > 715.0 and (scroll_height * scale_w) <= 880.0:
        scale_h = round(705.0 / float(scroll_height), 3)
        if scale_h >= 0.45:
            scale = min(scale_w, scale_h)
    return {
        "printBackground": True,
        "preferCSSPageSize": False,
        "landscape": True,
        "paperWidth": 8.27,
        "paperHeight": 11.69,
        "scale": scale,
        "marginTop": 0.25,
        "marginBottom": 0.25,
        "marginLeft": 0.25,
        "marginRight": 0.25,
    }


def _print_page_to_pdf(page_obj, out_path, pdf_options, pdf_ctx):
    """Capture Playwright page to PDF via CDP with lock protection."""
    import contextlib
    ctx = pdf_ctx if pdf_ctx is not None else contextlib.nullcontext()
    with ctx:
        client = page_obj.context.new_cdp_session(page_obj)
        pdf_data = client.send("Page.printToPDF", pdf_options)
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(pdf_data["data"]))


def capture_bill_tab_pdf(bill_page, tab_selectors, out_path, pdf_ctx, wait_s=0.6):
    """Activate a bill tab (#tab1 / #tab2), unclip inner containers, fit-to-page, and save Landscape A4 PDF."""
    clicked = False
    for sel in tab_selectors:
        loc = get_locator_in_frames(bill_page, sel)
        try:
            if loc.count() > 0:
                loc.first.click(timeout=10000)
                clicked = True
                break
        except Exception:
            pass
    if not clicked and tab_selectors and "#tab1" not in tab_selectors[0]:
        return False

    try:
        bill_page.wait_for_load_state("load", timeout=8000)
    except Exception:
        pass
    try:
        bill_page.wait_for_load_state("networkidle", timeout=3000)
    except Exception:
        pass
    time.sleep(wait_s)
    state = wait_for_ifmis_content_ready(bill_page, timeout_s=15.0)
    if state in ("helpdesk_error", "spinner_timeout", "session_expired"):
        return False

    # On Tab 2 (#tab2 / tcontent1), attachment rows may render asynchronously via AJAX/onload.
    is_tab2 = any(("tab2" in (s or "").lower() or "tcontent1" in (s or "").lower()) for s in (tab_selectors or []))
    if is_tab2:
        settle_deadline = time.time() + 3.0
        prev_links_count = -1
        stable_polls = 0
        while time.time() < settle_deadline:
            total_visible_links = 0
            pending_loader = False
            for frame in [bill_page] + list(getattr(bill_page, "frames", [])):
                try:
                    st = frame.evaluate("""() => {
                        const links = document.querySelectorAll("a[onclick*='openDocumentOnClick'], a[href*='openSnctionViewWindow'], a[onclick*='openSnctionViewWindow']");
                        let visibleLinks = 0;
                        links.forEach(a => {
                            const cs = window.getComputedStyle ? window.getComputedStyle(a) : null;
                            if (cs && cs.display !== 'none' && cs.visibility !== 'hidden') visibleLinks++;
                        });
                        const stEl = document.getElementById('statusattachmentRnd');
                        const stTxt = stEl ? (stEl.innerText || '').toLowerCase() : '';
                        const stCs = stEl && window.getComputedStyle ? window.getComputedStyle(stEl) : null;
                        const loaderActive = !!(stEl && (!stCs || stCs.display !== 'none') && stTxt.includes('please wait'));
                        const t2 = document.getElementById('tcontent1');
                        const t2Cs = t2 && window.getComputedStyle ? window.getComputedStyle(t2) : null;
                        const t2Visible = !t2 || !t2Cs || t2Cs.display !== 'none';
                        return { visibleLinks, loaderActive, t2Visible };
                    }""")
                    if st:
                        total_visible_links += int(st.get("visibleLinks", 0) or 0)
                        if st.get("loaderActive") or not st.get("t2Visible"):
                            pending_loader = True
                except Exception:
                    pass
            if not pending_loader and total_visible_links == prev_links_count:
                stable_polls += 1
            else:
                stable_polls = 0
            prev_links_count = total_visible_links
            if not pending_loader and ((total_visible_links > 0 and stable_polls >= 1) or (settle_deadline - time.time()) < 2.2):
                break
            time.sleep(0.25)

    try:
        bill_page.emulate_media(media="screen")
    except Exception:
        pass

    try:
        _hide_ifmis_overlays_and_expand_tabs(bill_page)
        time.sleep(0.05)
        _, scroll_w, scroll_h = _read_page_dom_metrics(bill_page)
        pdf_opts = compute_tab_pdf_options(scroll_w, scroll_h)
        _print_page_to_pdf(bill_page, out_path, pdf_opts, pdf_ctx)
    finally:
        _restore_page_after_pdf(bill_page)
    if not validate_downloaded_file(out_path):
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except Exception:
            pass
        return False
    compress_pdf_file(out_path)
    return True


def verify_voucher_folder_complete(folder):
    """
    Verify an existing voucher folder with SUCCESS.marker has genuinely valid PDFs
    (not corrupt <2KB files, not IFMIS loading spinners, and not HelpDesk errors).
    If corrupt/spinner/error files are found, clean them and remove SUCCESS.marker.
    """
    success_marker = os.path.join(folder, "SUCCESS.marker")
    if not os.path.exists(success_marker):
        return False, "no_marker"

    mptc_pdf = os.path.join(folder, "Show_MPTC.pdf")
    bad_files = []
    if os.path.exists(mptc_pdf):
        if not validate_downloaded_file(mptc_pdf):
            bad_files.append(mptc_pdf)
    else:
        bad_files.append(mptc_pdf)

    try:
        for fn in os.listdir(folder):
            if fn.lower().startswith("sanction_order_") and fn.lower().endswith(".pdf"):
                sp = os.path.join(folder, fn)
                if not validate_downloaded_file(sp):
                    bad_files.append(sp)
    except Exception:
        pass

    if bad_files:
        for bf in bad_files:
            try:
                if os.path.exists(bf):
                    os.remove(bf)
            except Exception:
                pass
        try:
            os.remove(success_marker)
        except Exception:
            pass
        return False, f"invalid_artifacts: {[os.path.basename(x) for x in bad_files]}"
    return True, "ok"

def wait_and_get_locator(page, selector, timeout=30000, state="visible"):
    """Wait for selector across frames and return locator."""
    loc = get_locator_in_frames(page, selector)
    try:
        loc.first.wait_for(state=state, timeout=timeout)
    except Exception:
        pass
    return loc

def search_voucher(page, treasury, from_date, to_date, vou_no, mh="", log_cb=None, stop_event=None, ddo=None, fallback_treasury=None):
    """
    Search for a voucher on IFMIS voucher search page.
    Compatible with both rnd-toApprovedBillsTreasuryWise and viewAgVoucherDetails pages.
    """
    if stop_event and stop_event.is_set():
        return False

    setup_page_dialog_bypass(page)

    url_low = (page.url or "").lower()
    if "approvedbills" not in url_low and "viewagvoucherdetails" not in url_low:
        resilient_goto(page, "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise", log_cb, base_timeout=60000)

    # 1. Wait for and Select Treasury Dropdown (Strict Validation)
    try:
        page.wait_for_selector("#cmbTreasuryCodeName", state="visible", timeout=15000)
    except Exception:
        pass

    eff_tr = treasury
    if (not eff_tr or eff_tr == "ACD" or eff_tr not in TREASURY_MAP.values()):
        if ddo and len(str(ddo).strip()) >= 3 and str(ddo).strip()[:3].isdigit():
            eff_tr = str(ddo).strip()[:3]
        elif fallback_treasury:
            eff_tr = fallback_treasury
        elif eff_tr == "ACD":
            eff_tr = "050"

    tr_ok = False
    try:
        tr_selectors = ["#cmbTreasuryCodeName", "#treasuryCode", "select[name*='treasury' i]"]
        for sel in tr_selectors:
            if page.locator(sel).count() > 0 and page.locator(sel).first.is_visible():
                clean_id = sel.lstrip("#")
                tr_ok = select_dropdown(page, clean_id, eff_tr, log_cb=log_cb, ddo=ddo, fallback_code=fallback_treasury)
                if tr_ok:
                    break
    except Exception as e:
        if log_cb:
            log_cb(f"Notice selecting treasury: {e}", "warning")

    # Strict Validation: Mandatory Treasury must not remain '-- Select --'
    try:
        tr_val = page.locator("#cmbTreasuryCodeName").evaluate("el => el.value")
        if tr_val in ("-1", "", None):
            if log_cb:
                log_cb(f"❌ Mandatory Treasury Name is not selected (-- Select --). Cannot proceed with search.", "error")
            raise Exception(f"Treasury Code '{treasury}' (effective '{eff_tr}') not found or not selected in dropdown.")
    except Exception as tr_chk_err:
        if "not selected" in str(tr_chk_err) or "not found" in str(tr_chk_err):
            raise tr_chk_err

    # 2. Fill Dates
    try:
        if page.locator("#txtFrmBillDate").count() > 0:
            page.locator("#txtFrmBillDate").fill(str(from_date))
        elif page.locator("input[name*='FrmDate' i]").count() > 0:
            page.locator("input[name*='FrmDate' i]").first.fill(str(from_date))
    except Exception:
        pass

    try:
        if page.locator("#txtToBillDate").count() > 0:
            page.locator("#txtToBillDate").fill(str(to_date))
        elif page.locator("input[name*='ToDate' i]").count() > 0:
            page.locator("input[name*='ToDate' i]").first.fill(str(to_date))
    except Exception:
        pass

    # 3. Fill Major Head (if given)
    if mh:
        try:
            if page.locator("#txtMajorHead").count() > 0:
                page.locator("#txtMajorHead").fill(str(mh))
            elif page.locator("input[name*='MajorHead' i]").count() > 0:
                page.locator("input[name*='MajorHead' i]").first.fill(str(mh))
        except Exception:
            pass

    # 4. Fill Serial / Voucher Number (remove leading zeros for portal compatibility)
    v_clean = str(vou_no).strip().lstrip("0") or "0"
    try:
        if page.locator("#txtSerialNo").count() > 0:
            page.locator("#txtSerialNo").fill(v_clean)
        elif page.locator("#voucherNumber").count() > 0:
            page.locator("#voucherNumber").fill(v_clean)
        elif page.locator("input[name*='SerialNo' i]").count() > 0:
            page.locator("input[name*='SerialNo' i]").first.fill(v_clean)
        elif page.locator("input[name*='VoucherNo' i]").count() > 0:
            page.locator("input[name*='VoucherNo' i]").first.fill(v_clean)
    except Exception:
        pass

    if stop_event and stop_event.is_set():
        return False

    try:
        page.evaluate("() => { window._last_dialog_msg = null; }")
    except Exception:
        pass

    # 5. Click Search Button
    search_clicked = False
    for btn_sel in ["#btnSearch", "input[value*='Search' i]", "button:has-text('Search')"]:
        if page.locator(btn_sel).count() > 0 and page.locator(btn_sel).first.is_visible():
            page.locator(btn_sel).first.click()
            search_clicked = True
            break

    if not search_clicked:
        try:
            page.locator("#btnSearch").click()
        except Exception:
            pass

    try:
        page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    time.sleep(0.5)
    return True

def clean_folder_name(name):
    if not name: return "UNKNOWN"
    return "".join(c for c in str(name) if c.isalnum() or c in (" ", "_", "-", ".")).strip()

# --- Excel Parsers & Paybill Flattening (from parsers/excel_mapper.py and parsers/pdf_paybill.py) ---
def clean_amount_string(val):
    if val is None: return "0"
    val_str = str(val).strip()
    if not val_str: return "0"
    cleaned = re.sub(r'[^\d\.]', '', val_str)
    if not cleaned: return "0"
    try:
        val_float = float(cleaned)
        if val_float.is_integer():
            return str(int(val_float))
        return f"{val_float:.2f}".rstrip('0').rstrip('.')
    except Exception:
        return cleaned

def resolve_treasury_code(code, ddo=None):
    code = str(code or "").strip().upper()
    if code.endswith(".0"):
        code = code[:-2]

    # For compilation division codes like ACD, prefer DDO prefix if available
    if code in ("ACD", "", "NONE", "NULL") and ddo:
        ddo_clean = re.sub(r"[^\d]", "", str(ddo).strip())
        if len(ddo_clean) >= 3:
            pfx = ddo_clean[:3]
            if pfx in TREASURY_MAP.values() or any(pfx in v for v in TREASURY_IDS.values()):
                return pfx

    if not code:
        return ""

    if code in TREASURY_MAP:
        return TREASURY_MAP[code]
        
    for k, v in TREASURY_MAP.items():
        if code == v: return v
        try:
            if int(code) == int(v): return v
        except Exception: pass
            
    for k, v in TREASURY_IDS.items():
        if code in k.upper():
            parts = v.split("~")
            if len(parts) > 1: return parts[1].strip()
            return parts[0].strip()
            
    if code.isdigit():
        if len(code) == 2: return "0" + code
        elif len(code) == 1: return "00" + code
        return code

    # Search for embedded treasury digits e.g. "Treasury 510" or "TRY-050"
    m_num = re.search(r"\b(\d{1,4})\b", code)
    if m_num:
        num = m_num.group(1).zfill(3)
        for v in TREASURY_MAP.values():
            if v == num: return v
        for k, v in TREASURY_IDS.items():
            if f"~{num}~" in v or k.startswith(f"{num}-"):
                return num
        return num

    # Check DDO code prefix (e.g. 0500405006 -> 050)
    if ddo:
        ddo_clean = re.sub(r"[^\d]", "", str(ddo).strip())
        if len(ddo_clean) >= 3:
            pfx = ddo_clean[:3]
            if pfx in TREASURY_MAP.values() or any(pfx in v for v in TREASURY_IDS.values()):
                return pfx

    # AG MP Accounts Compilation Division fallback
    if code == "ACD":
        return "050"
        
    return code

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


def parse_excel_sheet(path, log_cb=None, sheet_name=None):
    msg = f"Opening Excel spreadsheet: {os.path.basename(path)}"
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)
    
    if path.lower().endswith(".csv"):
        import csv
        rows = []
        with open(path, mode='r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            for r in reader: rows.append(r)
        
        class MockCsvSheet:
            def __init__(self, csv_rows):
                self.rows = csv_rows
                self.max_row = len(csv_rows)
                self.max_column = max(len(r) for r in csv_rows) if csv_rows else 0
            def cell(self, row, column):
                class Cell:
                    def __init__(self, val): self.value = val
                r_idx = row - 1
                c_idx = column - 1
                val = None
                if 0 <= r_idx < len(self.rows) and 0 <= c_idx < len(self.rows[r_idx]):
                    val = self.rows[r_idx][c_idx]
                return Cell(val if val != '' else None)
            def iter_rows(self, min_row, values_only=True):
                return [tuple(v if v != '' else None for v in r) for r in self.rows[min_row-1:]]
        ws = MockCsvSheet(rows)
    elif path.lower().endswith(".xls"):
        import xlrd
        wb = xlrd.open_workbook(path)
        if sheet_name and sheet_name in wb.sheet_names():
            sheet = wb.sheet_by_name(sheet_name)
        else:
            sheet = wb.sheet_by_index(0)
        class MockXlrdSheet:
            def __init__(self, xlrd_sheet):
                self.sheet = xlrd_sheet
                self.max_row = xlrd_sheet.nrows
                self.max_column = xlrd_sheet.ncols
            def cell(self, row, column):
                class Cell:
                    def __init__(self, val): self.value = val
                r_idx = row - 1
                c_idx = column - 1
                val = self.sheet.cell_value(r_idx, c_idx) if (0 <= r_idx < self.sheet.nrows and 0 <= c_idx < self.sheet.ncols) else None
                return Cell(val if val != '' else None)
            def iter_rows(self, min_row, values_only=True):
                out = []
                for r in range(min_row-1, self.sheet.nrows):
                    out.append(tuple(self.sheet.cell_value(r, c) if self.sheet.cell_value(r, c) != '' else None for c in range(self.sheet.ncols)))
                return out
        ws = MockXlrdSheet(sheet)
    else:
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, keep_links=False)
        if sheet_name and sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
        else:
            ws = wb.active

    # Find header row
    col_map = {}
    found_headers = False
    for row_idx in range(1, 16):
        row_vals = [ws.cell(row=row_idx, column=c).value for c in range(1, min(ws.max_column + 1, 40))]
        if not any(row_vals): continue
        cmap = {}
        for c_idx, val in enumerate(row_vals):
            if val is None: continue
            val_clean = str(val).strip().lower()
            for key, header_list in DEFAULT_HEADER_MAPPINGS.items():
                clean_key = key.replace("header_", "")
                for h in header_list:
                    if h in val_clean:
                        # Prioritize non-vlc columns and exact matches over prefixed ones
                        if clean_key not in cmap:
                            cmap[clean_key] = c_idx
                        elif "vlc_" in str(row_vals[cmap[clean_key]]).lower() and "vlc_" not in val_clean:
                            cmap[clean_key] = c_idx
                        elif val_clean == h:  # exact match wins
                            cmap[clean_key] = c_idx
                        break
        matching_keys = [k for k in ['voucher', 'amount', 'treasury', 'mh', 'month', 'year', 'token', 'bill'] if k in cmap]
        if 'voucher' in cmap or len(matching_keys) >= 2:
            if 'voucher' not in cmap:
                if 'token' in cmap:
                    cmap['voucher'] = cmap['token']
                elif 'bill' in cmap:
                    cmap['voucher'] = cmap['bill']
            col_map = cmap
            header_row_idx = row_idx
            found_headers = True
            break

    if not found_headers:
        msg = "Could not automatically map Excel columns. Using default column order..."
        if log_cb: log_cb(msg, "warning")
        else: log_warning(msg)
        col_map = {'treasury': 0, 'mh': 1, 'voucher': 2, 'amount': 3, 'month': 4, 'year': 5}
        header_row_idx = 1

    # Pre-cache fallback treasury and output_dir from config or settings if available
    fallback_treasury = ""
    output_dir_cached = ""
    try:
        cfg_candidates = [
            os.path.join(os.path.dirname(path), "config.json"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
        ]
        for cp in cfg_candidates:
            if os.path.exists(cp):
                with open(cp, "r", encoding="utf-8") as cf:
                    cdata = json.load(cf)
                    tc = cdata.get("treasury") or cdata.get("treasury_code") or cdata.get("treasury_name")
                    if tc and not fallback_treasury:
                        fallback_treasury = resolve_treasury_code(tc)
                    od = cdata.get("output_dir")
                    if od and not output_dir_cached:
                        output_dir_cached = od
                    if fallback_treasury and output_dir_cached:
                        break
    except Exception:
        pass

    rows = []
    s_no_counter = 1
    header_row_vals = [ws.cell(row=header_row_idx, column=c).value for c in range(1, min(ws.max_column + 1, 40))]

    for row in list(ws.iter_rows(min_row=header_row_idx + 1, values_only=True)):
        if not any(val is not None for val in row): continue
        row_data = {}
        
        # Check if the voucher cell matches the composite format (e.g., "270/4700/092025-26/0003")
        v_idx = col_map.get('voucher')
        raw_v_val = ""
        if v_idx is not None and v_idx < len(row) and row[v_idx] is not None:
            raw_v_val = str(row[v_idx]).strip()
            
        pattern = r"^(\d+)/(\d+)/(\d{6}-\d{2})/(\d+)$"
        multi_pattern = re.compile(r"(\d{3})\s*/\s*(\d{4})\s*/\s*(\d{6}-\d{2})\s*/\s*(\d+)")

        match = re.match(pattern, raw_v_val)
        if not match:
            # Check if raw_v_val contains multiple comma/semicolon-separated vouchers
            all_comp_matches = multi_pattern.findall(raw_v_val)
            if len(all_comp_matches) > 1:
                for idx_m, m_tup in enumerate(all_comp_matches):
                    t_c, mh_c, my_c, v_c = m_tup
                    m_sub = int(my_c[:2])
                    y1 = int(my_c[2:].split("-")[0])
                    yr_sub = y1 if (4 <= m_sub <= 12) else (y1 + 1)
                    sub_row = {
                        'treasury': resolve_treasury_code(t_c),
                        'mh': mh_c,
                        'voucher': v_c.lstrip('0') or "0",
                        'month': m_sub,
                        'year': yr_sub,
                        'voucher_raw': f"{t_c}/{mh_c}/{my_c}/{v_c}",
                        's_no': str(s_no_counter),
                        'folder_name': f"{s_no_counter}_{t_c}_{mh_c}_{my_c}_{v_c}"
                    }
                    s_no_counter += 1
                    for key in ['amount', 'ddo']:
                        idx = col_map.get(key)
                        if idx is not None and idx < len(row) and row[idx] is not None:
                            val = str(row[idx]).strip()
                            sub_row[key] = clean_amount_string(val) if key == 'amount' else val
                        else:
                            sub_row[key] = "0" if key == 'amount' else ""
                    rows.append(sub_row)
                continue
        if not match:
            # Check all other columns in this row for the composite voucher pattern
            for c_i, c_val in enumerate(row):
                if c_val:
                    c_str = str(c_val).strip()
                    m_multi = multi_pattern.findall(c_str)
                    if len(m_multi) > 1:
                        raw_v_val = c_str
                        break
                    m_cand = re.match(pattern, c_str)
                    if m_cand:
                        raw_v_val = c_str
                        match = m_cand
                        col_map['voucher'] = c_i
                        break
            if len(multi_pattern.findall(raw_v_val)) > 1:
                all_comp_matches = multi_pattern.findall(raw_v_val)
                for idx_m, m_tup in enumerate(all_comp_matches):
                    t_c, mh_c, my_c, v_c = m_tup
                    m_sub = int(my_c[:2])
                    y1 = int(my_c[2:].split("-")[0])
                    yr_sub = y1 if (4 <= m_sub <= 12) else (y1 + 1)
                    sub_row = {
                        'treasury': resolve_treasury_code(t_c),
                        'mh': mh_c,
                        'voucher': v_c.lstrip('0') or "0",
                        'month': m_sub,
                        'year': yr_sub,
                        'voucher_raw': f"{t_c}/{mh_c}/{my_c}/{v_c}",
                        's_no': str(s_no_counter),
                        'folder_name': f"{s_no_counter}_{t_c}_{mh_c}_{my_c}_{v_c}"
                    }
                    s_no_counter += 1
                    for key in ['amount', 'ddo']:
                        idx = col_map.get(key)
                        if idx is not None and idx < len(row) and row[idx] is not None:
                            val = str(row[idx]).strip()
                            sub_row[key] = clean_amount_string(val) if key == 'amount' else val
                        else:
                            sub_row[key] = "0" if key == 'amount' else ""
                    rows.append(sub_row)
                continue
        
        if match:
            t_code = match.group(1)
            mh_val = match.group(2)
            my_val = match.group(3) # e.g. "092025-26"
            v_val  = match.group(4) # e.g. "0003"
            
            # Month
            m_val = int(my_val[:2])
            
            # Year part (financial year "2025-26")
            year_part = my_val[2:]
            y1_str = year_part.split("-")[0]
            y1 = int(y1_str) # 2025
            if 4 <= m_val <= 12:
                yr_val = y1
            else:
                yr_val = y1 + 1
                
            row_data['treasury'] = resolve_treasury_code(t_code)
            row_data['mh'] = mh_val
            row_data['voucher'] = v_val.lstrip('0') if v_val.lstrip('0') else "0"
            row_data['month'] = m_val
            row_data['year'] = yr_val
            row_data['voucher_raw'] = raw_v_val
            
            # Extract remaining columns
            for key in ['amount', 'ddo']:
                idx = col_map.get(key)
                if idx is not None and idx < len(row) and row[idx] is not None:
                    val = str(row[idx]).strip()
                    if key == 'amount':
                        row_data[key] = clean_amount_string(val)
                    else:
                        row_data[key] = val
                else:
                    if key == 'amount': row_data[key] = "0"
                    else: row_data[key] = ""
        else:
            # Standard parsing fallback
            for key in ['treasury', 'mh', 'voucher', 'amount', 'month', 'year', 'ddo']:
                idx = col_map.get(key)
                if idx is not None and idx < len(row) and row[idx] is not None:
                    val = str(row[idx]).strip()
                    if key == 'treasury':
                        row_data[key] = resolve_treasury_code(val)
                    elif key == 'voucher':
                        v_str = val.split(".")[0]
                        row_data[key] = v_str.lstrip('0') if v_str else "0"
                    elif key == 'amount':
                        row_data[key] = clean_amount_string(val)
                    elif key in ('month', 'year'):
                        try:
                            row_data[key] = int(val.split(".")[0])
                        except Exception:
                            # Try parsing as full date string (like "25/02/2025")
                            parsed_dt = None
                            for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%Y"):
                                try:
                                    parsed_dt = datetime.datetime.strptime(val, fmt)
                                    break
                                except Exception:
                                    pass
                            if parsed_dt:
                                row_data[key] = parsed_dt.month if key == 'month' else parsed_dt.year
                            else:
                                row_data[key] = datetime.datetime.now().month if key == 'month' else datetime.datetime.now().year
                    else:
                        row_data[key] = val
                else:
                    if key == 'amount': row_data[key] = "0"
                    elif key in ('month', 'year'): row_data[key] = datetime.datetime.now().month if key == 'month' else datetime.datetime.now().year
                    else: row_data[key] = ""
            
            # Smart fallback for treasury: check DDO prefix (10 digits starting with 3-digit treasury) or ACD
            cur_tr = str(row_data.get('treasury') or '').strip().upper()
            ddo_str = str(row_data.get('ddo') or '').strip()
            if not cur_tr or cur_tr == 'ACD' or cur_tr not in TREASURY_MAP.values():
                ddo_clean = re.sub(r"[^\d]", "", ddo_str)
                if len(ddo_clean) >= 3 and (ddo_clean[:3] in TREASURY_MAP.values() or any(ddo_clean[:3] in v for v in TREASURY_IDS.values())):
                    row_data['treasury'] = ddo_clean[:3]
                elif cur_tr == 'ACD':
                    row_data['treasury'] = '050'
                elif fallback_treasury:
                    row_data['treasury'] = fallback_treasury

            # Fallback for mh if not found in mapped column
            if not row_data.get('mh'):
                for c_i, h_val in enumerate(header_row_vals):
                    if h_val and any(x in str(h_val).lower() for x in ['mhcd', 'major_head', 'major head', 'mh']):
                        if c_i < len(row) and row[c_i] is not None and str(row[c_i]).strip():
                            row_data['mh'] = str(row[c_i]).strip().split('.')[0]
                            break
        
        # Resolve sr.no. (srno)
        sr_idx = col_map.get('srno')
        sr_val = ""
        if sr_idx is not None and sr_idx < len(row) and row[sr_idx] is not None:
            sr_val = str(row[sr_idx]).strip().split(".")[0]
        if not sr_val:
            sr_val = str(s_no_counter)
            
        row_data['s_no'] = sr_val
        s_no_counter += 1
        
        if match:
            # Check if an existing folder for this sr_val and voucher already exists on disk (e.g. from E-Payment downloader like '2226689_0051')
            existing_f = None
            v_val_pad = f"{int(v_val):04d}" if str(v_val).isdigit() else str(v_val)
            v_val_unpad = str(v_val).lstrip("0") or "0"
            sr_prefix = f"{sr_val}_"

            if output_dir_cached and os.path.exists(output_dir_cached):
                try:
                    for itm in os.listdir(output_dir_cached):
                        if itm.startswith(sr_prefix) and os.path.isdir(os.path.join(output_dir_cached, itm)):
                            rem = itm[len(sr_prefix):].lower()
                            rem_vch = extract_voucher_token(rem)
                            if rem in (v_val_pad.lower(), v_val_unpad.lower()) or rem_vch == v_val_unpad.lower():
                                existing_f = itm
                                break
                except Exception:
                    pass

            if existing_f:
                row_data['folder_name'] = existing_f
            else:
                # Composite folder name format: sr.no._voucher number (with slashes as underscores)
                row_data['folder_name'] = f"{sr_val}_{raw_v_val.replace('/', '_')}"
        else:
            # Standard parsing fallback folder name format
            m_lbl = f"{int(row_data['month']):02d}_{int(row_data['year'])}"
            clean_tr = clean_folder_name(row_data['treasury'])
            clean_vch = clean_folder_name(row_data['voucher'])
            clean_amt = clean_folder_name(row_data['amount'])
            folder_parts = [sr_val, clean_tr, row_data['mh'], m_lbl, clean_vch]
            row_data['folder_name'] = "_".join(folder_parts)
        if not match:
            # If voucher was not found from mapped column, search row for a candidate numeric voucher
            if not row_data.get('voucher') or str(row_data.get('voucher')).strip() in ('0', '', 'None', 'nan'):
                for c_i, c_val in enumerate(row):
                    if c_val is not None:
                        c_s = str(c_val).strip().split(".")[0]
                        if c_s.isdigit() and 1 <= len(c_s) <= 7:
                            int_v = int(c_s)
                            if int_v > 0 and int_v != row_data.get('month') and int_v != row_data.get('year'):
                                row_data['voucher'] = str(int_v)
                                break

        # Check if voucher is valid
        v_ok = bool(row_data.get('voucher') and str(row_data.get('voucher')).strip() not in ("", "0", "None", "nan"))
        if v_ok:
            if not row_data.get('treasury'):
                row_data['treasury'] = fallback_treasury or "050"
            if not row_data.get('mh'):
                for c_val in row:
                    c_str = str(c_val).strip().split('.')[0] if c_val is not None else ""
                    if re.match(r"^[2-8]\d{3}$", c_str):
                        row_data['mh'] = c_str
                        break
                if not row_data.get('mh'):
                    row_data['mh'] = "2055"
            if not match:
                m_lbl = f"{int(row_data['month']):02d}_{int(row_data['year'])}"
                clean_tr = clean_folder_name(row_data['treasury'])
                clean_vch = clean_folder_name(row_data['voucher'])
                clean_amt = clean_folder_name(row_data['amount'])
                folder_parts = [sr_val, clean_tr, row_data['mh'], m_lbl, clean_vch]
                row_data['folder_name'] = "_".join(folder_parts)
            rows.append(row_data)
            
    msg = f"Parsed {len(rows)} voucher records from Excel sheet."
    if log_cb: log_cb(msg, "success")
    else: log_success(msg)
    try:
        if 'wb' in locals() and wb is not None:
            if hasattr(wb, 'close'): wb.close()
            elif hasattr(wb, 'release_resources'): wb.release_resources()
    except Exception:
        pass
    return rows

def read_paybill_as_df(file_path):
    try:
        df_list = pd.read_html(file_path)
        if df_list: return df_list[0]
    except Exception: pass
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if "<table" in content.lower() or "<html" in content.lower():
            soup = BeautifulSoup(content, "html.parser")
            tables = soup.find_all("table")
            if tables:
                table = tables[0]
                rows = table.find_all("tr")
                grid = {}
                max_r = 0
                max_c = 0
                for r_idx, row in enumerate(rows):
                    c_idx = 0
                    cells = row.find_all(["td", "th"])
                    for cell in cells:
                        colspan = int(cell.get("colspan", 1))
                        rowspan = int(cell.get("rowspan", 1))
                        while (r_idx, c_idx) in grid: c_idx += 1
                        val = cell.get_text().strip()
                        for dr in range(rowspan):
                            for dc in range(colspan):
                                grid[(r_idx + dr, c_idx + dc)] = val
                        c_idx += colspan
                        max_c = max(max_c, c_idx)
                    max_r = max(max_r, r_idx + 1)
                data = [[grid.get((r, c), "") for c in range(max_c)] for r in range(max_r)]
                return pd.DataFrame(data)
    except Exception: pass
    try: return pd.read_excel(file_path)
    except Exception:
        try: return pd.read_excel(file_path, engine="openpyxl")
        except Exception: return pd.read_excel(file_path, engine="xlrd")

def clean_and_save_flat_paybill(xls_path, output_xlsx_path, year, month, vou, treasury, mh, log_cb=None):
    try:
        df = read_paybill_as_df(xls_path)
        meta_text = " " + " ".join([str(val) for r in range(min(10, len(df))) for val in df.iloc[r].dropna()])
        ddo_code_match = re.search(r'DDO\s*Code\s*:\s*(\w+)', meta_text, re.IGNORECASE)
        ddo_name_match = re.search(r'DDO\s*Name\s*:\s*([^\n\r\|]+)', meta_text, re.IGNORECASE)
        bill_id_match = re.search(r'Bill\s*Id\s*:\s*(\w+)', meta_text, re.IGNORECASE)
        
        ddo_code = ddo_code_match.group(1).strip() if ddo_code_match else ""
        ddo_name = ddo_name_match.group(1).strip() if ddo_name_match else "UNKNOWN DDO NAME"
        bill_id = bill_id_match.group(1).strip() if bill_id_match else "0"
        
        if not ddo_code:
            m = re.search(r'PayBill_(\d+)', os.path.basename(xls_path), re.IGNORECASE)
            ddo_code = m.group(1) if m else "UNKNOWN"
            
        bill_type = "Paybill"
        if "nps" in meta_text.lower(): bill_type = "MP State-NPS Paybill"
        elif "gpf" in meta_text.lower(): bill_type = "GPF Paybill"
        
        months_map = {1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June", 
                      7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December"}
        month_str = months_map.get(int(month), str(month))
        
        header_idx = -1
        for r in range(len(df)):
            row_str = " ".join([str(val) for val in df.iloc[r].dropna()])
            if "Employee Name" in row_str and "PAYMENT" in row_str:
                header_idx = r
                break
        if header_idx == -1: return False
        
        subheader_idx = header_idx + 1
        primary_headers = df.iloc[header_idx]
        sub_headers = df.iloc[subheader_idx]
        
        col_mapping = {}
        for c in range(df.shape[1]):
            p_val = str(primary_headers.iloc[c]) if pd.notna(primary_headers.iloc[c]) else ""
            s_val = str(sub_headers.iloc[c]) if pd.notna(sub_headers.iloc[c]) else ""
            header_to_parse = s_val if s_val else p_val
            header_to_parse = re.sub(r'[Aa]/[Cc]\b', 'Account', header_to_parse.strip())
            tokens = re.split(r'[/|\n]+', header_to_parse)
            col_mapping[c] = [t.strip() for t in tokens if t.strip() and t.strip() not in ["PAYMENT", "A.G. DEDUCTION", "TRS. DEDUCTION"]]
            
        employees = []
        current_pay_scale = ""
        for r in range(subheader_idx + 1, len(df)):
            row_vals = df.iloc[r]
            col0 = str(row_vals.iloc[0]).strip()
            if "PAY SCALE" in col0:
                current_pay_scale = col0
                continue
            is_emp_row = False
            sr_no_val = 0
            try:
                sr_no_val = int(float(col0))
                is_emp_row = True
            except Exception: pass
            if not is_emp_row: continue
            
            emp_data = {
                "sr_no": sr_no_val, "pay_scale": current_pay_scale, "employee_name": "UNKNOWN",
                "employee_code": "UNKNOWN", "designation": "", "gpf_pran": "", "bank_ac": "", "days_paid": "0",
                "basic_pay": 0, "da": 0, "grade_pay": 0, "allowances": {}, "deductions": {},
                "total_treasury_deduction": 0, "total_ag_deduction": 0, "total_deductions": 0,
                "gross_salary": 0, "net_salary": 0
            }
            
            for c in range(df.shape[1]):
                if c not in col_mapping: continue
                cell_val = str(row_vals.iloc[c]).strip() if pd.notna(row_vals.iloc[c]) else ""
                sub_keys = col_mapping[c]
                cell_tokens = [t.strip() for t in cell_val.split('\n')]
                p_val = str(primary_headers.iloc[c]).upper() if pd.notna(primary_headers.iloc[c]) else ""
                
                if c == 1 or "EMPLOYEE NAME" in p_val:
                    emp_data["employee_name"] = cell_tokens[0] if len(cell_tokens) > 0 else "UNKNOWN"
                    emp_data["employee_code"] = cell_tokens[1] if len(cell_tokens) > 1 else "UNKNOWN"
                    emp_data["designation"] = cell_tokens[2] if len(cell_tokens) > 2 else ""
                    emp_data["gpf_pran"] = cell_tokens[3] if len(cell_tokens) > 3 else ""
                    emp_data["bank_ac"] = cell_tokens[4] if len(cell_tokens) > 4 else ""
                    days = cell_tokens[5] if len(cell_tokens) > 5 else "0"
                    emp_data["days_paid"] = days[1:-1] if (days.startswith("(") and days.endswith(")")) else (days if days != "(-)" else "0")
                    continue
                
                for idx, key in enumerate(sub_keys):
                    val_str = cell_tokens[idx] if idx < len(cell_tokens) else "0"
                    
                    def clean_num(v):
                        try:
                            s = str(v).strip().replace(',', '')
                            if not s or s == '-' or s == '(-)' or s.upper() == 'NAN': return 0
                            return int(round(float(s)))
                        except ValueError: return 0
                    
                    numeric_val = clean_num(val_str)
                    safe_key = key.strip().upper()
                    norm_key = re.sub(r'[^A-Z0-9]', '', safe_key.replace(" ", ""))
                    
                    is_base = False
                    if 'BASICPAY' in norm_key or norm_key == 'BP':
                        emp_data["basic_pay"] = numeric_val
                        is_base = True
                    elif norm_key == 'DA' or 'DEARNESS' in norm_key:
                        emp_data["da"] = numeric_val
                        is_base = True
                    elif 'GRADEPAY' in norm_key or norm_key == 'GP':
                        emp_data["grade_pay"] = numeric_val
                        is_base = True
                    elif 'GROSS' in norm_key:
                        emp_data["gross_salary"] = numeric_val
                        is_base = True
                    elif 'TOTALAGDED' in norm_key or 'AGDED' in norm_key:
                        emp_data["total_ag_deduction"] = numeric_val
                        is_base = True
                    elif any(k in norm_key for k in ['TOTALTREASURY', 'TOTALTRSDED', 'TREASURYDED', 'TRSDED']):
                        emp_data["total_treasury_deduction"] = numeric_val
                        is_base = True
                    elif 'TOTALDEDUCTION' in norm_key or 'TOTDED' in norm_key:
                        emp_data["total_deductions"] = numeric_val
                        is_base = True
                    elif 'NETSALARY' in norm_key or 'NETPAY' in norm_key or 'NETAMT' in norm_key:
                        emp_data["net_salary"] = numeric_val
                        is_base = True
                        
                    if not is_base:
                        if "DEDUCTION" in p_val or "DED" in p_val:
                            emp_data["deductions"][safe_key] = numeric_val
                        else:
                            emp_data["allowances"][safe_key] = numeric_val
                            
            if emp_data["employee_name"].upper().strip() in ("EMPLOYEE NAME", "EMPLOYEE CODE"): continue
            employees.append(emp_data)
            
        if employees:
            all_allows = sorted(list(set(k for emp in employees for k in emp['allowances'].keys())))
            all_deds = sorted(list(set(k for emp in employees for k in emp['deductions'].keys())))
            flat_rows = []
            for emp in employees:
                tot_ded = emp["total_deductions"] if emp["total_deductions"] > 0 else (emp["total_treasury_deduction"] + emp["total_ag_deduction"])
                gross = emp["gross_salary"] if emp["gross_salary"] > 0 else (emp["basic_pay"] + emp["da"] + emp["grade_pay"] + sum(emp["allowances"].values()))
                net = emp["net_salary"] if emp["net_salary"] > 0 else (gross - tot_ded)
                
                row = {
                    "Sr No": emp["sr_no"], "Employee Code": emp["employee_code"], "Employee Name": emp["employee_name"],
                    "Designation": emp["designation"], "GPF/PRAN A/c": emp["gpf_pran"], "Bank A/c No": emp["bank_ac"],
                    "Days Paid": emp["days_paid"], "Basic Pay": emp["basic_pay"], "D.A.": emp["da"],
                    "D.A. % of Basic": f"{emp['da'] / emp['basic_pay'] * 100:.1f}%" if emp['basic_pay'] > 0 else "0.0%",
                    "Grade Pay": emp["grade_pay"]
                }
                for allow in all_allows:
                    val = emp["allowances"].get(allow, 0)
                    row[f"Allow: {allow}"] = val
                    row[f"Allow: {allow} % of Basic"] = f"{val / emp['basic_pay'] * 100:.1f}%" if emp['basic_pay'] > 0 else "0.0%"
                row["Gross Salary"] = gross
                for ded in all_deds: row[f"Ded: {ded}"] = emp["deductions"].get(ded, 0)
                row["Total Treasury Deduction"] = emp["total_treasury_deduction"]
                row["Total A.G. Deduction"] = emp["total_ag_deduction"]
                row["Total Deductions"] = tot_ded
                row["Net Salary"] = net
                row["Bill Type"] = bill_type
                row["Month"] = month_str
                row["Year"] = int(year)
                row["Pay Scale"] = emp["pay_scale"]
                row["DDO Code"] = ddo_code
                row["DDO Name"] = ddo_name
                row["Bill ID"] = bill_id
                row["Voucher No"] = vou
                row["Treasury"] = treasury
                row["Major Head"] = mh
                flat_rows.append(row)
                
            flat_df = pd.DataFrame(flat_rows)
            flat_df.drop_duplicates(inplace=True)
            flat_df.to_excel(output_xlsx_path, index=False)
            msg = f"Cleaned flat Paybill spreadsheet saved: {os.path.basename(output_xlsx_path)}"
            if log_cb: log_cb(msg, "success")
            else: log_success(msg)
            return True
        return False
    except Exception as e:
        msg = f"Failed to clean Paybill: {e}"
        if log_cb: log_cb(msg, "error")
        else: log_error(msg)
        return False

# --- Portal Login Flow (CAPTCHA Auto-solver & manual terminal fallback) ---
def read_captcha_from_page(page, log_cb=None):
    try:
        # Wait up to 30 seconds for window.code to generate (just like n5.py)
        page.wait_for_function("window.code && window.code.length >= 5", timeout=30000)
        code = page.evaluate("() => window.code")
        if code:
            msg = f"Captcha successfully read: {code}"
            if log_cb: log_cb(msg, "success")
            else: log_success(msg)
            return code
    except Exception as e:
        msg = f"Warning: Failed to auto-bypass captcha: {e}"
        if log_cb: log_cb(msg, "warning")
        else: log_warning(msg)
    return None

def _clear_ifmis_lock(target_page, log_cb=None):
    """Force-clear IFMIS portal single-session lock across all 3 logout endpoints and reload login.jsp."""
    msg = "🧹 Executing instant forced server logout to release portal lock..."
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)
    try:
        for l_url in (
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=removeSessionIdFromMap",
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=logout",
            "https://ifmisprod.mptreasury.gov.in/IFMS/j_spring_security_logout",
        ):
            try:
                target_page.goto(l_url, timeout=10000, wait_until="domcontentloaded")
                time.sleep(0.4)
            except Exception:
                pass
        target_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp", timeout=15000, wait_until="domcontentloaded")
        time.sleep(0.8)
    except Exception:
        pass


def _wait_out_portal_lock(stop_event=None, wait_seconds=20.0, elapsed_s=0.0, max_wait_s=340.0, log_cb=None):
    """Wait in cancellable 0.5s steps while IFMIS auto-releases a 5-minute server user lock."""
    try:
        from services.voucher_session_manager import session_manager
        session_manager._set_status("reauthenticating", f"Waiting for IFMIS 5-min user lock release ({int(elapsed_s)}s/{int(max_wait_s)}s)")
    except Exception:
        pass
    msg = (
        f"⏳ IFMIS session lock still active ('User is already Logged-in'; portal auto-clears locks in ~5 min). "
        f"Waiting {int(wait_seconds)}s before retry (elapsed {int(elapsed_s)}s / {int(max_wait_s)}s)..."
    )
    if log_cb: log_cb(msg, "warning")
    else: log_warning(msg)
    end_at = time.time() + float(wait_seconds)
    while time.time() < end_at:
        if stop_event and stop_event.is_set():
            return False
        time.sleep(0.5)
    return True


def login_portal(page, username, password, log_cb=None, stop_event=None):
    # 1. Fast check if browser already has an active, authenticated IFMIS session
    msg = "Checking for existing active IFMIS portal session..."
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)

    try:
        page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358", wait_until="domcontentloaded", timeout=12000)
        time.sleep(0.8)
        curr_url = page.url.lower()
        body_text = page.inner_text("body").lower() if page.locator("body").count() > 0 else ""

        # If redirected to OTP 2FA page during session check, attempt bypass immediately
        if "getuseridforotp" in curr_url or page.locator("#otpSpace, #txtOTP").count() > 0 or "second factor authentication" in body_text:
            msg = "🔑 OTP 2FA page detected during session check! Bypassing OTP page automatically..."
            if log_cb: log_cb(msg, "info")
            else: log_info(msg)
            try:
                page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage", timeout=20000, wait_until="domcontentloaded")
                time.sleep(1.0)
                page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358", timeout=20000, wait_until="domcontentloaded")
                time.sleep(0.8)
                curr_url = page.url.lower()
                body_text = page.inner_text("body").lower() if page.locator("body").count() > 0 else ""
            except Exception:
                pass

        is_valid_dashboard = (
            ("rnd-toapprovedbillstreasurywise" in curr_url or "elementid=10072358" in curr_url or "gethomepage" in curr_url) and
            "login.jsp" not in curr_url and
            "getuseridforotp" not in curr_url and
            "actionflag=logout" not in curr_url and
            "j_username" not in body_text and
            "user is already" not in body_text and
            "second factor authentication" not in body_text and
            page.locator("#otpSpace, #txtOTP").count() == 0
        )
        if is_valid_dashboard:
            msg = "Dashboard & Active Session detected! Reusing existing session without re-login."
            if log_cb: log_cb(msg, "success")
            else: log_success(msg)
            return page
    except Exception:
        pass

    msg = "Navigating to IFMIS portal landing page..."
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)

    page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/", wait_until="domcontentloaded", timeout=120000)

    # Check if already logged in (never treat OTP page as logged in!)
    try:
        p_url = page.url.lower()
        p_body = page.inner_text("body").lower() if page.locator("body").count() > 0 else ""
        if (
            "ifms.htm" in p_url and
            "login.jsp" not in p_url and
            "getuseridforotp" not in p_url and
            "second factor authentication" not in p_body and
            page.locator("#otpSpace, #txtOTP").count() == 0
        ):
            msg = "Dashboard detected! Already logged in."
            if log_cb: log_cb(msg, "success")
            else: log_success(msg)
            return page
    except Exception: pass

    # Check for login popup or iframe redirection
    login_page = None
    for _ in range(120):
        if stop_event and stop_event.is_set(): return None
        for context_page in page.context.pages:
            try:
                if context_page.locator("input[name='j_username']").count() > 0:
                    login_page = context_page
                    break
            except Exception: pass
        if login_page: break
        time.sleep(1)

    if not login_page:
        login_page = page

    # Check lock message & auto-clear if locked
    try:
        body_text = login_page.inner_text("body").lower()
        if "user is already logged-in" in body_text or "already logged" in body_text or "always make proper logout" in body_text:
            msg = "Active session lock warning detected! Portal says: 'User is already Logged-in'."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)

            # Test direct portal access in case session is actually active
            try:
                login_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise", timeout=12000, wait_until="domcontentloaded")
                time.sleep(0.8)
                if "ifms.htm" in login_page.url.lower() and "login.jsp" not in login_page.url.lower():
                    msg = "✅ Active server session verified! Bypassing login & reusing existing session."
                    if log_cb: log_cb(msg, "success")
                    else: log_success(msg)
                    return login_page
            except Exception:
                pass

            # Force server logout to clear zombie lock
            _clear_ifmis_lock(login_page, log_cb=log_cb)
    except Exception: pass

    def _fill_login_creds(pg):
        ub = pg.locator("input[name='j_username']")
        ub.wait_for(state="visible", timeout=120000)
        ub.fill(username)
        pb = pg.locator("input[name='j_password']")
        pb.wait_for(state="visible", timeout=120000)
        pb.fill(password)

    # Enter credentials
    _fill_login_creds(login_page)
    
    # Auto-solve captcha (auto-waits out up to 5m40s server lock if 'User is already Logged-in' persists)
    captcha_solved = False
    non_lock_attempt = 0
    lock_wait_start = None
    max_lock_wait_s = 340.0
    while non_lock_attempt < 3:
        if stop_event and stop_event.is_set(): return None
        if login_page.locator("input[name='j_username']").count() > 0:
            try:
                if not (login_page.locator("input[name='j_username']").input_value() or "").strip():
                    _fill_login_creds(login_page)
            except Exception:
                pass
        captcha_val = read_captcha_from_page(login_page, log_cb)
        captcha_input = login_page.locator("input[name='cpatchaTextBox'], input[id='cpatchaTextBox']").first
        hit_lock = False
        
        if captcha_val:
            captcha_input.fill(captcha_val)
            try:
                captcha_input.dispatch_event("keyup")
            except Exception: pass
            msg = f"Submitting solved CAPTCHA attempt {non_lock_attempt + 1}/3..."
            if log_cb: log_cb(msg, "info")
            else: log_info(msg)
            
            login_page.evaluate("""() => {
                const btn = document.getElementById('bnSub');
                if (btn) btn.disabled = false;
                if (typeof startLogin === 'function') startLogin();
                else if (btn) btn.click();
            }""")
            
            # Poll status for up to 30 seconds (60 iterations * 0.5s), catching lock/CAPTCHA rejections immediately
            for _ in range(60):
                if stop_event and stop_event.is_set(): return None
                time.sleep(0.5)
                
                # Check if we have transitioned to the OTP page or dashboard
                current_url = (login_page.url or "").lower()
                is_otp_or_dashboard = (
                    "otp" in current_url or 
                    "getuseridforotp" in current_url or 
                    "ifms.htm" in current_url or
                    login_page.locator("input[name*='otp'], #txtOTP").count() > 0
                )
                if is_otp_or_dashboard and "logout" not in current_url:
                    captcha_solved = True
                    break

                try:
                    post_body = (login_page.inner_text("body") or "").lower() if login_page.locator("body").count() > 0 else ""
                except Exception:
                    post_body = ""

                if "user is already logged" in post_body or "already logged-in" in post_body or "already logged in" in post_body or "always make proper logout" in post_body:
                    lock_msg = "⚡ Portal session lock detected after submit ('User is already Logged-in'). Clearing lock & retrying..."
                    if log_cb: log_cb(lock_msg, "warning")
                    else: log_warning(lock_msg)
                    _clear_ifmis_lock(login_page, log_cb=log_cb)
                    hit_lock = True
                    break

                if "invalid captcha" in post_body or "incorrect captcha" in post_body or "invalid user" in post_body:
                    rej_msg = "⚠️ Portal rejected CAPTCHA or credentials on login page. Retrying..."
                    if log_cb: log_cb(rej_msg, "warning")
                    else: log_warning(rej_msg)
                    break

            if captcha_solved: break
            if hit_lock:
                if lock_wait_start is None:
                    lock_wait_start = time.time()
                else:
                    elapsed_lock = time.time() - lock_wait_start
                    if elapsed_lock < max_lock_wait_s:
                        if not _wait_out_portal_lock(stop_event=stop_event, wait_seconds=20.0, elapsed_s=elapsed_lock, max_wait_s=max_lock_wait_s, log_cb=log_cb):
                            return None
                        _clear_ifmis_lock(login_page, log_cb=log_cb)
                    else:
                        non_lock_attempt += 1
                try:
                    _fill_login_creds(login_page)
                except Exception:
                    pass
                continue
            non_lock_attempt += 1
            msg = "CAPTCHA / login attempt did not reach dashboard. Retrying..."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            time.sleep(1)
        else:
            non_lock_attempt += 1
            msg = f"Could not read CAPTCHA automatically on attempt {non_lock_attempt}/3."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            time.sleep(1)

    if not captcha_solved:
        msg = "Auto-solving failed. Please enter the CAPTCHA code manually in the browser window..."
        if log_cb: log_cb(msg, "warning")
        else: log_warning(msg)
        try:
            captcha_input = login_page.locator("input[name='cpatchaTextBox'], input[id='cpatchaTextBox']").first
            captcha_input.click()
            captcha_input.focus()
        except Exception: pass

    # Wait for OTP or direct dashboard
    msg = "Awaiting CAPTCHA submission and OTP bypass..."
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)
    
    while True:
        if stop_event and stop_event.is_set(): return None
        try:
            for cp in page.context.pages:
                if cp.is_closed():
                    continue
                cp_url = (cp.url or "").lower()
                cp_body = cp.inner_text("body").lower() if cp.locator("body").count() > 0 else ""

                # 1. Check if landed on the OTP / 2FA page
                is_otp = (
                    "getuseridforotp" in cp_url or 
                    "actionflag=getuseridforotp" in cp_url or
                    cp.locator("#otpSpace, #txtOTP, input[name*='otp' i]").count() > 0 or
                    "second factor authentication" in (cp.title() or "").lower() or
                    "second factor authentication" in cp_body or
                    "one time password" in cp_body
                )

                if is_otp:
                    msg = "🔑 Auth cookies secured! Bypassing OTP page automatically..."
                    if log_cb: log_cb(msg, "success")
                    else: log_success(msg)

                    # Bypass OTP by navigating directly to main dashboard and Approved Bills portal
                    try:
                        cp.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage", timeout=25000, wait_until="domcontentloaded")
                        time.sleep(1.0)
                    except Exception:
                        pass

                    try:
                        cp.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358", timeout=25000, wait_until="domcontentloaded")
                        time.sleep(0.8)
                    except Exception:
                        pass

                    msg = "✅ Login successfully completed! Reached Approved Bills portal (OTP bypassed)."
                    if log_cb: log_cb(msg, "success")
                    else: log_success(msg)
                    return cp

                # 2. Check if logged in directly (dashboard reached without OTP prompt)
                if (
                    "ifms.htm" in cp_url and 
                    "login.jsp" not in cp_url and 
                    "getuseridforotp" not in cp_url and 
                    "actionflag=logout" not in cp_url and
                    "second factor authentication" not in cp_body and
                    cp.locator("#otpSpace, #txtOTP").count() == 0
                ):
                    msg = "✅ Login successfully completed! Taking over automation controls."
                    if log_cb: log_cb(msg, "success")
                    else: log_success(msg)
                    return cp

        except Exception:
            pass
        time.sleep(1)

def capture_attachment_file(context, bill_page, target_frame, link, folder, idx, pdf_lock=None, timeout_ms=120000):
    """Download attachment using direct HTTP fetch via browser JavaScript.
    
    This bypasses popup windows and download events entirely by using
    the browser's built-in fetch() API to download file content directly,
    inheriting the authenticated session cookies automatically.
    No popup races, no cross-worker event conflicts.
    """
    
    # 1. Extract the attachment URL from the onclick attribute
    onclick_attr = ""
    try:
        onclick_attr = link.get_attribute("onclick") or ""
    except Exception: pass
    
    url_match = re.search(r"openDocumentOnClick\(['\"]([^'\"]+)['\"]\)", onclick_attr)
    
    if not url_match:
        raise Exception(f"Attachment {idx+1}: Could not parse URL from onclick='{onclick_attr}'")
    
    relative_url = url_match.group(1).replace("&amp;", "&")
    
    # 2. Use JavaScript fetch() to download the file content directly.
    #    This runs inside the browser page context, inheriting all session cookies.
    #    No popup window is opened, so no cross-worker race conditions.
    result = target_frame.evaluate("""async ({url, timeoutMs}) => {
        try {
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
            
            const response = await fetch(url, { 
                signal: controller.signal,
                credentials: 'same-origin',
                cache: 'no-store'
            });
            clearTimeout(timeoutId);
            
            const finalUrl = (response.url || '').toLowerCase();
            if (finalUrl.includes('login.jsp') || finalUrl.includes('actionflag=logout')) {
                return { error: 'Portal session expired (redirected to login.jsp)', sessionExpired: true };
            }
            
            if (!response.ok) {
                return { error: 'HTTP ' + response.status + ' ' + response.statusText };
            }
            
            const disposition = response.headers.get('content-disposition') || '';
            const contentType = response.headers.get('content-type') || '';
            const blob = await response.blob();
            
            if (!blob || blob.size === 0) {
                return {
                    data: '',
                    disposition: disposition,
                    contentType: contentType,
                    size: 0
                };
            }
            
            return new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onloadend = () => {
                    const base64 = (reader.result || '').split(',')[1] || '';
                    resolve({
                        data: base64,
                        disposition: disposition,
                        contentType: contentType,
                        size: blob.size
                    });
                };
                reader.onerror = () => reject(reader.error);
                reader.readAsDataURL(blob);
            });
        } catch(e) {
            return { error: e.name === 'AbortError' ? 'Download timed out (' + timeoutMs + 'ms)' : (e.message || String(e)) };
        }
    }""", {"url": relative_url, "timeoutMs": timeout_ms})
    
    if result and result.get("sessionExpired"):
        raise SessionExpiredError(result.get("error", "Portal session expired during attachment fetch."))
    
    # 3. Parse filename from Content-Disposition header first (even if 0 bytes) for clear logging
    filename = f"Attachment_{idx+1}.pdf"
    disposition = (result or {}).get("disposition", "")
    if disposition:
        fn_match = re.search(r'filename[*]?=["\']?([^"\';\r\n]+)', disposition)
        if fn_match:
            parsed_name = fn_match.group(1).strip()
            if parsed_name:
                filename = parsed_name
    
    # Sanitize filename for Windows filesystem
    filename = re.sub(r'[\/:*?"<>|]', '_', filename)
    if not filename:
        filename = f"Attachment_{idx+1}.pdf"
    
    if not result or result.get("error"):
        err_msg = result.get("error", "unknown") if result else "no response from fetch"
        raise Exception(f"Attachment {idx+1} ('{filename}') fetch failed: {err_msg}")
    
    if not result.get("data") or result.get("size", 0) == 0:
        raise Exception(f"Attachment {idx+1} ('{filename}'): Empty file (0 bytes returned by IFMIS server)")
    
    attach_path = os.path.join(folder, filename)
    
    # 4. Decode base64 and save to disk
    file_data = base64.b64decode(result["data"])
    with open(attach_path, "wb") as f:
        f.write(file_data)
    
    return attach_path


def capture_sanction_order_file(context, bill_page, target_frame, link, folder, idx, pdf_lock=None, timeout_ms=60000):
    """Download or print Sanction Order in DPF/GPF bill details window.
    
    In DPF/GPF bills, sanction orders are listed under 'View Sanction Order Details'
    with links calling openSnctionViewWindow(orderId, amt, orderNo, appCode, isGPF).
    This function handles both popup print-to-PDF and direct URL fetch.
    """
    import contextlib
    order_text = ""
    try:
        order_text = link.inner_text().strip()
    except Exception: pass
    if not order_text:
        order_text = f"{idx+1}"
    order_num = re.sub(r'[\/:*?"<>|]', '_', order_text).strip()
    order_path = os.path.join(folder, f"Sanction_Order_{order_num}.pdf")
    
    # Extract function parameters from href or onclick
    href_attr = link.get_attribute("href") or ""
    onclick_attr = link.get_attribute("onclick") or ""
    full_str = href_attr + " " + onclick_attr
    
    target_rel_url = None
    m_call = re.search(r"openSnctionViewWindow\(([^)]+)\)", full_str)
    if m_call:
        raw_args = [p.strip().strip("'\"") for p in m_call.group(1).split(",")]
        str_order_id = raw_args[0] if len(raw_args) > 0 and raw_args[0] else order_num
        snct_amt = raw_args[1] if len(raw_args) > 1 else ""
        snct_no = raw_args[2] if len(raw_args) > 2 and raw_args[2] else str_order_id
        app_code = raw_args[3] if len(raw_args) > 3 else ""
        is_gpf_att = raw_args[4].lower() if len(raw_args) > 4 else "true"
        
        if is_gpf_att == "false" and app_code:
            target_rel_url = f"ifms.htm?actionFlag=retrieveGpfAgApproverSanctionPdf&empDispCode={app_code}&gpfCorrId={snct_no}&agamount={snct_amt}"
        else:
            target_rel_url = f"RTECompServlet?rteAction=viewOrder&orderId={str_order_id}"

    # Method 1: Try clicking the link and capturing popup window (with spinner retry)
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        opened_page = None
        try:
            with context.expect_page(timeout=15000) as pop_info:
                link.click(timeout=10000)
            opened_page = pop_info.value
            opened_page.wait_for_load_state("domcontentloaded", timeout=20000)
            try:
                opened_page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass

            # Check if session expired
            curr_url = (opened_page.url or "").lower()
            if "login.jsp" in curr_url or "actionflag=logout" in curr_url:
                opened_page.close()
                raise SessionExpiredError("Portal session expired while opening Sanction Order.")

            # Wait for IFMIS "Please wait / Your Request is in progress..." splash to finish rendering
            ready_state = wait_for_ifmis_content_ready(opened_page, timeout_s=25.0)
            if ready_state == "session_expired":
                opened_page.close()
                raise SessionExpiredError("Portal session expired while loading Sanction Order.")
            if ready_state != "ready":
                opened_page.close()
                if attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                continue

            _hide_ifmis_overlays_and_expand_tabs(opened_page)
            pdf_opts = {
                "printBackground": True,
                "preferCSSPageSize": True,
                "paperWidth": 8.27,
                "paperHeight": 11.69,
                "marginTop": 0.4,
                "marginBottom": 0.4,
                "marginLeft": 0.4,
                "marginRight": 0.4
            }
            _print_page_to_pdf(opened_page, order_path, pdf_opts, pdf_lock)
            opened_page.close()

            if validate_downloaded_file(order_path):
                return order_path
            try:
                if os.path.exists(order_path):
                    os.remove(order_path)
            except Exception:
                pass
        except SessionExpiredError:
            raise
        except Exception:
            if opened_page and not opened_page.is_closed():
                try: opened_page.close()
                except Exception: pass
        if attempt < max_attempts:
            time.sleep(2.0 * attempt)

    # Method 2: If popup method didn't produce valid file, use JavaScript fetch on target_rel_url
    if target_rel_url:
        for attempt in range(1, max_attempts + 1):
            try:
                result = target_frame.evaluate("""async ({url, timeoutMs}) => {
                    try {
                        const controller = new AbortController();
                        const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
                        const response = await fetch(url, { signal: controller.signal, credentials: 'same-origin', cache: 'no-store' });
                        clearTimeout(timeoutId);
                        const finalUrl = (response.url || '').toLowerCase();
                        if (finalUrl.includes('login.jsp') || finalUrl.includes('actionflag=logout') || finalUrl.includes('getuseridforotp')) {
                            return { error: 'Portal session expired (redirected to login)', sessionExpired: true };
                        }
                        if (!response.ok) return { error: 'HTTP ' + response.status };
                        const blob = await response.blob();
                        if (!blob || blob.size === 0) return { size: 0 };
                        return new Promise((resolve, reject) => {
                            const reader = new FileReader();
                            reader.onloadend = () => {
                                const base64 = (reader.result || '').split(',')[1] || '';
                                resolve({ data: base64, size: blob.size, contentType: response.headers.get('content-type') || '' });
                            };
                            reader.onerror = () => reject(reader.error);
                            reader.readAsDataURL(blob);
                        });
                    } catch(e) {
                        return { error: String(e) };
                    }
                }""", {"url": target_rel_url, "timeoutMs": timeout_ms})

                if result and result.get("sessionExpired"):
                    raise SessionExpiredError(result.get("error", "Portal session expired during sanction order fetch."))

                if result and result.get("size", 0) > 0 and result.get("data"):
                    raw_bytes = base64.b64decode(result["data"])
                    if raw_bytes.startswith(b"%PDF"):
                        with open(order_path, "wb") as f:
                            f.write(raw_bytes)
                        if validate_downloaded_file(order_path):
                            return order_path
                        try:
                            if os.path.exists(order_path):
                                os.remove(order_path)
                        except Exception:
                            pass
            except SessionExpiredError:
                raise
            except Exception:
                pass
            if attempt < max_attempts:
                time.sleep(1.5 * attempt)

    if os.path.exists(order_path):
        if validate_downloaded_file(order_path):
            return order_path
        try:
            os.remove(order_path)
        except Exception:
            pass

    raise Exception(f"Sanction Order '{order_num}' could not be downloaded or contained loading spinner on IFMIS server")



# --- Main Voucher Scraper ---
def process_voucher(context, page, row_data, output_root, search_lock=None, pdf_lock=None, download_paybills=True, log_cb=None, stop_event=None):
    import contextlib
    s_no = row_data["s_no"]
    mh = row_data["mh"]
    treasury = row_data["treasury"]
    vou = row_data["voucher"]
    amount = row_data["amount"]
    month = int(row_data["month"])
    year = int(row_data["year"])
    
    # Date ranges
    from_date = f"01/{month:02d}/{year}"
    to_date = f"{calendar.monthrange(year, month)[1]:02d}/{month:02d}/{year}"
    
    # Establish directory structure
    folder_target = row_data.get("folder_name", "")
    raw_v_str = str(row_data.get("voucher_raw") or vou or "").replace("\\", "_").replace("/", "_")
    clean_v_check = "".join(c for c in raw_v_str if c.isalnum() or c in (" ", "_", "-")).strip()
    vou_clean = str(vou or "").strip()
    vou_pad = f"{int(vou_clean):04d}" if vou_clean.isdigit() else vou_clean
    vou_unpad = vou_clean.lstrip("0") or "0"
    sr_prefix = f"{s_no}_"

    if os.path.exists(output_root):
        try:
            vch_low = clean_v_check.lower()
            for item in os.listdir(output_root):
                item_path = os.path.join(output_root, item)
                if os.path.isdir(item_path):
                    item_low = item.lower()
                    if folder_target and item_low == folder_target.lower():
                        folder_target = item
                        row_data["folder_name"] = item
                        break
                    if item.startswith(sr_prefix):
                        rem = item[len(sr_prefix):].lower()
                        rem_vch = extract_voucher_token(rem)
                        if rem in (vou_pad.lower(), vou_unpad.lower(), vch_low) or rem_vch == vou_unpad.lower() or rem.endswith(f"_{vou_pad.lower()}"):
                            folder_target = item
                            row_data["folder_name"] = item
                            break
                    is_structured_vch = ("_" in clean_v_check and len(clean_v_check.split("_")) >= 3)
                    if is_structured_vch and (item_low == vch_low or item_low.endswith(f"_{vch_low}")):
                        folder_target = item
                        row_data["folder_name"] = item
                        break
        except Exception:
            pass

    folder = os.path.join(output_root, folder_target)
    success_marker = os.path.join(folder, "SUCCESS.marker")
    
    # Resume check (strictly verify artifacts are valid and not error/spinner PDFs)
    folder_ok, _ = verify_voucher_folder_complete(folder)
    if folder_ok:
        msg = f"[{s_no}] Skipping already processed voucher: Vou={vou} Try={treasury} MH={mh}"
        if log_cb: log_cb(msg, "info")
        else: log_info(msg)
        return True

    os.makedirs(folder, exist_ok=True)
    msg = f"🔍 [{s_no}] Processing Voucher: MH={mh} Try={treasury} Vou={vou} (Amt={amount})"
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)
    
    dialog_msg, handle_dialog = setup_page_dialog_bypass(page)

    # Context managers for concurrency locks
    search_ctx = search_lock if search_lock is not None else contextlib.nullcontext()
    pdf_ctx = pdf_lock if pdf_lock is not None else contextlib.nullcontext()

    try:
        if stop_event and stop_event.is_set(): return False
        
        with search_ctx:
            # Navigate to Approved Bills
            resilient_goto(page, "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise", log_cb, base_timeout=120000)
            
            if is_session_expired(page):
                raise SessionExpiredError("Portal session expired.")
                
            page.locator("#cmbTreasuryCodeName").wait_for(state="visible", timeout=30000)
            
            if not select_dropdown(page, "cmbTreasuryCodeName", treasury, log_cb):
                raise Exception(f"Treasury Code '{treasury}' not found in dropdown options.")
                
            page.fill("#txtFrmBillDate", from_date)
            page.fill("#txtToBillDate", to_date)
            page.fill("#txtMajorHead", mh)
            page.fill("#txtSerialNo", vou)
            
            if stop_event and stop_event.is_set(): return False
            try:
                page.evaluate("() => { window._last_dialog_msg = null; }")
            except Exception: pass
            
            page.locator("#btnSearch").click()
            time.sleep(1)

            if is_session_expired(page):
                raise SessionExpiredError("Portal session expired after clicking Search.")

            # Check dialog message from both JS bypass memory and Playwright listener
            js_dialog_msg = None
            try:
                js_dialog_msg = page.evaluate("() => window._last_dialog_msg")
            except Exception: pass
            
            caught_msg = str(js_dialog_msg or dialog_msg[0] or "")
            if caught_msg and ("session" in caught_msg.lower() or "login" in caught_msg.lower()):
                raise SessionExpiredError(f"Portal session expired dialog popped up: {caught_msg}")
            if caught_msg and "no" in caught_msg.lower():
                raise Exception(f"No Records Found dialog popped up: {caught_msg}")
                
            # Check page content
            content = page.content().lower()
            if "no record found" in content or "no records found" in content:
                raise Exception("No Records Found text in page.")
                
            bill_link = page.locator("a[onclick*='showBillDtlByCtrlNo']").first
            resilient_wait_for(page, bill_link, state="visible", log_cb=log_cb, base_timeout=120000)
            
            if stop_event and stop_event.is_set(): return False
            # Open details popup
            msg = "Opening voucher details window..."
            if log_cb: log_cb(msg, "info")
            else: log_info(msg)
            
            with context.expect_page(timeout=120000) as popup_info:
                bill_link.click()
            bill_page = popup_info.value
            bill_page.wait_for_load_state("domcontentloaded", timeout=120000)
            try:
                bill_page.wait_for_load_state("load", timeout=15000)
            except Exception:
                pass
            try:
                bill_page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:
                pass
            if is_session_expired(bill_page):
                raise SessionExpiredError("Portal session expired while opening Bill Details window.")

        # 0. Capture IFMIS Bill DOM metadata (Bill Control No. & cmbChallanNum) + Tab 1 / Tab 2 PDFs
        bill_meta = {}
        try:
            wait_for_ifmis_content_ready(bill_page, timeout_s=15.0)
            bill_meta = scrape_ifmis_bill_metadata(bill_page)

            tab1_path = os.path.join(folder, "Tally_Tab1_BillDetails.pdf")
            if capture_bill_tab_pdf(bill_page, ["#tab1", "a[rel='tcontent0']", "a:has-text('Bill Details')"], tab1_path, pdf_ctx, wait_s=0.4):
                msg = "Saved Tally_Tab1_BillDetails.pdf"
                if log_cb: log_cb(msg, "success")
                else: log_success(msg)

            tab2_path = os.path.join(folder, "Tally_Tab2_SubVouchers.pdf")
            if capture_bill_tab_pdf(bill_page, ["#tab2", "a[rel='tcontent1']"], tab2_path, pdf_ctx, wait_s=0.7):
                # Re-scrape Tab 2 DOM (e.g., cmbChallanNum inputs live on Tab 2)
                tab2_meta = scrape_ifmis_bill_metadata(bill_page)
                for ch in tab2_meta.get("cmb_challan_nums", []):
                    if ch not in bill_meta.get("cmb_challan_nums", []):
                        bill_meta.setdefault("cmb_challan_nums", []).append(ch)
                bill_meta["cmb_challan_num"] = ", ".join(bill_meta.get("cmb_challan_nums", []))
                if tab2_meta.get("bill_control_no") and not bill_meta.get("bill_control_no"):
                    bill_meta["bill_control_no"] = tab2_meta["bill_control_no"]
                msg = "Saved Tally_Tab2_SubVouchers.pdf"
                if log_cb: log_cb(msg, "success")
                else: log_success(msg)

            # Switch back to Tab 1 so header / Show MPTC / Party Details buttons remain active
            tab1_back = get_locator_in_frames(bill_page, "#tab1")
            if tab1_back.count() > 0:
                try: tab1_back.first.click(timeout=5000)
                except Exception: pass
        except SessionExpiredError:
            raise
        except Exception as tab_err:
            if is_context_session_expired(context, bill_page):
                raise SessionExpiredError(f"Portal session expired during Bill Tabs capture: {tab_err}")
            msg = f"⚠️ Bill Tabs/DOM metadata capture notice: {tab_err}"
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)

        save_voucher_metadata_and_manifest(output_root, folder, row_data, bill_meta)

        # Track required-artifact failures so we skip broken files, STILL download the rest
        # of the voucher (Party Details, Attachments, Sanction Orders, Paybill), and only
        # gate SUCCESS.marker at the end.
        critical_failures = []

        # 1. Download Show MPTC PDF (with HelpDesk error / spinner retry + Landscape M.P.T.C. 24 support)
        try:
            if stop_event and stop_event.is_set(): return False
            mptc_path = os.path.join(folder, "Show_MPTC.pdf")
            mptc_saved_ok = False
            last_mptc_reason = "unknown"
            max_mptc_attempts = 3

            for mptc_attempt in range(1, max_mptc_attempts + 1):
                if stop_event and stop_event.is_set(): return False
                mptc_btn = get_locator_in_frames(bill_page, "text='Show MPTC'")
                msg = f"Generating Show MPTC PDF (Attempt {mptc_attempt}/{max_mptc_attempts})..." if mptc_attempt > 1 else "Generating Show MPTC PDF..."
                if log_cb: log_cb(msg, "info")
                else: log_info(msg)

                mptc_page = None
                try:
                    with context.expect_page(timeout=120000) as mptc_page_info:
                        mptc_btn.click(timeout=60000)
                    mptc_page = mptc_page_info.value
                    try:
                        mptc_page.wait_for_load_state("networkidle", timeout=30000)
                    except Exception:
                        mptc_page.wait_for_load_state("domcontentloaded", timeout=30000)

                    try:
                        mptc_page.emulate_media(media="screen")
                    except Exception: pass
                    try:
                        mptc_page.wait_for_selector("table, body", timeout=15000)
                    except Exception: pass

                    dom_ready = wait_for_ifmis_content_ready(mptc_page, timeout_s=20.0)
                    if dom_ready == "session_expired":
                        raise SessionExpiredError("Portal session expired while opening Show MPTC.")
                    if dom_ready != "ready":
                        last_mptc_reason = dom_ready
                        mptc_page.close()
                        if mptc_attempt < max_mptc_attempts:
                            time.sleep(2.5 * mptc_attempt)
                        continue

                    _hide_ifmis_overlays_and_expand_tabs(mptc_page)
                    page_text, scroll_width = _read_page_dom_state(mptc_page)
                    is_bad_dom, dom_reason = is_spinner_or_error_pdf_text(page_text)
                    if is_bad_dom:
                        if dom_reason == "session_expired":
                            raise SessionExpiredError("Portal session expired on Show MPTC page.")
                        last_mptc_reason = dom_reason
                        mptc_page.close()
                        if mptc_attempt < max_mptc_attempts:
                            time.sleep(2.5 * mptc_attempt)
                        continue

                    pdf_options = compute_mptc_pdf_options(page_text, scroll_width)
                    _print_page_to_pdf(mptc_page, mptc_path, pdf_options, pdf_ctx)
                    mptc_page.close()
                    mptc_page = None

                    if validate_downloaded_file(mptc_path):
                        compress_pdf_file(mptc_path)
                        mptc_saved_ok = True
                        break
                    else:
                        last_mptc_reason = "pdf_content_invalid_or_helpdesk_error"
                        try:
                            if os.path.exists(mptc_path):
                                os.remove(mptc_path)
                        except Exception:
                            pass
                except SessionExpiredError:
                    raise
                except Exception as inner_e:
                    last_mptc_reason = str(inner_e)
                finally:
                    if mptc_page and not mptc_page.is_closed():
                        try: mptc_page.close()
                        except Exception: pass

                if mptc_attempt < max_mptc_attempts:
                    time.sleep(2.5 * mptc_attempt)

            if not mptc_saved_ok:
                mptc_fail_msg = f"Show MPTC PDF validation failed after {max_mptc_attempts} attempts ({last_mptc_reason})"
                critical_failures.append(mptc_fail_msg)
                msg = f"⚠️ {mptc_fail_msg} — skipping MPTC and continuing to Party Details, Attachments, and Paybill."
                if log_cb: log_cb(msg, "warning")
                else: log_warning(msg)
            else:
                msg = "Saved Show_MPTC.pdf"
                if log_cb: log_cb(msg, "success")
                else: log_success(msg)
        except SessionExpiredError:
            raise
        except Exception as e:
            if is_context_session_expired(context, bill_page):
                raise SessionExpiredError(f"Portal session expired during Show MPTC: {e}")
            mptc_fail_msg = f"Show MPTC PDF generation failed: {e}"
            critical_failures.append(mptc_fail_msg)
            msg = f"⚠️ {mptc_fail_msg} — skipping MPTC and continuing to Party Details, Attachments, and Paybill."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            
        # 2. Download Party Details PDF
        try:
            if stop_event and stop_event.is_set(): return False
            party_btn = get_locator_in_frames(bill_page, "text='Download Party Details PDF'")
            msg = "Downloading Party Details PDF..."
            if log_cb: log_cb(msg, "info")
            else: log_info(msg)
            
            with bill_page.expect_download(timeout=120000) as download_info:
                party_btn.click(timeout=60000)
            download = download_info.value
            party_path = os.path.join(folder, download.suggested_filename)
            download.save_as(party_path)
            
            if not validate_downloaded_file(party_path):
                try:
                    if os.path.exists(party_path):
                        os.remove(party_path)
                except Exception:
                    pass
                raise Exception("Party Details validation failed.")
            compress_pdf_file(party_path)
            msg = f"Saved Party Details: {os.path.basename(party_path)}"
            if log_cb: log_cb(msg, "success")
            else: log_success(msg)
        except SessionExpiredError:
            raise
        except Exception as e:
            if is_context_session_expired(context, bill_page):
                raise SessionExpiredError(f"Portal session expired during Party Details download: {e}")
            party_fail_msg = f"Party Details PDF download failed: {e}"
            critical_failures.append(party_fail_msg)
            msg = f"⚠️ {party_fail_msg} — skipping Party Details and continuing to Attachments and Paybill."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)
            
        # 3. Download Attachments
        transient_artifact_failures = []
        try:
            if stop_event and stop_event.is_set(): return False
            tab2_btn = get_locator_in_frames(bill_page, "#tab2")
            if tab2_btn.count() > 0:
                tab2_btn.click()
                time.sleep(1)
                
                target_frame = bill_page
                for frame in bill_page.frames:
                    if frame.locator("a[onclick*='openDocumentOnClick'], a[href*='openSnctionViewWindow'], a[onclick*='openSnctionViewWindow']").count() > 0:
                        target_frame = frame
                        break
                        
                links = target_frame.locator("a[onclick*='openDocumentOnClick']").all()
                sanction_links = target_frame.locator("a[href*='openSnctionViewWindow'], a[onclick*='openSnctionViewWindow']").all()

                # Safety check: if Tab 2 links are live now (loaded late / post-MPTC), ensure Tally_Tab2_SubVouchers.pdf includes them
                if links or sanction_links:
                    tab2_pdf_path = os.path.join(folder, "Tally_Tab2_SubVouchers.pdf")
                    needs_t2_recapture = not os.path.exists(tab2_pdf_path)
                    if not needs_t2_recapture:
                        t2_pdf_txt = (extract_pdf_text(tab2_pdf_path, max_pages=5) or "").lower()
                        if links and not any(tok in t2_pdf_txt for tok in ("attachments upload", "document name", "openDocumentOnClick".lower(), "view")):
                            needs_t2_recapture = True
                        elif sanction_links:
                            s_tokens = []
                            for sl in sanction_links[:3]:
                                try:
                                    stx = (sl.inner_text() or "").strip().lower()
                                    if len(stx) >= 3:
                                        s_tokens.append(stx)
                                except Exception:
                                    pass
                            if s_tokens and not any(tok in t2_pdf_txt for tok in s_tokens):
                                needs_t2_recapture = True
                    if needs_t2_recapture:
                        try:
                            if capture_bill_tab_pdf(bill_page, ["#tab2", "a[rel='tcontent1']"], tab2_pdf_path, pdf_ctx, wait_s=0.3):
                                rmsg = "Re-captured Tally_Tab2_SubVouchers.pdf with Tab 2 attachment/sanction links."
                                if log_cb: log_cb(rmsg, "info")
                                else: log_info(rmsg)
                        except Exception:
                            pass

                if links:
                    msg = f"Detected {len(links)} attachments in tab. Downloading..."
                    if log_cb: log_cb(msg, "info")
                    else: log_info(msg)
                    
                    for idx, link in enumerate(links):
                        if stop_event and stop_event.is_set(): return False
                        try:
                            attach_path = capture_attachment_file(context, bill_page, target_frame, link, folder, idx, pdf_lock=pdf_lock, timeout_ms=120000)
                            
                            if validate_downloaded_file(attach_path):
                                msg = f"Saved attachment {idx+1}: {os.path.basename(attach_path)}"
                                if log_cb: log_cb(msg, "success")
                                else: log_success(msg)
                                if attach_path.lower().endswith(".pdf"):
                                    compress_pdf_file(attach_path)
                            else:
                                bad_name = os.path.basename(attach_path)
                                try:
                                    if os.path.exists(attach_path):
                                        os.remove(attach_path)
                                except Exception:
                                    pass
                                raise Exception(f"Attachment {idx+1} ('{bad_name}') corrupted or invalid (<2KB).")
                        except SessionExpiredError:
                            raise
                        except Exception as ae:
                            # Do not fail the entire voucher if an attachment is 0 bytes / missing on the IFMIS server
                            msg = f"⚠️ {ae} — skipping unavailable attachment and continuing voucher."
                            if log_cb: log_cb(msg, "warning")
                            else: log_warning(msg)

                # Check for Sanction Orders (DPF / GPF bill types)
                if sanction_links:
                    msg = f"Detected {len(sanction_links)} Sanction Order(s) in tab. Downloading..."
                    if log_cb: log_cb(msg, "info")
                    else: log_info(msg)
                    
                    for s_idx, s_link in enumerate(sanction_links):
                        if stop_event and stop_event.is_set(): return False
                        try:
                            order_path = capture_sanction_order_file(context, bill_page, target_frame, s_link, folder, s_idx, pdf_lock=pdf_lock, timeout_ms=60000)
                            if order_path and validate_downloaded_file(order_path):
                                msg = f"Saved Sanction Order: {os.path.basename(order_path)}"
                                if log_cb: log_cb(msg, "success")
                                else: log_success(msg)
                                if order_path.lower().endswith(".pdf"):
                                    compress_pdf_file(order_path)
                            else:
                                raise Exception(f"Sanction Order {s_idx+1} invalid or corrupt.")
                        except SessionExpiredError:
                            raise
                        except Exception as se:
                            if "spinner" in str(se).lower() or "helpdesk" in str(se).lower():
                                transient_artifact_failures.append(f"Sanction Order {s_idx+1}: {se}")
                            msg = f"⚠️ Sanction Order {s_idx+1} skipped ({se}) — continuing voucher."
                            if log_cb: log_cb(msg, "warning")
                            else: log_warning(msg)
        except SessionExpiredError:
            raise
        except Exception as e:
            msg = f"⚠️ Attachment tab warning: {e} — continuing voucher."
            if log_cb: log_cb(msg, "warning")
            else: log_warning(msg)

        # 4. Download Paybill Excel Report (if enabled)
        if download_paybills:
            try:
                if stop_event and stop_event.is_set(): return False
                tab_btn = get_locator_in_frames(bill_page, "a:has-text('Paybill'), a:has-text('NPS'), a:has-text('Pay Bill')")
                if tab_btn.count() > 0:
                    msg = "Paybill tab detected. Navigating to exports..."
                    if log_cb: log_cb(msg, "info")
                    else: log_info(msg)
                    tab_btn.click()
                    time.sleep(1)
                    
                    emp_report_btn = get_locator_in_frames(bill_page, "text='Employee Wise Bill Details Report'")
                    if emp_report_btn.count() == 0:
                        emp_report_btn = get_locator_in_frames(bill_page, "a[onclick*='retrievePayrollBillEmpDetails']")
                        
                    if emp_report_btn.count() > 0:
                        with context.expect_page(timeout=60000) as p2_info:
                            emp_report_btn.first.click()
                        emp_page = p2_info.value
                        emp_page.wait_for_load_state("load")
                        
                        emp_tab2 = get_locator_in_frames(emp_page, "a:has-text('Bill Detail')")
                        if emp_tab2.count() == 0:
                            emp_tab2 = get_locator_in_frames(emp_page, "a[rel='tabContent1']")
                        if emp_tab2.count() > 0:
                            emp_tab2.first.click()
                            time.sleep(1)
                            
                        excel_btn = None
                        for selector in ["a[href*='ExportFormat=4']", "a:has-text('Excel')", "a[href*='excel' i]"]:
                            loc = get_locator_in_frames(emp_page, selector)
                            if loc.count() > 0:
                                excel_btn = loc
                                break
                        if not excel_btn:
                            for frame in emp_page.frames:
                                for selector in ["a[href*='ExportFormat=4']", "a:has-text('Excel')"]:
                                    if frame.locator(selector).count() > 0:
                                        excel_btn = frame.locator(selector).first
                                        break
                                if excel_btn: break
                                
                        if excel_btn:
                            with emp_page.expect_download(timeout=60000) as dl_info:
                                excel_btn.click()
                            download = dl_info.value
                            suggested = download.suggested_filename or "PayBill.xls"
                            ext = os.path.splitext(suggested)[1]
                            save_name = f"PayBill_{s_no}_{treasury}_{clean_folder_name(vou)}_{year}{month:02d}{ext}"
                            save_path = os.path.join(folder, save_name)
                            download.save_as(save_path)
                            
                            if validate_downloaded_file(save_path):
                                msg = f"Saved Paybill XLS: {save_name}"
                                if log_cb: log_cb(msg, "success")
                                else: log_success(msg)
                                # Flatten the spreadsheet
                                base_name = os.path.splitext(save_name)[0]
                                cleaned_name = base_name + "_Cleaned.xlsx"
                                clean_and_save_flat_paybill(save_path, os.path.join(folder, cleaned_name), year, month, vou, treasury, mh, log_cb)
                            else:
                                raise Exception("Paybill XLS corrupted.")
                        emp_page.close()
            except SessionExpiredError:
                raise
            except Exception as e:
                if is_context_session_expired(context, bill_page):
                    raise SessionExpiredError(f"Portal session expired during Paybill download: {e}")
                msg = f"Paybill Excel download skipped: {e}"
                if log_cb: log_cb(msg, "warning")
                else: log_warning(msg)

        # Verify all critical artifacts pass post-download content validation before writing SUCCESS.marker
        # (Any other valid files — Party Details, Attachments, Sanction Orders, Paybill — remain saved on disk.)
        mptc_final = os.path.join(folder, "Show_MPTC.pdf")
        if not validate_downloaded_file(mptc_final) and not any("MPTC" in f for f in critical_failures):
            critical_failures.append("Show_MPTC.pdf missing or failed content validation")
        if critical_failures:
            raise Exception(f"Cannot mark voucher complete (other files preserved): {'; '.join(critical_failures)}")
        if transient_artifact_failures:
            raise Exception(f"Cannot mark voucher complete due to transient IFMIS artifact errors: {'; '.join(transient_artifact_failures)}")

        # Save success marker ONLY after all post-download content checks pass
        with open(success_marker, "w") as f:
            f.write("DONE")
            
        # Clean up stale error screenshot from earlier attempt if present
        err_img_path = os.path.join(folder, f"error_{vou}.png")
        if os.path.exists(err_img_path):
            try: os.remove(err_img_path)
            except Exception: pass

        # Synchronize downloaded voucher files to any sibling folders for this record
        try:
            import shutil
            sr_prefix = f"{s_no}_"
            vch_unpad = str(vou or "").lstrip("0") or "0"
            vch_pad = f"{int(vch_unpad):04d}" if vch_unpad.isdigit() else vch_unpad
            for item in os.listdir(output_root):
                if item != folder_target and item.startswith(sr_prefix):
                    sib_path = os.path.join(output_root, item)
                    if os.path.isdir(sib_path):
                        rem = item[len(sr_prefix):].lower()
                        rem_vch = extract_voucher_token(rem)
                        if rem_vch == vch_unpad or rem in (vch_pad.lower(), vch_unpad.lower()) or rem.endswith(f"_{vch_pad.lower()}"):
                            for f_name in os.listdir(folder):
                                f_src = os.path.join(folder, f_name)
                                f_dst = os.path.join(sib_path, f_name)
                                if os.path.isfile(f_src) and not os.path.exists(f_dst):
                                    try: shutil.copy2(f_src, f_dst)
                                    except Exception: pass
        except Exception:
            pass
            
        msg = f"Voucher {vou} fully processed!"
        if log_cb: log_cb(msg, "success")
        else: log_success(msg)
        bill_page.close()
        return True
        
    except Exception as e:
        msg = f"Voucher {vou} failed to process: {e}"
        if log_cb: log_cb(msg, "error")
        else: log_error(msg)
        try:
            page.screenshot(path=os.path.join(folder, f"error_{vou}.png"))
        except Exception: pass
        
        # Re-raise session/connection errors so multiprocess_worker can trigger re-login
        if isinstance(e, SessionExpiredError):
            raise
        if isinstance(e, BrowserConnectionDeadError):
            raise
        if is_browser_connection_dead(e):
            raise BrowserConnectionDeadError(f"Browser connection dead: {e}")
        # Check if any page in context (main or popup) landed on login page (session expired during operation)
        try:
            if is_context_session_expired(context, page):
                raise SessionExpiredError(f"Portal session expired during voucher processing: {e}")
        except (SessionExpiredError, BrowserConnectionDeadError):
            raise
        except Exception:
            pass
        
        return False
    finally:
        try:
            page.remove_listener("dialog", handle_dialog)
        except Exception: pass
        # Close any popups
        for cp in context.pages:
            if cp != page:
                try: cp.close()
                except Exception: pass

# --- Core API runner designed for pywebview thread integration ---
def launch_shared_cdp_browser(headful=True, log_cb=None):
    try:
        from services.voucher_session_manager import session_manager
        cdp_u, proc, t_dir = session_manager.get_or_launch_cdp_browser(headful=headful, log_cb=log_cb)
        if cdp_u:
            return cdp_u, proc, t_dir
    except Exception:
        pass

    import subprocess
    import socket
    import tempfile
    import urllib.request
    import json
    import time
    import sys
    import os
    
    # Find a free local port
    s = socket.socket()
    s.bind(('', 0))
    port = s.getsockname()[1]
    s.close()
    
    msg = f"Launching shared background Chrome instance on remote debugging port {port}..."
    if log_cb: log_cb(msg, "info")
    else: log_info(msg)
    
    # Locate Chrome executable path
    chrome_path = None
    if sys.platform == "win32":
        chrome_paths = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
        ]
        for p in chrome_paths:
            if os.path.exists(p):
                chrome_path = p
                break
    
    if not chrome_path:
        chrome_path = "chrome"
        
    temp_dir = tempfile.mkdtemp(prefix="voud_cdp_")
    
    # Disable popup blocking by writing Chrome Preferences
    try:
        default_dir = os.path.join(temp_dir, "Default")
        os.makedirs(default_dir, exist_ok=True)
        prefs = {
            "profile": {
                "default_content_setting_values": {
                    "popups": 1
                }
            }
        }
        with open(os.path.join(default_dir, "Preferences"), "w", encoding="utf-8") as f:
            json.dump(prefs, f)
    except Exception as e:
        msg = f"Warning: Failed to set Chrome popup preference: {e}"
        if log_cb: log_cb(msg, "warning")
        
    args = [
        chrome_path,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={temp_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-popup-blocking",
        "--disable-gpu",
        "--disable-extensions",
        "--mute-audio"
    ]
    if not headful:
        args.append("--headless=new")
        args.append("--window-position=-2400,-2400")
        args.append("--window-size=10,10")
    else:
        args.append("--start-maximized")
        
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        time.sleep(2)
        
        for _ in range(10):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as conn:
                    data = json.loads(conn.read().decode('utf-8'))
                    cdp_url = data.get("webSocketDebuggerUrl")
                    if cdp_url:
                        msg = f"Shared Chrome browser running at: {cdp_url}"
                        if log_cb: log_cb(msg, "success")
                        else: log_success(msg)
                        return cdp_url, proc, temp_dir
            except Exception:
                time.sleep(1)
    except Exception as ex:
        msg = f"Failed to launch Chrome via CDP: {ex}"
        if log_cb: log_cb(msg, "error")
        else: log_error(msg)
    
    return None, None, None


def multiprocess_worker(worker_id, cdp_info_dict, state_file_path, task_queue, result_queue, output_dir, download_paybills, search_lock, pdf_lock, username="", password="", reauth_lock=None, stop_event=None):
    import os
    import sys
    import time
    import contextlib
    from playwright.sync_api import sync_playwright
    try:
        from standalone_voucher_automation import (
            process_voucher, login_portal, is_session_expired, is_context_session_expired,
            is_browser_connection_dead, SessionExpiredError, BrowserConnectionDeadError,
            launch_shared_cdp_browser
        )
    except Exception:
        pass
    
    def log_cb(msg, tag="info"):
        result_queue.put(("log", f"[Worker {worker_id}] {msg}", tag))
        
    log_cb(f"Worker thread started.")
    
    def extract_cdp_url(cdp_info):
        if hasattr(cdp_info, "get"):
            val = cdp_info.get("cdp_url")
            if val:
                return str(val)
        elif isinstance(cdp_info, str):
            return cdp_info
        elif hasattr(cdp_info, "__getitem__") and "cdp_url" in cdp_info:
            return str(cdp_info["cdp_url"])
        return str(cdp_info)
        
    current_cdp_url = extract_cdp_url(cdp_info_dict)
    worker_auth_epoch = int(cdp_info_dict.get("auth_epoch", 0)) if hasattr(cdp_info_dict, "get") else 0

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(current_cdp_url)
            context = browser.new_context(storage_state=state_file_path if (state_file_path and os.path.exists(state_file_path)) else None, accept_downloads=True, no_viewport=True)
            page = context.new_page()
            page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
            
            while True:
                if stop_event and stop_event.is_set():
                    log_cb("Stop signal detected. Exiting worker loop.", "warning")
                    break
                try:
                    row_data = task_queue.get_nowait()
                except Exception:
                    break
                    
                log_cb(f"Processing Voucher No: {row_data.get('voucher')}")

                # If another worker refreshed auth cookies while we were idle/working, pick up the latest state
                latest_epoch = int(cdp_info_dict.get("auth_epoch", 0)) if hasattr(cdp_info_dict, "get") else worker_auth_epoch
                if latest_epoch > worker_auth_epoch and state_file_path and os.path.exists(state_file_path):
                    try:
                        try: context.close()
                        except Exception: pass
                        context = browser.new_context(storage_state=state_file_path, accept_downloads=True, no_viewport=True)
                        page = context.new_page()
                        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                        worker_auth_epoch = latest_epoch
                    except Exception:
                        pass

                max_voucher_attempts = 3
                for attempt_idx in range(1, max_voucher_attempts + 1):
                    if stop_event and stop_event.is_set():
                        break
                    try:
                        success = process_voucher(
                            context=context,
                            page=page,
                            row_data=row_data,
                            output_root=output_dir,
                            search_lock=search_lock,
                            pdf_lock=pdf_lock,
                            download_paybills=download_paybills,
                            log_cb=log_cb,
                            stop_event=stop_event
                        )
                        if success:
                            result_queue.put(("stats", "success"))
                        else:
                            result_queue.put(("stats", "fail"))
                        break
                    except Exception as task_err:
                        err_str = str(task_err).lower()
                        is_conn_dead = isinstance(task_err, BrowserConnectionDeadError) or is_browser_connection_dead(task_err)
                        
                        is_sess_err = False
                        if not is_conn_dead:
                            try:
                                is_sess_err = (
                                    isinstance(task_err, SessionExpiredError)
                                    or "session expired" in err_str
                                    or "logged out" in err_str
                                    or is_context_session_expired(context, page)
                                )
                            except Exception as check_e:
                                if is_browser_connection_dead(check_e):
                                    is_conn_dead = True
                        
                        worker_user = username or (cdp_info_dict.get("username", "") if hasattr(cdp_info_dict, "get") else "")
                        worker_pass = password or (cdp_info_dict.get("password", "") if hasattr(cdp_info_dict, "get") else "")
                        
                        if (is_conn_dead or is_sess_err) and attempt_idx < max_voucher_attempts:
                            if is_conn_dead:
                                log_cb(f"Browser connection lost while processing Voucher {row_data.get('voucher')}. Initiating browser relaunch & re-login...", "warning")
                            else:
                                log_cb(f"Session expired while processing Voucher {row_data.get('voucher')}. Initiating automatic re-login...", "warning")
                                
                            reauth_success = False
                            lock_ctx = reauth_lock if reauth_lock is not None else contextlib.nullcontext()
                            
                            with lock_ctx:
                                try:
                                    target_cdp_url = extract_cdp_url(cdp_info_dict)
                                    curr_epoch = int(cdp_info_dict.get("auth_epoch", 0)) if hasattr(cdp_info_dict, "get") else worker_auth_epoch

                                    session_ok = False
                                    if not is_conn_dead and state_file_path and os.path.exists(state_file_path):
                                        try:
                                            test_browser = pw.chromium.connect_over_cdp(target_cdp_url)
                                            test_ctx = test_browser.new_context(storage_state=state_file_path, accept_downloads=True, no_viewport=True)
                                            test_pg = test_ctx.new_page()
                                            test_pg.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                                            test_pg.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358", wait_until="domcontentloaded", timeout=15000)
                                            time.sleep(0.6)
                                            reached_portal = (
                                                not is_session_expired(test_pg)
                                                and (
                                                    test_pg.locator("#cmbTreasuryCodeName").count() > 0
                                                    or "rnd-toapprovedbillstreasurywise" in (test_pg.url or "").lower()
                                                )
                                            )
                                            if reached_portal and (curr_epoch > worker_auth_epoch):
                                                log_cb("Session already restored by another worker.", "info")
                                                session_ok = True
                                                reauth_success = True
                                            test_ctx.close()
                                            test_browser.close()
                                        except Exception:
                                            pass
                                            
                                    if not session_ok:
                                        if is_conn_dead and hasattr(cdp_info_dict, "__setitem__"):
                                            log_cb("Relaunching shared Chrome browser process...", "warning")
                                            headful_mode = cdp_info_dict.get("headful", True) if hasattr(cdp_info_dict, "get") else True
                                            new_url, _, _ = launch_shared_cdp_browser(headful=headful_mode, log_cb=log_cb)
                                            if new_url:
                                                cdp_info_dict["cdp_url"] = str(new_url)
                                                target_cdp_url = str(new_url)
                                                log_cb(f"Shared Chrome browser successfully restarted at {new_url}", "success")
                                                
                                        log_cb("Attempting portal re-authentication...", "info")
                                        try:
                                            re_browser = pw.chromium.connect_over_cdp(target_cdp_url)
                                            re_context = re_browser.new_context(accept_downloads=True, no_viewport=True)
                                            re_page = re_context.new_page()
                                            re_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                                            
                                            login_pg = login_portal(re_page, worker_user, worker_pass, log_cb=log_cb, stop_event=stop_event)
                                            if login_pg:
                                                if state_file_path:
                                                    try:
                                                        login_pg.context.storage_state(path=state_file_path)
                                                    except Exception: pass
                                                try:
                                                    from services.voucher_session_manager import session_manager
                                                    session_manager.save_storage_state(login_pg.context)
                                                    session_manager.get_http_session()
                                                except Exception: pass
                                                if hasattr(cdp_info_dict, "__setitem__"):
                                                    cdp_info_dict["auth_epoch"] = int(cdp_info_dict.get("auth_epoch", 0)) + 1
                                                log_cb("Automatic re-login successful! Updated portal session state.", "success")
                                                reauth_success = True
                                            re_context.close()
                                            re_browser.close()
                                        except Exception as login_err:
                                            log_cb(f"Automatic re-login failed: {login_err}", "error")
                                except Exception as re_err:
                                    log_cb(f"Automatic recovery failed: {re_err}", "error")
                                    
                            if reauth_success:
                                current_cdp_url = extract_cdp_url(cdp_info_dict)
                                try:
                                    context.close()
                                except Exception: pass
                                try:
                                    browser.close()
                                except Exception: pass
                                
                                try:
                                    browser = pw.chromium.connect_over_cdp(current_cdp_url)
                                    context = browser.new_context(storage_state=state_file_path if (state_file_path and os.path.exists(state_file_path)) else None, accept_downloads=True, no_viewport=True)
                                    page = context.new_page()
                                    page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                                    worker_auth_epoch = int(cdp_info_dict.get("auth_epoch", 0)) if hasattr(cdp_info_dict, "get") else worker_auth_epoch
                                    log_cb(f"Retrying Voucher {row_data.get('voucher')} with restored session...", "info")
                                    continue
                                except Exception as ctx_err:
                                    log_cb(f"Failed to reconnect worker context: {ctx_err}", "error")
                                    
                        log_cb(f"Voucher {row_data.get('voucher')} failed: {task_err}", "error")
                        result_queue.put(("stats", "fail"))
                        break
                    
            context.close()
            browser.close()
    except Exception as e:
        log_cb(f"Worker crashed: {e}", "error")


def run_scraper(config, log_callback=None, progress_callback=None, stop_event=None):
    import queue
    import threading
    import tempfile
    import shutil
    
    excel_path = config["excel_path"]
    output_dir = config["output_dir"]
    username = config["username"]
    password = config["password"]
    headful = config["headful"]
    download_paybills = config["download_paybills"]
    try:
        threads = int(config.get("threads", 1))
    except ValueError:
        threads = 1
        
    if log_callback: log_callback("Starting IFMIS Voucher Scraper Batch...", "info")
    
    try:
        vouchers = parse_excel_sheet(excel_path, log_cb=log_callback)
    except Exception as e:
        if log_callback: log_callback(f"Failed to parse Excel sheet: {e}", "error")
        return False
        
    if not vouchers:
        if log_callback: log_callback("No valid voucher rows found in spreadsheet.", "error")
        return False
        
    total = len(vouchers)
    
    # Pre-filter already downloaded vouchers to avoid feeding them to browser workers
    pending_vouchers = []
    already_completed_count = 0
    for v in vouchers:
        # Check if an existing folder matching this voucher suffix or serial number already exists in output_dir
        raw_v_str = str(v.get("voucher_raw") or v.get("voucher") or "").replace("\\", "_").replace("/", "_")
        clean_v_check = "".join(c for c in raw_v_str if c.isalnum() or c in (" ", "_", "-")).strip()
        v_s_no = str(v.get("s_no") or "").strip()
        v_vou = str(v.get("voucher") or "").strip()
        v_pad = f"{int(v_vou):04d}" if v_vou.isdigit() else v_vou
        v_unpad = v_vou.lstrip("0") or "0"
        sr_pref = f"{v_s_no}_" if v_s_no else ""

        if os.path.exists(output_dir):
            try:
                vch_low = clean_v_check.lower()
                for item in os.listdir(output_dir):
                    item_path = os.path.join(output_dir, item)
                    if os.path.isdir(item_path):
                        item_low = item.lower()
                        if v.get("folder_name") and item_low == str(v["folder_name"]).lower():
                            v["folder_name"] = item
                            break
                        if sr_pref and item.startswith(sr_pref):
                            rem = item[len(sr_pref):].lower()
                            rem_vch = extract_voucher_token(rem)
                            if rem in (v_pad.lower(), v_unpad.lower(), vch_low) or rem_vch == v_unpad.lower() or rem.endswith(f"_{v_pad.lower()}"):
                                v["folder_name"] = item
                                break
                        is_structured_vch = ("_" in clean_v_check and len(clean_v_check.split("_")) >= 3)
                        if is_structured_vch and (item_low == vch_low or item_low.endswith(f"_{vch_low}")):
                            v["folder_name"] = item
                            break
            except Exception:
                pass

        folder = os.path.join(output_dir, v["folder_name"])
        is_completed, _ = verify_voucher_folder_complete(folder)
                
        if is_completed:
            already_completed_count += 1
        else:
            pending_vouchers.append(v)
            
    if already_completed_count > 0:
        msg = f"Fast-skipping {already_completed_count} already downloaded voucher(s). {len(pending_vouchers)} remaining to process."
        if log_callback: log_callback(msg, "info")
        
    if not pending_vouchers:
        msg = f"All {total} vouchers have already been downloaded! Batch complete."
        if log_callback: log_callback(msg, "success")
        if progress_callback:
            progress_callback({
                "current": total,
                "total": total,
                "success": total,
                "fail": 0
            })
        return True

    success_count = already_completed_count
    fail_count = 0
    
    if progress_callback:
        progress_callback({
            "current": already_completed_count,
            "total": total,
            "success": success_count,
            "fail": fail_count
        })
    
    keep_alive = bool(config.get("keep_alive", True))
    if threads <= 1:
        with sync_playwright() as pw:
            chrome_args = ["--start-maximized"]
            kwargs = {
                "headless": not headful,
                "args": chrome_args
            }
            if sys.platform == "win32":
                chrome_paths = [
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
                ]
                for path in chrome_paths:
                    if os.path.exists(path):
                        kwargs["channel"] = "chrome"
                        kwargs["executable_path"] = path
                        break
            state_file_path = None
            try:
                from services.voucher_session_manager import session_manager, STATE_FILE_PATH
                if hasattr(session_manager, "_ensure_synced"):
                    session_manager._ensure_synced()
                state_file_path = getattr(session_manager, "state_file_path", None) or STATE_FILE_PATH
                if username and password:
                    session_manager.save_credentials(username, password)
            except Exception:
                pass
            valid_existing_state = state_file_path if (state_file_path and os.path.exists(state_file_path)) else None
            cdp_url, _, _ = launch_shared_cdp_browser(headful=headful, log_cb=log_callback)
            using_cdp = bool(cdp_url)
            browser = pw.chromium.connect_over_cdp(cdp_url) if using_cdp else pw.chromium.launch(**kwargs)
            context = browser.new_context(storage_state=valid_existing_state, accept_downloads=True, no_viewport=True)
            page = context.new_page()
            page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
            
            try:
                active_page = login_portal(page, username, password, log_callback, stop_event)
                if not active_page:
                    if log_callback: log_callback("Login failed or was aborted.", "error")
                    if not keep_alive:
                        try:
                            from services.voucher_session_manager import session_manager
                            session_manager.safe_logout(log_cb=log_callback, silent=True)
                        except Exception:
                            pass
                    return False
                try:
                    from services.voucher_session_manager import session_manager
                    session_manager.save_storage_state(context)
                    session_manager.get_http_session()
                except Exception:
                    pass
                    
                for idx, row in enumerate(pending_vouchers, already_completed_count + 1):
                    if stop_event and stop_event.is_set():
                        if log_callback: log_callback("Automation run cancelled by user request.", "warning")
                        break
                        
                    if progress_callback:
                        progress_callback({
                            "current": idx,
                            "total": total,
                            "success": success_count,
                            "fail": fail_count
                        })
                        
                    success = False
                    for attempt_idx in range(1, 4):
                        try:
                            success = process_voucher(
                                context=context,
                                page=active_page,
                                row_data=row,
                                output_root=output_dir,
                                search_lock=None,
                                pdf_lock=None,
                                download_paybills=download_paybills,
                                log_cb=log_callback,
                                stop_event=stop_event
                            )
                            break
                        except Exception as task_err:
                            err_str = str(task_err).lower()
                            is_conn_dead = isinstance(task_err, BrowserConnectionDeadError) or is_browser_connection_dead(task_err)
                            is_session_err = False
                            if not is_conn_dead:
                                try:
                                    is_session_err = (
                                        isinstance(task_err, SessionExpiredError)
                                        or "session expired" in err_str
                                        or "logged out" in err_str
                                        or is_context_session_expired(context, active_page)
                                    )
                                except Exception as check_e:
                                    if is_browser_connection_dead(check_e):
                                        is_conn_dead = True

                            if (is_conn_dead or is_session_err) and attempt_idx < 3 and username and password:
                                if is_conn_dead:
                                    if log_callback: log_callback(f"Browser connection lost for Voucher {row.get('voucher')}. Relaunching & auto-logging in...", "warning")
                                    try:
                                        try: context.close()
                                        except Exception: pass
                                        try: browser.close()
                                        except Exception: pass
                                        browser = pw.chromium.launch(**kwargs)
                                        context = browser.new_context(accept_downloads=True, no_viewport=True)
                                        active_page = context.new_page()
                                        active_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                                    except Exception as relaunch_err:
                                        if log_callback: log_callback(f"Browser relaunch failed: {relaunch_err}", "error")
                                        break
                                else:
                                    if log_callback: log_callback(f"Session expired for Voucher {row.get('voucher')}. Automatic re-authenticating...", "warning")

                                try:
                                    if active_page.is_closed():
                                        active_page = context.new_page()
                                        active_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                                except Exception:
                                    pass

                                relogin_pg = login_portal(active_page, username, password, log_callback, stop_event)
                                if relogin_pg:
                                    active_page = relogin_pg
                                    for extra_p in list(context.pages):
                                        if extra_p != active_page:
                                            try: extra_p.close()
                                            except Exception: pass
                                    try:
                                        from services.voucher_session_manager import session_manager
                                        session_manager.save_storage_state(context)
                                        session_manager.get_http_session()
                                    except Exception:
                                        pass
                                    if log_callback: log_callback("Automatic re-authentication successful! Retrying voucher...", "success")
                                    continue
                            if log_callback: log_callback(f"Voucher {row.get('voucher')} failed: {task_err}", "error")
                            break
                    if success:
                        success_count += 1
                    else:
                        fail_count += 1
                        
                if progress_callback:
                    progress_callback({
                        "current": total,
                        "total": total,
                        "success": success_count,
                        "fail": fail_count
                    })
            finally:
                try:
                    from services.voucher_session_manager import session_manager
                    session_manager.save_storage_state(context)
                    session_manager.get_http_session()
                except Exception:
                    pass
                try: context.close()
                except Exception: pass
                try: browser.close()
                except Exception: pass
                try:
                    from services.voucher_session_manager import session_manager
                    session_manager.on_batch_finished(keep_alive=keep_alive, log_cb=log_callback)
                except Exception:
                    pass
        return True
    
    else:
        if log_callback: log_callback(f"Initializing {threads} parallel browser workers...", "info")
        
        cdp_url, chrome_proc, cdp_temp_dir = launch_shared_cdp_browser(headful=headful, log_cb=log_callback)
        if not cdp_url:
            if log_callback: log_callback("Failed to launch shared Chrome. Falling back to single-process mode.", "warning")
            config["threads"] = 1
            return run_scraper(config, log_callback, progress_callback, stop_event)
            
        temp_state_dir = None
        try:
            from services.voucher_session_manager import session_manager, STATE_FILE_PATH
            if hasattr(session_manager, "_ensure_synced"):
                session_manager._ensure_synced()
            state_file_path = getattr(session_manager, "state_file_path", None) or STATE_FILE_PATH
            if username and password:
                session_manager.save_credentials(username, password)
        except Exception:
            temp_state_dir = tempfile.mkdtemp(prefix="voud_state_")
            state_file_path = os.path.join(temp_state_dir, "browser_state.json")
        
        login_success = False
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.connect_over_cdp(cdp_url)
                valid_existing_state = state_file_path if (state_file_path and os.path.exists(state_file_path)) else None
                context = browser.new_context(
                    storage_state=valid_existing_state,
                    accept_downloads=True,
                    no_viewport=True
                )
                page = context.new_page()
                page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")
                
                active_page = login_portal(page, username, password, log_callback, stop_event)
                if active_page:
                    context.storage_state(path=state_file_path)
                    try:
                        from services.voucher_session_manager import session_manager
                        session_manager.save_storage_state(context)
                        session_manager.get_http_session()
                    except Exception:
                        pass
                    login_success = True
                    if log_callback: log_callback("Portal session state successfully saved.", "success")
                context.close()
                browser.close()
            except Exception as e:
                if log_callback: log_callback(f"Failed during initial login/session capture: {e}", "error")
                
        if not login_success:
            if not keep_alive:
                try:
                    from services.voucher_session_manager import session_manager
                    session_manager.safe_logout(log_cb=log_callback, silent=True)
                except Exception:
                    try: chrome_proc.terminate()
                    except Exception: pass
                    try: shutil.rmtree(cdp_temp_dir)
                    except Exception: pass
            if temp_state_dir and os.path.exists(temp_state_dir):
                try: shutil.rmtree(temp_state_dir)
                except Exception: pass
            return False
            
        active_stop_event = stop_event if stop_event is not None else threading.Event()
        task_queue = queue.Queue()
        result_queue = queue.Queue()
        search_lock = threading.Lock()
        pdf_lock = threading.Lock()
        reauth_lock = threading.Lock()
        cdp_info_dict = {
            "cdp_url": cdp_url,
            "headful": headful,
            "username": username,
            "password": password,
            "auth_epoch": 0,
        }
        
        for v in pending_vouchers:
            task_queue.put(v)
            
        stop_receiver = threading.Event()
        
        def log_receiver():
            nonlocal success_count, fail_count
            completed = already_completed_count
            while not stop_receiver.is_set():
                try:
                    msg = result_queue.get(timeout=0.1)
                    if msg[0] == 'log':
                        if log_callback:
                            log_callback(msg[1], msg[2])
                    elif msg[0] == 'stats':
                        completed += 1
                        if msg[1] == 'success':
                            success_count += 1
                        else:
                            fail_count += 1
                        if progress_callback:
                            progress_callback({
                                "current": completed,
                                "total": total,
                                "success": success_count,
                                "fail": fail_count
                            })
                except Exception:
                    pass
                    
        receiver_thread = threading.Thread(target=log_receiver, daemon=True)
        receiver_thread.start()
        
        workers = []
        for i in range(1, threads + 1):
            t = threading.Thread(
                target=multiprocess_worker,
                args=(i, cdp_info_dict, state_file_path, task_queue, result_queue, output_dir, download_paybills, search_lock, pdf_lock, username, password, reauth_lock, active_stop_event),
                daemon=True
            )
            workers.append(t)
            t.start()
            if log_callback: log_callback(f"Spawned Worker thread {i}.", "info")
            
        try:
            while any(t.is_alive() for t in workers):
                if active_stop_event.is_set():
                    if log_callback: log_callback("🛑 Stopping all workers due to cancel request...", "warning")
                    while not task_queue.empty():
                        try: task_queue.get_nowait()
                        except Exception: break
                    break
                time.sleep(0.3)
        except KeyboardInterrupt:
            active_stop_event.set()
            while not task_queue.empty():
                try: task_queue.get_nowait()
                except Exception: break
                
        for t in workers:
            try: t.join(timeout=2.0)
            except Exception: pass
            
        time.sleep(0.5)
        stop_receiver.set()
        try:
            receiver_thread.join(timeout=2.0)
        except Exception:
            pass
        
        keep_alive = config.get("keep_alive", True)
        try:
            from services.voucher_session_manager import session_manager
            session_manager.get_http_session()
            session_manager.on_batch_finished(keep_alive=keep_alive, log_cb=log_callback)
        except Exception:
            if not keep_alive:
                try: chrome_proc.terminate()
                except Exception: pass
                try: shutil.rmtree(cdp_temp_dir)
                except Exception: pass

        if temp_state_dir and os.path.exists(temp_state_dir):
            try: shutil.rmtree(temp_state_dir)
            except Exception: pass
        
        if log_callback: log_callback(f"Batch completed. Success: {success_count}, Failed: {fail_count}.", "info")
        return True


def safe_logout(log_cb=None):
    """
    Safely logs out the session from the IFMIS portal server.
    """
    try:
        from services.voucher_session_manager import session_manager
        return session_manager.safe_logout(log_cb=log_cb)
    except Exception:
        return False


# --- Main CLI Execution entry point ---
def main():
    parser = argparse.ArgumentParser(description="Standalone IFMIS Vouchers Scraper (Extracted logic)")
    parser.add_argument("--excel", required=True, help="Path to input Excel spreadsheet containing vouchers list")
    parser.add_argument("--output", default="./downloads", help="Path to output downloads directory (default: ./downloads)")
    parser.add_argument("--user", help="IFMIS portal login username")
    parser.add_argument("--password", help="IFMIS portal login password")
    parser.add_argument("--headful", action="store_true", help="Launch browser in visible headful mode (recommended for CAPTCHAs)")
    parser.add_argument("--no-paybills", action="store_true", help="Disable downloading employee paybill spreadsheet lists")
    parser.add_argument("--threads", type=int, default=1, help="Number of parallel worker processes (default: 1)")
    args = parser.parse_args()

    excel_path = os.path.abspath(args.excel)
    if not os.path.exists(excel_path):
        log_error(f"Excel spreadsheet file not found: {args.excel}")
        sys.exit(1)
        
    username = args.user or os.environ.get("IFMIS_USER")
    password = args.password or os.environ.get("IFMIS_PASSWORD")
    
    if not username or not password:
        log_warning("IFMIS credentials not provided in arguments or environment.")
        username = input("Enter IFMIS Username: ").strip()
        import getpass
        password = getpass.getpass("Enter IFMIS Password: ").strip()
        
    if not username or not password:
        log_error("Username and password are required.")
        sys.exit(1)

    config = {
        "excel_path": excel_path,
        "output_dir": args.output,
        "username": username,
        "password": password,
        "headful": args.headful,
        "download_paybills": not args.no_paybills,
        "threads": args.threads
    }
    
    run_scraper(config)

if __name__ == "__main__":
    main()
