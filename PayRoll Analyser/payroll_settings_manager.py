# -*- coding: utf-8 -*-
import json
import os
import re
import shutil

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

def _user_data_dir():
    """Return a writable per-user folder for settings (never the install dir)."""
    base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    target = os.path.join(base, "TI Studio Pro")
    try:
        os.makedirs(target, exist_ok=True)
    except Exception:
        pass
    return target

# Settings live in %APPDATA%\TI Studio Pro so the app folder can stay read-only
# and source/DB files can be excluded from the packaged build.
_LEGACY_SETTINGS_FILE = os.path.join(_SCRIPT_DIR, "salary_settings.json")
SETTINGS_FILE = os.path.join(_user_data_dir(), "salary_settings.json")

# One-time migration from the old in-app location.
if not os.path.exists(SETTINGS_FILE) and os.path.exists(_LEGACY_SETTINGS_FILE):
    try:
        shutil.copy2(_LEGACY_SETTINGS_FILE, SETTINGS_FILE)
    except Exception:
        pass

DEFAULT_SETTINGS = {
    "flag_1": {
        "bill_types": "default"
    },
    "flag_2": {
        "bill_types": "default",
        "max_increase_pct": 15.0
    },
    "flag_3": {
        "bill_types": "default",
        "hra_rate": 10.0,
        "ias_hra_rate": 20.0
    },
    "flag_4": {
        "bill_types": "default",
        "exclude_arrear_bills": True
    },
    "flag_5": {
        "bill_types": "default"
    },
    "flag_6": {
        "bill_types": "default"
    },
    "flag_7": {
        "bill_types": "default"
    },
    "flag_8": {
        "bill_types": "default",
        "max_tx_count": 14
    },
    "flag_9": {
        "bill_types": "default",
        "max_pay_jump_pct": 15.0
    },
    "flag_10": {
        "bill_types": "default",
        "da_tolerance": 50.0
    },
    "flag_11": {
        "bill_types": "default"
    },
    "flag_101": {
        "bill_types": "default",
        "gpf_rate": 6.0
    },
    "flag_102": {
        "bill_types": "default",
        "taxable_threshold": 1275000.0,
        "tds_percent": 90.0
    }
}

_current_settings = dict(DEFAULT_SETTINGS)
_settings_mtime = None

def load_settings(force=False):
    global _current_settings, _settings_mtime
    if not force and os.path.exists(SETTINGS_FILE):
        try:
            mtime = os.path.getmtime(SETTINGS_FILE)
            if _settings_mtime is not None and mtime == _settings_mtime:
                return
        except Exception:
            pass

    _current_settings = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    if os.path.exists(SETTINGS_FILE):
        try:
            _settings_mtime = os.path.getmtime(SETTINGS_FILE)
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                for k, v in saved.items():
                    if k in _current_settings and isinstance(_current_settings[k], dict) and isinstance(v, dict):
                        _current_settings[k].update(v)
                    else:
                        _current_settings[k] = v
        except Exception:
            pass

def save_settings():
    global _settings_mtime
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(_current_settings, f, indent=4)
        _settings_mtime = os.path.getmtime(SETTINGS_FILE)
    except Exception:
        pass

def get_setting(flag_key, setting_key):
    load_settings()
    try:
        if flag_key in _current_settings and setting_key in _current_settings[flag_key]:
            return _current_settings[flag_key][setting_key]
    except Exception:
        pass
    # Fallback to default
    try:
        return DEFAULT_SETTINGS[flag_key][setting_key]
    except Exception:
        return None

def get_all_settings_for_flag(flag_key):
    load_settings()
    res = dict(DEFAULT_SETTINGS.get(flag_key, {}))
    if flag_key in _current_settings and isinstance(_current_settings[flag_key], dict):
        res.update(_current_settings[flag_key])
    return res

def set_setting(flag_key, setting_key, value):
    load_settings()
    if flag_key not in _current_settings:
        _current_settings[flag_key] = {}
    _current_settings[flag_key][setting_key] = value
    save_settings()

# Initialize once on load
load_settings()

# Standard Paybill Bill Types & Categories for MP IFMS
STANDARD_PAYROLL_BILL_TYPES = [
    "Paybill",
    "GPF Paybill",
    "NPS Paybill",
    "Arrear Paybill",
    "Other Bills",
    "Supplementary Paybill",
    "DA Arrear Bill",
    "Bonus Bill",
    "Leave Encashment",
    "MP State-GPF Paybill",
    "MP State-NPS Paybill",
    "MP State-NPS Arrear Bill",
    "MP State-GPF Remaining 7th Pay Arrear Bill",
    "MP State-NPS DA Arrear Bill",
    "IAS-GPF Paybill",
    "IAS-NPS Paybill",
    "Samvilian Shikshak-NPS Paybill",
    "UGC-GPF Paybill",
    "UGC-NPS Paybill",
    "NoN Regular Paybill",
    "NoN Regular NPS Paybill"
]

def is_default_payroll_bill_type(bt):
    """
    Checks if bt is a regular, non-arrear paybill type.
    Includes both generic Paybill/GPF/NPS and specific MP State/IAS/UGC variants.
    """
    if not bt:
        return False
    bt_lower = str(bt).lower().strip()
    if any(k in bt_lower for k in ("arrear", "supplementary", "withheld", "surrender", "stop salary", "subsistence", "leave salary", "grant", "bonus", "encashment")):
        return False
    target_lowers = [
        "paybill", "pay bill", "regular paybill",
        "gpf paybill", "nps paybill",
        "ias-gpf paybill", "ias-nps paybill",
        "mp state-dpf paybill", "mp state-gpf paybill",
        "ugc-gpf paybill", "mp state-nps paybill",
        "ugc-nps paybill", "samvilian shikshak-nps paybill",
        "non regular paybill", "non regular nps paybill"
    ]
    if bt_lower in target_lowers:
        return True
    if any(k in bt_lower for k in ("paybill", "pay bill")) or (("gpf" in bt_lower or "nps" in bt_lower or "dpf" in bt_lower) and "bill" in bt_lower):
        return True
    return False

def matches_payroll_bill_type(bt_val, selected_bill_types):
    """
    Checks if a row's bill_type matches any of the selected_bill_types.
    Supports exact matching, whitespace/dash-normalized matching, and clean cadre category matching.
    """
    if not bt_val:
        return False
    bt_clean = str(bt_val).strip()
    bt_lower = bt_clean.lower()
    
    # If empty list or empty selection passed (user unchecked all), return False
    if selected_bill_types is None:
        return True
    if isinstance(selected_bill_types, (list, tuple, set)) and len(selected_bill_types) == 0:
        return False
    if isinstance(selected_bill_types, str) and not selected_bill_types.strip():
        return False

    if isinstance(selected_bill_types, str):
        if selected_bill_types.strip().lower() in ("all", "*"):
            return True
        if selected_bill_types.strip().lower() == "default":
            return is_default_payroll_bill_type(bt_val)
        selected_list = [x.strip() for x in selected_bill_types.split(",") if x.strip()]
    else:
        selected_list = [str(x).strip() for x in selected_bill_types if str(x).strip()]

    if not selected_list:
        return False
    if "all" in [x.lower() for x in selected_list] or "*" in selected_list:
        return True
    if "default" in [x.lower() for x in selected_list]:
        return is_default_payroll_bill_type(bt_val)

    selected_lowers = {x.lower() for x in selected_list}

    # 1. Exact match
    if bt_lower in selected_lowers:
        return True

    # 2. Normalized space/hyphen match (e.g. "mp state-gpf paybill" vs "mp state - gpf paybill")
    norm_bt = re.sub(r'[\s\-_]+', ' ', bt_lower).strip()
    for sel in selected_lowers:
        norm_sel = re.sub(r'[\s\-_]+', ' ', sel).strip()
        if norm_bt == norm_sel:
            return True

    # 3. Category matching (targeted and safe, never matching across arrears/regular)
    is_arrear = any(w in bt_lower for w in ("arrear", "supplementary", "withheld", "surrender", "bonus", "encashment"))

    for sel in selected_lowers:
        sel_norm = re.sub(r'[\s\-_]+', ' ', sel).strip()
        sel_is_arrear = "arrear" in sel_norm or "supplementary" in sel_norm

        if is_arrear and not sel_is_arrear:
            # Row is an arrear bill, but user selected a regular bill type -> do NOT match
            continue

        if not is_arrear and sel_is_arrear:
            # Row is regular bill, but user selected an arrear bill type -> do NOT match
            continue

        if sel_norm in ("gpf paybill", "gpf bill") and ("gpf" in norm_bt or "dpf" in norm_bt) and not is_arrear:
            return True
        if sel_norm in ("nps paybill", "nps bill") and "nps" in norm_bt and not is_arrear:
            return True
        if sel_norm in ("arrear paybill", "arrear bill") and is_arrear:
            return True
        if sel_norm in ("other bills", "other bill") and ("other" in norm_bt or "leave salary" in norm_bt or "subsistence" in norm_bt):
            return True
        if sel_norm in ("paybill", "pay bill", "regular paybill") and norm_bt in ("paybill", "pay bill", "regular paybill", "non regular paybill"):
            return True

    return False
