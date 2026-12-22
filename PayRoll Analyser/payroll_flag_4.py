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
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12
}

def extract_financial_year(month_year_val, bill_date_val):
    """
    Determines the Financial Year string (e.g. '2024-2025') from month_year or bill_date.
    April to December -> YYYY-(YYYY+1)
    January to March -> (YYYY-1)-YYYY
    """
    s = str(month_year_val or "").strip()
    month, year = None, None
    
    if s:
        # Match "April 2025", "Feb 2025", etc.
        m_name = re.search(r'([a-zA-Z]+)\s*[\/\-]?\s*(20\d{2})', s)
        if m_name:
            m_str = m_name.group(1).lower()
            if m_str in MONTH_NAME_MAP:
                month = MONTH_NAME_MAP[m_str]
                year = int(m_name.group(2))
        
        if month is None or year is None:
            # Match MM/YYYY or MM-YYYY
            m1 = re.search(r'^(0?[1-9]|1[0-2])[\/\-](20\d{2})$', s)
            if m1:
                month = int(m1.group(1))
                year = int(m1.group(2))
            else:
                # Match YYYY/MM or YYYY-MM
                m2 = re.search(r'^(20\d{2})[\/\-](0?[1-9]|1[0-2])$', s)
                if m2:
                    year = int(m2.group(1))
                    month = int(m2.group(2))
                else:
                    # Match YYYYMM (e.g. 202504)
                    m3 = re.search(r'^(20\d{2})(0[1-9]|1[0-2])$', s)
                    if m3:
                        year = int(m3.group(1))
                        month = int(m3.group(2))

    # Fallback to bill_date (e.g. "15/04/2024" or "2024-04-15")
    if (month is None or year is None) and bill_date_val:
        b_str = str(bill_date_val).strip()
        m_b1 = re.search(r'\d{1,2}[\/\-](0?[1-9]|1[0-2])[\/\-](20\d{2})', b_str)
        if m_b1:
            month = int(m_b1.group(2))
            year = int(m_b1.group(3))
        else:
            m_b2 = re.search(r'(20\d{2})[\/\-](0?[1-9]|1[0-2])[\/\-]\d{1,2}', b_str)
            if m_b2:
                year = int(m_b2.group(1))
                month = int(m_b2.group(2))

    if month is not None and year is not None:
        if month >= 4:
            return f"{year}-{year + 1}"
        else:
            return f"{year - 1}-{year}"
            
    return "Unknown FY"

def calculate_due_income_tax(net_taxable):
    """
    Calculates due income tax based on specified tax slabs:
    - <= 12,75,000: 0
    - 12,00,000 to 12,60,000: (net_taxable - 12,00,000)
    - 12,60,001 to 16,00,000: 60,000 + 15% of (net_taxable - 12,00,000)
    - 16,00,001 to 20,00,000: 1,20,000 + 20% of (net_taxable - 16,00,000)
    - 20,00,001 to 24,00,000: 2,00,000 + 25% of (net_taxable - 20,00,000)
    - Above 24,00,000: 3,00,000 + 30% of (net_taxable - 24,00,000)
    """
    if net_taxable <= 1275000.0:
        return 0.0
    elif 1200000.0 <= net_taxable <= 1260000.0:
        return net_taxable - 1200000.0
    elif 1260000.0 < net_taxable <= 1600000.0:
        return 60000.0 + 0.15 * (net_taxable - 1200000.0)
    elif 1600000.0 < net_taxable <= 2000000.0:
        return 120000.0 + 0.20 * (net_taxable - 1600000.0)
    elif 2000000.0 < net_taxable <= 2400000.0:
        return 200000.0 + 0.25 * (net_taxable - 2000000.0)
    else: # net_taxable > 24,00,000
        return 300000.0 + 0.30 * (net_taxable - 2400000.0)

def is_default_payroll_bill_type(bt):
    return payroll_settings_manager.is_default_payroll_bill_type(bt)

is_default_flag4_bill_type = is_default_payroll_bill_type

def run_analysis(db_path, table_name, custom_params=None):
    """
    Income Tax - TDS flag analysis (Check 13).
    Groups by Employee Code and Financial Year.
    Calculates Net Taxable Income = Sum(Gross Salary) - Sum(HRR).
    If Net Taxable Income > threshold (default ₹12,75,000), computes Due Income Tax via slab formula.
    Flags employees whose actual Income Tax deducted is < 90% of Due Income Tax.
    """
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}
        
    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None:
        return {"error": "Failed to load database."}
    
    if df.is_empty():
        return {
            "flagged_df": pl.DataFrame(),
            "detail_df": pl.DataFrame(),
            "total_cases": 0,
            "unique_codes": 0,
            "unique_names": 0
        }

    # Load settings from custom_params or persistent storage (flag_102)
    taxable_threshold = 1275000.0
    tds_percent = 90.0
    if custom_params and "taxable_threshold" in custom_params:
        try:
            taxable_threshold = float(custom_params["taxable_threshold"])
        except (ValueError, TypeError):
            taxable_threshold = 1275000.0
    else:
        try:
            s_val = payroll_settings_manager.get_setting("flag_102", "taxable_threshold")
            if s_val is not None:
                taxable_threshold = float(s_val)
        except (ValueError, TypeError):
            taxable_threshold = 1275000.0

    if custom_params and "tds_percent" in custom_params:
        try:
            tds_percent = float(custom_params["tds_percent"])
        except (ValueError, TypeError):
            tds_percent = 90.0
    else:
        try:
            s_val = payroll_settings_manager.get_setting("flag_102", "tds_percent")
            if s_val is not None:
                tds_percent = float(s_val)
        except (ValueError, TypeError):
            tds_percent = 90.0

    bill_types_str = None
    if custom_params and "bill_types" in custom_params:
        bill_types_str = custom_params["bill_types"]
    else:
        bill_types_str = payroll_settings_manager.get_setting("flag_102", "bill_types")

    if not bill_types_str or str(bill_types_str).lower().strip() in ["default"]:
        if "bill_type" in df.columns:
            df_filtered = df.filter(
                pl.col("bill_type").map_elements(is_default_flag4_bill_type, return_dtype=pl.Boolean)
            )
        else:
            df_filtered = df
    elif str(bill_types_str).lower().strip() == "all":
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

    # Convert to dicts and assign financial_year to each row
    rows = df_filtered.to_dicts()
    for row in rows:
        row["_fy"] = extract_financial_year(row.get("month_year"), row.get("bill_date"))

    # Group rows by (Employee_Code, _fy)
    groups = {}
    for idx, row in enumerate(rows):
        emp_code = str(row.get("Employee_Code") or "").strip()
        fy = row.get("_fy") or "Unknown FY"
        key = (emp_code, fy)
        if key not in groups:
            groups[key] = []
        groups[key].append(idx)

    # Evaluate each (Employee_Code, FY) group
    flagged_indices = []
    reason_map = {} # idx -> reason

    rate_factor = tds_percent / 100.0

    for (emp_code, fy), idx_list in groups.items():
        sum_gross = sum(clean_float(rows[i].get("Gross_Salary")) for i in idx_list)
        sum_hrr = sum(clean_float(rows[i].get("HRR")) for i in idx_list)
        net_taxable = sum_gross - sum_hrr
        sum_tax = sum(clean_float(rows[i].get("Income_Tax")) for i in idx_list)

        if net_taxable > taxable_threshold:
            due_tax = calculate_due_income_tax(net_taxable)
            required_tax = due_tax * rate_factor

            if sum_tax < required_tax:
                reason = (
                    f"Shortfall in TDS Deduction for FY {fy}: "
                    f"Deducted ₹{sum_tax:,.0f} < {tds_percent:.0f}% of Due Tax ₹{due_tax:,.0f} "
                    f"(Net Taxable: ₹{net_taxable:,.0f})"
                )
                for i in idx_list:
                    flagged_indices.append(i)
                    reason_map[i] = reason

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
        "flag_num": 102,
        "uc_code": "Check 13",
        "title": "Check 13: Income Tax TDS Compliance",
        "flagged_df": df_final,
        "detail_df": df_final,
        "total_cases": total_cases,
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "MEDIUM / REVIEW"
    }
