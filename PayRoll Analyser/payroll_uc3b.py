# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-3B Check
HRA Paid Without / Despite Missing Basic Pay.
Flags cases where HRA > 0 while Basic Pay is zero, blank, or missing.
Incorporates field audit finding: Budget shortage in HRA head (11-006) resulting in separate HRA arrears.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-3B HRA Paid Without Basic Pay Analysis."""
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

    if not col_hra:
        return {"error": "HRA column not found."}

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    # By default, exclude arrear and supplementary bills because arrears legitimately do not have basic pay
    exclude_arrears = True
    if custom_params and "exclude_arrear_bills" in custom_params:
        exclude_arrears = bool(custom_params["exclude_arrear_bills"])

    min_hra = 1.0
    if custom_params and "min_hra_amount" in custom_params:
        try:
            min_hra = float(custom_params["min_hra_amount"])
        except (ValueError, TypeError):
            min_hra = 1.0

    flagged_rows = []
    detail_rows = []

    for row in df.iter_rows(named=True):
        hra = pnorm.clean_num(row.get(col_hra))
        if hra < min_hra:
            continue

        bt = str(row.get(col_bill_type) or "").strip()
        is_arrear_bill = "arrear" in bt.lower() or "supplementary" in bt.lower() or "withheld" in bt.lower() or "surrender" in bt.lower()

        # If arrear bills are excluded, skip them immediately
        if exclude_arrears and is_arrear_bill:
            continue

        raw_basic = row.get(col_basic)
        is_blank_basic = raw_basic is None or str(raw_basic).strip() in ("", "None", "null", "-")
        basic = pnorm.clean_num(raw_basic)

        if basic <= 0 or is_blank_basic:
            emp_code = pnorm.clean_str_code(row.get(col_emp_code))
            emp_name = str(row.get(col_emp_name) or "").strip()
            desg = str(row.get(col_desg) or "").strip()
            ddo = str(row.get(col_ddo) or "").strip()

            m_val = row.get(col_month_year, "")
            b_val = row.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)

            if is_arrear_bill:
                cat = "Arrear Bill (Head 11-006)"
                risk = "LOW / REVIEW"
                explanation = "HRA arrear drawn separately due to lack of budget in regular payroll."
            elif is_blank_basic:
                cat = "Data Quality (Missing Basic Pay)"
                risk = "MEDIUM / REVIEW"
                explanation = "Basic Pay is missing/blank in input record while HRA is drawn."
            else:
                cat = "Regular Bill with Zero Basic Pay"
                risk = "HIGH / REVIEW"
                explanation = "HRA drawn with zero Basic Pay on a regular paybill without arrear indication."

            rec = {
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "DDO": ddo,
                "Period": p_label,
                "Bill_Type": bt,
                "HRA_Amount": hra,
                "Basic_Pay": 0.0 if not is_blank_basic else "BLANK",
                "Category": cat,
                "Why_Flagged": f"HRA of ₹{hra:,.0f} drawn while Basic Pay is {0.0 if not is_blank_basic else 'missing/blank'}.",
                "Possible_Explanation": explanation,
                "Risk_Level": risk,
                "Source_File": str(row.get("source_file") or "").strip()
            }
            flagged_rows.append(rec)
            detail_rows.append(rec)

    enriched_flagged = pcm.enrich_flagged_records(flagged_rows)
    flagged_df = pl.DataFrame(enriched_flagged) if enriched_flagged else pl.DataFrame()
    detail_df = pl.DataFrame(detail_rows) if detail_rows else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 4,
        "title": "Check 4: HRA Drawn Without Basic Pay (Regular Bills)",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_flagged),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "HIGH / REVIEW"
    }
