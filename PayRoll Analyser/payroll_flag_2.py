# -*- coding: utf-8 -*-
import sqlite3
import polars as pl
import os
import re
import payroll_settings_manager

def parse_row_pay_scale(row):
    """
    Parses Basic_Pay and PAY_SCALE from a row dictionary.
    Returns (is_flagged, reason_string)
    """
    basic_raw = str(row.get("Basic_Pay") or "").replace(",", "").strip()
    pay_scale_raw = str(row.get("PAY_SCALE") or "").strip()
    
    # Check for missing values
    if not basic_raw or not pay_scale_raw or pay_scale_raw.lower() == "none":
        return True, "Missing/Invalid Pay Scale or Basic Pay"
        
    try:
        basic_num = float(basic_raw)
    except ValueError:
        return True, f"Invalid Basic Pay format ({basic_raw})"
        
    if basic_num <= 0:
        return True, "Basic Pay is 0 or invalid"
        
    # Extract numbers from pay scale (e.g. "118500 - 214100" or "22100-70000")
    # Clean commas in pay scale string first
    cleaned_ps = pay_scale_raw.replace(",", "")
    nums = re.findall(r'\d+', cleaned_ps)
    
    if len(nums) < 2:
        return True, f"Invalid Pay Scale format ({pay_scale_raw})"
        
    try:
        min_pay = float(nums[0])
        max_pay = float(nums[1])
    except ValueError:
        return True, f"Invalid Pay Scale limits ({pay_scale_raw})"
        
    if min_pay > max_pay:
        min_pay, max_pay = max_pay, min_pay
        
    if basic_num > max_pay:
        return True, f"Basic Pay above Pay Scale (₹{basic_num:,.0f} > ₹{max_pay:,.0f})"
        
    return False, ""

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

def run_analysis(db_path, table_name):
    """
    High Basic Pay flag analysis.
    Checks if Basic_Pay is outside the range defined in PAY_SCALE for each row.
    Groups results by Employee Code and sorts by Bill Date.
    """
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}
        
    conn = sqlite3.connect(db_path, timeout=30.0)
    try:
        df = pl.read_database(f"SELECT * FROM {table_name}", connection=conn)
    except Exception as e:
        conn.close()
        return {"error": f"Failed to load database: {e}"}
    conn.close()
    
    if df.is_empty():
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": None,
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }
        
    # Load settings
    bill_types_str = payroll_settings_manager.get_setting("flag_2", "bill_types")
    if not bill_types_str or str(bill_types_str).lower().strip() in ["default"]:
        df_filtered = df.filter(
            pl.col("bill_type").map_elements(is_default_payroll_bill_type, return_dtype=pl.Boolean)
        )
    elif str(bill_types_str).lower().strip() == "all":
        df_filtered = df
    else:
        bill_types = [x.strip() for x in str(bill_types_str).split(",") if x.strip()]
        if bill_types and "all" not in [x.lower() for x in bill_types]:
            df_filtered = df.filter(
                pl.col("bill_type").map_elements(
                    lambda bt: payroll_settings_manager.matches_payroll_bill_type(bt, bill_types),
                    return_dtype=pl.Boolean
                )
            )
        else:
            df_filtered = df
        
    if df_filtered.is_empty():
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": None,
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }
        
    # 2. Evaluate each row for Basic Pay vs Pay Scale
    rows = df_filtered.to_dicts()
    flagged_indices = []
    reasons = []
    
    for idx, row in enumerate(rows):
        is_flagged, reason = parse_row_pay_scale(row)
        if is_flagged:
            flagged_indices.append(idx)
            reasons.append(reason)
            
    if not flagged_indices:
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": None,
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }
        
    # Filter only flagged rows
    df_flagged = df_filtered[flagged_indices]
    df_flagged = df_flagged.with_columns(pl.Series("Flagged_Reason", reasons))
    
    # 3. Parse date for chronological sorting
    df_flagged = df_flagged.with_columns(
        pl.col("bill_date").str.strptime(pl.Date, format="%d/%m/%Y", strict=False).alias("bill_date_parsed")
    )
    
    # Sort: Group by Employee_Code, sort by bill_date_parsed
    df_flagged = df_flagged.sort(["Employee_Code", "bill_date_parsed"])
    
    total_cases = len(df_flagged)
    unique_codes = df_flagged["Employee_Code"].n_unique()
    unique_names = df_flagged["Employee_Name"].n_unique()
    
    # 4. Drop helper column
    df_final = df_flagged.drop(["bill_date_parsed"])
    
    # Reorder columns to place Flagged_Reason at the beginning for visibility
    all_cols = df_final.columns
    if "Flagged_Reason" in all_cols:
        all_cols.remove("Flagged_Reason")
        df_final = df_final.select(["Flagged_Reason"] + all_cols)
        
    return {
        "flagged_df": df_final,
        "detail_df": None,
        "total_cases": total_cases,
        "unique_codes": unique_codes,
        "unique_names": unique_names
    }
