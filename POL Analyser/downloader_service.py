import os
import sys
import struct
import marshal
import zlib
import importlib.abc
import importlib.machinery

# Monkey-patch Dialog.accept and Dialog.dismiss to handle potential race conditions
# where the dialog might be auto-dismissed or already closed before playwright
# can execute Page.handleJavaScriptDialog.
try:
    from playwright.sync_api import Dialog, Error
    
    _orig_accept = Dialog.accept
    def _safe_accept(self, prompt_text=None):
        try:
            return _orig_accept(self, prompt_text)
        except Error as e:
            if "No dialog is showing" in str(e):
                print(f"[Dialog Patch] Ignored accept error: {e}")
                return None
            raise e
    Dialog.accept = _safe_accept

    _orig_dismiss = Dialog.dismiss
    def _safe_dismiss(self):
        try:
            return _orig_dismiss(self)
        except Error as e:
            if "No dialog is showing" in str(e):
                print(f"[Dialog Patch] Ignored dismiss error: {e}")
                return None
            raise e
    Dialog.dismiss = _safe_dismiss
except Exception as e_patch:
    print(f"[Dialog Patch] Warning: Failed to apply Dialog monkey-patch: {e_patch}")

# Exception class used for session expired notifications
class SessionExpiredError(Exception):
    pass

class IFMSMetaPathFinder(importlib.abc.MetaPathFinder):
    def __init__(self, exe_path):
        self.exe_path = exe_path
        self.toc = {}
        self.pyz_start = 0
        self._load_toc()
        
    def _load_toc(self):
        with open(self.exe_path, 'rb') as f:
            data = f.read()
        self.pyz_start = data.find(b'PYZ\x00')
        if self.pyz_start == -1:
            raise ValueError("Could not find PYZ magic in ifmis_suite.exe")
        toc_offset = struct.unpack('!i', data[self.pyz_start+8:self.pyz_start+12])[0]
        toc_data = data[self.pyz_start+toc_offset:]
        raw_toc = marshal.loads(toc_data)
        for entry in raw_toc:
            name = entry[0] if isinstance(entry, (list, tuple)) else str(entry)
            self.toc[name] = entry
            
    def find_spec(self, fullname, path, target=None):
        if fullname in self.toc:
            entry = self.toc[fullname]
            details = entry[1]
            is_pkg = False
            if isinstance(details, (list, tuple)):
                is_pkg = (details[0] == 1)
            return importlib.machinery.ModuleSpec(fullname, self, is_package=is_pkg)
        return None
        
    def create_module(self, spec):
        return None
        
    def exec_module(self, module):
        fullname = module.__name__
        entry = self.toc.get(fullname)
        if not entry:
            raise ImportError(f"Cannot find {fullname}")
            
        with open(self.exe_path, 'rb') as f:
            details = entry[1]
            if isinstance(details, (list, tuple)):
                pos = details[1]
                length = details[2]
            else:
                pos = entry[1]
                length = entry[2]
                
            f.seek(self.pyz_start + pos)
            comp_data = f.read(length)
            
        decomp_data = zlib.decompress(comp_data)
        code_obj = marshal.loads(decomp_data)
        module.__file__ = f"<ifmis_suite.exe/{fullname}>"
        
        # Inject standard/custom variables into the module globals before executing
        if fullname == "automation.scrapers.voucher_scraper":
            module.SessionExpiredError = SessionExpiredError
            
        exec(code_obj, module.__dict__)

# Load scraper module from local executable dynamically
_loaded = False
possible_exe_paths = [
    'd:/2.3/IFMIS_Suite_Portable/ifmis_suite.exe',
    'd:/IFMIS_Suite_Portable/ifmis_suite.exe',
    'd:/analyser/dist/PaymentAnalyzer.exe',
    'd:/analyser/PaymentAnalyzer.exe',
    './ifmis_suite.exe',
    './PaymentAnalyzer.exe'
]

for p in possible_exe_paths:
    if os.path.exists(p):
        try:
            sys.meta_path.append(IFMSMetaPathFinder(p))
            from automation.scrapers.voucher_scraper import (
                process_voucher_vch,
                process_voucher_pb,
                _select_bill_type_paybill,
                _click_bill_ref_no_link,
                _download_paybill_for_voucher,
                _get_paybill_folder,
                get_scaled_timeout
            )
            _loaded = True
            break
        except Exception:
            pass

if not _loaded:
    # If the executable wasn't found or loaded, we define dummy stubs to allow import without crashing on start
    def process_voucher_vch(*args, **kwargs):
        raise NotImplementedError("IFMS voucher scraper could not be loaded from ifmis_suite.exe")
    def process_voucher_pb(*args, **kwargs):
        raise NotImplementedError("IFMS paybill scraper could not be loaded from ifmis_suite.exe")
    def _select_bill_type_paybill(*args, **kwargs): pass
    def _click_bill_ref_no_link(*args, **kwargs): pass
    def _download_paybill_for_voucher(*args, **kwargs): pass
    def _get_paybill_folder(*args, **kwargs): pass
    def get_scaled_timeout(self, base_ms): return base_ms

class IFMSDownloaderService:
    # Selector mappings expected by voucher_downloader.py
    selectors = {
        "login_page": {
            "url": "https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp",
            "username_input": "input[name='j_username']",
            "password_input": "input[name='j_password']",
            "captcha_input": "#cpatchaTextBox",
            "submit_button": "#bnSub"
        }
    }

    @property
    def var_voucher_download_paybills(self):
        val = getattr(self.gui_ref, 'var_download_paybills', None)
        if val is not None:
            return val
        class DefaultVar:
            def get(self): return True
        return DefaultVar()

    @property
    def voucher_failed_file(self):
        return getattr(self.gui_ref, 'active_failed_vouchers_file', getattr(self.gui_ref, 'failed_vouchers_file', ''))

    @property
    def voucher_master_report(self):
        return getattr(self.gui_ref, 'active_master_info_file', getattr(self.gui_ref, 'master_info_file', ''))

    @property
    def paybill_failed_file(self):
        return getattr(self.gui_ref, 'active_failed_vouchers_file', getattr(self.gui_ref, 'failed_vouchers_file', ''))

    @property
    def paybill_master_report(self):
        return getattr(self.gui_ref, 'active_master_info_file', getattr(self.gui_ref, 'master_info_file', ''))

    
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
        "SNG": "500", "AGR": "510", "NIW": "520",
    }
    
    def __init__(self, log_func, gui_ref):
        self.log_func = log_func
        self.gui_ref = gui_ref
        
    def log(self, msg):
        self.log_func(msg)
        
    def solve_captcha_ocr(self, page):
        try:
            page.wait_for_function("window.code && window.code.length >= 5", timeout=10000)
            code = page.evaluate("() => window.code")
            if code:
                return str(code).strip()
        except Exception:
            pass
        return ""
        
    def process_voucher(self, page, context, row_data, failed_rows, worker_id=1):
        self.worker_id = worker_id
        
        mode = getattr(self.gui_ref, 'mode', 'voucher')
        if mode == 'voucher':
            return self.process_voucher_vch(page, context, row_data, failed_rows)
        else:
            return self.process_voucher_pb(page, context, row_data, failed_rows)

    def select_dropdown(self, page, selector, code):
        code = str(code).strip().upper()
        # Resolve target numeric code (e.g. '140' or 'GWL' -> '140')
        target_numeric = None
        if code in self.TREASURY_MAP:
            target_numeric = self.TREASURY_MAP[code]
        elif code.isdigit():
            target_numeric = code
        else:
            # Try to match numeric value
            for k, v in self.TREASURY_MAP.items():
                if v == code or int(v) == int(code):
                    target_numeric = v
                    break
        
        if not target_numeric:
            self.log(f"⚠️ Unknown treasury code/abbrev: {code}")
            return False

        try:
            val_int = int(target_numeric)
            target_numeric_str = f"{val_int:03d}"
        except ValueError:
            target_numeric_str = target_numeric
            
        dropdown = page.locator(f"#{selector}")
        dropdown.wait_for(state="attached")
        try:
            page.wait_for_function(f"document.querySelectorAll('#{selector} option').length > 1", timeout=5000)
        except Exception:
            self.log(f"⚠️ Dropdown options not loaded for selector: {selector}")
            return False

        for opt in dropdown.locator("option").all():
            val_attr = opt.get_attribute("value") or ""
            text_val = opt.inner_text().strip()
            
            # Match value contains ~140~ or text starts with '140'
            if f"~{target_numeric_str}~" in val_attr or text_val.startswith(target_numeric_str):
                dropdown.select_option(value=val_attr)
                self.log(f"✅ Selected treasury dropdown option: {text_val}")
                return True
                
        self.log(f"❌ Treasury code '{target_numeric_str}' not found in dropdown.")
        return False

    def safe_fill(self, page, selector, value):
        loc = page.locator(selector)
        loc.wait_for(state="visible", timeout=10000)
        loc.fill(str(value))

    def get_locator_in_frames(self, p_page, selector):
        if p_page.locator(selector).count() > 0:
            return p_page.locator(selector).first
        for frame in p_page.frames:
            if frame.locator(selector).count() > 0:
                return frame.locator(selector).first
        return p_page.locator(selector).first

    def __getattr__(self, name):
        # Delegate any missing attributes to the GUI reference
        return getattr(self.gui_ref, name)

# Bind the scraper methods to the service class
IFMSDownloaderService.process_voucher_vch = process_voucher_vch
IFMSDownloaderService.process_voucher_pb = process_voucher_pb
IFMSDownloaderService._select_bill_type_paybill = _select_bill_type_paybill
IFMSDownloaderService._click_bill_ref_no_link = _click_bill_ref_no_link
IFMSDownloaderService._download_paybill_for_voucher = _download_paybill_for_voucher
IFMSDownloaderService._get_paybill_folder = _get_paybill_folder
IFMSDownloaderService.get_scaled_timeout = get_scaled_timeout
