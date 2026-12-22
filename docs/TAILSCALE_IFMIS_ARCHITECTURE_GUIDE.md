# Tailscale Remote IFMIS & Office Network Master Guide
**Last Updated:** October 2026  
**Applicable Scope:** AGMP Office Network (`10.47.x.x` & `10.49.x.x`), Remote Access (Home, Tour, Mobile Hotspot), Subnet Routers, and Exit Nodes.

---

## 1. Network Architecture & Ground Reality

### The Office Network Split:
| Network | Type | Characteristics | IFMIS Reachability |
| :--- | :--- | :--- | :--- |
| **`10.47.x.x`** | Wired Gigabit Ethernet | Ultra-fast local transfer, web server host (`ita-pc`), downloads | **NO** (Blocked by office core router) |
| **`10.49.x.x`** | Office Wi-Fi | Normal speed, wireless | **YES** (`10.125.205.14`, `10.5.11.14`, DNS `10.125.205.16`) |
| **`ti-studio` line**| Dedicated / Alternative Line | Permanent 24/7 IFMIS connection | **YES** |

### The Critical Root Causes (Why Things Broke in the Past):
1. **The Blanket `10.0.0.0/8` Trap:**
   - Advertising `10.0.0.0/8` covers **16,777,216 IP addresses**, including local office Ethernet (`10.47.x.x`), office Wi-Fi (`10.49.x.x`), switches, and printers.
   - When any machine in the office had "Use Tailscale subnets" ON, it hijacked all local traffic into a loop, killing both IFMIS and local internet.
   - **The Fix:** NEVER advertise `10.0.0.0/8`. Advertise ONLY the exact IFMIS subnets:
     ```powershell
     10.125.205.0/24,10.5.11.0/24
     ```

2. **The "Longest Prefix Match" Blackhole:**
   - In IP routing, a specific subnet route (`/24`) **always** takes precedence over a general default route (`/0`).
   - If `ita-pc` is on `.47` (wired) and advertises `10.125.205.0/24`, any client with subnets enabled will forward IFMIS traffic to `ita-pc`. Since `.47` cannot reach IFMIS, `ita-pc` drops the packets, causing a resolving/connection timeout.
   - **The Golden Rule:** A machine must **only** advertise IFMIS subnets if that machine itself can open IFMIS locally!

---

## 2. Tailscale Routing Modes: Subnet Router vs. Exit Node

| Feature | How It Works | Best Used For | Exit Node Toggle Needed? |
| :--- | :--- | :--- | :--- |
| **Subnet Routing (Split Tunnel)** | Routes **ONLY** IFMIS IPs (`10.125.205.x`, `10.5.11.x`) through the office tunnel. All other traffic (Google, YouTube, downloads) uses your local fast internet directly. | **Day-to-day remote work from Home / Mobile Hotspot / Hotel.** | **NO** (Exit Node = None) |
| **Exit Node (Full Tunnel)** | Routes **100% of all internet** (`0.0.0.0/0`) through the selected office machine. | When connecting from untrusted public Wi-Fi or when needing the office IP for everything. | **YES** (Exit Node = Selected) |

---

## 3. Recommended Production Setups

### Setup A: Dedicated Role Separation *(Best & Most Stable)*
* **`ita-pc`**: Runs at full wired gigabit speed on `.47`. Dedicated to Web Server, Funnel, and large processing. Advertises **NO** subnet routes.
* **`ti-studio`**: Connected 24/7 to the IFMIS line. Dedicated as the Subnet Router & Exit Node.

#### Step 1: Configure `ti-studio` (The IFMIS Router)
Run on `ti-studio` in PowerShell as Administrator:
```powershell
& "C:\Program Files\Tailscale\tailscale.exe" set --advertise-routes="10.125.205.0/24,10.5.11.0/24" --advertise-exit-node
```

#### Step 2: Configure `ita-pc` (The Speed/Web Server)
Run on `ita-pc` in PowerShell as Administrator:
```powershell
& "C:\Program Files\Tailscale\tailscale.exe" set --advertise-routes="" --advertise-exit-node
```

#### Step 3: Approve in Tailscale Admin Console
1. Go to [https://login.tailscale.com/admin/machines](https://login.tailscale.com/admin/machines).
2. For **`ti-studio`**: Click `...` ➔ **Edit route settings**:
   - Check `10.125.205.0/24` and `10.5.11.0/24`.
   - Check **Use as exit node**.
3. For **`ita-pc`**: Ensure subnet routes are cleared (unchecked).

---

### Setup B: Dual Network on `ita-pc` (If `ita-pc` Must Route IFMIS)
If `ita-pc` must serve as the IFMIS router while also using fast `.47` wired internet:

1. **Physical Connections on `ita-pc`:**
   - Plug in Ethernet cable (`10.47.x.x`).
   - Connect Wi-Fi to office Wi-Fi (`10.49.x.x`).
2. **Add Persistent Static Route on `ita-pc` (Run in Administrator CMD):**
   ```cmd
   rem Find your Wi-Fi gateway IP (e.g. 10.49.89.1) using: ipconfig
   route -p add 10.125.205.0 mask 255.255.255.0 10.49.89.1
   route -p add 10.5.11.0 mask 255.255.255.0 10.49.89.1
   ```
3. **Advertise Routes from `ita-pc`:**
   ```powershell
   & "C:\Program Files\Tailscale\tailscale.exe" set --advertise-routes="10.125.205.0/24,10.5.11.0/24" --advertise-exit-node
   ```
4. **Result:** `ita-pc` uses `.47` Ethernet for all high-speed work, automatically sends IFMIS through Wi-Fi, and serves IFMIS across Tailscale without blackholing.

---

## 4. Client Machine Guide (Your Laptop / Mobile / Home PC)

### Mode 1: Working from Home / Tour / Mobile Hotspot (Split Tunnel - Recommended)
1. Turn on Tailscale.
2. In Tailscale Tray menu:
   - **Exit Nodes:** `None`
   - **Use Tailscale subnets:** `ON` (Checked)
3. Open browser:
   - Navigate to `https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp`.
   - It opens immediately via the office subnet bridge.
   - All your other browsing (YouTube, downloads) runs at full speed via your local connection.

### Mode 2: Working with Full Exit Node
1. In Tailscale Tray menu:
   - **Exit Nodes:** Select `ti-studio` (or `ita-pc`).
2. All traffic flows through the selected office machine.

### Mode 3: Working Inside the Office
* **Connected to `.49` (Wi-Fi):**
  - Set Exit Node to `None`.
  - Since routes are narrowed to `10.125.205.0/24` (and `10.0.0.0/8` is gone), "Use Tailscale subnets" can remain ON with zero collisions!
* **Connected to `.47` (Wired):**
  - If you plug into `.47` and need IFMIS on your laptop, turn ON "Use Tailscale subnets" — Tailscale will tunnel your IFMIS requests to `ti-studio` while keeping your high-speed wired access for everything else!

---

## 5. Instant Diagnostic Commands (Cheat Sheet)

If IFMIS is ever not opening, run these 4 commands in PowerShell:

### 1. Test IFMIS HTTP Response
```powershell
curl.exe --connect-timeout 5 -I -k https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp
```
* **Success:** `HTTP/1.1 200 OK` (with `Via: ... uproxy-X`)
* **Failure (Resolving timed out):** Tailscale is sending DNS to a node on `.47`. Check subnet routers.

### 2. Inspect Which Interface Handles IFMIS
```powershell
Find-NetRoute -RemoteIPAddress '10.125.205.14'
```
* Shows whether traffic goes via `Tailscale` (`100.100.100.100`) or local `Wi-Fi`.

### 3. Check Tailscale Mesh Status
```powershell
& "C:\Program Files\Tailscale\tailscale.exe" status
```
* Shows which nodes are active, which are exit nodes, and whether peers are direct or relaying.

### 4. Emergency Toggle (Bypass Dead Subnets)
If an office PC is advertising a dead route and blocking you:
```powershell
# Disable accepting advertised subnets (uses direct local route):
& "C:\Program Files\Tailscale\tailscale.exe" set --accept-routes=false

# Re-enable accepting advertised subnets:
& "C:\Program Files\Tailscale\tailscale.exe" set --accept-routes=true
```

---

## 6. Verification History & Proof Log
- **2026-10-30 12:10:** `ti-studio` verified as active Exit Node ➔ `HTTP/1.1 200 OK` (`uproxy-5`).
- **2026-10-30 12:14:** `ita-pc` verified as active Exit Node on `.49` ➔ `HTTP/1.1 200 OK` (`uproxy-2`).
- **2026-10-30 12:18:** Split-tunnel Subnet Routing verified without Exit Node on Mobile Hotspot ➔ `HTTP/1.1 200 OK`.
- **2026-10-30 12:26:** Confirmed that `.47` wired Ethernet cannot route IFMIS; routing via `ti-studio` restored `HTTP/1.1 200 OK` (`uproxy-3`).
