# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Python↔JS API Gateway Bridge
Exposes all backend operations to the JavaScript frontend via pywebview.
Refactored using the Gateway/Facade pattern to delegate to modular subsystem services.
"""
import os
import sys
import json
import threading
import traceback
import sqlite3
import pandas as pd
import numpy as np
import webview

# Import shared constants and utilities
from services.common import (
    BASE_DIR, EXE_DIR, SETTINGS_FILE, ANALYSER_DIR, DOWNLOADER_DIR, PAYROLL_DIR,
    ensure_app_paths, get_real_desktop, get_all_desktop_dirs, clean_nans, clean_df_for_json
)

# Ensure sub-packages are importable in source/dev mode
ensure_app_paths()

# Initialize analytical infrastructure & DuckDB global memory/temp directory protections
import infrastructure.db_manager

# Monkey-patch subprocess.Popen on Windows to suppress console window popup flash
import subprocess
if sys.platform == "win32":
    _orig_init = subprocess.Popen.__init__
    def _patched_init(self, *args, **kwargs):
        flags = kwargs.get("creationflags", 0)
        kwargs["creationflags"] = flags | 0x08000000  # CREATE_NO_WINDOW
        si = kwargs.get("startupinfo")
        if si is None:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            kwargs["startupinfo"] = si
        else:
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
        _orig_init(self, *args, **kwargs)
    subprocess.Popen.__init__ = _patched_init

# Apply QTimer.singleShot monkeypatch to support headless PySide6 automation running in threads
try:
    from PySide6.QtCore import QTimer
    _orig_singleShot = QTimer.singleShot
    def _safe_singleShot(msec, receiver, member=None):
        if member is None:
            if callable(receiver):
                receiver()
            return
        if hasattr(receiver, "is_mock"):
            if callable(member):
                member()
            return
        try:
            _orig_singleShot(msec, receiver, member)
        except Exception:
            if callable(member):
                member()
    QTimer.singleShot = _safe_singleShot
except Exception as e:
    pass

# Import core IPC bridge & subsystem services
from core.gateway.ipc_bridge import IPCBridge
from services import (
    WorkspaceService, AuditService, POLService,
    EpayService, PayrollService, ExportService, VLCService,
    UpdateService, SearchService, CrossAuditService
)
from services.payroll_downloader_service import PayrollDownloaderService
from services.epay_service import MockEpayPanel, MockEpayApp
from services.pol_service import MockQtWidget, PlaywrightBridgeRunner
from services.feedback_engine import feedback_engine


class TIStudioAPI:
    """Gateway Facade between JavaScript frontend and Python subsystem services."""

    def __init__(self, settings, base_dir):
        self._window = None
        self._settings = settings
        self._base_dir = base_dir
        self._current_results = {}      # {flag_num: result_dict}
        self._current_flag = None
        self._current_vlc_linked_df = None
        self._db_treasury = None        # Name of treasury the active payments.db belongs to
        self._merge_lock = threading.Lock()
        self._analysis_lock = threading.Lock()
        self._results_lock = threading.Lock()
        self._js_lock = threading.Lock()
        self._downloader_runner = None

        # Core IPC Bridge
        self.ipc = IPCBridge()

        import payroll_api
        self.payroll_api = payroll_api.PayRollAPI(self)

        # Initialize Subsystem Services
        self.workspace = WorkspaceService(self)
        self.audit = AuditService(self)
        self.pol = POLService(self)
        self.epay = EpayService(self)
        self.payroll = PayrollService(self)
        self.export = ExportService(self)
        self.vlc = VLCService(self)
        self.update = UpdateService(self)
        self.search = SearchService(self)
        self.cross_audit = CrossAuditService(self)
        self.payroll_dl = PayrollDownloaderService(self)
        from services.license_service import LicenseService
        self.license = LicenseService(self)
        from services.bug_report_service import BugReportService
        self.bug_report = BugReportService(self)

    def set_window(self, window):
        self._window = window
        self.ipc.set_window(window)
        threading.Thread(target=self._startup_security_and_telemetry, daemon=True, name="StartupSecurityThread").start()

    def _startup_security_and_telemetry(self):
        try:
            try:
                from infrastructure.db_manager import cleanup_stale_temp_dirs
                cleanup_stale_temp_dirs(max_age_hours=24)
            except Exception:
                pass
            from services.security_service import check_remote_security
            from services.telemetry_service import track_startup
            status = check_remote_security()
            username = self.workspace.get_username() if hasattr(self, 'workspace') else 'Auditor'
            track_startup(username)
            if not status.get("allowed", True):
                reason = status.get("reason", "This workstation has been blocked by Administrator.")
                self._push_call("handleWorkstationBlocked", reason)
                return

            # Cryptographic Workstation License Verification
            lic_status = self.license.verify_installation()
            if not lic_status.get("valid", False):
                self._push_call("handleLicenseActivationRequired", lic_status)
        except Exception:
            pass

    # ── IPC Communication Helpers ─────────────────────────────────────────
    def _push_js(self, js_code):
        self.ipc.push_js(js_code)

    def evaluate_js(self, js_code):
        ipc = getattr(self, "ipc", None)
        if ipc:
            ipc.push_js(js_code)

    def _push_call(self, func_name, data):
        ipc = getattr(self, "ipc", None)
        if ipc:
            ipc.push_call(func_name, data)

    # ── Workspace & Settings Delegations ──────────────────────────────────
    def get_settings(self):
        return self.workspace.get_settings()

    def save_settings(self, data):
        return self.workspace.save_settings(data)

    def save_session_state(self, state):
        return self.workspace.save_session_state(state)

    def get_active_db_path(self, treasury_name=None) -> str:
        """
        Returns the fully-qualified path to the active POL SQLite database for this user's current treasury session.
        Guarantees complete workspace isolation in multi-auditor environments.
        """
        try:
            curr_tr = treasury_name or getattr(self, "_current_treasury", None) or (self._settings.get("current_treasury") if hasattr(self, "_settings") else None) or "Bhopal"
            target_dir = self.workspace._get_treasury_dir(treasury_name=curr_tr)
            os.makedirs(target_dir, exist_ok=True)
            return os.path.join(target_dir, "payments.db")
        except Exception:
            return os.path.join(self._base_dir, "POL Analyser", "payments.db")

    def get_active_payroll_db_path(self, treasury_name=None) -> str:
        """
        Returns the fully-qualified path to the active PayRoll SQLite database for this user's current treasury session.
        Guarantees complete workspace isolation in multi-auditor environments.
        """
        try:
            curr_tr = treasury_name or getattr(self, "_current_treasury", None) or (self._settings.get("current_treasury") if hasattr(self, "_settings") else None) or "Bhopal"
            target_dir = self.workspace._get_treasury_dir(treasury_name=curr_tr)
            os.makedirs(target_dir, exist_ok=True)
            return os.path.join(target_dir, "salary_data.db")
        except Exception:
            return os.path.join(self._base_dir, "PayRoll Analyser", "salary_data.db")


    def log_js_error(self, message):
        return self.workspace.log_js_error(message)

    def _get_user_credential_file(self):
        return self.workspace._get_user_credential_file()

    def save_credentials(self, username, password):
        return self.workspace.save_credentials(username, password)

    def load_credentials(self):
        return self.workspace.load_credentials()

    def save_voucher_credentials(self, username, password):
        return self.workspace.save_voucher_credentials(username, password)

    def load_voucher_credentials(self):
        return self.workspace.load_voucher_credentials()

    def save_username(self, name):
        return self.workspace.save_username(name)

    def set_storage_root(self, folder):
        return self.workspace.set_storage_root(folder)

    def get_license_info(self):
        return self.license.get_license_info()

    def activate_license(self, key_str):
        return self.license.activate_license(key_str)

    def get_machine_hwid(self):
        from services.security_service import get_machine_id
        return get_machine_id()

    def get_username(self):
        return self.workspace.get_username()

    def select_folder(self):
        return self.workspace.select_folder()

    def select_files(self):
        return self.workspace.select_files()

    def get_excel_files_in_folder(self, folder):
        return self.workspace.get_excel_files_in_folder(folder)

    def save_file_dialog(self, default_name="export.xlsx"):
        return self.workspace.save_file_dialog(default_name)

    def select_vlc_file(self):
        return self.workspace.select_vlc_file()

    def select_excel_file(self):
        return self.workspace.select_excel_file()

    def select_download_dir(self):
        return self.workspace.select_download_dir()

    def _get_treasury_dir(self, username=None, treasury_name=None):
        return self.workspace._get_treasury_dir(username, treasury_name)

    def check_treasury_session(self, treasury_name):
        return self.workspace.check_treasury_session(treasury_name)

    def _safe_copy_sqlite_db(self, src_path, dst_path):
        return self.workspace._safe_copy_sqlite_db(src_path, dst_path)

    def save_treasury_session_state(self, state=None):
        return self.workspace.save_treasury_session_state(state)

    def save_flag_result(self, flag_num, data):
        return self.workspace.save_flag_result(flag_num, data)

    def restore_treasury_session(self, treasury_name):
        return self.workspace.restore_treasury_session(treasury_name)

    def init_new_treasury_session(self, treasury_name):
        return self.workspace.init_new_treasury_session(treasury_name)

    def set_treasury_name(self, name):
        return self.workspace.set_treasury_name(name)

    def close_app(self):
        return self.workspace.close_app()

    def open_file(self, filepath, context=None):
        return self.workspace.open_file(filepath, context=context)

    def open_folder(self, filepath):
        return self.workspace.open_folder(filepath)

    def list_projects(self):
        return self.workspace.list_projects()

    def create_project(self, name, description=""):
        return self.workspace.create_project(name, description)

    def switch_project(self, slug):
        return self.workspace.switch_project(slug)

    def export_project(self, slug):
        return self.workspace.export_project(slug)

    def import_project_dialog(self):
        return self.workspace.import_project_dialog()

    def search_entity(self, query):
        return self.search.search_entity(query)

    def get_entity_dossier(self, entity_type, entity_key):
        return self.search.get_entity_dossier(entity_type, entity_key)

    def search_accounting_heads(self, query):
        return self.search.search_accounting_heads(query)

    def get_security_status(self):
        from services.security_service import check_remote_security
        return check_remote_security()

    def get_machine_hwid(self):
        from services.security_service import get_machine_id
        return get_machine_id()

    def track_telemetry_event(self, event_name, mode="", details=None):
        from services.telemetry_service import track_event
        track_event(event_name, operator=self.workspace.get_username(), mode=mode, details=details)
        return {"status": "queued"}

    def run_ghost_employee_check(self):
        return self.cross_audit.run_ghost_employee_check()

    def run_cross_audit(self, check_name="ghost_employees"):
        return self.cross_audit.run_ghost_employee_check()

    def get_available_reconciliation_datasets(self):
        return self.cross_audit.get_available_datasets()

    def select_custom_pol_dataset(self):
        path = self.workspace.select_sqlite_database_file()
        if path:
            return self.cross_audit.inspect_and_register_dataset(path, "pol")
        return None

    def select_custom_payroll_dataset(self):
        path = self.workspace.select_sqlite_database_file()
        if path:
            return self.cross_audit.inspect_and_register_dataset(path, "payroll")
        return None

    def start_cross_reconciliation(self, pol_db=None, payroll_db=None, vlc_db=None):
        return self.cross_audit.run_full_cross_reconciliation(pol_db, payroll_db, vlc_db)

    def get_cross_reconciliation_page(self, flag_code="ALL", offset=0, limit=2500, search=""):
        return self.cross_audit.get_reconciliation_page(flag_code, offset, limit, search)

    def export_cross_reconciliation_report(self, filepath=None, unmask_accounts=False, mask_sensitive=None):
        return self.cross_audit.export_reconciliation_report(filepath, unmask_accounts, mask_sensitive=mask_sensitive)

    # ── VLC Direct Database Extractor (Oracle 19c Cloud) ───────────────────
    def get_vlc_config(self):
        return self.vlc.get_vlc_config()

    def save_vlc_config(self, config):
        return self.vlc.save_vlc_config(config)

    def test_vlc_connection(self, custom_config=None):
        return self.vlc.test_oracle_connection(custom_config)

    def get_vlc_presets(self):
        return self.vlc.get_vlc_presets()

    def start_vlc_db_extraction(self, preset_id=None, custom_sql=None, params=None):
        return self.vlc.start_vlc_database_extraction(preset_id, custom_sql, params)

    def cancel_vlc_db_extraction(self):
        return self.vlc.cancel_vlc_extraction()




    # ── POL Service Delegations ───────────────────────────────────────────
    def start_merge(self, file_paths, vlc_file_path=None):
        return self.pol.start_merge(file_paths, vlc_file_path)

    def cancel_merge(self):
        return self.pol.cancel_merge()

    def _merge_worker(self, file_paths, vlc_file_path=None):
        return self.pol._merge_worker(file_paths, vlc_file_path)

    def reset_analyser(self):
        return self.pol.reset_analyser()

    def get_preview_data(self):
        return self.pol.get_preview_data()

    def get_preview_filter_options(self):
        return self.pol.get_preview_filter_options()

    def query_preview_data(self, filters=None, page=1, page_size=100, sort_by=None, sort_dir="asc"):
        return self.pol.query_preview_data(filters, page, page_size, sort_by, sort_dir)

    def export_preview_filtered(self, filters=None, export_format="excel", sort_by=None, sort_dir="asc", filename_prefix=None, mask_sensitive=None, *args, **kwargs):
        return self.pol.export_preview_filtered(filters, export_format, sort_by, sort_dir, filename_prefix, mask_sensitive=mask_sensitive)

    def get_database_info(self):
        return self.pol.get_database_info()

    def get_available_bill_types(self):
        return self.pol.get_available_bill_types()

    def get_treasury_list(self):
        return self.pol.get_treasury_list()

    def get_ddo_list(self, treasury_code):
        return self.pol.get_ddo_list(treasury_code)

    def load_excel_input_file(self):
        return self.pol.load_excel_input_file()

    def fetch_ddo_from_ifms(self, config):
        return self.pol.fetch_ddo_from_ifms(config)

    def start_pol_download(self, config):
        return self.pol.start_pol_download(config)

    def stop_pol_download(self):
        return self.pol.stop_pol_download()

    def pause_pol_download(self):
        return self.pol.pause_pol_download()

    def resume_pol_download(self):
        return self.pol.resume_pol_download()

    def retry_pol_download(self, config=None):
        return self.pol.retry_pol_download(config)

    def rerun_skipped_pol_download(self, config):
        return self.pol.rerun_skipped_pol_download(config)

    def open_pol_download_folder(self):
        return self.pol.open_pol_download_folder()

    def get_pol_session_status(self):
        return self.pol.get_pol_session_status()

    def logout_pol_session(self):
        return self.pol.logout_pol_session()

    # ── VLC Service Delegations ───────────────────────────────────────────
    def link_vlc_dataset(self, vlc_file_path):
        import merge_logic
        db_path = self.get_active_db_path()
        pol_df = merge_logic.get_cached_df(db_path, getattr(merge_logic, "TABLE_NAME", "ddo_payments"), apply_exclusions=False)
        return self.vlc.link_vlc_dataset(pol_df, vlc_file_path)

    def get_vlc_scheme_summary(self):
        return self.vlc.get_vlc_scheme_summary()

    # ── Audit Service Delegations ─────────────────────────────────────────
    def run_flag_analysis(self, flag_num, custom_params=None):
        return self.audit.run_flag_analysis(flag_num, custom_params)

    def _analysis_worker(self, flag_num, custom_params=None):
        return self.audit._analysis_worker(flag_num, custom_params)

    def _run_flag_function(self, flag_num, db, table, custom_params=None):
        return self.audit._run_flag_function(flag_num, db, table, custom_params)

    def get_dashboard_data(self):
        # Trigger background computation of analytics so it is instant when clicked
        threading.Thread(target=self.get_analytics_summary, daemon=True).start()
        return self.audit.get_dashboard_data()

    def get_analytics_summary(self):
        """Called by JavaScript openAnalyticsModal() to fetch pre-aggregated metrics."""
        try:
            import analytics_service
            import merge_logic
            return analytics_service.get_analytics_payload(self.get_active_db_path())
        except Exception as e:
            return {"error": str(e)}

    def get_analytics_drilldown(self, dimension_type, dimension_value):
        """Called by JavaScript to drill down into records for a chart bar/dimension."""
        try:
            import analytics_service
            import merge_logic
            return analytics_service.get_drilldown_data(dimension_type, dimension_value, self.get_active_db_path())
        except Exception as e:
            return {"error": str(e)}

    def _resolve_analytics_export_path(self, default_name, output_dir=None):
        """Resolve explicit output_dir path or prompt save_file_dialog (respecting cancel)."""
        if output_dir:
            return os.path.join(output_dir, default_name)
        chosen = self.save_file_dialog(default_name)
        if not chosen:
            return None
        if not str(chosen).lower().endswith((".xlsx", ".xls")):
            chosen = f"{chosen}.xlsx"
        return chosen

    def export_analytics_report(self, output_dir=None, mask_sensitive=None):
        """Called by JavaScript to export full multi-tab analytics workbook."""
        try:
            import analytics_service
            import datetime
            from services.privacy_masker import resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out_file = self._resolve_analytics_export_path(
                f"TI_Studio_Treasury_Analytics_Report_{ts}.xlsx", output_dir=output_dir
            )
            if not out_file:
                return {"cancelled": True}
            return analytics_service.export_analytics_excel(self.get_active_db_path(), out_file, mask_sensitive=mask_on)
        except Exception as e:
            return {"error": str(e)}

    def export_analytics_drilldown(self, dimension_type, dimension_value, output_dir=None, mask_sensitive=None):
        """Called by JavaScript to export a specific drilldown selection to Excel."""
        try:
            import analytics_service
            import datetime
            from services.privacy_masker import resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_val = "".join([c if c.isalnum() else "_" for c in str(dimension_value)])[:20]
            out_file = self._resolve_analytics_export_path(
                f"Drilldown_{dimension_type}_{safe_val}_{ts}.xlsx", output_dir=output_dir
            )
            if not out_file:
                return {"cancelled": True}
            return analytics_service.export_drilldown_excel(dimension_type, dimension_value, self.get_active_db_path(), out_file, mask_sensitive=mask_on)
        except Exception as e:
            return {"error": str(e)}

    def get_flag_settings(self, flag_num):
        return self.audit.get_flag_settings(flag_num)

    def _get_flag_field_definitions(self, flag_num):
        return self.audit._get_flag_field_definitions(flag_num)

    def save_flag_settings(self, flag_num, values):
        return self.audit.save_flag_settings(flag_num, values)

    def get_exclusion_keywords(self):
        return self.audit.get_exclusion_keywords()

    def save_exclusion_keywords(self, keywords, enabled=True):
        return self.audit.save_exclusion_keywords(keywords, enabled)

    def reset_exclusion_keywords(self):
        return self.audit.reset_exclusion_keywords()

    def append_party_exclusions(self, party_names, flag_num=None):
        return self.audit.append_party_exclusions(party_names, flag_num)

    def get_enabled_checks(self):
        return self.audit.get_enabled_checks()

    def save_enabled_checks(self, checks_map):
        return self.audit.save_enabled_checks(checks_map)

    def _get_flag_group_cols(self, flag_num):
        return self.audit._get_flag_group_cols(flag_num)

    def _align_detail_df_group_order(self, flagged_df, detail_df, flag_num=0):
        return self.audit._align_detail_df_group_order(flagged_df, detail_df, flag_num)

    def get_flag_detail_rows(self, flag_num, offset=0, limit=2500, checked_accounts=None, group_col=None):
        return self.audit.get_flag_detail_rows(flag_num, offset, limit, checked_accounts, group_col)

    def get_flag_more_rows(self, flag_num, view_type="flagged", offset=2500, limit=2500):
        return self.audit.get_flag_more_rows(flag_num, view_type, offset, limit)

    def get_flag_page(self, flag_num, view_type="flagged", offset=0, limit=500, search="", sort_by="", sort_desc=False):
        """Zero-copy cursor streaming pagination endpoint."""
        return self.audit.get_flag_page(flag_num, view_type, offset, limit, search, sort_by, sort_desc)

    def get_custom_rules(self):
        return self.audit.get_custom_rules()

    def save_custom_rule(self, rule_data):
        return self.audit.save_custom_rule(rule_data)

    def delete_custom_rule(self, rule_id):
        return self.audit.delete_custom_rule(rule_id)

    def test_custom_rule(self, rule_data):
        return self.audit.test_custom_rule(rule_data)

    # ── Epay Service Delegations ──────────────────────────────────────────
    def start_epay_download(self, flag_num, checked_rows, min_amount=0, max_workers=5):
        return self.epay.start_epay_download(flag_num, checked_rows, min_amount, max_workers)

    def _open_directory_in_os(self, path):
        return self.epay._open_directory_in_os(path)

    def open_epay_folder(self, row_data, fallback_sr=None):
        return self.epay.open_epay_folder(row_data, fallback_sr)

    def open_account_folder(self, account_val):
        return self.epay.open_account_folder(account_val)

    def stop_epay_download(self):
        return self.epay.stop_epay_download()

    def pause_epay_download(self):
        return self.epay.pause_epay_download()

    def resume_epay_download(self):
        return self.epay.resume_epay_download()

    def stop_epay_analysis(self):
        return self.epay.stop_epay_analysis()

    def stop_duplicate_detection(self):
        return self.epay.stop_duplicate_detection()

    def start_epay_analysis_thread(self, flag_num, checked_rows=None):
        return self.epay.start_epay_analysis_thread(flag_num, checked_rows)

    def _epay_analysis_worker(self, flag_num, df):
        return self.epay._epay_analysis_worker(flag_num, df)

    def start_duplicate_detection(self, flag_num):
        return self.epay.start_duplicate_detection(flag_num)

    def _duplicate_detection_worker(self, flag_num, df):
        return self.epay._duplicate_detection_worker(flag_num, df)

    def launch_voud_downloader(self, checked_rows):
        return self.epay.launch_voud_downloader(checked_rows)

    def load_saved_config(self):
        return self.epay.load_saved_config()

    def save_config(self, config):
        return self.epay.save_config(config)

    def start_automation(self, config):
        return self.epay.start_automation(config)

    def start_scraping(self, config):
        return self.epay.start_scraping(config)

    def stop_scraping(self):
        return self.epay.stop_scraping()

    def stop_automation(self):
        return self.epay.stop_automation()

    def load_vouchers_from_excel(self, file_path):
        return self.epay.load_vouchers_from_excel(file_path)

    def stop_voucher_download(self):
        return self.epay.stop_voucher_download()

    def get_voucher_session_status(self):
        return self.epay.get_voucher_session_status()

    def logout_voucher_session(self):
        return self.epay.logout_voucher_session()

    def open_voucher_download_folder(self, custom_path=None):
        return self.epay.open_voucher_download_folder(custom_path)

    def start_payroll_download(self, config):
        return self.payroll_dl.start_download(config)

    def stop_payroll_download(self):
        return self.payroll_dl.stop_download()

    def select_payroll_excel_file(self):
        try:
            path = self.workspace.select_excel_file()
            if not path:
                return {"cancelled": True}
            sheets = self.payroll_dl.get_excel_sheet_names(path)
            return {
                "cancelled": False,
                "filepath": path,
                "filename": os.path.basename(path),
                "sheets": sheets,
                "is_csv": path.lower().endswith(".csv")
            }
        except Exception as e:
            return {"error": str(e)}

    def parse_payroll_voucher_excel(self, filepath, sheet_name=None, filter_mh=None):
        return self.payroll_dl.parse_voucher_excel(filepath, sheet_name=sheet_name, filter_mh=filter_mh)

    def open_payroll_download_folder(self, custom_path=None):
        target = custom_path or self.payroll_dl.get_default_download_dir()
        if os.path.exists(target):
            self.open_file(target)
            return {"status": "opened", "path": target}
        return {"error": "Folder not found"}

    # ── Payroll Service Delegations ───────────────────────────────────────
    def start_payroll_merge(self, file_paths):
        return self.payroll.start_payroll_merge(file_paths)

    def cancel_payroll_merge(self):
        return self.payroll.cancel_payroll_merge()

    def reset_payroll_analyser(self):
        return self.payroll.reset_payroll_analyser()

    def run_payroll_flag_analysis(self, flag_num, custom_params=None):
        return self.payroll.run_payroll_flag_analysis(flag_num, custom_params)

    def get_payroll_flag_settings(self, flag_num):
        return self.payroll.get_payroll_flag_settings(flag_num)

    def save_payroll_flag_settings(self, flag_num, values):
        return self.payroll.save_payroll_flag_settings(flag_num, values)

    def get_payroll_dashboard_stats(self):
        return self.payroll.get_payroll_dashboard_stats()

    def update_payroll_case_status(self, case_id, status, remark="", reviewer="Auditor"):
        return self.payroll.update_payroll_case_status(case_id, status, remark, reviewer)

    def get_employee_payroll_timeline(self, employee_code):
        return self.payroll.get_employee_payroll_timeline(employee_code)

    def get_bank_account_payroll_timeline(self, bank_account):
        return self.payroll.get_bank_account_payroll_timeline(bank_account)

    def get_designation_manpower_timeline(self, designation, financial_year=None, ddo=None):
        return self.payroll.get_designation_manpower_timeline(designation, financial_year, ddo)

    def export_payroll_audit_report(self, unmask_accounts=False, mask_sensitive=None):
        return self.payroll.export_payroll_audit_report(unmask_accounts, mask_sensitive=mask_sensitive)

    def export_payroll_check_table(self, flag_num, view_type="summary", format_type="excel", mask_sensitive=None):
        return self.payroll.export_payroll_check_table(flag_num, view_type, format_type, mask_sensitive=mask_sensitive)

    def export_all_payroll_checks_zip(self, target_filepath=None, only_with_flags=True, export_format="excel", mask_sensitive=None):
        return self.payroll.export_all_payroll_checks_zip(target_filepath, only_with_flags, export_format, mask_sensitive=mask_sensitive)

    def get_payroll_sanctioned_posts(self):
        import payroll_rule_engine as pre
        return pre.get_sanctioned_strength_table()

    def save_payroll_sanctioned_posts(self, mapping):
        import payroll_rule_engine as pre
        return pre.save_sanctioned_strength_table(mapping)

    def save_payroll_session(self, session_name, treasury_name=""):
        return self.payroll.save_payroll_session(session_name, treasury_name)

    def restore_payroll_session(self, session_name):
        return self.payroll.restore_payroll_session(session_name)

    def list_payroll_sessions(self):
        return self.payroll.list_payroll_sessions()

    def get_payroll_preview_data(self):
        return self.payroll.get_payroll_preview_data()

    def get_payroll_flag_more_rows(self, flag_num, view_type="flagged", offset=2500, limit=5000):
        return self.payroll.get_payroll_flag_more_rows(flag_num, view_type, offset, limit)

    def get_payroll_flag_all_rows(self, flag_num, view_type="flagged"):
        return self.payroll.get_payroll_flag_all_rows(flag_num, view_type)

    # ── Export Service Delegations ────────────────────────────────────────
    def export_to_excel(self, flag_num, data_key="flagged", checked_accounts=None, large_format_choice=None, mask_sensitive=None):
        res = self.export.export_to_excel(flag_num, data_key, checked_accounts, large_format_choice, mask_sensitive=mask_sensitive)
        self.optimize_memory()
        return res

    def export_to_csv(self, flag_num, data_key="flagged", checked_accounts=None, mask_sensitive=None):
        return self.export.export_to_csv(flag_num, data_key, checked_accounts, mask_sensitive=mask_sensitive)

    def export_to_parquet(self, flag_num, data_key="flagged", checked_accounts=None, mask_sensitive=None):
        return self.export.export_to_parquet(flag_num, data_key, checked_accounts, mask_sensitive=mask_sensitive)

    def export_merged_payroll(self, format_type="excel", large_format_choice=None, mask_sensitive=None):
        return self.export.export_merged_payroll(format_type, large_format_choice, mask_sensitive=mask_sensitive)

    def export_epay_analysis_data(self, format_type, checked_rows, mask_sensitive=None):
        return self.export.export_epay_analysis_data(format_type, checked_rows, mask_sensitive=mask_sensitive)

    def export_custom_rows(self, columns, rows, default_name="Selected_Export", mask_sensitive=None):
        return self.export.export_custom_rows(columns, rows, default_name, mask_sensitive=mask_sensitive)

    def export_selected_voucher_folders(self, checked_rows, target_dir=None):
        return self.export.export_selected_voucher_folders(checked_rows, target_dir)

    def export_all_red_flags_zip(self, target_filepath=None, only_with_flags=True, flags_list=None, export_format="excel", detail_cap=25000, mask_sensitive=None):
        res = self.export.export_all_red_flags_zip(
            target_filepath=target_filepath,
            only_with_flags=only_with_flags,
            flags_list=flags_list,
            export_format=export_format,
            detail_cap=detail_cap,
            mask_sensitive=mask_sensitive,
        )
        if isinstance(res, dict):
            return {k: v for k, v in res.items() if not k.startswith("_")}
        return res

    def export_executive_summary(self, target_filepath=None):
        return self.export.export_executive_summary(target_filepath=target_filepath)

    def cancel_export(self):
        return self.export.cancel_export()

    def get_export_status(self):
        return self.export.get_export_status()

    def export_entity_details(self, entity_type, entity_key, party_name=None, target_filepath=None, mask_sensitive=None):
        return self.export.export_entity_details(entity_type, entity_key, party_name=party_name, target_filepath=target_filepath, mask_sensitive=mask_sensitive)

    # ── Online Auto-Update Service Delegations ─────────────────────────────
    def check_for_updates(self, manual=False):
        return self.update.check_for_updates(manual=manual)

    def download_and_install_update(self, update_url=None, expected_sha256=None, require_signature=None, signer_thumbprint=None, force=False):
        return self.update.download_and_install_update(update_url=update_url, expected_sha256=expected_sha256, require_signature=require_signature, signer_thumbprint=signer_thumbprint, force=force)

    def cancel_update_download(self):
        return self.update.cancel_download()

    def get_app_version(self):
        return self.update.get_current_version()

    # ── VLC Oracle 19c Cloud Database Delegations ─────────────────────────
    def link_vlc_dataset(self, pol_df, vlc_file_path):
        return self.vlc.link_vlc_dataset(pol_df, vlc_file_path)

    def get_vlc_scheme_summary(self):
        return self.vlc.get_vlc_scheme_summary()

    # ── Custom Rules & Script Engine Delegations ──────────────────────────
    def get_custom_rules(self):
        return self.audit.get_custom_rules()

    def save_custom_rule(self, rule_data):
        return self.audit.save_custom_rule(rule_data)

    def delete_custom_rule(self, rule_id):
        return self.audit.delete_custom_rule(rule_id)

    def test_custom_rule(self, rule_data):
        return self.audit.test_custom_rule(rule_data)

    # ── Memory Optimization & Resource Reclamation ──────────────────────
    def optimize_memory(self):
        try:
            import merge_logic
            merge_logic.clear_memory_caches()
        except Exception:
            pass
        try:
            import payroll_merge_logic
            payroll_merge_logic.clear_payroll_df_cache()
        except Exception:
            pass
        try:
            from services.audit_service import trim_process_memory
            trim_process_memory()
        except Exception:
            pass
        return {"status": "optimized"}

    def get_hardware_profile(self):
        """Returns detected machine specifications and adaptive scaling parameters."""
        return self.audit.get_hardware_profile()

    def get_system_resource_metrics(self):
        """Returns live CPU, RAM, and Disk metrics for status monitoring widget."""
        return self.audit.get_system_resource_metrics()

    def get_preset_recipes(self):
        return self.audit.get_preset_recipes()

    # ── Forensic Decision Support & Annexure Dossier ─────────────────────
    def get_record_ai_advisory(self, record_data):
        """Returns objective forensic risk indicators for auditor review."""
        try:
            amt = record_data.get("Amount_Paid") or record_data.get("Total_Disbursed") or record_data.get("Gross Amount") or record_data.get("amount") or 0.0
            ddo = record_data.get("DDO_Code") or record_data.get("ddo_code") or record_data.get("DDO") or record_data.get("Treasury") or ""
            party = record_data.get("Party_Name") or record_data.get("Beneficiary_Names") or record_data.get("Party Name") or record_data.get("party_name") or ""
            flag = record_data.get("flag_id") or "Flag_01"
            is_summary = bool(record_data.get("_is_summary", False))

            return feedback_engine.get_advisory(amt, ddo, party, flag, is_summary=is_summary)
        except Exception as e:
            return {
                "confidence": 60,
                "risk_band": "Standard Review",
                "signals": f"Baseline review required: {str(e)}"
            }

    def record_auditor_feedback(self, record_data, verdict, tag="", note=""):
        """Logs auditor judgment (Confirm Para or False Positive) and retrains online."""
        try:
            res = feedback_engine.record_decision(record_data, verdict, tag, note)
            return {"success": True, "res": res}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_para_annexure_dossier(self, mask_sensitive=None):
        """Opens file dialog and exports the confirmed audit annexure spreadsheet."""
        try:
            import os
            from datetime import datetime
            import webview

            # Safely grab the active PyWebView window from the global registry
            win = None
            if hasattr(webview, 'active_window') and webview.active_window():
                win = webview.active_window()
            elif getattr(webview, 'windows', None) and len(webview.windows) > 0:
                win = webview.windows[0]
            elif hasattr(self, 'window') and self.window:
                win = self.window

            default_name = f"Draft_Para_Annexure_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
            
            if win:
                file_path = win.create_file_dialog(
                    webview.SAVE_DIALOG,
                    directory=os.path.expanduser("~"),
                    save_filename=default_name
                )
            else:
                # Native Windows fallback in case the window handle is detached
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes('-topmost', True)
                file_path = filedialog.asksaveasfilename(
                    initialdir=os.path.expanduser("~"),
                    initialfile=default_name,
                    defaultextension=".xlsx",
                    filetypes=[("Excel Workbook (*.xlsx)", "*.xlsx")]
                )
                root.destroy()

            if not file_path:
                return {"success": False, "cancelled": True}

            target = file_path if isinstance(file_path, str) else file_path[0]
            if not target:
                return {"success": False, "cancelled": True}

            from services.privacy_masker import resolve_mask_flag
            res = feedback_engine.export_draft_paras_excel(target, mask_sensitive=resolve_mask_flag(mask_sensitive, self))
            self.optimize_memory()
            return res
        except Exception as e:
            return {"success": False, "error": str(e)}

    def clear_annexure_dossier(self):
        """Clears confirmed observations from the draft annexure."""
        try:
            return feedback_engine.clear_confirmed_paras()
        except Exception as e:
            return {"success": False, "error": str(e)}

    def open_telemetry_dashboard(self):
        """Opens the standalone Telemetry Dashboard in the default web browser."""
        import webbrowser
        dash_path = os.path.join(self._base_dir, "telemetry_dashboard.html")
        if os.path.exists(dash_path):
            abs_url = f"file:///{os.path.abspath(dash_path).replace(os.sep, '/')}"
            webbrowser.open(abs_url)
            return {"success": True, "url": abs_url}
        return {"success": False, "error": "telemetry_dashboard.html not found"}

    # ── Bug Reporting & User Feedback API Gateway ───────────────────────────
    def get_bug_report_diagnostics(self):
        """Retrieves system diagnostics for bug reporting."""
        return self.bug_report.get_diagnostics()

    def pick_bug_report_attachments(self):
        """Opens file picker to attach multiple screenshots or files."""
        return self.bug_report.pick_attachments()

    def submit_bug_report(self, payload):
        """Submits bug report and attachments to Google Apps Script Webhook."""
        return self.bug_report.submit_report(payload)

    def export_bug_report_bundle(self, payload):
        """Exports standalone diagnostic .zip bundle with report and files."""
        return self.bug_report.export_bundle_zip(payload)

    def get_bug_report_config(self):
        """Retrieves configured bug report webhook URL from settings or default."""
        from services.common import DEFAULT_BUG_REPORT_WEBHOOK_URL
        url = ""
        if isinstance(self._settings, dict):
            url = self._settings.get("bug_report_webhook_url", "")
        if not url:
            url = DEFAULT_BUG_REPORT_WEBHOOK_URL
        return {"webhook_url": url}

    def save_bug_report_config(self, webhook_url):
        """Saves bug report webhook URL into settings.json."""
        try:
            if isinstance(self._settings, dict):
                self._settings["bug_report_webhook_url"] = str(webhook_url or "").strip()
                import json
                from services.common import SETTINGS_FILE
                with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                    json.dump(self._settings, f, indent=4)
                return {"status": "success", "message": "Bug report webhook URL saved successfully."}
            return {"status": "error", "message": "Settings configuration error."}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── High-Risk Beneficiary Radar (Cross-Check Correlation) ─────────────────
    def get_high_risk_beneficiary_radar(self, min_checks=2, page=1, page_size=100, search="", risk_tier="all", sort_by="checks"):
        """Returns consolidated multi-check high-risk beneficiary radar analysis."""
        return self.audit.get_high_risk_beneficiary_radar(min_checks, page, page_size, search, risk_tier, sort_by)

    def export_high_risk_radar(self, min_checks=2, sort_by="checks", mask_sensitive=None):
        """Exports consolidated high-risk beneficiary radar report to Excel."""
        return self.audit.export_high_risk_radar(min_checks, sort_by, mask_sensitive=mask_sensitive)




