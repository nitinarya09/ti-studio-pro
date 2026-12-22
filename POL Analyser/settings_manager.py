# -*- coding: utf-8 -*-
import json
import os
import sys

# Resolve SETTINGS_FILE to writable app root (EXE_DIR when frozen, project root in dev)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _MEIPASS_DIR = getattr(sys, "_MEIPASS", _BASE_DIR)
    SETTINGS_FILE = os.path.join(_BASE_DIR, "settings_pro.json")
    if not os.path.exists(SETTINGS_FILE):
        _bundled_settings = os.path.join(_MEIPASS_DIR, "settings_pro.json")
        if os.path.exists(_bundled_settings):
            try:
                import shutil
                shutil.copy2(_bundled_settings, SETTINGS_FILE)
            except Exception:
                SETTINGS_FILE = _bundled_settings
else:
    if os.path.basename(_SCRIPT_DIR) == "POL Analyser":
        _BASE_DIR = os.path.dirname(_SCRIPT_DIR)
    else:
        _BASE_DIR = _SCRIPT_DIR
    SETTINGS_FILE = os.path.join(_BASE_DIR, "settings_pro.json")

DEFAULT_SETTINGS = {
    "global_exclusions": {
        "party_name_keywords": [
            "CEO", "AO", "A O", "ACCOUNTOFFICER",
            "ACCOUNTS OFFICER", "ACCOUNT OFFICER", "ACCOUNTSOFFICER", "RAO",
            "R A O", "RAOS", "COLLECTOR", "DISTRICT MAGISTRATE",
            "SUPERINTENDENT OF POLICE", "COMMANDANT", "DIVISIONAL FOREST OFFICER", "DFO",
            "EXECUTIVE ENGINEER", "SUPERINTENDING ENGINEER", "CHIEF ENGINEER", "DISTRICT TREASURY OFFICER",
            "TREASURY OFFICER", "DTO", "PROJECT OFFICER", "CHIEF MUNICIPAL OFFICER",
            "CMO", "BLOCK DEVELOPMENT OFFICER", "BDO", "SUB DIVISIONAL OFFICER",
            "SDO", "SUB DIVISIONAL MAGISTRATE", "SDM", "TAHSILDAR",
            "TEHSILDAR", "NAIB TAHSILDAR", "MPMKVVCL", "MPMKVV",
            "M P M K V V", "MPPKVVCL", "MPPKVV", "M P P K V V",
            "MPEB", "M P E B", "MPSEB", "MPPTCL",
            "MPPGCL", "MPPMCL", "VIDYUT VITARAN", "VIDYUT VITRAN",
            "ELECTRICITY TRANSMISSION", "POORV KSHETRA VIDYUT", "PASCHIM KSHETRA VIDYUT", "MADHYA KSHETRA VIDYUT",
            "EE O AND M", "EXECUTIVE ENGINEER O AND M", "AO CITY CIRCLE MP M K V V", "AO CASH MPPKVVCL",
            "RAOS OF MPPKVV", "RAO MPPKVV", "REGIONAL ACCT OFFICER JC MPPKVV", "BSNL",
            "B S N L", "BHARAT SANCHAR", "BHARATSANCHAR", "MTNL",
            "M T N L", "MAHANAGAR TELEPHONE", "AO BSNL", "AO CASH BSNL",
            "ACCOUNT OFFICER CASH BSNL", "TELECOM DISTRICT MANAGER", "GMTD BSNL", "POST OFFICE",
            "POSTOFFICE", "POST MASTER", "POSTMASTER", "SPEED POST",
            "SUPERINTENDENT OF POST", "DEPARTMENT OF POSTS", "HEAD POST OFFICE", "GPO",
            "INDIAN POST", "INDIA POST", "RAILTEL", "NPS ACCOUNT FOR DWES",
            "NPS TRUST", "NSDL CRA", "CRA NSDL", "PROTEAN CRA",
            "PROTEAN", "COMMISSIONER PENSION PROVIDENT FUND INSURANCE", "DIRECTOR DOPPFI", "DOPPFI",
            "POLICE SWASTHYA SAHAYTA YOJNA", "POLICE SWASTHYA SAHAYTA", "EPFO", "E P F O",
            "EMPLOYEES PROVIDENT FUND", "RPFC", "ESIC", "E S I C",
            "EMPLOYEES STATE INSURANCE", "GSTN BILL", "GSTN", "GOODS AND SERVICES TAX",
            "COMMISSIONER COMMERCIAL TAX", "COMMERCIAL TAX DEPARTMENT", "COMMERCIAL TAXES", "STATE GST",
            "SGST", "CGST", "INCOME TAX DEPARTMENT", "COMMISSIONER OF INCOME TAX",
            "INCOME TAX", "INCOMETAX", "AO TDS", "TDS CIRCLE",
            "LIC OF INDIA", "LIFE INSURANCE CORPORATION", "POSTAL LIFE INSURANCE", "NEW INDIA ASSURANCE",
            "UNITED INDIA INSURANCE", "ORIENTAL INSURANCE", "NATIONAL INSURANCE", "AGRICULTURE INSURANCE COMPANY",
            "AIC OF INDIA", "NAGAR NIGAM", "MUNICIPAL CORPORATION", "NAGAR PALIKA",
            "NAGAR PALIKA PARISHAD", "MUNICIPAL COUNCIL", "NAGAR PARISHAD", "TOWN MUNICIPALITY",
            "CANTONMENT BOARD", "ZILA PANCHAYAT", "ZILLA PANCHAYAT", "DISTRICT PANCHAYAT",
            "JANPAD PANCHAYAT", "BLOCK PANCHAYAT", "GRAM PANCHAYAT", "CEDMAP",
            "MPLUN", "LAGHU UDYOG NIGAM", "MPRDC", "ROAD DEVELOPMENT CORP",
            "MP POLICE HOUSING", "POLICE HOUSING CORPORATION", "MPPHC", "MP HOUSING AND INFRASTRUCTURE",
            "MP HOUSING BOARD", "MADHYA PRADESH GRIH NIRMAN", "MP JAL NIGAM", "JAL NIGAM MARYADIT",
            "JAL SANSTHAN", "PHE", "PUBLIC HEALTH ENGINEERING", "MPWLC",
            "MP WAREHOUSING", "WAREHOUSING CORPORATION", "MP AGRO", "AGRO INDUSTRIES DEVELOPMENT",
            "MPSTDC", "TOURISM DEVELOPMENT CORPORATION", "VAN VIKAS NIGAM", "FOREST DEVELOPMENT CORPORATION",
            "MP MINING CORPORATION", "KHANIJ NIGAM", "NAGARIK APOORTI NIGAM", "MPSCSC",
            "MARKFED", "MP STATE COOPERATIVE MARKETING", "RAJYA SAHAKARI VIPANAN", "MPCDF",
            "DUGDHA SANGH", "SANCHI MILK", "COOPERATIVE DAIRY FEDERATION", "EPCO",
            "MAPIT", "CRISP", "WALMI", "NORONHA ACADEMY",
            "KHADI GRAMODYOG", "HASTSHILP EVAM HATHKARGHA", "MRIGNAYANEE", "MPSEGC",
            "MPRRDA", "MPUDC", "MPIDC", "AKVN",
            "AUDYOGIK KENDRA VIKAS", "RAJYA BEEJ EVAM FARM", "MP SEEDS CORPORATION", "BEEJ NIGAM",
            "VIKAS PRADHIKARAN", "DEVELOPMENT AUTHORITY", "ROGI KALYAN SAMITI", "RED CROSS SOCIETY",
            "INDIAN RED CROSS", "DISTRICT RED CROSS", "NATIONAL HEALTH MISSION", "NRHM MP",
            "STATE HEALTH SOCIETY", "DISTRICT HEALTH SOCIETY", "ZILA SWASTHYA SAMITI", "MPPHSCL",
            "CIVIL SURGEON", "CHIEF MEDICAL AND HEALTH OFFICER", "CMHO", "SUPERINTENDENT DISTRICT HOSPITAL",
            "MADHYAMIK SHIKSHA MANDAL", "BOARD OF SECONDARY EDUCATION", "MPBSE", "RAJYA SHIKSHA KENDRA",
            "SARVA SHIKSHA ABHIYAN", "SAMAGRA SHIKSHA", "HIGHER EDUCATION DEPARTMENT", "TECHNICAL EDUCATION",
            "RGPV", "BARKATULLAH UNIVERSITY", "BARKATULLAH VISHWAVIDYALAYA", "DEVI AHILYA VISHWAVIDYALAYA",
            "DAVV", "JIWAJI UNIVERSITY", "JIWAJI VISHWAVIDYALAYA", "RANI DURGAVATI VISHWAVIDYALAYA",
            "RDVV", "VIKRAM UNIVERSITY", "AWADHESH PRATAP SINGH UNIVERSITY", "JNKVV",
            "RVSKVV", "MPMSU", "CENTRAL BOARD OF SECONDARY EDUCATION", "KENDRIYA VIDYALAYA SANGATHAN",
            "NAVODAYA VIDYALAYA", "MP STATE LEGAL SERVICES AUTHORITY", "MPSLSA", "DISTRICT LEGAL SERVICES AUTHORITY",
            "DLSA", "HIGH COURT OF MADHYA PRADESH", "REGISTRAR GENERAL HIGH COURT", "STATE ELECTION COMMISSION",
            "DISTRICT ELECTION OFFICER", "MP RAJYA SAHAKARI BANK", "APEX BANK", "DISTRICT CENTRAL COOPERATIVE BANK",
            "DCCB", "ZILA SAHAKARI KENDRIYA BANK", "STATE BANK OF INDIA", "BANK OF INDIA",
            "PUNJAB NATIONAL BANK", "CENTRAL BANK OF INDIA", "UNION BANK OF INDIA", "CANARA BANK",
            "INDIAN BANK", "BANK OF BARODA", "NABARD",
            "M P AGRO", "MP PKVVCL", "MP MKVVCL", "C E O J P", "C E O ZP", "C M O",
            "NAGARPALIKA", "NAGAR PALIK", "NAGARNIGAM", "INCOMTAX",
            "GRAMPANCHYAT", "GRAM PANCHYAT", "JILA PANCHAYAT", "SARPANCH GRAM", "SARPANCH GP", "SARPANCH JANPAD",
            "ALANKIT ASSIGNMENTS", "NHM", "15 TH FINANCE COMMISSION", "FINANCE COMMISSION",
            "DEAN CIMS", "SWASHASHI", "CAMPA MADHYA PRADESH",
            "KARMAKAR MANDAL", "KARMKAR MANDAL", "KARMAKAR KALYAN", "KARMKAR KALYAN",
            "SANNIRMAN", "SANIRMAN", "ZILA SAINIK", "SAINIK BOARD", "SAINIK KALYAN", "SAINIK REST HOUSE",
            "POLICE LINE", "LINE FUND", "POLICE WELFARE", "POLICE VELFEYAR", "POLICE KALYAN",
            "CENTRAL JAIL", "KENDRIYA JAIL", "DISTRICT JAIL", "SUPERINTENDENT JAIL",
            "LOK SHIKSHAN", "SANCHNALAYA", "PUBLIC INSTRUCTION", "DPI BHOPAL",
            "JANJATIYA KARYA", "ADIVASI VIKAS VIBHAG", "ANSADAYI PENSION", "ANSGDAYI PANSION",
            "TROPICAL FOREST", "LIVE STOCK AND POULTRY", "POULTRY DEVOLOPMENT", "BAR COUNCIL OF INDIA",
            "DUGDH SANGH", "DAINIK BHASKAR", "NAIDUNIA", "JAGRAN PRAKASHAN",
            "VAN SURKSHA SAMITI", "VAN SURJHA SAMITI", "GRAM WAN SAMITI",
            "TADARTH SAMITI", "THADART SAMITI", "SAHYOGNI SAMITI",
            "SHAHKARI SAKH SAMITI", "SAHKARI SAKH SAMITI", "SEVA SAHKARI SAMITI",
            "CO OPERATIVE MARKETING", "CO-OPERATIVE MARKETING", "CO MARKETIING",
            "POWERLOOM BUNKAR", "PAWARLOOM BUNKAR", "JANBHAGIDARI", "SMDC", "SMC GOVT",
            "GOVT HSS", "GOVT H S S", "GOVT BOYS", "GOVT GIRLS", "GOVT DEGREE COLLEGE",
            "MODEL HSS", "MODEL SCHOOL", "EXCELLENCE SCHOOL", "EXCILENCE SCHOOL", "SANDIPNI",
            "BOYS ASHRAM", "GIRLS ASHRAM",
            "SELF HELPING GROUP", "SELF HELPING GRUP", "SWASAHAYATA", "SWA SAHAYTA",
            "SS SAMUH", "FSS SAMUH", "MAHILA SAMUH", "AJEEVIKA", "AAJIVEEKA", "SHG", "SGH", "SGJ"
        ],
        "enabled": True
    },
    "flag_1": {
        "similarity_threshold": 0.85,
        "honorific_keywords": "sri, shri, shree, sh, smt, dr, ku, kumari",
        "exclude_commercial_vendors": True
    },
    "flag_2": {
        "min_party_codes": 2,
        "filter_same_beneficiary": True
    },
    "flag_3": {
        "min_payments": 2
    },
    "flag_4": {
        "min_amount": 0.0,
        "amount_deviation": 0.0,
        "parallel_workers": 4
    },
    "flag_5": {
        "min_pay_bill": 0.0,
        "min_fvc_bill": 0.0
    },
    "flag_6": {
        "ranges": "19600-20000, 49000-50000, 245000-250000"
    },
    "flag_7": {
        "min_gpf_bills": 2
    },
    "flag_8": {
        "ta_amount": 20000.0,
        "max_ta_bills": 6
    },
    "flag_9": {
        "yearly_sum": 100000.0
    },
    "flag_10": {
        "similarity_threshold": 0.85,
        "honorific_keywords": "sri, shri, shree, sh, smt, dr, ku, kumari"
    },
    "flag_11": {
        "min_pay_bills": 2
    },
    "flag_12": {
        "high_amount": 200000.0,
        "suspicious_count": 4,
        "suspicious_amount": 300000.0
    },
    "flag_13": {
        "min_amount": 0.0
    },
    "flag_14": {
        "min_party_codes": 2,
        "filter_same_beneficiary": False
    },
    "flag_15": {
        "min_ddos": 2
    },
    "flag_23": {
        "min_amount": 10000.0
    },
    "flag_34": {
        "min_difference": 1.0,
        "discrepancy_type": "all"
    },
    "enabled_checks": {
        "1": True, "2": True, "3": True, "4": True, "5": True, "6": True,
        "7": True, "8": True, "9": True, "10": True, "11": True, "12": True,
        "13": True, "14": True, "15": True, "16": True, "17": True, "18": True,
        "19": True, "20": False, "21": False, "22": False, "23": True, "32": False,
        "33": False, "34": False
    }
}

import copy

_current_settings = copy.deepcopy(DEFAULT_SETTINGS)

def load_settings():
    global _current_settings
    _current_settings = copy.deepcopy(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                for k, v in saved.items():
                    if k in _current_settings and isinstance(_current_settings[k], dict) and isinstance(v, dict):
                        _current_settings[k].update(v)
                    else:
                        _current_settings[k] = copy.deepcopy(v)
            
            # Ensure global_exclusions has full audit keywords coverage
            saved_kws = _current_settings.get("global_exclusions", {}).get("party_name_keywords", [])
            default_kws = DEFAULT_SETTINGS["global_exclusions"]["party_name_keywords"]
            if len(saved_kws) < len(default_kws):
                # Upgrade and merge while preserving any user-added keywords
                merged = list(dict.fromkeys(
                    str(x).strip().upper() for x in (default_kws + saved_kws) if str(x).strip()
                ))
                _current_settings["global_exclusions"]["party_name_keywords"] = merged
                save_settings()

            # Ensure enabled_checks has all standard checks
            if "enabled_checks" not in _current_settings or not isinstance(_current_settings["enabled_checks"], dict):
                _current_settings["enabled_checks"] = copy.deepcopy(DEFAULT_SETTINGS["enabled_checks"])
            else:
                for c_id, val in DEFAULT_SETTINGS["enabled_checks"].items():
                    if str(c_id) not in _current_settings["enabled_checks"]:
                        _current_settings["enabled_checks"][str(c_id)] = val
        except Exception:
            pass

def save_settings():
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(_current_settings, f, indent=4)
    except Exception:
        pass

def get_setting(flag_key, setting_key, default=None):
    try:
        if flag_key in _current_settings and setting_key in _current_settings[flag_key]:
            return _current_settings[flag_key][setting_key]
        if flag_key in DEFAULT_SETTINGS and setting_key in DEFAULT_SETTINGS[flag_key]:
            return DEFAULT_SETTINGS[flag_key][setting_key]
    except Exception:
        pass
    return default

def get_flag_settings(flag_num):
    flag_key = f"flag_{flag_num}" if not str(flag_num).startswith("flag_") else str(flag_num)
    settings = {}
    if flag_key in DEFAULT_SETTINGS and isinstance(DEFAULT_SETTINGS[flag_key], dict):
        settings.update(DEFAULT_SETTINGS[flag_key])
    if flag_key in _current_settings and isinstance(_current_settings[flag_key], dict):
        settings.update(_current_settings[flag_key])
    return settings

def set_setting(flag_key, setting_key, value):
    if flag_key not in _current_settings:
        _current_settings[flag_key] = {}
    _current_settings[flag_key][setting_key] = value
    save_settings()

def append_exclusion_keywords(keywords):
    """
    Appends one or more party keywords to global_exclusions.party_name_keywords.
    Deduplicates (case-insensitive) and saves settings.
    Returns (updated_list, added_items).
    """
    if not keywords:
        return _current_settings.get("global_exclusions", {}).get("party_name_keywords", []), []
    if isinstance(keywords, str):
        keywords = [keywords]

    existing = _current_settings.get("global_exclusions", {}).get("party_name_keywords", [])
    if not isinstance(existing, list):
        existing = []
    existing_lookup = {str(k).strip().upper(): k for k in existing if str(k).strip()}
    
    added = []
    for raw in keywords:
        kw = str(raw).strip()
        if not kw:
            continue
        kw_upper = kw.upper()
        if kw_upper not in existing_lookup:
            existing_lookup[kw_upper] = kw
            existing.append(kw)
            added.append(kw)
            
    if added:
        if "global_exclusions" not in _current_settings:
            _current_settings["global_exclusions"] = {"party_name_keywords": [], "enabled": True}
        _current_settings["global_exclusions"]["party_name_keywords"] = existing
        save_settings()
        
    return existing, added

def is_check_enabled(flag_num):
    flag_str = str(flag_num)
    enabled_map = _current_settings.get("enabled_checks", {})
    if isinstance(enabled_map, dict) and flag_str in enabled_map:
        return bool(enabled_map[flag_str])
    return True

def set_check_enabled(flag_num, enabled):
    if "enabled_checks" not in _current_settings or not isinstance(_current_settings["enabled_checks"], dict):
        _current_settings["enabled_checks"] = copy.deepcopy(DEFAULT_SETTINGS["enabled_checks"])
    _current_settings["enabled_checks"][str(flag_num)] = bool(enabled)
    save_settings()

def get_all_checks_status():
    default_map = copy.deepcopy(DEFAULT_SETTINGS.get("enabled_checks", {}))
    saved_map = _current_settings.get("enabled_checks", {})
    if isinstance(saved_map, dict):
        for k, v in saved_map.items():
            default_map[str(k)] = bool(v)
    return default_map

def get_all_flag_settings_snapshot():
    """Returns a deep copy of all current per-check (flag_*) settings dicts."""
    load_settings()
    return {
        str(k): copy.deepcopy(v)
        for k, v in _current_settings.items()
        if str(k).startswith("flag_") and isinstance(v, dict)
    }

def reset_all_flag_settings(preserve_keys=("global_exclusions", "enabled_checks")):
    """
    Resets all per-check (flag_*) settings back to DEFAULT_SETTINGS while
    preserving global exclusions, enabled checks, and any non-flag settings.
    """
    global _current_settings
    load_settings()
    preserved = {}
    for key in (preserve_keys or ()):
        if key in _current_settings:
            preserved[key] = copy.deepcopy(_current_settings[key])
    for key, val in list(_current_settings.items()):
        if not str(key).startswith("flag_") and key not in preserved:
            preserved[key] = copy.deepcopy(val)
    _current_settings = copy.deepcopy(DEFAULT_SETTINGS)
    for key, val in preserved.items():
        _current_settings[key] = val
    save_settings()
    return True

def restore_flag_settings_snapshot(snapshot):
    """
    Resets all per-check (flag_*) settings to defaults first, then restores a
    specific treasury's saved flag_* snapshot if provided.
    """
    global _current_settings
    reset_all_flag_settings()
    if isinstance(snapshot, dict) and snapshot:
        for k, v in snapshot.items():
            k_str = str(k)
            if k_str.startswith("flag_") and isinstance(v, dict):
                if k_str in _current_settings and isinstance(_current_settings[k_str], dict):
                    _current_settings[k_str].update(copy.deepcopy(v))
                else:
                    _current_settings[k_str] = copy.deepcopy(v)
        save_settings()
    return True

# Load settings initially
load_settings()
