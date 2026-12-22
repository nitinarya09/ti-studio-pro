# -*- coding: utf-8 -*-
import os
import sys
import json

# Resolve the folder containing settings.json
if getattr(sys, 'frozen', False):
    EXE_DIR = os.path.dirname(sys.executable)
else:
    # If imported from POL Analyser folder, get parent dir
    _cur = os.path.dirname(os.path.abspath(__file__))
    if os.path.basename(_cur) == "POL Analyser":
        EXE_DIR = os.path.dirname(_cur)
    else:
        EXE_DIR = _cur

SETTINGS_PATH = os.path.join(EXE_DIR, "settings.json")
if not os.path.exists(SETTINGS_PATH):
    _alt = os.path.join(os.path.dirname(EXE_DIR), "settings.json")
    if os.path.exists(_alt):
        SETTINGS_PATH = _alt

DEFAULT_THRESHOLDS = {
    "flag_1_min_names": 2,
    "flag_1_sim_limit": 75.0,
    "flag_2_min_codes": 2,
    "flag_3_min_payments": 2,
    "flag_4_min_duplicates": 2,
    "flag_9_min_bills": 2,
    "flag_9_kw": "DPF/GPF",
    "flag_10_min_diverse": 2,
    "flag_11_kw": "FVC BILL",
    "flag_11_range_1": "19600-20000",
    "flag_11_range_2": "49000-50000",
    "flag_11_range_3": "245000-250000",
    "flag_12_kw": "TA BILL",
    "flag_12_amt_limit": 20000,
    "flag_12_freq_limit": 6,
    "flag_13_kw": "MEDICAL",
    "flag_13_yearly_limit": 100000,
    "flag_13_freq_limit": 6,
    "flag_14_min_names": 2,
    "flag_14_sim_limit": 75.0,
    "flag_14_dev_limit": 25.0,
    "flag_15_min_payments": 2,
    "flag_16_min_vouchers": 2,
    "flag_16_min_amount": 0,
    "flag_16_high_risk_days": 7,
    "flag_16_mod_risk_days": 30,
    "flag_17_min_payments": 2,
    "flag_18_min_codes": 2
}

def load_settings():
    if not os.path.exists(SETTINGS_PATH):
        return {"thresholds": DEFAULT_THRESHOLDS.copy()}
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if "thresholds" not in data:
                data["thresholds"] = DEFAULT_THRESHOLDS.copy()
            else:
                # Merge defaults to ensure all keys exist
                for k, v in DEFAULT_THRESHOLDS.items():
                    if k not in data["thresholds"]:
                        data["thresholds"][k] = v
            return data
    except Exception:
        return {"thresholds": DEFAULT_THRESHOLDS.copy()}

def save_settings(settings_dict):
    try:
        # Load existing settings to preserve other keys (like theme and downloader_folder)
        existing = {}
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            except Exception:
                pass
        
        # Update existing keys
        for k, v in settings_dict.items():
            existing[k] = v
            
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(existing, f, indent=4)
        return True
    except Exception as e:
        print(f"Error saving settings: {e}")
        return False

def get_threshold(key):
    settings = load_settings()
    thresholds = settings.get("thresholds", DEFAULT_THRESHOLDS)
    return thresholds.get(key, DEFAULT_THRESHOLDS.get(key))
