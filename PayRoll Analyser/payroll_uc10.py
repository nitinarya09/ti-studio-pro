# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-10 Check
Year-wise Designation / Manpower Analysis (Working vs Sanctioned Posts).
Compares working strength against sanctioned strength per post & year.
Incorporates field audit finding: 83 sustained cases where working strength exceeded sanctioned cadre strength.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-10 Year-wise Designation Manpower Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None or df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}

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

    # Load custom parameters
    sanctioned_map = dict(pre.get_sanctioned_strength_table() or {})
    only_flag_excess = True
    default_sanctioned = 0
    min_working_threshold = 20

    if custom_params:
        if "sanctioned_posts" in custom_params:
            sp_val = custom_params["sanctioned_posts"]
            if isinstance(sp_val, dict):
                for k, v in sp_val.items():
                    try: sanctioned_map[str(k).strip().lower()] = int(v)
                    except (ValueError, TypeError): pass
            elif isinstance(sp_val, str):
                for line in sp_val.split("\n"):
                    line = line.strip()
                    if not line or line.startswith("#"): continue
                    delimiter = ":" if ":" in line else ("=" if "=" in line else None)
                    if delimiter:
                        parts = line.split(delimiter, 1)
                        try:
                            sanctioned_map[parts[0].strip().lower()] = int(parts[1].strip())
                        except (ValueError, TypeError): pass
        if "only_flag_excess" in custom_params:
            only_flag_excess = bool(custom_params["only_flag_excess"])
        if "default_sanctioned_strength" in custom_params:
            try: default_sanctioned = int(custom_params["default_sanctioned_strength"])
            except (ValueError, TypeError): pass
        if "min_working_threshold" in custom_params:
            try: min_working_threshold = int(custom_params["min_working_threshold"])
            except (ValueError, TypeError): pass

    # Pre-parse periods and financial years
    records = df.to_dicts()
    enriched_records = []
    for r in records:
        m_val = r.get(col_month_year, "")
        b_val = r.get(col_bill_date, "")
        y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
        raw_desg = str(r.get(col_desg) or "").strip()
        norm_desg = pnorm.normalize_designation(raw_desg)
        enriched_records.append({
            **r,
            "_fy": fy,
            "_p_label": p_label,
            "_norm_desg": norm_desg,
            "_raw_desg": raw_desg,
            "_clean_code": pnorm.clean_str_code(r.get(col_emp_code))
        })

    # Group by (Financial_Year, norm_desg, DDO)
    group_map = {}
    for r in enriched_records:
        key = (r["_fy"], r["_norm_desg"], str(r.get(col_ddo) or "").strip())
        if key not in group_map:
            group_map[key] = {
                "fy": r["_fy"],
                "norm_desg": r["_norm_desg"],
                "raw_desg": r["_raw_desg"],
                "ddo": str(r.get(col_ddo) or "").strip(),
                "employees": set(),
                "records": []
            }
        group_map[key]["employees"].add(r["_clean_code"])
        group_map[key]["records"].append(r)

    flagged_summary = []
    detail_records = []

    for (fy, norm_d, ddo), g in group_map.items():
        if not norm_d:
            continue

        working_strength = len(g["employees"])
        raw_desg = g["raw_desg"]

        # Check sanctioned strength if available
        sanctioned_count = sanctioned_map.get(norm_d)
        if sanctioned_count is None:
            for s_key, s_val in sanctioned_map.items():
                if s_key in norm_d or norm_d in s_key:
                    sanctioned_count = s_val
                    break

        if sanctioned_count is None and default_sanctioned > 0:
            sanctioned_count = default_sanctioned

        is_flagged = False
        reasons = []
        explanation = ""
        risk = "LOW / REVIEW"

        if sanctioned_count is not None:
            diff = working_strength - sanctioned_count
            if diff > 0:
                is_flagged = True
                risk = "HIGH / REVIEW"
                reasons.append(f"Working Strength ({working_strength}) exceeds Sanctioned Strength ({sanctioned_count}) by +{diff}")
                explanation = f"Working staff ({working_strength}) exceeds sanctioned cadre strength ({sanctioned_count}) by {diff} posts. Primary audit observation candidate."
            elif diff < 0 and not only_flag_excess:
                is_flagged = True
                reasons.append(f"Vacant posts: {abs(diff)} (Working {working_strength} / Sanctioned {sanctioned_count})")
                explanation = "Post is operating below sanctioned capacity."
        else:
            if working_strength > min_working_threshold:
                is_flagged = True
                risk = "MEDIUM / REVIEW"
                reasons.append(f"High staff concentration ({working_strength} working employees > threshold {min_working_threshold})")
                explanation = "Sanctioned post count not specifically set. Working staff exceeds high-density threshold."
            elif not only_flag_excess:
                is_flagged = True
                risk = "LOW / REVIEW"
                reasons.append(f"Working Strength: {working_strength} employees")
                explanation = "Sanctioned count not set. Included in complete manpower inventory."

        if is_flagged:
            flagged_summary.append({
                "Financial_Year": fy,
                "Designation": raw_desg,
                "DDO": ddo,
                "Sanctioned_Strength": sanctioned_count if sanctioned_count is not None else "Not Set",
                "Working_Strength": working_strength,
                "Excess_Staff": (working_strength - sanctioned_count) if (sanctioned_count is not None and working_strength > sanctioned_count) else 0,
                "Vacancies": (sanctioned_count - working_strength) if (sanctioned_count is not None and working_strength < sanctioned_count) else 0,
                "Why_Flagged": " & ".join(reasons),
                "Possible_Explanation": explanation,
                "Risk_Level": risk
            })

            # Add detail rows
            for r in g["records"]:
                detail_records.append({
                    "Financial_Year": fy,
                    "Designation": raw_desg,
                    "Employee_Code": r["_clean_code"],
                    "Employee_Name": str(r.get(col_emp_name) or "").strip(),
                    "Period": r["_p_label"],
                    "DDO": ddo,
                    "Basic_Pay": pnorm.clean_num(r.get("Basic_Pay")),
                    "Gross_Salary": pnorm.clean_num(r.get("Gross_Salary")),
                    "Bill_Type": str(r.get("bill_type") or ""),
                    "Source_File": str(r.get("source_file") or "")
                })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary, "Check 11")
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = detail_df["Employee_Code"].n_unique() if not detail_df.is_empty() else 0
    unique_names = detail_df["Employee_Name"].n_unique() if not detail_df.is_empty() else 0

    return {
        "flag_num": 11,  # Flag slot
        "uc_code": "Check 11",
        "title": "Check 11: Manpower Working vs Sanctioned Posts",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "HIGH / REVIEW"
    }
