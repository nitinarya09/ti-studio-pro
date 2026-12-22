# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-7 Check
Salary Count More Than 14 Times in a Financial Year.
Categorizes transactions into regular monthly bills, arrears, supplementary bills,
and identifies multiple regular payments in the same month.
Incorporates field audit finding: Release of withheld salary, DA arrears, and HRA arrears.
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-7 Salary Count Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None or df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_bill_type = "bill_type" if "bill_type" in df.columns else None
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"
    col_gross = next((c for c in df.columns if str(c).lower() in ("gross_salary", "basic_pay", "basic")), "Basic_Pay")
    col_net = "Net_Salary" if "Net_Salary" in df.columns else col_gross
    col_bill_id = "bill_id" if "bill_id" in df.columns else None

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    max_tx_threshold = 14
    check_duplicates = True
    if custom_params:
        try:
            if "max_tx_threshold" in custom_params and custom_params["max_tx_threshold"] is not None:
                max_tx_threshold = int(custom_params["max_tx_threshold"])
            elif "max_tx_count" in custom_params and custom_params["max_tx_count"] is not None:
                max_tx_threshold = int(custom_params["max_tx_count"])
            if "check_same_month_duplicate" in custom_params:
                check_duplicates = bool(custom_params["check_same_month_duplicate"])
        except (ValueError, TypeError):
            pass

    flagged_summary = []
    detail_records = []

    for sub_df in df.partition_by(col_emp_code, as_dict=False):
        emp_code = pnorm.clean_str_code(sub_df[col_emp_code][0])
        rows = sub_df.to_dicts()

        emp_name = str(rows[0].get(col_emp_name) or "").strip()
        desg = str(rows[0].get(col_desg) or "").strip()
        ddo = str(rows[0].get(col_ddo) or "").strip()

        # Deduplicate to distinct bill transactions per employee
        # An employee may have duplicate rows in the database for the exact same bill_id
        unique_bills = {}
        for r in rows:
            bid = str(r.get(col_bill_id) or "").strip() if col_bill_id else ""
            m_val = r.get(col_month_year, "")
            b_val = r.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
            bt = str(r.get(col_bill_type) or "").lower()

            if bid:
                bill_key = (bid, p_label)
            else:
                bill_key = (p_label, b_val, bt, str(r.get(col_gross)), str(r.get(col_net)))

            if bill_key not in unique_bills:
                unique_bills[bill_key] = {**r, "_p_label": p_label, "_fy": fy, "_bt": bt, "_sort_k": sort_k, "_bill_key": bill_key}

        # Categorize distinct bills by financial year
        fy_groups = {}
        for r in unique_bills.values():
            fy = r["_fy"]
            if fy not in fy_groups:
                fy_groups[fy] = []
            fy_groups[fy].append(r)

        for fy, fy_rows in fy_groups.items():
            total_tx = len(fy_rows)
            # Differentiate regular paybills from arrears/supplementary
            regular_tx = [r for r in fy_rows if "arrear" not in r["_bt"] and "supplementary" not in r["_bt"] and "surrender" not in r["_bt"]]
            arrear_tx = [r for r in fy_rows if "arrear" in r["_bt"]]
            supp_tx = [r for r in fy_rows if "supplementary" in r["_bt"] or "surrender" in r["_bt"]]

            # Check same month duplicate regular payments
            duplicate_months = []
            duplicate_period_labels = set()
            if check_duplicates and len(regular_tx) > 1:
                month_counts = {}
                for r in regular_tx:
                    p = r["_p_label"]
                    if p and p != "N/A":
                        month_counts[p] = month_counts.get(p, 0) + 1
                for p, cnt in month_counts.items():
                    if cnt > 1:
                        duplicate_months.append(f"{p} ({cnt} bills)")
                        duplicate_period_labels.add(p)

            is_flagged = False
            reasons = []
            risk = "LOW / REVIEW"

            # Only flag if total transactions exceed threshold OR duplicate regular salaries in the same month
            if total_tx > max_tx_threshold:
                is_flagged = True
                risk = "HIGH / REVIEW" if total_tx > 16 else "MEDIUM / REVIEW"
                reasons.append(f"High bill count: {total_tx} total salary bills in FY {fy} (threshold: >{max_tx_threshold})")
            elif len(regular_tx) > 12:
                is_flagged = True
                risk = "MEDIUM / REVIEW"
                reasons.append(f"{len(regular_tx)} regular monthly paybills (> 12 regular bills in FY {fy})")
            elif duplicate_months:
                is_flagged = True
                risk = "HIGH / REVIEW"
                reasons.append(f"Multiple regular monthly paybills in same month: {', '.join(duplicate_months)}")

            if is_flagged:
                fy_bts = list(dict.fromkeys(r["_bt"] for r in fy_rows if r["_bt"]))
                src_files = [str(r.get("source_file") or "").strip() for r in fy_rows if str(r.get("source_file") or "").strip()]

                flagged_summary.append({
                    "Employee_Code": emp_code,
                    "Employee_Name": emp_name,
                    "Designation": desg,
                    "DDO": ddo,
                    "Financial_Year": fy,
                    "Total_Transactions": total_tx,
                    "Regular_Salaries": len(regular_tx),
                    "Arrear_Bills": len(arrear_tx),
                    "Supplementary_Bills": len(supp_tx),
                    "Same_Month_Duplicates": ", ".join(duplicate_months) if duplicate_months else "None",
                    "Bill_Type": ", ".join(fy_bts) if fy_bts else "Paybill",
                    "Why_Flagged": " & ".join(reasons),
                    "Possible_Explanation": "Field audit finding: Legitimate release of withheld salary after leave, regular pay arrears, DA arrears, and HRA arrears.",
                    "Risk_Level": risk,
                    "Source_File": src_files[-1] if src_files else ""
                })

                # Detail View: Include all transactions in the flagged FY for this employee
                # This ensures Detail View displays all transactions reported in Total_Transactions
                fy_rows_sorted = sorted(fy_rows, key=lambda x: x.get("_sort_k", 0))
                for r in fy_rows_sorted:
                    p_lbl = r["_p_label"]
                    is_clash = p_lbl in duplicate_period_labels
                    if is_clash:
                        remark = f"Multiple regular salary drawn in {p_lbl}"
                    elif total_tx > max_tx_threshold:
                        remark = f"High frequency bill ({total_tx} bills in FY {fy})"
                    else:
                        remark = f"Regular bill in FY {fy}"

                    detail_records.append({
                        "Employee_Code": emp_code,
                        "Employee_Name": emp_name,
                        "Designation": desg,
                        "DDO": ddo,
                        "Financial_Year": fy,
                        "Period": p_lbl,
                        "Bill_Type": str(r.get(col_bill_type) or ""),
                        "Gross_Salary": pnorm.clean_num(r.get(col_gross)),
                        "Net_Salary": pnorm.clean_num(r.get(col_net)),
                        "Bill_Date": str(r.get(col_bill_date) or ""),
                        "Bill_ID": str(r.get(col_bill_id) or "") if col_bill_id else "",
                        "Audit_Finding": remark,
                        "Source_File": str(r.get("source_file") or "")
                    })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary)
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 8,
        "title": "Check 8: High Salary Bill Frequency (Multiple / Duplicate Bills)",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "LOW / REVIEW"
    }
