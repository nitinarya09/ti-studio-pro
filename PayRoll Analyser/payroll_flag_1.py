# -*- coding: utf-8 -*-
import sqlite3
import polars as pl
import os
import payroll_settings_manager

def clean_numeric_col(col_name):
    """Clean comma separator and strip text, then cast to Float64 in Polars."""
    return (
        pl.col(col_name)
        .str.replace_all(",", "")
        .str.strip_chars()
        .cast(pl.Float64, strict=False)
        .fill_null(0.0)
    )

def make_reason(excess_da, excess_hra, da, basic, hra, da_rate, hra_rate):
    reasons = []
    if excess_da:
        da_pct = (da / basic * 100.0) if basic > 0 else 0.0
        reasons.append(f"Excess DA ({da_pct:.1f}% > {da_rate*100.0:.1f}%)")
    if excess_hra:
        hra_pct = (hra / basic * 100.0) if basic > 0 else 0.0
        reasons.append(f"Excess HRA ({hra_pct:.1f}% > {hra_rate*100.0:.1f}%)")
    return " & ".join(reasons)

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

def run_analysis(db_path, table_name):
    """
    Excess DA/HRA flag analysis.
    Filters by Bill Type and flags where:
      - DA > Basic Pay * DA Rate (default 55%)
      - HRA > Basic Pay * HRA Rate (default 10%)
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
    bill_types_str = payroll_settings_manager.get_setting("flag_1", "bill_types")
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
    
    default_da_rate = float(payroll_settings_manager.get_setting("flag_1", "da_rate")) / 100.0
    default_hra_rate = float(payroll_settings_manager.get_setting("flag_1", "hra_rate")) / 100.0
    try:
        ias_hra_rate = float(payroll_settings_manager.get_setting("flag_1", "ias_hra_rate")) / 100.0
    except (ValueError, TypeError):
        ias_hra_rate = 0.20

    try:
        gp_da_rate = float(payroll_settings_manager.get_setting("flag_1", "gp_da_rate")) / 100.0
    except (ValueError, TypeError):
        gp_da_rate = 2.57

    try:
        gp_hra_rate = float(payroll_settings_manager.get_setting("flag_1", "gp_hra_rate")) / 100.0
    except (ValueError, TypeError):
        gp_hra_rate = 0.10

    if df_filtered.is_empty():
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": None,
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }
        
    # Evaluate rows for Excess DA / HRA with row-specific thresholds
    rows = df_filtered.to_dicts()
    flagged_indices = []
    reasons = []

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

    for idx, row in enumerate(rows):
        basic_num = clean_float(row.get("Basic_Pay"))
        da_num = clean_float(row.get("DA"))
        hra_num = clean_float(row.get("HRA"))

        # Grade Pay check
        grade_pay_val = row.get("GRADE_PAY") or row.get("Grade_Pay") or row.get("Grade Pay") or row.get("grade_pay")
        grade_pay_num = clean_float(grade_pay_val)

        # Determine effective rates for this row
        eff_da_rate = default_da_rate
        eff_hra_rate = default_hra_rate

        # IAS Paybill exception
        bt_lower = str(row.get("bill_type") or "").strip().lower()
        if bt_lower in ["ias-gpf paybill", "ias-nps paybill"]:
            eff_hra_rate = ias_hra_rate

        # Grade Pay presence exception
        if grade_pay_num > 0:
            eff_da_rate = gp_da_rate
            eff_hra_rate = gp_hra_rate

        is_da_excess = False
        is_hra_excess = False

        if basic_num > 0:
            if da_num > basic_num * eff_da_rate:
                is_da_excess = True
            if hra_num > basic_num * eff_hra_rate:
                is_hra_excess = True

        if is_da_excess or is_hra_excess:
            flagged_indices.append(idx)
            row_reasons = []
            if is_da_excess:
                da_pct = (da_num / basic_num) * 100.0
                row_reasons.append(f"Excess DA ({da_pct:.1f}% > {eff_da_rate * 100.0:.1f}%)")
            if is_hra_excess:
                hra_pct = (hra_num / basic_num) * 100.0
                row_reasons.append(f"Excess HRA ({hra_pct:.1f}% > {eff_hra_rate * 100.0:.1f}%)")
            reasons.append(" & ".join(row_reasons))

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

    # Parse date for chronological sorting
    df_flagged = df_flagged.with_columns(
        pl.col("bill_date").str.strptime(pl.Date, format="%d/%m/%Y", strict=False).alias("bill_date_parsed")
    )
    
    # Sort: Group by Employee_Code, sort by bill_date_parsed
    df_flagged = df_flagged.sort(["Employee_Code", "bill_date_parsed"])
    
    # Calculate stats before dropping helper columns
    total_cases = len(df_flagged)
    unique_codes = df_flagged["Employee_Code"].n_unique()
    unique_names = df_flagged["Employee_Name"].n_unique()
    
    # 6. Drop helper columns
    cols_to_drop = [c for c in ["bill_date_parsed"] if c in df_flagged.columns]
    df_final = df_flagged.drop(cols_to_drop)
    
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
