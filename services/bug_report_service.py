# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.4.4 — Bug Reporting & User Feedback Service
Handles gathering diagnostics, selecting/encoding attachments,
submitting bug reports to Google Apps Script Webhooks (Google Sheet & Drive),
and exporting offline diagnostic bundles (.zip).
"""
import os
import sys
import json
import base64
import mimetypes
import platform
import zipfile
from datetime import datetime
import requests

from services.common import (
    BASE_DIR, EXE_DIR, SETTINGS_FILE, DEFAULT_BUG_REPORT_WEBHOOK_URL, get_real_desktop, APP_VERSION
)

DEFAULT_APP_VERSION = APP_VERSION


class BugReportService:
    def __init__(self, api):
        self.api = api

    def get_diagnostics(self):
        """Collects non-sensitive system environment, app version, and treasury state."""
        try:
            cur_treasury = ""
            if hasattr(self.api, "get_current_treasury"):
                try:
                    cur_treasury = self.api.get_current_treasury() or ""
                except Exception:
                    pass
            if not cur_treasury and hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):
                cur_treasury = self.api._settings.get("current_treasury") or self.api._settings.get("treasury_code") or ""
            cur_treasury = str(cur_treasury or "")

            diag = {
                "app_name": "TI Studio Pro",
                "app_version": DEFAULT_APP_VERSION,
                "os": f"{platform.system()} {platform.release()} ({platform.version()})",
                "architecture": platform.machine(),
                "python_version": sys.version.split()[0],
                "active_treasury": cur_treasury,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }

            # Optional log excerpt if app log exists
            log_files = [
                os.path.join(EXE_DIR, "ti_studio_pro.log"),
                os.path.join(BASE_DIR, "ti_studio_pro.log"),
                os.path.join(EXE_DIR, "app.log"),
                os.path.join(BASE_DIR, "app.log"),
                os.path.join(EXE_DIR, "ti_studio.log"),
            ]
            recent_logs = []
            for lf in log_files:
                if os.path.exists(lf):
                    try:
                        with open(lf, "r", encoding="utf-8", errors="ignore") as f:
                            lines = f.readlines()
                            recent_logs = [line.strip() for line in lines[-40:] if line.strip()]
                        break
                    except Exception:
                        pass
            diag["recent_logs"] = recent_logs

            return diag
        except Exception as e:
            return {
                "app_version": DEFAULT_APP_VERSION,
                "os": platform.platform(),
                "error": str(e)
            }

    def pick_attachments(self):
        """
        Opens file selection dialog allowing users to pick multiple screenshots or files.
        Returns list of metadata dicts with base64 encoded content.
        """
        try:
            window = getattr(self.api, "_window", None)
            if not window:
                return {"status": "error", "message": "Window instance not found"}

            import webview
            file_types = (
                "Supported Files (*.png;*.jpg;*.jpeg;*.gif;*.pdf;*.xlsx;*.csv;*.txt;*.log;*.zip)",
                "Image Files (*.png;*.jpg;*.jpeg;*.gif)",
                "Document Files (*.pdf;*.xlsx;*.csv;*.txt;*.log)",
                "All Files (*.*)"
            )
            selected = window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=True,
                file_types=file_types
            )
            if not selected:
                return {"status": "cancelled", "files": []}

            files_data = []
            for filepath in selected:
                if not os.path.isfile(filepath):
                    continue
                file_info = self._encode_file(filepath)
                if file_info:
                    files_data.append(file_info)

            return {"status": "success", "files": files_data}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def _encode_file(self, filepath, max_size_mb=15):
        """Encodes file into base64 with MIME type and size checks."""
        try:
            fname = os.path.basename(filepath)
            size_bytes = os.path.getsize(filepath)
            if size_bytes > max_size_mb * 1024 * 1024:
                return {
                    "filename": fname,
                    "filepath": filepath,
                    "error": f"File exceeds maximum allowed size ({max_size_mb} MB)",
                    "size_str": f"{size_bytes / (1024*1024):.1f} MB",
                    "size_bytes": size_bytes
                }

            mime, _ = mimetypes.guess_type(filepath)
            if not mime:
                ext = os.path.splitext(fname)[1].lower()
                mime_map = {
                    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                    ".gif": "image/gif", ".pdf": "application/pdf",
                    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ".csv": "text/csv", ".txt": "text/plain", ".log": "text/plain",
                    ".zip": "application/zip"
                }
                mime = mime_map.get(ext, "application/octet-stream")

            with open(filepath, "rb") as f:
                b64_content = base64.b64encode(f.read()).decode("utf-8")

            # Human-readable size
            if size_bytes < 1024:
                size_str = f"{size_bytes} B"
            elif size_bytes < 1024 * 1024:
                size_str = f"{size_bytes / 1024:.1f} KB"
            else:
                size_str = f"{size_bytes / (1024*1024):.1f} MB"

            return {
                "filename": fname,
                "filepath": filepath,
                "mime_type": mime,
                "size_bytes": size_bytes,
                "size_str": size_str,
                "is_image": mime.startswith("image/"),
                "data_base64": b64_content
            }
        except Exception as e:
            return None

    def submit_report(self, report_data):
        """
        Sends the bug report payload with base64 attachments to the Google Apps Script Webhook.
        """
        try:
            if not report_data:
                return {"status": "error", "message": "No report data provided."}

            title = str(report_data.get("title") or "").strip()
            desc = str(report_data.get("description") or "").strip()
            if not title:
                return {"status": "error", "message": "Please enter a subject / title for the issue."}
            if not desc:
                return {"status": "error", "message": "Please enter a description for the issue."}

            # Retrieve webhook URL from payload, settings, or global default
            if "webhook_url" in report_data:
                webhook_url = report_data.get("webhook_url") or ""
            else:
                webhook_url = (
                    (self.api._settings.get("bug_report_webhook_url") if hasattr(self.api, "_settings") and isinstance(self.api._settings, dict) else "")
                    or DEFAULT_BUG_REPORT_WEBHOOK_URL
                )
            webhook_url = str(webhook_url or "").strip()

            if not webhook_url:
                return {
                    "status": "no_webhook",
                    "message": "No Google Webhook URL configured in Settings.",
                    "can_export_zip": True
                }

            # Prepare payload for Google Apps Script Webhook
            payload = {
                "title": title,
                "description": desc,
                "issue_type": report_data.get("issue_type") or "Bug",
                "module": report_data.get("module") or "General",
                "user_name": report_data.get("user_name") or "",
                "user_email": report_data.get("user_email") or "",
                "app_version": report_data.get("app_version") or DEFAULT_APP_VERSION,
                "diagnostics": report_data.get("diagnostics") or {},
                "attachments": report_data.get("attachments") or []
            }

            # Send HTTP POST to Google Apps Script Web App
            # Note: Google Apps Script returns 302 Found redirect to googleusercontent.com
            resp = requests.post(
                webhook_url,
                json=payload,
                timeout=45,
                headers={"Content-Type": "application/json"},
                allow_redirects=True
            )

            if resp.status_code in (200, 201):
                try:
                    res_json = resp.json()
                    return {
                        "status": "success",
                        "message": res_json.get("message") or "Bug report submitted successfully! Thank you for your feedback.",
                        "issue_id": res_json.get("issue_id") or ""
                    }
                except Exception:
                    return {
                        "status": "success",
                        "message": "Bug report submitted successfully to the server!"
                    }
            else:
                return {
                    "status": "error",
                    "message": f"Server responded with HTTP {resp.status_code}: {resp.text[:200]}",
                    "can_export_zip": True
                }

        except Exception as e:
            return {
                "status": "error",
                "message": f"Connection error: {str(e)}",
                "can_export_zip": True
            }

    def export_bundle_zip(self, report_data):
        """
        Creates a standalone diagnostic .zip package on the user's Desktop or chosen folder.
        Ideal for air-gapped or offline networks.
        """
        try:
            if not report_data:
                return {"status": "error", "message": "No report data provided."}

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            def_name = f"TI_Studio_Bug_Report_{ts}.zip"
            save_path = self.api.save_file_dialog(def_name)
            if not save_path:
                return {"status": "cancelled"}

            if not save_path.lower().endswith(".zip"):
                save_path += ".zip"

            with zipfile.ZipFile(save_path, "w", zipfile.ZIP_DEFLATED) as zf:
                # 1. Summary details file
                title = report_data.get("title") or "Bug Report"
                desc = report_data.get("description") or ""
                itype = report_data.get("issue_type") or "Bug"
                mod = report_data.get("module") or "General"
                uname = report_data.get("user_name") or "Anonymous"
                uemail = report_data.get("user_email") or "Not provided"
                diag = report_data.get("diagnostics") or {}

                summary_text = (
                    f"=====================================================\n"
                    f"           TI STUDIO PRO BUG REPORT BUNDLE           \n"
                    f"=====================================================\n\n"
                    f"Timestamp    : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Issue Type   : {itype}\n"
                    f"Module       : {mod}\n"
                    f"Title        : {title}\n"
                    f"Submitter    : {uname} ({uemail})\n\n"
                    f"-----------------------------------------------------\n"
                    f"DESCRIPTION:\n"
                    f"-----------------------------------------------------\n"
                    f"{desc}\n\n"
                    f"-----------------------------------------------------\n"
                    f"SYSTEM DIAGNOSTICS:\n"
                    f"-----------------------------------------------------\n"
                    f"App Version  : {diag.get('app_version', DEFAULT_APP_VERSION)}\n"
                    f"OS Platform  : {diag.get('os', platform.platform())}\n"
                    f"Architecture : {diag.get('architecture', platform.machine())}\n"
                    f"Python       : {diag.get('python_version', sys.version.split()[0])}\n"
                    f"Treasury     : {diag.get('active_treasury', 'None')}\n"
                )

                logs = diag.get("recent_logs", [])
                if logs:
                    summary_text += "\n-----------------------------------------------------\nRECENT LOG EXCERPT:\n-----------------------------------------------------\n"
                    summary_text += "\n".join(logs) + "\n"

                zf.writestr("Report_Details.txt", summary_text.encode("utf-8"))

                # 2. Add attachments
                attachments = report_data.get("attachments") or []
                for i, att in enumerate(attachments):
                    fname = att.get("filename") or f"attachment_{i+1}.bin"
                    b64 = att.get("data_base64")
                    if b64:
                        try:
                            raw_bytes = base64.b64decode(b64)
                            zf.writestr(f"Attachments/{fname}", raw_bytes)
                        except Exception as err:
                            zf.writestr(f"Attachments/{fname}.error.txt", str(err).encode("utf-8"))

            return {
                "status": "success",
                "message": f"Bug report diagnostic bundle saved successfully to:\n{save_path}",
                "filepath": save_path
            }
        except Exception as e:
            return {"status": "error", "message": f"Failed to create zip bundle: {str(e)}"}
