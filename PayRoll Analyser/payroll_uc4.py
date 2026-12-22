# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-4 Check
One Employee Code Against Multiple Designations.
Distinguishes Level 1 (Sequential promotion across months) from Level 2 (Simultaneous in same period).
Incorporates field audit finding: Promotion/upgradation (e.g. Medical Officer ➔ Specialist, Assistant Gr-II ➔ Gr-I).
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-4 Multiple Designations Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    try:
        import payroll_merge_logic
        df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
        if df is None or df.is_empty():
            return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}
        if len(df.columns) < 3 and not {"Employee_Code", "Employee_Name", "Designation"}.issubset(set(df.columns)):
            return {"error": "Missing required PayRoll columns for UC-4."}
    except Exception as exc:
        return {"error": f"UC-4 failed loading data: {exc}"}

    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"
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

        emp_name = str(rows[0].get(col_emp_name) or "").strip()
        ddo = str(rows[0].get(col_ddo) or "").strip()

        # Map period to designations
        period_to_desgs = {}
        unique_norm_desgs = {}

        for r in rows:
            raw_desg = str(r.get(col_desg) or "").strip()
            norm_desg = pnorm.normalize_designation(raw_desg)
            if not norm_desg:
                continue

            unique_norm_desgs[norm_desg] = raw_desg

            m_val = r.get(col_month_year, "")
            b_val = r.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)

            if p_label not in period_to_desgs:
                period_to_desgs[p_label] = set()
            period_to_desgs[p_label].add(raw_desg)

        # Check if more than 1 distinct normalized designation
        if len(unique_norm_desgs) > 1:
            # Check Level 2: Multiple designations in the EXACT same payroll period
            has_same_period_clash = any(len(desg_set) > 1 for desg_set in period_to_desgs.values())

            only_simultaneous = False
            if custom_params and "only_simultaneous_clash" in custom_params:
                only_simultaneous = bool(custom_params["only_simultaneous_clash"])

            if only_simultaneous and not has_same_period_clash:
                continue

            desg_display_list = list(unique_norm_desgs.values())
            if has_same_period_clash:
                clash_periods = [p for p, ds in period_to_desgs.items() if len(ds) > 1]
                level = "LEVEL 2: Simultaneous in Same Period"
                risk = "HIGH / REVIEW"
                explanation = f"Employee billed under multiple designations ({', '.join(desg_display_list)}) within the same month ({', '.join(clash_periods)})."
            else:
                level = "LEVEL 1: Sequential Across Months (Promotion)"
                risk = "LOW / REVIEW"
                explanation = f"Employee has {len(desg_display_list)} designations over time ({' ➔ '.join(desg_display_list)}). Verified in field audit as promotion/upgradation (e.g. Medical Officer ➔ Specialist, Asst Gr-II ➔ Gr-I)."

            # Bill types and source files
            emp_bts = list(dict.fromkeys(str(r.get("bill_type") or "").strip() for r in rows if str(r.get("bill_type") or "").strip()))
            src_files = [str(r.get("source_file") or "").strip() for r in rows if str(r.get("source_file") or "").strip()]

            flagged_summary.append({
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Distinct_Designation_Count": len(unique_norm_desgs),
                "Designations_Found": ", ".join(desg_display_list),
                "Classification_Level": level,
                "DDO": ddo,
                "Bill_Type": ", ".join(emp_bts) if emp_bts else "Paybill",
                "Why_Flagged": f"Employee code {emp_code} is associated with {len(unique_norm_desgs)} distinct designations: {', '.join(desg_display_list)}.",
                "Possible_Explanation": explanation,
                "Risk_Level": risk,
                "Source_File": src_files[-1] if src_files else ""
            })

            for r in rows:
                raw_d = str(r.get(col_desg) or "").strip()
                norm_d = pnorm.normalize_designation(raw_d)
                m_v = r.get(col_month_year, "")
                b_v = r.get(col_bill_date, "")
                y, m, sort_k, p_lbl, fy = pnorm.parse_period(m_v, b_v)
                detail_records.append({
                    "Employee_Code": emp_code,
                    "Employee_Name": emp_name,
                    "Period": p_lbl,
                    "Designation": raw_d,
                    "Normalized_Designation": norm_d,
                    "DDO": ddo,
                    "Bill_Type": str(r.get("bill_type") or ""),
                    "Source_File": str(r.get("source_file") or "")
                })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary)
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 5,
        "title": "Check 5: Multiple Designations for Same Employee",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "MEDIUM / REVIEW"
    }
