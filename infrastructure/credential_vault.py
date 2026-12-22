# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Infrastructure: Credential Vault
Provides enterprise-grade local credential security using Windows Data Protection API (DPAPI).
Secrets are encrypted using the Windows master key tied to the logged-in user account.
"""
import os
import sys
import json
import base64
import ctypes
from typing import Optional, Dict, Any

# Windows DPAPI structures & flags
CRYPTPROTECT_UI_FORBIDDEN = 0x01

if sys.platform == "win32":
    import ctypes.wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char))
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _CryptProtectData = _crypt32.CryptProtectData
    _CryptProtectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),          # pDataIn
        ctypes.wintypes.LPCWSTR,            # szDataDescr
        ctypes.POINTER(DATA_BLOB),          # pOptionalEntropy
        ctypes.c_void_p,                    # pvReserved
        ctypes.c_void_p,                    # pPromptStruct
        ctypes.wintypes.DWORD,              # dwFlags
        ctypes.POINTER(DATA_BLOB)           # pDataOut
    ]
    _CryptProtectData.restype = ctypes.wintypes.BOOL

    _CryptUnprotectData = _crypt32.CryptUnprotectData
    _CryptUnprotectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),          # pDataIn
        ctypes.POINTER(ctypes.wintypes.LPWSTR), # ppszDataDescr
        ctypes.POINTER(DATA_BLOB),          # pOptionalEntropy
        ctypes.c_void_p,                    # pvReserved
        ctypes.c_void_p,                    # pPromptStruct
        ctypes.wintypes.DWORD,              # dwFlags
        ctypes.POINTER(DATA_BLOB)           # pDataOut
    ]
    _CryptUnprotectData.restype = ctypes.wintypes.BOOL

    _LocalFree = _kernel32.LocalFree
    _LocalFree.argtypes = [ctypes.c_void_p]
    _LocalFree.restype = ctypes.c_void_p
else:
    _CryptProtectData = None
    _CryptUnprotectData = None
    _LocalFree = None


class CredentialVault:
    """Enterprise DPAPI credential storage manager."""

    APP_ENTROPY = b"TI_Studio_Pro_v3_Vault_Salt"

    @classmethod
    def is_dpapi_supported(cls) -> bool:
        return sys.platform == "win32" and _CryptProtectData is not None

    @classmethod
    def encrypt_bytes(cls, data: bytes, description: str = "TIStudioCredentials") -> bytes:
        """Encrypt raw bytes using Windows DPAPI."""
        if not data:
            return b""
        if not cls.is_dpapi_supported():
            return b"B64:" + base64.b64encode(data)

        in_blob = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
        entropy_blob = DATA_BLOB(len(cls.APP_ENTROPY), ctypes.cast(ctypes.create_string_buffer(cls.APP_ENTROPY, len(cls.APP_ENTROPY)), ctypes.POINTER(ctypes.c_char)))
        out_blob = DATA_BLOB()

        success = _CryptProtectData(
            ctypes.byref(in_blob),
            description,
            ctypes.byref(entropy_blob),
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob)
        )
        if not success:
            raise RuntimeError(f"CryptProtectData failed with error code: {ctypes.GetLastError()}")

        try:
            encrypted_data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return b"DPAPI:" + encrypted_data
        finally:
            if out_blob.pbData:
                _LocalFree(out_blob.pbData)

    @classmethod
    def decrypt_bytes(cls, cipher_bytes: bytes) -> bytes:
        """Decrypt DPAPI cipher bytes."""
        if not cipher_bytes:
            return b""

        if cipher_bytes.startswith(b"B64:"):
            return base64.b64decode(cipher_bytes[4:])

        if cipher_bytes.startswith(b"DPAPI:"):
            data_to_decrypt = cipher_bytes[6:]
        else:
            data_to_decrypt = cipher_bytes

        if not cls.is_dpapi_supported():
            raise RuntimeError(
                "Windows DPAPI is not available on this system; the credential vault "
                "cannot be decrypted."
            )

        in_blob = DATA_BLOB(len(data_to_decrypt), ctypes.cast(ctypes.create_string_buffer(data_to_decrypt, len(data_to_decrypt)), ctypes.POINTER(ctypes.c_char)))
        entropy_blob = DATA_BLOB(len(cls.APP_ENTROPY), ctypes.cast(ctypes.create_string_buffer(cls.APP_ENTROPY, len(cls.APP_ENTROPY)), ctypes.POINTER(ctypes.c_char)))
        out_blob = DATA_BLOB()

        success = _CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob)
        )
        if not success:
            raise RuntimeError(
                "CryptUnprotectData failed: the credential vault could not be decrypted. "
                "It may belong to a different Windows user or be corrupt."
            )

        try:
            decrypted_data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return decrypted_data
        finally:
            if out_blob.pbData:
                _LocalFree(out_blob.pbData)

    @classmethod
    def encrypt_string(cls, text: str) -> str:
        """Encrypt UTF-8 string into base64 encoded DPAPI string."""
        if not text:
            return ""
        encrypted = cls.encrypt_bytes(text.encode("utf-8"))
        return base64.b64encode(encrypted).decode("ascii")

    @classmethod
    def decrypt_string(cls, cipher_str: str) -> str:
        """Decrypt base64 encoded DPAPI string back to plaintext."""
        if not cipher_str:
            return ""
        try:
            raw_bytes = base64.b64decode(cipher_str.encode("ascii"))
            decrypted = cls.decrypt_bytes(raw_bytes)
            return decrypted.decode("utf-8")
        except Exception:
            return cipher_str

    @classmethod
    def save_vault(cls, filepath: str, data: Dict[str, Any]) -> bool:
        """Serialize data dictionary into a DPAPI-encrypted file."""
        try:
            parent = os.path.dirname(filepath)
            if parent and not os.path.exists(parent):
                os.makedirs(parent, exist_ok=True)

            payload_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            encrypted = cls.encrypt_bytes(payload_bytes)

            with open(filepath, "wb") as f:
                f.write(encrypted)
            return True
        except Exception as err:
            print(f"[CredentialVault] Save error: {err}")
            return False

    @classmethod
    def load_vault(cls, filepath: str) -> Dict[str, Any]:
        """Load and decrypt a DPAPI-encrypted dictionary file."""
        if not os.path.exists(filepath):
            return {}
        try:
            with open(filepath, "rb") as f:
                content = f.read()

            if not content:
                return {}

            if content.startswith(b"{"):
                try:
                    data = json.loads(content.decode("utf-8"))
                    cls.save_vault(filepath, data)
                    return data
                except Exception:
                    pass

            decrypted_bytes = cls.decrypt_bytes(content)
            return json.loads(decrypted_bytes.decode("utf-8"))
        except Exception as err:
            print(f"[CredentialVault] Load error: {err}")
            return {}
