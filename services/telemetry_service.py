# services/telemetry_service.py
# TI Studio Pro v3.5 - Opt-In, Offline-Safe Background Telemetry Service

import os
import sys
import json
import socket
import platform
import re
import datetime
import threading
import queue
import logging
import urllib.request
from services.common import APP_NAME, APP_VERSION, SETTINGS_FILE

logger = logging.getLogger(__name__)

TELEMETRY_URL = os.environ.get(
    "TI_TELEMETRY_URL",
    "https://script.google.com/macros/s/AKfycbxnQ21or6ClugN5AU_UDF0jMr-sSqgbtO_Ct75_VkOLuFnxwX7-kQsuuuoRcNwgsXN0qw/exec",
)
TOOL_VERSION = f"{APP_NAME} v{APP_VERSION}"

_TELEMETRY_QUEUE = queue.Queue()
_WORKER_STARTED = False
_RUN_ID = None
_CACHED_PUBLIC_IP = None


def is_telemetry_enabled() -> bool:
    """
    Telemetry is strictly opt-in and offline-safe (disabled by default).
    Enabled only when TI_TELEMETRY_ENABLED=1 or settings.json sets telemetry_enabled=true.
    """
    env_flag = os.environ.get("TI_TELEMETRY_ENABLED", "").strip().lower()
    if env_flag in ("1", "true", "yes"):
        return True
    if env_flag in ("0", "false", "no"):
        return False
    try:
        if os.path.isfile(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return bool(data.get("telemetry_enabled", False))
    except Exception:
        pass
    return False

def get_run_id() -> str:
    global _RUN_ID
    if not _RUN_ID:
        import uuid
        _RUN_ID = str(uuid.uuid4())[:8]
    return _RUN_ID

def get_system_info() -> dict:
    try:
        return {
            "os": platform.platform(),
            "os_version": platform.version(),
            "architecture": platform.machine(),
            "python_version": platform.python_version()
        }
    except Exception:
        return {}


def get_ip_address() -> str:
    """Returns redacted/offline indicator; does not make plaintext HTTP IP lookups."""
    global _CACHED_PUBLIC_IP
    if _CACHED_PUBLIC_IP is not None:
        return _CACHED_PUBLIC_IP
    _CACHED_PUBLIC_IP = "OFFLINE_OR_REDACTED"
    return _CACHED_PUBLIC_IP


def _telemetry_worker():
    while True:
        try:
            payload = _TELEMETRY_QUEUE.get()
            if payload is None:
                break

            data_bytes = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                TELEMETRY_URL,
                data=data_bytes,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as exc:
            logger.debug("Telemetry delivery skipped (offline/blocked): %s", exc)
        finally:
            _TELEMETRY_QUEUE.task_done()


def _ensure_worker():
    global _WORKER_STARTED
    if not _WORKER_STARTED:
        t = threading.Thread(target=_telemetry_worker, daemon=True, name="TelemetryWorker")
        t.start()
        _WORKER_STARTED = True


def track_event(event_name: str, operator: str = "", mode: str = "", details: dict = None, **kwargs):
    """
    Enqueues a sanitized telemetry event ONLY when telemetry is explicitly opted in.
    """
    if not is_telemetry_enabled():
        return False
    try:
        _ensure_worker()
        sys_info = get_system_info()
        payload = {
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "event": event_name,
            "run_id": get_run_id(),
            "operator": "Auditor" if not operator else str(operator)[:32],
            "mode": mode or "AUDIT",
            "os": sys_info.get("os", "Windows"),
            "python_version": sys_info.get("python_version", ""),
            "tool_version": TOOL_VERSION,
            "success_count": kwargs.get("success_count", ""),
            "fail_count": kwargs.get("fail_count", ""),
            "skip_count": kwargs.get("skip_count", ""),
            "runtime_sec": kwargs.get("runtime_sec", ""),
            "details": details or {}
        }
        _TELEMETRY_QUEUE.put(payload)
        return True
    except Exception as exc:
        logger.debug("Telemetry enqueue failed: %s", exc)
        return False

def track_startup(operator_name: str = ""):
    track_event("STARTUP", operator=operator_name, mode="APP_LAUNCH")

def track_audit_check(flag_num: int, row_count: int, runtime_sec: float = 0.0,
                      treasury: str = "", period: str = "", flagged_amount: float = 0.0, check_name: str = ""):
    amt_cr = round(flagged_amount / 10000000.0, 4) if flagged_amount else 0.0
    amt_lakhs = round(flagged_amount / 100000.0, 2) if flagged_amount else 0.0
    track_event(
        "AUDIT_CHECK",
        mode=f"CHECK_{flag_num}",
        success_count=row_count,
        runtime_sec=round(runtime_sec, 2),
        details={
            "check_num": flag_num,
            "check_name": check_name or f"Check {flag_num}",
            "treasury": treasury or "Active Treasury",
            "period": period or "Audit Period",
            "cases": row_count,
            "amount_raw": round(flagged_amount, 2),
            "amount_lakhs": amt_lakhs,
            "amount_cr": amt_cr
        }
    )

def track_batch_run(treasury: str, period: str, row_count: int, expenditure_cr: float = 0.0, runtime_sec: float = 0.0):
    track_event(
        "BATCH_RUN",
        mode="MERGE_SCREEN",
        success_count=row_count,
        runtime_sec=round(runtime_sec, 2),
        details={
            "treasury": treasury or "Active Treasury",
            "period": period or "Audit Period",
            "screened_records": row_count,
            "expenditure_cr": round(expenditure_cr, 2)
        }
    )

def track_export(format_type: str, row_count: int, filename: str = ""):
    track_event(
        "EXPORT",
        mode=format_type.upper(),
        success_count=row_count,
        details={"filename": filename}
    )
