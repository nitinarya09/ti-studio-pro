# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-5 Check
One Employee Code Against Multiple Employees / Names.
Identifies same Employee Code mapped to distinct employee names.
Incorporates field audit finding: Surname change after marriage and minor typographical/spelling errors.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-5 Multiple Employee Names Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    try:
        import payroll_merge_logic
        df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
        if df is None or df.is_empty():
            return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}
        if len(df.columns) < 3 and not {"Employee_Code", "Employee_Name"}.issubset(set(df.columns)):
            return {"error": "Missing required PayRoll columns for UC-5."}
    except Exception as exc:
        return {"error": f"UC-5 failed loading data: {exc}"}

    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_bill_type = "bill_type" if "bill_type" in df.columns else None

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    flagged_summary = []
    detail_records = []

    for sub_df in df.partition_by(col_emp_code, as_dict=False):
        emp_code = pnorm.clean_str_code(sub_df[col_emp_code][0])
        rows = sub_df.to_dicts()

        # Gather distinct raw names and normalized names
        name_map = {}  # norm_name -> raw_name
        for r in rows:
            raw_name = str(r.get(col_emp_name) or "").strip()
            norm = pnorm.normalize_name(raw_name)
            if norm:
                name_map[norm] = raw_name

        if len(name_map) > 1:
            norm_names = list(name_map.keys())
            raw_names = list(name_map.values())
            desg = str(rows[0].get(col_desg) or "").strip()
            ddo = str(rows[0].get(col_ddo) or "").strip()

            # Analyze if names are benign marriage change / spelling vs completely different persons
            is_similar, relation_reason = pnorm.are_names_similar_or_married(norm_names[0], norm_names[1])

            flag_benign = True
            if custom_params and "flag_benign_variations" in custom_params and custom_params["flag_benign_variations"] is not None:
                flag_benign = bool(custom_params["flag_benign_variations"])

            if is_similar and not flag_benign:
                continue

            if is_similar:
                risk = "LOW / REVIEW"
                explanation = f"Field audit finding: {relation_reason}. Not sustained in establishment audit."
                cat = "BENIGN VARIATION (Marriage / Spelling)"
            else:
                risk = "HIGH / REVIEW"
                explanation = "Distinct individuals found sharing the exact same employee code. Requires urgent master data verification."
                cat = "HIGH RISK: Distinct Names"

            emp_bts = list(dict.fromkeys(str(r.get("bill_type") or "").strip() for r in rows if str(r.get("bill_type") or "").strip()))
            src_files = [str(r.get("source_file") or "").strip() for r in rows if str(r.get("source_file") or "").strip()]

            flagged_summary.append({
                "Employee_Code": emp_code,
                "Names_Found": " vs ".join(raw_names),
                "Number_of_Names": len(raw_names),
                "Designation": desg,
                "DDO": ddo,
                "Bill_Type": ", ".join(emp_bts) if emp_bts else "Paybill",
                "Classification": cat,
                "Why_Flagged": f"Employee code {emp_code} has {len(raw_names)} distinct name variations: {', '.join(raw_names)}.",
                "Possible_Explanation": explanation,
                "Risk_Level": risk,
                "Source_File": src_files[-1] if src_files else ""
            })

            for r in rows:
                m_val = r.get(col_month_year, "")
                b_val = r.get(col_bill_date, "")
                y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
                detail_records.append({
                    "Employee_Code": emp_code,
                    "Employee_Name": str(r.get(col_emp_name) or "").strip(),
                    "Period": p_label,
                    "Designation": str(r.get(col_desg) or "").strip(),
                    "DDO": ddo,
                    "Bill_Type": str(r.get("bill_type") or ""),
                    "Source_File": str(r.get("source_file") or "")
                })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary)
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Names_Found"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 6,
        "title": "Check 6: Multiple Names for Same Employee",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "HIGH / REVIEW"
    }
