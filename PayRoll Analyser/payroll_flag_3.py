# -*- coding: utf-8 -*-
import sqlite3
import polars as pl
import os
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

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

is_default_flag3_bill_type = is_default_payroll_bill_type

def run_analysis(db_path, table_name, custom_params=None):
    """
    Minimum GPF / DPF flag analysis (Check 12).
    1. Flags records where deductions are present in BOTH GPF and DPF columns.
    2. Flags records where GPF/DPF contribution is less than gpf_rate % (default 6%) of (Basic_Pay + DA).
    Groups results by Employee Code and sorts by Bill Date.
    """
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}
        
    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None or df.is_empty():
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": pl.DataFrame(),
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }
        
    # Load settings from custom_params or persistent storage (flag_101)
    gpf_rate = 6.0
    if custom_params and "gpf_rate" in custom_params:
        try:
            gpf_rate = float(custom_params["gpf_rate"])
        except (ValueError, TypeError):
            gpf_rate = 6.0
    else:
        try:
            s_val = payroll_settings_manager.get_setting("flag_101", "gpf_rate")
            if s_val is not None:
                gpf_rate = float(s_val)
        except (ValueError, TypeError):
            gpf_rate = 6.0

    bill_types_str = None
    if custom_params and "bill_types" in custom_params:
        bill_types_str = custom_params["bill_types"]
    else:
        bill_types_str = payroll_settings_manager.get_setting("flag_101", "bill_types")

    if not bill_types_str or str(bill_types_str).lower().strip() in ["default", "all"]:
        # Filter by default matching bill types
        if "bill_type" in df.columns:
            df_filtered = df.filter(
                pl.col("bill_type").map_elements(is_default_flag3_bill_type, return_dtype=pl.Boolean)
            )
        else:
            df_filtered = df
    else:
        bill_types = [x.strip() for x in str(bill_types_str).split(",") if x.strip()]
        if bill_types and "bill_type" in df.columns and "all" not in [x.lower() for x in bill_types]:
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

    # Evaluate rows for GPF/DPF compliance
    rows = df_filtered.to_dicts()
    flagged_indices = []
    reasons = []

    rate_factor = gpf_rate / 100.0

    for idx, row in enumerate(rows):
        basic_num = clean_float(row.get("Basic_Pay"))
        da_num = clean_float(row.get("DA"))
        gpf_num = clean_float(row.get("GPF"))
        dpf_num = clean_float(row.get("DPF"))
        ais_gpf_num = clean_float(row.get("AIS_GPF"))

        active_cols = []
        if gpf_num > 0:
            active_cols.append(f"GPF: ₹{gpf_num:,.0f}")
        if dpf_num > 0:
            active_cols.append(f"DPF: ₹{dpf_num:,.0f}")
        if ais_gpf_num > 0:
            active_cols.append(f"AIS_GPF: ₹{ais_gpf_num:,.0f}")

        # Condition 1: Values present in multiple contribution columns (GPF, DPF, AIS_GPF)
        if len(active_cols) > 1:
            flagged_indices.append(idx)
            reasons.append(
                f"Multiple contribution anomaly: Values present in multiple columns ({', '.join(active_cols)})"
            )
        else:
            contrib_num = gpf_num + dpf_num + ais_gpf_num
            col_name = "GPF" if gpf_num > 0 else ("DPF" if dpf_num > 0 else ("AIS_GPF" if ais_gpf_num > 0 else "GPF/DPF/AIS_GPF"))
            basic_plus_da = basic_num + da_num
            if basic_plus_da > 0:
                required_contrib = basic_plus_da * rate_factor
                if contrib_num < required_contrib:
                    flagged_indices.append(idx)
                    reasons.append(
                        f"{col_name} Contribution below {gpf_rate:.1f}% of (Basic + DA) (₹{contrib_num:,.0f} < ₹{required_contrib:,.0f})"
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

    # Safe sorting
    if "bill_date" in df_flagged.columns:
        df_flagged = df_flagged.with_columns(
            pl.col("bill_date").cast(pl.Utf8).str.strptime(pl.Date, format="%d/%m/%Y", strict=False).alias("bill_date_parsed")
        )
        sort_cols = ["Employee_Code", "bill_date_parsed"] if "Employee_Code" in df_flagged.columns else ["bill_date_parsed"]
        df_flagged = df_flagged.sort(sort_cols).drop(["bill_date_parsed"])
    elif "Employee_Code" in df_flagged.columns:
        df_flagged = df_flagged.sort(["Employee_Code"])

    total_cases = len(df_flagged)
    unique_codes = df_flagged["Employee_Code"].n_unique() if "Employee_Code" in df_flagged.columns else total_cases
    unique_names = df_flagged["Employee_Name"].n_unique() if "Employee_Name" in df_flagged.columns else total_cases

    # Standardize Bill_Type and Source_File column names
    rename_map = {}
    if "bill_type" in df_flagged.columns:
        rename_map["bill_type"] = "Bill_Type"
    if "source_file" in df_flagged.columns:
        rename_map["source_file"] = "Source_File"
    if rename_map:
        df_flagged = df_flagged.rename(rename_map)

    # Reorder columns to place Flagged_Reason at the beginning
    all_cols = df_flagged.columns
    if "Flagged_Reason" in all_cols:
        all_cols.remove("Flagged_Reason")
        df_final = df_flagged.select(["Flagged_Reason"] + all_cols)
    else:
        df_final = df_flagged

    return {
        "flag_num": 101,
        "uc_code": "Check 12",
        "title": "Check 12: Minimum GPF Deduction Compliance (6%)",
        "flagged_df": df_final,
        "detail_df": df_final,
        "total_cases": total_cases,
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "LOW / REVIEW"
    }
