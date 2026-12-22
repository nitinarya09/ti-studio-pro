# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-8 Check
Variation in Basic Pay During the Year.
Builds month-wise Basic Pay timeline per employee.
Filters out normal ~3% annual increments.
Flags multiple changes in a year, large jumps (>15%), or decreases.
Incorporates field audit finding: 3,126 initial cases verified against 7th Pay Table & MACP; 0 sustained.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-8 Basic Pay Variation Analysis."""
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
    col_basic = next((c for c in df.columns if str(c).lower() in ("basic_pay", "basic", "basic_salary")), None)
    col_bill_type = "bill_type" if "bill_type" in df.columns else None

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    if not col_basic:
        return {"error": "Basic Pay column not found."}

    max_jump_pct = 15.0
    flag_decreases = True
    flag_multiple = True
    if custom_params:
        if "max_pay_jump_pct" in custom_params and custom_params["max_pay_jump_pct"] is not None:
            try:
                max_jump_pct = float(custom_params["max_pay_jump_pct"])
            except (ValueError, TypeError):
                max_jump_pct = 15.0
        if "flag_pay_decreases" in custom_params and custom_params["flag_pay_decreases"] is not None:
            flag_decreases = bool(custom_params["flag_pay_decreases"])
        if "flag_multiple_changes" in custom_params and custom_params["flag_multiple_changes"] is not None:
            flag_multiple = bool(custom_params["flag_multiple_changes"])

    flagged_summary = []
    detail_records = []

    for sub_df in df.partition_by(col_emp_code, as_dict=False):
        emp_code = pnorm.clean_str_code(sub_df[col_emp_code][0])
        rows = sub_df.to_dicts()

        # Parse periods and sort
        timeline = []
        for r in rows:
            m_val = r.get(col_month_year, "")
            b_val = r.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
            basic_val = pnorm.clean_num(r.get(col_basic))
            timeline.append({
                **r,
                "_sort_k": sort_k,
                "_p_label": p_label,
                "_fy": fy,
                "_basic": basic_val
            })

        timeline.sort(key=lambda x: x["_sort_k"])

        # Deduplicate multiple bills in same period to find true base monthly basic pay
        period_to_basic = {}
        for r in timeline:
            p = r["_p_label"]
            b = r["_basic"]
            if b > 0:
                period_to_basic[p] = max(period_to_basic.get(p, 0.0), b)

        if len(period_to_basic) < 2:
            continue

        emp_name = str(timeline[0].get(col_emp_name) or "").strip()
        desg = str(timeline[0].get(col_desg) or "").strip()
        ddo = str(timeline[0].get(col_ddo) or "").strip()

        # Analyze transitions
        prev_p, prev_b = None, None
        changes = []

        for p, b in period_to_basic.items():
            if prev_b is not None and prev_b > 0 and b != prev_b:
                diff = b - prev_b
                pct = (diff / prev_b) * 100.0

                # Classification
                if 2.5 <= pct <= 3.5:
                    cat = "NORMAL ANNUAL INCREMENT (~3%)"
                    is_suspicious = False
                elif pct > max_jump_pct:
                    cat = f"LARGE INCREASE (+{pct:.1f}%)"
                    is_suspicious = True
                elif pct < 0:
                    cat = f"DECREASE IN BASIC ({pct:.1f}%)"
                    is_suspicious = True if flag_decreases else False
                else:
                    cat = f"STEP INCREASE (+{pct:.1f}%)"
                    is_suspicious = False

                changes.append({
                    "from_period": prev_p,
                    "to_period": p,
                    "prev_basic": prev_b,
                    "new_basic": b,
                    "difference": diff,
                    "percent_change": round(pct, 1),
                    "category": cat,
                    "is_suspicious": is_suspicious
                })

            prev_p, prev_b = p, b

        # Flag conditions:
        # 1. Any change with large increase or decrease (if enabled)
        # 2. More than 1 change in a year (if enabled)
        suspicious_changes = [c for c in changes if c["is_suspicious"]]
        multiple_changes = (len(changes) > 1) if flag_multiple else False

        if suspicious_changes or multiple_changes:
            reasons = []
            if suspicious_changes:
                reasons.extend([f"{c['category']} ({c['from_period']} ➔ {c['to_period']})" for c in suspicious_changes])
            if multiple_changes:
                reasons.append(f"{len(changes)} separate pay changes in the year")

            risk = "MEDIUM / REVIEW" if suspicious_changes else "LOW / REVIEW"

            emp_bts = list(dict.fromkeys(str(r.get(col_bill_type) or "").strip() for r in timeline if str(r.get(col_bill_type) or "").strip()))
            src_files = [str(r.get("source_file") or "").strip() for r in timeline if str(r.get("source_file") or "").strip()]

            flagged_summary.append({
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "Pay_Changes_Count": len(changes),
                "Timeline_Summary": " ➔ ".join([f"{p}: ₹{b:,.0f}" for p, b in list(period_to_basic.items())[:5]]),
                "DDO": ddo,
                "Bill_Type": ", ".join(emp_bts) if emp_bts else "Paybill",
                "Why_Flagged": " & ".join(reasons),
                "Possible_Explanation": "Field audit finding: Senior Grade / Time Scale (समयमान / क्रमोन्नति), 7th Pay Table fixation, or legitimate arrears. 0 sustained in audit.",
                "Risk_Level": risk,
                "Source_File": src_files[-1] if src_files else ""
            })

            for c in changes:
                detail_records.append({
                    "Employee_Code": emp_code,
                    "Employee_Name": emp_name,
                    "From_Period": c["from_period"],
                    "To_Period": c["to_period"],
                    "Previous_Basic": c["prev_basic"],
                    "New_Basic": c["new_basic"],
                    "Difference": c["difference"],
                    "Percent_Change": c["percent_change"],
                    "Classification": c["category"],
                    "Designation": desg,
                    "DDO": ddo,
                    "Bill_Type": ", ".join(emp_bts) if emp_bts else "Paybill",
                    "Source_File": src_files[-1] if src_files else ""
                })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary, "Check 9")
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 9,  # Flag slot
        "uc_code": "Check 9",
        "title": "Check 9: Irregular Basic Pay Variations",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "LOW / REVIEW"
    }
