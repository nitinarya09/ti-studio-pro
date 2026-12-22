# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-9 Check
Wrong / Excess DA Payment Validation (6th & 7th CPC).
Validates Actual DA against sanctioned schedule rates over time.
Incorporates field audit finding: 2 sustained cases in 7th CPC where DA was drawn at an unauthorized rate.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-9 DA Payment Validation Analysis."""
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
    col_gp = "Grade_Pay" if "Grade_Pay" in df.columns else None
    col_da = "DA" if "DA" in df.columns else None
    col_bill_type = "bill_type" if "bill_type" in df.columns else None
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    if not col_da or not col_basic:
        return {"error": "DA or Basic Pay column not found."}

    flagged_detail = []
    emp_aggregates = {}

    tolerance = 50.0  # ₹50 rounding tolerance
    da_rate_7cpc = 0.0
    da_rate_6cpc = 0.0
    if custom_params:
        if "da_tolerance" in custom_params and custom_params["da_tolerance"] is not None:
            try:
                tolerance = float(custom_params["da_tolerance"])
            except (ValueError, TypeError):
                tolerance = 50.0
        if "da_rate_7cpc_override" in custom_params and custom_params["da_rate_7cpc_override"] is not None:
            try:
                da_rate_7cpc = float(custom_params["da_rate_7cpc_override"])
            except (ValueError, TypeError):
                da_rate_7cpc = 0.0
        if "da_rate_6cpc_override" in custom_params and custom_params["da_rate_6cpc_override"] is not None:
            try:
                da_rate_6cpc = float(custom_params["da_rate_6cpc_override"])
            except (ValueError, TypeError):
                da_rate_6cpc = 0.0

    for row in df.iter_rows(named=True):
        basic = pnorm.clean_num(row.get(col_basic))
        grade_pay = pnorm.clean_num(row.get(col_gp)) if col_gp else 0.0
        actual_da = pnorm.clean_num(row.get(col_da))

        if actual_da <= 0:
            continue

        bt = str(row.get(col_bill_type) or "")
        emp_code = pnorm.clean_str_code(row.get(col_emp_code))
        emp_name = str(row.get(col_emp_name) or "").strip()
        desg = str(row.get(col_desg) or "").strip()
        ddo = str(row.get(col_ddo) or "").strip()

        m_val = row.get(col_month_year, "")
        b_val = row.get(col_bill_date, "")
        y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)

        # Detect 6th CPC vs 7th CPC
        # In 6th CPC, Grade Pay > 0 and DA rate is > 100%
        is_6cpc = grade_pay > 0 or ("6th" in bt.lower())
        calc_base = (basic + grade_pay) if is_6cpc else basic

        if calc_base <= 0:
            # DA without Basic Pay
            detail_item = {
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "Period": p_label,
                "Calculation_Base": 0.0,
                "Applicable_DA_Rate": 0.0,
                "Expected_DA": 0.0,
                "Actual_DA": actual_da,
                "Difference": actual_da,
                "Pay_Commission": "N/A",
                "Why_Flagged": f"DA of ₹{actual_da:,.0f} paid with zero / missing Basic Pay.",
                "Possible_Explanation": "DA arrear paid separately, or data extraction anomaly.",
                "Risk_Level": "HIGH / REVIEW"
            }
            flagged_detail.append(detail_item)
            continue

        override_rate = (da_rate_6cpc if is_6cpc else da_rate_7cpc) if ((da_rate_6cpc if is_6cpc else da_rate_7cpc) > 0) else None
        expected_rate = pre.get_expected_da_rate(sort_k, is_6cpc=is_6cpc, custom_rate=override_rate)
        expected_da = calc_base * (expected_rate / 100.0)
        actual_rate = (actual_da / calc_base) * 100.0 if calc_base > 0 else 0.0

        # Check excess DA
        src_file = str(row.get("source_file") or "").strip()

        if actual_da > (expected_da + tolerance):
            diff = actual_da - expected_da
            is_arrear = "arrear" in bt.lower()

            detail_item = {
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "DDO": ddo,
                "Period": p_label,
                "Bill_Type": bt,
                "Calculation_Base": calc_base,
                "Applicable_DA_Rate": expected_rate,
                "Expected_DA": round(expected_da, 2),
                "Actual_DA": actual_da,
                "Difference": round(diff, 2),
                "Actual_DA_Rate": round(actual_rate, 1),
                "Pay_Commission": "6th CPC" if is_6cpc else "7th CPC",
                "Why_Flagged": f"Actual DA (₹{actual_da:,.0f} / {actual_rate:.1f}%) exceeds sanctioned rate ({expected_rate}% = ₹{expected_da:,.0f}) by ₹{diff:,.0f}.",
                "Possible_Explanation": "Field audit finding: In 7th CPC, 2 cases were sustained where DA was paid at an unauthorized rate (Sustained Audit Observation candidate). Check if DA arrear was included.",
                "Risk_Level": "HIGH / REVIEW" if not is_arrear else "LOW / REVIEW",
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
                    "Total_Excess_DA": 0.0,
                    "Pay_Commission": "6th CPC" if is_6cpc else "7th CPC",
                    "Sanctioned_Rate": f"{expected_rate}%",
                    "Max_Actual_Rate": f"{actual_rate:.1f}%",
                    "Bill_Type": bt,
                    "Sample_Period": p_label,
                    "Why_Flagged": f"DA exceeds applicable rate ({expected_rate}%).",
                    "Possible_Explanation": "7th CPC DA drawn at rate higher than sanctioned rate. Validated and sustained in field audit report.",
                    "Risk_Level": "HIGH / REVIEW",
                    "Source_File": src_file
                }
            emp_aggregates[emp_code]["Total_Flagged_Months"] += 1
            emp_aggregates[emp_code]["Total_Excess_DA"] += diff

    summary_rows = list(emp_aggregates.values())
    for s in summary_rows:
        s["Total_Excess_DA"] = round(s["Total_Excess_DA"], 2)

    enriched_summary = pcm.enrich_flagged_records(summary_rows, "Check 10")
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(flagged_detail) if flagged_detail else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 10,  # Flag slot
        "uc_code": "Check 10",
        "title": "Check 10: Wrong DA Percentage",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "total_excess_amount": sum(s["Total_Excess_DA"] for s in summary_rows) if summary_rows else 0.0,
        "risk_level": "HIGH / REVIEW"
    }
