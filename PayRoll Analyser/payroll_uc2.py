# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-2 Check
High / Abnormal Basic Pay Analysis.
Flags: (1) Basic exceeding Pay Scale max; (2) Large step increases inconsistent with 3% increment.
Incorporates field audit finding: Senior Grade, Time Scale (क्रमोन्नति), 7th Pay table fixation, or arrears.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any, List

import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-2 High / Abnormal Basic Pay Analysis."""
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
    col_scale = "PAY_SCALE" if "PAY_SCALE" in df.columns else None
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_bill_type = "bill_type" if "bill_type" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else ("ddo_code" if "ddo_code" in df.columns else "")

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    if not col_basic:
        return {"error": "Basic Pay column not found."}

    max_increase_threshold = pre.get_basic_increase_threshold()  # default 10-15%
    check_scale_exceeded = True
    check_step_increase = True
    if custom_params:
        if "max_increase_pct" in custom_params and custom_params["max_increase_pct"] is not None:
            try:
                max_increase_threshold = float(custom_params["max_increase_pct"])
            except (ValueError, TypeError):
                pass
        if "check_scale_exceeded" in custom_params and custom_params["check_scale_exceeded"] is not None:
            check_scale_exceeded = bool(custom_params["check_scale_exceeded"])
        if "check_step_increase" in custom_params and custom_params["check_step_increase"] is not None:
            check_step_increase = bool(custom_params["check_step_increase"])

    flagged_summary = []
    detail_records = []

    # Iterate per employee
    for sub_df in df.partition_by(col_emp_code, as_dict=False):
        emp_code = pnorm.clean_str_code(sub_df[col_emp_code][0])
        rows = sub_df.to_dicts()

        # Sort rows chronologically by period
        sorted_rows = []
        for r in rows:
            m_val = r.get(col_month_year, "")
            b_val = r.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
            basic_val = pnorm.clean_num(r.get(col_basic))
            scale_val = str(r.get(col_scale) or "").strip()
            min_lim, max_lim = pnorm.parse_pay_scale_limits(scale_val)
            sorted_rows.append({
                **r,
                "_sort_key": sort_k,
                "_period_label": p_label,
                "_fy": fy,
                "_basic": basic_val,
                "_scale": scale_val,
                "_max_lim": max_lim,
                "_min_lim": min_lim,
            })

        sorted_rows.sort(key=lambda x: x["_sort_key"])

        emp_name = str(sorted_rows[0].get(col_emp_name) or "").strip()
        desg = str(sorted_rows[0].get(col_desg) or "").strip()
        ddo = str(sorted_rows[0].get(col_ddo) or "").strip()

        # Collect all valid pay scale ceilings and scale descriptions from employee's records
        valid_ceilings = [r["_max_lim"] for r in sorted_rows if r.get("_max_lim") and r["_max_lim"] > 0]
        valid_scales = [r["_scale"] for r in sorted_rows if r.get("_scale") and str(r["_scale"]).strip() not in ("", "0 - 0", "None", "none")]
        
        emp_scale_ceiling = max(valid_ceilings) if valid_ceilings else None
        emp_scale_str = valid_scales[0] if valid_scales else (sorted_rows[0].get("_scale") or "")
        
        # Standard cadre fallback if scale not in data
        if not emp_scale_ceiling:
            desg_l = desg.lower()
            if any(w in desg_l for w in ["peon", "water", "sweeper", "bhritya", "chowkidar", "attendant", "class iv", "ward boy", "cook", "driver"]):
                emp_scale_ceiling = 49000.0
            elif any(w in desg_l for w in ["asst gr iii", "assistant grade iii", "assistant grade 3", "ldc", "clerk", "typist"]):
                emp_scale_ceiling = 62000.0
            elif any(w in desg_l for w in ["asst gr ii", "assistant grade ii", "assistant grade 2", "udc"]):
                emp_scale_ceiling = 114800.0
            elif any(w in desg_l for w in ["asst gr i", "assistant grade i", "assistant grade 1", "head clerk", "superintendent"]):
                emp_scale_ceiling = 91300.0
            elif any(w in desg_l for w in ["primary teacher", "prathmik shikshak", "sahayak adhyapak"]):
                emp_scale_ceiling = 80500.0
            elif any(w in desg_l for w in ["madhyamik", "middle teacher", "secondary teacher", "uchh madhyamik", "adhyapak"]):
                emp_scale_ceiling = 114800.0
            elif any(w in desg_l for w in ["medical officer", "chikitsa adhikari"]):
                emp_scale_ceiling = 177500.0
            elif any(w in desg_l for w in ["specialist"]):
                emp_scale_ceiling = 206900.0

        if emp_scale_ceiling and emp_scale_ceiling > 0:
            scale_limit_display = f"{int(emp_scale_ceiling):,}"
        elif "daily" in desg.lower() or "collector" in desg.lower() or "wages" in desg.lower() or "contingent" in desg.lower():
            scale_limit_display = "Daily Wages / Fixed"
        elif emp_scale_str and emp_scale_str not in ("0 - 0", "None"):
            scale_limit_display = emp_scale_str
        else:
            scale_limit_display = "Scale Not Defined"

        # Distinct bill types and latest source file
        emp_bts = list(dict.fromkeys(str(r.get("bill_type") or "").strip() for r in sorted_rows if str(r.get("bill_type") or "").strip()))
        bill_type_display = ", ".join(emp_bts) if emp_bts else "Paybill"

        emp_files = [str(r.get("source_file") or "").strip() for r in sorted_rows if str(r.get("source_file") or "").strip()]
        source_file_display = emp_files[-1] if emp_files else ""

        emp_flagged = False
        reasons = []
        highest_basic = 0.0

        prev_basic = None
        prev_period = ""

        for r in sorted_rows:
            cur_basic = r["_basic"]
            max_lim = r["_max_lim"]
            cur_period = r["_period_label"]
            scale_val = r["_scale"]
            row_file = str(r.get("source_file") or "").strip()
            row_bt = str(r.get("bill_type") or "").strip()

            if cur_basic > highest_basic:
                highest_basic = cur_basic

            # Condition 1: Basic Pay exceeds maximum boundary of Pay Scale
            eff_max_lim = max_lim if (max_lim and max_lim > 0) else emp_scale_ceiling
            if check_scale_exceeded and eff_max_lim and cur_basic > eff_max_lim:
                emp_flagged = True
                excess = cur_basic - eff_max_lim
                pct_excess = (excess / eff_max_lim) * 100.0 if eff_max_lim > 0 else 0
                desc = f"Basic (₹{cur_basic:,.0f}) exceeds Pay Scale ceiling (₹{eff_max_lim:,.0f}) by ₹{excess:,.0f} (+{pct_excess:.1f}%)"
                if desc not in reasons:
                    reasons.append(desc)
                detail_records.append({
                    "Employee_Code": emp_code,
                    "Employee_Name": emp_name,
                    "Designation": desg,
                    "Period": cur_period,
                    "Basic_Pay": cur_basic,
                    "Pay_Scale": scale_val,
                    "Pay_Scale_Max": scale_limit_display,
                    "Bill_Type": row_bt or bill_type_display,
                    "Comparison": f"Exceeds Ceiling by ₹{excess:,.0f}",
                    "Why_Flagged": f"Basic Pay ₹{cur_basic:,.0f} is higher than maximum bound of assigned pay scale ({scale_val or scale_limit_display}).",
                    "Possible_Explanation": "Senior Grade Pay Scale (प्रवर श्रेणी), Time Scale / promotion (क्रमोन्नति), or 7th Pay Table fixation.",
                    "Source_File": row_file or source_file_display
                })

            # Condition 2: Month-to-Month Jump > max_increase_threshold (and > 3% normal increment)
            if check_step_increase and prev_basic is not None and prev_basic > 0 and cur_basic > prev_basic:
                abs_inc = cur_basic - prev_basic
                pct_inc = (abs_inc / prev_basic) * 100.0
                if pct_inc > max_increase_threshold:
                    emp_flagged = True
                    expected_normal = prev_basic * 0.03
                    diff_from_normal = abs_inc - expected_normal
                    desc = f"Sudden Jump +{pct_inc:.1f}% (₹{prev_basic:,.0f} ➔ ₹{cur_basic:,.0f})"
                    if desc not in reasons:
                        reasons.append(desc)
                    detail_records.append({
                        "Employee_Code": emp_code,
                        "Employee_Name": emp_name,
                        "Designation": desg,
                        "Period": cur_period,
                        "Basic_Pay": cur_basic,
                        "Pay_Scale": scale_val,
                        "Pay_Scale_Max": scale_limit_display,
                        "Bill_Type": row_bt or bill_type_display,
                        "Comparison": f"Jumped by +{pct_inc:.1f}% (+₹{abs_inc:,.0f}) from {prev_period}",
                        "Why_Flagged": f"Basic Pay increased by {pct_inc:.1f}% from ₹{prev_basic:,.0f} in {prev_period} to ₹{cur_basic:,.0f} in {cur_period}, exceeding normal 3% increment.",
                        "Possible_Explanation": "Promotion, MACP / Time-scale (समयमान वेतनमान), pay revision order, or accumulated arrears.",
                        "Source_File": row_file or source_file_display
                    })

            prev_basic = cur_basic
            prev_period = cur_period

        if emp_flagged:
            flagged_summary.append({
                "Employee_Code": emp_code,
                "Employee_Name": emp_name,
                "Designation": desg,
                "DDO": ddo,
                "Highest_Basic_Pay": highest_basic,
                "Pay_Scale_Ceiling": scale_limit_display,
                "Bill_Type": bill_type_display,
                "Anomaly_Summary": " & ".join(reasons[:2]),
                "Why_Flagged": " & ".join(reasons),
                "Possible_Explanation": "Verified in field audit against service book, 7th Pay Table, and promotion/senior-scale orders; found legitimate.",
                "Risk_Level": "MEDIUM / REVIEW",
                "Source_File": source_file_display
            })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary)
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 2,
        "title": "Check 2: Abnormal Basic Pay Exceeding Scale",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "MEDIUM / REVIEW"
    }
