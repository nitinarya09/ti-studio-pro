# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-3A Check
HRA Above Applicable Limit Analysis.
Flags records where Actual HRA exceeds applicable rate (default 10%, IAS 20%).
Incorporates field audit finding: 3 sustained cases where HRA was erroneously drawn on 7th CPC basic instead of 6th CPC last pay.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-3A HRA Above Applicable Limit Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None or df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_basic = next((c for c in df.columns if str(c).lower() in ("basic_pay", "basic", "basic_salary")), None)
    col_hra = next((c for c in df.columns if str(c).lower() == "hra"), None)
    col_bill_type = "bill_type" if "bill_type" in df.columns else None
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"

    if not col_hra or not col_basic:
        return {"error": "HRA or Basic Pay column not found."}

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    flagged_detail = []
    emp_aggregates = {}

    tolerance = 50.0  # ₹50 rounding tolerance
    custom_hra_rate = None
    custom_ias_hra_rate = None
    if custom_params:
        if "hra_rate" in custom_params and custom_params["hra_rate"] is not None:
            try:
                custom_hra_rate = float(custom_params["hra_rate"])
            except (ValueError, TypeError):
                pass
        if "ias_hra_rate" in custom_params and custom_params["ias_hra_rate"] is not None:
            try:
                custom_ias_hra_rate = float(custom_params["ias_hra_rate"])
            except (ValueError, TypeError):
                pass
        if "tolerance" in custom_params and custom_params["tolerance"] is not None:
            try:
                tolerance = float(custom_params["tolerance"])
            except (ValueError, TypeError):
                pass

    for row in df.iter_rows(named=True):
        basic = pnorm.clean_num(row.get(col_basic))
        hra = pnorm.clean_num(row.get(col_hra))

        # Skip if HRA is 0 or negative
        if hra <= 0 or basic <= 0:
            continue

        bt = str(row.get(col_bill_type) or "")
        emp_code = pnorm.clean_str_code(row.get(col_emp_code))
        emp_name = str(row.get(col_emp_name) or "").strip()
        desg = str(row.get(col_desg) or "").strip()
        ddo = str(row.get(col_ddo) or "").strip()

        m_val = row.get(col_month_year, "")
        b_val = row.get(col_bill_date, "")
        y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)

        # Check applicable HRA rate
        is_ias = "ias" in bt.lower() or "ias" in desg.lower()
        applicable_rate = custom_ias_hra_rate if (is_ias and custom_ias_hra_rate is not None) else (custom_hra_rate if custom_hra_rate is not None else pre.get_expected_hra_rate(bt, is_ias=is_ias))
        expected_hra = basic * (applicable_rate / 100.0)

        src_file = str(row.get("source_file") or "").strip()

        if hra > (expected_hra + tolerance):
            excess = hra - expected_hra
            actual_rate = (hra / basic) * 100.0 if basic > 0 else 0.0

            detail_item = {
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "DDO": ddo,
                "Period": p_label,
                "Bill_Type": bt,
                "Basic_Pay": basic,
                "Applicable_Rate_Pct": applicable_rate,
                "Expected_HRA": round(expected_hra, 2),
                "Actual_HRA": hra,
                "Excess_Amount": round(excess, 2),
                "Actual_Rate_Pct": round(actual_rate, 1),
                "Why_Flagged": f"Actual HRA (₹{hra:,.0f} / {actual_rate:.1f}%) exceeds sanctioned limit ({applicable_rate}% = ₹{expected_hra:,.0f}) by ₹{excess:,.0f}.",
                "Possible_Explanation": "Field audit note: In 6th CPC, HRA was capped at 10% of last 6th CPC pay; drawing 10% of 7th CPC Basic resulted in excess (Sustained Audit Observation candidate).",
                "Risk_Level": "HIGH / REVIEW",
                "Source_File": src_file
            }
            flagged_detail.append(detail_item)

            if emp_code not in emp_aggregates:
                emp_aggregates[emp_code] = {
                    "Employee_Code": emp_code,
                    "Employee_Name": emp_name,
                    "Designation": desg,
                    "DDO": ddo,
                    "Total_Flagged_Months": 0,
                    "Total_Excess_HRA": 0.0,
                    "Max_Actual_Rate": 0.0,
                    "Applicable_Rate": applicable_rate,
                    "Bill_Type": bt,
                    "Sample_Period": p_label,
                    "Why_Flagged": f"HRA exceeds applicable rate of {applicable_rate}% of Basic Pay.",
                    "Possible_Explanation": "Check if HRA was calculated on 7th CPC basic instead of 6th CPC last drawn pay, or includes HRA arrears.",
                    "Risk_Level": "HIGH / REVIEW",
                    "Source_File": src_file
                }
            emp_aggregates[emp_code]["Total_Flagged_Months"] += 1
            emp_aggregates[emp_code]["Total_Excess_HRA"] += excess
            if actual_rate > emp_aggregates[emp_code]["Max_Actual_Rate"]:
                emp_aggregates[emp_code]["Max_Actual_Rate"] = round(actual_rate, 1)

    summary_rows = list(emp_aggregates.values())
    for s in summary_rows:
        s["Total_Excess_HRA"] = round(s["Total_Excess_HRA"], 2)

    enriched_summary = pcm.enrich_flagged_records(summary_rows)
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(flagged_detail) if flagged_detail else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 3,
        "title": "Check 3: HRA Exceeding Permissible Ceiling",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "total_excess_amount": sum(s["Total_Excess_HRA"] for s in summary_rows) if summary_rows else 0.0,
        "risk_level": "HIGH / REVIEW"
    }
