# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 Services Package
Modular subsystem architecture decoupling monolithic api.py.
"""
from services.workspace_service import WorkspaceService
from services.audit_service import AuditService
from services.pol_service import POLService
from services.epay_service import EpayService
from services.payroll_service import PayrollService
from services.export_service import ExportService
from services.vlc_service import VLCService
from services.update_service import UpdateService
from services.search_service import SearchService
from services.cross_audit_service import CrossAuditService
from services.project_manager import ProjectManager
from services.bug_report_service import BugReportService
from services.common import (
    clean_nans, clean_df_for_json,
    BASE_DIR, EXE_DIR, SETTINGS_FILE, ANALYSER_DIR, DOWNLOADER_DIR, PAYROLL_DIR,
    get_real_desktop, get_all_desktop_dirs
)

__all__ = [
    "WorkspaceService",
    "AuditService",
    "POLService",
    "EpayService",
    "PayrollService",
    "ExportService",
    "VLCService",
    "UpdateService",
    "SearchService",
    "CrossAuditService",
    "ProjectManager",
    "BugReportService",
    "clean_nans",
    "clean_df_for_json",
    "BASE_DIR",
    "EXE_DIR",
    "SETTINGS_FILE",
    "ANALYSER_DIR",
    "DOWNLOADER_DIR",
    "PAYROLL_DIR",
    "get_real_desktop",
    "get_all_desktop_dirs"
]
