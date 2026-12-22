# -*- coding: utf-8 -*-
"""
TI Studio Pro — Master Workstation License Authority & Key Generator
Protected with Master Passcode '1991'.
Generates and inspects cryptographically signed ECDSA P-256 license keys.
"""

import sys
import os
import json
import time
import base64
import socket
import hashlib
import subprocess
from datetime import datetime, timezone
import tkinter as tk
from tkinter import ttk, messagebox

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

def get_machine_id() -> str:
    """Returns a unique, stable Hardware ID (UUID) for this computer."""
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
                return lines[1].upper()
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
                return output.upper()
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
                return str(guid).upper()
        except Exception:
            pass

    # 4. Fallback: Hostname and node hash
    import uuid
    node_id = f"{socket.gethostname()}-{uuid.getnode()}"
    return hashlib.sha256(node_id.encode('utf-8')).hexdigest()[:32].upper()


# Cryptographic Salt, Nonce & Encrypted Master Key
_SALT = base64.b64decode("VElfU1RVRElPX1BST19MSUNfU0FMVF8yMDI2")
_NONCE = base64.b64decode("2ft+gv+s1+UWSFxe")
_ENCRYPTED_PRIV = base64.b64decode(
    "tup0K5wd0/t2TVSJwjCyjg4XW2OVNlAlFuFD0GFVqW8iBvt4IM+F97HmT0BleunYBumoHDCKqGQR4x0lPJ6CWpHizV8/ard5gnyI/KVgS4+ac9s0gvz4nQwFg0edxOG5CfIiD8YajYrMVUFo7IcDJTTK+KwEgGQunPGQk+EvwU2N03U76fNLxm/O5AZNd+j/krAJTeuk7VriYg=="
)
_PUB_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEVktiiT4nEvUtd7OErQNudoFFvSFV
BCa7JZItTxiUKVLlhyb01bs3b+YXIq9JsRe7yK1/htQcQ+w3erakAhwCIg==
-----END PUBLIC KEY-----"""

PLAN_DAYS = {
    "1 Week (7 Days)": ("1_week", 7),
    "1 Month (30 Days)": ("1_month", 30),
    "3 Months (90 Days)": ("3_months", 90),
    "6 Months (180 Days)": ("6_months", 180),
    "1 Year (365 Days)": ("1_year", 365),
    "★ Permanent (Lifetime)": ("permanent", 0)
}


def _b64url_encode(b: bytes) -> str:
    return base64.b64encode(b).decode('utf-8').replace('+', '-').replace('/', '_').rstrip('=')


def _b64url_decode(s: str) -> bytes:
    s = s.strip().replace('-', '+').replace('_', '/')
    rem = len(s) % 4
    if rem > 0:
        s += '=' * (4 - rem)
    return base64.b64decode(s)


class LicenseManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("TI Studio Pro — License Manager")
        self.geometry("640x540")
        self.resizable(False, False)
        self.configure(bg="#0f111a")

        self._priv_key = None
        self._pub_key = serialization.load_pem_public_key(_PUB_KEY_PEM.encode("utf-8"))

        self._build_passcode_gate()

    def _build_passcode_gate(self):
        self.gate_frame = tk.Frame(self, bg="#0f111a")
        self.gate_frame.pack(expand=True, fill="both", padx=40, pady=40)

        icon_lbl = tk.Label(self.gate_frame, text="🛡️", font=("Segoe UI Emoji", 44), bg="#0f111a", fg="#3b82f6")
        icon_lbl.pack(pady=(20, 10))

        title_lbl = tk.Label(self.gate_frame, text="TI STUDIO PRO", font=("Segoe UI", 16, "bold"), bg="#0f111a", fg="#ffffff")
        title_lbl.pack()

        sub_lbl = tk.Label(self.gate_frame, text="Master License Authority & Key Generator", font=("Segoe UI", 9), bg="#0f111a", fg="#94a3b8")
        sub_lbl.pack(pady=(2, 25))

        prompt_lbl = tk.Label(self.gate_frame, text="Enter Master Passcode to Unlock:", font=("Segoe UI", 10), bg="#0f111a", fg="#cbd5e1")
        prompt_lbl.pack()

        self.pass_entry = tk.Entry(self.gate_frame, show="•", font=("Segoe UI", 16, "bold"), width=12, justify="center", bg="#1a1d2d", fg="#ffffff", insertbackground="#ffffff", relief="flat", highlightthickness=1, highlightbackground="#334155", highlightcolor="#3b82f6")
        self.pass_entry.pack(pady=12)
        self.pass_entry.focus()
        self.pass_entry.bind("<Return>", lambda e: self._attempt_unlock())

        unlock_btn = tk.Button(self.gate_frame, text="Unlock Authority", font=("Segoe UI", 10, "bold"), bg="#2563eb", fg="#ffffff", activebackground="#1d4ed8", activeforeground="#ffffff", relief="flat", padx=24, pady=8, cursor="hand2", command=self._attempt_unlock)
        unlock_btn.pack(pady=10)

        self.error_lbl = tk.Label(self.gate_frame, text="", font=("Segoe UI", 9), bg="#0f111a", fg="#ef4444")
        self.error_lbl.pack(pady=5)

    def _attempt_unlock(self):
        code = self.pass_entry.get().strip()
        if not code:
            self.error_lbl.config(text="Please enter the passcode.")
            return

        try:
            kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=_SALT, iterations=100000)
            aes_key = kdf.derive(code.encode("utf-8"))
            aesgcm = AESGCM(aes_key)
            decrypted_der = aesgcm.decrypt(_NONCE, _ENCRYPTED_PRIV, None)
            self._priv_key = serialization.load_der_private_key(decrypted_der, password=None)

            self.gate_frame.destroy()
            self._build_main_ui()
        except Exception:
            self.error_lbl.config(text="Invalid Passcode. Access Denied.")
            self.pass_entry.delete(0, tk.END)

    def _build_main_ui(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TNotebook", background="#0f111a", borderwidth=0)
        style.configure("TNotebook.Tab", background="#1a1d2d", foreground="#94a3b8", padding=[14, 6], font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", "#2563eb")], foreground=[("selected", "#ffffff")])

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=20, pady=20)

        # Tab 1: Key Generator
        gen_tab = tk.Frame(notebook, bg="#131722", padx=24, pady=20)
        notebook.add(gen_tab, text="⚡ Generate Key")
        self._build_gen_tab(gen_tab)

        # Tab 2: Key Verifier / Inspector
        verify_tab = tk.Frame(notebook, bg="#131722", padx=24, pady=20)
        notebook.add(verify_tab, text="🔍 Verify / Inspect Key")
        self._build_verify_tab(verify_tab)

    def _build_gen_tab(self, parent):
        # HWID Label & Entry
        hwid_frame = tk.Frame(parent, bg="#131722")
        hwid_frame.pack(fill="x", pady=(0, 14))

        tk.Label(hwid_frame, text="TARGET WORKSTATION HARDWARE ID (HWID):", font=("Segoe UI", 8, "bold"), bg="#131722", fg="#94a3b8").pack(anchor="w", pady=(0, 4))
        
        entry_row = tk.Frame(hwid_frame, bg="#131722")
        entry_row.pack(fill="x")

        self.hwid_entry = tk.Entry(entry_row, font=("Consolas", 10), bg="#0b0e17", fg="#38bdf8", insertbackground="#38bdf8", relief="flat", highlightthickness=1, highlightbackground="#334155", highlightcolor="#3b82f6")
        self.hwid_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

        fetch_btn = tk.Button(entry_row, text="💻 Get Local", font=("Segoe UI", 8, "bold"), bg="#1e293b", fg="#38bdf8", activebackground="#334155", activeforeground="#38bdf8", relief="flat", padx=10, cursor="hand2", command=self._fetch_local_hwid)
        fetch_btn.pack(side="right", padx=(0, 6))

        paste_btn = tk.Button(entry_row, text="📋 Paste", font=("Segoe UI", 8, "bold"), bg="#232936", fg="#ffffff", activebackground="#334155", activeforeground="#ffffff", relief="flat", padx=10, cursor="hand2", command=self._paste_hwid)
        paste_btn.pack(side="right")

        # Plan Duration Selection
        plan_frame = tk.Frame(parent, bg="#131722")
        plan_frame.pack(fill="x", pady=(0, 16))

        tk.Label(plan_frame, text="LICENSE VALIDITY PERIOD:", font=("Segoe UI", 8, "bold"), bg="#131722", fg="#94a3b8").pack(anchor="w", pady=(0, 6))

        self.plan_var = tk.StringVar(value="1 Month (30 Days)")
        options = list(PLAN_DAYS.keys())

        opt_grid = tk.Frame(plan_frame, bg="#131722")
        opt_grid.pack(fill="x")

        for idx, opt in enumerate(options):
            r = tk.Radiobutton(opt_grid, text=opt, value=opt, variable=self.plan_var, bg="#131722", fg="#ffffff" if "Permanent" not in opt else "#fbbf24", selectcolor="#0b0e17", activebackground="#131722", activeforeground="#38bdf8", font=("Segoe UI", 9, "bold" if "Permanent" in opt else "normal"))
            r.grid(row=idx // 3, column=idx % 3, sticky="w", padx=10, pady=4)

        # Generate Button
        gen_btn = tk.Button(parent, text="⚡ Generate & Sign Cryptographic License Key", font=("Segoe UI", 10, "bold"), bg="#2563eb", fg="#ffffff", activebackground="#1d4ed8", activeforeground="#ffffff", relief="flat", pady=9, cursor="hand2", command=self._generate_key)
        gen_btn.pack(fill="x", pady=(0, 14))

        # Result Box
        tk.Label(parent, text="GENERATED LICENSE KEY:", font=("Segoe UI", 8, "bold"), bg="#131722", fg="#10b981").pack(anchor="w", pady=(0, 4))
        
        res_row = tk.Frame(parent, bg="#131722")
        res_row.pack(fill="x", pady=(0, 6))

        self.key_entry = tk.Entry(res_row, font=("Consolas", 9), bg="#04060a", fg="#34d399", insertbackground="#34d399", relief="flat", highlightthickness=1, highlightbackground="#1e293b")
        self.key_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

        self.copy_btn = tk.Button(res_row, text="📋 Copy", font=("Segoe UI", 8, "bold"), bg="#232936", fg="#ffffff", activebackground="#334155", activeforeground="#ffffff", relief="flat", padx=14, cursor="hand2", command=self._copy_key)
        self.copy_btn.pack(side="right")

        # Status / Details Label
        self.meta_lbl = tk.Label(parent, text="Enter HWID and select validity period to generate a signed key.", font=("Segoe UI", 8), bg="#131722", fg="#64748b", justify="left")
        self.meta_lbl.pack(anchor="w")

    def _build_verify_tab(self, parent):
        tk.Label(parent, text="PASTE LICENSE KEY TO INSPECT & VERIFY:", font=("Segoe UI", 8, "bold"), bg="#131722", fg="#94a3b8").pack(anchor="w", pady=(0, 6))
        
        self.inspect_entry = tk.Entry(parent, font=("Consolas", 9), bg="#0b0e17", fg="#ffffff", insertbackground="#ffffff", relief="flat", highlightthickness=1, highlightbackground="#334155")
        self.inspect_entry.pack(fill="x", ipady=6, pady=(0, 10))

        verify_btn = tk.Button(parent, text="🔍 Inspect Signature & Validity", font=("Segoe UI", 9, "bold"), bg="#232936", fg="#ffffff", activebackground="#334155", relief="flat", pady=7, cursor="hand2", command=self._inspect_key)
        verify_btn.pack(fill="x", pady=(0, 12))

        self.inspect_result_text = tk.Text(parent, height=12, bg="#04060a", fg="#e2e8f0", font=("Consolas", 9), relief="flat", highlightthickness=1, highlightbackground="#1e293b", padx=10, pady=10)
        self.inspect_result_text.pack(fill="both", expand=True)

    def _fetch_local_hwid(self):
        try:
            hwid = get_machine_id()
            if hwid:
                self.hwid_entry.delete(0, tk.END)
                self.hwid_entry.insert(0, hwid)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to retrieve local HWID:\n{e}")

    def _paste_hwid(self):
        try:
            txt = self.clipboard_get().strip()
            if txt:
                self.hwid_entry.delete(0, tk.END)
                self.hwid_entry.insert(0, txt)
        except Exception:
            pass

    def _copy_key(self):
        txt = self.key_entry.get().strip()
        if txt:
            self.clipboard_clear()
            self.clipboard_append(txt)
            self.copy_btn.config(text="✓ Copied!", bg="#059669")
            self.after(2000, lambda: self.copy_btn.config(text="📋 Copy", bg="#232936"))

    def _generate_key(self):
        hwid = self.hwid_entry.get().strip().upper()
        if not hwid or len(hwid) < 8:
            messagebox.showerror("Invalid HWID", "Please provide a valid Workstation Hardware ID (UUID).")
            return

        plan_label = self.plan_var.get()
        plan_code, days = PLAN_DAYS[plan_label]

        now_ts = int(time.time())
        expires_at = 0 if days == 0 else now_ts + (days * 86400)

        payload = {
            "app": "TI Studio Pro",
            "hwid": hwid,
            "plan": plan_code,
            "tier": "Enterprise",
            "issued_at": now_ts,
            "expires_at": expires_at
        }

        payload_json = json.dumps(payload, separators=(',', ':'), sort_keys=True)
        payload_bytes = payload_json.encode('utf-8')

        der_sig = self._priv_key.sign(payload_bytes, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der_sig)
        raw_sig = r.to_bytes(32, 'big') + s.to_bytes(32, 'big')

        token = f"TISP-ACT-{_b64url_encode(payload_bytes)}.{_b64url_encode(raw_sig)}"

        self.key_entry.delete(0, tk.END)
        self.key_entry.insert(0, token)

        exp_str = "Never (Lifetime)" if expires_at == 0 else datetime.fromtimestamp(expires_at, tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC")
        self.meta_lbl.config(
            text=f"✓ Signed Successfully!  |  HWID: {hwid}  |  Plan: {plan_code.upper()}  |  Expires: {exp_str}",
            fg="#34d399"
        )

    def _inspect_key(self):
        raw = self.inspect_entry.get().strip()
        self.inspect_result_text.delete("1.0", tk.END)
        if not raw:
            self.inspect_result_text.insert(tk.END, "Please paste a key into the input above.")
            return

        token = raw
        if token.upper().startswith("TISP-ACT-"):
            token = token[9:]
        elif token.upper().startswith("TISP-"):
            token = token[5:]

        if "." not in token:
            self.inspect_result_text.insert(tk.END, "❌ Invalid key format: Missing '.' payload/signature separator.")
            return

        p_part, s_part = token.split(".", 1)

        try:
            payload_bytes = _b64url_decode(p_part)
            sig_bytes = _b64url_decode(s_part)
            payload = json.loads(payload_bytes.decode('utf-8'))

            r = int.from_bytes(sig_bytes[:32], 'big')
            s = int.from_bytes(sig_bytes[32:], 'big')
            der_sig = encode_dss_signature(r, s)

            # Verify
            self._pub_key.verify(der_sig, payload_bytes, ec.ECDSA(hashes.SHA256()))
            sig_valid = True
        except Exception as e:
            sig_valid = False
            self.inspect_result_text.insert(tk.END, f"❌ CRYPTOGRAPHIC VERIFICATION FAILED: {str(e)}\n\nThis key is forged or corrupted.")
            return

        now_ts = int(time.time())
        exp_ts = payload.get("expires_at", 0)
        is_expired = (exp_ts != 0 and now_ts > exp_ts)

        exp_str = "Never (Permanent Lifetime)" if exp_ts == 0 else datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC")
        issued_str = datetime.fromtimestamp(payload.get("issued_at", 0), tz=timezone.utc).strftime("%d-%b-%Y %H:%M UTC")

        res_str = (
            f"=== CRYPTOGRAPHIC SIGNATURE: VALID & AUTHENTIC ===\n\n"
            f"Target HWID : {payload.get('hwid')}\n"
            f"Plan        : {payload.get('plan', '').upper()} ({payload.get('tier', 'Enterprise')})\n"
            f"Issued At   : {issued_str}\n"
            f"Expires At  : {exp_str}\n"
            f"Status      : {'⚠️ EXPIRED' if is_expired else '✓ ACTIVE & AUTHORIZED'}\n\n"
            f"Raw Payload :\n{json.dumps(payload, indent=2)}"
        )
        self.inspect_result_text.insert(tk.END, res_str)


if __name__ == "__main__":
    app = LicenseManagerApp()
    app.mainloop()
