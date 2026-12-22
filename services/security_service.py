# services/security_service.py
# TI Studio Pro - Workstation Security & Remote Kill-Switch Engine

import os
import sys
import json
import time
import socket
import re
import urllib.request
import subprocess
from services.common import APP_VERSION
from services.update_service import _safe_urlopen

GIST_CONFIG_URL = "https://gist.githubusercontent.com/nitinarya09/1c4b00f71aaca63f51f1f6f180c8cb1c/raw"

_CACHED_HWID = None

def get_machine_id() -> str:
    """Returns a unique, stable Hardware ID (UUID) for this computer."""
    global _CACHED_HWID
    if _CACHED_HWID:
        return _CACHED_HWID

    # 1. Try WMIC csproduct
    if sys.platform == "win32":
        try:
            output = subprocess.check_output(
                'wmic csproduct get uuid',
                creationflags=0x08000000,
                stderr=subprocess.DEVNULL
            ).decode('utf-8', errors='ignore').strip()
            lines = [l.strip() for l in output.split('\n') if l.strip()]
            if len(lines) > 1 and len(lines[1]) > 10 and "00000000" not in lines[1]:
                _CACHED_HWID = lines[1].upper()
                return _CACHED_HWID
        except Exception:
            pass

    # 2. Try PowerShell CimInstance
    if sys.platform == "win32":
        try:
            cmd = ['powershell', '-NoProfile', '-Command', '(Get-CimInstance -Class Win32_ComputerSystemProduct).UUID']
            output = subprocess.check_output(
                cmd,
                creationflags=0x08000000,
                stderr=subprocess.DEVNULL
            ).decode('utf-8', errors='ignore').strip()
            if output and len(output) > 10 and "00000000" not in output:
                _CACHED_HWID = output.upper()
                return _CACHED_HWID
        except Exception:
            pass

    # 3. Try Windows Registry Cryptography MachineGuid
    if sys.platform == "win32":
        try:
            import winreg
            reg = winreg.ConnectRegistry(None, winreg.HKEY_LOCAL_MACHINE)
            k = winreg.OpenKey(reg, r"SOFTWARE\Microsoft\Cryptography")
            guid, _ = winreg.QueryValueEx(k, "MachineGuid")
            if guid and len(guid) > 10:
                _CACHED_HWID = str(guid).upper()
                return _CACHED_HWID
        except Exception:
            pass

    # 4. Fallback: Hostname and node hash
    import uuid
    node_id = f"{socket.gethostname()}-{uuid.getnode()}"
    import hashlib
    _CACHED_HWID = hashlib.sha256(node_id.encode('utf-8')).hexdigest()[:32].upper()
    return _CACHED_HWID

get_hardware_id = get_machine_id



def check_remote_security() -> dict:
    """
    Checks remote authorization against the Administrator GitHub Gist.
    Supports global kill-switch, blocked HWID list, and auto-update metadata.
    """
    hwid = get_machine_id()
    try:
        nocache_url = f"{GIST_CONFIG_URL}?nocache={int(time.time())}"
        req = urllib.request.Request(
            nocache_url,
            headers={
                'User-Agent': f'TI-Studio-Pro-Client/{APP_VERSION}',
                'Cache-Control': 'no-cache, no-store, must-revalidate',
                'Pragma': 'no-cache'
            }
        )
        with _safe_urlopen(req, timeout=5) as resp:
            content = resp.read().decode('utf-8', errors='ignore')

        # Clean potential comments or trailing commas
        cleaned = re.sub(r'(?m)^\s*//.*$', '', content)
        cleaned = re.sub(r',\s*([\]}])', r'\1', cleaned)
        config = json.loads(cleaned)

        # Global Kill Switch Check
        if config.get("global_enabled") is False:
            return {
                "allowed": False,
                "reason": "TI Studio Pro has been globally suspended by Administrator.",
                "hwid": hwid,
                "config": config
            }

        # HWID Blocking Check
        blocked_ids = [str(x).strip().upper() for x in config.get("blocked_hardware_ids", []) if x]
        if hwid in blocked_ids:
            return {
                "allowed": False,
                "reason": f"Security Violation: Machine HWID ({hwid}) is blocked by Administrator.",
                "hwid": hwid,
                "config": config
            }

        return {
            "allowed": True,
            "hwid": hwid,
            "config": config,
            "message": "Authorized"
        }

    except Exception as e:
        # Offline or unreachable Gist: Allow offline field operation safely
        return {
            "allowed": True,
            "hwid": hwid,
            "offline": True,
            "message": f"Offline mode: {str(e)}"
        }
