# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 - Shared Common Utilities and Constants
"""
import os
import sys
import math
import json
import uuid
import threading
import datetime
import pandas as pd
import numpy as np

if getattr(sys, 'frozen', False):
    EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    EXE_DIR = BASE_DIR

try:
    from desktop_helper import get_real_desktop, get_all_desktop_dirs
except Exception:
    def get_real_desktop():
        return os.path.join(os.path.expanduser("~"), "Desktop")
    def get_all_desktop_dirs():
        return [get_real_desktop()]

ANALYSER_DIR = os.path.join(BASE_DIR, "POL Analyser")
DOWNLOADER_DIR = os.path.join(BASE_DIR, "POL Downloader")
PAYROLL_DIR = os.path.join(BASE_DIR, "PayRoll Analyser")
VOUD_DIR = os.path.join(BASE_DIR, "web", "voud")
SETTINGS_FILE = os.path.join(EXE_DIR, "settings.json")


def ensure_app_paths(extra_paths=None):
    """Expose sub-package directories on sys.path in source/dev mode only.

    In frozen PyInstaller builds all application modules live inside PYZ.pyz;
    inserting _internal subdirectories ahead of sys._MEIPASS causes
    PyiFrozenFinder to compute a subdirectory prefix and fall back to stale
    on-disk .py/.pyc files from older installations.
    """
    if getattr(sys, "frozen", False):
        _base_norm = os.path.normcase(os.path.abspath(BASE_DIR)) if BASE_DIR else ""
        _blocked = {
            os.path.normcase(os.path.abspath(d))
            for d in tuple(extra_paths or ()) + (ANALYSER_DIR, DOWNLOADER_DIR, PAYROLL_DIR, VOUD_DIR)
            if d
        }
        _blocked.discard(_base_norm)
        sys.path[:] = [
            p for p in sys.path
            if not p or os.path.normcase(os.path.abspath(p)) not in _blocked
        ]
        return
    targets = extra_paths if extra_paths is not None else (ANALYSER_DIR, DOWNLOADER_DIR, PAYROLL_DIR, VOUD_DIR)
    for _d in targets:
        if _d and _d not in sys.path and os.path.isdir(_d):
            sys.path.insert(0, _d)


def load_voud_scraper():
    """Import canonical standalone_voucher_automation in both frozen PYZ and dev mode."""
    ensure_app_paths([VOUD_DIR])
    try:
        import standalone_voucher_automation as scraper
        return scraper
    except ImportError:
        if getattr(sys, "frozen", False):
            raise
        from web.voud import standalone_voucher_automation as scraper
        sys.modules.setdefault("standalone_voucher_automation", scraper)
        return scraper


ensure_app_paths()


def _sanitize_folder_token(value, default="user", allow_hyphen=False):
    extra = (" ", "_", "-") if allow_hyphen else (" ", "_")
    clean = "".join(c for c in str(value or "") if c.isalnum() or c in extra).strip()
    if not allow_hyphen:
        clean = clean.replace(" ", "_").lower()
    return clean or default


def load_runtime_settings(settings=None):
    """Return active settings dict from passed mapping or SETTINGS_FILE on disk."""
    if isinstance(settings, dict):
        return settings
    candidates = [SETTINGS_FILE]
    parent_settings = os.path.join(os.path.dirname(EXE_DIR), "settings.json")
    if parent_settings not in candidates:
        candidates.append(parent_settings)
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


def is_alien_user_profile_path(path: str) -> bool:
    """Return True on Windows when path points inside another Windows user's profile."""
    if sys.platform != "win32" or not path or not isinstance(path, str):
        return False
    try:
        norm = os.path.normpath(os.path.abspath(path)).lower()
        sys_users = os.path.normpath(os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users")).lower()
        current_userprof = os.path.normpath(os.environ.get("USERPROFILE", os.path.expanduser("~"))).lower()
        if norm.startswith(sys_users):
            all_desktops = [os.path.normpath(d).lower() for d in get_all_desktop_dirs() if d]
            if not norm.startswith(current_userprof) and not any(norm.startswith(d) for d in all_desktops):
                return True
    except Exception:
        return False
    return False


def is_desktop_ti_studio_path(path: str) -> bool:
    """Return True when path is Desktop\\TI Studio or inside it for any detected Desktop dir."""
    if not path or not isinstance(path, str):
        return False
    try:
        norm_p = os.path.normcase(os.path.normpath(os.path.abspath(path)))
        for d in get_all_desktop_dirs():
            if not d:
                continue
            ti_desk = os.path.normcase(os.path.normpath(os.path.abspath(os.path.join(d, "TI Studio"))))
            if norm_p == ti_desk or norm_p.startswith(ti_desk + os.sep):
                return True
    except Exception:
        pass
    return False


def is_managed_voud_excel_path(path_val: str, extra_dirs=(), settings=None) -> bool:
    """Return True when path_val is empty, bundled VouD template, legacy Desktop TI Studio sheet, or USER_DATA\\voud path."""
    raw = str(path_val or "").strip()
    if not raw:
        return True
    try:
        norm = os.path.normcase(os.path.normpath(raw))
        managed_suffixes = (
            os.path.normcase(os.path.join("USER_DATA", "voud", "vouchers_to_download.xlsx")),
            os.path.normcase(os.path.join("web", "voud", "vouchers_to_download.xlsx")),
            os.path.normcase(os.path.join("POL Analyser", "VouD", "vouchers_to_download.xlsx")),
        )
        for suffix in managed_suffixes:
            if norm == suffix or norm.endswith(os.sep + suffix):
                return True
        if is_desktop_ti_studio_path(raw):
            if os.path.basename(norm) == "vouchers_to_download.xlsx":
                return True
            configured_root = resolve_configured_storage_root(settings)
            if configured_root and not is_desktop_ti_studio_path(configured_root):
                return True
        for cand in tuple(extra_dirs or ()):
            if not cand:
                continue
            cand_norm = os.path.normcase(os.path.normpath(str(cand)))
            if norm == cand_norm or norm.startswith(cand_norm + os.sep):
                return True
    except Exception:
        return False
    return False


def is_path_safe_and_writable(path: str) -> bool:
    """Validate that a path exists on an accessible drive, is writable, and is not another user's profile."""
    if not path or not isinstance(path, str):
        return False
    try:
        norm = os.path.normpath(os.path.abspath(path))
        drive, _ = os.path.splitdrive(norm)
        if drive and not os.path.exists(drive + os.sep):
            return False

        if is_alien_user_profile_path(norm):
            return False

        probe = norm
        while probe and not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent

        if not probe or not os.path.isdir(probe):
            return False
        if not os.access(probe, os.W_OK):
            return False

        # Probe write access in the existing target or nearest existing parent
        # using a thread-unique temp filename so concurrent checks never collide.
        probe_dir = norm if os.path.isdir(norm) else probe
        test_file = os.path.join(
            probe_dir,
            f".ti_perm_check_{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:8]}.tmp",
        )
        try:
            with open(test_file, "w", encoding="utf-8") as fh:
                fh.write("1")
            return True
        except Exception:
            return False
        finally:
            try:
                if os.path.exists(test_file):
                    os.remove(test_file)
            except Exception:
                pass
    except Exception:
        return False


def extract_base_storage_root(path_str: str, settings=None) -> str:
    """Strip trailing username/treasury segments to recover the configured storage root."""
    if not path_str:
        return ""
    norm = os.path.normpath(str(path_str).strip())
    parts = norm.split(os.sep)
    if len(parts) >= 3:
        cfg = load_runtime_settings(settings)
        raw_treasury = str(cfg.get("current_treasury", "") or "").strip()
        raw_user = str(cfg.get("username", "") or "").strip()
        treasury_tokens = {
            t for t in (raw_treasury.lower(), _sanitize_folder_token(raw_treasury, default="", allow_hyphen=True).lower()) if t
        }
        user_tokens = {
            u for u in (raw_user.lower(), _sanitize_folder_token(raw_user, default="", allow_hyphen=False).lower()) if u
        }
        last_part = parts[-1].lower()
        prev_part = parts[-2].lower()
        if (last_part in treasury_tokens) and (prev_part in user_tokens):
            return os.path.dirname(os.path.dirname(norm))
        if last_part in treasury_tokens:
            return os.path.dirname(norm)
        if last_part in user_tokens:
            return os.path.dirname(norm)
    return norm


def resolve_configured_storage_root(settings=None, mutate_settings: bool = False) -> str:
    """Return user-configured storage_root (or base of downloader_folder) if safe/writable, else ''."""
    cfg = load_runtime_settings(settings)
    desktop = get_real_desktop()
    default_root = os.path.join(desktop, "TI Studio")

    custom_root = str(cfg.get("storage_root") or "").strip()
    if custom_root:
        try:
            norm_c = os.path.normpath(custom_root)
            norm_d = os.path.normpath(desktop)
            if is_alien_user_profile_path(norm_c):
                if mutate_settings and isinstance(cfg, dict):
                    cfg.pop("storage_root", None)
                    if cfg.get("downloader_folder") == custom_root:
                        cfg["downloader_folder"] = ""
            elif is_path_safe_and_writable(norm_c):
                if norm_c.lower().startswith(norm_d.lower()) and "ti studio" in norm_c.lower():
                    return default_root
                return norm_c
        except Exception:
            pass

    custom_dl = str(cfg.get("downloader_folder") or "").strip()
    if custom_dl:
        try:
            norm_dl = os.path.normpath(custom_dl)
            if is_alien_user_profile_path(norm_dl):
                if mutate_settings and isinstance(cfg, dict):
                    cfg["downloader_folder"] = ""
            elif is_path_safe_and_writable(norm_dl):
                extracted = extract_base_storage_root(norm_dl, cfg)
                if is_path_safe_and_writable(extracted):
                    if mutate_settings and isinstance(cfg, dict) and not str(cfg.get("storage_root") or "").strip():
                        cfg["storage_root"] = extracted
                    return extracted
        except Exception:
            pass

    return ""


def resolve_storage_root(settings=None, mutate_settings: bool = False) -> str:
    """Resolve active TI Studio storage root, honoring configured storage_root first."""
    configured = resolve_configured_storage_root(settings, mutate_settings=mutate_settings)
    if configured:
        return configured

    desktop = get_real_desktop()
    default_root = os.path.join(desktop, "TI Studio")
    if is_path_safe_and_writable(default_root):
        return default_root

    home_root = os.path.join(os.path.expanduser("~"), "TI Studio")
    if is_path_safe_and_writable(home_root):
        return home_root

    exe_root = os.path.join(EXE_DIR, "TI Studio Data")
    try:
        os.makedirs(exe_root, exist_ok=True)
        return exe_root
    except Exception:
        return default_root


def resolve_user_treasury_dir(settings=None, username=None, treasury_name=None, create: bool = False, mutate_settings: bool = False) -> str:
    """Resolve <storage_root>/<username>/<treasury> cleanly without duplicating segments (and Web Server workspaces/<user>/data/<treasury>)."""
    cfg = load_runtime_settings(settings)
    base_root = resolve_storage_root(cfg, mutate_settings=mutate_settings)

    uname = username or cfg.get("username", "")
    if not uname:
        try:
            uname = os.getlogin()
        except Exception:
            uname = "user"
    tname = treasury_name or cfg.get("current_treasury", "Bhopal")

    clean_username = _sanitize_folder_token(uname, default="user", allow_hyphen=False)
    clean_treasury = _sanitize_folder_token(tname, default="treasury", allow_hyphen=True)

    norm_b = os.path.normpath(base_root)
    last_part = os.path.basename(norm_b).lower()
    parent_dir = os.path.dirname(norm_b)
    grandparent_dir = os.path.dirname(parent_dir) if parent_dir else ""
    is_web_workspace_data = (
        last_part == "data"
        and os.path.basename(grandparent_dir).lower() == "workspaces"
    )
    if last_part == clean_treasury.lower():
        candidate = norm_b
    elif last_part == clean_username.lower() or is_web_workspace_data:
        candidate = os.path.join(norm_b, clean_treasury)
    else:
        candidate = os.path.join(norm_b, clean_username, clean_treasury)

    chosen = None
    if is_path_safe_and_writable(candidate):
        chosen = candidate
    else:
        configured_root = resolve_configured_storage_root(cfg)
        if configured_root:
            # Never spill silently to Desktop when user configured a custom storage root.
            fallbacks = [
                os.path.join(EXE_DIR, "TI Studio Data", clean_username, clean_treasury),
            ]
        else:
            fallbacks = [
                os.path.join(get_real_desktop(), "TI Studio", clean_username, clean_treasury),
                os.path.join(os.path.expanduser("~"), "TI Studio", clean_username, clean_treasury),
                os.path.join(EXE_DIR, "TI Studio Data", clean_username, clean_treasury),
            ]
        for fb in fallbacks:
            if is_path_safe_and_writable(fb):
                chosen = fb
                break
        if chosen is None:
            chosen = candidate

    if create and chosen:
        os.makedirs(chosen, exist_ok=True)
    return chosen


def resolve_user_data_dir(sub_dir: str = "", settings=None, legacy_base=None, create: bool = True) -> str:
    """Resolve USER_DATA/<sub_dir> under configured storage_root, falling back to EXE_DIR/BASE_DIR."""
    configured = resolve_configured_storage_root(settings)
    root_base = configured if configured else (legacy_base or EXE_DIR or BASE_DIR)
    target = os.path.join(root_base, "USER_DATA", sub_dir) if sub_dir else os.path.join(root_base, "USER_DATA")
    if create:
        try:
            os.makedirs(target, exist_ok=True)
        except Exception:
            fallback_root = legacy_base or EXE_DIR or BASE_DIR
            target = os.path.join(fallback_root, "USER_DATA", sub_dir) if sub_dir else os.path.join(fallback_root, "USER_DATA")
            os.makedirs(target, exist_ok=True)
    return target


def resolve_default_export_dir(settings=None, create: bool = True) -> str:
    """Resolve default report export directory: Web Server export_folder, <storage_root>/Exports when set, else Desktop."""
    cfg = load_runtime_settings(settings)
    if isinstance(cfg, dict):
        explicit_export = str(cfg.get("export_folder") or "").strip()
        if explicit_export:
            norm_exp = os.path.normpath(explicit_export)
            if is_path_safe_and_writable(norm_exp):
                if create:
                    try:
                        os.makedirs(norm_exp, exist_ok=True)
                    except Exception:
                        pass
                return norm_exp
    configured = resolve_configured_storage_root(cfg)
    if configured:
        target = os.path.join(configured, "Exports")
        if create:
            try:
                os.makedirs(target, exist_ok=True)
                return target
            except Exception:
                pass
    desktop = get_real_desktop()
    if desktop and os.path.exists(desktop):
        return desktop
    return os.getcwd()

# Application Identity & Update Constants
APP_NAME = "TI Studio Pro"
APP_VERSION = "3.5.2"
DEFAULT_UPDATE_CONFIG_URL = "https://gist.githubusercontent.com/nitinarya09/1c4b00f71aaca63f51f1f6f180c8cb1c/raw/ti_studio_config.json"
DEFAULT_BUG_REPORT_WEBHOOK_URL = "https://script.google.com/macros/s/AKfycbzRo8xYIy8jX8jUsJ_k8aDMpVXtjmlz98ti6fGP0wsYsKv94jXLwTXIjNPloOd3iOLNbw/exec"



def clean_nans(obj):
    t = type(obj)
    if t is float:
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    elif t is int or t is str or obj is None or t is bool:
        return obj
    elif t is list:
        return [clean_nans(x) for x in obj]
    elif t is dict:
        return {k: clean_nans(v) for k, v in obj.items()}
    elif isinstance(obj, (np.floating, np.integer)):
        val = float(obj) if isinstance(obj, np.floating) else int(obj)
        if isinstance(obj, np.floating) and (math.isnan(val) or math.isinf(val)):
            return None
        return val
    elif isinstance(obj, (datetime.datetime, datetime.date, pd.Timestamp)):
        return str(obj)
    elif isinstance(obj, np.bool_):
        return bool(obj)
    elif isinstance(obj, np.ndarray):
        return [clean_nans(x) for x in obj.tolist()]
    return obj


def clean_df_for_json(df, offset=0, limit=None):
    if df is None or df.empty:
        return [], []

    if offset > 0 or limit is not None:
        end = (offset + limit) if limit is not None else len(df)
        df_clean = df.iloc[offset:end].copy()
    else:
        df_clean = df.copy()

    if df_clean.empty:
        return [], list(df.columns)

    # 1. Coalesce & deduplicate synonymous columns (e.g. 'Account Number' vs 'Account_Number')
    import re
    col_list = list(df_clean.columns)
    norm_map = {}
    for c in col_list:
        k = re.sub(r'[\s_\-\.]+', '', str(c).lower())
        norm_map.setdefault(k, []).append(c)

    cols_to_drop = []
    for k, clist in norm_map.items():
        if len(clist) > 1:
            spaced = [x for x in clist if " " in str(x)]
            primary = spaced[0] if spaced else clist[0]
            for syn in clist:
                if syn != primary:
                    if syn in df_clean.columns and primary in df_clean.columns:
                        try:
                            df_clean[primary] = df_clean[primary].fillna(df_clean[syn])
                        except Exception:
                            pass
                        cols_to_drop.append(syn)
    if cols_to_drop:
        df_clean.drop(columns=cols_to_drop, inplace=True, errors="ignore")

    try:
        import ddo_helper
        first_few = [str(c).lower().replace(" ", "_") for c in df_clean.columns[:4]]
        prioritize_ddo = any("ddo" in c for c in first_few)
        cols_sorted = ddo_helper.canonical_column_sort(df_clean.columns, prioritize_ddo=prioritize_ddo, drop_synonyms=True)
        if cols_sorted:
            valid_cols = [c for c in cols_sorted if c in df_clean.columns]
            df_clean = df_clean[valid_cols]
    except Exception:
        if "Source_File" in df_clean.columns:
            cols = [c for c in df_clean.columns if c != "Source_File"] + ["Source_File"]
            df_clean = df_clean[cols]

        ddo_cols = [c for c in ["DDO_Code", "DDO Code", "DDO_Name", "DDO Name"] if c in df_clean.columns]
        if ddo_cols:
            acc_col = next((c for c in df_clean.columns if "account" in str(c).lower() or str(c).lower() in ("acc", "acc_no")), None)
            other_cols = [c for c in df_clean.columns if c not in ddo_cols]
            if acc_col and acc_col in other_cols:
                acc_idx = other_cols.index(acc_col) + 1
                df_clean = df_clean[other_cols[:acc_idx] + ddo_cols + other_cols[acc_idx:]]

    vlc_int_col_names = [
        'VLC_MONTH', 'VLC_YEAR', 'VLC_SEC_MHCD', 'VLC_VOU_NO', 'VLC_GNCD',
        'VLC_GHCD', 'VLC_SHCD', 'VLC_DHCD', 'VLC_SDCD', 'VLC_DDO_CD'
    ]
    for col in df_clean.columns:
        col_lower = str(col).lower()
        if col in vlc_int_col_names or any(kw in col_lower for kw in ["vlc_month", "vlc_year", "sec_mhcd", "vou_no", "gncd"]):
            def _to_clean_int_val(val):
                if pd.isna(val) or val is None:
                    return None
                try:
                    fv = float(val)
                    if fv == int(fv):
                        return int(fv)
                    return val
                except (ValueError, TypeError):
                    s = str(val).strip()
                    if s.endswith('.0'):
                        s = s[:-2]
                    return int(s) if s.isdigit() else (s if s and s.lower() not in ('nan', 'none', '<na>') else None)
            df_clean[col] = df_clean[col].apply(_to_clean_int_val)

    cols = [c for c in df_clean.columns if not str(c).startswith('_')]
    df_clean = df_clean[cols]
    try:
        # Convert datetime columns to formatted string
        for c in df_clean.select_dtypes(include=['datetime64', 'datetimetz']).columns:
            df_clean[c] = df_clean[c].dt.strftime('%d/%m/%Y').fillna('')
        
        # Replace NaN / Inf with None for standard JSON compliance
        df_clean = df_clean.replace({np.nan: None, np.inf: None, -np.inf: None})
        records = df_clean.to_dict(orient="records")
        return records, cols
    except Exception:
        try:
            records = json.loads(df_clean.to_json(orient="records", date_format="iso"))
            return records, cols
        except Exception:
            return df_clean.to_dict("records"), cols


def fast_vectorized_date_parse(series):
    """
    Ultra-fast C-vectorized date parsing for large DataFrames.
    Avoids Python dateutil row-by-row parsing by trying '%d/%m/%Y' first,
    then '%Y-%m-%d', then '%d-%m-%Y', with fallback only for remaining NaT.
    """
    if series is None or len(series) == 0:
        return series
    dt = pd.to_datetime(series, format="%d/%m/%Y", errors="coerce")
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="%Y-%m-%d", errors="coerce"))
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="%d-%m-%Y", errors="coerce"))
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(series, format="mixed", dayfirst=True, errors="coerce"))
    return dt


class WindowBridgeProxy:
    """
    Proxy window object for Web Server Edition.
    Ensures evaluate_js calls always route to the client browser via WebIPCBridge WebSocket
    when running headless (i.e. self.api._window is None).
    """
    def __init__(self, api):
        self._api = api

    def evaluate_js(self, js_code: str):
        if hasattr(self._api, "evaluate_js"):
            return self._api.evaluate_js(js_code)
        if hasattr(self._api, "ipc") and hasattr(self._api.ipc, "push_js"):
            return self._api.ipc.push_js(js_code)

    def __bool__(self):
        return True


def get_intrinsic_bill_type_sql(flag_num, bt_col, alias="t"):
    """
    Returns an ANSI SQL filter clause ('AND ...', compatible with DuckDB and SQLite)
    enforcing the intrinsic Bill_Type scope of a flag check during SQLite/DuckDB
    detail reconstruction or fallback materialization.
    """
    if not bt_col:
        return ""
    try:
        fn = int(flag_num) if str(flag_num).isdigit() else 0
    except Exception:
        fn = 0

    col_ref = f'{alias}."{bt_col}"' if alias else f'"{bt_col}"'
    cast_expr = f'CAST({col_ref} AS VARCHAR)'

    if fn == 6:
        return f"AND UPPER(TRIM({cast_expr})) = 'FVC BILL'"
    if fn == 7:
        return f"AND UPPER({cast_expr}) LIKE '%DPF/GPF%'"
    if fn == 8:
        return f"AND UPPER({cast_expr}) LIKE '%TA BILL%'"
    if fn == 9:
        return f"AND UPPER({cast_expr}) LIKE '%MEDICAL%'"
    if fn in (10, 11, 13, 14, 15):
        return f"AND LOWER(TRIM({cast_expr})) IN ('pay bill', 'वेतन बिल', 'pay bills')"
    if fn == 12:
        return f"AND (UPPER({cast_expr}) LIKE '%PAY BILL%' OR UPPER({cast_expr}) LIKE '%वेतन%')"
    if fn in (4, 16):
        return (
            f"AND ({col_ref} IS NULL OR ("
            f"LOWER(TRIM({cast_expr})) NOT LIKE 'pay bill%' "
            f"AND LOWER(TRIM({cast_expr})) NOT LIKE 'pension%' "
            f"AND LOWER(TRIM({cast_expr})) NOT LIKE 'वेतन%'))"
        )
    return ""
