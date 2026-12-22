import threading

# -*- coding: utf-8 -*-

"""

TI Studio Pro v3.0 — Workspace Service

Handles auditor credentials, workspace setup, settings persistence, and file dialogs.

"""

import os

import sys

import json

import datetime

import shutil

import sqlite3

import gc

import re

import webview

from services.common import (

    BASE_DIR, EXE_DIR, SETTINGS_FILE, get_real_desktop, get_all_desktop_dirs, clean_nans,

    is_alien_user_profile_path, is_desktop_ti_studio_path, is_managed_voud_excel_path,

    is_path_safe_and_writable, extract_base_storage_root, resolve_configured_storage_root,

    resolve_user_data_dir, _sanitize_folder_token, WindowBridgeProxy

)

from infrastructure.credential_vault import CredentialVault





class WorkspaceService:

    def __init__(self, api):

        self.api = api

        self._settings_lock = threading.RLock()

        if self.api and isinstance(getattr(self.api, "_settings", None), dict):

            self._sync_session_manager()



    @property

    def _settings(self):

        return self.api._settings



    @property

    def _window(self):

        return self.api._window



    @staticmethod

    def _is_path_safe_and_writable(path: str) -> bool:

        """

        Validates that a path is safe to use and writable by the current process.

        Rejects paths belonging to different Windows user accounts (e.g. C:\\Users\\<other_user>)

        or paths on non-existent drives or with restricted filesystem permissions.

        """

        if not path or not isinstance(path, str):

            return False

        try:

            norm = os.path.normpath(os.path.abspath(path))

            drive, _ = os.path.splitdrive(norm)

            if drive and not os.path.exists(drive + os.sep):

                return False



            if sys.platform == "win32":

                sys_users = os.path.normpath(os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users")).lower()

                current_userprof = os.path.normpath(os.environ.get("USERPROFILE", os.path.expanduser("~"))).lower()

                norm_lower = norm.lower()

                if norm_lower.startswith(sys_users):

                    all_desktops = [os.path.normpath(d).lower() for d in get_all_desktop_dirs() if d]

                    if not norm_lower.startswith(current_userprof) and not any(norm_lower.startswith(d) for d in all_desktops):

                        return False



            probe = norm

            while probe and not os.path.exists(probe):

                parent = os.path.dirname(probe)

                if parent == probe:

                    break

                probe = parent



            if probe and os.path.exists(probe):

                if not os.access(probe, os.W_OK):

                    return False



            os.makedirs(norm, exist_ok=True)

            test_file = os.path.join(norm, f".ti_perm_check_{os.getpid()}.tmp")

            try:

                with open(test_file, "w") as f:

                    f.write("1")

                if os.path.exists(test_file):

                    os.remove(test_file)

                return True

            except Exception:

                return False

        except Exception:

            return False



    # ── Settings ──────────────────────────────────────────────────────────

    def get_settings(self):

        return self._settings



    def save_settings(self, data):

        with self._settings_lock:

            target_file = getattr(self.api, "_settings_file", None) or SETTINGS_FILE

            try:

                should_sync_voud = False

                if isinstance(data, dict) and data is not self._settings:

                    prev_user = self._settings.get("username")

                    prev_tr = self._settings.get("current_treasury")

                    prev_root = self._settings.get("storage_root")

                    incoming = dict(data)

                    existing_root = str(self._settings.get("storage_root") or "").strip()

                    if "storage_root" in incoming:

                        inc_root = str(incoming.get("storage_root") or "").strip()

                        if not inc_root and existing_root and not is_alien_user_profile_path(existing_root):

                            incoming.pop("storage_root", None)

                            incoming.pop("downloader_folder", None)

                        elif (

                            existing_root

                            and not is_desktop_ti_studio_path(existing_root)

                            and not is_alien_user_profile_path(existing_root)

                            and is_desktop_ti_studio_path(inc_root)

                        ):

                            # Never allow stale frontend appSettings to revert a custom storage_root back to Desktop

                            incoming.pop("storage_root", None)

                            incoming.pop("downloader_folder", None)

                    if "downloader_folder" in incoming and not str(incoming.get("downloader_folder") or "").strip():

                        if str(self._settings.get("downloader_folder") or "").strip() and existing_root:

                            incoming.pop("downloader_folder", None)

                    self._settings.update(incoming)

                    should_sync_voud = (

                        self._settings.get("username") != prev_user

                        or self._settings.get("current_treasury") != prev_tr

                        or self._settings.get("storage_root") != prev_root

                    )

                elif isinstance(data, dict):

                    self._settings.update(data)

                tmp_path = target_file + ".tmp"
                settings_to_disk = dict(self._settings)
                if isinstance(settings_to_disk.get("last_selected_files"), list) and len(settings_to_disk["last_selected_files"]) > 50:
                    settings_to_disk["last_selected_files"] = settings_to_disk["last_selected_files"][:50]

                with open(tmp_path, "w", encoding="utf-8") as f:

                    json.dump(settings_to_disk, f, indent=4, ensure_ascii=False)

                    f.flush()

                    try:

                        os.fsync(f.fileno())

                    except Exception:

                        pass

                os.replace(tmp_path, target_file)

                if target_file != SETTINGS_FILE:

                    try:

                        with open(SETTINGS_FILE, "w", encoding="utf-8") as f_def:

                            json.dump(self._settings, f_def, indent=4, ensure_ascii=False)

                    except Exception:

                        pass

                self._sync_session_manager()

                if should_sync_voud:

                    tr_dir = self._get_treasury_dir(create=False)

                    self._sync_voud_output_dir(tr_dir)

                    self._notify_voud_config_reload()

                return True

            except Exception as e:

                try:

                    if os.path.exists(target_file + ".tmp"):

                        os.remove(target_file + ".tmp")

                except Exception:

                    pass

                return {"error": str(e)}



    def save_session_state(self, state):

        try:

            self._settings.update(state)

            self.save_settings(self._settings)

            self.save_treasury_session_state(state)

            return {"status": "success"}

        except Exception as e:

            return {"error": str(e)}



    def log_js_error(self, message):

        print(f"JS ERROR: {message}")

        base_dir = resolve_configured_storage_root(self._settings) or get_real_desktop()

        log_file = os.path.join(base_dir, "TI_Studio_JS_Errors.txt")

        try:

            with open(log_file, "a", encoding="utf-8") as f:

                f.write(f"{datetime.datetime.now()}: {message}\n")

        except Exception:

            pass

        return True



    def _sync_session_manager(self):

        """Synchronize VoucherSessionManager USER_DATA paths with current workspace settings."""

        try:

            from services.voucher_session_manager import session_manager

            session_manager.sync_storage_paths(self._settings)

        except Exception:

            pass



    def _notify_voud_config_reload(self):

        """Reload loaded VouD iframe config so Excel sheet and output dir stay synced."""

        try:

            win = getattr(self, "_window", None) or (self.api._window if self.api else None)

            if not win and self.api:

                win = WindowBridgeProxy(self.api)

            if win:

                win.evaluate_js("""

                    try {

                        var iframe = document.getElementById('voud-iframe');

                        if (iframe && iframe.contentWindow && typeof iframe.contentWindow.loadVoudConfig === 'function') {

                            iframe.contentWindow.loadVoudConfig();

                        }

                    } catch (e) {}

                """)

        except Exception:

            pass



    # ── Credentials ────────────────────────────────────────────────────────

    def _get_user_credential_file(self):

        raw_user = self._settings.get("username", "auditor") or "auditor"

        clean_user = "".join(c for c in raw_user if c.isalnum() or c in (' ', '_', '-', '.', '@', '+')).strip('. ').replace(' ', '_').lower()

        if not clean_user:

            clean_user = "auditor"

        user_dir = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_user, "data")

        os.makedirs(user_dir, exist_ok=True)

        return os.path.join(user_dir, "credential.txt")



    def save_credentials(self, username, password):

        try:

            u_str = str(username or "").strip()

            p_str = str(password or "").strip()

            if not u_str:

                return {"error": "Username cannot be empty"}



            cred_file = self._get_user_credential_file()

            target_dir = os.path.dirname(cred_file)

            os.makedirs(target_dir, exist_ok=True)



            # Enterprise DPAPI encrypted vault

            vault_file = os.path.join(target_dir, "credential.vault")

            CredentialVault.save_vault(vault_file, {"username": u_str, "password": p_str})



            # Security Hardening: Only write plaintext fallback if explicitly requested in settings

            allow_plaintext = bool(self._settings.get("allow_plaintext_credentials", False))

            if allow_plaintext:

                with open(cred_file, "w", encoding="utf-8") as f:

                    f.write(f"{u_str}\n{p_str}")



                cred_1 = os.path.join(target_dir, "credential_1.txt")

                try:

                    with open(cred_1, "w", encoding="utf-8") as f:

                        f.write(f"{u_str}\n{p_str}")

                except Exception:

                    pass



                pol_cred = os.path.join(self.api._base_dir, "POL Downloader", "credentials.txt")

                try:

                    with open(pol_cred, "w", encoding="utf-8") as f:

                        f.write(f"{u_str}\n{p_str}")

                except Exception:

                    pass

            else:

                # Clean up legacy unencrypted plaintext credentials from disk

                for legacy_p in (cred_file, os.path.join(target_dir, "credential_1.txt")):

                    if os.path.exists(legacy_p):

                        try:

                            os.remove(legacy_p)

                        except Exception:

                            pass



            self._settings["dl_operator"] = u_str

            self.save_settings(self._settings)

            return {"status": "success", "username": u_str, "file": vault_file, "encrypted_vault": vault_file}

        except Exception as e:

            return {"error": str(e)}



    def load_credentials(self):

        try:

            raw_user = self._settings.get("username", "auditor") or "auditor"

            clean_user = "".join(c for c in raw_user if c.isalnum() or c in (' ', '_', '-', '.', '@', '+')).strip('. ').replace(' ', '_').lower() or "auditor"



            # Check DPAPI encrypted vault first

            primary_file = self._get_user_credential_file()

            target_dir = os.path.dirname(primary_file)

            vault_file = os.path.join(target_dir, "credential.vault")



            if os.path.exists(vault_file):

                data = CredentialVault.load_vault(vault_file)

                if data and "username" in data and "password" in data:

                    return {"username": data["username"], "password": data["password"], "encrypted": True}



            paths_to_try = []

            for d in get_all_desktop_dirs():

                u_dir = os.path.join(d, "TI Studio", clean_user)

                v_path = os.path.join(u_dir, "credential.vault")

                if os.path.exists(v_path):

                    data = CredentialVault.load_vault(v_path)

                    if data and "username" in data and "password" in data:

                        return {"username": data["username"], "password": data["password"], "encrypted": True}

                paths_to_try.append(os.path.join(u_dir, "credential.txt"))

                paths_to_try.append(os.path.join(u_dir, "credential_1.txt"))



            if primary_file not in paths_to_try:

                paths_to_try.insert(0, primary_file)



            cred_file = None

            for p in paths_to_try:

                if os.path.exists(p):

                    cred_file = p

                    break



            if cred_file:

                with open(cred_file, "r", encoding="utf-8") as f:

                    lines = [line.strip() for line in f.readlines()]

                u_val = lines[0] if len(lines) >= 1 else ""

                p_val = lines[1] if len(lines) >= 2 else ""

                # Auto-upgrade legacy credential to DPAPI vault

                if u_val and p_val:

                    CredentialVault.save_vault(vault_file, {"username": u_val, "password": p_val})

                return {"username": u_val, "password": p_val}



            return {"username": "", "password": ""}

        except Exception as e:

            return {"error": str(e), "username": "", "password": ""}



    def save_voucher_credentials(self, username, password):

        return self.save_credentials(username, password)



    def load_voucher_credentials(self):

        return self.load_credentials()



    def save_username(self, name):

        try:

            clean_name = "".join(c for c in name if c.isalnum() or c in (' ', '_', '-', '.', '@', '+')).strip('. ').replace(' ', '_').lower()

            if not clean_name:

                clean_name = "auditor"

            

            self._settings["username"] = name

            

            base_root = self._get_storage_root()

            self._settings["storage_root"] = base_root

            

            treasury = self._settings.get("current_treasury", "Bhopal")

            user_data_dir = self._get_treasury_dir(username=name, treasury_name=treasury)

            try:

                os.makedirs(user_data_dir, exist_ok=True)

            except Exception:

                pass

            

            self._settings["downloader_folder"] = user_data_dir
            try:
                os.makedirs(self._settings["downloader_folder"], exist_ok=True)
            except Exception:
                pass

            self.save_settings(self._settings)

            self._sync_voud_output_dir(user_data_dir)

            self._sync_session_manager()

            self._notify_voud_config_reload()

            return {"username": name, "downloader_folder": user_data_dir, "storage_root": base_root}

        except Exception as e:

            return {"error": str(e)}



    def get_username(self):

        return self._settings.get("username", "Auditor")



    # ── File Dialogs ──────────────────────────────────────────────────────

    def select_folder(self):

        try:

            result = self._window.create_file_dialog(webview.FileDialog.FOLDER)

            if result and len(result) > 0:

                return result[0]

        except Exception:

            pass

        return None



    def select_files(self):

        try:

            file_types = (

                "All Supported Files (*.xlsx;*.xls;*.csv)",

                "Excel Files (*.xlsx;*.xls)",

                "CSV Files (*.csv)",

                "All Files (*.*)",

            )

            result = self._window.create_file_dialog(

                webview.FileDialog.OPEN, allow_multiple=True, file_types=file_types

            )

            if result:

                return list(result)

        except Exception:

            pass

        return []



    def get_excel_files_in_folder(self, folder):

        files = []

        if not folder:

            return files



        excluded_dirs = {'back-up', 'backup', 'exports', 'export', 'output', 'outputs', '__pycache__', '.git', '.pytest_cache'}

        export_file_pattern = re.compile(

            r'^(flag_\d+.*|omnisearch_.*|executive_summary_.*|audit_summary_.*|high_risk_.*|radar_.*|voucher_.*_export.*)\.(xlsx|xls|csv)$',

            re.IGNORECASE

        )



        # Handle list/tuple of paths or folders

        if isinstance(folder, (list, tuple)):

            for item in folder:

                if isinstance(item, str) and item.strip():

                    if os.path.isdir(item):

                        files.extend(self.get_excel_files_in_folder(item))

                    elif item.lower().endswith((".xlsx", ".xls", ".csv")) and not os.path.basename(item).startswith("~"):

                        if not export_file_pattern.match(os.path.basename(item)):

                            files.append(item)

            return sorted(list(dict.fromkeys(files)))



        try:

            if os.path.isfile(folder):

                if folder.lower().endswith((".xlsx", ".xls", ".csv")) and not os.path.basename(folder).startswith("~"):

                    if not export_file_pattern.match(os.path.basename(folder)):

                        return [folder]

                return []

            for root, dirs, filenames in os.walk(folder):

                dirs[:] = [d for d in dirs if d.lower() not in excluded_dirs and not d.startswith('.')]

                for f in filenames:

                    if f.lower().endswith((".xlsx", ".xls", ".csv")) and not f.startswith("~") and not f.startswith("."):

                        if not export_file_pattern.match(f):

                            files.append(os.path.join(root, f))

        except Exception:

            pass

        return sorted(list(dict.fromkeys(files)))



    def save_file_dialog(self, default_name="export.xlsx"):

        try:

            file_types = None

            if default_name.lower().endswith(".csv"):

                file_types = ("CSV Files (*.csv)", "All Files (*.*)")

            elif default_name.lower().endswith((".xlsx", ".xls")):

                file_types = ("Excel Files (*.xlsx)", "All Files (*.*)")

            elif default_name.lower().endswith(".zip"):

                file_types = ("ZIP Archives (*.zip)", "All Files (*.*)")

            elif default_name.lower().endswith(".parquet"):

                file_types = ("Apache Parquet Files (*.parquet)", "All Files (*.*)")

            elif default_name.lower().endswith((".db", ".sqlite", ".sqlite3")):

                file_types = ("SQLite Databases (*.db)", "All Files (*.*)")



            initial_dir = get_real_desktop() or os.path.expanduser("~")

            kwargs = {"save_filename": default_name, "directory": initial_dir}

            if file_types:

                kwargs["file_types"] = file_types



            # Safely grab pywebview window (uses module-level `webview` — never re-import conditionally!)
            win = self._window
            if not win:
                try:
                    if hasattr(webview, 'active_window') and webview.active_window():
                        win = webview.active_window()
                    elif getattr(webview, 'windows', None) and len(webview.windows) > 0:
                        win = webview.windows[0]
                except Exception:
                    win = None

            chosen = None
            had_window = bool(win)
            if win:
                try:
                    dialog_type = getattr(webview, 'FileDialog', webview).SAVE if hasattr(webview, 'FileDialog') else getattr(webview, 'SAVE_DIALOG', 30)
                    result = win.create_file_dialog(dialog_type, **kwargs)
                    if result:
                        chosen = result[0] if isinstance(result, (tuple, list)) else result
                except Exception as ex_win:
                    print(f"[WorkspaceService] win.create_file_dialog error: {ex_win}, trying native tkinter fallback...")
                    try:
                        import tkinter as tk
                        from tkinter import filedialog
                        root = tk.Tk()
                        root.withdraw()
                        root.attributes('-topmost', True)
                        ext_def = os.path.splitext(default_name)[1] or ".xlsx"
                        tk_types = [("All Files (*.*)", "*.*")]
                        if ext_def.lower() == ".csv":
                            tk_types.insert(0, ("CSV Files (*.csv)", "*.csv"))
                        elif ext_def.lower() in (".xlsx", ".xls"):
                            tk_types.insert(0, ("Excel Files (*.xlsx)", "*.xlsx"))
                        elif ext_def.lower() == ".parquet":
                            tk_types.insert(0, ("Parquet Files (*.parquet)", "*.parquet"))
                        elif ext_def.lower() == ".zip":
                            tk_types.insert(0, ("ZIP Archives (*.zip)", "*.zip"))
                        chosen = filedialog.asksaveasfilename(
                            initialdir=initial_dir,
                            initialfile=default_name,
                            defaultextension=ext_def,
                            filetypes=tk_types,
                        ) or None
                        root.destroy()
                    except Exception as ex_tk:
                        print(f"[WorkspaceService] tkinter fallback error: {ex_tk}")
                        win = None

            # Web Server Mode / Headless (no active pywebview window):
            # Save directly into user's private isolated export workspace folder without GUI popups on host
            if not chosen and not had_window and not win:

                export_dir = None

                if hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):

                    export_dir = self.api._settings.get("export_folder")

                if not export_dir:

                    export_dir = os.path.join(BASE_DIR, "USER_DATA", "workspaces", "default", "exports")

                os.makedirs(export_dir, exist_ok=True)



                safe_name = os.path.basename(default_name)

                target_ext = os.path.splitext(default_name)[1].lower()

                if target_ext and not safe_name.lower().endswith(target_ext):

                    safe_name = safe_name.rstrip(".") + target_ext



                chosen = os.path.normpath(os.path.join(export_dir, safe_name))

                # If file already exists and has no timestamp, append unique timestamp to avoid locking

                if os.path.exists(chosen) and "_" not in safe_name:

                    base_n, ext_n = os.path.splitext(safe_name)

                    chosen = os.path.normpath(os.path.join(export_dir, f"{base_n}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}{ext_n}"))



            if chosen:

                chosen = str(chosen).strip()

                target_ext = os.path.splitext(default_name)[1].lower()

                if target_ext:

                    chosen_base, chosen_ext = os.path.splitext(chosen)

                    if not chosen_ext or chosen_ext.lower() != target_ext:

                        if not chosen.lower().endswith(target_ext):

                            chosen = chosen.rstrip(".") + target_ext

                return chosen

            return None

        except Exception as e:

            print(f"[WorkspaceService] save_file_dialog error: {e}")

            import traceback

            traceback.print_exc()

            return None



    def select_vlc_file(self):

        try:

            file_types = (

                "All Supported Files (*.xlsx;*.xls;*.csv)",

                "Excel Files (*.xlsx;*.xls)",

                "CSV Files (*.csv)",

                "All Files (*.*)",

            )

            result = self._window.create_file_dialog(

                webview.FileDialog.OPEN, allow_multiple=False, file_types=file_types

            )

            if result:

                if isinstance(result, (tuple, list)):

                    return result[0]

                return result

        except Exception as e:

            print(f"Error selecting VLC file: {e}")

        return None



    def select_sqlite_database_file(self):

        try:

            file_types = (

                "SQLite Databases (*.db;*.sqlite;*.sqlite3)",

                "All Files (*.*)",

            )

            result = self._window.create_file_dialog(

                webview.FileDialog.OPEN, allow_multiple=False, file_types=file_types

            )

            if result:

                if isinstance(result, (tuple, list)):

                    return result[0]

                return result

        except Exception as e:

            print(f"Error selecting database file: {e}")

        return None



    def select_excel_file(self):

        try:

            file_types = (

                "All Supported Files (*.xlsx;*.xls;*.csv)",

                "Excel Files (*.xlsx;*.xls)",

                "CSV Files (*.csv)",

                "All Files (*.*)",

            )

            result = self._window.create_file_dialog(

                webview.FileDialog.OPEN, allow_multiple=False, file_types=file_types

            )

            if result:

                if isinstance(result, (tuple, list)):

                    return result[0]

                return result

        except Exception as e:

            print(f"Error selecting data file: {e}")

        return None



    def select_download_dir(self):

        return self.select_folder()



    def _extract_base_storage_root(self, path_str):

        """Extracts the true base storage directory from a path that might already contain username/treasury subdirectories."""

        if not path_str:

            return ""

        norm = os.path.normpath(str(path_str).strip())

        parts = norm.split(os.sep)

        if len(parts) >= 3:

            curr_treasury = str(self._settings.get("current_treasury", "")).strip().lower()

            curr_user = str(self._settings.get("username", "")).strip().lower()

            last_part = parts[-1].lower()

            prev_part = parts[-2].lower()

            

            # Case 1: path is .../<user>/<treasury>

            if (curr_treasury and last_part == curr_treasury) and (curr_user and prev_part == curr_user):

                return os.path.dirname(os.path.dirname(norm))

            # Case 2: path ends with current_treasury

            if curr_treasury and last_part == curr_treasury:

                return os.path.dirname(norm)

            # Case 3: path ends with current_user

            if curr_user and last_part == curr_user:

                return os.path.dirname(norm)

        return norm



    def set_storage_root(self, folder):

        """Sets the root storage folder and reconfigures active treasury paths within user workspace."""

        try:

            clean_root = self._get_storage_root()

            target_dir = self._get_treasury_dir()

            try:

                os.makedirs(target_dir, exist_ok=True)

            except Exception:

                pass

            uname = getattr(self.api, "_username", None) or self._settings.get("username", "")

            clean_username = "".join(c for c in str(uname or "auditor") if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "auditor"

            self._settings["storage_root"] = clean_root

            self._settings["downloader_folder"] = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_username, "downloads")

            self.api._current_treasury_dir = target_dir

            self.save_settings(self._settings)

            self._sync_voud_output_dir(target_dir)

            self._sync_session_manager()

            self._notify_voud_config_reload()

            return {"status": "success", "storage_root": clean_root, "downloader_folder": self._settings["downloader_folder"]}

        except Exception as e:

            return {"error": str(e)}



    # ── Treasury Sessions ─────────────────────────────────────────────────

    def _get_storage_root(self):
        """Resolves root storage directory, strictly respecting user workspace isolation."""
        # Sanitize alien or inaccessible settings if present
        dl_f = str(self._settings.get("downloader_folder") or "").strip()
        if dl_f and not self._is_path_safe_and_writable(dl_f):
            self._settings["downloader_folder"] = ""
        st_r = str(self._settings.get("storage_root") or "").strip()
        if st_r and not self._is_path_safe_and_writable(st_r):
            self._settings.pop("storage_root", None)

        uname = getattr(self.api, "_username", None) or self._settings.get("username", "")

        clean_username = "".join(c for c in str(uname or "default") if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "default"

        user_data_root = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_username, "data")

        os.makedirs(user_data_root, exist_ok=True)

        self._settings["storage_root"] = user_data_root

        return user_data_root



    def _get_treasury_dir(self, username=None, treasury_name=None, create=True):

        uname = username or getattr(self.api, "_username", None) or self._settings.get("username", "")

        tname = treasury_name or getattr(self.api, "_current_treasury", None) or self._settings.get("current_treasury", "Bhopal")

        clean_username = "".join(c for c in str(uname or "default") if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "default"

        clean_treasury = "".join(c for c in str(tname or "Bhopal") if c.isalnum() or c in (' ', '_', '-')).strip() or "Bhopal"



        target_dir = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_username, "data", clean_treasury)

        if create:

            os.makedirs(target_dir, exist_ok=True)

        return target_dir



    def check_treasury_session(self, treasury_name):

        try:

            target_dir = self._get_treasury_dir(treasury_name=treasury_name)

            session_file = os.path.join(target_dir, "session_state.json")

            db_copy = os.path.join(target_dir, "payments.db")

            

            has_valid_db = bool(os.path.exists(db_copy) and os.path.getsize(db_copy) > 0)

            

            # If target dir has no valid db, check if it was previously placed in downloads/<treasury>

            uname = getattr(self.api, "_username", None) or self._settings.get("username", "user") or "user"

            clean_username = "".join(c for c in str(uname) if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ').lower() or "user"

            clean_treasury = "".join(c for c in str(treasury_name) if c.isalnum() or c in (' ', '_', '-')).strip() or "treasury"



            if not has_valid_db or not os.path.exists(session_file):

                dl_dir = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_username, "downloads", clean_treasury)

                dl_db = os.path.join(dl_dir, "payments.db")

                dl_session = os.path.join(dl_dir, "session_state.json")

                if os.path.exists(dl_db) and os.path.getsize(dl_db) > 0:

                    try:

                        self._safe_copy_sqlite_db(dl_db, db_copy)

                        if os.path.exists(dl_session) and not os.path.exists(session_file):

                            shutil.copy2(dl_session, session_file)

                        has_valid_db = True

                    except Exception:

                        pass



            has_session = False

            last_updated = None

            if os.path.exists(session_file):

                try:

                    with open(session_file, "r", encoding="utf-8") as f:

                        sdata = json.load(f)

                        if sdata and (bool(sdata.get("last_selected_files")) or (bool(sdata.get("has_db")) and has_valid_db) or has_valid_db):

                            has_session = True

                            last_updated = sdata.get("timestamp")

                except Exception:

                    pass

            elif has_valid_db:

                has_session = True

                

            username = self._settings.get("username", "Auditor")

            return {

                "has_session": has_session,

                "last_updated": last_updated,

                "path": target_dir,

                "username": username,

                "treasury_name": treasury_name

            }

        except Exception as e:

            return {"error": str(e), "has_session": False}


    def _safe_copy_sqlite_db(self, src_path, dst_path):

        if not src_path or not os.path.exists(src_path) or os.path.getsize(src_path) == 0:

            return False

        gc.collect()

        # If source and destination paths are identical, nothing to copy

        try:

            if os.path.abspath(src_path) == os.path.abspath(dst_path):

                return True

        except Exception:

            pass

        # Guard: Never overwrite a destination that already has valid rows with an empty or wiped source!

        try:

            if os.path.exists(dst_path) and os.path.getsize(dst_path) >= 4096:

                dst_valid, dst_rows, _ = self._get_database_validity_and_row_count(dst_path)

                if dst_valid and dst_rows > 0:

                    src_valid, src_rows, _ = self._get_database_validity_and_row_count(src_path)

                    if not src_valid or src_rows == 0:

                        print(f"[WorkspaceService] SAFETY GUARD: Prevented overwriting valid database ({dst_path}, {dst_rows:,} rows) with empty source ({src_path})")

                        return False

        except Exception:

            pass

        # Fast check: If destination already exists with identical size and mtime within 3 seconds, skip redundant copy

        try:

            if os.path.exists(dst_path):

                s_stat = os.stat(src_path)

                d_stat = os.stat(dst_path)

                if s_stat.st_size == d_stat.st_size and abs(s_stat.st_mtime - d_stat.st_mtime) < 3.0:

                    return True

        except Exception:

            pass

        dst_dir = os.path.dirname(os.path.abspath(dst_path))

        os.makedirs(dst_dir, exist_ok=True)

        # 1. Primary: Direct file copy (fastest, takes 1-3 seconds instead of minutes)

        try:

            try:

                with sqlite3.connect(f"file:{os.path.abspath(src_path)}?mode=ro", uri=True, timeout=5.0) as _sc:

                    _sc.execute("PRAGMA wal_checkpoint(PASSIVE);")

            except Exception:

                pass

            shutil.copy2(src_path, dst_path)

            for ext in ["-wal", "-shm", "-journal"]:

                s_extra = src_path + ext

                d_extra = dst_path + ext

                if os.path.exists(s_extra):

                    try:

                        shutil.copy2(s_extra, d_extra)

                    except Exception:

                        pass

                elif os.path.exists(d_extra):

                    try:

                        os.remove(d_extra)

                    except Exception:

                        pass

            return True

        except Exception as e_copy:

            print(f"[WorkspaceService] Direct copy failed ({e_copy}), falling back to SQLite backup API...")

        # 2. Secondary fallback: SQLite Online Backup API (chunked, in case destination is open/locked)

        try:

            src_conn = sqlite3.connect(f"file:{os.path.abspath(src_path)}?mode=ro", uri=True, timeout=10.0)

            dst_conn = sqlite3.connect(dst_path, timeout=10.0)

            with dst_conn:

                src_conn.backup(dst_conn, pages=10000)

            dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

            dst_conn.close()

            src_conn.close()

            try:

                os.utime(dst_path, (os.path.getatime(src_path), os.path.getmtime(src_path)))

            except Exception:

                pass

            return True

        except Exception as e_backup:

            print(f"[WorkspaceService] Online backup also failed: {e_backup}")

            return False







    def _wipe_active_database(self, delete_file=False):

        """Completely clears in-memory caches and optionally wipes payments.db if explicitly requested."""

        import merge_logic

        db_path = self.api.get_active_db_path() if hasattr(self.api, "get_active_db_path") else getattr(merge_logic, "DB_NAME", None)

        if db_path:

            merge_logic.clear_memory_caches(db_path)

        else:

            merge_logic.clear_memory_caches()

        

        if hasattr(self.api, "pol") and self.api.pol:

            self.api.pol._cached_vlc_stats = None

            self.api.pol._preview_options_cache = None

        self.api._current_results = {}

        if hasattr(self.api, "audit") and self.api.audit and hasattr(self.api.audit, "_current_results"):
            try:
                self.api.audit._current_results.clear()
            except Exception:
                pass

        self.api._current_vlc_linked_df = None

        self.api._db_treasury = None

        

        import gc

        gc.collect()

        

        if delete_file and db_path and os.path.exists(db_path):

            try:

                os.remove(db_path)

            except Exception:

                try:

                    with sqlite3.connect(db_path, timeout=5.0) as conn:

                        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

                        for tbl in tables:

                            conn.execute(f'DROP TABLE IF EXISTS "{tbl}"')

                        views = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'").fetchall()]

                        for v in views:

                            conn.execute(f'DROP VIEW IF EXISTS "{v}"')

                        conn.commit()

                        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

                except Exception as e_clean:

                    print(f"[WorkspaceService] Error truncating locked DB: {e_clean}")

            for ext in ["-journal", "-wal", "-shm"]:

                extra = db_path + ext

                if os.path.exists(extra):

                    try:

                        os.remove(extra)

                    except Exception:

                        pass


    def _is_database_matching_treasury(self, db_path, treasury_name):

        """

        Validates whether an SQLite payments.db matches the requested treasury.

        Returns False if the database is confirmed to belong to a different treasury,

        or if the database has 0 tables / 0 rows.

        """

        is_valid, row_count, tbl_name = self._get_database_validity_and_row_count(db_path)

        if not is_valid or row_count == 0:

            return False

        try:

            from services.treasury_helper import TreasuryResolver

            req_code = TreasuryResolver.normalize_code(treasury_name)

            with sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=5.0) as conn:

                cur = conn.cursor()

                # 1. Check explicit session metadata table if present

                meta_exists = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_session_metadata'").fetchone()

                if meta_exists:

                    row = cur.execute("SELECT value FROM _session_metadata WHERE key='treasury'").fetchone()

                    if row and row[0] and str(row[0]).strip().lower() not in ('none', 'null', ''):

                        meta_tr = str(row[0]).strip()

                        meta_code = TreasuryResolver.normalize_code(meta_tr)

                        if meta_code and req_code:

                            return meta_code == req_code

                        if meta_tr.lower() == str(treasury_name).strip().lower():

                            return True

                        return False

                # 2. Check table content

                cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{tbl_name}")').fetchall()]

                if "Treasury" in cols:

                    row = cur.execute(f'SELECT Treasury, COUNT(*) as cnt FROM "{tbl_name}" WHERE Treasury IS NOT NULL AND TRIM(Treasury) != "" GROUP BY Treasury ORDER BY cnt DESC LIMIT 1').fetchone()

                    if row and row[0]:

                        dom_tr = str(row[0]).strip()

                        dom_code = TreasuryResolver.normalize_code(dom_tr)

                        if dom_code and req_code:

                            return dom_code == req_code

                        tr_aliases = TreasuryResolver.get_aliases(treasury_name)

                        dom_clean = re.sub(r'[^a-zA-Z0-9]', '', dom_tr).lower()

                        if any(alias in dom_clean for alias in tr_aliases):

                            return True

                        return False

            return True

        except Exception as e:

            print(f"[WorkspaceService] Error verifying database treasury match ({db_path}): {e}")

            return False



    def _snapshot_pol_flag_settings(self):
        """Returns a snapshot of current per-check (flag_*) POL settings."""
        try:
            from services.common import ANALYSER_DIR, ensure_app_paths
            ensure_app_paths([ANALYSER_DIR])
            import settings_manager
            return settings_manager.get_all_flag_settings_snapshot()
        except Exception as e:
            print(f"[WorkspaceService] Notice snapshotting POL flag settings: {e}")
            return None

    def _reset_pol_flag_settings(self, snapshot=None):
        """
        Resets all POL per-check (flag_*) settings to defaults (or restores a
        saved treasury snapshot), preserving global exclusions and enabled checks.
        """
        try:
            from services.common import ANALYSER_DIR, ensure_app_paths
            ensure_app_paths([ANALYSER_DIR])
            import settings_manager
            if isinstance(snapshot, dict):
                settings_manager.restore_flag_settings_snapshot(snapshot)
            else:
                settings_manager.reset_all_flag_settings()
            if hasattr(self.api, "audit") and self.api.audit and hasattr(self.api.audit, "_current_results"):
                self.api.audit._current_results.clear()
            return True
        except Exception as e:
            print(f"[WorkspaceService] Notice resetting POL flag settings: {e}")
            return False

    def save_treasury_session_state(self, state=None):

        try:

            target_dir = self._get_treasury_dir()

            try:

                os.makedirs(target_dir, exist_ok=True)

            except Exception:

                pass

            

            if state:

                self._settings.update(state)

                

            curr_tr = self._settings.get("current_treasury")

            db_copy = os.path.join(target_dir, "payments.db")

            active_db = self.api.get_active_db_path(treasury_name=curr_tr) if hasattr(self.api, "get_active_db_path") else db_copy

            

            if os.path.exists(active_db) and os.path.getsize(active_db) > 0:

                try:

                    with sqlite3.connect(active_db, timeout=5.0) as conn_m:

                        conn_m.execute("CREATE TABLE IF NOT EXISTS _session_metadata (key TEXT PRIMARY KEY, value TEXT);")

                        conn_m.execute("INSERT OR REPLACE INTO _session_metadata (key, value) VALUES ('treasury', ?);", (str(curr_tr),))

                        conn_m.commit()

                except Exception:

                    pass

                if os.path.abspath(active_db) != os.path.abspath(db_copy):

                    self._safe_copy_sqlite_db(active_db, db_copy)

                    

            session_file = os.path.join(target_dir, "session_state.json")

            session_payload = {

                "username": self._settings.get("username"),

                "current_treasury": self._settings.get("current_treasury"),

                "last_selected_files": (self._settings.get("last_selected_files", []) or [])[:500],

                "last_selected_folder": self._settings.get("last_selected_folder"),

                "raw_files_folder": self._settings.get("raw_files_folder"),

                "last_active_flag": self._settings.get("last_active_flag"),

                "last_active_tab": self._settings.get("last_active_tab"),

                "has_db": bool(os.path.exists(db_copy) and os.path.getsize(db_copy) > 0),

                "flag_settings": self._snapshot_pol_flag_settings(),

                "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            }

            with open(session_file, "w", encoding="utf-8") as f:

                json.dump(session_payload, f, indent=4, ensure_ascii=False)

                

            return {"status": "success"}

        except Exception as e:

            return {"error": str(e)}



    def save_flag_result(self, flag_num, data):

        try:

            curr_tr = self._settings.get("current_treasury")

            from services.treasury_helper import TreasuryResolver

            curr_code = TreasuryResolver.normalize_code(curr_tr)

            db_owner = getattr(self.api, "_db_treasury", None)

            db_code = TreasuryResolver.normalize_code(db_owner)

            # Guard against saving flags from another treasury

            if db_code and curr_code and db_code != curr_code:

                return {"status": "skipped", "reason": "treasury mismatch"}



            target_dir = self._get_treasury_dir()

            try:

                os.makedirs(target_dir, exist_ok=True)

            except Exception:

                pass

            flags_file = os.path.join(target_dir, "session_flags.json")

            

            existing_flags = {}

            if os.path.exists(flags_file):

                try:

                    with open(flags_file, "r", encoding="utf-8") as f:

                        existing_flags = json.load(f)

                except Exception:

                    pass

            

            clean_payload = dict(data)

            if "stats" in clean_payload and isinstance(clean_payload["stats"], dict):

                clean_payload["stats"] = clean_nans(clean_payload["stats"])

                

            existing_flags[str(flag_num)] = clean_payload

            with open(flags_file, "w", encoding="utf-8") as f:

                json.dump(existing_flags, f, separators=(',', ':'), ensure_ascii=False)

            return {"status": "success"}

        except Exception as e:

            print(f"Error saving flag result to treasury session: {e}")

            return {"error": str(e)}



    def restore_treasury_session(self, treasury_name):

        try:

            from services.treasury_helper import TreasuryResolver

            req_code = TreasuryResolver.normalize_code(treasury_name)

            target_dir = self._get_treasury_dir(treasury_name=treasury_name)

            session_file = os.path.join(target_dir, "session_state.json")

            flags_file = os.path.join(target_dir, "session_flags.json")

            db_copy = os.path.join(target_dir, "payments.db")

            

            # Load session metadata early

            sdata = {}

            if os.path.exists(session_file):

                try:

                    with open(session_file, "r", encoding="utf-8") as f:

                        sdata = json.load(f)

                except Exception:

                    pass



            # If target_dir has 0-byte or nonexistent db, check workspace downloads directory

            if not (os.path.exists(db_copy) and os.path.getsize(db_copy) > 0) or not os.path.exists(session_file):

                uname = self._settings.get("username", "user") or "user"

                clean_username = "".join(c for c in str(uname) if c.isalnum() or c in (' ', '_', '-', '.', '@', '+')).strip('. ').replace(' ', '_').lower() or "user"

                clean_treasury = "".join(c for c in str(treasury_name) if c.isalnum() or c in (' ', '_', '-')).strip() or "treasury"

                alt_dir = os.path.join(BASE_DIR, "USER_DATA", "workspaces", clean_username, "downloads", clean_treasury)

                alt_db = os.path.join(alt_dir, "payments.db")

                alt_session = os.path.join(alt_dir, "session_state.json")

                if os.path.exists(alt_db) and os.path.getsize(alt_db) > 0:

                    if self._is_database_matching_treasury(alt_db, treasury_name):

                        db_copy = os.path.join(target_dir, "payments.db")

                        try:

                            os.makedirs(target_dir, exist_ok=True)

                            self._safe_copy_sqlite_db(alt_db, db_copy)

                            if os.path.exists(alt_session):

                                shutil.copy2(alt_session, session_file)

                                try:

                                    with open(session_file, "r", encoding="utf-8") as f:

                                        sdata = json.load(f)

                                except Exception:

                                    pass

                            alt_flags = os.path.join(alt_dir, "session_flags.json")

                            if os.path.exists(alt_flags):

                                shutil.copy2(alt_flags, flags_file)

                        except Exception as e_sync:

                            print(f"[WorkspaceService] Auto-sync warning: {e_sync}")



            import merge_logic

            self._settings["current_treasury"] = treasury_name

            self.api._current_treasury = treasury_name

            self.api._current_treasury_dir = target_dir

            self.api._db_treasury = treasury_name

            self._reset_pol_flag_settings(snapshot=sdata.get("flag_settings"))

            

            # STRICT DATABASE RESTORATION:

            # Check if db_copy exists, is non-empty, and matches requested treasury

            db_restored = False

            if os.path.exists(db_copy) and os.path.getsize(db_copy) > 0 and self._is_database_matching_treasury(db_copy, treasury_name):

                db_restored = True

            else:

                # Check auto-recovery from Merged_POL_Database CSV if present

                raw_dir = sdata.get("raw_files_folder") or self._settings.get("raw_files_folder") or target_dir

                recovered_from_csv = False

                if raw_dir and os.path.isdir(raw_dir):

                    merged_csvs = [os.path.join(raw_dir, f) for f in os.listdir(raw_dir) if f.startswith("Merged_POL_Database") and f.endswith(".csv")]

                    if merged_csvs:

                        latest_csv = max(merged_csvs, key=os.path.getmtime)

                        print(f"[WorkspaceService] Attempting auto-recovery from merged CSV: {latest_csv}")

                        try:

                            import duckdb

                            con_rec = duckdb.connect()

                            con_rec.execute("PRAGMA memory_limit='2GB';")

                            con_rec.execute("PRAGMA threads=4;")

                            csv_p = latest_csv.replace('\\', '/')

                            db_p = db_copy.replace('\\', '/')

                            con_rec.execute(f"ATTACH '{db_p}' AS sqldb (TYPE SQLITE);")

                            con_rec.execute("DROP TABLE IF EXISTS sqldb.ddo_payments;")

                            con_rec.execute(f"CREATE TABLE sqldb.ddo_payments AS SELECT * FROM read_csv_auto('{csv_p}');")

                            con_rec.close()

                            recovered_from_csv = True

                            db_restored = True

                        except Exception as e_rec:

                            print(f"[WorkspaceService] CSV recovery error: {e_rec}")

                if not recovered_from_csv and not (os.path.exists(db_copy) and os.path.getsize(db_copy) > 0):

                    self._wipe_active_database()

                    self.api._db_treasury = None



            if db_restored:

                try:

                    merge_logic.DB_NAME = db_copy

                except Exception:

                    pass

                merge_logic.clear_memory_caches(db_copy)



                # Automatically enrich restored DB with DDO Code, DDO Name, and decomposed voucher columns

                try:

                    merge_logic.ensure_decomposed_voucher_columns(db_copy)

                except Exception as e_ens:

                    print(f"[WorkspaceService] Notice ensuring DDO columns on restore: {e_ens}")



                # Ensure flag_3_detail has ordered view on restore

                try:

                    import sqlite3

                    if db_copy and os.path.exists(db_copy) and os.path.getsize(db_copy) > 0:

                        with sqlite3.connect(db_copy, timeout=5.0) as conn_f3:

                            cur_f3 = conn_f3.cursor()

                            t_names = [r[0] for r in cur_f3.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()]

                            if "flag_3_summary" in t_names and "flag_3_detail" in t_names:

                                cols_f3 = [c[1] for c in cur_f3.execute('PRAGMA table_info("flag_3_summary")').fetchall()]

                                if "_rank" not in cols_f3:

                                    cur_f3.execute('ALTER TABLE "flag_3_summary" ADD COLUMN "_rank" INTEGER;')

                                    cur_f3.execute('UPDATE "flag_3_summary" SET "_rank" = rowid;')

                                    cur_f3.execute('CREATE INDEX IF NOT EXISTS "idx_flag_3_summary_rank" ON "flag_3_summary"("_rank");')

                                cur_f3.execute("DROP VIEW IF EXISTS flag_3_detail")

                                cur_f3.execute('''

                                    CREATE VIEW "flag_3_detail" AS

                                    SELECT t.rowid AS rowid, t.*

                                    FROM "flag_3_summary" s

                                    JOIN "ddo_payments" t ON t."Account_Number" = s."Account Number"

                                    ORDER BY s."_rank" ASC, t.rowid ASC;

                                ''')

                                conn_f3.commit()

                except Exception as e_f3:

                    print(f"[WorkspaceService] Notice ensuring flag_3 rank view: {e_f3}")



            flags_data = {}

            self.api._current_results = {}

            # Restore flags if target treasury has active database matching requested treasury

            active_code = TreasuryResolver.normalize_code(self.api._db_treasury)

            if active_code and req_code and active_code == req_code and os.path.exists(flags_file):

                try:

                    with open(flags_file, "r", encoding="utf-8") as f:

                        raw_flags = json.load(f)

                        import ddo_helper

                        for f_num_str, f_payload in raw_flags.items():

                            f_key = int(f_num_str) if str(f_num_str).isdigit() else str(f_num_str)

                            # Enrich older cached flag results with DDO columns if missing

                            if isinstance(f_payload, dict):

                                f_cols = f_payload.get("columns", [])

                                f_rows = f_payload.get("flagged") or f_payload.get("rows") or []

                                if f_cols and not any("ddo" in str(c).lower() for c in f_cols):

                                    for r in f_rows:

                                        if isinstance(r, dict):

                                            s_f = r.get("Source_File") or r.get("source_file") or r.get("source") or ""

                                            c_cd, c_nm = ddo_helper.resolve_ddo(s_f)

                                            r["DDO_Code"] = c_cd

                                            r["DDO_Name"] = c_nm

                                    new_cols = list(f_cols)

                                    if "DDO_Code" not in new_cols: new_cols.append("DDO_Code")

                                    if "DDO_Name" not in new_cols: new_cols.append("DDO_Name")

                                    f_payload["columns"] = ddo_helper.canonical_column_sort(new_cols)

                            flags_data[f_key] = f_payload

                            self.api._current_results[f_key] = f_payload

                except Exception as e:

                    print(f"Error restoring flag results from session_flags.json: {e}")

                    

            selected_files = sdata.get("last_selected_files", [])

            self._settings["last_selected_files"] = selected_files

            if sdata.get("raw_files_folder"):

                self._settings["raw_files_folder"] = sdata.get("raw_files_folder")

            if sdata.get("last_selected_folder"):

                self._settings["last_selected_folder"] = sdata.get("last_selected_folder")

            if selected_files:

                first_sf = selected_files[0]

                sf_dir = os.path.dirname(first_sf)

                if sf_dir and os.path.isdir(sf_dir):

                    if not self._settings.get("last_selected_folder"):

                        self._settings["last_selected_folder"] = sf_dir

                    if not self._settings.get("raw_files_folder"):

                        self._settings["raw_files_folder"] = sf_dir



            # Auto-align raw_files_folder with active treasury to prevent stale folder pollution

            raw_folder = self._settings.get("raw_files_folder")

            from services.treasury_helper import TreasuryResolver

            tr_aliases = TreasuryResolver.get_aliases(treasury_name)

            is_valid_for_tr = False

            if raw_folder and os.path.isdir(raw_folder):

                rf_clean = re.sub(r'[^a-zA-Z0-9]', '', raw_folder).lower()

                if any(alias in rf_clean or alias in raw_folder.lower() for alias in tr_aliases):

                    is_valid_for_tr = True

            if not is_valid_for_tr:

                detected_folder = self._find_treasury_raw_folder(treasury_name)

                if detected_folder:

                    self._settings["raw_files_folder"] = detected_folder

                    if not self._settings.get("last_selected_folder"):

                        self._settings["last_selected_folder"] = detected_folder

            self._settings["current_treasury"] = treasury_name

            self.api._current_treasury = treasury_name

            self.api._current_treasury_dir = target_dir

            if sdata.get("username"):

                self._settings["username"] = sdata.get("username")

            if sdata.get("last_active_flag"):

                self._settings["last_active_flag"] = sdata.get("last_active_flag")

            if sdata.get("last_active_tab"):

                self._settings["last_active_tab"] = sdata.get("last_active_tab")

            self.save_settings(self._settings)

            self._sync_voud_output_dir(target_dir)

            self._sync_session_manager()

            self._notify_voud_config_reload()

            

            db_info = self.api.get_database_info()

            

            return clean_nans({

                "status": "success",

                "session": sdata,

                "db_info": db_info,

                "flags_data": flags_data,

                "storage_root": self._settings.get("storage_root", ""),

                "downloader_folder": self._settings.get("downloader_folder", target_dir)

            })

        except Exception as e:

            return {"error": str(e)}



    def _sync_voud_output_dir(self, target_dir):

        """Keep VouD runtime config synced with the active treasury directory and USER_DATA root."""

        try:

            if not target_dir or not os.path.exists(target_dir):

                return

            cur_treasury = (

                self._settings.get("current_treasury")

                or getattr(self.api, "_current_treasury", "")

                or ""

            )

            voud_runtime_dir = resolve_user_data_dir(

                "voud", settings=self._settings, legacy_base=EXE_DIR, create=False

            )

            runtime_cfg = os.path.join(voud_runtime_dir, "config.json")

            runtime_excel = os.path.join(voud_runtime_dir, "vouchers_to_download.xlsx")

            cfg_files = [runtime_cfg]

            if not getattr(sys, "frozen", False) and not resolve_configured_storage_root(self._settings):

                base_dir = getattr(self.api, "_base_dir", "") or os.getcwd()

                for sub in (os.path.join("web", "voud"), os.path.join("POL Analyser", "VouD")):

                    cfg_files.append(os.path.join(base_dir, sub, "config.json"))

            for cfg_file in cfg_files:

                if not cfg_file or not os.path.exists(cfg_file):

                    continue

                try:

                    with open(cfg_file, "r", encoding="utf-8") as f:

                        cfg_data = json.load(f)

                    if not isinstance(cfg_data, dict):

                        continue

                    cfg_data["output_dir"] = target_dir

                    if cur_treasury:

                        cfg_data["treasury"] = cur_treasury

                    if (

                        cfg_file == runtime_cfg

                        and is_managed_voud_excel_path(cfg_data.get("excel_path", ""), settings=self._settings)

                    ):

                        cfg_data["excel_path"] = runtime_excel

                    with open(cfg_file, "w", encoding="utf-8") as f:

                        json.dump(cfg_data, f, indent=4)

                except Exception:

                    pass

        except Exception:

            pass



    def init_new_treasury_session(self, treasury_name):

        try:

            target_dir = self._get_treasury_dir(treasury_name=treasury_name)

            session_file = os.path.join(target_dir, "session_state.json")

            flags_file = os.path.join(target_dir, "session_flags.json")

            db_copy = os.path.join(target_dir, "payments.db")

            

            if os.path.exists(session_file):

                try: os.remove(session_file)

                except Exception: pass

            if os.path.exists(flags_file):

                try: os.remove(flags_file)

                except Exception: pass

            if os.path.exists(db_copy):

                try: os.remove(db_copy)

                except Exception: pass

                

            self._wipe_active_database()

            self._reset_pol_flag_settings()

            

            self.api._current_treasury = treasury_name

            self.api._current_treasury_dir = target_dir

            self.api._db_treasury = None

            self.api._current_results = {}

            self.api._current_vlc_linked_df = None

            try:

                import merge_logic

                merge_logic.DB_NAME = db_copy

            except Exception:

                pass

            

            self._settings["current_treasury"] = treasury_name

            self._settings["downloader_folder"] = target_dir

            self._settings["last_selected_files"] = []

            self._settings.pop("last_active_flag", None)

            self.save_settings(self._settings)

            self._sync_voud_output_dir(target_dir)

            self._sync_session_manager()

            self._notify_voud_config_reload()

            

            return {

                "status": "success",

                "storage_root": self._settings.get("storage_root", ""),

                "downloader_folder": target_dir

            }

        except Exception as e:

            return {"error": str(e)}



    def set_treasury_name(self, name):

        try:

            clean_name = "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()

            if not clean_name:

                return {"error": "Invalid Treasury Name"}

            

            prev_treasury = self._settings.get("current_treasury")

            if prev_treasury and prev_treasury.lower() != clean_name.lower():

                # If previously active database belonged to prev_treasury, save its state first!

                if getattr(self.api, "_db_treasury", None) == prev_treasury:

                    import merge_logic

                    db_p = getattr(merge_logic, "DB_NAME", "")

                    if os.path.exists(db_p) and os.path.getsize(db_p) > 50 * 1024 * 1024:

                        threading.Thread(target=self.save_treasury_session_state, daemon=True).start()

                    else:

                        try:

                            self.save_treasury_session_state()

                        except Exception:

                            pass

            

            base_root = self._get_storage_root()

            self._settings["storage_root"] = base_root

            

            target_dir = self._get_treasury_dir(treasury_name=clean_name)

            try:

                os.makedirs(target_dir, exist_ok=True)

            except Exception:

                pass

            

            self.api._current_treasury = clean_name

            self.api._current_treasury_dir = target_dir

            

            self._settings["current_treasury"] = clean_name

            self._settings["downloader_folder"] = target_dir



            # Auto-align raw_files_folder with newly selected treasury

            try:

                from services.treasury_helper import TreasuryResolver

                tr_aliases = TreasuryResolver.get_aliases(clean_name)

                curr_rf = self._settings.get("raw_files_folder")

                is_valid_for_tr = False

                if curr_rf and os.path.isdir(curr_rf):

                    rf_clean = re.sub(r'[^a-zA-Z0-9]', '', curr_rf).lower()

                    if any(alias in rf_clean or alias in curr_rf.lower() for alias in tr_aliases):

                        is_valid_for_tr = True

                if not is_valid_for_tr:

                    detected_rf = self._find_treasury_raw_folder(clean_name)

                    if detected_rf:

                        self._settings["raw_files_folder"] = detected_rf

            except Exception as e_rf:

                print(f"[WorkspaceService] Raw files folder auto-align notice: {e_rf}")



            self.save_settings(self._settings)

            self._sync_voud_output_dir(target_dir)

            self._sync_session_manager()

            self._notify_voud_config_reload()

            

            return {"status": "success", "path": target_dir, "storage_root": base_root}

        except Exception as e:

            return {"error": str(e)}



    def _find_treasury_raw_folder(self, treasury_name, candidate_roots=None):

        """

        Locates the directory containing raw POL files for the specified treasury

        by scanning ancestor directories and standard storage paths.

        """

        try:

            if not treasury_name:

                return None

            from services.treasury_helper import TreasuryResolver

            aliases = TreasuryResolver.get_aliases(treasury_name)

            if not aliases:

                return None



            seeds = []

            for k in ["raw_files_folder", "last_selected_folder", "last_vlc_file"]:

                v = self._settings.get(k)

                if v:

                    seeds.append(v if os.path.isdir(v) else os.path.dirname(v))

            for v in self._settings.get("recent_folders", []):

                if v and os.path.isdir(v):

                    seeds.append(v)

            for sf in self._settings.get("last_selected_files", []):

                if sf:

                    s_dir = os.path.dirname(sf)

                    if s_dir and os.path.isdir(s_dir):

                        seeds.append(s_dir)



            roots = set()

            if candidate_roots:

                roots.update(candidate_roots)



            for seed in seeds:

                p = seed

                for _ in range(4):

                    if os.path.isdir(p):

                        roots.add(os.path.normpath(p))

                    parent = os.path.dirname(p)

                    if parent == p:

                        break

                    p = parent



            std_locations = [

                r"D:\POL ANALYSIS\5 year analysis",

                r"D:\POL ANALYSIS",

                r"C:\POL ANALYSIS",

                r"D:\TI STUDIO DATA",

                r"C:\TI STUDIO DATA",

            ]

            for std in std_locations:

                if os.path.isdir(std):

                    roots.add(os.path.normpath(std))



            matched_dirs = []

            for r in roots:

                try:

                    for entry in os.scandir(r):

                        if entry.is_dir():

                            clean_entry = re.sub(r'[^a-zA-Z0-9]', '', entry.name).lower()

                            for a in aliases:

                                if a in clean_entry or a in entry.name.lower():

                                    matched_dirs.append(entry.path)

                                    break

                except Exception:

                    pass



            if matched_dirs:

                matched_dirs.sort(key=lambda d: (

                    "pol" in os.path.basename(d).lower(),

                    len(d)

                ), reverse=True)

                return matched_dirs[0]

        except Exception as e:

            print(f"[WorkspaceService] _find_treasury_raw_folder notice: {e}")

        return None



    # ── App Commands ──────────────────────────────────────────────────────

    def close_app(self):

        try:

            if self._window:

                self._window.destroy()

        except Exception:

            pass

        sys.exit(0)



    def open_file(self, filepath, context=None):

        try:

            if not filepath:

                return {"error": "No file path provided"}



            clean_path = str(filepath).strip().strip("'\"")

            basename = os.path.basename(clean_path)



            # 1. Direct check if absolute or relative path exists

            if os.path.exists(clean_path):

                if clean_path.lower().endswith(".parquet"):

                    import subprocess

                    subprocess.Popen(['explorer', '/select,', os.path.normpath(clean_path)])

                    return {"status": "opened_folder", "path": clean_path}

                try:

                    os.startfile(clean_path)

                except Exception:

                    import subprocess

                    subprocess.Popen(['cmd', '/c', 'start', '', clean_path], shell=True)

                return {"status": "opened", "path": clean_path}



            from services.treasury_helper import TreasuryResolver



            # 2. Extract search hints from context (Month, Year, Date, Efile, Treasury, DDO)

            hints = []

            tr_hints = set()

            ddo_hint = ""



            if isinstance(context, dict):

                m_raw = str(context.get("month") or context.get("Month") or context.get("VLC_MONTH") or context.get("vlc_month") or "").strip()

                y_raw = str(context.get("year") or context.get("Year") or context.get("VLC_YEAR") or context.get("vlc_year") or "").strip()

                d_raw = str(context.get("date") or context.get("Date_Of_Payment") or context.get("Date") or context.get("date_of_payment") or "").strip()

                ef_raw = str(context.get("efile") or context.get("Efile_Number") or context.get("EFILE_NUMBER") or "").strip()

                period_raw = str(context.get("period") or "").strip()



                if not (m_raw and y_raw) and d_raw:

                    dm = re.search(r'(\d{1,2})[/-](\d{1,2})[/-](\d{4})', d_raw)

                    if dm:

                        if not m_raw: m_raw = dm.group(2)

                        if not y_raw: y_raw = dm.group(3)



                if not (m_raw and y_raw) and ef_raw:

                    efm = re.search(r'(\d{2})(\d{2})(\d{4})', ef_raw)

                    if efm:

                        if not m_raw: m_raw = efm.group(2)

                        if not y_raw: y_raw = efm.group(3)



                if not (m_raw and y_raw) and period_raw:

                    pm = re.search(r'(\d{1,2})[/-](\d{4})', period_raw)

                    if pm:

                        if not m_raw: m_raw = pm.group(1)

                        if not y_raw: y_raw = pm.group(2)



                if m_raw and y_raw:

                    try:

                        m_int = int(m_raw)

                        hints.append(f"{m_int:02d}_{y_raw}".lower())

                        hints.append(f"{m_int}_{y_raw}".lower())

                        hints.append(f"{m_int:02d}-{y_raw}".lower())

                        hints.append(f"{m_int:02d}{y_raw}".lower())

                    except Exception:

                        hints.append(f"{m_raw}_{y_raw}".lower())

                if y_raw:

                    hints.append(str(y_raw).lower())



                if context.get("treasury"):

                    tr_hints.update(TreasuryResolver.get_aliases(context.get("treasury")))

                if context.get("ddo"):

                    ddo_hint = str(context.get("ddo")).strip()



            # Extract DDO prefix & treasury from filename (e.g. 3300204006_DIRECTOR F.xlsx -> DDO 3300204006, Treasury 330)

            m_ddo = re.match(r'^(\d{6,10})', basename)

            if m_ddo:

                ddo_candidate = m_ddo.group(1)

                if not ddo_hint:

                    ddo_hint = ddo_candidate

                tr_code = ddo_candidate[:3]

                tr_hints.update(TreasuryResolver.get_aliases(tr_code))



            # Add active treasury aliases

            curr_tr = getattr(self.api, "_current_treasury", "") or self._settings.get("current_treasury", "")

            if curr_tr:

                tr_hints.update(TreasuryResolver.get_aliases(curr_tr))

            db_tr = getattr(self.api, "_db_treasury", "")

            if db_tr:

                tr_hints.update(TreasuryResolver.get_aliases(db_tr))



            # 3. Discover Candidate Roots and Treasury-Matched Directories

            candidate_roots = set()

            known_seeds = []

            for k in ["raw_files_folder", "last_selected_folder", "last_vlc_file"]:

                v = self._settings.get(k)

                if v:

                    known_seeds.append(v if os.path.isdir(v) else os.path.dirname(v))

            for v in self._settings.get("recent_folders", []):

                if v and os.path.isdir(v):

                    known_seeds.append(v)

            for sf in self._settings.get("last_selected_files", []):

                if sf:

                    s_dir = os.path.dirname(sf)

                    if s_dir and os.path.isdir(s_dir):

                        known_seeds.append(s_dir)



            for seed in known_seeds:

                p = seed

                for _ in range(4):

                    if os.path.isdir(p):

                        candidate_roots.add(os.path.normpath(p))

                    parent = os.path.dirname(p)

                    if parent == p:

                        break

                    p = parent



            std_locations = [

                r"D:\POL ANALYSIS\5 year analysis",

                r"D:\POL ANALYSIS",

                r"C:\POL ANALYSIS",

                r"D:\TI STUDIO DATA",

                r"C:\TI STUDIO DATA",

            ]

            for std in std_locations:

                if os.path.isdir(std):

                    candidate_roots.add(os.path.normpath(std))



            treasury_matched_dirs = []

            other_candidate_dirs = []



            for cr in candidate_roots:

                try:

                    for entry in os.scandir(cr):

                        if entry.is_dir():

                            cname = re.sub(r'[^a-zA-Z0-9]', '', entry.name).lower()

                            matched = any(alias in cname or alias in entry.name.lower() for alias in tr_hints)

                            if matched:

                                treasury_matched_dirs.append(entry.path)

                                # Check 1 level deeper for nested folders (e.g. POL_Sagar\POL_Sagar)

                                try:

                                    for sub in os.scandir(entry.path):

                                        if sub.is_dir() and any(a in sub.name.lower() for a in tr_hints):

                                            treasury_matched_dirs.append(sub.path)

                                except Exception:

                                    pass

                            else:

                                other_candidate_dirs.append(entry.path)

                except Exception:

                    pass



            # Prioritized list of directories to search

            all_search_dirs = []

            for d in treasury_matched_dirs:

                if d not in all_search_dirs and os.path.isdir(d):

                    all_search_dirs.append(d)

            for k in ["raw_files_folder", "last_selected_folder"]:

                v = self._settings.get(k)

                if v and os.path.isdir(v) and v not in all_search_dirs:

                    all_search_dirs.append(v)

            for d in other_candidate_dirs:

                if d not in all_search_dirs and os.path.isdir(d):

                    all_search_dirs.append(d)



            # 4. Phased Search: Search treasury-matched directories FIRST (fast locality)

            direct_matches = []

            scored_matches = []



            def _scan_dirs(dir_list):

                for cdir in dir_list:

                    if not os.path.isdir(cdir):

                        continue



                    # Direct check

                    direct_target = os.path.join(cdir, basename)

                    if os.path.exists(direct_target):

                        direct_matches.append(direct_target)



                    # Recursive walk up to 4 directory levels deep

                    try:

                        c_depth = cdir.rstrip(os.sep).count(os.sep)

                        for root, dirs, files in os.walk(cdir):

                            curr_depth = root.rstrip(os.sep).count(os.sep) - c_depth

                            if curr_depth > 4:

                                dirs.clear()

                                continue

                            for f in files:

                                is_exact = (f.lower() == basename.lower())

                                is_ddo = (

                                    ddo_hint

                                    and f.lower().startswith(ddo_hint.lower() + "_")

                                    and f.lower().endswith((".xlsx", ".xls", ".csv"))

                                )

                                if is_exact or is_ddo:

                                    full_p = os.path.join(root, f)

                                    root_lower = root.lower()

                                    score = 100 if is_exact else 50

                                    for h_idx, h in enumerate(hints):

                                        if h in root_lower:

                                            score += (150 - h_idx * 20)

                                    for tr_a in tr_hints:

                                        if tr_a in root_lower:

                                            score += 50

                                            break

                                    scored_matches.append((score, full_p))

                    except Exception:

                        pass



                    # Fast-exit if we found a top-quality match (exact filename + month match) in this directory

                    if scored_matches and any(s[0] >= 250 for s in scored_matches):

                        return True

                return False



            # Phase 1: Search treasury-matched directories

            _scan_dirs(treasury_matched_dirs)



            # Phase 2: If no high-quality match found, scan remaining candidate directories

            if not scored_matches:

                remaining_dirs = [d for d in [self._settings.get("raw_files_folder"), self._settings.get("last_selected_folder")] if d and os.path.isdir(d) and d not in treasury_matched_dirs]

                remaining_dirs.extend([d for d in other_candidate_dirs if d not in treasury_matched_dirs])

                _scan_dirs(remaining_dirs)



            if scored_matches:

                scored_matches.sort(key=lambda x: x[0], reverse=True)

                best_match = scored_matches[0][1]

                found_folder = os.path.dirname(best_match)

                self._settings["raw_files_folder"] = found_folder

                self.save_settings(self._settings)

                try:

                    os.startfile(best_match)

                except Exception:

                    import subprocess

                    subprocess.Popen(['cmd', '/c', 'start', '', best_match], shell=True)

                return {"status": "opened", "path": best_match}



            if direct_matches:

                best_match = direct_matches[0]

                found_folder = os.path.dirname(best_match)

                self._settings["raw_files_folder"] = found_folder

                self.save_settings(self._settings)

                try:

                    os.startfile(best_match)

                except Exception:

                    import subprocess

                    subprocess.Popen(['cmd', '/c', 'start', '', best_match], shell=True)

                return {"status": "opened", "path": best_match}



            # 5. If still not found, prompt user with file dialog opened in treasury folder

            initial_prompt_dirs = treasury_matched_dirs or all_search_dirs

            located_path = self._prompt_locate_missing_file(basename, initial_prompt_dirs)

            if located_path and os.path.exists(located_path):

                new_folder = os.path.dirname(located_path)

                self._settings["raw_files_folder"] = new_folder

                if "recent_folders" not in self._settings:

                    self._settings["recent_folders"] = []

                if new_folder not in self._settings["recent_folders"]:

                    self._settings["recent_folders"].insert(0, new_folder)

                self.save_settings(self._settings)

                try:

                    os.startfile(located_path)

                except Exception:

                    import subprocess

                    subprocess.Popen(['cmd', '/c', 'start', '', located_path], shell=True)

                return {"status": "opened", "path": located_path}



            return {"error": f"File not found: {basename}"}

        except Exception as e:

            return {"error": str(e)}



    def _prompt_locate_missing_file(self, filename, initial_dirs=None):

        """Opens file dialog for user to locate the missing raw file."""

        try:

            import webview

            init_dir = os.path.expanduser("~")

            if initial_dirs:

                for d in initial_dirs:

                    if d and os.path.isdir(d):

                        init_dir = d

                        break



            win = None

            if hasattr(webview, 'active_window') and webview.active_window():

                win = webview.active_window()

            elif getattr(webview, 'windows', None) and len(webview.windows) > 0:

                win = webview.windows[0]

            elif hasattr(self, 'api') and hasattr(self.api, '_window') and self.api._window:

                win = self.api._window



            chosen = None

            if win:

                try:

                    dialog_type = getattr(webview, 'FileDialog', webview).OPEN if hasattr(webview, 'FileDialog') else getattr(webview, 'OPEN_DIALOG', 10)

                    result = win.create_file_dialog(

                        dialog_type,

                        directory=init_dir,

                        allow_multiple=False,

                        save_filename=filename or "",

                        file_types=("Excel Files (*.xlsx;*.xls;*.csv)", "All Files (*.*)")

                    )

                    if result and len(result) > 0:

                        chosen = result[0]

                except Exception as ex_win:

                    print(f"[WorkspaceService] win.create_file_dialog notice: {ex_win}, trying native fallback...")

                    win = None



            is_web = bool(getattr(getattr(self, "api", None), "is_web_mode", False))
            if not chosen and not is_web:

                import tkinter as tk

                from tkinter import filedialog

                root = tk.Tk()

                root.withdraw()

                root.attributes("-topmost", True)

                chosen = filedialog.askopenfilename(

                    title=f"Locate raw file: {filename}",

                    initialdir=init_dir,

                    initialfile=filename,

                    filetypes=[("Excel Files", "*.xlsx *.xls *.csv"), ("All files", "*.*")]

                )

                root.destroy()

            if chosen:

                return chosen

        except Exception as ex:

            print(f"[WorkspaceService] prompt locate file error: {ex}")

        return None



    # ── Multi-Engagement Project Workspaces ────────────────────────────────

    def list_projects(self):

        from services.project_manager import ProjectManager

        active_slug = self._settings.get("active_project", "default")

        projs = ProjectManager.list_projects(active_slug)

        return {

            "projects": projs,

            "active_slug": active_slug

        }



    def create_project(self, name, description=""):

        from services.project_manager import ProjectManager

        return ProjectManager.create_project(name, description)



    def switch_project(self, slug):

        from services.project_manager import ProjectManager

        res = ProjectManager.switch_project(slug, self.api)

        if res.get("status") == "success":

            self.api._push_call("onProjectSwitched", res)

        return res



    def export_project(self, slug):

        from services.project_manager import ProjectManager

        return ProjectManager.export_project(slug)



    def import_project_dialog(self):

        try:

            if not self._window:

                return {"error": "Window not available"}

            file_types = ("TI Studio Audit Package (*.tiaudit;*.zip)", "All Files (*.*)")

            res = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=file_types)

            if not res or len(res) == 0:

                return {"cancelled": True}

            pkg_path = res[0]

            from services.project_manager import ProjectManager

            import_res = ProjectManager.import_project(pkg_path)

            if import_res.get("status") == "success":

                self.switch_project(import_res["imported_slug"])

            return import_res

        except Exception as e:

            return {"error": str(e)}

    def open_folder(self, filepath):
        try:
            if not filepath:
                return {"error": "No file path provided"}
            clean_path = str(filepath).strip().strip("'\"")
            norm_path = os.path.normpath(clean_path)
            import subprocess
            if os.path.isfile(norm_path):
                subprocess.Popen(['explorer', '/select,', norm_path])
            elif os.path.isdir(norm_path):
                subprocess.Popen(['explorer', norm_path])
            else:
                parent = os.path.dirname(norm_path)
                if os.path.exists(parent):
                    subprocess.Popen(['explorer', parent])
                else:
                    return {"error": f"Folder not found: {norm_path}"}
            return {"status": "opened_folder", "path": norm_path}
        except Exception as e:
            return {"error": str(e)}



    def _get_database_validity_and_row_count(self, db_path, table_name="ddo_payments"):

        """

        Safely checks if db_path exists, is a valid SQLite DB, and returns (is_valid, row_count, actual_table_name).

        Supports legacy/alternative table names: ddo_payments, payments, merged_payments, pol_payments.

        """

        if not db_path or not os.path.exists(db_path) or os.path.getsize(db_path) < 4096:

            return False, 0, None

        try:

            with sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True, timeout=5.0) as conn:

                cur = conn.cursor()

                tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()]

                if not tables:

                    return False, 0, None

                candidate_tables = [table_name, "ddo_payments", "payments", "merged_payments", "pol_payments"]

                for tbl in candidate_tables:

                    if tbl in tables:

                        try:

                            cnt = cur.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]

                            if cnt > 0:

                                return True, cnt, tbl

                        except Exception:

                            pass

                for tbl in tables:

                    if tbl.startswith("_") or tbl.startswith("sqlite_") or "summary" in tbl or "metadata" in tbl:

                        continue

                    try:

                        cnt = cur.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]

                        if cnt > 0:

                            return True, cnt, tbl

                    except Exception:

                        pass

            return False, 0, None

        except Exception:

            return False, 0, None


    def _find_matching_sibling_database(self, treasury_name):

        """

        Scans sibling directories of base_dir (e.g. TI Studio Pro v3.4.3, etc.)

        for a valid payments.db matching the requested treasury.

        Returns the database with the highest row count if multiple match.

        """

        try:

            base_dir = getattr(self.api, "_base_dir", None) or os.getcwd()

            parent_dir = os.path.abspath(os.path.join(base_dir, ".."))

            if not os.path.isdir(parent_dir):

                return None

            matches = []

            for sib in os.listdir(parent_dir):

                sib_dir = os.path.join(parent_dir, sib)

                if os.path.isdir(sib_dir) and sib_dir != base_dir and any(k in sib.lower() for k in ["ti studio", "ifmis"]):

                    sib_db = os.path.join(sib_dir, "POL Analyser", "payments.db")

                    if os.path.isfile(sib_db):

                        is_v, row_cnt, tbl = self._get_database_validity_and_row_count(sib_db)

                        if is_v and row_cnt > 0 and self._is_database_matching_treasury(sib_db, treasury_name):

                            matches.append((sib_db, row_cnt, tbl))

            if matches:

                matches.sort(key=lambda x: x[1], reverse=True)

                return matches[0][0]

            return None

        except Exception as e:

            print(f"[WorkspaceService] Notice finding sibling DB: {e}")

            return None