<p align="center">
  <img src="Icon.png" alt="TI Studio Pro Logo" width="96" height="96" />
</p>

<h1 align="center">TI Studio Pro</h1>

<p align="center">
  <strong>Enterprise Treasury Inspection, Multi-Flag Fraud Analytics &amp; Audit Automation Platform</strong><br />
  Automated POL, ePay, VLC &amp; Payroll Downloading • Vectorized DuckDB Audit Engines • Cross-Reconciliation • Voucher Automation
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Release-v3.5.2-1d4ed8?style=for-the-badge" alt="Version v3.5.2" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Engine-DuckDB%20%2B%20SQLite-fbbf24?style=for-the-badge&logo=duckdb&logoColor=black" alt="DuckDB" />
  <img src="https://img.shields.io/badge/UI-pywebview%20%2B%20HTML%2FJS-0f766e?style=for-the-badge" alt="pywebview" />
  <img src="https://img.shields.io/badge/Tests-64%20pytest%20suites-16a34a?style=for-the-badge&logo=pytest&logoColor=white" alt="pytest" />
  <img src="https://img.shields.io/badge/Access-Public-16a34a?style=for-the-badge" alt="Public" />
</p>

<p align="center">
  <b>190</b> Python Modules &nbsp;•&nbsp;
  <b>23</b> Frontend JS Modules &nbsp;•&nbsp;
  <b>64</b> Automated Test Suites &nbsp;•&nbsp;
  <b>25+</b> POL / VLC / ePay Checks &nbsp;•&nbsp;
  <b>17</b> Payroll Flags &amp; Use Cases
</p>

---

## Overview

**TI Studio Pro** is an end-to-end **Treasury Inspection & Forensic Audit Suite** built for high-volume government expenditure analysis. It unifies automated portal downloading (POL, ePay, Payroll, Vouchers), vectorized **DuckDB** and **SQLite** anomaly detection engines, cross-dataset reconciliation, **Indic (Hindi/English) name normalization**, privacy-aware reporting, and multi-treasury isolated workspaces inside a modern **pywebview** desktop shell that also serves office LAN and remote **Tailscale** clients.

---

## System Architecture

```mermaid
flowchart TB
    subgraph UI["Presentation Layer (web/)"]
        D["Desktop Shell (app.py / pywebview)"]
        W["LAN & Tailscale Web Clients (server.py :8080)"]
        V["Standalone Voucher Automation UI (web/voud/)"]
    end

    subgraph API["Bridge & Gateway Layer"]
        B["Python ↔ JS Bridge (api.py)"]
        GW["Core Gateway & Auth (core/, infrastructure/)"]
        SEC["Security, Credential Vault & Privacy Masker"]
    end

    subgraph SVC["Service Orchestration (services/)"]
        S1["POL & ePay Services"]
        S2["Payroll & Downloader Services"]
        S3["VLC & Cross-Audit Services"]
        S4["Omni-Search, Export & Telemetry"]
        S5["Workspace & Voucher Session Managers"]
    end

    subgraph ENG["Analytical & Audit Engines"]
        E1["POL Analyser (Flags 1–34, DuckDB SIMD)"]
        E2["VLC Analyser (Flags 18–20)"]
        E3["PayRoll Analyser (Flags 1–6, UC1–UC10)"]
        E4["Indic Name Normalizer & Duplicate Detector"]
    end

    subgraph DATA["Isolated Multi-Treasury Storage"]
        DB["Per-Treasury SQLite / DuckDB Workspaces"]
        EXP["Excel, CSV & Batch ZIP Exports"]
    end

    UI --> API --> SVC --> ENG --> DATA
```

---

## Core Capabilities

### 1. POL, ePay & VLC Audit Engines (`POL Analyser/`)
High-speed analytical checks powered by vectorized **DuckDB SIMD** and SQLite pipelines, complete with custom rule injection (`custom_rules_manager.py`), configurable thresholds (`threshold_config.py`), and exclusion keyword filtering (`exclusion_helper.py`):

| Check Group | Modules | Highlights |
| :--- | :--- | :--- |
| **Beneficiary & Account Clustering** | `flag_1.py` – `flag_7.py` | Single account / multiple beneficiary clustering, Pay Bill + FVC on same account, duplicate detection, and intelligent grouping. |
| **High-Value & Frequency Anomalies** | `flag_8.py` – `flag_17.py` | TA Bill anomalies (`flag_8`), Medical Bill anomalies (`flag_9`), high-value single & cumulative Pay Bills (`flag_12`), multi-voucher same beneficiary group (`flag_17` DuckDB engine). |
| **Seasonal & Fraud Pattern Detection** | `flag_21_march_rush.py`, `flag_23.py` | March Rush / year-end spending spike detection (`Flag 21`) and near-duplicate amount / numeric permutation fraud detection (`Check 23`). |
| **ePay & Specialized Expenditure** | `epay_analyser_flag_4.py`, `flag_32.py`, `flag_33.py`, `flag_34.py` | ePay Flag 4 analysis, FVC labour/wages payments (`Check 32`), MH 2245 disaster relief / Aapda payments (`Check 33`), and VLC vs. POL amount reconciliation & treasury deduction audit (`Check 34`). |
| **VLC Integration** | `vlc_flag_18.py` – `vlc_flag_20.py`, `vlc_logic.py` | Voucher-Level Classification enrichment and vectorized DuckDB SIMD checks. |

> **Future Data-Mapping Roadmap:** Checks **32** & **33** are architected for full VLC-to-POL enrichment once `Detail_Head` / scheme-head mappings are bridged from VLC datasets.

### 2. Payroll Audit Suite (`PayRoll Analyser/`)
- **6 Core Payroll Flags** (`payroll_flag_1.py` – `payroll_flag_6.py`)
- **11 Use-Case Checks** (`payroll_uc1.py` – `payroll_uc10.py`, including `UC3A` / `UC3B`)
- Normalization pipeline (`payroll_normalizer.py`), rule engine (`payroll_rule_engine.py`), case manager, and batch/merged Excel export (`payroll_exporter.py`).

### 3. Automated Downloaders & Voucher Isolation
- **POL Downloader (`POL Downloader/`)** — Automated portal retrieval with session healing and desktop helpers.
- **ePay & Payroll Downloaders (`services/`, `web/js/`)** — Dedicated background downloader services with live UI progress.
- **Standalone Voucher Automation (`web/voud/`)** — Isolated voucher download queue (`standalone_voucher_automation.py`), network trace inspection, and multi-session management (`voucher_session_manager.py`).

### 4. Enterprise Platform Features
- **Multi-Treasury Workspace Isolation** — Clean per-treasury DB, settings, and raw-file routing with zero cross-contamination.
- **Indic Name Normalizer** — Smart normalization for Hindi/English beneficiary names (`indic_name_normalizer.py`).
- **Privacy Masking** — Built-in sensitive-data masking for exports and previews (`privacy_masker.py`).
- **Omni-Search** — Cross-table, cross-module instant search with cancellable export (`search_service.py`, `omni_search.js`).
- **Cross-Audit Reconciliation** — Automated cross-service verification across POL, ePay, and VLC (`cross_audit_service.py`, `cross_reconciliation.js`).
- **Security & Licensing** — Credential vault (`credential_vault.py`), auth manager, web license portal (`web_license_portal/`), built-in bug reporter, telemetry, and auto-updater with **Reinstall / Repair** (same-version rebuild detection via SHA-256 and in-place repair without touching user data).
- **Resilient Database Merges** — Atomic SQLite swap with pre-swap cache release/GC, read-only cleanup, and automatic `WinError 5`/`32` retry/backoff (`merge_logic.py`).
- **LAN & Remote Access** — Served via `server.py` (port `8080`) with **Tailscale Dual-Funnel** scripts (`ENABLE_DUAL_FUNNEL.bat`, `STOP_DUAL_FUNNEL.bat`) and architecture guides under `docs/`.

---

## Repository Layout

```text
ti-studio-pro/
├── app.py                        # Main pywebview desktop entry point
├── api.py                        # Python ↔ JS bridge API
├── server.py                     # LAN / Tailscale HTTP server (default port 8080)
├── core/                         # Gateway & core runtime primitives
├── infrastructure/               # Auth, DB manager & encrypted credential vault
├── services/                     # 23 domain services (POL, ePay, VLC, Payroll, Export, Search, Masking)
├── POL Analyser/                 # Flags 1–34, VLC Flags 18–20, DuckDB engines, custom rules
├── POL Downloader/               # Automated POL portal downloader
├── PayRoll Analyser/             # Payroll Flags 1–6, UC1–UC10, normalizer & exporter
├── web/                          # HTML/CSS/JS frontend (23 JS modules) + voucher automation (web/voud/)
├── web_license_portal/           # License management portal
├── tests/                        # 64 pytest suites + benchmarks & verification scripts
├── docs/                         # Tailscale & IFMIS architecture guides
└── build_*.bat                   # PyInstaller / Inno Setup packaging scripts (manual only)
```

---

## Getting Started

### Prerequisites
- **Windows 10 / 11 (64-bit)**
- **Python 3.10+**

### Official Releases (Windows)
- **Single Unified Installer (`TI_Studio_Pro_Setup_v<VERSION>.exe`)** — handles both fresh installs and in-place updates while preserving `USER_DATA/`, databases, `settings*.json`, custom rules, and licenses. Built via `build_all_setups.bat` (also packages the standalone Portable ZIP).
- Existing installations can update or repair directly via **Settings → Software Updates** (**Check for Updates** / **Reinstall / Repair**), verified by SHA-256.

### Install & Launch (From Source)
```powershell
# 1. Install dependencies
.\install_requirements.bat

# 2. Launch TI Studio Pro desktop app
python app.py
```

### Run the Test Suite
```powershell
# Run all 64 automated test suites
pytest
```

### Network & Remote Access
- Default port: **`8080`** (run `open_firewall_port.bat` for office LAN access).
- Optional remote access via Tailscale Dual-Funnel — see [docs/TAILSCALE_DUAL_FUNNEL_GUIDE.md](docs/TAILSCALE_DUAL_FUNNEL_GUIDE.md) and [docs/TAILSCALE_IFMIS_ARCHITECTURE_GUIDE.md](docs/TAILSCALE_IFMIS_ARCHITECTURE_GUIDE.md).

---

## Standard Office Port Allocation

| Port | Application |
| :--- | :--- |
| `8000` | DAK Management System |
| `8080` | **TI Studio Pro** |
| `8090` | KRA Dashboard |

---

## Security & Repository Hygiene

This repository tracks source code, UI assets, tests, documentation, and official **GitHub Releases** only. The following are excluded via `.gitignore`:
- Secrets, keys & registries: `.env`, `*.key`, `*.pem`, `*.pfx`, `*.ppk`, `infrastructure/users_registry.json`
- Local user data & databases: `USER_DATA/`, `*.db`, `*.sqlite`
- Compiled binaries & backups: `*.exe`, `*.zip`, `dist/`, `build/`, `back-up/`, `logs/`
