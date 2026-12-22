# -*- coding: utf-8 -*-
"""
TI Studio Pro — Web Server Edition: User Workspace Manager
Manages isolated workspaces, storage paths, uploads, and per-user TIStudioAPI session instances.
"""
import os
import sys
import json
import shutil
import threading
import time
from typing import Dict, Any, List, Optional
from datetime import datetime

# Resolve base paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_DATA_ROOT = os.path.join(BASE_DIR, "USER_DATA")
WORKSPACES_ROOT = os.path.join(USER_DATA_ROOT, "workspaces")
SHARED_STORAGE_ROOT = os.path.join(USER_DATA_ROOT, "shared_storage")

# Approved host PC locations accessible across the local network
ALLOWED_HOST_DIRECTORIES = [
    os.path.normpath("D:/POL ANALYSIS"),
    os.path.normpath("D:/COMPAY")
]

os.makedirs(WORKSPACES_ROOT, exist_ok=True)
os.makedirs(SHARED_STORAGE_ROOT, exist_ok=True)


class UserWorkspaceManager:
    """Orchestrates isolated user directories, uploaded files, and TIStudioAPI instances."""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self._user_apis: Dict[str, Any] = {}
        self._api_lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = UserWorkspaceManager()
            return cls._instance

    @staticmethod
    def clean_username(username: str) -> str:
        """Sanitizes username for filesystem directory paths while preserving valid identifiers."""
        if not username:
            return "auditor"
        clean = "".join(c for c in str(username).strip() if c.isalnum() or c in ('_', '-', '.', '@', '+')).strip('. ')
        return clean.lower() or "auditor"

    def get_user_workspace_paths(self, username: str) -> Dict[str, str]:
        """Returns the isolated workspace directory paths for a specific user."""
        clean_user = self.clean_username(username)
        user_root = os.path.join(WORKSPACES_ROOT, clean_user)
        paths = {
            "root": user_root,
            "uploads": os.path.join(user_root, "uploads"),
            "exports": os.path.join(user_root, "exports"),
            "downloads": os.path.join(user_root, "downloads"),
            "data": os.path.join(user_root, "data"),
            "settings": os.path.join(user_root, "data", "settings.json"),
            "shared": SHARED_STORAGE_ROOT
        }
        for k in ["root", "uploads", "exports", "downloads", "data"]:
            os.makedirs(paths[k], exist_ok=True)
        return paths

    def get_or_create_user_api(self, username: str, event_loop=None) -> Any:
        """Retrieves or creates a dedicated TIStudioAPI instance bound to this user."""
        clean_user = self.clean_username(username)
        with self._api_lock:
            if clean_user in self._user_apis:
                api = self._user_apis[clean_user]
                if event_loop and hasattr(api.ipc, "set_event_loop"):
                    api.ipc.set_event_loop(event_loop)
                return api

            # Initialize user-specific settings
            paths = self.get_user_workspace_paths(clean_user)
            settings = {
                "theme": "Dark",
                "username": clean_user,
                "current_treasury": "Bhopal",
                "storage_root": paths["data"],
                "downloader_folder": paths["downloads"],
                "export_folder": paths["exports"],
            }
            if os.path.exists(paths["settings"]):
                try:
                    with open(paths["settings"], "r", encoding="utf-8") as f:
                        saved = json.load(f)
                        settings.update(saved)
                except Exception:
                    pass
            else:
                try:
                    with open(paths["settings"], "w", encoding="utf-8") as f:
                        json.dump(settings, f, indent=4)
                except Exception:
                    pass

            # Import TIStudioAPI and WebIPCBridge
            from api import TIStudioAPI
            from core.gateway.web_ipc_bridge import WebIPCBridge

            api = TIStudioAPI(settings, BASE_DIR)
            api.ipc = WebIPCBridge(username=clean_user)
            if event_loop:
                api.ipc.set_event_loop(event_loop)

            # Route workspace service storage roots to the user's private data folder
            api._settings = settings
            api._settings_file = paths["settings"]
            api._username = clean_user
            api._current_treasury = settings.get("current_treasury", "Bhopal")

            self._user_apis[clean_user] = api
            return api

    def get_online_users_status(self) -> Dict[str, Dict[str, Any]]:
        """Returns map of clean_user -> {is_online: bool, connection_count: int}."""
        status_map = {}
        with self._api_lock:
            for uname, api in self._user_apis.items():
                conn_count = api.ipc.active_connection_count if (hasattr(api, "ipc") and hasattr(api.ipc, "active_connection_count")) else 0
                status_map[uname] = {
                    "is_online": conn_count > 0,
                    "connection_count": conn_count
                }
        return status_map

    def get_user_storage_summary(self, username: str) -> Dict[str, Any]:
        """Calculates total disk storage used by this user's private workspace."""
        clean_user = self.clean_username(username)
        paths = self.get_user_workspace_paths(clean_user)
        root = paths.get("root")
        total_bytes = 0
        file_count = 0
        if root and os.path.exists(root):
            for dirpath, dirnames, filenames in os.walk(root):
                for f in filenames:
                    fp = os.path.join(dirpath, f)
                    try:
                        total_bytes += os.path.getsize(fp)
                        file_count += 1
                    except OSError:
                        pass

        if total_bytes < 1024 * 1024:
            fmt = f"{total_bytes / 1024:.1f} KB" if total_bytes > 0 else "0 KB"
        elif total_bytes < 1024 * 1024 * 1024:
            fmt = f"{total_bytes / (1024 * 1024):.1f} MB"
        else:
            fmt = f"{total_bytes / (1024 * 1024 * 1024):.2f} GB"

        return {
            "total_bytes": total_bytes,
            "total_formatted": fmt,
            "file_count": file_count
        }

    def disconnect_user(self, username: str):
        """Forces immediate websocket disconnect for all open tabs of a user."""
        clean_user = self.clean_username(username)
        with self._api_lock:
            if clean_user in self._user_apis:
                api = self._user_apis[clean_user]
                if hasattr(api, "ipc") and hasattr(api.ipc, "close_all_connections"):
                    api.ipc.close_all_connections()

    def save_uploaded_file(self, username: str, filename: str, content: bytes, rel_path: str = None) -> Dict[str, Any]:
        """Saves an uploaded file into the user's workspace upload folder, supporting subfolder hierarchies."""
        paths = self.get_user_workspace_paths(username)
        upload_root = paths["uploads"]

        clean_rel = ""
        root_folder = ""
        if rel_path and isinstance(rel_path, str):
            normalized = rel_path.replace("\\", "/").strip("/")
            parts = [p for p in normalized.split("/") if p and p not in (".", "..")]
            if parts:
                clean_rel = os.path.join(*parts)
                if len(parts) > 1:
                    root_folder = parts[0]

        if clean_rel:
            dest_path = os.path.join(upload_root, clean_rel)
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        else:
            safe_name = os.path.basename(filename)
            safe_name = "".join(c for c in safe_name if c.isalnum() or c in (' ', '.', '_', '-')).strip()
            if not safe_name:
                safe_name = f"upload_{int(datetime.now().timestamp())}.xlsx"
            dest_path = os.path.join(upload_root, safe_name)
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)

        with open(dest_path, "wb") as out_f:
            if isinstance(content, (bytes, bytearray)):
                out_f.write(content)
            elif hasattr(content, "read"):
                if hasattr(content, "seek"):
                    try:
                        content.seek(0)
                    except Exception:
                        pass
                while True:
                    chunk = content.read(1024 * 1024)
                    if not chunk:
                        break
                    out_f.write(chunk)

        file_size = os.path.getsize(dest_path)
        root_folder_path = os.path.join(upload_root, root_folder) if root_folder else None

        return {
            "name": os.path.basename(dest_path),
            "path": dest_path,
            "rel_path": clean_rel or os.path.basename(dest_path),
            "root_folder": root_folder,
            "root_folder_path": root_folder_path,
            "size": file_size,
            "size_str": f"{file_size / (1024*1024):.2f} MB" if file_size >= 1024*1024 else f"{file_size / 1024:.1f} KB",
            "modified": datetime.fromtimestamp(os.path.getmtime(dest_path)).strftime("%Y-%m-%d %H:%M:%S")
        }

    def list_user_files(self, username: str) -> List[Dict[str, Any]]:
        """Lists files and folders uploaded or stored in user's workspace."""
        paths = self.get_user_workspace_paths(username)
        items = []
        upload_root = paths["uploads"]

        # 1. Discover top-level folders in uploads/
        try:
            for entry in os.scandir(upload_root):
                if entry.is_dir() and not entry.name.startswith((".", "~")):
                    excel_count = 0
                    total_bytes = 0
                    for root, _, files in os.walk(entry.path):
                        for f in files:
                            if f.lower().endswith((".xlsx", ".xls", ".csv")) and not f.startswith("~"):
                                excel_count += 1
                                try:
                                    total_bytes += os.path.getsize(os.path.join(root, f))
                                except Exception:
                                    pass
                    if excel_count > 0:
                        items.append({
                            "name": f"📁 {entry.name} ({excel_count} files in subfolders)",
                            "raw_name": entry.name,
                            "path": entry.path,
                            "type": "user_folder",
                            "is_folder": True,
                            "file_count": excel_count,
                            "size": total_bytes,
                            "size_str": f"{total_bytes / (1024*1024):.2f} MB" if total_bytes >= 1024*1024 else f"{total_bytes / 1024:.1f} KB",
                            "modified": datetime.fromtimestamp(os.path.getmtime(entry.path)).strftime("%Y-%m-%d %H:%M")
                        })
        except Exception:
            pass

        # 2. Discover individual files
        for root, _, filenames in os.walk(upload_root):
            for f in filenames:
                if f.startswith("~") or f.startswith("."):
                    continue
                ext = os.path.splitext(f)[1].lower()
                if ext in ('.xlsx', '.xls', '.csv', '.db', '.sqlite'):
                    full_p = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(full_p)
                        rel = os.path.relpath(full_p, upload_root)
                        items.append({
                            "name": rel if rel != f else f,
                            "path": full_p,
                            "type": "user_upload",
                            "is_folder": False,
                            "size": sz,
                            "size_str": f"{sz / (1024*1024):.2f} MB" if sz >= 1024*1024 else f"{sz / 1024:.1f} KB",
                            "modified": datetime.fromtimestamp(os.path.getmtime(full_p)).strftime("%Y-%m-%d %H:%M")
                        })
                    except Exception:
                        pass
        return items

    def is_path_allowed(self, path: str, username: str = None) -> bool:
        """Verifies that a filesystem path is within explicitly approved host or workspace folders."""
        if not path or not isinstance(path, str):
            return False
        try:
            norm = os.path.normpath(os.path.abspath(path))
            for allowed in ALLOWED_HOST_DIRECTORIES:
                if norm == allowed or norm.startswith(allowed + os.sep):
                    return True
            for shared in [os.path.normpath(SHARED_STORAGE_ROOT), os.path.normpath(os.path.join(BASE_DIR, "data"))]:
                if norm == shared or norm.startswith(shared + os.sep):
                    return True
            if username:
                user_ws = os.path.normpath(self.get_user_workspace_paths(username)["root"])
                if norm == user_ws or norm.startswith(user_ws + os.sep):
                    return True
            return False
        except Exception:
            return False

    def browse_directory(self, target_path: Optional[str] = None, username: str = None) -> Dict[str, Any]:
        """Provides fast, non-blocking single-level directory inspection of allowed host folders."""
        if not target_path or target_path.strip() in ("", "roots", "root"):
            roots = []
            for h_dir, desc in [
                ("D:\\POL ANALYSIS", "5-Year & Period-Wise Treasury Datasets"),
                ("D:\\COMPAY", "Comprehensive Payroll & Split Treasury Records"),
                (SHARED_STORAGE_ROOT, "Server Shared Storage Library"),
            ]:
                if os.path.exists(h_dir):
                    roots.append({
                        "name": os.path.basename(h_dir),
                        "path": os.path.normpath(h_dir),
                        "is_folder": True,
                        "type": "host_folder",
                        "description": desc
                    })
            if username:
                user_uploads = self.get_user_workspace_paths(username)["uploads"]
                if os.path.exists(user_uploads):
                    roots.append({
                        "name": f"My Workspace Uploads ({username})",
                        "path": os.path.normpath(user_uploads),
                        "is_folder": True,
                        "type": "user_workspace",
                        "description": "Files uploaded in your current session"
                    })
            return {
                "success": True,
                "is_root": True,
                "current_path": "",
                "parent_path": None,
                "name": "Host PC Server Locations",
                "folders": roots,
                "files": []
            }

        norm_path = os.path.normpath(os.path.abspath(target_path))
        if not self.is_path_allowed(norm_path, username):
            return {"success": False, "error": "Access denied. Path is not inside allowed host directories."}

        if not os.path.exists(norm_path) or not os.path.isdir(norm_path):
            return {"success": False, "error": "Directory does not exist on server."}

        folders = []
        files = []
        try:
            with os.scandir(norm_path) as it:
                for entry in it:
                    if entry.name.startswith((".", "~")):
                        continue
                    try:
                        mtime_str = datetime.fromtimestamp(entry.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                    except Exception:
                        mtime_str = ""

                    if entry.is_dir():
                        folders.append({
                            "name": entry.name,
                            "path": entry.path,
                            "is_folder": True,
                            "type": "host_folder",
                            "modified": mtime_str
                        })
                    elif entry.is_file():
                        ext = os.path.splitext(entry.name)[1].lower()
                        if ext in ('.xlsx', '.xls', '.csv', '.db', '.sqlite', '.sqlite3', '.parquet'):
                            try:
                                sz = entry.stat().st_size
                                sz_str = f"{sz / (1024*1024):.2f} MB" if sz >= 1024*1024 else f"{sz / 1024:.1f} KB"
                            except Exception:
                                sz = 0
                                sz_str = ""
                            files.append({
                                "name": entry.name,
                                "path": entry.path,
                                "is_folder": False,
                                "type": "host_file",
                                "size": sz,
                                "size_str": sz_str,
                                "modified": mtime_str
                            })
        except Exception as e:
            return {"success": False, "error": f"Error reading directory: {str(e)}"}

        folders.sort(key=lambda x: x["name"].lower())
        files.sort(key=lambda x: x["name"].lower())

        is_root_dir = any(norm_path == os.path.normpath(r) for r in [
            "D:\\POL ANALYSIS", "D:\\COMPAY", SHARED_STORAGE_ROOT
        ]) or (username and norm_path == os.path.normpath(self.get_user_workspace_paths(username)["uploads"]))

        parent = None if is_root_dir else os.path.dirname(norm_path)
        if parent and not self.is_path_allowed(parent, username):
            parent = None

        return {
            "success": True,
            "is_root": False,
            "current_path": norm_path,
            "parent_path": parent,
            "name": os.path.basename(norm_path),
            "folders": folders,
            "files": files,
            "can_select_this_folder": True
        }

    def list_server_shared_files(self) -> List[Dict[str, Any]]:
        """Lists existing shared treasury files and folders residing on the host PC server storage."""
        items = []
        scan_dirs = [SHARED_STORAGE_ROOT]
        for h_dir in ALLOWED_HOST_DIRECTORIES:
            if os.path.exists(h_dir) and h_dir not in scan_dirs:
                scan_dirs.append(h_dir)

        base_data_dir = os.path.join(BASE_DIR, "data")
        if os.path.exists(base_data_dir):
            scan_dirs.append(base_data_dir)

        for s_dir in scan_dirs:
            if not os.path.exists(s_dir):
                continue

            try:
                for entry in os.scandir(s_dir):
                    if entry.is_dir() and not entry.name.startswith((".", "~")):
                        items.append({
                            "name": f"📁 {entry.name}",
                            "raw_name": entry.name,
                            "path": entry.path,
                            "type": "server_shared",
                            "is_folder": True,
                            "folder": os.path.basename(s_dir),
                            "size_str": "Folder",
                            "modified": datetime.fromtimestamp(os.path.getmtime(entry.path)).strftime("%Y-%m-%d %H:%M")
                        })
                    elif entry.is_file():
                        ext = os.path.splitext(entry.name)[1].lower()
                        if ext in ('.xlsx', '.xls', '.csv', '.db', '.sqlite', '.parquet') and not entry.name.startswith("~"):
                            sz = entry.stat().st_size
                            items.append({
                                "name": entry.name,
                                "path": entry.path,
                                "type": "server_shared",
                                "is_folder": False,
                                "folder": os.path.basename(s_dir),
                                "size": sz,
                                "size_str": f"{sz / (1024*1024):.2f} MB" if sz >= 1024*1024 else f"{sz / 1024:.1f} KB",
                                "modified": datetime.fromtimestamp(entry.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                            })
            except Exception:
                pass
        return items

    def is_allowed_download_path(self, username: str, target_path: str) -> bool:
        """
        Validates that a file requested via /api/files/download resides strictly inside the
        authenticated user's isolated workspace or configured read-only ALLOWED_HOST_DIRECTORIES,
        and never references credentials, auth DBs, or sibling users' files.
        """
        if not target_path or not isinstance(target_path, str):
            return False
        try:
            real_target = os.path.realpath(target_path)
        except Exception:
            return False

        paths = self.get_user_workspace_paths(username)
        auth_root = os.path.realpath(os.path.join(USER_DATA_ROOT, "auth"))
        for blocked in (auth_root, os.path.realpath(paths["settings"])):
            try:
                if os.path.commonpath([blocked, real_target]) == blocked:
                    return False
            except ValueError:
                pass

        if os.path.basename(real_target).lower() in ("users.db", "users_registry.json", "license.key", "settings.json"):
            return False

        allowed_roots = [
            os.path.realpath(paths["uploads"]),
            os.path.realpath(paths["exports"]),
            os.path.realpath(paths["downloads"]),
            os.path.realpath(paths["data"]),
            *[os.path.realpath(d) for d in ALLOWED_HOST_DIRECTORIES if d],
        ]
        for root in allowed_roots:
            try:
                if os.path.commonpath([root, real_target]) == root:
                    return True
            except ValueError:
                continue
        return False

    def is_safe_user_file_path(self, username: str, target_path: str) -> bool:
        """
        Validates that a path is strictly located within the specified user's uploads or exports folder.
        STRICT SECURITY: Permanently denies any write or delete operations on host folders or system roots.
        """
        if not target_path or not isinstance(target_path, str):
            return False
        paths = self.get_user_workspace_paths(username)
        norm_target = os.path.normcase(os.path.abspath(target_path))

        # Protect user settings file from direct removal
        if norm_target == os.path.normcase(os.path.abspath(paths["settings"])):
            return False

        allowed_roots = [
            os.path.normcase(os.path.abspath(paths["uploads"])),
            os.path.normcase(os.path.abspath(paths["exports"])),
            os.path.normcase(os.path.abspath(paths["downloads"])),
            os.path.normcase(os.path.abspath(paths["data"]))
        ]
        # Never allow deleting anything in host folders, shared roots, or windows system paths
        forbidden_roots = [os.path.normcase(os.path.abspath(d)) for d in ALLOWED_HOST_DIRECTORIES]
        forbidden_roots.append(os.path.normcase(os.path.abspath(SHARED_STORAGE_ROOT)))

        for f_root in forbidden_roots:
            if norm_target == f_root or norm_target.startswith(f_root + os.sep):
                return False

        for a_root in allowed_roots:
            if norm_target.startswith(a_root + os.sep) or norm_target == a_root:
                return True
        return False

    def get_workspace_storage_stats(self, username: str) -> Dict[str, Any]:
        """Calculates storage consumption for a specific user workspace and host free disk space."""
        paths = self.get_user_workspace_paths(username)

        def _dir_size_and_count(dpath):
            total_sz = 0
            cnt = 0
            if not os.path.exists(dpath):
                return 0, 0
            for root, _, files in os.walk(dpath):
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        total_sz += os.path.getsize(fp)
                        cnt += 1
                    except Exception:
                        pass
            return total_sz, cnt

        up_sz, up_cnt = _dir_size_and_count(paths["uploads"])
        exp_sz, exp_cnt = _dir_size_and_count(paths["exports"])
        data_sz, data_cnt = _dir_size_and_count(paths["data"])
        dl_sz, dl_cnt = _dir_size_and_count(paths["downloads"])
        total_sz = up_sz + exp_sz + data_sz + dl_sz

        def _fmt(sz):
            if sz >= 1024 * 1024 * 1024:
                return f"{sz / (1024 * 1024 * 1024):.2f} GB"
            elif sz >= 1024 * 1024:
                return f"{sz / (1024 * 1024):.1f} MB"
            elif sz >= 1024:
                return f"{sz / 1024:.0f} KB"
            return f"{sz} B"

        drive_free_str = "Unknown"
        drive_total_str = "Unknown"
        try:
            usage = shutil.disk_usage(paths["root"])
            drive_free_str = _fmt(usage.free)
            drive_total_str = _fmt(usage.total)
        except Exception:
            pass

        return {
            "username": username,
            "total_bytes": total_sz,
            "total_str": _fmt(total_sz),
            "uploads_bytes": up_sz,
            "uploads_str": _fmt(up_sz),
            "uploads_count": up_cnt,
            "exports_bytes": exp_sz,
            "exports_str": _fmt(exp_sz),
            "exports_count": exp_cnt,
            "data_bytes": data_sz,
            "data_str": _fmt(data_sz),
            "downloads_bytes": dl_sz,
            "downloads_str": _fmt(dl_sz),
            "drive_free": drive_free_str,
            "drive_total": drive_total_str
        }

    def list_user_deletable_files(self, username: str) -> List[Dict[str, Any]]:
        """Returns list of files in uploads, exports, and active treasury databases that the user can manage/delete."""
        paths = self.get_user_workspace_paths(username)
        file_list = []

        for category, dir_path in [("upload", paths["uploads"]), ("export", paths["exports"])]:
            if not os.path.exists(dir_path):
                continue
            for root, _, files in os.walk(dir_path):
                for f in files:
                    if f.startswith((".", "~")):
                        continue
                    full_p = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(full_p)
                        mtime = os.path.getmtime(full_p)
                        rel_p = os.path.relpath(full_p, dir_path)
                        file_list.append({
                            "name": f,
                            "rel_path": rel_p,
                            "path": full_p,
                            "category": category,
                            "size": sz,
                            "size_str": f"{sz / (1024*1024):.2f} MB" if sz >= 1024*1024 else f"{sz / 1024:.1f} KB",
                            "modified": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
                        })
                    except Exception:
                        pass

        # Scan data directory for active treasury databases
        data_dir = paths["data"]
        if os.path.exists(data_dir):
            for entry in os.scandir(data_dir):
                if entry.is_dir():
                    tr_name = entry.name
                    for sub in os.scandir(entry.path):
                        if sub.is_file() and sub.name.endswith(".db"):
                            full_p = sub.path
                            try:
                                sz = os.path.getsize(full_p)
                                mtime = os.path.getmtime(full_p)
                                file_list.append({
                                    "name": f"Treasury DB — {tr_name} ({sub.name})",
                                    "rel_path": f"{tr_name}/{sub.name}",
                                    "path": full_p,
                                    "category": "database",
                                    "treasury": tr_name,
                                    "size": sz,
                                    "size_str": f"{sz / (1024*1024*1024):.2f} GB" if sz >= 1024*1024*1024 else f"{sz / (1024*1024):.2f} MB",
                                    "modified": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
                                })
                            except Exception:
                                pass

        file_list.sort(key=lambda x: x.get("modified", ""), reverse=True)
        return file_list

    def delete_workspace_file(self, username: str, target_path: str) -> Dict[str, Any]:
        """Safely deletes an uploaded, exported, or database file belonging strictly to this user."""
        if not self.is_safe_user_file_path(username, target_path):
            return {
                "success": False,
                "error": "Permission denied: You can only delete files inside your private workspace. Host files are protected."
            }

        if not os.path.exists(target_path):
            return {"success": False, "error": "File does not exist."}

        try:
            # Clear caches if deleting a database file
            if target_path.endswith(".db"):
                try:
                    import merge_logic
                    merge_logic.clear_memory_caches(target_path)
                except Exception:
                    pass
                import gc
                gc.collect()
                for ext in ["-wal", "-shm", "-journal"]:
                    extra = target_path + ext
                    if os.path.exists(extra):
                        try: os.remove(extra)
                        except Exception: pass

            if os.path.isdir(target_path):
                shutil.rmtree(target_path)
            else:
                try:
                    os.remove(target_path)
                except Exception:
                    import gc
                    gc.collect()
                    import time
                    time.sleep(0.1)
                    try:
                        os.remove(target_path)
                    except Exception as e_del:
                        return {"success": False, "error": f"Database file is currently in active use: {str(e_del)}"}

            # If parent directory in data is now empty or only has session json, cleanup treasury folder
            parent_dir = os.path.dirname(target_path)
            paths = self.get_user_workspace_paths(username)
            if os.path.normcase(os.path.abspath(os.path.dirname(parent_dir))) == os.path.normcase(os.path.abspath(paths["data"])):
                remaining = [f for f in os.listdir(parent_dir) if not f.startswith(".")]
                if all(f.endswith(".json") for f in remaining):
                    try: shutil.rmtree(parent_dir, ignore_errors=True)
                    except Exception: pass

            return {"success": True, "message": "File removed successfully."}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def purge_workspace_files(self, username: str, target: str = "all") -> Dict[str, Any]:
        """
        Purges files belonging strictly to the user's workspace.
        target: 'all' (uploads + exports + temp), 'uploads', 'exports', 'databases', 'complete_wipe', or 'temp'.
        Host PC directories are strictly protected and never touched.
        """
        paths = self.get_user_workspace_paths(username)
        deleted_count = 0
        deleted_bytes = 0

        dirs_to_clean = []
        if target in ("all", "uploads", "complete_wipe"):
            dirs_to_clean.append(paths["uploads"])
        if target in ("all", "exports", "complete_wipe"):
            dirs_to_clean.append(paths["exports"])
        if target in ("all", "downloads", "complete_wipe"):
            dirs_to_clean.append(paths["downloads"])

        for dir_path in dirs_to_clean:
            if not os.path.exists(dir_path):
                continue
            for entry in os.scandir(dir_path):
                entry_path = entry.path
                try:
                    if entry.is_dir():
                        for root, _, files in os.walk(entry_path):
                            for f in files:
                                fp = os.path.join(root, f)
                                try:
                                    deleted_bytes += os.path.getsize(fp)
                                    deleted_count += 1
                                except Exception:
                                    pass
                        shutil.rmtree(entry_path, ignore_errors=True)
                    else:
                        deleted_bytes += os.path.getsize(entry_path)
                        os.remove(entry_path)
                        deleted_count += 1
                except Exception as e:
                    print(f"[Purge error on {entry_path}]: {e}")

        # Purge active treasury databases if requested
        if target in ("databases", "complete_wipe"):
            data_dir = paths["data"]
            if os.path.exists(data_dir):
                try:
                    import merge_logic
                    merge_logic.clear_memory_caches()
                except Exception:
                    pass
                for entry in os.scandir(data_dir):
                    entry_path = entry.path
                    try:
                        if entry.is_dir():
                            for root, _, files in os.walk(entry_path):
                                for f in files:
                                    fp = os.path.join(root, f)
                                    try:
                                        deleted_bytes += os.path.getsize(fp)
                                        deleted_count += 1
                                    except Exception:
                                        pass
                            shutil.rmtree(entry_path, ignore_errors=True)
                        elif entry.is_file() and not entry.name.endswith("settings.json"):
                            deleted_bytes += os.path.getsize(entry_path)
                            os.remove(entry_path)
                            deleted_count += 1
                    except Exception as e:
                        print(f"[Purge error on treasury data {entry_path}]: {e}")

        # Also cleanup system temp caches if target is 'all', 'temp', or 'complete_wipe'
        if target in ("all", "temp", "complete_wipe"):
            temp_count = self.cleanup_expired_temp_files(max_age_hours=0)
            deleted_count += temp_count

        mb_freed = round(deleted_bytes / (1024 * 1024), 2)
        if target == "databases":
            target_name = "treasury databases"
        elif target == "complete_wipe":
            target_name = "workspace files and databases (full reset)"
        elif target == "all":
            target_name = "workspace files (uploads, exports, downloads)"
        else:
            target_name = f"{target} files"

        return {
            "success": True,
            "deleted_count": deleted_count,
            "mb_freed": mb_freed,
            "message": f"Successfully purged {deleted_count} {target_name} ({mb_freed} MB freed)."
        }

    def delete_workspace_files_batch(self, username: str, file_paths: List[str]) -> Dict[str, Any]:
        """Safely deletes a list of uploaded/exported files owned by this user."""
        success_count = 0
        failed_count = 0
        for p in file_paths:
            res = self.delete_workspace_file(username, p)
            if res.get("success"):
                success_count += 1
            else:
                failed_count += 1
        return {
            "success": True,
            "deleted_count": success_count,
            "failed_count": failed_count,
            "message": f"Deleted {success_count} file(s)."
        }


    def cleanup_expired_temp_files(self, max_age_hours: int = 24) -> int:
        """Purges orphaned temporary files and exports older than max_age_hours across workspaces."""
        removed_count = 0
        now = time.time()
        max_age_sec = max_age_hours * 3600

        # Purge temporary OS extraction prefixes
        import tempfile
        sys_temp = tempfile.gettempdir()
        try:
            for item in os.listdir(sys_temp):
                if item.startswith(("ti_audit_export_", "ti_studio_duckdb_")):
                    full_p = os.path.join(sys_temp, item)
                    try:
                        if os.path.getmtime(full_p) < (now - max_age_sec):
                            if os.path.isdir(full_p):
                                shutil.rmtree(full_p, ignore_errors=True)
                            else:
                                os.remove(full_p)
                            removed_count += 1
                    except Exception:
                        pass
        except Exception:
            pass

        return removed_count

    def share_treasury_dossier(self, username: str, treasury_name: str, note: str = "") -> Dict[str, Any]:
        """Copies the active user treasury database and summary into shared_storage for team review."""
        clean_user = self.clean_username(username)
        clean_tr = "".join(c for c in (treasury_name or "audit") if c.isalnum() or c in ('_', '-')).lower()
        paths = self.get_user_workspace_paths(clean_user)

        source_tr_dir = os.path.join(paths["data"], clean_user, clean_tr)
        if not os.path.exists(source_tr_dir):
            source_tr_dir = os.path.join(paths["data"], clean_tr)
        if not os.path.exists(source_tr_dir):
            return {"success": False, "error": f"No analysis database found for treasury '{treasury_name}'."}

        shared_id = f"{clean_tr}_{clean_user}_{int(time.time())}"
        dest_dir = os.path.join(SHARED_STORAGE_ROOT, shared_id)
        os.makedirs(dest_dir, exist_ok=True)

        try:
            for item in os.listdir(source_tr_dir):
                s_item = os.path.join(source_tr_dir, item)
                d_item = os.path.join(dest_dir, item)
                if os.path.isfile(s_item) and s_item.endswith((".db", ".json", ".xlsx", ".csv")):
                    shutil.copy2(s_item, d_item)

            meta = {
                "shared_id": shared_id,
                "treasury_name": treasury_name,
                "shared_by": clean_user,
                "shared_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "note": note or "Shared audit dossier for review"
            }
            with open(os.path.join(dest_dir, "shared_manifest.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=4)

            return {"success": True, "shared_id": shared_id, "message": f"Treasury dossier for '{treasury_name}' shared successfully."}
        except Exception as e:
            return {"success": False, "error": f"Failed to share dossier: {e}"}

    def list_shared_dossiers(self) -> List[Dict[str, Any]]:
        """Lists available shared treasury dossiers across the server."""
        dossiers = []
        if not os.path.exists(SHARED_STORAGE_ROOT):
            return dossiers

        for entry in os.scandir(SHARED_STORAGE_ROOT):
            if entry.is_dir():
                manifest_file = os.path.join(entry.path, "shared_manifest.json")
                if os.path.exists(manifest_file):
                    try:
                        with open(manifest_file, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                            meta["path"] = entry.path
                            dossiers.append(meta)
                    except Exception:
                        pass
        dossiers.sort(key=lambda d: d.get("shared_at", ""), reverse=True)
        return dossiers

    def import_shared_dossier(self, username: str, shared_id: str) -> Dict[str, Any]:
        """Imports a shared treasury dossier into the active user's workspace."""
        import re
        clean_id = str(shared_id or "").strip()
        if not re.match(r"^[A-Za-z0-9_-]{3,80}$", clean_id):
            return {"success": False, "error": "Invalid shared dossier identifier."}

        clean_user = self.clean_username(username)
        paths = self.get_user_workspace_paths(clean_user)

        shared_root_real = os.path.realpath(SHARED_STORAGE_ROOT)
        shared_dir = os.path.realpath(os.path.join(shared_root_real, clean_id))
        try:
            if os.path.commonpath([shared_root_real, shared_dir]) != shared_root_real or shared_dir == shared_root_real:
                return {"success": False, "error": "Invalid shared dossier path."}
        except ValueError:
            return {"success": False, "error": "Invalid shared dossier path."}

        if not os.path.isdir(shared_dir):
            return {"success": False, "error": "Shared dossier not found on server."}

        manifest_file = os.path.join(shared_dir, "shared_manifest.json")
        tr_name = "Imported_Treasury"
        if os.path.exists(manifest_file):
            try:
                with open(manifest_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                    tr_name = meta.get("treasury_name", tr_name)
            except Exception:
                pass

        clean_tr = "".join(c for c in tr_name if c.isalnum() or c in ('_', '-')).lower() or "imported_treasury"
        dest_dir = os.path.join(paths["data"], clean_user, clean_tr)
        os.makedirs(dest_dir, exist_ok=True)

        try:
            for item in os.listdir(shared_dir):
                if item == "shared_manifest.json":
                    continue
                s_item = os.path.join(shared_dir, item)
                d_item = os.path.join(dest_dir, item)
                if os.path.isfile(s_item):
                    shutil.copy2(s_item, d_item)

            return {
                "success": True,
                "treasury_name": tr_name,
                "message": f"Shared dossier for '{tr_name}' imported successfully into your workspace."
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to import dossier: {e}"}

    def delete_user_workspace(self, username: str) -> Dict[str, Any]:
        """Completely removes a user's isolated workspace directory from disk."""
        paths = self.get_user_workspace_paths(username)
        user_root = paths["root"]
        if not os.path.exists(user_root):
            return {"success": True, "message": "Workspace directory was already empty."}

        try:
            try:
                import merge_logic
                merge_logic.clear_memory_caches()
            except Exception:
                pass
            import gc
            gc.collect()

            # Clean read-only flags on Windows if needed
            def _remove_readonly(func, path, excinfo):
                try:
                    import stat
                    os.chmod(path, stat.S_IWRITE)
                    func(path)
                except Exception:
                    pass

            shutil.rmtree(user_root, onerror=_remove_readonly)
            return {"success": True, "message": f"Workspace directory for '{username}' completely removed from disk."}
        except Exception as e:
            return {"success": False, "error": str(e)}

