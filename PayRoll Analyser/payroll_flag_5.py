# -*- coding: utf-8 -*-
import sqlite3
import polars as pl
import os
import re
import payroll_settings_manager

def clean_float(val):
    if val is None:
        return 0.0
    s = str(val).replace(",", "").strip()
    if not s or s.lower() == "none":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0

def parse_max_pay_scale(pay_scale_val):
    """
    Parses the last range (maximum boundary) from the PAY_SCALE string.
    Example: "100 - 1000" -> 1000.0, "15500 - 49000" -> 49000.0
    """
    s = str(pay_scale_val or "").replace(",", "").strip()
    if not s or s.lower() == "none":
        return None
        
    nums = re.findall(r'\d+', s)
    if not nums:
        return None
        
    try:
        parsed_nums = [float(n) for n in nums]
        return max(parsed_nums)
    except ValueError:
        return None

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

def run_analysis(db_path, table_name):
    """
    Abnormally High Salary Payment flag analysis.
    Checks if Gross Salary is more than multiplier * (max of Pay Scale column).
    Default multiplier = 2.0 (Double).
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
    bill_types_str = payroll_settings_manager.get_setting("flag_5", "bill_types")
    try:
        multiplier = float(payroll_settings_manager.get_setting("flag_5", "multiplier"))
    except (ValueError, TypeError):
        multiplier = 2.0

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

    # Evaluate rows for Abnormally High Salary Payment
    rows = df_filtered.to_dicts()
    flagged_indices = []
    reasons = []

    for idx, row in enumerate(rows):
        gross_num = clean_float(row.get("Gross_Salary"))
        max_pay = parse_max_pay_scale(row.get("PAY_SCALE"))

        if gross_num > 0 and max_pay is not None and max_pay > 0:
            limit = max_pay * multiplier
            if gross_num > limit:
                flagged_indices.append(idx)
                reasons.append(
                    f"Abnormally High Gross Salary (₹{gross_num:,.0f} > {multiplier:g}x Max Pay Scale ₹{max_pay:,.0f} [Limit: ₹{limit:,.0f}])"
                )

    if not flagged_indices:
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": None,
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }

    # Filter flagged rows
    df_flagged = df_filtered[flagged_indices]
    df_flagged = df_flagged.with_columns(pl.Series("Flagged_Reason", reasons))

    # Parse bill_date for chronological sorting
    df_flagged = df_flagged.with_columns(
        pl.col("bill_date").str.strptime(pl.Date, format="%d/%m/%Y", strict=False).alias("bill_date_parsed")
    )

    # Sort: Group by Employee_Code, sort by bill_date_parsed
    df_flagged = df_flagged.sort(["Employee_Code", "bill_date_parsed"])

    total_cases = len(df_flagged)
    unique_codes = df_flagged["Employee_Code"].n_unique()
    unique_names = df_flagged["Employee_Name"].n_unique()

    # Drop helper column
    df_final = df_flagged.drop(["bill_date_parsed"])

    # Reorder columns to place Flagged_Reason at the beginning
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
