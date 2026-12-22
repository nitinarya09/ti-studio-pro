# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-6 Check
One Bank Account Against Multiple Employees / Codes.
Layered analysis with field audit controls:
(1) Probation prefix removal (C, D, A);
(2) Husband & wife joint accounts;
(3) DADSS/Excel 14-digit floating point truncation (ending in 0000).
"""

import os
import sqlite3
import polars as pl
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-6 Shared Bank Account Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    try:
        import payroll_merge_logic
        df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
        if df is None or df.is_empty():
            return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}
        if len(df.columns) < 3 and not {"Employee_Code", "Employee_Name"}.issubset(set(df.columns)):
            return {"error": "Missing required PayRoll columns for UC-6."}
    except Exception as exc:
        return {"error": f"UC-6 failed loading data: {exc}"}

    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_bank = "Bank_A_c_No" if "Bank_A_c_No" in df.columns else None
    col_month_year = "month_year" if "month_year" in df.columns else None
    col_bill_date = "bill_date" if "bill_date" in df.columns else None
    col_ddo = "ddo_name" if "ddo_name" in df.columns else "ddo_code"
    col_net = "Net_Salary" if "Net_Salary" in df.columns else "Gross_Salary"
    col_bill_type = "bill_type" if "bill_type" in df.columns else None

    # Apply custom bill-type filtering if provided
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": pl.DataFrame(), "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    if not col_bank:
        for c in df.columns:
            if "bank" in c.lower() or "ac_no" in c.lower() or "account" in c.lower():
                col_bank = c
                break

    if not col_bank:
        return {"error": "Bank account column not found."}

    # Group by bank account - filter out dummy/blank accounts
    clean_bank_df = df.filter(
        pl.col(col_bank).is_not_null() & 
        (pl.col(col_bank).cast(pl.Utf8).str.strip_chars() != "")
    )

    flagged_summary = []
    detail_records = []

    for sub_df in clean_bank_df.partition_by(col_bank, as_dict=False):
        raw_bank = str(sub_df[col_bank][0]).strip()
        clean_bank = pnorm.clean_str_code(raw_bank)

        # Skip default / dummy account numbers
        if pnorm.is_dummy_or_empty_code(clean_bank) or pnorm.is_dummy_or_empty_code(raw_bank):
            continue

        rows = sub_df.to_dicts()

        # Check distinct employee codes
        unique_codes = list({pnorm.clean_str_code(r.get(col_emp_code)) for r in rows if r.get(col_emp_code)})
        unique_names = list({str(r.get(col_emp_name) or "").strip() for r in rows if r.get(col_emp_name)})

        if len(unique_codes) <= 1 and len(unique_names) <= 1:
            continue

        masked_acc = pnorm.mask_bank_account(clean_bank)
        is_trunc = pnorm.is_excel_truncated_account(clean_bank)

        ignore_trunc = True
        ignore_spouse = False
        if custom_params:
            if "ignore_truncated_accounts" in custom_params and custom_params["ignore_truncated_accounts"] is not None:
                ignore_trunc = bool(custom_params["ignore_truncated_accounts"])
            if "ignore_spouse_accounts" in custom_params and custom_params["ignore_spouse_accounts"] is not None:
                ignore_spouse = bool(custom_params["ignore_spouse_accounts"])

        if is_trunc and ignore_trunc:
            continue

        # Check Cause 1: Probation prefix removal (e.g. C12345 vs 12345)
        base_codes = {pnorm.extract_probation_base_code(c) for c in unique_codes}
        is_probation_artifact = len(base_codes) == 1 and len(unique_codes) > 1

        # Check Cause 2: Husband & wife / joint account (same surname or known joint pattern)
        is_joint_family = False
        if len(unique_names) == 2:
            n1_tokens = pnorm.normalize_name(unique_names[0]).split()
            n2_tokens = pnorm.normalize_name(unique_names[1]).split()
            if n1_tokens and n2_tokens and n1_tokens[-1] == n2_tokens[-1]:
                is_joint_family = True

        if is_joint_family and ignore_spouse:
            continue

        # Classify and assign risk level
        if is_trunc:
            classification = "DADSS Excel Truncation Artifact"
            risk = "LOW / REVIEW"
            explanation = "Field audit finding: Bank account > 14 digits truncated by Excel/DADSS with ending 0000; verified in E-payment lists as distinct accounts."
        elif is_probation_artifact:
            classification = "Probation Code Prefix Removal"
            risk = "LOW / REVIEW"
            explanation = "Field audit finding: Employee code prefix C/D/A removed after probation completion while bank account remained same."
        elif is_joint_family:
            classification = "Family / Joint Bank Account"
            risk = "LOW / REVIEW"
            explanation = "Field audit finding: Husband and wife officers (e.g. Dr. Prabhakar & Dr. Pragya Tiwari) legitimately sharing joint bank account."
        else:
            classification = f"Multiple Unrelated Employees ({len(unique_codes)} Codes, {len(unique_names)} Names)"
            risk = "HIGH / REVIEW"
            explanation = "Same bank account receiving salary for multiple distinct employees across different codes."

        acc_bts = list(dict.fromkeys(str(r.get("bill_type") or "").strip() for r in rows if str(r.get("bill_type") or "").strip()))
        src_files = [str(r.get("source_file") or "").strip() for r in rows if str(r.get("source_file") or "").strip()]

        flagged_summary.append({
            "Bank_Account_Masked": masked_acc,
            "Bank_Account_Full": clean_bank,
            "Employee_Codes_Count": len(unique_codes),
            "Employee_Codes": ", ".join(unique_codes),
            "Employee_Names": ", ".join(unique_names),
            "Classification": classification,
            "Total_Transactions": len(rows),
            "Bill_Type": ", ".join(acc_bts) if acc_bts else "Paybill",
            "Why_Flagged": f"Bank account {masked_acc} is credited for {len(unique_codes)} distinct employee codes ({', '.join(unique_codes)}).",
            "Possible_Explanation": explanation,
            "Risk_Level": risk,
            "Source_File": src_files[-1] if src_files else ""
        })

        for r in rows:
            m_val = r.get(col_month_year, "")
            b_val = r.get(col_bill_date, "")
            y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
            detail_records.append({
                "Bank_Account": masked_acc,
                "Employee_Code": pnorm.clean_str_code(r.get(col_emp_code)),
                "Employee_Name": str(r.get(col_emp_name) or "").strip(),
                "Period": p_label,
                "Designation": str(r.get(col_desg) or "").strip(),
                "Net_Salary": pnorm.clean_num(r.get(col_net)),
                "DDO": str(r.get(col_ddo) or "").strip(),
                "Bill_Type": str(r.get("bill_type") or ""),
                "Source_File": str(r.get("source_file") or "")
            })

    enriched_summary = pcm.enrich_flagged_records(flagged_summary, "Check 7")
    flagged_df = pl.DataFrame(enriched_summary) if enriched_summary else pl.DataFrame()
    detail_df = pl.DataFrame(detail_records) if detail_records else pl.DataFrame()

    unique_codes = len(set(c for s in flagged_summary for c in s["Employee_Codes"].split(", "))) if flagged_summary else 0
    unique_names = len(set(n for s in flagged_summary for n in s["Employee_Names"].split(", "))) if flagged_summary else 0

    return {
        "flag_num": 7,  # Flag slot
        "uc_code": "Check 7",
        "title": "Check 7: Shared Bank Account Across Codes",
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(enriched_summary),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "HIGH / REVIEW"
    }
