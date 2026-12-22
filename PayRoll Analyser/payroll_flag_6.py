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

MONTH_NAME_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "june": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12
}

def parse_sort_date(month_year_val, bill_date_val):
    """
    Returns a sortable tuple (year, month, day) from month_year or bill_date.
    """
    s = str(month_year_val or "").strip()
    year, month, day = 1900, 1, 1

    if s:
        # Match "April 2025", "Feb 2025"
        m_name = re.search(r'([a-zA-Z]+)\s*[\/\-]?\s*(20\d{2})', s)
        if m_name:
            m_str = m_name.group(1).lower()
            if m_str in MONTH_NAME_MAP:
                return (int(m_name.group(2)), MONTH_NAME_MAP[m_str], 1)
                
        # Match MM/YYYY or MM-YYYY
        m1 = re.search(r'^(0?[1-9]|1[0-2])[\/\-](20\d{2})$', s)
        if m1:
            return (int(m1.group(2)), int(m1.group(1)), 1)

        # Match YYYY/MM or YYYY-MM
        m2 = re.search(r'^(20\d{2})[\/\-](0?[1-9]|1[0-2])$', s)
        if m2:
            return (int(m2.group(1)), int(m2.group(2)), 1)

        # Match YYYYMM (e.g. 202504)
        m3 = re.search(r'^(20\d{2})(0[1-9]|1[0-2])$', s)
        if m3:
            return (int(m3.group(1)), int(m3.group(2)), 1)

    # Fallback to bill_date (e.g. "17/04/2025")
    if bill_date_val:
        b_str = str(bill_date_val).strip()
        m_b1 = re.search(r'(\d{1,2})[\/\-](0?[1-9]|1[0-2])[\/\-](20\d{2})', b_str)
        if m_b1:
            return (int(m_b1.group(3)), int(m_b1.group(2)), int(m_b1.group(1)))
        else:
            m_b2 = re.search(r'(20\d{2})[\/\-](0?[1-9]|1[0-2])[\/\-](\d{1,2})', b_str)
            if m_b2:
                return (int(m_b2.group(1)), int(m_b2.group(2)), int(m_b2.group(3)))

    return (year, month, day)

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

def run_analysis(db_path, table_name):
    """
    Disproportionate Increase in Basic Pay flag analysis.
    Groups records by Employee Code and sorts by MONTH_YEAR / Bill Date.
    Compares basic pay values in chronological order.
    Flags entire employee group if basic pay increases by more than max_increase_pct (default 10%).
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
    bill_types_str = payroll_settings_manager.get_setting("flag_6", "bill_types")
    try:
        max_increase_pct = float(payroll_settings_manager.get_setting("flag_6", "max_increase_pct"))
    except (ValueError, TypeError):
        max_increase_pct = 10.0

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

    # Convert to dict rows and parse sort date
    rows = df_filtered.to_dicts()
    for idx, row in enumerate(rows):
        row["_idx"] = idx
        row["_sort_date"] = parse_sort_date(row.get("month_year"), row.get("bill_date"))

    # Group by Employee_Code
    groups = {}
    for row in rows:
        emp_code = str(row.get("Employee_Code") or "").strip()
        if emp_code not in groups:
            groups[emp_code] = []
        groups[emp_code].append(row)

    flagged_indices = []
    reason_map = {}

    for emp_code, emp_rows in groups.items():
        # Sort employee records chronologically
        sorted_emp_rows = sorted(emp_rows, key=lambda r: r["_sort_date"])

        prev_basic = None
        prev_period = None
        jump_events = []

        for r in sorted_emp_rows:
            curr_basic = clean_float(r.get("Basic_Pay"))
            curr_period = str(r.get("month_year") or r.get("bill_date") or "").strip()

            if prev_basic is not None and prev_basic > 0 and curr_basic > 0:
                allowed_max = prev_basic * (1.0 + max_increase_pct / 100.0)
                if curr_basic > allowed_max:
                    pct_increase = ((curr_basic - prev_basic) / prev_basic) * 100.0
                    jump_events.append(
                        f"Basic Pay jump from ₹{prev_basic:,.0f} ({prev_period}) to ₹{curr_basic:,.0f} ({curr_period}) "
                        f"[+{pct_increase:.1f}% > +{max_increase_pct:g}% limit]"
                    )

            prev_basic = curr_basic
            prev_period = curr_period

        # If any sharp jump occurred, flag the WHOLE group for this employee!
        if jump_events:
            combined_reason = f"Disproportionate Basic Pay Increase: {'; '.join(jump_events)}"
            for r in sorted_emp_rows:
                idx = r["_idx"]
                flagged_indices.append(idx)
                reason_map[idx] = combined_reason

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
    reasons = [reason_map[i] for i in flagged_indices]
    df_flagged = df_flagged.with_columns(pl.Series("Flagged_Reason", reasons))

    # Parse bill_date for final chronological sorting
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
