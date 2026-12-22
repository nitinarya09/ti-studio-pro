# Tailscale Dual Funnel Hosting Guide & Tutorial
## Exposing Multiple Web Applications (Fund Dashboard & TI Studio Pro) Simultaneously

This guide provides step-by-step instructions for hosting **both** the **DAG Work Management System (Fund Sections Dashboard)** and **TI Studio Pro Web Server Edition** concurrently on the same host PC (e.g. `ita-pc`) using **Tailscale Funnel**.

---

## 1. Architectural Overview & The Problem

Tailscale Funnel exposes local web servers to the public internet using an official, trusted SSL/TLS HTTPS domain (e.g., `https://<device-name>.tailfee24a.ts.net/`).

### The Default Port Conflict
- Tailscale assigns **one primary domain name** per machine (e.g., `ita-pc.tailfee24a.ts.net`).
- If you simply run:
  ```powershell
  tailscale funnel --bg 8000
  tailscale funnel --bg 8080
  ```
  Both commands try to claim the default public **HTTPS port 443** (`https://ita-pc.tailfee24a.ts.net/`).
  **Result:** The second command overwrites the first, knocking the first app offline.

### The Solution: Multi-Port Funneling
Tailscale Funnel officially supports multiple external HTTPS ports: **`443`**, **`8443`**, and **`10000`**.
By mapping different external ports, both applications run side-by-side on the exact same host:

| Application | Local Port | External Public HTTPS Port | Public Access URL |
| :--- | :--- | :--- | :--- |
| **Fund Sections Dashboard** | `8000` | `443` (Default HTTPS) | **`https://ita-pc.tailfee24a.ts.net/`** |
| **TI Studio Pro Web Server** | `8080` | `8443` (Secondary HTTPS) | **`https://ita-pc.tailfee24a.ts.net:8443/`** |

---

## 2. One-Time Prerequisites (Tailscale Admin Console)

Before running Funnel for the first time on any machine:

1. **Enable HTTPS Certificates**:
   - Open [Tailscale Admin Console - DNS](https://login.tailscale.com/admin/dns).
   - Scroll to **HTTPS Certificates** &rarr; Ensure **Enable HTTPS Certificates** is toggled **ON**.
2. **Permit Funnel in Access Controls (ACLs)**:
   - Open [Tailscale Admin Console - Access Controls](https://login.tailscale.com/admin/acls).
   - Ensure `nodeAttrs` contains `"funnel"`:
     ```json
     "nodeAttrs": [
       {
         "target": ["autogroup:member", "*"],
         "attr": ["funnel"]
       }
     ]
     ```

---

## 3. Step-by-Step Setup: Running Both Applications

### Step 1: Ensure Local Servers Are Running
Ensure both servers are started on their respective ports:
- **Fund Sections Dashboard** running on `http://127.0.0.1:8000` (via `LAUNCH_DAG_SYSTEM.bat` or `python server.py 8000`).
- **TI Studio Pro** running on `http://127.0.0.1:8080` (via `python server.py`).

### Step 2: Open PowerShell as Administrator
Press `Win + X` &rarr; select **Windows Terminal (Admin)** or **Windows PowerShell (Admin)**.

### Step 3: Run the Funnel Mapping Commands
Execute the following two commands:

```powershell
# 1. Map Port 8000 (Fund Dashboard) to Public Port 443
tailscale funnel --bg --https=443 8000

# 2. Map Port 8080 (TI Studio Pro) to Public Port 8443
tailscale funnel --bg --https=8443 8080
```

> **Note on `--bg`:** The `--bg` flag runs the funnel in the background as a persistent Windows service. You can safely close the PowerShell window and the servers will remain online.

### Step 4: Verify the Routing Status
Run:
```powershell
tailscale funnel status
```

**Expected Output:**
```text
# Funnel on:
#     - https://ita-pc.tailfee24a.ts.net
#     - https://ita-pc.tailfee24a.ts.net:8443

https://ita-pc.tailfee24a.ts.net (Funnel on)
|-- / proxy http://127.0.0.1:8000

https://ita-pc.tailfee24a.ts.net:8443 (Funnel on)
|-- / proxy http://127.0.0.1:8080
```

---

## 4. One-Click Automation Scripts

To avoid typing commands manually, use the automated batch scripts:

### A. To Start Both Funnels: `ENABLE_DUAL_FUNNEL.bat`
Double-click `ENABLE_DUAL_FUNNEL.bat` (or right-click &rarr; *Run as Administrator*):
```bat
@echo off
title Tailscale Dual Funnel Activator
echo =======================================================================
echo   ACTIVATING TAILSCALE DUAL FUNNEL
echo   Office of the Accountant General (A&E), MP, Gwalior
echo =======================================================================
echo.
echo [*] Enabling Funnel for Fund Sections Dashboard on Port 443 (Local 8000)...
tailscale funnel --bg --https=443 8000

echo [*] Enabling Funnel for TI Studio Pro on Port 8443 (Local 8080)...
tailscale funnel --bg --https=8443 8080

echo.
echo =======================================================================
echo   CURRENT LIVE FUNNEL STATUS:
echo =======================================================================
tailscale funnel status
echo.
echo =======================================================================
echo   PUBLIC LIVE ACCESS URLS (Accessible from any browser anywhere):
echo   * Fund Sections Dashboard: https://ita-pc.tailfee24a.ts.net/
echo   * TI Studio Pro Suite:     https://ita-pc.tailfee24a.ts.net:8443/
echo =======================================================================
pause
```

### B. To Stop Both Funnels: `STOP_DUAL_FUNNEL.bat`
```bat
@echo off
title Stop Tailscale Funnels
echo [*] Turning off all public Tailscale Funnels...
tailscale funnel --https=443 off
tailscale funnel --https=8443 off
echo.
echo [*] Status after disabling:
tailscale funnel status
pause
```

---

## 5. URL Reference Matrix

| Access Method | Fund Sections Dashboard | TI Studio Pro Web Server | Who Can Use This |
| :--- | :--- | :--- | :--- |
| **Local Host** | `http://localhost:8000/` | `http://localhost:8080/` | Host PC operator |
| **Office LAN / Wi-Fi** | `http://ita-pc:8000/` | `http://ita-pc:8080/` | Anyone on the office network |
| **Office LAN (by IP)** | `http://192.168.x.x:8000/` | `http://192.168.x.x:8080/` | Anyone on the office network |
| **Public Funnel (Internet)** | **`https://ita-pc.tailfee24a.ts.net/`** | **`https://ita-pc.tailfee24a.ts.net:8443/`** | **Anyone anywhere (No VPN needed)** |

---

## 6. Troubleshooting & Common Questions

### Q1: Why did PowerShell show `EmptyPipeElement` or `Unexpected token 'proxy'`?
- **Cause:** When checking `tailscale funnel status`, users sometimes accidentally copy and paste the status output (which contains `|-- / proxy ...`) back into the PowerShell prompt.
- **Fix:** Nothing is broken. The `|` symbol is PowerShell's pipeline operator. Simply ignore the message or press `Enter` to clear the prompt.

### Q2: How do I change the domain name from `ita-pc` to something else?
1. Open the [Tailscale Admin Machines Console](https://login.tailscale.com/admin/machines).
2. Find the machine (`ita-pc`).
3. Click the three dots `...` &rarr; **Edit machine name** (e.g. change to `agmp-server`).
4. Your Funnel URLs will immediately update to `https://agmp-server.tailfee24a.ts.net/`.

### Q3: How do I completely wipe and reset all Tailscale routing?
If ports ever get tangled or you want a fresh start, run:
```powershell
tailscale serve reset
```
This clears all active serve and funnel rules so you can re-apply them cleanly.
