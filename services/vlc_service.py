# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.3 — VLC Service & Direct Database Extractor
Handles Voucher Level Classification (VLC) integration:
1. File-based VLC Import (.xlsx / .csv)
2. Direct Oracle 19c Cloud Database Extractor via headless JDBC bridge (Strictly Read-Only)
3. Pre-configured Query Presets matching SQL Developer workflows
4. POL-to-VLC automated enrichment for Check 32 (Labour) and Check 33 (MH 2245 Aapda)
"""

import os
import re
import sys
import json
import time
import subprocess
import threading
import pandas as pd
import duckdb
from typing import Optional, Dict, Any, Tuple, List
from services.common import clean_nans, clean_df_for_json, get_real_desktop, ensure_app_paths, resolve_user_data_dir


# Oracle 19c connection configuration is strictly externalized (never hardcoded in source/EXEs).
# Precedence:
#   1. Environment variables: VLC_ORACLE_HOST / _PORT / _SERVICE / _URL / _USER / _PASSWORD / _TABLE
#   2. DPAPI CredentialVault (USER_DATA/oracle_vault.bin) or external USER_DATA/oracle_config.json
#   3. User settings persisted in settings_pro.json (password encrypted via CredentialVault)
_BUILTIN_ORACLE_HOST = ""
_BUILTIN_ORACLE_PORT = "1521"
_BUILTIN_ORACLE_SERVICE = ""
_BUILTIN_ORACLE_USER = ""
_BUILTIN_ORACLE_PASSWORD = ""
_BUILTIN_ORACLE_TABLE = "MPAG.TRY_TT0_COMPAY"


def _load_external_oracle_config() -> Dict[str, str]:
    """Loads optional external Oracle defaults from USER_DATA/oracle_vault.bin or oracle_config.json."""
    try:
        from services.common import BASE_DIR
        user_data_dir = resolve_user_data_dir(base_fallback=BASE_DIR, create=False) if "base_fallback" in resolve_user_data_dir.__code__.co_varnames else os.path.join(BASE_DIR, "USER_DATA")
    except Exception:
        user_data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "USER_DATA")

    ext_cfg: Dict[str, str] = {}
    vault_file = os.path.join(user_data_dir, "oracle_vault.bin")
    if os.path.isfile(vault_file):
        try:
            from infrastructure.credential_vault import CredentialVault
            loaded = CredentialVault.load_vault(vault_file)
            if isinstance(loaded, dict):
                ext_cfg.update({k: str(v) for k, v in loaded.items() if v is not None})
        except Exception:
            pass

    json_file = os.path.join(user_data_dir, "oracle_config.json")
    if os.path.isfile(json_file):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if v is not None and not ext_cfg.get(k):
                        ext_cfg[k] = str(v)
        except Exception:
            pass
    return ext_cfg


def _default_oracle_config() -> Dict[str, str]:
    """Builds the Oracle connection config solely from env vars or external USER_DATA config/vault."""
    ext = _load_external_oracle_config()
    host = os.environ.get("VLC_ORACLE_HOST", "").strip() or ext.get("host", "").strip()
    port = os.environ.get("VLC_ORACLE_PORT", "").strip() or ext.get("port", "").strip() or _BUILTIN_ORACLE_PORT
    service_name = os.environ.get("VLC_ORACLE_SERVICE", "").strip() or ext.get("service_name", "").strip()
    url = os.environ.get("VLC_ORACLE_URL", "").strip() or ext.get("url", "").strip()
    if not url and host and service_name:
        url = f"jdbc:oracle:thin:@//{host}:{port}/{service_name}"
    return {
        "url": url,
        "host": host,
        "port": port,
        "service_name": service_name,
        "user": os.environ.get("VLC_ORACLE_USER", "").strip() or ext.get("user", "").strip(),
        "password": os.environ.get("VLC_ORACLE_PASSWORD", "") or ext.get("password", ""),
        "table_name": os.environ.get("VLC_ORACLE_TABLE", "").strip() or ext.get("table_name", "").strip() or _BUILTIN_ORACLE_TABLE,
    }


DEFAULT_ORACLE_CONFIG = _default_oracle_config()


def _missing_oracle_fields(cfg: Dict[str, Any]) -> List[str]:
    """Returns the names of required Oracle connection fields that are blank."""
    required = ("url", "user", "password")
    return [key for key in required if not str(cfg.get(key) or "").strip()]

DISALLOWED_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|EXEC|EXECUTE|CALL|GRANT|REVOKE|CREATE|REPLACE|COMMENT|LOCK|RENAME)\b",
    re.IGNORECASE
)


class VLCService:
    def __init__(self, api):
        self.api = api
        self._lock = threading.RLock()
        self._extract_proc = None
        self._is_extracting = False
        self._cancel_requested = False

    @property
    def _base_dir(self):
        if self.api and hasattr(self.api, "_base_dir") and self.api._base_dir:
            return self.api._base_dir
        if isinstance(self.api, str) and os.path.isdir(self.api):
            return self.api
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _active_settings(self):
        return getattr(self.api, "_settings", None) if self.api else None

    def _get_vlc_extracts_dir(self, create: bool = False) -> str:
        """Returns the USER_DATA/vlc_extracts folder routed under storage_root when configured."""
        return resolve_user_data_dir(
            "vlc_extracts",
            settings=self._active_settings(),
            legacy_base=self._base_dir,
            create=create,
        )

    def _find_latest_vlc_extract(self) -> Optional[str]:
        """Find the newest VLC extract CSV/XLSX across configured storage_root and legacy base dir."""
        search_dirs = []
        primary = self._get_vlc_extracts_dir(create=False)
        if primary:
            search_dirs.append(primary)
        legacy = os.path.join(self._base_dir, "USER_DATA", "vlc_extracts")
        if legacy and os.path.normcase(os.path.abspath(legacy)) != os.path.normcase(os.path.abspath(primary or "")):
            search_dirs.append(legacy)

        candidates = []
        for vlc_dir in search_dirs:
            if not os.path.exists(vlc_dir):
                continue
            for fname in os.listdir(vlc_dir):
                if fname.lower().endswith((".csv", ".xlsx")):
                    candidates.append(os.path.join(vlc_dir, fname))
        if not candidates:
            return None
        candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return candidates[0]

    @property
    def _current_vlc_linked_df(self):
        if self.api and hasattr(self.api, "_current_vlc_linked_df"):
            return self.api._current_vlc_linked_df
        return getattr(self, "_fallback_vlc_linked_df", None)

    @_current_vlc_linked_df.setter
    def _current_vlc_linked_df(self, val):
        if self.api and hasattr(self.api, "_current_vlc_linked_df"):
            self.api._current_vlc_linked_df = val
        else:
            self._fallback_vlc_linked_df = val

    def _push_call(self, func_name, data):
        if self.api and hasattr(self.api, "ipc") and hasattr(self.api.ipc, "push_call"):
            self.api.ipc.push_call(func_name, data)
        elif self.api and hasattr(self.api, "_push_call"):
            self.api._push_call(func_name, data)

    # ── Configurable VLC Connection Manager ────────────────────────────────
    def get_vlc_config(self) -> Dict[str, Any]:
        """Loads VLC Oracle DB config from env / DPAPI vault / settings (decrypting password)."""
        merged = _default_oracle_config()
        try:
            from services.common import ANALYSER_DIR
            ensure_app_paths([ANALYSER_DIR])
            import settings_manager
            saved = settings_manager.get_setting("vlc_connection", "config")
            if saved and isinstance(saved, dict):
                for k, v in saved.items():
                    if k == "password" and v:
                        try:
                            from infrastructure.credential_vault import CredentialVault
                            v = CredentialVault.decrypt_string(str(v))
                        except Exception:
                            pass
                    if v not in (None, "") or not merged.get(k):
                        merged[k] = v
        except Exception:
            pass
        return merged

    def save_vlc_config(self, new_config: Dict[str, Any]) -> Dict[str, Any]:
        """Saves VLC Oracle DB config with DPAPI-encrypted password to vault & settings."""
        try:
            from services.common import ANALYSER_DIR
            ensure_app_paths([ANALYSER_DIR])
            import settings_manager

            current = self.get_vlc_config()
            if not isinstance(new_config, dict):
                return {"error": "Invalid configuration dictionary"}

            host = str(new_config.get("host", current.get("host", ""))).strip()
            port = str(new_config.get("port", current.get("port", "1521"))).strip()
            service_name = str(new_config.get("service_name", current.get("service_name", ""))).strip()
            user = str(new_config.get("user", current.get("user", ""))).strip()
            password = str(new_config.get("password", current.get("password", "")))
            table_name = str(new_config.get("table_name", current.get("table_name", "MPAG.TRY_TT0_COMPAY"))).strip()
            url = str(new_config.get("url", "")).strip()

            if host and service_name and (not url or url == current.get("url")):
                url = f"jdbc:oracle:thin:@//{host}:{port}/{service_name}"
            elif not url:
                url = current.get("url", DEFAULT_ORACLE_CONFIG.get("url", ""))

            current["url"] = url
            current["host"] = host
            current["port"] = port
            current["service_name"] = service_name
            current["user"] = user
            current["password"] = password
            current["table_name"] = table_name

            # Persist encrypted password in DPAPI vault and never store plaintext in settings JSON
            persisted = dict(current)
            if password:
                try:
                    from infrastructure.credential_vault import CredentialVault
                    persisted["password"] = CredentialVault.encrypt_string(password)
                    vault_dir = resolve_user_data_dir("vlc_extracts", settings=self._active_settings(), legacy_base=self._base_dir, create=True)
                    vault_file = os.path.join(os.path.dirname(vault_dir), "oracle_vault.bin")
                    CredentialVault.save_vault(vault_file, current)
                except Exception:
                    pass

            settings_manager.set_setting("vlc_connection", "config", persisted)
            return {"success": True, "config": current}
        except Exception as e:
            return {"error": str(e)}

    # ── Read-Only Security Validation (Layer 1) ───────────────────────────
    @staticmethod
    def validate_readonly_query(sql: str) -> Tuple[bool, str]:
        """
        Enforces strict Read-Only execution.
        Rejects non-SELECT queries, DDL, DML, and statement chaining.
        """
        if not sql or not sql.strip():
            return False, "Query cannot be empty."

        clean = re.sub(r'/\*.*?\*/', ' ', sql, flags=re.DOTALL)
        clean = re.sub(r'--.*', ' ', clean).strip()
        upper = clean.upper()

        if not upper.startswith("SELECT") and not upper.startswith("WITH"):
            return False, "Security Violation: Only SELECT or WITH ... SELECT queries are permitted."

        match = DISALLOWED_KEYWORDS.search(clean)
        if match:
            return False, f"Security Violation: Query contains prohibited modification or DDL keyword '{match.group(1)}'."

        # Block semicolon statement chaining (ignore trailing semicolon)
        clean_semi = clean.rstrip(";").strip()
        without_strings = re.sub(r"'(''|[^'])*'", '', clean_semi)
        if ';' in without_strings:
            stmts = [s.strip() for s in without_strings.split(';') if s.strip()]
            if len(stmts) > 1:
                return False, "Security Violation: Multiple chained SQL statements are not permitted."

        return True, ""

    def _get_java_binary(self) -> str:
        """
        Resolves the Java executable to use.
        Priority:
        1. Bundled Embedded JRE inside application directory ('lib/jre' or 'tools/jre')
        2. System PATH ('javaw.exe' / 'java.exe')
        3. JAVA_HOME / JDK_HOME environment variables
        4. Standard Windows JDK/JRE directories (including Eclipse Temurin, Oracle, Adoptium)
        """
        import shutil
        base = self._base_dir
        exec_dir = os.path.dirname(sys.executable)

        # 1. Bundled Embedded JRE inside application directory (Zero-dependency for target PCs)
        jre_candidates = [
            os.path.join(base, "lib", "jre", "bin", "javaw.exe"),
            os.path.join(base, "lib", "jre", "bin", "java.exe"),
            os.path.join(base, "_internal", "lib", "jre", "bin", "javaw.exe"),
            os.path.join(base, "_internal", "lib", "jre", "bin", "java.exe"),
            os.path.join(exec_dir, "lib", "jre", "bin", "javaw.exe"),
            os.path.join(exec_dir, "lib", "jre", "bin", "java.exe"),
            os.path.join(exec_dir, "_internal", "lib", "jre", "bin", "javaw.exe"),
            os.path.join(exec_dir, "_internal", "lib", "jre", "bin", "java.exe"),
            os.path.join(base, "tools", "jre", "bin", "javaw.exe"),
            os.path.join(base, "tools", "jre", "bin", "java.exe"),
        ]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            jre_candidates.insert(0, os.path.join(meipass, "lib", "jre", "bin", "javaw.exe"))
            jre_candidates.insert(1, os.path.join(meipass, "lib", "jre", "bin", "java.exe"))

        for jre_bin in jre_candidates:
            if os.path.exists(jre_bin):
                return jre_bin

        # 2. System PATH: prefer java for standard I/O pipe streaming (CREATE_NO_WINDOW handles popup prevention)
        java = shutil.which("java")
        if java:
            return java
        if sys.platform == "win32":
            javaw = shutil.which("javaw")
            if javaw:
                return javaw

        # 3. JAVA_HOME / JDK_HOME
        for env_var in ["JAVA_HOME", "JDK_HOME"]:
            home = os.environ.get(env_var)
            if home and os.path.isdir(home):
                for candidate in ["bin/javaw.exe", "bin/java.exe", "bin/java"]:
                    cand_path = os.path.normpath(os.path.join(home, candidate))
                    if os.path.exists(cand_path):
                        return cand_path

        # 4. Standard Windows installation paths (Eclipse Temurin, Oracle, etc.)
        if sys.platform == "win32":
            common_search_roots = [
                r"C:\Program Files\Eclipse Adoptium",
                r"C:\Program Files\Java",
                r"C:\Program Files\Semeru",
                r"C:\Program Files\Amazon Corretto",
                r"C:\Program Files\Microsoft\jdk",
                r"C:\Program Files\Oracle\sqldeveloper\jdk\bin",
                r"C:\Program Files (x86)\Java"
            ]
            for root in common_search_roots:
                if os.path.isdir(root):
                    direct_javaw = os.path.join(root, "javaw.exe")
                    if os.path.exists(direct_javaw):
                        return direct_javaw
                    try:
                        for entry in os.listdir(root):
                            sub_bin = os.path.join(root, entry, "bin", "javaw.exe")
                            if os.path.exists(sub_bin):
                                return sub_bin
                            sub_java = os.path.join(root, entry, "bin", "java.exe")
                            if os.path.exists(sub_java):
                                return sub_java
                    except Exception:
                        pass

        # If not found anywhere, raise descriptive FileNotFoundError
        raise FileNotFoundError(
            "Java Runtime Environment (JRE) was not found on this system. "
            "Connecting to Oracle Cloud over Zscaler requires Java (JRE 17+ or 21+). "
            "Please ensure the bundled JRE in 'lib/jre' is present, or install Eclipse Temurin JRE 21."
        )

    @staticmethod
    def _oracle_subprocess_env(url: str, user: str, password: str) -> Dict[str, str]:
        """Pass Oracle credentials through the child environment, never argv."""
        env = os.environ.copy()
        env["VLC_DB_URL"] = str(url or "")
        env["VLC_DB_USER"] = str(user or "")
        env["VLC_DB_PASSWORD"] = str(password or "")
        return env

    @staticmethod
    def _get_subprocess_kwargs() -> Dict[str, Any]:
        """
        Returns subprocess kwargs that completely prevent console window popup flashes
        across all Windows console hosts, including Windows 11 Windows Terminal.
        """
        kwargs: Dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            kwargs["startupinfo"] = si
        return kwargs

    def _get_bridge_classpath(self) -> Tuple[str, str]:
        """Returns (bridge_cp, ojdbc_path)."""
        base = self._base_dir
        exec_dir = os.path.dirname(sys.executable)
        candidates_ojdbc = [
            os.path.join(base, "lib", "ojdbc11.jar"),
            os.path.join(base, "_internal", "lib", "ojdbc11.jar"),
            os.path.join(base, "ojdbc11.jar"),
            os.path.join(exec_dir, "lib", "ojdbc11.jar"),
            os.path.join(exec_dir, "_internal", "lib", "ojdbc11.jar"),
            os.path.join(exec_dir, "ojdbc11.jar"),
            r"C:\Program Files\Oracle\sqldeveloper\jdbc\lib\ojdbc11.jar",
            r"C:\Users\nitin\My Drive (nitinaryaagmp@gmail.com)\SOFTWARES\VLC KEYS 19c\ojdbc11.jar"
        ]
        ojdbc_path = next((p for p in candidates_ojdbc if os.path.exists(p)), None)
        if not ojdbc_path:
            raise FileNotFoundError(
                "Oracle JDBC driver (ojdbc11.jar) not found. "
                "Please place 'ojdbc11.jar' into the application's 'lib' folder."
            )

        bridge_root = base
        for candidate_root in [base, os.path.join(base, "_internal"), exec_dir, os.path.join(exec_dir, "_internal")]:
            if os.path.exists(os.path.join(candidate_root, "tools", "vlc_bridge", "VlcDbBridge.class")):
                bridge_root = candidate_root
                break

        return bridge_root, ojdbc_path

    # ── Oracle Database Connectivity Check ────────────────────────────────
    def test_oracle_connection(self, custom_config: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Tests live connectivity to Oracle 19c Cloud over ZScaler."""
        cfg = dict(self.get_vlc_config())
        if custom_config and isinstance(custom_config, dict):
            cfg.update(custom_config)
            host = cfg.get("host", "").strip()
            port = cfg.get("port", "1521").strip()
            svc = cfg.get("service_name", "").strip()
            if host and svc and not custom_config.get("url"):
                cfg["url"] = f"jdbc:oracle:thin:@//{host}:{port}/{svc}"

        url = str(cfg.get("url") or "").strip()
        user = str(cfg.get("user") or "").strip()
        pwd = str(cfg.get("password") or "")

        missing = _missing_oracle_fields(cfg)
        if missing:
            return {
                "success": False,
                "status": "unconfigured",
                "error": (
                    "Oracle connection is not configured. Open VLC Settings and enter "
                    "the connection URL (or host/service name), user and password."
                ),
                "missing_fields": missing
            }

        try:
            base_dir, ojdbc_path = self._get_bridge_classpath()
            java_bin = self._get_java_binary()
            cmd = [
                java_bin,
                "-cp",
                f"{base_dir};{ojdbc_path}",
                "tools.vlc_bridge.VlcDbBridge",
                "--test-connection",
                "",
                "",
                ""
            ]

            p = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                env=self._oracle_subprocess_env(url, user, pwd),
                **self._get_subprocess_kwargs()
            )
            out = p.stdout.strip()
            err = p.stderr.strip()

            if p.returncode == 0 and "TEST_OK:" in out:
                json_str = out.split("TEST_OK:", 1)[1].strip()
                data = json.loads(json_str)
                return {
                    "success": True,
                    "status": "connected",
                    "banner": data.get("banner", "Oracle Database 19c Cloud"),
                    "latency_ms": data.get("latency_ms", 0),
                    "message": f"Connected successfully to Oracle Cloud in {data.get('latency_ms', 0)} ms."
                }
            else:
                return {
                    "success": False,
                    "status": "error",
                    "error": err or out or "Connection failed."
                }

        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "status": "timeout",
                "error": "Connection timed out (15s). Please verify that ZScaler is active and connected."
            }
        except Exception as e:
            return {
                "success": False,
                "status": "error",
                "error": str(e)
            }

    # ── Pre-Configured Query Presets ──────────────────────────────────────
    @staticmethod
    def render_sql_template(template: str, params: dict = None) -> str:
        """Substitutes parameter placeholders cleanly without leaving unbound variables."""
        res = template or ""
        p_dict = params or {}
        for k, v in p_dict.items():
            v_str = str(v).strip()
            # Replace {key}
            res = res.replace(f"{{{k}}}", v_str)
            # Replace ':key' with quote
            res = res.replace(f"':{k}'", f"'{v_str}'")
            # Replace :key with quote if string, raw if integer
            if v_str.isdigit():
                res = re.sub(rf":{k}\b", v_str, res)
            else:
                res = re.sub(rf":{k}\b", f"'{v_str}'", res)
        return res

    def get_vlc_presets(self) -> List[Dict[str, Any]]:
        """Returns standard audit presets matching SQL Developer queries with rich parameter metadata."""
        return [
            {
                "id": "p6_treasury_year_range",
                "name": "Treasury & Multi-Year Range Extract (Default)",
                "description": "Extracts vouchers for a specific Treasury Code across multiple Financial Years ordered by date.",
                "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM BETWEEN {fy_from} AND {fy_to}\nORDER BY YEAR_FROM, MONTH_IN, VOU_NO",
                "default_params": {"try_cd": "REW", "fy_from": 2024, "fy_to": 2026},
                "param_meta": [
                    {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "REW", "placeholder": "e.g. REW, GWL, BAL, BPL"},
                    {"key": "fy_from", "label": "From Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"},
                    {"key": "fy_to", "label": "To Financial Year", "type": "number", "default": 2026, "placeholder": "e.g. 2026"}
                ]
            },
            {
                "id": "p6_treasury_period_month",
                "name": "Treasury, Year & Month Scope Extract",
                "description": "Extracts vouchers for a specific Treasury Code across Financial Years and specific Month range (e.g. Months 1 to 12).",
                "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM BETWEEN {fy_from} AND {fy_to}\n  AND MONTH_IN BETWEEN {month_from} AND {month_to}\nORDER BY YEAR_FROM, MONTH_IN, VOU_NO",
                "default_params": {"try_cd": "REW", "fy_from": 2024, "fy_to": 2026, "month_from": 1, "month_to": 12},
                "param_meta": [
                    {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "REW", "placeholder": "e.g. REW, GWL, BAL"},
                    {"key": "fy_from", "label": "From Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"},
                    {"key": "fy_to", "label": "To Year", "type": "number", "default": 2026, "placeholder": "e.g. 2026"},
                    {"key": "month_from", "label": "From Month (1-12)", "type": "number", "default": 1, "placeholder": "1"},
                    {"key": "month_to", "label": "To Month (1-12)", "type": "number", "default": 12, "placeholder": "12"}
                ]
            },
            {
                "id": "p8_inspection_cross_year",
                "name": "Audit Inspection Period (Cross-Year Calendar Scope: e.g. Nov 2025 – May 2026)",
                "description": "Extracts vouchers for an audit inspection period spanning across calendar years (e.g. Nov–Dec 2025 & Jan–May 2026).",
                "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND (\n        (YEAR_IN = {yr1} AND MONTH_IN BETWEEN {m1_from} AND {m1_to})\n     OR (YEAR_IN = {yr2} AND MONTH_IN BETWEEN {m2_from} AND {m2_to})\n  )\nORDER BY YEAR_IN, MONTH_IN, VOU_NO",
                "default_params": {"try_cd": "CHA", "yr1": 2025, "m1_from": 11, "m1_to": 12, "yr2": 2026, "m2_from": 1, "m2_to": 5},
                "param_meta": [
                    {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "CHA", "placeholder": "e.g. CHA, REW, GWL"},
                    {"key": "yr1", "label": "Prior Year (Calendar)", "type": "number", "default": 2025, "placeholder": "2025"},
                    {"key": "m1_from", "label": "Prior Year From Month (1-12)", "type": "number", "default": 11, "placeholder": "11"},
                    {"key": "m1_to", "label": "Prior Year To Month (1-12)", "type": "number", "default": 12, "placeholder": "12"},
                    {"key": "yr2", "label": "Audit Year (Calendar)", "type": "number", "default": 2026, "placeholder": "2026"},
                    {"key": "m2_from", "label": "Audit Year From Month (1-12)", "type": "number", "default": 1, "placeholder": "1"},
                    {"key": "m2_to", "label": "Audit Year To Month (1-12)", "type": "number", "default": 5, "placeholder": "5"}
                ]
            },
            {
                "id": "p6_treasury_specific",
                "name": "Single Treasury Extract (Inspection Scope)",
                "description": "Extracts all vouchers for a single target Treasury Code (e.g. GWL, BAL, SAG, BPL).",
                "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE TRY_CD = '{try_cd}'\n  AND YEAR_FROM = {fy}\nORDER BY YEAR_FROM, MONTH_IN, VOU_NO",
                "default_params": {"try_cd": "GWL", "fy": 2024},
                "param_meta": [
                    {"key": "try_cd", "label": "Treasury Code (3-letter)", "type": "text", "default": "GWL", "placeholder": "e.g. GWL, BAL, BPL, SAG, UJN, REW"},
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p1_full_fy",
                "name": "Complete Financial Year Extract (Statewide)",
                "description": "Extracts entire statewide COMPAY data for selected Financial Year (April to March).",
                "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy}",
                "default_params": {"fy": 2024},
                "param_meta": [
                    {"key": "fy", "label": "Financial Year (April-March)", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p2_dept_all_heads",
                "name": "Department All Heads Extract (e.g. Dept 25 Tribal)",
                "description": "Extracts all voucher classifications for a specific Department Code across the selected FY.",
                "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND SUBSTR(DDO_CD, 4, 2) = '{dept}'",
                "default_params": {"fy": 2024, "dept": "25"},
                "param_meta": [
                    {"key": "dept", "label": "Department Code (2-digit)", "type": "text", "default": "25", "placeholder": "e.g. 25 Tribal, 10 Education"},
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p3_dept_dh11_salaries",
                "name": "Establishment Salaries Only (Detail Head 11)",
                "description": "Extracts establishment salary vouchers (DHCD = '11') for cross-reconciliation with PayBills.",
                "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND SUBSTR(DDO_CD, 4, 2) = '{dept}' AND DHCD = '11'",
                "default_params": {"fy": 2024, "dept": "25"},
                "param_meta": [
                    {"key": "dept", "label": "Department Code (2-digit)", "type": "text", "default": "25", "placeholder": "e.g. 25 Tribal"},
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p4_check_32_labour",
                "name": "Check 32 Enrichment: FVC Labour / Wages (Detail Head 02)",
                "description": "Extracts Detail Head 02 (Wages) vouchers to enrich POL payments lacking Mazdoor/Wages narration.",
                "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND TRIM(DHCD) IN ('02', '2', '002')",
                "default_params": {"fy": 2024},
                "param_meta": [
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p5_check_33_aapda",
                "name": "Check 33 Enrichment: MH 2245 Disaster / Aapda Relief",
                "description": "Extracts Major Head 2245 scheme codes (SHCD) and detail heads for disaster relief audit coverage.",
                "sql_template": "SELECT * FROM MPAG.TRY_TT0_COMPAY WHERE YEAR_FROM = {fy} AND MHCD = '2245'",
                "default_params": {"fy": 2024},
                "param_meta": [
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            },
            {
                "id": "p7_major_head_generic",
                "name": "Target Major Head Extract (e.g. MH 2029, 2049, 2055)",
                "description": "Extracts all vouchers for any custom 4-digit Major Head across the selected FY.",
                "sql_template": "SELECT *\nFROM MPAG.TRY_TT0_COMPAY\nWHERE YEAR_FROM = {fy}\n  AND MHCD = '{mhcd}'\nORDER BY YEAR_FROM, MONTH_IN, VOU_NO",
                "default_params": {"mhcd": "2029", "fy": 2024},
                "param_meta": [
                    {"key": "mhcd", "label": "Major Head (4-digit)", "type": "text", "default": "2029", "placeholder": "e.g. 2029, 2049, 2055, 2210, 2401"},
                    {"key": "fy", "label": "Financial Year", "type": "number", "default": 2024, "placeholder": "e.g. 2024"}
                ]
            }
        ]

    # ── Direct Live Database Extraction ───────────────────────────────────
    def start_vlc_database_extraction(self, preset_id: str = None, custom_sql: str = None, params: dict = None, output_path: str = None):
        """
        Launches background streaming extraction from Oracle 19c Cloud to local CSV/SQLite.
        Emits live IPC progress callbacks.
        """
        with self._lock:
            if self._is_extracting:
                return {"error": "Another VLC extraction is currently in progress."}
            self._is_extracting = True
            self._cancel_requested = False

        # Resolve SQL query
        sql_query = custom_sql
        if preset_id and (preset_id.strip().upper().startswith("SELECT") or preset_id.strip().upper().startswith("WITH")):
            sql_query = preset_id
            preset_id = None

        if not sql_query and preset_id:
            presets = {p["id"]: p for p in self.get_vlc_presets()}
            preset = presets.get(preset_id)
            if not preset:
                with self._lock: self._is_extracting = False
                return {"error": f"Unknown preset ID: {preset_id}"}
            p_dict = params or preset.get("default_params", {})
            sql_query = self.render_sql_template(preset["sql_template"], p_dict)

        # Strip trailing semicolons or whitespace so Oracle JDBC doesn't throw ORA-00933
        sql_query = sql_query.strip().rstrip(";").strip()

        # Auto-correct common table name typos (e.g. letter O instead of number 0 in TT0)
        sql_query = re.sub(r'\bTRY_TTO_COMPAY\b', 'TRY_TT0_COMPAY', sql_query, flags=re.IGNORECASE)
        sql_query = re.sub(r'\bTTO_COMPAY\b', 'TT0_COMPAY', sql_query, flags=re.IGNORECASE)

        # Fix spacing syntax errors: 'MONTH IN BETWEEN' -> 'MONTH_IN BETWEEN'
        sql_query = re.sub(r'\bMONTH\s+IN\s+BETWEEN\b', 'MONTH_IN BETWEEN', sql_query, flags=re.IGNORECASE)
        sql_query = re.sub(r'\bMONTH_\s+IN\b', 'MONTH_IN', sql_query, flags=re.IGNORECASE)

        # Strip outer ORDER BY for streaming bulk extraction: prevents Oracle from blocking for minutes sorting in TEMP tablespace
        sql_query = re.sub(r'\s+ORDER\s+BY\s+[A-Za-z0-9_,\s]+$', '', sql_query, flags=re.IGNORECASE).strip()

        # Fallback sanitize: auto-bind any remaining unbound Oracle variables or {param} placeholders
        default_substitutions = {
            "fy": "2024",
            "fy_from": "2024",
            "fy_to": "2026",
            "month_from": "1",
            "month_to": "12",
            "try_cd": "REW",
            "dept": "25",
            "mhcd": "2245",
            "dhcd": "32"
        }
        for k, v in default_substitutions.items():
            sql_query = sql_query.replace(f"{{{k}}}", v)
            sql_query = sql_query.replace(f"':{k}'", f"'{v}'")
            if v.isdigit():
                sql_query = re.sub(rf":{k}\b", v, sql_query)
            else:
                sql_query = re.sub(rf":{k}\b", f"'{v}'", sql_query)

        # Strict read-only enforcement
        is_valid, reason = self.validate_readonly_query(sql_query)
        if not is_valid:
            with self._lock: self._is_extracting = False
            return {"error": reason}

        # Resolve output path
        target_csv = output_path
        if not target_csv:
            ts = time.strftime("%Y%m%d_%H%M%S")
            target_csv = os.path.join(self._get_vlc_extracts_dir(create=True), f"vlc_extracted_{ts}.csv")
        os.makedirs(os.path.dirname(target_csv), exist_ok=True)

        # Launch background extraction thread
        t = threading.Thread(
            target=self._worker_extract,
            args=(sql_query, target_csv),
            daemon=True,
            name="VLC-DB-Extractor"
        )
        t.start()

        return {
            "status": "started",
            "message": "VLC Database Extraction started in background.",
            "target_file": target_csv,
            "query": sql_query
        }

    def _worker_extract(self, query: str, target_csv: str):
        stop_heartbeat = threading.Event()
        rows_started = False

        def _heartbeat_worker():
            step = 0
            milestones = [
                (2, 10, "Connected to Oracle 19c Cloud. Preparing query execution plan..."),
                (6, 15, "Awaiting database cursor pipeline from Oracle over ZScaler..."),
                (12, 20, "Oracle database is filtering matching vouchers across partitions..."),
                (20, 25, "Still scanning cloud database. Readying streaming buffer..."),
                (30, 30, "Large dataset query in progress over ZScaler tunnel. Streaming shortly..."),
            ]
            while not stop_heartbeat.wait(1.0):
                step += 1
                if rows_started:
                    break
                for delay, pct, msg in milestones:
                    if step == delay and not rows_started:
                        self._push_call("onVlcExtractProgress", {
                            "percent": pct,
                            "message": msg,
                            "rows": 0,
                            "elapsed_s": step
                        })

        t_heartbeat = threading.Thread(target=_heartbeat_worker, daemon=True, name="VLC-Extract-Heartbeat")
        t_heartbeat.start()

        try:
            self._push_call("onVlcExtractProgress", {"percent": 5, "message": "Connecting to Oracle 19c Cloud over ZScaler...", "rows": 0, "elapsed_s": 0})

            base_dir, ojdbc_path = self._get_bridge_classpath()
            cfg = self.get_vlc_config()
            missing = _missing_oracle_fields(cfg)
            if missing:
                raise RuntimeError(
                    "Oracle connection is not configured. Open VLC Settings and enter "
                    "the connection URL (or host/service name), user and password before extracting."
                )
            java_bin = self._get_java_binary()
            vlc_url = str(cfg.get("url") or "").strip()
            vlc_user = str(cfg.get("user") or "").strip()
            vlc_password = str(cfg.get("password") or "")
            cmd = [
                java_bin,
                "-cp",
                f"{base_dir};{ojdbc_path}",
                "tools.vlc_bridge.VlcDbBridge",
                "--extract-query",
                "",
                "",
                "",
                target_csv,
                query
            ]

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=self._oracle_subprocess_env(vlc_url, vlc_user, vlc_password),
                **self._get_subprocess_kwargs()
            )
            with self._lock:
                self._extract_proc = proc

            err_chunks = []
            def _drain_stderr():
                try:
                    for el in proc.stderr:
                        err_chunks.append(el)
                except Exception:
                    pass
            t_err = threading.Thread(target=_drain_stderr, daemon=True, name="VLC-Extract-Stderr")
            t_err.start()

            total_rows = 0
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                if line.startswith("PROGRESS:"):
                    rows_started = True
                    stop_heartbeat.set()
                    parts = line.split(":")
                    if len(parts) >= 3:
                        cnt = int(parts[1])
                        elapsed_s = round(int(parts[2]) / 1000.0, 1)
                        speed = round(cnt / max(elapsed_s, 0.1), 0)
                        self._push_call("onVlcExtractProgress", {
                            "percent": min(85, 30 + int((cnt / 100000.0) * 55)),
                            "rows": cnt,
                            "elapsed_s": elapsed_s,
                            "speed_rps": speed,
                            "message": f"Streaming records: {cnt:,} vouchers fetched ({speed:,.0f} rows/s)..."
                        })
                elif line.startswith("COMPLETE:"):
                    rows_started = True
                    stop_heartbeat.set()
                    parts = line.split(":")
                    if len(parts) >= 4:
                        total_rows = int(parts[1])

            proc.wait()
            stop_heartbeat.set()
            t_err.join(timeout=2.0)

            if proc.returncode != 0:
                err_msg = "".join(err_chunks).strip() or "Extraction failed with non-zero exit code."
                ora_match = re.search(r'(ORA-\d{5}:[^\r\n]+)', err_msg)
                clean_err = ora_match.group(1) if ora_match else (err_msg.splitlines()[-1] if err_msg else "Extraction failed.")
                print(f"[VLC_SERVICE] Oracle extraction error: {clean_err}\nFull stderr:\n{err_msg}")
                self._push_call("onVlcExtractError", {"message": f"Database extraction failed: {clean_err}", "details": err_msg})
                return

            if total_rows == 0:
                self._push_call("onVlcExtractComplete", {
                    "total_rows": 0,
                    "filepath": target_csv,
                    "csv_path": target_csv,
                    "sqlite_path": None,
                    "linked_to_active_session": False,
                    "match_rate": 0,
                    "message": "Extraction completed: 0 VLC records matched the specified query parameters. Please check Treasury Code and Financial Year filter."
                })
                return

            # Ingest extracted CSV into active session DuckDB/SQLite
            self._push_call("onVlcExtractProgress", {"percent": 90, "message": "Indexing and verifying extracted VLC records...", "rows": total_rows})

            # Save extracted dataset as active VLC file in current session
            vlc_db_path = os.path.join(os.path.dirname(target_csv), "vlc_dataset.db")
            con = duckdb.connect()
            try:
                import hardware_config
                hardware_config.configure_duckdb_connection(con)
                con.execute(f"CREATE OR REPLACE TABLE vlc_compay AS SELECT * FROM read_csv_auto('{target_csv.replace('\\', '/')}');")
                con.execute(f"ATTACH '{vlc_db_path.replace('\\', '/')}' AS vlc_target (TYPE SQLITE);")
                con.execute("DROP TABLE IF EXISTS vlc_target.vlc_compay;")
                con.execute("CREATE TABLE vlc_target.vlc_compay AS SELECT * FROM vlc_compay;")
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

            # Set as active VLC in session
            df_sample = pd.read_csv(target_csv, nrows=100)
            self._current_vlc_linked_df = df_sample

            # Auto-link into active POL dataset if currently loaded in POL Analyser
            is_linked = False
            match_rate = None
            try:
                import sqlite3
                ensure_app_paths([os.path.join(self._base_dir, "POL Analyser")])
                import merge_logic, vlc_logic
                pol_db = self.api.get_active_db_path() if (self.api and hasattr(self.api, "get_active_db_path")) else getattr(merge_logic, "DB_NAME", None)
                pol_tbl = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
                if pol_db and os.path.exists(pol_db):
                    conn_chk = sqlite3.connect(pol_db, timeout=30.0)
                    tbl_exists = conn_chk.cursor().execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?;", (pol_tbl,)).fetchone()[0]
                    conn_chk.close()
                    if tbl_exists > 0:
                        self._push_call("onVlcExtractProgress", {"percent": 95, "message": "Auto-linking VLC fields into active POL dataset..."})
                        linked_preview, stats = vlc_logic.link_pol_vlc_data(
                            pol_df=None,
                            vlc_file_path=target_csv,
                            progress_cb=None,
                            sqlite_db_path=pol_db,
                            table_name=pol_tbl
                        )
                        # Re-index SQLite
                        conn_idx = sqlite3.connect(pol_db, timeout=30.0)
                        conn_idx.execute("PRAGMA journal_mode = WAL;")
                        conn_idx.execute("PRAGMA synchronous = NORMAL;")
                        for col in linked_preview.columns:
                            col_norm = str(col).lower().replace(" ", "_").replace(".", "").replace("-", "_")
                            if col_norm in ["account_number", "accountnumber", "account_no", "party_name", "party_code", "bill_type", "vlc_ddo_cd", "voucher_number", "vlc_dhcd", "vlc_shcd"]:
                                conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{pol_tbl}_{col_norm}" ON "{pol_tbl}" ("{col}");')
                        conn_idx.close()

                        # Invalidate in-memory caches so subsequent flag runs reload fresh from SQLite
                        merge_logic._DF_CACHE_RAW = None
                        merge_logic._DF_CACHE_FILTERED = None
                        if hasattr(merge_logic, "clear_memory_caches"):
                            merge_logic.clear_memory_caches(pol_db)
                        if hasattr(self.api, "_current_vlc_linked_df"):
                            self.api._current_vlc_linked_df = linked_preview
                        is_linked = True
                        if stats:
                            match_rate = stats.get("match_rate_pct")
            except Exception as link_err:
                print(f"[VLC_SERVICE] Auto-linking to active POL dataset failed: {link_err}")

            if self.api and hasattr(self.api, "workspace") and hasattr(self.api.workspace, "save_treasury_session_state"):
                try:
                    self.api.workspace.save_treasury_session_state({"last_vlc_file": target_csv})
                except Exception:
                    pass

            complete_msg = (
                f"Successfully extracted {total_rows:,} VLC records and auto-linked with {match_rate}% match rate!"
                if is_linked and match_rate is not None else
                f"Successfully extracted and indexed {total_rows:,} VLC vouchers!"
            )

            self._push_call("onVlcExtractComplete", {
                "total_rows": total_rows,
                "filepath": target_csv,
                "csv_path": target_csv,
                "sqlite_path": vlc_db_path,
                "linked_to_active_session": is_linked,
                "match_rate": match_rate,
                "message": complete_msg
            })

        except Exception as e:
            self._push_call("onVlcExtractError", {"message": f"Extraction error: {str(e)}"})
        finally:
            stop_heartbeat.set()
            with self._lock:
                self._is_extracting = False
                self._extract_proc = None

    def cancel_vlc_extraction(self):
        """Cancels running extraction process."""
        with self._lock:
            if self._extract_proc:
                try:
                    self._extract_proc.terminate()
                except Exception:
                    pass
                self._extract_proc = None
            self._is_extracting = False
            self._cancel_requested = True
        self._push_call("onVlcExtractCancelled", {"message": "VLC Extraction cancelled by user."})
        return {"status": "cancelled"}

    # ── Existing File-Based VLC Ingestion (Preserved 100%) ────────────────
    def link_vlc_dataset(self, pol_df: pd.DataFrame, vlc_file_path: str, progress_cb=None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """
        Link a merged POL dataset with VLC data using vlc_logic.
        Returns (linked_df, vlc_stats).
        Preserved for CSV/Excel file imports.
        """
        ensure_app_paths([os.path.join(self._base_dir, "POL Analyser")])
        import vlc_logic
        linked_df, stats = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_file_path=vlc_file_path, progress_cb=progress_cb)
        self._current_vlc_linked_df = linked_df
        return linked_df, stats

    def get_vlc_scheme_summary(self, linked_df: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
        """Generate high-level summary of scheme heads and voucher coverage."""
        # B-16: If linked_df is not supplied or is just a streaming preview slice (<= 100 rows),
        # query the full active SQLite POL table so total_vouchers and top_schemes represent real totals.
        if linked_df is None or len(linked_df) <= 100:
            try:
                import merge_logic
                sqlite_db_path = (self.api.get_active_db_path() if (self.api and hasattr(self.api, "get_active_db_path")) else None) or getattr(merge_logic, "DB_NAME", None)
                table_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
                if sqlite_db_path and os.path.exists(sqlite_db_path):
                    import sqlite3
                    conn = sqlite3.connect(sqlite_db_path, timeout=30.0)
                    cur = conn.cursor()
                    cur.execute(f'PRAGMA table_info("{table_name}");')
                    cols = [r[1] for r in cur.fetchall()]
                    target_col = None
                    for candidate in ["VLC_SHCD", "SHCD", "Scheme_Head", "scheme_head"]:
                        for c in cols:
                            if c.lower() == candidate.lower():
                                target_col = c
                                break
                        if target_col:
                            break
                    if target_col:
                        cur.execute(f'SELECT count(*) FROM "{table_name}" WHERE "{target_col}" IS NOT NULL AND trim(CAST("{target_col}" AS VARCHAR)) != "";')
                        total_vch = cur.fetchone()[0]
                        if total_vch > 0:
                            cur.execute(f'SELECT "{target_col}", count(*) FROM "{table_name}" WHERE "{target_col}" IS NOT NULL AND trim(CAST("{target_col}" AS VARCHAR)) != "" GROUP BY 1 ORDER BY 2 DESC LIMIT 20;')
                            top = [{"scheme": str(r[0]), "count": int(r[1])} for r in cur.fetchall()]
                            conn.close()
                            return {"total_vouchers": total_vch, "top_schemes": top}
                    conn.close()
            except Exception:
                pass

        df = linked_df if linked_df is not None else self._current_vlc_linked_df
        if df is None or df.empty:
            return {"total_vouchers": 0, "schemes": []}

        scheme_col = None
        for col in ["SHCD", "Scheme_Head", "scheme_head", "Scheme Head", "Scheme_Name", "scheme_name"]:
            if col in df.columns:
                scheme_col = col
                break

        if not scheme_col:
            return {"total_vouchers": len(df), "schemes": []}

        summary = df[scheme_col].value_counts().head(20).to_dict()
        return {
            "total_vouchers": len(df),
            "top_schemes": [{"scheme": str(k), "count": int(v)} for k, v in summary.items()]
        }

    # ── Future VLC Data Mapping Requirements (Rule 2) ─────────────────────
    def ensure_vlc_pol_link(
        self,
        sqlite_db_path: Optional[str] = None,
        table_name: str = "ddo_payments",
        required_heads: Optional[Tuple[str, ...]] = None,
    ) -> bool:
        """
        Verifies whether the POL SQLite table has been enriched with required VLC columns
        (VLC_DHCD, VLC_SHCD, VLC_SEC_MHCD). If missing or unpopulated for the requested check heads,
        auto-detects a matching VLC extract from USER_DATA/vlc_extracts and links it.
        """
        import sqlite3
        if not sqlite_db_path:
            try:
                if self.api and hasattr(self.api, "get_active_db_path"):
                    sqlite_db_path = self.api.get_active_db_path()
                if not sqlite_db_path:
                    import merge_logic
                    sqlite_db_path = getattr(merge_logic, "DB_NAME", None)
                    table_name = getattr(merge_logic, "TABLE_NAME", table_name)
            except Exception:
                pass

        if not sqlite_db_path or not os.path.exists(sqlite_db_path):
            return False

        heads_to_check = tuple(h.upper() for h in (required_heads or ("VLC_DHCD", "VLC_SHCD")))
        try:
            conn = sqlite3.connect(sqlite_db_path, timeout=30.0)
            cur = conn.cursor()
            cur.execute(f'PRAGMA table_info("{table_name}");')
            cols = [row[1].upper() for row in cur.fetchall()]
            if all(h in cols for h in heads_to_check):
                where_clause = " AND ".join(f'"{h}" IS NOT NULL' for h in heads_to_check)
                try:
                    cur.execute(f'SELECT 1 FROM "{table_name}" WHERE {where_clause} LIMIT 1;')
                    has_linked_rows = cur.fetchone() is not None
                except Exception:
                    has_linked_rows = False
                conn.close()
                if has_linked_rows:
                    return True
            else:
                conn.close()
        except Exception as chk_err:
            print(f"[VLC_SERVICE] Failed inspecting POL table schema: {chk_err}")
            return False

        # Search USER_DATA/vlc_extracts for latest VLC file
        target_vlc_file = self._find_latest_vlc_extract()
        if not target_vlc_file:
            return False
        try:
            ensure_app_paths([os.path.join(self._base_dir, "POL Analyser")])
            import vlc_logic
            linked_preview, stats = vlc_logic.link_pol_vlc_data(
                pol_df=None,
                vlc_file_path=target_vlc_file,
                sqlite_db_path=sqlite_db_path,
                table_name=table_name
            )

            # Re-index SQLite for sub-millisecond query performance
            conn_idx = sqlite3.connect(sqlite_db_path, timeout=30.0)
            conn_idx.execute("PRAGMA journal_mode = WAL;")
            conn_idx.execute("PRAGMA synchronous = NORMAL;")
            for col in ["VLC_DHCD", "VLC_SHCD", "VLC_SEC_MHCD", "VLC_VOU_NO", "VLC_DDO_CD"]:
                conn_idx.execute(f'CREATE INDEX IF NOT EXISTS "idx_{table_name}_{col.lower()}" ON "{table_name}" ("{col}");')
            conn_idx.close()

            # Invalidate in-memory caches cleanly via workspace-aware cache helper
            try:
                import merge_logic
                if hasattr(merge_logic, "clear_memory_caches"):
                    merge_logic.clear_memory_caches(sqlite_db_path)
            except Exception:
                pass

            if hasattr(self.api, "_current_vlc_linked_df"):
                self.api._current_vlc_linked_df = linked_preview

            return True
        except Exception as link_err:
            print(f"[VLC_SERVICE] Auto-linking VLC to POL table failed: {link_err}")
            return False

    def enrich_pol_for_check_32_labour(self, pol_df: pd.DataFrame, vlc_df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        """
        Check 32 (FVC Labour Payments) Helper:
        Maps Detail_Head and narration from VLC dataset to enrich POL records.
        """
        if pol_df is None or pol_df.empty:
            return pol_df
        ensure_app_paths([os.path.join(self._base_dir, "POL Analyser")])
        import vlc_logic

        if vlc_df is not None and not vlc_df.empty:
            linked_df, _ = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_df=vlc_df)
            return linked_df

        # Auto-detect latest VLC extract from disk if vlc_df not directly passed
        latest_vlc = self._find_latest_vlc_extract()
        if latest_vlc:
            linked_df, _ = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_file_path=latest_vlc)
            return linked_df
        return pol_df

    def enrich_pol_for_check_33_aapda(self, pol_df: pd.DataFrame, vlc_df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        """
        Check 33 (MH 2245 Aapda Payments) Helper:
        Enriches POL records with Scheme Head codes and detail heads from VLC data.
        """
        if pol_df is None or pol_df.empty:
            return pol_df
        ensure_app_paths([os.path.join(self._base_dir, "POL Analyser")])
        import vlc_logic

        if vlc_df is not None and not vlc_df.empty:
            linked_df, _ = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_df=vlc_df)
            return linked_df

        # Auto-detect latest VLC extract from disk if vlc_df not directly passed
        latest_vlc = self._find_latest_vlc_extract()
        if latest_vlc:
            linked_df, _ = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_file_path=latest_vlc)
            return linked_df
        return pol_df
