# -*- coding: utf-8 -*-
"""
services/license_generator.py
TI Studio Pro v3.4.2 — Enterprise License Key Generation Engine
Signs license payloads using Master ECDSA P-256 private key.
Protected with Master Passcode '1991'.
"""

import os
import sys
import json
import time
import base64
from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

# Master Encrypted Private Key (Protected with passcode '1991')
# Salt and Nonce are fixed to allow deterministic password-based unlock
_SALT = base64.b64decode("VElfU1RVRElPX1BST19MSUNfU0FMVF8yMDI2")
_NONCE = base64.b64decode("2ft+gv+s1+UWSFxe")
_ENCRYPTED_PRIV = base64.b64decode(
    "tup0K5wd0/t2TVSJwjCyjg4XW2OVNlAlFuFD0GFVqW8iBvt4IM+F97HmT0BleunYBumoHDCKqGQR4x0lPJ6CWpHizV8/ard5gnyI/KVgS4+ac9s0gvz4nQwFg0edxOG5CfIiD8YajYrMVUFo7IcDJTTK+KwEgGQunPGQk+EvwU2N03U76fNLxm/O5AZNd+j/krAJTeuk7VriYg=="
)

PLAN_DURATIONS_DAYS = {
    "1_week": 7,
    "1_month": 30,
    "3_months": 90,
    "6_months": 180,
    "1_year": 365,
    "permanent": 0
}


def _b64url_encode(b: bytes) -> str:
    return base64.b64encode(b).decode('utf-8').replace('+', '-').replace('/', '_').rstrip('=')


def unlock_master_private_key(passcode: str):
    """Decrypts and loads the Master ECDSA P-256 private key using passcode '1991'."""
    passcode_str = str(passcode or "").strip()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_SALT,
        iterations=100000
    )
    aes_key = kdf.derive(passcode_str.encode("utf-8"))
    aesgcm = AESGCM(aes_key)
    
    try:
        decrypted_pkcs8 = aesgcm.decrypt(_NONCE, _ENCRYPTED_PRIV, None)
        return serialization.load_der_private_key(decrypted_pkcs8, password=None)
    except Exception:
        raise PermissionError("Invalid Administrator Passcode. Access Denied.")


def generate_license_key(hwid: str, plan: str = "1_month", passcode: str = "1991", tier: str = "Enterprise") -> dict:
    """
    Generates a cryptographically signed license key for a target machine HWID.
    Plans: '1_week', '1_month', '3_months', '6_months', '1_year', 'permanent'
    """
    clean_hwid = str(hwid or "").strip().upper()
    if not clean_hwid or len(clean_hwid) < 8:
        raise ValueError("Invalid Hardware ID (HWID). Please provide a valid workstation UUID.")

    plan_key = plan.lower().strip()
    if plan_key not in PLAN_DURATIONS_DAYS:
        raise ValueError(f"Unknown plan '{plan}'. Choose from: {list(PLAN_DURATIONS_DAYS.keys())}")

    priv_key = unlock_master_private_key(passcode)

    now_ts = int(time.time())
    days = PLAN_DURATIONS_DAYS[plan_key]
    expires_at = 0 if days == 0 else now_ts + (days * 86400)

    payload = {
        "app": "TI Studio Pro",
        "hwid": clean_hwid,
        "plan": plan_key,
        "tier": tier,
        "issued_at": now_ts,
        "expires_at": expires_at
    }

    # Canonical JSON string (sorted keys, compact delimiters)
    payload_json = json.dumps(payload, separators=(',', ':'), sort_keys=True)
    payload_bytes = payload_json.encode('utf-8')

    # ECDSA P-256 signature
    der_sig = priv_key.sign(payload_bytes, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, 'big') + s.to_bytes(32, 'big')

    token = f"TISP-ACT-{_b64url_encode(payload_bytes)}.{_b64url_encode(raw_sig)}"

    exp_date_str = "Never (Lifetime)" if expires_at == 0 else datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC")

    return {
        "license_key": token,
        "hwid": clean_hwid,
        "plan": plan_key,
        "issued_date": datetime.fromtimestamp(now_ts, tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC"),
        "expires_date": exp_date_str,
        "is_permanent": (expires_at == 0),
        "days": days
    }
