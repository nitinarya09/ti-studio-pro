import json, re, os, time, sqlite3
from collections import Counter

print("=== Starting Payroll Data & Settings Repair ===", flush=True)
t0 = time.time()

# 1. Collect needed bill_ids from databases
databases = [
    'PayRoll Analyser/salary_data.db',
    'USER_DATA/payroll_sessions/Tribal/payroll_dataset.db'
]

needed_bids = set()
for db in databases:
    if os.path.exists(db):
        conn = sqlite3.connect(db, timeout=30.0)
        c = conn.cursor()
        c.execute("SELECT DISTINCT bill_id FROM salary_data WHERE bill_id IS NOT NULL AND bill_id != ''")
        for r in c.fetchall():
            needed_bids.add(str(r[0]).strip())
        conn.close()

print(f"Total distinct bill_ids across databases: {len(needed_bids)}", flush=True)

# 2. Ultra-fast binary scan across paybill files
settings_file = 'settings.json'
files = []
if os.path.exists(settings_file):
    s = json.load(open(settings_file, 'r', encoding='utf-8'))
    files = s.get('last_selected_payroll_files', [])

print(f"Total candidate files to scan: {len(files)}", flush=True)

mapping = {}
for f in files:
    if not os.path.exists(f):
        continue
    try:
        with open(f, 'rb') as fp:
            raw = fp.read(8192)
        clean = raw.replace(b'\x00', b'').decode('latin1', errors='ignore')
        m_bid = re.search(r"Bill\s*Id\s*:\s*(\w+)", clean, re.IGNORECASE)
        if not m_bid:
            continue
        bid = m_bid.group(1).strip()
        if bid not in needed_bids:
            continue

        m_bt = re.search(r"Bill\s*Type\s*:\s*([^\r\n\t]+)", clean, re.IGNORECASE)
        btype = m_bt.group(1).strip() if m_bt else "Paybill"
        # Sanitize
        if any(bad in btype.lower() for bad in ["ddo code", "ddo name", "treasury", "bill id", "office of", "pan no"]):
            btype = "Paybill"
        mapping[bid] = btype

        if len(mapping) >= len(needed_bids):
            break
    except Exception:
        pass

print(f"Scanning completed: mapped {len(mapping)}/{len(needed_bids)} bill_ids in {time.time()-t0:.2f}s.", flush=True)
print("Mapped Bill Types distribution:", Counter(mapping.values()), flush=True)

# 3. Update databases
for db in databases:
    if not os.path.exists(db):
        print(f"Skipping non-existent DB: {db}", flush=True)
        continue
    conn = sqlite3.connect(db, timeout=30.0)
    c = conn.cursor()

    # Create index on bill_id for lightning-fast updates
    c.execute("CREATE INDEX IF NOT EXISTS idx_temp_bill_id ON salary_data(bill_id)")
    conn.commit()

    # Batch update known bill_ids
    batch_data = [(btype, bid) for bid, btype in mapping.items()]
    c.executemany("UPDATE salary_data SET bill_type = ? WHERE bill_id = ?", batch_data)

    # Fallback for any remaining rows where bill_type still starts with DDO Code
    c.execute("UPDATE salary_data SET bill_type = 'Paybill' WHERE bill_type LIKE 'DDO Code%' OR bill_type LIKE 'DDO Name%'")
    c.execute("DROP INDEX IF EXISTS idx_temp_bill_id")
    conn.commit()

    # Verify
    c.execute("SELECT DISTINCT bill_type FROM salary_data")
    distinct_types = [r[0] for r in c.fetchall()]
    c.execute("SELECT count(1) FROM salary_data WHERE bill_type LIKE 'DDO Code%'")
    ddo_count = c.fetchone()[0]
    conn.close()

    print(f"\nUpdated {db}:", flush=True)
    print(f"  DDO Code rows remaining: {ddo_count}", flush=True)
    print(f"  Distinct bill_types: {distinct_types}", flush=True)

# 4. Clean salary_settings.json files
settings_paths = [
    'PayRoll Analyser/salary_settings.json',
    'USER_DATA/payroll_sessions/Tribal/salary_settings.json'
]

for sp in settings_paths:
    if not os.path.exists(sp):
        continue
    try:
        with open(sp, 'r', encoding='utf-8') as f:
            cfg = json.load(f)

        modified = False
        for flag_key, fcfg in cfg.items():
            if isinstance(fcfg, dict) and "bill_types" in fcfg:
                bt_val = str(fcfg["bill_types"])
                if any(bad in bt_val.lower() for bad in ["ddo code", "ddo name", "treasury"]):
                    fcfg["bill_types"] = "default"
                    modified = True

        if modified:
            with open(sp, 'w', encoding='utf-8') as f:
                json.dump(cfg, f, indent=4)
            print(f"Cleaned settings in {sp}", flush=True)
        else:
            print(f"No DDO contamination found in {sp}", flush=True)
    except Exception as e:
        print(f"Error cleaning {sp}: {e}", flush=True)

# 5. Update session_results.json if present
res_path = 'USER_DATA/payroll_sessions/Tribal/session_results.json'
if os.path.exists(res_path):
    try:
        with open(res_path, 'r', encoding='utf-8') as f:
            results = json.load(f)
        
        # Check if flagged_count exists in results
        for fkey, rdata in results.items():
            if "flagged" in rdata and "flagged_count" not in rdata:
                rdata["flagged_count"] = len(rdata["flagged"])
            if "detail" in rdata and "detail_count" not in rdata:
                rdata["detail_count"] = len(rdata["detail"])
        
        with open(res_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=4)
        print("Updated session_results.json metadata counts.", flush=True)
    except Exception as e:
        print(f"Error updating session_results.json: {e}", flush=True)

print(f"\n=== Payroll Repair Successfully Completed in {time.time()-t0:.2f}s! ===", flush=True)
