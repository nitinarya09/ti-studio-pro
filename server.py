# -*- coding: utf-8 -*-
"""
TI Studio Pro — Web Server Edition (Host Single-PC Server)
High-performance FastAPI application enabling multi-user browser access,
secure role-based authentication, user workspace isolation, and real-time WebSocket IPC.
"""
import os
import re
import sys
import json
import socket
import inspect
import asyncio
import time
import threading
from datetime import datetime
import traceback
import logging
from typing import Optional, List, Dict, Any

logger = logging.getLogger("ti_server")

# Ensure project paths are in sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
for sub in ["POL Analyser", "POL Downloader", "PayRoll Analyser", "services", "infrastructure", "core"]:
    sub_path = os.path.join(BASE_DIR, sub)
    if os.path.exists(sub_path) and sub_path not in sys.path:
        sys.path.insert(0, sub_path)

from fastapi import (
    FastAPI, Request, Response, WebSocket, WebSocketDisconnect,
    Depends, HTTPException, status, UploadFile, File, Query
)
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from infrastructure.auth_manager import AuthManager
from services.user_workspace_manager import UserWorkspaceManager

app = FastAPI(
    title="TI Studio Pro Web Server",
    description="Multi-User Central Treasury Audit Platform",
    version="3.5.2"
)

# ── Cross-Origin Resource Sharing & Private Network Access (PNA) ───────────────
# Uses explicit allowlist / local loopback regex unless TI_ALLOWED_CORS_ORIGINS is configured.
_raw_cors_origins = os.environ.get("TI_ALLOWED_CORS_ORIGINS", "").strip()
if _raw_cors_origins:
    _allowed_origins = [o.strip() for o in _raw_cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        allow_private_network=True,
        expose_headers=["Content-Disposition"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        allow_private_network=True,
        expose_headers=["Content-Disposition"],
    )

auth_mgr = AuthManager()
workspace_mgr = UserWorkspaceManager.get_instance()
WEB_DIR = os.path.join(BASE_DIR, "web")
ACTIVE_SESSION_TOKENS: Dict[str, int] = {}

_SAFE_ROOT_BRANDING_FILES = frozenset({
    "Icon.ico", "Icon.png", "cag logo.png", "cag logo_1.png",
    "chart.svg", "database.svg", "download.svg", "folder.svg",
    "moon.svg", "sun.svg", "user.svg",
})

# Sliding-window login rate limiter: key -> list of epoch timestamps
_LOGIN_ATTEMPTS: Dict[str, list] = {}
_LOGIN_LOCK = threading.Lock()
_LOGIN_WINDOW_SEC = 60.0
_LOGIN_MAX_FAILURES = 5

# Explicit Web RPC method allowlist & RBAC policy
_ADMIN_ONLY_RPC_METHODS = frozenset({
    "set_storage_root",
    "activate_license",
    "save_vlc_config",
    "save_bug_report_config",
    "download_and_install_update",
    "launch_voud_downloader",
})

_BLOCKED_DESKTOP_RPC_METHODS = frozenset({
    "set_window", "evaluate_js", "close_app", "open_folder", "open_file",
    "open_epay_folder", "open_account_folder", "open_voucher_download_folder",
    "open_payroll_download_folder", "open_telemetry_dashboard",
    "select_folder", "select_files", "save_file_dialog", "select_vlc_file",
    "select_excel_file", "select_download_dir", "select_payroll_excel_file",
    "import_project_dialog", "pick_bug_report_attachments",
    "select_custom_pol_dataset", "select_custom_payroll_dataset",
})

_ALLOWED_RPC_METHODS = frozenset({
    # Session, workspace & preferences
    "get_settings", "save_settings", "save_session_state", "get_active_db_path",
    "get_active_payroll_db_path", "log_js_error", "save_credentials",
    "load_credentials", "save_voucher_credentials", "load_voucher_credentials",
    "save_username", "set_storage_root", "get_license_info", "activate_license",
    "get_machine_hwid", "get_username", "get_excel_files_in_folder",
    "check_treasury_session", "save_treasury_session_state", "save_flag_result",
    "restore_treasury_session", "init_new_treasury_session", "set_treasury_name",
    "list_projects", "create_project", "switch_project", "export_project",
    "get_security_status", "track_telemetry_event",
    # Search, cross-audit & VLC
    "search_entity", "get_entity_dossier", "search_accounting_heads",
    "run_ghost_employee_check", "run_cross_audit",
    "get_available_reconciliation_datasets", "start_cross_reconciliation",
    "get_cross_reconciliation_page", "export_cross_reconciliation_report",
    "get_vlc_config", "save_vlc_config", "test_vlc_connection", "get_vlc_presets",
    "start_vlc_db_extraction", "cancel_vlc_db_extraction",
    "link_vlc_dataset", "get_vlc_scheme_summary",
    # POL Merge & Downloaders
    "start_merge", "cancel_merge", "reset_analyser", "get_preview_data",
    "get_preview_filter_options", "query_preview_data", "export_preview_filtered",
    "get_database_info", "get_available_bill_types", "get_treasury_list", "get_ddo_list",
    "load_excel_input_file", "fetch_ddo_from_ifms",
    "start_pol_download", "stop_pol_download", "pause_pol_download",
    "resume_pol_download", "retry_pol_download", "rerun_skipped_pol_download",
    "get_pol_session_status", "logout_pol_session",
    # Flag Audit & Rules
    "run_flag_analysis", "get_dashboard_data", "get_analytics_summary",
    "get_analytics_drilldown", "export_analytics_report", "export_analytics_drilldown",
    "get_flag_settings", "save_flag_settings", "get_exclusion_keywords",
    "save_exclusion_keywords", "reset_exclusion_keywords", "append_party_exclusions",
    "get_enabled_checks", "save_enabled_checks", "get_flag_detail_rows",
    "get_flag_more_rows", "get_flag_page", "get_custom_rules", "save_custom_rule",
    "delete_custom_rule", "test_custom_rule",
    "get_high_risk_beneficiary_radar", "export_high_risk_radar",
    # E-Payment & Voucher Downloader
    "start_epay_download", "stop_epay_download", "pause_epay_download",
    "resume_epay_download", "stop_epay_analysis", "stop_duplicate_detection",
    "start_epay_analysis_thread", "start_duplicate_detection",
    "launch_voud_downloader", "load_saved_config", "save_config",
    "start_automation", "start_scraping", "stop_scraping", "stop_automation",
    "load_vouchers_from_excel", "stop_voucher_download", "get_voucher_session_status",
    "logout_voucher_session",
    # PayRoll Analyser & Downloader
    "start_payroll_download", "stop_payroll_download", "parse_payroll_voucher_excel",
    "start_payroll_merge", "cancel_payroll_merge", "reset_payroll_analyser",
    "run_payroll_flag_analysis", "get_payroll_flag_settings", "save_payroll_flag_settings",
    "get_payroll_dashboard_stats", "update_payroll_case_status",
    "get_employee_payroll_timeline", "get_bank_account_payroll_timeline",
    "get_designation_manpower_timeline", "export_payroll_audit_report",
    "export_payroll_check_table", "export_all_payroll_checks_zip",
    "get_payroll_sanctioned_posts", "save_payroll_sanctioned_posts",
    "save_payroll_session", "restore_payroll_session", "list_payroll_sessions",
    "get_payroll_preview_data", "get_payroll_flag_more_rows", "get_payroll_flag_all_rows",
    # Exports, updates, feedback & diagnostics
    "export_to_excel", "export_to_csv", "export_to_parquet", "export_merged_payroll",
    "export_epay_analysis_data", "export_custom_rows", "export_selected_voucher_folders",
    "export_all_red_flags_zip", "export_executive_summary", "cancel_export",
    "get_export_status", "export_entity_details",
    "check_for_updates", "download_and_install_update", "cancel_update_download",
    "get_app_version", "optimize_memory", "get_hardware_profile",
    "get_system_resource_metrics", "get_preset_recipes",
    "get_record_ai_advisory", "record_auditor_feedback",
    "export_para_annexure_dossier", "clear_annexure_dossier",
    "get_bug_report_diagnostics", "submit_bug_report", "export_bug_report_bundle",
    "get_bug_report_config", "save_bug_report_config",
})


# ── Dependency: Authentication ───────────────────────────────────────────────
async def get_current_user_optional(request: Request) -> Optional[Dict[str, Any]]:
    """Retrieves authenticated user from session cookie, query param, or header, or None."""
    token = request.cookies.get("ti_session_token")
    if not token:
        token = request.query_params.get("token")
    if not token:
        auth_hdr = request.headers.get("Authorization")
        if auth_hdr and auth_hdr.startswith("Bearer "):
            token = auth_hdr.split(" ", 1)[1].strip()
    if not token:
        return None
    return auth_mgr.validate_session(token)


async def get_current_user(request: Request) -> Dict[str, Any]:
    """Requires authenticated user. Raises 401 if unauthenticated."""
    user = await get_current_user_optional(request)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required"
        )
    return user


async def get_admin_user(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Requires user to possess admin privileges."""
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required"
        )
    return user


# ── Static Files & Frontend Pages ────────────────────────────────────────────
@app.get("/login", response_class=HTMLResponse)
async def serve_login_page(request: Request):
    """Serves secure login page."""
    user = await get_current_user_optional(request)
    if user:
        return RedirectResponse(url="/")
    login_path = os.path.join(WEB_DIR, "login.html")
    if os.path.exists(login_path):
        return FileResponse(login_path, media_type="text/html")
    return HTMLResponse("<h1>Login page not found</h1>", status_code=404)


@app.get("/admin", response_class=HTMLResponse)
async def serve_admin_page(request: Request):
    """Serves administrator user management console."""
    user = await get_current_user_optional(request)
    if not user:
        return RedirectResponse(url="/login")
    if user.get("role") != "admin":
        return RedirectResponse(url="/")
    admin_path = os.path.join(WEB_DIR, "admin.html")
    if os.path.exists(admin_path):
        return FileResponse(admin_path, media_type="text/html")
    return HTMLResponse("<h1>Admin page not found</h1>", status_code=404)


@app.get("/", response_class=HTMLResponse)
async def serve_index_page(request: Request):
    """Serves the main TI Studio Pro suite (protected by authentication)."""
    user = await get_current_user_optional(request)
    if not user:
        return RedirectResponse(url="/login")
    index_path = os.path.join(WEB_DIR, "index.html")
    return FileResponse(index_path, media_type="text/html")


@app.get("/manifest.json")
async def serve_manifest():
    """Serves PWA Web App Manifest."""
    manifest_path = os.path.join(WEB_DIR, "manifest.json")
    if os.path.exists(manifest_path):
        return FileResponse(manifest_path, media_type="application/manifest+json")
    raise HTTPException(status_code=404, detail="Manifest not found")



@app.get("/static/{file_path:path}")
async def serve_static_assets(file_path: str):
    """Serves strictly confined frontend assets and explicit root branding icons."""
    rel = (file_path or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        raise HTTPException(status_code=403, detail="Access denied")

    # 1. Confined check inside web/
    web_real = os.path.realpath(WEB_DIR)
    target_real = os.path.realpath(os.path.join(WEB_DIR, rel))
    try:
        in_web = os.path.commonpath([web_real, target_real]) == web_real
    except ValueError:
        in_web = False
    if in_web and os.path.isfile(target_real):
        return FileResponse(target_real)

    # 2. Strict single-filename branding allowlist in BASE_DIR (never general BASE_DIR fallback)
    if "/" not in rel and rel in _SAFE_ROOT_BRANDING_FILES:
        brand_real = os.path.realpath(os.path.join(BASE_DIR, rel))
        if os.path.isfile(brand_real):
            return FileResponse(brand_real)

    raise HTTPException(status_code=404, detail="File not found")


# Also serve static paths directly if requested relative to root
for asset_dir in ["css", "js", "lib", "assets", "voud"]:
    asset_full = os.path.join(WEB_DIR, asset_dir)
    if os.path.exists(asset_full):
        app.mount(f"/{asset_dir}", StaticFiles(directory=asset_full), name=asset_dir)


# ── Authentication Endpoints ─────────────────────────────────────────────────
@app.post("/api/auth/login")
async def api_login(request: Request, response: Response):
    """Authenticates username and password with sliding-window rate limiting."""
    data = await request.json()
    username = str(data.get("username") or "").strip().lower()
    password = data.get("password")

    ip = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For") or (request.client.host if request.client else "127.0.0.1")
    if "," in ip:
        ip = ip.split(",")[0].strip()

    rate_key = f"{ip}:{username}"
    now_ts = time.time()
    with _LOGIN_LOCK:
        recent = [t for t in _LOGIN_ATTEMPTS.get(rate_key, []) if now_ts - t < _LOGIN_WINDOW_SEC]
        _LOGIN_ATTEMPTS[rate_key] = recent
        if len(recent) >= _LOGIN_MAX_FAILURES:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(int(_LOGIN_WINDOW_SEC))},
                content={"success": False, "error": "Too many failed login attempts. Please wait 60 seconds and try again."}
            )

    user = auth_mgr.authenticate(username, password)
    if not user:
        with _LOGIN_LOCK:
            _LOGIN_ATTEMPTS.setdefault(rate_key, []).append(now_ts)
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"success": False, "error": "Invalid username or password, or account is disabled."}
        )

    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS.pop(rate_key, None)

    # Enforce Single Session per User policy: invalidate all prior sessions for this username
    auth_mgr.terminate_all_sessions_for_user(username)
    workspace_mgr.disconnect_user(username)

    ua = (request.headers.get("User-Agent") or "")[:200]
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").lower()
    is_https = (request.url.scheme == "https") or (forwarded_proto == "https")

    token = auth_mgr.create_session(username, ip_address=ip, user_agent=ua)
    response.set_cookie(
        key="ti_session_token",
        value=token,
        max_age=86400 * 7,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return {"success": True, "user": user}


@app.post("/api/auth/logout")
async def api_logout(request: Request, response: Response):
    """Terminates active session and clears auth cookie."""
    token = request.cookies.get("ti_session_token")
    if token:
        auth_mgr.destroy_session(token)
    response.delete_cookie("ti_session_token")
    return {"success": True}


@app.get("/api/auth/me")
async def api_me(user: Dict[str, Any] = Depends(get_current_user)):
    """Returns current authenticated user details."""
    return {"success": True, "user": user}


@app.post("/api/auth/change_password")
async def api_change_password(request: Request, user: Dict[str, Any] = Depends(get_current_user)):
    """Allows authenticated user to change their own password."""
    data = await request.json()
    current_password = data.get("current_password", "")
    new_password = data.get("new_password", "")
    res = auth_mgr.change_password(user["username"], current_password, new_password)
    if "error" in res:
        return JSONResponse(status_code=400, content=res)
    return res


# ── Admin User Management Endpoints ──────────────────────────────────────────
@app.get("/api/admin/users")
async def admin_list_users(admin: Dict[str, Any] = Depends(get_admin_user)):
    """Lists all user accounts with live presence and storage telemetry (Admin only)."""
    users = auth_mgr.list_users()
    online_status = workspace_mgr.get_online_users_status()
    for u in users:
        uname = u["username"]
        status_info = online_status.get(uname, {"is_online": False, "connection_count": 0})
        u["is_online"] = status_info["is_online"]
        u["active_connections"] = status_info["connection_count"]
        storage_info = workspace_mgr.get_user_storage_summary(uname)
        u["storage_formatted"] = storage_info["total_formatted"]
        u["storage_bytes"] = storage_info["total_bytes"]
    return users


@app.post("/api/admin/users")
async def admin_create_user(request: Request, admin: Dict[str, Any] = Depends(get_admin_user)):
    """Creates a new auditor or admin account (Admin only)."""
    data = await request.json()
    username = data.get("username")
    password = data.get("password")
    display_name = data.get("display_name", "")
    role = data.get("role", "auditor")

    res = auth_mgr.create_user(username, password, display_name, role)
    if "error" in res:
        return JSONResponse(status_code=400, content=res)
    return res


@app.post("/api/admin/users/{username}/reset_password")
async def admin_reset_password(username: str, request: Request, admin: Dict[str, Any] = Depends(get_admin_user)):
    """Resets password for a user account (Admin only)."""
    data = await request.json()
    new_password = data.get("password")
    res = auth_mgr.update_password(username, new_password)
    if "error" in res:
        return JSONResponse(status_code=400, content=res)
    return res


@app.post("/api/admin/users/{username}/toggle_status")
async def admin_toggle_status(username: str, request: Request, admin: Dict[str, Any] = Depends(get_admin_user)):
    """Enables or disables a user account (Admin only)."""
    data = await request.json()
    is_active = data.get("is_active", True)
    res = auth_mgr.set_user_active(username, is_active)
    if "error" in res:
        return JSONResponse(status_code=400, content=res)
    return res


@app.delete("/api/admin/users/{username}")
async def admin_delete_user(
    username: str,
    purge_workspace: bool = Query(True),
    admin: Dict[str, Any] = Depends(get_admin_user)
):
    """Permanently deletes a user account and optionally wipes their workspace from disk (Admin only)."""
    res = auth_mgr.delete_user(username, admin["username"])
    if "error" in res:
        return JSONResponse(status_code=400, content=res)

    if purge_workspace:
        ws_res = workspace_mgr.delete_user_workspace(username)
        res["workspace_purged"] = ws_res.get("success", False)

    return res


@app.get("/api/admin/workspaces/{username}/storage")
async def admin_get_user_storage(username: str, admin: Dict[str, Any] = Depends(get_admin_user)):
    """Returns detailed storage breakdown for a specific user workspace (Admin only)."""
    summary = workspace_mgr.get_workspace_storage_stats(username)
    return summary


@app.post("/api/admin/workspaces/{username}/purge")
async def admin_purge_user_storage(
    username: str,
    request: Request,
    admin: Dict[str, Any] = Depends(get_admin_user)
):
    """
    Purges specific data categories or completely resets a user's workspace on disk (Admin only).
    target: 'databases', 'uploads', 'exports', 'all', or 'complete_wipe'.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    target = body.get("target", "databases")
    res = workspace_mgr.purge_workspace_files(username, target=target)
    return res


@app.get("/api/admin/active_sessions")
async def admin_list_active_sessions(admin: Dict[str, Any] = Depends(get_admin_user)):
    """Returns real-time active sessions with IP, user-agent, and online presence (Admin only)."""
    sessions = auth_mgr.list_active_sessions()
    now = time.time()
    for s in sessions:
        tok = s.get("token", "")
        tab_count = ACTIVE_SESSION_TOKENS.get(tok, 0)
        s["is_websocket_active"] = (tab_count > 0)
        s["active_tabs"] = tab_count
        last_act = s.get("last_active_at") or s.get("created_at") or now
        diff_sec = max(0, int(now - last_act))
        if diff_sec < 60:
            s["last_seen_str"] = "Just now"
        elif diff_sec < 3600:
            s["last_seen_str"] = f"{diff_sec // 60}m ago"
        else:
            s["last_seen_str"] = f"{diff_sec // 3600}h ago"

        # Friendly device/browser preview
        ua = s.get("user_agent", "")
        dev = "Browser"
        if "Edg/" in ua:
            dev = "Edge"
        elif "Chrome/" in ua:
            dev = "Chrome"
        elif "Firefox/" in ua:
            dev = "Firefox"
        elif "Safari/" in ua and "Chrome/" not in ua:
            dev = "Safari"
        if "Windows" in ua:
            dev += " (Windows)"
        elif "Mac" in ua:
            dev += " (Mac)"
        elif "Linux" in ua:
            dev += " (Linux)"
        elif "Android" in ua:
            dev += " (Android)"
        elif "iPhone" in ua or "iPad" in ua:
            dev += " (iOS)"
        s["device_preview"] = dev

        # Formatted created time
        try:
            s["created_at_fmt"] = datetime.fromtimestamp(s["created_at"]).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            s["created_at_fmt"] = "—"

    return sessions


@app.post("/api/admin/sessions/cleanup_stale")
async def admin_cleanup_stale_sessions(admin: Dict[str, Any] = Depends(get_admin_user)):
    """Cleans up duplicate/stale sessions keeping only the latest active session per user (Admin only)."""
    with auth_mgr._get_connection() as conn:
        conn.execute("""
            DELETE FROM sessions 
            WHERE token NOT IN (
                SELECT s.token FROM sessions s 
                INNER JOIN (
                    SELECT username, MAX(created_at) as max_c 
                    FROM sessions 
                    GROUP BY username
                ) latest ON s.username = latest.username AND s.created_at = latest.max_c
            )
        """)
        conn.commit()
    return {"success": True, "message": "Stale duplicate sessions cleaned up successfully."}


@app.post("/api/admin/sessions/terminate")
async def admin_terminate_session(request: Request, admin: Dict[str, Any] = Depends(get_admin_user)):
    """Forces immediate termination of an active user session or all sessions of a user (Admin only)."""
    data = await request.json()
    target_user = data.get("username")
    target_token = data.get("token")

    if target_user and target_user == admin["username"] and not target_token:
        return JSONResponse(status_code=400, content={"error": "Cannot terminate your own current administrator session."})

    if target_token:
        auth_mgr.terminate_session(target_token)
        if target_user:
            workspace_mgr.disconnect_user(target_user)
        return {"success": True, "message": "Session terminated successfully."}
    elif target_user:
        auth_mgr.terminate_all_sessions_for_user(target_user)
        workspace_mgr.disconnect_user(target_user)
        return {"success": True, "message": f"All active sessions for {target_user} terminated."}
    else:
        return JSONResponse(status_code=400, content={"error": "Username or token required."})


@app.get("/api/admin/system_metrics")
async def admin_system_metrics(admin: Dict[str, Any] = Depends(get_admin_user)):
    """Returns host hardware resource telemetry, active sessions, and governor status."""
    try:
        import hardware_config
        metrics = hardware_config.get_system_resource_metrics()
    except Exception as e:
        metrics = {"status": "error", "message": str(e)}

    # Enrich with active user session count and live online presence count
    try:
        metrics["active_sessions"] = auth_mgr.get_active_session_count()
        online_status = workspace_mgr.get_online_users_status()
        metrics["online_users"] = sum(1 for s in online_status.values() if s.get("is_online"))
    except Exception:
        metrics["active_sessions"] = 1
        metrics["online_users"] = 1

    # Enrich with Concurrency Governor status
    try:
        from core.gateway.concurrency_governor import ConcurrencyGovernor
        metrics["concurrency"] = ConcurrencyGovernor.get_instance().get_status()
    except Exception:
        metrics["concurrency"] = {"active_heavy_jobs": 0, "waiting_jobs": 0, "max_concurrency": 2}

    return metrics


@app.get("/api/system_resource_metrics")
async def api_system_resource_metrics(user: Dict[str, Any] = Depends(get_current_user)):
    """Authenticated host hardware resource telemetry endpoint."""
    try:
        import hardware_config
        return hardware_config.get_system_resource_metrics()
    except Exception as e:
        return {"status": "error", "message": str(e)}



# ── File Upload & Storage Endpoints ──────────────────────────────────────────
@app.post("/api/files/upload")
async def api_upload_files(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Uploads audit files and folders from client browser into user's private workspace."""
    try:
        # Expand Starlette upload limits from default 1MB to 2GB per file and up to 20,000 files/fields
        form = await request.form(
            max_files=20000,
            max_fields=50000,
            max_part_size=2 * 1024 * 1024 * 1024
        )
    except Exception as exc:
        logger.error(f"Error parsing upload form: {exc}")
        return JSONResponse(status_code=400, content={"error": f"Upload rejected by server: {str(exc)}"})

    files = form.getlist("files")
    paths = form.getlist("paths")
    username = user["username"]
    uploaded = []
    detected_folders = set()
    primary_folder_path = None

    for idx, f in enumerate(files):
        if not hasattr(f, "read"):
            continue
        rel_path = str(paths[idx]) if idx < len(paths) else f.filename
        file_obj = getattr(f, "file", None) or await f.read()
        saved = workspace_mgr.save_uploaded_file(username, f.filename, file_obj, rel_path=rel_path)
        uploaded.append(saved)
        if saved.get("root_folder_path") and os.path.isdir(saved["root_folder_path"]):
            detected_folders.add(saved["root_folder_path"])
            if not primary_folder_path:
                primary_folder_path = saved["root_folder_path"]

    return {
        "success": True,
        "files": uploaded,
        "folders": list(detected_folders),
        "folder_path": primary_folder_path
    }


@app.get("/api/files/list_server_files")
async def api_list_server_files(user: Dict[str, Any] = Depends(get_current_user)):
    """Returns available shared datasets stored on host server PC."""
    files = workspace_mgr.list_server_shared_files()
    return {"success": True, "files": files}


@app.get("/api/files/browse_server_dir")
async def api_browse_server_dir(
    path: Optional[str] = Query(None),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Provides single-level interactive directory browsing for whitelisted host folders."""
    res = workspace_mgr.browse_directory(target_path=path, username=user["username"])
    if not res.get("success", False) and "error" in res:
        status_code = 403 if "Access denied" in res["error"] else 400
        return JSONResponse(status_code=status_code, content=res)
    return res


@app.get("/api/files/list_user_files")
async def api_list_user_files(user: Dict[str, Any] = Depends(get_current_user)):
    """Returns files in the active user's workspace."""
    files = workspace_mgr.list_user_files(user["username"])
    return {"success": True, "files": files}


@app.get("/api/files/download")
async def api_download_file(
    path: str = Query(...),
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Streams generated export report or authorized workspace file directly to client browser."""
    if not workspace_mgr.is_allowed_download_path(user["username"], path):
        raise HTTPException(status_code=403, detail="Access denied: file outside authorized user workspace")

    real_path = os.path.realpath(path)
    if not os.path.exists(real_path) or not os.path.isfile(real_path):
        raise HTTPException(status_code=404, detail="Requested file not found on server")

    filename = re.sub(r'["\r\n\\]', "_", os.path.basename(real_path))
    return FileResponse(
        real_path,
        media_type="application/octet-stream",
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition"
        }
    )


# ── Workspace Storage Management & Dossier Sharing Endpoints ────────────────
@app.get("/api/workspace/storage_stats")
async def api_workspace_storage_stats(user: Dict[str, Any] = Depends(get_current_user)):
    """Returns storage usage breakdown for current user workspace and server drive."""
    return workspace_mgr.get_workspace_storage_stats(user["username"])


@app.get("/api/workspace/files")
async def api_workspace_deletable_files(user: Dict[str, Any] = Depends(get_current_user)):
    """Returns list of user-owned upload and export files eligible for deletion."""
    files = workspace_mgr.list_user_deletable_files(user["username"])
    return {"success": True, "files": files}


@app.delete("/api/workspace/files")
async def api_workspace_delete_file(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Safely deletes an uploaded or exported file owned by this user."""
    data = await request.json()
    target_path = data.get("path")
    if not target_path:
        return JSONResponse(status_code=400, content={"success": False, "error": "Missing 'path' parameter"})
    res = workspace_mgr.delete_workspace_file(user["username"], target_path)
    if not res.get("success", False):
        return JSONResponse(status_code=400, content=res)
    return res


@app.post("/api/workspace/clean_temp")
async def api_workspace_clean_temp(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Purges workspace files and temporary caches."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    target = body.get("target", "all")
    res = workspace_mgr.purge_workspace_files(user["username"], target=target)
    return res


@app.post("/api/workspace/purge")
async def api_workspace_purge(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Purges files belonging strictly to the active user workspace.
    target: 'all' (uploads+exports+temp), 'uploads', 'exports', or 'temp'.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    target = body.get("target", "all")
    res = workspace_mgr.purge_workspace_files(user["username"], target=target)
    return res


@app.post("/api/workspace/files/batch_delete")
async def api_workspace_batch_delete(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Deletes multiple selected workspace files owned by this user."""
    data = await request.json()
    paths = data.get("paths", [])
    if not paths:
        return JSONResponse(status_code=400, content={"success": False, "error": "No files selected"})
    res = workspace_mgr.delete_workspace_files_batch(user["username"], paths)
    return res



@app.post("/api/workspace/share_treasury")
async def api_share_treasury(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Shares the user's active treasury dossier with the audit team."""
    data = await request.json()
    treasury = data.get("treasury_name")
    note = data.get("note", "")
    if not treasury:
        return JSONResponse(status_code=400, content={"success": False, "error": "Treasury name is required"})
    res = workspace_mgr.share_treasury_dossier(user["username"], treasury, note)
    if not res.get("success", False):
        return JSONResponse(status_code=400, content=res)
    return res


@app.get("/api/workspace/shared_dossiers")
async def api_list_shared_dossiers(user: Dict[str, Any] = Depends(get_current_user)):
    """Lists team-shared treasury audit dossiers available for import."""
    dossiers = workspace_mgr.list_shared_dossiers()
    return {"success": True, "dossiers": dossiers}


@app.post("/api/workspace/import_shared_dossier")
async def api_import_shared_dossier(
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """Imports a shared treasury dossier into the active user's workspace."""
    data = await request.json()
    shared_id = data.get("shared_id")
    if not shared_id:
        return JSONResponse(status_code=400, content={"success": False, "error": "Missing 'shared_id' parameter"})
    res = workspace_mgr.import_shared_dossier(user["username"], shared_id)
    if not res.get("success", False):
        return JSONResponse(status_code=400, content=res)
    return res



# ── RPC Gateway: pywebview.api Compatibility ────────────────────────────────
@app.post("/api/rpc/{method_name}")
async def api_rpc_gateway(
    method_name: str,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Executes explicitly allowlisted backend API methods for the authenticated user session.
    Delegates to the user's dedicated TIStudioAPI instance with RBAC checks.
    """
    if method_name.startswith("_") or method_name in _BLOCKED_DESKTOP_RPC_METHODS or method_name not in _ALLOWED_RPC_METHODS:
        return JSONResponse(
            status_code=403,
            content={"success": False, "error": f"RPC method '{method_name}' is not permitted in Web Server mode."}
        )

    if method_name in _ADMIN_ONLY_RPC_METHODS and user.get("role") != "admin":
        return JSONResponse(
            status_code=403,
            content={"success": False, "error": "Administrator role required for this operation."}
        )

    loop = asyncio.get_running_loop()
    user_api = workspace_mgr.get_or_create_user_api(user["username"], event_loop=loop)

    if not hasattr(user_api, method_name):
        return JSONResponse(
            status_code=404,
            content={"success": False, "error": f"Method '{method_name}' not found on backend API."}
        )

    method = getattr(user_api, method_name)
    if not callable(method):
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": f"Attribute '{method_name}' is not callable."}
        )

    try:
        body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    except Exception:
        body = {}

    args = body.get("args", [])
    kwargs = body.get("kwargs", {})

    try:
        if inspect.iscoroutinefunction(method):
            result = await method(*args, **kwargs)
        else:
            result = await asyncio.to_thread(method, *args, **kwargs)

        return {"success": True, "data": result}
    except Exception:
        import uuid
        req_id = str(uuid.uuid4())[:8]
        err_msg = traceback.format_exc()
        print(f"[RPC Exception req={req_id} in {method_name} for {user['username']}]:\n{err_msg}")
        return JSONResponse(
            status_code=500,
            content={"success": False, "error": "Internal server error processing request.", "request_id": req_id}
        )


# ── Real-Time WebSocket Channel ──────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket connection streaming live progress bars, status messages,
    and server-initiated events directly to the user's browser.
    """
    token = websocket.cookies.get("ti_session_token")
    if not token:
        # Check query parameter ?token=
        token = websocket.query_params.get("token")

    user = auth_mgr.validate_session(token) if token else None
    if not user:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()

    if token:
        ACTIVE_SESSION_TOKENS[token] = ACTIVE_SESSION_TOKENS.get(token, 0) + 1

    loop = asyncio.get_running_loop()
    user_api = workspace_mgr.get_or_create_user_api(user["username"], event_loop=loop)
    user_api.ipc.register_connection(websocket)

    try:
        while True:
            # Keep-alive heartbeat & client message receiver
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
            except Exception:
                pass
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        if token and token in ACTIVE_SESSION_TOKENS:
            ACTIVE_SESSION_TOKENS[token] -= 1
            if ACTIVE_SESSION_TOKENS[token] <= 0:
                del ACTIVE_SESSION_TOKENS[token]
        user_api.ipc.unregister_connection(websocket)


# ── Server Discovery & Runner ────────────────────────────────────────────────
def get_network_ips():
    """Detects and categorizes local network IP addresses, prioritizing physical adapters."""
    ips = {"wifi": [], "ethernet": [], "other": []}
    try:
        import psutil
        for iface_name, addrs in psutil.net_if_addrs().items():
            name_lower = iface_name.lower()
            for a in addrs:
                if a.family == socket.AF_INET and not a.address.startswith("127.") and not a.address.startswith("169.254."):
                    if "wi-fi" in name_lower or "wireless" in name_lower or "wlan" in name_lower:
                        ips["wifi"].append((iface_name, a.address))
                    elif "ethernet" in name_lower or "lan" in name_lower:
                        ips["ethernet"].append((iface_name, a.address))
                    else:
                        ips["other"].append((iface_name, a.address))
    except Exception:
        pass

    if not ips["wifi"] and not ips["ethernet"] and not ips["other"]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.1)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            ips["other"].append(("Default", ip))
        except Exception:
            ips["other"].append(("Localhost", "127.0.0.1"))
    return ips


def start_server(host: str = "0.0.0.0", port: int = 8080):
    """Starts Uvicorn server with banner information."""
    import uvicorn

    net_ips = get_network_ips()

    print("\n" + "=" * 75)
    print("  TI Studio Pro — Central Web Server Edition")
    print("=" * 75)
    print(f"  * Host PC Local Access:   http://localhost:{port}")

    if net_ips["wifi"]:
        for name, ip in net_ips["wifi"]:
            print(f"  * Wi-Fi Network Access:   http://{ip}:{port}  <-- USE THIS ON OTHER PCs")
    if net_ips["ethernet"]:
        for name, ip in net_ips["ethernet"]:
            print(f"  * Ethernet LAN Access:   http://{ip}:{port}  <-- USE THIS ON OTHER PCs")
    if net_ips["other"]:
        for name, ip in net_ips["other"]:
            print(f"  * Alternate Interface:   http://{ip}:{port} ({name})")

    print(f"  * Default Admin Login:    admin / Admin@123")
    print(f"  * Admin User Console:     http://localhost:{port}/admin")
    print("=" * 75)
    print("  Server is actively listening on 0.0.0.0 (all network interfaces)...")
    print("  Note: If other PCs experience timeout, run 'open_firewall_port.bat'")
    print("  Press Ctrl+C to stop the server.\n")

    try:
        uvicorn.run(app, host=host, port=port, log_level="info", timeout_keep_alive=120)
    finally:
        try:
            from services.voucher_session_manager import cleanup_active_sessions_on_exit
            cleanup_active_sessions_on_exit()
        except Exception:
            pass


if __name__ == "__main__":
    port_num = 8080
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        port_num = int(sys.argv[1])
    start_server(port=port_num)
