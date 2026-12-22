# -*- coding: utf-8 -*-
"""
services/license_service.py
TI Studio Pro v3.4.2 — Enterprise Workstation Licensing & Cryptographic Verification Engine
Uses ECDSA (Curve NIST P-256 / secp256r1) with SHA-256 asymmetric cryptographic signatures.
Public key verification is embedded here; private signing keys are strictly maintained
in the Administrator Key Generator tools.
"""

import os
import sys
import json
import time
import base64
from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from services.common import EXE_DIR
from services.security_service import get_machine_id, check_remote_security

# Master Public Key (PEM) for Signature Verification
MASTER_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEVktiiT4nEvUtd7OErQNudoFFvSFV
BCa7JZItTxiUKVLlhyb01bs3b+YXIq9JsRe7yK1/htQcQ+w3erakAhwCIg==
-----END PUBLIC KEY-----"""

_CACHED_PUBLIC_KEY = None
_CACHED_LICENSE_STATUS = None


def _get_public_key():
    global _CACHED_PUBLIC_KEY
    if _CACHED_PUBLIC_KEY is None:
        _CACHED_PUBLIC_KEY = serialization.load_pem_public_key(MASTER_PUBLIC_KEY_PEM.encode("utf-8"))
    return _CACHED_PUBLIC_KEY


def _b64url_decode(s: str) -> bytes:
    """Safe Base64URL decode with padding adjustment."""
    s = s.strip().replace('-', '+').replace('_', '/')
    rem = len(s) % 4
    if rem > 0:
        s += '=' * (4 - rem)
    return base64.b64decode(s)


def _b64url_encode(b: bytes) -> str:
    """Safe Base64URL encode without trailing padding."""
    return base64.b64encode(b).decode('utf-8').replace('+', '-').replace('/', '_').rstrip('=')


class LicenseService:
    """Manages workstation licensing, persistent key storage, and asymmetric verification."""

    def __init__(self, api_bridge=None):
        self.api = api_bridge

    def get_license_file_paths(self) -> list:
        """Returns ordered persistent file locations for license storage to survive setup patches."""
        paths = []
        # 1. App working / exe directory
        paths.append(os.path.join(EXE_DIR, "license.key"))
        
        # 2. User AppData Roaming (persists through all reinstalls/updates)
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA")
            if appdata:
                ti_dir = os.path.join(appdata, "TI Studio Pro")
                paths.append(os.path.join(ti_dir, "license.key"))
        else:
            home = os.path.expanduser("~")
            paths.append(os.path.join(home, ".ti_studio_pro", "license.key"))
            
        # 3. User configured storage_root if accessible
        if self.api and hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):
            s_root = str(self.api._settings.get("storage_root", "") or "").strip()
            if s_root and os.path.isdir(s_root):
                paths.append(os.path.join(s_root, "license.key"))

        return paths

    def get_stored_license_key(self) -> str:
        """Reads the license key from any available persistent location."""
        for p in self.get_license_file_paths():
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                        if content and len(content) > 20:
                            return content
                except Exception:
                    pass
        return ""

    def save_license_key(self, raw_key: str) -> bool:
        """Saves the license key to all persistent locations."""
        clean_key = raw_key.strip()
        saved = False
        for p in self.get_license_file_paths():
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(clean_key)
                saved = True
            except Exception:
                pass
        return saved

    def remove_stored_license(self) -> None:
        """Deletes license key files from all storage locations."""
        for p in self.get_license_file_paths():
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

    def verify_key_data(self, raw_key_str: str, expected_hwid: str = None) -> dict:
        """
        Cryptographically verifies an ECDSA P-256 signed license key.
        Format: TISP-ACT-<b64url_payload>.<b64url_raw_signature>
        """
        if not raw_key_str or not isinstance(raw_key_str, str):
            return {"valid": False, "reason": "EMPTY_KEY", "message": "License key cannot be empty."}

        key_clean = raw_key_str.strip()
        if key_clean.upper().startswith("TISP-ACT-"):
            token = key_clean[9:]
        elif key_clean.upper().startswith("TISP-"):
            token = key_clean[5:]
        else:
            token = key_clean

        if "." not in token:
            return {"valid": False, "reason": "MALFORMED_FORMAT", "message": "Invalid license key structure."}

        payload_part, sig_part = token.split(".", 1)

        # 1. Decode Payload
        try:
            payload_bytes = _b64url_decode(payload_part)
            payload = json.loads(payload_bytes.decode('utf-8'))
        except Exception:
            return {"valid": False, "reason": "INVALID_PAYLOAD", "message": "License payload could not be decoded."}

        # 2. Decode Raw 64-byte IEEE P1363 Signature (r || s)
        try:
            sig_bytes = _b64url_decode(sig_part)
            if len(sig_bytes) != 64:
                return {"valid": False, "reason": "INVALID_SIGNATURE_LENGTH", "message": "Cryptographic signature length is invalid."}
            r = int.from_bytes(sig_bytes[:32], 'big')
            s = int.from_bytes(sig_bytes[32:], 'big')
            der_sig = encode_dss_signature(r, s)
        except Exception:
            return {"valid": False, "reason": "INVALID_SIGNATURE_ENCODING", "message": "Signature format is invalid."}

        # 3. Asymmetric ECDSA Verification
        try:
            pub_key = _get_public_key()
            pub_key.verify(der_sig, payload_bytes, ec.ECDSA(hashes.SHA256()))
        except Exception:
            return {"valid": False, "reason": "SIGNATURE_VERIFICATION_FAILED", "message": "Cryptographic verification failed. This license key is forged or corrupted."}

        # 4. HWID Hardware Binding Verification
        hwid_in_key = str(payload.get("hwid", "")).strip().upper()
        current_hwid = (expected_hwid or get_machine_id()).strip().upper()
        if hwid_in_key != current_hwid:
            return {
                "valid": False,
                "reason": "HWID_MISMATCH",
                "message": f"This license key is bound to a different machine (Target: {hwid_in_key}). Your HWID is: {current_hwid}",
                "hwid_in_key": hwid_in_key,
                "current_hwid": current_hwid,
                "payload": payload
            }

        # 5. Expiration Date Verification
        expires_at = int(payload.get("expires_at", 0))
        now_ts = int(time.time())
        is_permanent = (expires_at == 0)

        if not is_permanent:
            if now_ts > expires_at:
                exp_date_str = datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC")
                return {
                    "valid": False,
                    "reason": "EXPIRED",
                    "message": f"License expired on {exp_date_str}. Please renew your license key.",
                    "expires_at": expires_at,
                    "expires_date": exp_date_str,
                    "payload": payload
                }

        # Plan labels
        plan = payload.get("plan", "custom")
        plan_labels = {
            "1_week": "1 Week (Evaluation)",
            "1_month": "1 Month Standard",
            "3_months": "3 Months Quarter",
            "6_months": "6 Months Semi-Annual",
            "1_year": "1 Year Annual",
            "permanent": "Permanent Lifetime License"
        }
        plan_label = plan_labels.get(plan, plan.title())

        days_remaining = -1
        exp_date_str = "Never (Lifetime)"
        if not is_permanent:
            import math
            days_remaining = max(0, int(math.ceil((expires_at - now_ts) / 86400)))
            exp_date_str = datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime("%d-%b-%Y")

        return {
            "valid": True,
            "reason": "OK",
            "message": "Authorized",
            "hwid": current_hwid,
            "plan": plan,
            "plan_label": plan_label,
            "tier": payload.get("tier", "Enterprise"),
            "issued_at": payload.get("issued_at", 0),
            "expires_at": expires_at,
            "expires_date": exp_date_str,
            "days_remaining": days_remaining,
            "is_permanent": is_permanent,
            "payload": payload
        }

    def verify_installation(self) -> dict:
        """
        Full verification of local installation:
        1. Checks local license file.
        2. Validates cryptographic signature and HWID match.
        3. Cross-checks remote kill-switch and blocked HWID list.
        """
        global _CACHED_LICENSE_STATUS
        hwid = get_machine_id()
        raw_key = self.get_stored_license_key()

        if not raw_key:
            res = {
                "activated": False,
                "valid": False,
                "reason": "NOT_ACTIVATED",
                "hwid": hwid,
                "message": "No active license key found. Please activate TI Studio Pro to proceed."
            }
            _CACHED_LICENSE_STATUS = res
            return res

        result = self.verify_key_data(raw_key, expected_hwid=hwid)
        if not result["valid"]:
            result["activated"] = True
            _CACHED_LICENSE_STATUS = result
            return result

        # Check remote blacklist / killswitch from Gist
        sec = check_remote_security()
        if not sec.get("allowed", True):
            res = {
                "activated": True,
                "valid": False,
                "reason": "BLOCKED_BY_ADMIN",
                "hwid": hwid,
                "message": sec.get("reason", "This workstation has been suspended by Administrator.")
            }
            _CACHED_LICENSE_STATUS = res
            return res

        result["activated"] = True
        _CACHED_LICENSE_STATUS = result
        return result

    def activate_license(self, raw_key_string: str) -> dict:
        """Validates and persists a newly provided license key."""
        clean_key = str(raw_key_string or "").strip()
        if not clean_key:
            return {"success": False, "error": "Please enter a valid license key."}

        hwid = get_machine_id()
        val_res = self.verify_key_data(clean_key, expected_hwid=hwid)
        if not val_res["valid"]:
            return {"success": False, "error": val_res.get("message", "Invalid license key.")}

        # Save to persistent storage
        if not self.save_license_key(clean_key):
            return {"success": False, "error": "Failed to write license file to disk."}

        # Clear cache and re-verify
        global _CACHED_LICENSE_STATUS
        _CACHED_LICENSE_STATUS = None
        full_status = self.verify_installation()

        return {
            "success": True,
            "message": "TI Studio Pro activated successfully!",
            "license": full_status
        }

    def get_license_info(self) -> dict:
        """Returns the current cached or freshly verified license information."""
        global _CACHED_LICENSE_STATUS
        if _CACHED_LICENSE_STATUS is None:
            return self.verify_installation()
        return _CACHED_LICENSE_STATUS
