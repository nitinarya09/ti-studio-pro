# TI Studio Pro

<p align="center">
  <strong>Automated Treasury Inspection, POL/ePay/Payroll Analysis & Voucher Audit Suite</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v3.5.2-1d4ed8?style=flat-square" alt="Version" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/UI-pywebview%20%2B%20HTML%2FJS-0f766e?style=flat-square" alt="UI" />
  <img src="https://img.shields.io/badge/Platform-Windows-0078d4?style=flat-square&logo=windows&logoColor=white" alt="Platform" />
  <img src="https://img.shields.io/badge/Repo-Private-6b7280?style=flat-square" alt="Private" />
</p>

---

## Overview

**TI Studio Pro** is a desktop and LAN-accessible treasury inspection and audit automation platform. It combines automated data downloading, multi-flag anomaly detection, ePay/POL/Payroll analysis, voucher retrieval, and styled Excel reporting inside a unified **pywebview** + HTML/CSS/JS interface.

---

## Key Modules

| Module | Directory | Description |
| :--- | :--- | :--- |
| **POL Analyser** | `POL Analyser/` | Multi-flag treasury expenditure analysis, duplicate detection, custom rules, VLC checks, and ePay Flag 4 processing. |
| **POL Downloader** | `POL Downloader/` | Automated portal data downloading and session handling helpers. |
| **PayRoll Analyser** | `PayRoll Analyser/` | Payroll normalization, use-case checks (`UC1`–`UC10`), flag analysis, and export utilities. |
| **Single Acc Multiple Bene** | `Single Acc Multiple Bene/` | Detects multiple beneficiaries sharing a single bank account. |
| **Voucher Automation** | `web/voud/` | Standalone voucher download queue, session management, and isolation controls. |
| **Core Services & API** | `services/`, `api.py`, `server.py` | Backend orchestration for ePay, POL, exports, treasury helpers, and voucher sessions. |
| **Web License Portal** | `web_license_portal/` | License management and portal utilities. |

---

## Project Structure

```text
ti-studio-pro/
├── app.py                     # Main pywebview desktop entry point
├── api.py                     # Python-to-JS bridge API
├── server.py                  # Local / LAN web server (default port 8080)
├── core/                      # Shared core utilities
├── infrastructure/            # Credential vault & registry infrastructure
├── services/                  # Business logic (ePay, POL, export, voucher sessions)
├── POL Analyser/              # POL & ePay audit analysis engines
├── POL Downloader/            # Automated POL downloader scripts
├── PayRoll Analyser/          # Payroll audit checks (UC1-UC10)
├── web/                       # Frontend UI (HTML, CSS, JS, voucher automation UI)
├── tests/                     # Automated pytest test suite
├── docs/                      # Reference guides & documentation
└── build_*.bat                # PyInstaller / Inno Setup build scripts (manual only)
```

---

## Getting Started

### Prerequisites
- **Python 3.10+** (Windows 64-bit)
- Dependencies listed in `install_requirements.bat` / `install_requirements.py`

### Run Locally
```powershell
# Install dependencies (first time only)
.\install_requirements.bat

# Launch the desktop application
python app.py
```

### Run Tests
```powershell
pytest
```

### Network / LAN Access
- Default web server port: **`8080`** (use `open_firewall_port.bat` if serving across office LAN).
- Standard side-by-side office port layout:
  - `8000` — DAK Management System
  - `8080` — **TI Studio Pro**
  - `8090` — KRA Dashboard

---

## Security & Repo Notes

Secrets, local databases, user data, build artifacts, and executables are intentionally excluded via `.gitignore`:
- `.env`, `*.key`, `*.pem`, `*.pfx`
- `USER_DATA/`, `*.db`, `*.sqlite`
- `*.exe`, `*.zip`, `dist/`, `build/`, `back-up/`
