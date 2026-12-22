# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Project Engagement Manager
Handles multi-engagement workspace isolation, allowing auditors to switch
between different departments/years without mixing database records.
Supports .tiaudit project packaging for sharing audit cases.
"""
import os
import sys
import json
import shutil
import sqlite3
import datetime
from services.common import (
    BASE_DIR,
    EXE_DIR,
    SETTINGS_FILE,
    resolve_configured_storage_root,
    resolve_default_export_dir,
    resolve_user_data_dir,
)


class ProjectManager:
    """Manages isolated audit workspaces and .tiaudit case bundles."""

    PROJECTS_DIR = resolve_user_data_dir("projects", legacy_base=BASE_DIR, create=False)

    @classmethod
    def _get_projects_dir(cls, settings=None, create=False):
        target = resolve_user_data_dir("projects", settings=settings, legacy_base=BASE_DIR, create=create)
        cls.PROJECTS_DIR = target
        return target

    @classmethod
    def _all_projects_dirs(cls, settings=None):
        primary = cls._get_projects_dir(settings=settings, create=False)
        dirs = [primary] if primary else []
        legacy = os.path.join(BASE_DIR, "USER_DATA", "projects")
        if legacy and os.path.normcase(os.path.abspath(legacy)) != os.path.normcase(os.path.abspath(primary or "")):
            dirs.append(legacy)
        return dirs

    @classmethod
    def _resolve_existing_project_dir(cls, slug, settings=None):
        for root in cls._all_projects_dirs(settings=settings):
            cand = os.path.join(root, slug)
            if os.path.exists(cand):
                return cand
        return os.path.join(cls._get_projects_dir(settings=settings, create=False), slug)

    @classmethod
    def _ensure_projects_dir(cls, settings=None):
        projects_root = cls._get_projects_dir(settings=settings, create=True)
        # Ensure default project exists
        default_dir = os.path.join(projects_root, "default")
        if not os.path.exists(default_dir):
            os.makedirs(default_dir, exist_ok=True)
            meta = {
                "name": "Default Audit",
                "slug": "default",
                "description": "Default workspace for POL and PayRoll audit",
                "created_at": datetime.datetime.now().isoformat(),
                "last_modified": datetime.datetime.now().isoformat()
            }
            with open(os.path.join(default_dir, "meta.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=4)
        return projects_root

    @classmethod
    def _slugify(cls, text):
        clean = "".join(c for c in text if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
        return clean or "unnamed_project"

    @classmethod
    def get_active_project_slug(cls, settings=None):
        cls._ensure_projects_dir()
        if settings and "active_project" in settings:
            return settings["active_project"]
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    s = json.load(f)
                    return s.get("active_project", "default")
            except Exception:
                pass
        return "default"

    @classmethod
    def get_project_db_path(cls, slug=None, db_filename="payments.db"):
        projects_root = cls._ensure_projects_dir()
        s = slug or cls.get_active_project_slug()
        p_dir = os.path.join(projects_root, s)
        os.makedirs(p_dir, exist_ok=True)
        return os.path.join(p_dir, db_filename)

    @classmethod
    def list_projects(cls, active_slug=None):
        cls._ensure_projects_dir()
        active = active_slug or cls.get_active_project_slug()
        projects = []
        seen_folders = set()

        for root in cls._all_projects_dirs():
            if not root or not os.path.isdir(root):
                continue
            for folder in os.listdir(root):
                if folder in seen_folders:
                    continue
                p_dir = os.path.join(root, folder)
                if not os.path.isdir(p_dir):
                    continue
                seen_folders.add(folder)
                meta_path = os.path.join(p_dir, "meta.json")
                if os.path.exists(meta_path):
                    try:
                        with open(meta_path, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                    except Exception:
                        meta = {"name": folder, "slug": folder}
                else:
                    meta = {"name": folder, "slug": folder, "description": ""}

                meta["slug"] = folder
                meta["is_active"] = (folder == active)

                # Record stats
                pol_db = os.path.join(p_dir, "payments.db")
                meta["pol_rows"] = 0
                if os.path.exists(pol_db):
                    try:
                        con = sqlite3.connect(pol_db, timeout=30.0)
                        meta["pol_rows"] = int(con.execute("SELECT count(*) FROM ddo_payments").fetchone()[0])
                        con.close()
                    except Exception:
                        pass

                payroll_db = os.path.join(p_dir, "salary_data.db")
                meta["payroll_rows"] = 0
                if os.path.exists(payroll_db):
                    try:
                        con = sqlite3.connect(payroll_db, timeout=30.0)
                        for p_tbl in ("salary_data", "salary_records"):
                            try:
                                meta["payroll_rows"] = int(con.execute(f"SELECT count(*) FROM {p_tbl}").fetchone()[0])
                                break
                            except Exception:
                                pass
                        con.close()
                    except Exception:
                        pass

                projects.append(meta)

        return sorted(projects, key=lambda p: (not p["is_active"], p.get("name", "").lower()))

    @classmethod
    def create_project(cls, name, description=""):
        projects_root = cls._ensure_projects_dir()
        slug = cls._slugify(name)
        p_dir = os.path.join(projects_root, slug)
        if os.path.exists(p_dir):
            return {"error": f"An audit project with name '{name}' already exists."}

        os.makedirs(p_dir, exist_ok=True)
        meta = {
            "name": name.strip(),
            "slug": slug,
            "description": description.strip(),
            "created_at": datetime.datetime.now().isoformat(),
            "last_modified": datetime.datetime.now().isoformat()
        }
        with open(os.path.join(p_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=4)

        return {"status": "success", "project": meta}

    @classmethod
    def switch_project(cls, slug, api=None):
        api_settings = getattr(api, "_settings", None) if api else None
        cls._ensure_projects_dir(settings=api_settings)
        p_dir = cls._resolve_existing_project_dir(slug, settings=api_settings)
        if not os.path.exists(p_dir):
            return {"error": f"Project '{slug}' not found."}

        # Update settings
        target_settings_file = (getattr(api, "_settings_file", None) if api else None) or SETTINGS_FILE
        settings_data = {}
        if os.path.exists(target_settings_file):
            try:
                with open(target_settings_file, "r", encoding="utf-8") as f:
                    settings_data = json.load(f)
            except Exception:
                pass

        settings_data["active_project"] = slug
        with open(target_settings_file, "w", encoding="utf-8") as f:
            json.dump(settings_data, f, indent=4)

        if api and hasattr(api, "_settings"):
            api._settings["active_project"] = slug

        # Point merge_logic and databases to new project folder
        new_pol_db = os.path.join(p_dir, "payments.db")
        try:
            import merge_logic
            merge_logic.DB_NAME = new_pol_db
            merge_logic._DF_CACHE_RAW = None
            merge_logic._DF_CACHE_FILTERED = None
            if hasattr(merge_logic, "clear_memory_caches"):
                merge_logic.clear_memory_caches(new_pol_db)
        except Exception:
            pass

        try:
            import payroll_merge_logic
            new_payroll_db = os.path.join(p_dir, "salary_data.db")
            payroll_merge_logic.DB_NAME = new_payroll_db
            if hasattr(payroll_merge_logic, "clear_payroll_df_cache"):
                payroll_merge_logic.clear_payroll_df_cache()
        except Exception:
            pass

        try:
            import payroll_case_manager
            payroll_case_manager.DB_NAME = os.path.join(p_dir, "salary_data.db")
        except Exception:
            pass

        if api:
            try:
                api._current_results = {}
                api._current_vlc_linked_df = None
            except Exception:
                pass
            if getattr(api, "pol", None) is not None:
                api.pol._preview_options_cache = None
                api.pol._cached_vlc_stats = None
            if getattr(api, "search", None) is not None:
                api.search._cached_pol_db = None
                api.search._cached_payroll_db = None

        # Auto-detect treasury and project display name from meta.json or database
        detected_tr = ""
        proj_name = slug
        meta_path = os.path.join(p_dir, "meta.json")
        if os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    m = json.load(f)
                    detected_tr = m.get("treasury") or m.get("current_treasury") or ""
                    proj_name = m.get("name") or slug
            except Exception:
                pass
        
        if not detected_tr and os.path.exists(new_pol_db):
            try:
                con = sqlite3.connect(f"file:{new_pol_db}?mode=ro", uri=True, timeout=30.0)
                cur = con.cursor()
                r = cur.execute("SELECT DISTINCT Voucher_Number FROM ddo_payments WHERE Voucher_Number IS NOT NULL LIMIT 1").fetchone()
                if r and r[0]:
                    from services.treasury_helper import TreasuryResolver
                    code, _ = TreasuryResolver.extract_treasury_from_row({"Voucher_Number": r[0]})
                    if code:
                        detected_tr = TreasuryResolver.get_canonical_name(code)
                con.close()
            except Exception:
                pass

        if detected_tr:
            settings_data["current_treasury"] = detected_tr
            with open(target_settings_file, "w", encoding="utf-8") as f:
                json.dump(settings_data, f, indent=4)
            if api:
                api._current_treasury = detected_tr
                if hasattr(api, "_settings"):
                    api._settings["current_treasury"] = detected_tr
                if hasattr(api, "workspace") and hasattr(api.workspace, "_settings"):
                    api.workspace._settings["current_treasury"] = detected_tr

        return {"status": "success", "active_project": slug, "slug": slug, "name": proj_name, "db_path": new_pol_db, "current_treasury": detected_tr}

    @classmethod
    def export_project(cls, slug, target_dir=None):
        cls._ensure_projects_dir()
        p_dir = cls._resolve_existing_project_dir(slug)
        if not os.path.exists(p_dir):
            return {"error": f"Project '{slug}' not found."}

        if target_dir:
            out_dir = target_dir
        elif resolve_configured_storage_root():
            out_dir = resolve_default_export_dir(create=True)
        else:
            out_dir = os.path.join(BASE_DIR, "output")
        os.makedirs(out_dir, exist_ok=True)
        archive_base = os.path.join(out_dir, f"{slug}_audit_package")
        archive_path = shutil.make_archive(archive_base, "zip", p_dir)
        # Rename to .tiaudit extension
        final_path = archive_base + ".tiaudit"
        if os.path.exists(final_path):
            os.remove(final_path)
        os.rename(archive_path, final_path)

        return {"status": "success", "file": final_path, "size_bytes": os.path.getsize(final_path)}

    @classmethod
    def import_project(cls, tiaudit_path):
        projects_root = cls._ensure_projects_dir()
        if not os.path.exists(tiaudit_path):
            return {"error": "Specified package file does not exist."}

        base_name = os.path.splitext(os.path.basename(tiaudit_path))[0].replace("_audit_package", "")
        slug = cls._slugify(base_name)
        target_dir = os.path.join(projects_root, slug)
        if os.path.exists(target_dir):
            slug = f"{slug}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
            target_dir = os.path.join(cls.PROJECTS_DIR, slug)

        os.makedirs(target_dir, exist_ok=True)
        shutil.unpack_archive(tiaudit_path, target_dir, "zip")

        # Update meta slug
        meta_file = os.path.join(target_dir, "meta.json")
        if os.path.exists(meta_file):
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                meta["slug"] = slug
                with open(meta_file, "w", encoding="utf-8") as f:
                    json.dump(meta, f, indent=4)
            except Exception:
                pass

        return {"status": "success", "imported_slug": slug}
