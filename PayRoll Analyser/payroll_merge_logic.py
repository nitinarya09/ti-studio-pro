import os
import sys
import re
import sqlite3
import polars as pl
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# Strictly follow original p5.py database and table name rules, routing frozen runtime to writable USER_DATA
if getattr(sys, "frozen", False):
    try:
        from services.common import EXE_DIR, resolve_user_data_dir
        _DEFAULT_PAYROLL_DIR = resolve_user_data_dir("payroll_sessions", legacy_base=EXE_DIR, create=True)
    except Exception:
        _DEFAULT_PAYROLL_DIR = os.path.dirname(os.path.abspath(sys.executable))
    DB_NAME = os.path.join(_DEFAULT_PAYROLL_DIR, "salary_data.db")
else:
    DB_NAME = os.path.join(_SCRIPT_DIR, "salary_data.db")
TABLE_NAME = "salary_data"

_PAYROLL_DF_CACHE = None
_PAYROLL_DF_CACHES = {}   # {normalized_db_path: pl.DataFrame}

def clear_payroll_df_cache(db_path=None):
    global _PAYROLL_DF_CACHE, _PAYROLL_DF_CACHES
    if db_path:
        _PAYROLL_DF_CACHES.pop(os.path.normcase(os.path.abspath(db_path)), None)
    else:
        _PAYROLL_DF_CACHES.clear()
        _PAYROLL_DF_CACHE = None

def ensure_classified_payroll_bill_types(db_path=None):
    """
    Ensures that generic 'Paybill' records are accurately classified into
    'NPS Paybill' or 'GPF Paybill' based on PRAN/NPS deduction vs GPF/DPF deduction.
    Runs fast in-place SQLite queries once if unclassified records exist.
    """
    db = db_path or DB_NAME
    if not os.path.exists(db):
        return
    try:
        conn = sqlite3.connect(db, timeout=30.0)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (TABLE_NAME,))
        if not cur.fetchone():
            conn.close()
            return
        
        cur.execute(f"SELECT count(*) FROM {TABLE_NAME} WHERE bill_type = 'Paybill' OR bill_type = '' OR bill_type IS NULL")
        cnt = cur.fetchone()[0]
        if cnt > 0:
            cur.execute(f"""
                UPDATE {TABLE_NAME}
                SET bill_type = 'NPS Paybill'
                WHERE (bill_type = 'Paybill' OR bill_type = '' OR bill_type IS NULL)
                  AND (
                    (CAST(NPS_Employee_Contri AS REAL) > 0)
                    OR (LENGTH(TRIM(GPF_DPF_PRAN_A_c_No)) = 12 AND (TRIM(GPF_DPF_PRAN_A_c_No) LIKE '11%' OR TRIM(GPF_DPF_PRAN_A_c_No) LIKE '12%'))
                  )
            """)
            cur.execute(f"""
                UPDATE {TABLE_NAME}
                SET bill_type = 'GPF Paybill'
                WHERE (bill_type = 'Paybill' OR bill_type = '' OR bill_type IS NULL)
                  AND (
                    (CAST(GPF AS REAL) > 0)
                    OR (CAST(DPF AS REAL) > 0)
                    OR (TRIM(GPF_DPF_PRAN_A_c_No) != '' AND TRIM(GPF_DPF_PRAN_A_c_No) != '0' AND LENGTH(TRIM(GPF_DPF_PRAN_A_c_No)) != 12)
                  )
            """)
            conn.commit()
        conn.close()
    except Exception as e:
        print(f"ensure_classified_payroll_bill_types warning: {e}")

def get_payroll_database_df(db_path=None, table_name=None, force_reload=False):
    """
    High-performance cached database loader for PayRoll checks.
    Attaches to SQLite via DuckDB at C-speed, loads into Polars, and caches in memory.
    Subsequent checks load in 0.00 seconds.
    Isolated per database path in _PAYROLL_DF_CACHES for concurrent multi-auditor treasury sessions.
    """
    global _PAYROLL_DF_CACHE, _PAYROLL_DF_CACHES

    db = db_path or DB_NAME
    tbl = table_name or TABLE_NAME
    db_key = os.path.normcase(os.path.abspath(db))
    curr_mtime = os.path.getmtime(db) if os.path.exists(db) else 0

    cached_entry = _PAYROLL_DF_CACHES.get(db_key)
    if not force_reload and cached_entry is not None:
        if isinstance(cached_entry, dict):
            if cached_entry.get("mtime") == curr_mtime and cached_entry.get("df") is not None:
                return cached_entry["df"]
        else:
            return cached_entry

    if not os.path.exists(db):
        return pl.DataFrame()

    ensure_classified_payroll_bill_types(db)

    df = None
    try:
        import duckdb
        con = duckdb.connect()
        try:
            con.execute("PRAGMA memory_limit='512MB'; PRAGMA threads=2;")
            db_clean = os.path.abspath(db).replace('\\', '/')
            con.execute(f"ATTACH '{db_clean}' AS sqldb (TYPE SQLITE);")
            df = con.execute(f'SELECT * FROM sqldb."{tbl}"').pl()
        finally:
            try:
                con.close()
            except Exception:
                pass
            con = None
    except Exception:
        df = None

    if df is None:
        try:
            conn = sqlite3.connect(db, timeout=30.0)
            df = pl.read_database(f'SELECT * FROM "{tbl}"', connection=conn)
            conn.close()
        except Exception:
            df = pl.DataFrame()

    _PAYROLL_DF_CACHES[db_key] = {"df": df, "mtime": curr_mtime}
    _PAYROLL_DF_CACHE = df
    return df

def clean_column_name(col_name):
    """
    Generate safe column name strictly following original p5.py rules:
    h.replace("/", "_").replace(".", "").replace(" ", "_").replace("-", "_").replace("(", "").replace(")", "")
    """
    if not col_name:
        return ""
    safe = (
        str(col_name)
        .replace("/", "_")
        .replace(".", "")
        .replace(" ", "_")
        .replace("-", "_")
        .replace("(", "")
        .replace(")", "")
    )
    return safe

def sanitize_bill_type(bt):
    """Clean and validate bill type string, ensuring no DDO/Treasury metadata leaks."""
    if not bt:
        return ""
    bt_clean = str(bt).strip()
    for forbidden in ["ddo code", "ddo name", "treasury location", "bill id", "bill date"]:
        if bt_clean.lower().startswith(forbidden) or forbidden in bt_clean.lower():
            return ""
    return bt_clean

def parse_metadata_string(meta_val):
    """Utility to parse metadata block text using regular expressions."""
    metadata = {
        'month_year': '',
        'bill_type': '',
        'ddo_code': '',
        'ddo_name': '',
        'treasury_location': '',
        'bill_id': '',
        'bill_date': ''
    }
    if not meta_val:
        return metadata
        
    lines = [line.strip() for line in meta_val.split("\n") if line.strip()]
    if lines:
        metadata['month_year'] = lines[0]
        
    for line in lines:
        if "Bill Type" in line:
            m = re.search(r"Bill Type\s*:\s*(.+)", line, re.IGNORECASE)
            if m:
                metadata['bill_type'] = sanitize_bill_type(m.group(1))
        if "DDO Code" in line:
            m = re.search(r"DDO Code\s*:\s*(\w+)", line)
            if m: metadata['ddo_code'] = m.group(1)
        if "DDO Name" in line:
            m = re.search(r"DDO Name\s*:\s*(.+)", line)
            if m: metadata['ddo_name'] = m.group(1).strip()
        if "Treasury Location" in line:
            m = re.search(r"Treasury Location\s*:\s*(.+)", line)
            if m: metadata['treasury_location'] = m.group(1).strip()
        if "Bill Id" in line:
            m = re.search(r"Bill Id\s*:\s*(\w+)", line)
            if m: metadata['bill_id'] = m.group(1)
        if "Bill Date" in line:
            m = re.search(r"Bill Date\s*:\s*([\d/]+)", line)
            if m: metadata['bill_date'] = m.group(1)
            
    # If bill_type not found from explicit "Bill Type :", check header lines as subtitle
    if not metadata['bill_type'] and len(lines) >= 2:
        for idx in range(1, min(len(lines), 5)):
            candidate = lines[idx].strip()
            # If candidate line has key-value label like DDO Code : ..., skip
            if any(forbidden in candidate.lower() for forbidden in ["ddo code", "ddo name", "treasury location", "bill id", "bill date", "tan no", "pan no"]):
                continue
            candidate_clean = sanitize_bill_type(candidate)
            if candidate_clean and ":" not in candidate_clean:
                cand_lower = candidate_clean.lower()
                # Check for explicit paybill/arrear/salary keywords or candidate subtitle
                if any(kw in cand_lower for kw in ["bill", "paybill", "pay bill", "gpf", "nps", "dpf", "arrear", "salary", "bonus", "encashment", "shikshak", "ias", "ugc"]):
                    metadata['bill_type'] = candidate_clean
                    break
                elif idx == 1 and len(candidate_clean) > 3 and not candidate_clean.replace('/', '').isdigit():
                    metadata['bill_type'] = candidate_clean
                    break

    if not metadata['bill_type']:
        metadata['bill_type'] = "Paybill"
            
    return metadata

def parse_excel_fast(filepath):
    """
    Ultra-fast parsing of Excel sheets (XLS/XLSX) using Polars and Calamine,
    resolving column shifting by binding split cells to their specific column schema.
    Also extracts "Total Deduction" and "Net Salary" from the main header row.
    """
    # 1. Read raw sheet using Calamine engine in Rust (or Polars CSV reader if CSV)
    if filepath.lower().endswith(".csv"):
        try:
            df_raw = pl.read_csv(filepath, has_header=False, infer_schema_length=1000, ignore_errors=True, encoding="utf8-lossy")
        except Exception:
            try:
                import pandas as pd
                pdf = pd.read_csv(filepath, header=None, encoding="latin1", dtype=str, on_bad_lines='skip')
                df_raw = pl.from_pandas(pdf)
            except Exception:
                import pandas as pd
                pdf = pd.read_csv(filepath, header=None, encoding="cp1252", dtype=str, on_bad_lines='skip')
                df_raw = pl.from_pandas(pdf)
    else:
        df_raw = pl.read_excel(filepath, engine="calamine", has_header=False)
    
    if len(df_raw) < 4:
        raise ValueError("Sheet is too small or has no data rows.")
        
    # 2. Clean null bytes from all string columns (handles older UCS-2 XLS files)
    exprs = []
    for col in df_raw.columns:
        if df_raw[col].dtype == pl.Utf8:
            exprs.append(pl.col(col).str.replace_all("\x00", "").alias(col))
        else:
            exprs.append(pl.col(col))
    df_raw = df_raw.with_columns(exprs)
    
    # 3. Find the main header row dynamically by scanning first 15 rows
    h_row_main = None
    for r in range(min(15, len(df_raw))):
        row_vals = [str(v).strip().lower() for v in df_raw.row(r) if v is not None]
        row_text = " ".join(row_vals)
        if "employee name" in row_text or "employee code" in row_text or "designation" in row_text:
            h_row_main = r
            break
            
    if h_row_main is None:
        raise ValueError("Could not find the PayRoll header row dynamically.")
        
    # Strict schema validations to skip files other than these payroll sheets
    if df_raw.width < 25:
        raise ValueError(f"Invalid payroll schema: Column width ({df_raw.width}) is too small.")
        
    h_row_sub = h_row_main + 1
    if h_row_sub >= len(df_raw):
        raise ValueError("Invalid payroll schema: Missing subheader row.")
        
    col1_val = str(df_raw.item(h_row_main, 1) or "").strip().lower()
    if "employee name" not in col1_val:
        raise ValueError("Invalid payroll schema: Column 1 does not contain 'Employee Name'.")
        
    col2_val = str(df_raw.item(h_row_sub, 2) or "").strip().lower()
    if "basic pay" not in col2_val and "d.a." not in col2_val:
        raise ValueError("Invalid payroll schema: Column 2 does not contain expected payment subheaders ('Basic Pay'/'D.A.').")
        
    # 4. Scan all rows before h_row_main to extract metadata
    metadata = {
        'month_year': '',
        'bill_type': '',
        'ddo_code': '',
        'ddo_name': '',
        'treasury_location': '',
        'bill_id': '',
        'bill_date': '',
        'source_file': str(filepath).replace('/', '\\'),
        'source_file_name': os.path.basename(filepath)
    }
    
    for r in range(h_row_main):
        row_vals = [str(v).strip() for v in df_raw.row(r) if v is not None]
        for val in row_vals:
            if not val:
                continue
            if any(k in val for k in ["DDO Code", "Bill Id", "DDO Name"]):
                parsed = parse_metadata_string(val)
                # Merge if found values
                for k, v in parsed.items():
                    if v:
                        metadata[k] = v
                        
    # 5. Build Column Schema: Map Column Index -> List of Subheaders
    col_subheaders = {}
    h_row_sub = h_row_main + 1
    
    # Col 0: Sr No
    col_subheaders[0] = [str(df_raw.item(h_row_main, 0) or "").strip()]
    
    # Col 1: Employee info
    emp_header = str(df_raw.item(h_row_main, 1) or "").strip()
    col_subheaders[1] = [h.strip() for h in emp_header.split("\n") if h.strip()]
    
    # Cols 2 onwards: check Row (h_row_main + 1) first; if empty, fall back to Row h_row_main
    for col_idx in range(2, df_raw.width):
        cell_val = df_raw.item(h_row_sub, col_idx)
        if cell_val is None or str(cell_val).strip() == "":
            main_val = df_raw.item(h_row_main, col_idx)
            if main_val is not None and str(main_val).strip() != "":
                col_subheaders[col_idx] = [str(main_val).strip()]
            else:
                col_subheaders[col_idx] = []
        else:
            header_text = str(cell_val).strip()
            split_headers = header_text.split("/")
            sub_list = []
            for h in split_headers:
                h = h.replace("\n", "").strip()
                if h != "":
                    sub_list.append(h)
            col_subheaders[col_idx] = sub_list
            
    # Gather a flat list of safe final headers
    final_headers = []
    for col_idx in range(df_raw.width):
        for h in col_subheaders.get(col_idx, []):
            safe_h = clean_column_name(h)
            if safe_h:
                final_headers.append(safe_h)
                
    # 6. Extract data rows
    records = []
    # Slice from h_row_main + 2 to capture the PAY SCALE row
    df_data = df_raw.slice(h_row_main + 2)
    
    current_pay_scale = ""
    
    for row in df_data.iter_rows():
        row_text = " ".join(
            [str(cell).strip() for cell in row if cell is not None]
        )
        
        if not row_text.strip():
            continue
            
        # Extract PAY SCALE state if present
        if "PAY SCALE" in row_text:
            pay_scale_cell = ""
            for cell in row:
                if cell is not None and "PAY SCALE" in str(cell):
                    pay_scale_cell = str(cell).strip()
                    break
            if pay_scale_cell:
                if "GRADE PAY" in pay_scale_cell:
                    parts = pay_scale_cell.split("GRADE PAY")
                    p_scale = parts[0].replace("PAY SCALE", "").replace(":", "").strip()
                    current_pay_scale = p_scale
                else:
                    current_pay_scale = pay_scale_cell.replace("PAY SCALE", "").replace(":", "").strip()
            continue
            
        # Skip repeated headers
        if (
            "Sr No" in row_text
            or "Employee Name" in row_text
            or "Basic Pay" in row_text
            or "D.A." in row_text
            or "Grade Pay" in row_text
        ):
            continue

        # Skip Total rows
        if "Total" in row_text:
            continue
            
        rec = {}
        # Parse cell value per column to prevent shifts
        for col_idx in range(len(row)):
            # Insert PAY_SCALE exactly before Column 2 (where Basic Pay starts)
            if col_idx == 2:
                rec["PAY_SCALE"] = current_pay_scale
                
            subs = col_subheaders.get(col_idx, [])
            if not subs:
                continue
                
            cell = row[col_idx]
            cell_val = str(cell or "").strip()
            
            # Split logic
            if col_idx == 0:
                split_vals = [cell_val]
            else:
                split_vals = [v.strip() for v in cell_val.split("\n") if v.strip()]
                
            # Align and pad split values with the subheaders for this column index
            if len(split_vals) < len(subs):
                if cell_val in ["0", "0.0"]:
                    split_vals = [cell_val] * len(subs)
                else:
                    while len(split_vals) < len(subs):
                        split_vals.append("")
            elif len(split_vals) > len(subs):
                split_vals = split_vals[:len(subs)]
                
            # Map subheaders to values
            for h, val in zip(subs, split_vals):
                safe_h = clean_column_name(h)
                if safe_h:
                    rec[safe_h] = val
                    
        # Append metadata
        for k, v in metadata.items():
            rec[k] = v
            
        # Refine bill_type if generic "Paybill" or empty
        curr_bt = str(rec.get("bill_type") or "").strip()
        if curr_bt.lower() in ("paybill", "regular paybill", "pay bill", ""):
            nps_val = rec.get("NPS_Employee_Contri") or "0"
            pran_val = str(rec.get("GPF_DPF_PRAN_A_c_No") or "").strip()
            gpf_val = rec.get("GPF") or "0"
            dpf_val = rec.get("DPF") or "0"

            is_nps = False
            try:
                if float(nps_val) > 0:
                    is_nps = True
            except (ValueError, TypeError):
                pass
            if not is_nps and len(pran_val) == 12 and (pran_val.startswith("11") or pran_val.startswith("12")):
                is_nps = True

            is_gpf = False
            try:
                if float(gpf_val) > 0 or float(dpf_val) > 0:
                    is_gpf = True
            except (ValueError, TypeError):
                pass
            if not is_gpf and pran_val and pran_val != "0" and len(pran_val) != 12:
                is_gpf = True

            if is_nps:
                rec["bill_type"] = "NPS Paybill"
            elif is_gpf:
                rec["bill_type"] = "GPF Paybill"
            else:
                rec["bill_type"] = "Paybill"

        records.append(rec)
        
    return records

def _parallel_parse_helper(filepath, cancel_callback=None):
    """Worker function for ThreadPoolExecutor."""
    if cancel_callback and cancel_callback():
        return filepath, None, "Cancelled"
    try:
        if not os.path.exists(filepath) or os.path.getsize(filepath) < 100:
            return filepath, None, "File is empty or too small"
            
        records = parse_excel_fast(filepath)
        if not records:
            return filepath, None, "No payroll records could be extracted"
            
        if cancel_callback and cancel_callback():
            return filepath, None, "Cancelled"

        # Force all fields to string and strip embedded NUL bytes from legacy .xls UTF-16LE cells
        string_records = []
        for r in records:
            string_records.append({k: str(v).replace("\x00", "") for k, v in r.items()})
            
        df = pl.DataFrame(string_records)
        return filepath, df, None
    except Exception as e:
        return filepath, None, str(e)

def merge_and_save_to_sql(file_paths, progress_callback=None, cancel_callback=None, db_path=None):
    """
    Ultra-fast cleaning, parsing, and merging of payroll reports using
    Polars + Calamine, parallelized with ThreadPoolExecutor.
    Saves database to target SQLite database strictly following p5.py schema.
    """
    if cancel_callback and cancel_callback():
        raise InterruptedError("Payroll merge cancelled by user.")

    skipped_files = []
    polars_dfs = []
    total_files = len(file_paths)
    
    if progress_callback:
        progress_callback(10, f"Initializing parallel reading of {total_files} files...")
        
    # Read and parse files in parallel
    results = []
    with ThreadPoolExecutor() as executor:
        futures = {executor.submit(_parallel_parse_helper, path, cancel_callback): path for path in file_paths}
        completed = 0
        for future in as_completed(futures):
            if cancel_callback and cancel_callback():
                for f in futures:
                    f.cancel()
                raise InterruptedError("Payroll merge cancelled by user.")
            completed += 1
            path = futures[future]
            filename = os.path.basename(path)
            percent = 10 + int((completed / total_files) * 70)
            if progress_callback:
                progress_callback(percent, f"Loaded {filename} ({completed}/{total_files})...")
            try:
                results.append(future.result())
            except Exception as e:
                results.append((path, None, str(e)))
                
    for filepath, df, err in results:
        if cancel_callback and cancel_callback():
            raise InterruptedError("Payroll merge cancelled by user.")
        filename = os.path.basename(filepath)
        if err is not None:
            print(f"Skipped {filename} because of error: {err}")
            skipped_files.append(filepath)
        elif df is not None:
            polars_dfs.append(df)
            
    if not polars_dfs:
        raise ValueError("No valid payroll reports were successfully parsed.")
        
    if cancel_callback and cancel_callback():
        raise InterruptedError("Payroll merge cancelled by user.")

    if progress_callback:
        progress_callback(85, "Merging datasets dynamically with Polars...")
        
    # Diagonal merge to align allowance/deduction columns dynamically by name
    merged_df = pl.concat(polars_dfs, how="diagonal")
    # Deduplicate exact duplicate rows across all columns to prevent inflation from repeated file selections
    merged_df = merged_df.unique()
    
    if cancel_callback and cancel_callback():
        raise InterruptedError("Payroll merge cancelled by user.")

    if progress_callback:
        progress_callback(90, "Writing structured dataset to database...")
        
    # Write to SQLite in a batch transaction
    target_db = os.path.abspath(db_path) if db_path else DB_NAME
    os.makedirs(os.path.dirname(target_db), exist_ok=True)
    if os.path.exists(target_db):
        try:
            os.remove(target_db)
        except Exception:
            pass
            
    conn = sqlite3.connect(target_db, timeout=30.0)
    cursor = conn.cursor()
    
    cols = merged_df.columns
    cols_sql = ", ".join([f'"{c}" TEXT' for c in cols])
    cursor.execute(f"CREATE TABLE {TABLE_NAME} (id INTEGER PRIMARY KEY AUTOINCREMENT, {cols_sql})")
    
    # Batch insertion
    filled_df = merged_df.fill_null("")
    rows_to_insert = filled_df.rows()
    
    placeholders = ", ".join(["?"] * len(cols))
    insert_query = f"INSERT INTO {TABLE_NAME} ({', '.join([f'"{c}"' for c in cols])}) VALUES ({placeholders})"
    
    cursor.execute("BEGIN TRANSACTION")
    cursor.executemany(insert_query, rows_to_insert)
    conn.commit()

    # Indexes used by the employee / bank-account / designation drilldowns.
    # Building them once after the bulk insert is far cheaper than the full
    # table scans these screens would otherwise run on every open.
    lowered_cols = {str(c).lower(): c for c in cols}
    index_specs = [
        ("idx_payroll_employee", ["Employee_Code"]),
        ("idx_payroll_bank_account", ["Bank_A_c_No"]),
        ("idx_payroll_designation", ["Designation"]),
        ("idx_payroll_ddo", ["ddo_code"]),
    ]
    for idx_name, wanted_cols in index_specs:
        real_cols = [lowered_cols[c.lower()] for c in wanted_cols if c.lower() in lowered_cols]
        if not real_cols:
            continue
        cols_expr = ", ".join(f'"{c}"' for c in real_cols)
        try:
            cursor.execute(f'CREATE INDEX IF NOT EXISTS {idx_name} ON {TABLE_NAME} ({cols_expr})')
        except Exception:
            pass
    conn.commit()
    conn.close()
    
    ensure_classified_payroll_bill_types(target_db)
    
    total_rows = len(rows_to_insert)
    preview_df = merged_df.head(100).to_pandas()
    
    global _PAYROLL_DF_CACHE, _PAYROLL_DF_CACHES
    _PAYROLL_DF_CACHES[os.path.normcase(target_db)] = {
        "df": merged_df,
        "mtime": os.path.getmtime(target_db) if os.path.exists(target_db) else 0,
    }
    _PAYROLL_DF_CACHE = merged_df

    if progress_callback:
        progress_callback(100, "Done!")
        
    return total_rows, preview_df, skipped_files
