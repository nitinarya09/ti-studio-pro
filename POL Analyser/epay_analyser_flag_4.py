import os
import sys
import json
import sqlite3
import pandas as pd
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

_FILE_STATUS_CACHE = {}

def normalize_amount_str(val):
    try:
        s = str(val).replace("₹", "").replace(",", "").strip()
        f = float(s)
        if f.is_integer():
            return str(int(f))
        return f"{f:.2f}"
    except Exception:
        return str(val).strip()

def normalize_acc_str(val):
    try:
        s = str(val).strip()
        if s.endswith(".0"):
            s = s[:-2]
        return s.lstrip("0") or "0"
    except Exception:
        return str(val).strip()

def clean_vch_str(val):
    try:
        s = str(val).strip()
        if s.endswith(".0"):
            s = s[:-2]
        return s.replace("_", "/").strip().lstrip("0")
    except Exception:
        return str(val).strip()

def parse_date(val):
    if pd.isna(val) or val is None:
        return None, None
    val_str = str(val).strip()
    if not val_str or val_str.lower() in ("nan", "nat", "none"):
        return None, None
    val_str = val_str.split()[0].split("T")[0].strip()
    val_str = val_str.replace("-", "/").replace(".", "/")
    parts = [p.strip() for p in val_str.split("/") if p.strip()]
    if len(parts) == 3:
        p0, p1, p2 = parts[0], parts[1], parts[2]
        if len(p2) == 4:
            try:
                month_num = int(p1)
                if 1 <= month_num <= 12:
                    return str(p2), f"{month_num:02d}"
            except ValueError:
                pass
        elif len(p0) == 4:
            try:
                month_num = int(p1)
                if 1 <= month_num <= 12:
                    return str(p0), f"{month_num:02d}"
            except ValueError:
                pass
        elif len(p2) == 2:
            year_str = f"20{p2}"
            try:
                month_num = int(p1)
                if 1 <= month_num <= 12:
                    return str(year_str), f"{month_num:02d}"
            except ValueError:
                pass
    elif len(parts) == 2:
        if len(parts[1]) == 4:
            try:
                month_num = int(parts[0])
                if 1 <= month_num <= 12:
                    return parts[1], f"{month_num:02d}"
            except ValueError:
                pass
    if isinstance(val, (pd.Timestamp, datetime)):
        return str(val.year), f"{val.month:02d}"
    return None, None

def parse_epay_file_deep(fpath):
    mtime = 0
    try:
        mtime = os.path.getmtime(fpath)
    except Exception:
        pass
    if fpath in _FILE_STATUS_CACHE and _FILE_STATUS_CACHE[fpath][0] == mtime:
        return _FILE_STATUS_CACHE[fpath][1]

    res = {
        "fpath": fpath,
        "has_no_data": False,
        "transactions": [],
        "utr_map": {}
    }
    
    # 1. Try xlrd
    try:
        import xlrd
        with open(os.devnull, 'w') as devnull:
            wb = xlrd.open_workbook(fpath, logfile=devnull)
        sh = wb.sheet_by_index(0)
        
        # Check for empty or "no data available"
        for r in range(min(15, sh.nrows)):
            row_text = " ".join(str(sh.cell_value(r, c)).lower() for c in range(sh.ncols))
            if "no data available" in row_text or "no record found" in row_text:
                res["has_no_data"] = True
                _FILE_STATUS_CACHE[fpath] = (mtime, res)
                return res
                
        header_row_idx = None
        col_indices = {}
        for r in range(min(10, sh.nrows)):
            row_vals = [str(sh.cell_value(r, c)).strip().lower().replace("_", "").replace(" ", "") for c in range(sh.ncols)]
            u_idx = next((i for i, c in enumerate(row_vals) if "utr" in c), None)
            s_idx = next((i for i, c in enumerate(row_vals) if "status" in c), None)
            if u_idx is not None and s_idx is not None:
                header_row_idx = r
                col_indices["utr"] = u_idx
                col_indices["status"] = s_idx
                col_indices["amount"] = next((i for i, c in enumerate(row_vals) if "amount" in c or "amt" in c), None)
                col_indices["party"] = next((i for i, c in enumerate(row_vals) if "party" in c or "beneficiary" in c or "name" in c), None)
                col_indices["cheque"] = next((i for i, c in enumerate(row_vals) if "cheque" in c or "chq" in c), None)
                col_indices["date"] = next((i for i, c in enumerate(row_vals) if "date" in c), None)
                col_indices["ddo"] = next((i for i, c in enumerate(row_vals) if "ddo" in c), None)
                break
                
        if header_row_idx is not None:
            for r in range(header_row_idx + 1, sh.nrows):
                u_val = str(sh.cell_value(r, col_indices["utr"])).strip()
                s_val = str(sh.cell_value(r, col_indices["status"])).strip().lower()
                clean_u = u_val.replace("/XUTR/", "").strip()
                
                amt_str = ""
                amt_float = 0.0
                if col_indices.get("amount") is not None:
                    raw_a = sh.cell_value(r, col_indices["amount"])
                    amt_str = normalize_amount_str(raw_a)
                    try:
                        amt_float = float(amt_str)
                    except Exception:
                        pass
                        
                party_str = ""
                if col_indices.get("party") is not None:
                    party_str = str(sh.cell_value(r, col_indices["party"])).strip()
                    
                chq_str = ""
                if col_indices.get("cheque") is not None:
                    chq_str = str(sh.cell_value(r, col_indices["cheque"])).strip()
                    if chq_str.endswith(".0"): chq_str = chq_str[:-2]
                    
                date_str = ""
                if col_indices.get("date") is not None:
                    raw_d = sh.cell_value(r, col_indices["date"])
                    if isinstance(raw_d, float) and raw_d > 10000:
                        try:
                            dt = xlrd.xldate_as_datetime(raw_d, 0)
                            date_str = dt.strftime("%d/%m/%Y")
                        except Exception:
                            date_str = str(raw_d).strip()
                    else:
                        date_str = str(raw_d).strip()
                        
                if clean_u and clean_u.lower() not in ("nan", "none", ""):
                    res["utr_map"][clean_u] = s_val
                    res["utr_map"][u_val] = s_val
                    
                res["transactions"].append({
                    "utr": clean_u,
                    "status": s_val,
                    "amount": amt_str,
                    "amount_float": amt_float,
                    "party": party_str,
                    "cheque": chq_str,
                    "date": date_str
                })
        else:
            res["has_no_data"] = True
            
        _FILE_STATUS_CACHE[fpath] = (mtime, res)
        return res
    except Exception:
        pass

    # 2. Fallback to pandas / html
    try:
        is_html = False
        try:
            with open(fpath, "rb") as bf:
                sample_bytes = bf.read(1024).lower()
                if b"<html" in sample_bytes or b"<table" in sample_bytes:
                    is_html = True
        except Exception:
            pass

        if is_html:
            html_dfs = pd.read_html(fpath)
            excel_df = html_dfs[0] if html_dfs else pd.DataFrame()
        else:
            excel_df = pd.read_excel(fpath)

        text_dump = " ".join(excel_df.astype(str).values.flatten()).lower()
        if "no data available" in text_dump or "no record found" in text_dump or excel_df.empty:
            res["has_no_data"] = True
            _FILE_STATUS_CACHE[fpath] = (mtime, res)
            return res

        excel_cols = [str(c).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for c in excel_df.columns]
        u_idx = next((i for i, c in enumerate(excel_cols) if "utr" in c), None)
        s_idx = next((i for i, c in enumerate(excel_cols) if "status" in c), None)
        if u_idx is None or s_idx is None:
            h_idx = None
            for r_idx in range(min(10, len(excel_df))):
                r_vals = [str(val).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for val in excel_df.iloc[r_idx]]
                if next((i for i, c in enumerate(r_vals) if "utr" in c), None) is not None and next((i for i, c in enumerate(r_vals) if "status" in c), None) is not None:
                    h_idx = r_idx
                    break
            if h_idx is not None:
                excel_df.columns = list(excel_df.iloc[h_idx])
                excel_df = excel_df.iloc[h_idx + 1:].copy()
                excel_cols = [str(c).strip().lower().replace("_", "").replace(" ", "").replace(".", "").replace("-", "") for c in excel_df.columns]
                u_idx = next((i for i, c in enumerate(excel_cols) if "utr" in c), None)
                s_idx = next((i for i, c in enumerate(excel_cols) if "status" in c), None)

        if u_idx is not None and s_idx is not None:
            a_idx = next((i for i, c in enumerate(excel_cols) if "amount" in c or "amt" in c), None)
            p_idx = next((i for i, c in enumerate(excel_cols) if "party" in c or "beneficiary" in c or "name" in c), None)
            c_idx = next((i for i, c in enumerate(excel_cols) if "cheque" in c or "chq" in c), None)
            d_idx = next((i for i, c in enumerate(excel_cols) if "date" in c), None)
            
            u_col = excel_df.columns[u_idx]
            s_col = excel_df.columns[s_idx]
            a_col = excel_df.columns[a_idx] if a_idx is not None else None
            p_col = excel_df.columns[p_idx] if p_idx is not None else None
            c_col = excel_df.columns[c_idx] if c_idx is not None else None
            d_col = excel_df.columns[d_idx] if d_idx is not None else None

            for _, row in excel_df.iterrows():
                u_val = str(row[u_col]).strip()
                s_val = str(row[s_col]).strip().lower()
                clean_u = u_val.replace("/XUTR/", "").strip()
                amt_str = normalize_amount_str(row[a_col]) if a_col else ""
                try: amt_float = float(amt_str)
                except: amt_float = 0.0
                party_str = str(row[p_col]).strip() if p_col else ""
                chq_str = str(row[c_col]).strip() if c_col else ""
                date_str = str(row[d_col]).strip() if d_col else ""
                
                if clean_u and clean_u.lower() not in ("nan", "none", ""):
                    res["utr_map"][clean_u] = s_val
                    res["utr_map"][u_val] = s_val
                    
                res["transactions"].append({
                    "utr": clean_u,
                    "status": s_val,
                    "amount": amt_str,
                    "amount_float": amt_float,
                    "party": party_str,
                    "cheque": chq_str,
                    "date": date_str
                })
        else:
            res["has_no_data"] = True
    except Exception as e:
        res["has_no_data"] = True

    _FILE_STATUS_CACHE[fpath] = (mtime, res)
    return res

def run_epay_analysis(df, flag_name, progress_callback=None, stop_event=None):
    columns = list(df.columns)
    norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}
    
    acc_col = next((norm_map[k] for k in ["accountnumber", "accountno", "accno", "accnumber"] if k in norm_map), None)
    amt_col = next((norm_map[k] for k in ["amountpaid", "amount", "amtpaid"] if k in norm_map), None)
    utr_col = next((norm_map[k] for k in ["utrnumber", "utrno", "utr"] if k in norm_map), None)
    date_col = next((norm_map[k] for k in ["dateofpayment", "paymentdate", "date", "paydate"] if k in norm_map), None)
    ifsc_col = next((norm_map[k] for k in ["ifsccode", "ifsc"] if k in norm_map), None)
    sr_col = next((norm_map[k] for k in ["srno", "sr_no", "sno", "s_no", "serial", "serialno"] if k in norm_map), None)
    vch_col = next((norm_map[k] for k in ["vouchernumber", "voucherno", "vchno", "vchnumber"] if k in norm_map), None)
    party_col = next((norm_map[k] for k in ["partyname", "party_name", "beneficiaryname", "beneficiary"] if k in norm_map), None)
    cheque_col = next((norm_map[k] for k in ["chequenumber", "chequeno", "cheque", "chqno"] if k in norm_map), None)

    if not acc_col: acc_col = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
    if not amt_col: amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
    if not utr_col:
        df["UTR_Number"] = ""
        utr_col = "UTR_Number"
    if not date_col: date_col = next((c for c in columns if "date" in c.lower()), None)
    if not ifsc_col: ifsc_col = next((c for c in columns if "ifsc" in c.lower()), None)
    if not vch_col: vch_col = next((c for c in columns if "voucher" in c.lower() or "vch" in c.lower()), None)
    if not party_col: party_col = next((c for c in columns if "party" in c.lower() or "name" in c.lower()), None)
    if not cheque_col:
        df["Cheque_Number"] = ""
        cheque_col = "Cheque_Number"

    if not acc_col or not amt_col:
        raise ValueError(f"Could not resolve required columns (Account, Amount). Found: {columns}")

    # Load settings using shared common helper
    from services.common import (
        load_runtime_settings,
        resolve_configured_storage_root,
        resolve_user_treasury_dir,
        is_desktop_ti_studio_path,
        _sanitize_folder_token,
    )
    g_data = load_runtime_settings()
    username = g_data.get("username", "user") or "user"
    treasury_name = g_data.get("current_treasury", "Bhopal") or "Bhopal"
    clean_username = _sanitize_folder_token(username, default="user", allow_hyphen=False)
    configured_root = resolve_configured_storage_root(g_data)

    # Search configured storage_root / active treasury first; only fall back to legacy Desktop when unconfigured
    search_roots = []
    if isinstance(g_data, dict):
        for k in ["downloader_folder", "storage_root"]:
            custom_dir = str(g_data.get(k) or "").strip()
            if custom_dir and os.path.exists(custom_dir) and custom_dir not in search_roots:
                search_roots.append(custom_dir)
    active_tr_dir = resolve_user_treasury_dir(g_data, username=username, treasury_name=treasury_name, create=False)
    if active_tr_dir and os.path.exists(active_tr_dir) and active_tr_dir not in search_roots:
        search_roots.insert(0, active_tr_dir)

    if not configured_root or is_desktop_ti_studio_path(configured_root):
        try:
            from desktop_helper import get_all_desktop_dirs
            desktop_candidates = get_all_desktop_dirs()
        except Exception:
            desktop_candidates = []

        user_home = os.path.expanduser("~")
        for d_cand in [
            os.path.join(user_home, "Desktop"),
            os.path.join(user_home, "OneDrive", "Desktop"),
            os.environ.get("OneDrive", "") and os.path.join(os.environ.get("OneDrive", ""), "Desktop")
        ]:
            if d_cand and os.path.exists(d_cand) and d_cand not in desktop_candidates:
                desktop_candidates.append(d_cand)

        for d in desktop_candidates:
            if d not in search_roots:
                search_roots.append(d)

    # 1. Discover summary files & all downloaded files
    import glob
    summary_paths = set()
    all_discovered_files = set()
    key_to_files = {}
    vch_to_files = {}
    acc_amt_to_files = {}

    for s_root in search_roots:
        if not os.path.exists(s_root):
            continue
        for p_cand in [
            os.path.join(s_root, "TI Studio", clean_username, treasury_name, "epay_success_summary.txt"),
            os.path.join(s_root, clean_username, treasury_name, "epay_success_summary.txt"),
            os.path.join(s_root, clean_username, "epay_success_summary.txt"),
            os.path.join(s_root, treasury_name, "epay_success_summary.txt"),
            os.path.join(s_root, "epay_success_summary.txt")
        ]:
            if os.path.exists(p_cand):
                summary_paths.add(p_cand)
        for sp in glob.glob(os.path.join(s_root, "*", "*", "epay_success_summary.txt")):
            summary_paths.add(sp)
        for sp in glob.glob(os.path.join(s_root, "*", "epay_success_summary.txt")):
            summary_paths.add(sp)
        for sp in glob.glob(os.path.join(s_root, "TI Studio", "*", "*", "epay_success_summary.txt")):
            summary_paths.add(sp)

        # Also find .xls files directly in user treasury folder
        for base_t in [
            os.path.join(s_root, clean_username, treasury_name),
            os.path.join(s_root, "TI Studio", clean_username, treasury_name),
            os.path.join(s_root, treasury_name)
        ]:
            if os.path.exists(base_t):
                for dirpath, _, filenames in os.walk(base_t):
                    for fn in filenames:
                        if fn.lower().startswith("epay_") and (fn.lower().endswith(".xls") or fn.lower().endswith(".xlsx")):
                            all_discovered_files.add(os.path.join(dirpath, fn))

    def _index_file(fpath, s_key=None):
        if not fpath or not os.path.exists(fpath):
            return
        if s_key:
            if s_key not in key_to_files: key_to_files[s_key] = []
            if fpath not in key_to_files[s_key]: key_to_files[s_key].append(fpath)

        fname = os.path.basename(fpath)
        if fname.lower().startswith("epay_"):
            f_core = fname[5:].rsplit(".", 1)[0]
            f_parts = f_core.split("_")
            if len(f_parts) >= 2:
                f_acc = normalize_acc_str(f_parts[0])
                f_amt = normalize_amount_str(f_parts[1])
                aa_key = (f_acc, f_amt)
                if aa_key not in acc_amt_to_files: acc_amt_to_files[aa_key] = []
                if fpath not in acc_amt_to_files[aa_key]: acc_amt_to_files[aa_key].append(fpath)

        # Index by folder name parts (voucher, sr)
        folder_name = os.path.basename(os.path.dirname(fpath))
        folder_parts = folder_name.split("_")
        clean_slash_vch = folder_name.replace("_", "/")
        for cand_v in [folder_name, clean_slash_vch]:
            if cand_v not in vch_to_files: vch_to_files[cand_v] = []
            if fpath not in vch_to_files[cand_v]: vch_to_files[cand_v].append(fpath)
            
        if len(folder_parts) >= 4:
            # e.g. 272_290_8000_032022-23_0001 -> '290/8000/032022-23/0001'
            rebuilt_vch = "/".join(folder_parts[1:])
            if rebuilt_vch not in vch_to_files: vch_to_files[rebuilt_vch] = []
            if fpath not in vch_to_files[rebuilt_vch]: vch_to_files[rebuilt_vch].append(fpath)

        for p_part in [folder_parts[0], folder_parts[-1]]:
            clean_p = p_part.strip().lstrip("0")
            if clean_p:
                if clean_p not in vch_to_files: vch_to_files[clean_p] = []
                if fpath not in vch_to_files[clean_p]: vch_to_files[clean_p].append(fpath)

    for sp in summary_paths:
        try:
            with open(sp, "r", encoding="utf-8", errors="ignore") as sf:
                lines = sf.readlines()
                start_idx = 1 if lines and lines[0].startswith("Year") else 0
                for line in lines[start_idx:]:
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 6:
                        s_year, s_month, s_ifsc, s_acc, s_amt, s_path = parts[0], parts[1].zfill(2), parts[2].upper(), parts[3], parts[4], parts[5]
                        c_amt = normalize_amount_str(s_amt)
                        c_acc = normalize_acc_str(s_acc)
                        s_key = (s_year, s_month, s_ifsc, c_acc, c_amt)
                        _index_file(s_path, s_key)
        except Exception as e:
            print(f"Error reading summary {sp}: {e}")

    for fpath in all_discovered_files:
        _index_file(fpath)

    # 2. Candidate keys from df
    df_keys = set()
    df_acc_amt_keys = set()
    df_vchs = set()
    
    for idx, row in df.iterrows():
        raw_date = row[date_col] if date_col else None
        year, month = parse_date(raw_date)
        raw_ifsc = str(row[ifsc_col]).strip().upper() if ifsc_col else ""
        raw_acc = normalize_acc_str(row[acc_col])
        clean_amt = normalize_amount_str(row[amt_col])
        if year and month:
            df_keys.add((year, month, raw_ifsc, raw_acc, clean_amt))
        df_acc_amt_keys.add((raw_acc, clean_amt))
        if vch_col:
            v_orig = str(row[vch_col]).strip()
            v_val = str(row[vch_col]).split(".")[0].strip().lstrip("0")
            if v_orig: df_vchs.add(v_orig)
            if v_val: df_vchs.add(v_val)

    candidate_files = set()
    for k in df_keys:
        if k in key_to_files:
            for f in key_to_files[k]:
                if f and os.path.exists(f): candidate_files.add(f)
    for v in df_vchs:
        if v in vch_to_files:
            for f in vch_to_files[v]:
                if f and os.path.exists(f): candidate_files.add(f)
    for k in df_acc_amt_keys:
        if k in acc_amt_to_files:
            for f in acc_amt_to_files[k]:
                if f and os.path.exists(f): candidate_files.add(f)

    if not candidate_files:
        raise ValueError("No downloaded E-Payment status files were found for the selected records. Please download status reports using 'E-Payment Status' first.")

    # 3. Parse candidate files
    parsed_files_map = {}
    completed = 0
    total_files = len(candidate_files)
    
    with ThreadPoolExecutor(max_workers=min(8, max(1, total_files))) as executor:
        future_to_fpath = {executor.submit(parse_epay_file_deep, fpath): fpath for fpath in candidate_files}
        for fut in future_to_fpath:
            if stop_event and stop_event.is_set():
                break
            fpath = future_to_fpath[fut]
            f_res = fut.result()
            parsed_files_map[fpath] = f_res
            completed += 1
            if progress_callback and (completed % 5 == 0 or completed == total_files):
                percent = 10 + int((completed / max(total_files, 1)) * 80)
                progress_callback(percent, f"Analyzing status report {completed}/{total_files}...")

    # 4. Filter df rows that have downloaded files
    rows_to_keep = []
    row_file_assoc = {}  # row_idx -> list of fpaths
    
    for idx, row in df.iterrows():
        raw_date = row[date_col] if date_col else None
        year, month = parse_date(raw_date)
        raw_ifsc = str(row[ifsc_col]).strip().upper() if ifsc_col else ""
        raw_acc = normalize_acc_str(row[acc_col])
        clean_amt = normalize_amount_str(row[amt_col])
        v_orig = str(row[vch_col]).strip() if vch_col else ""
        v_clean = v_orig.split(".")[0].strip().lstrip("0") if vch_col else ""
        
        matched_fpaths = []
        if year and month:
            s_key = (year, month, raw_ifsc, raw_acc, clean_amt)
            if s_key in key_to_files:
                matched_fpaths.extend([f for f in key_to_files[s_key] if f in parsed_files_map])
        if v_orig and v_orig in vch_to_files:
            matched_fpaths.extend([f for f in vch_to_files[v_orig] if f in parsed_files_map])
        if v_clean and v_clean in vch_to_files:
            matched_fpaths.extend([f for f in vch_to_files[v_clean] if f in parsed_files_map])
        if not matched_fpaths and (raw_acc, clean_amt) in acc_amt_to_files:
            matched_fpaths.extend([f for f in acc_amt_to_files[(raw_acc, clean_amt)] if f in parsed_files_map])
            
        matched_fpaths = list(dict.fromkeys(matched_fpaths))
        if matched_fpaths:
            rows_to_keep.append(idx)
            row_file_assoc[idx] = matched_fpaths

    if not rows_to_keep:
        raise ValueError("No downloaded E-Payment status files were found for the selected records. Please download status reports using 'E-Payment Status' first.")

    result_df = df.loc[rows_to_keep].copy()
    result_df["E-Pay Status"] = "⏳ Pending/No Data"
    result_df["Color Tag"] = "pending"
    result_df["_acc_clean"] = result_df[acc_col].apply(normalize_acc_str)
    result_df["_amt_clean"] = result_df[amt_col].apply(normalize_amount_str)

    # 5. Evaluate per-row transactions & group duplicate status
    grouped = result_df.groupby(["_acc_clean", "_amt_clean"])
    verified_groups = 0
    cleared_groups = 0
    verified_amount = 0.0

    for (acc, amt), group in grouped:
        has_any_file = False
        pol_amt_float = float(amt) if amt else 0.0
        
        # 1. Gather all files associated with this group
        all_group_fpaths = set()
        for idx, row in group.iterrows():
            for fp in row_file_assoc.get(idx, []):
                all_group_fpaths.add(fp)
        if (acc, amt) in acc_amt_to_files:
            for fp in acc_amt_to_files[(acc, amt)]:
                if fp in parsed_files_map:
                    all_group_fpaths.add(fp)

        # 2. Extract all distinct transactions matching amount across all files in the group
        seen_txns = set()
        all_matching_txns = []
        any_file_had_no_data = False

        for fp in all_group_fpaths:
            f_data = parsed_files_map.get(fp)
            if not f_data:
                continue
            has_any_file = True
            if f_data.get("has_no_data"):
                any_file_had_no_data = True
                continue
            for txn in f_data.get("transactions", []):
                t_amt = txn.get("amount_float", 0.0)
                if abs(t_amt - pol_amt_float) <= (0.05 * max(pol_amt_float, 1.0)):
                    # Deduplicate by cheque, utr, party, and amount (or file path + cheque if cheque is present)
                    chq_key = str(txn.get("cheque", "")).strip().upper()
                    utr_key = str(txn.get("utr", "")).strip().upper()
                    party_key = str(txn.get("party", "")).strip().upper()
                    txn_id = (chq_key, utr_key, party_key, round(t_amt, 2)) if (chq_key and chq_key != "-") else (fp, utr_key, party_key, round(t_amt, 2), txn.get("cheque"))
                    if txn_id not in seen_txns:
                        seen_txns.add(txn_id)
                        all_matching_txns.append((txn, fp))

        # Check transactions against POL party name
        pol_party = str(group[party_col].iloc[0]).strip().upper() if party_col and not group.empty else ""
        
        success_txns = []
        failed_txns = []
        mismatch_txns = []

        for txn, fp in all_matching_txns:
            txn_party = str(txn.get("party", "")).strip().upper()
            txn_status = str(txn.get("status", "")).strip().lower()
            
            # Beneficiary token similarity check
            is_party_match = True
            if pol_party and txn_party:
                p_toks = set(pol_party.replace(".", "").replace(",", "").split())
                t_toks = set(txn_party.replace(".", "").replace(",", "").split())
                common_toks = p_toks.intersection(t_toks)
                if len(p_toks) > 2 and len(common_toks) == 0:
                    is_party_match = False

            if not is_party_match:
                mismatch_txns.append((txn, fp))
            elif txn_status == "success":
                success_txns.append((txn, fp))
            elif txn_status in ("fail", "failed", "rejected", "returned"):
                failed_txns.append((txn, fp))

        # Determine group-level audit verdict
        success_count = len(success_txns)
        failed_count = len(failed_txns)
        mismatch_count = len(mismatch_txns)
        
        is_group_fraud = False
        group_status_desc = ""
        group_color_tag = "cleared_safe"

        if mismatch_count > 0:
            is_group_fraud = True
            first_mismatch = mismatch_txns[0][0]
            group_status_desc = f"Beneficiary Mismatch (Portal: {first_mismatch.get('party', '')})"
            group_color_tag = "verified_red"
        elif success_count >= 2:
            is_group_fraud = True
            group_status_desc = "Double Payment Success (Potential Fraud)"
            group_color_tag = "verified_red"
        elif success_count == 1:
            is_group_fraud = False
            group_status_desc = "Single Payment Cleared (Cleared Safe)"
            group_color_tag = "cleared_safe"
        elif success_count == 0 and failed_count >= 1:
            is_group_fraud = False
            group_status_desc = "Payment Failed on Portal (Cleared Safe)"
            group_color_tag = "cleared_safe"
        elif not all_matching_txns and (has_any_file or any_file_had_no_data):
            is_group_fraud = True
            group_status_desc = "No Record on Portal (Red Flag)"
            group_color_tag = "verified_red"
        else:
            group_status_desc = "⏳ Pending Download"
            group_color_tag = "pending"

        if is_group_fraud:
            verified_groups += 1
            try:
                grp_sum = pd.to_numeric(group[amt_col].astype(str).str.replace("₹", "").str.replace(",", ""), errors="coerce").fillna(0).sum()
                verified_amount += grp_sum
            except Exception:
                pass
        elif group_color_tag == "cleared_safe":
            cleared_groups += 1

        # 3. Assign row-level status and metadata
        # Track available transactions for sequential assignment if multiple rows in group
        avail_success = list(success_txns)
        avail_failed = list(failed_txns)
        avail_mismatch = list(mismatch_txns)

        for idx, row in group.iterrows():
            fpaths = row_file_assoc.get(idx, [])
            row_txn = None

            # First priority: find txn from this row's specifically associated file
            for fp in fpaths:
                f_data = parsed_files_map.get(fp)
                if not f_data: continue
                for txn in f_data.get("transactions", []):
                    t_amt = txn.get("amount_float", 0.0)
                    if abs(t_amt - pol_amt_float) <= (0.05 * max(pol_amt_float, 1.0)):
                        row_txn = txn
                        break
                if row_txn: break

            # Second priority: pick from group transactions pool
            if not row_txn and all_matching_txns:
                row_txn = all_matching_txns[0][0]

            txn_utr = row_txn.get("utr", "") if row_txn else ""
            txn_chq = row_txn.get("cheque", "") if row_txn else ""
            txn_party = row_txn.get("party", "") if row_txn else ""
            txn_status = str(row_txn.get("status", "")).strip().lower() if row_txn else ""

            if txn_utr and txn_utr != "-":
                result_df.at[idx, utr_col] = txn_utr
            if txn_chq and txn_chq != "-" and cheque_col in result_df.columns:
                result_df.at[idx, cheque_col] = txn_chq

            if is_group_fraud:
                if mismatch_count > 0:
                    result_df.at[idx, "E-Pay Status"] = group_status_desc
                    result_df.at[idx, "Color Tag"] = "verified_red"
                elif success_count >= 2:
                    result_df.at[idx, "E-Pay Status"] = "Double Payment Success (Potential Fraud)"
                    result_df.at[idx, "Color Tag"] = "verified_red"
                else:
                    result_df.at[idx, "E-Pay Status"] = group_status_desc
                    result_df.at[idx, "Color Tag"] = "verified_red"
            else:
                if txn_status in ("fail", "failed", "rejected", "returned"):
                    result_df.at[idx, "E-Pay Status"] = "Payment Failed on Portal (Failed - Cleared Safe)"
                    result_df.at[idx, "Color Tag"] = "cleared_safe"
                elif txn_status == "success" or success_count == 1:
                    result_df.at[idx, "E-Pay Status"] = "Single Payment Cleared (Cleared Safe)"
                    result_df.at[idx, "Color Tag"] = "cleared_safe"
                elif not fpaths:
                    result_df.at[idx, "E-Pay Status"] = "⏳ Pending Download"
                    result_df.at[idx, "Color Tag"] = "pending"
                else:
                    result_df.at[idx, "E-Pay Status"] = group_status_desc
                    result_df.at[idx, "Color Tag"] = group_color_tag

    # Sort rows chronologically
    if date_col and date_col in result_df.columns and not result_df.empty:
        try:
            result_df["_date_sort"] = pd.to_datetime(result_df[date_col], dayfirst=True, errors="coerce")
            result_df = (
                result_df
                .sort_values(by=["_acc_clean", "_amt_clean", "_date_sort"], ascending=[True, True, True])
                .drop(columns=["_date_sort"], errors="ignore")
                .reset_index(drop=True)
            )
        except Exception:
            pass

    result_df = result_df.drop(columns=["_acc_clean", "_amt_clean"], errors="ignore")
    result_df = result_df[~result_df["Color Tag"].isin(["pending"])].copy()

    return {
        "verified_df": result_df,
        "summary": {
            "total_groups": verified_groups + cleared_groups,
            "verified_groups": verified_groups,
            "cleared_groups": cleared_groups,
            "verified_amount": verified_amount
        }
    }
