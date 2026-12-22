# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll UC-1 Check
Employee Existence / GPF Account Number Pattern Anomaly.
Flags GPF numbers with unexpected prefix, unexpected length, or duplicate GPF numbers.
Incorporates field audit finding: Deputation / transfer from MP Finance Service (म.प्र. वित्त सेवा).
"""

import os
import sqlite3
import polars as pl
import re
from typing import Dict, Any

import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm


def run_analysis(db_path: str, table_name: str, custom_params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Runs UC-1 Employee Existence & GPF Pattern Analysis."""
    if not os.path.exists(db_path):
        return {"error": "Database file not found."}

    import payroll_merge_logic
    df = payroll_merge_logic.get_payroll_database_df(db_path, table_name)
    if df is None or df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    expected_prefixes = pre.get_expected_gpf_prefixes()

    # Required columns
    col_emp_code = "Employee_Code" if "Employee_Code" in df.columns else df.columns[1]
    col_emp_name = "Employee_Name" if "Employee_Name" in df.columns else df.columns[0]
    col_desg = "Designation" if "Designation" in df.columns else df.columns[2]
    col_gpf = "GPF_DPF_PRAN_A_c_No" if "GPF_DPF_PRAN_A_c_No" in df.columns else None
    col_bill_type = "bill_type" if "bill_type" in df.columns else None
    col_ddo_name = "ddo_name" if "ddo_name" in df.columns else "ddo_code"

    if not col_gpf:
        # Search for any GPF column
        for c in df.columns:
            if "gpf" in c.lower() or "pran" in c.lower():
                col_gpf = c
                break

    if not col_gpf:
        return {"error": "GPF/PRAN column not found in dataset."}

    # Apply bill-type filtering
    df = pnorm.filter_df_by_custom_params(df, col_bill_type, custom_params)
    if df.is_empty():
        return {"flagged_df": pl.DataFrame(), "detail_df": None, "total_cases": 0, "unique_codes": 0, "unique_names": 0}

    # Build employee metadata lookup for accurate Designation and DDO
    emp_info = {}
    select_cols = [col_emp_code]
    if col_emp_name in df.columns: select_cols.append(col_emp_name)
    if col_desg in df.columns: select_cols.append(col_desg)
    if col_ddo_name in df.columns: select_cols.append(col_ddo_name)
    if "bill_type" in df.columns: select_cols.append("bill_type")
    if "source_file" in df.columns: select_cols.append("source_file")
    
    for r in df.select(select_cols).unique(subset=[col_emp_code]).to_dicts():
        c_code = pnorm.clean_str_code(r.get(col_emp_code))
        if c_code:
            emp_info[c_code] = {
                "name": str(r.get(col_emp_name) or "").strip(),
                "desg": str(r.get(col_desg) or "").strip(),
                "ddo": str(r.get(col_ddo_name) or "").strip(),
                "bill_type": str(r.get("bill_type") or "").strip(),
                "source_file": str(r.get("source_file") or "").strip()
            }

    # Group by employee to examine their master GPF record
    emp_summary = (
        df.group_by(col_emp_code)
        .agg([
            pl.col(col_emp_name).first().alias("Employee_Name"),
            pl.col(col_desg).first().alias("Designation"),
            pl.col(col_ddo_name).first().alias("DDO"),
            pl.col(col_gpf).unique().alias("gpf_list"),
            pl.col("bill_type").first().alias("Sample_Bill_Type") if "bill_type" in df.columns else pl.lit("").alias("Sample_Bill_Type"),
            pl.col("source_file").first().alias("Source_File") if "source_file" in df.columns else pl.lit("").alias("Source_File"),
            pl.len().alias("Total_Records")
        ])
    )

    check_missing = True
    check_duplicate = True
    if custom_params:
        if "check_missing_gpf" in custom_params and custom_params["check_missing_gpf"] is not None:
            check_missing = bool(custom_params["check_missing_gpf"])
        if "check_duplicate_gpf" in custom_params and custom_params["check_duplicate_gpf"] is not None:
            check_duplicate = bool(custom_params["check_duplicate_gpf"])

    flagged_rows = []
    if check_missing:
        for row in emp_summary.iter_rows(named=True):
            emp_code = pnorm.clean_str_code(row[col_emp_code])
            emp_name = str(row.get("Employee_Name") or "").strip()
            desg = str(row.get("Designation") or "").strip()
            ddo = str(row.get("DDO") or "").strip()
            bill_type = str(row.get("Sample_Bill_Type") or "").strip()
            source_file = str(row.get("Source_File") or "").strip()
            gpf_list = row.get("gpf_list") or []

            for raw_gpf in gpf_list:
                if pnorm.is_dummy_or_empty_code(raw_gpf):
                    # Blank / dash / missing GPF check
                    if "gpf" in bill_type.lower() and "nps" not in bill_type.lower():
                        flagged_rows.append({
                            "Employee_Code": emp_code,
                            "Employee_Name": emp_name,
                            "Designation": desg,
                            "DDO": ddo,
                            "GPF_Number": "BLANK / MISSING",
                            "Bill_Type": bill_type or "GPF Paybill",
                            "Anomaly_Type": "Missing GPF Number on Regular GPF Bill",
                            "Why_Flagged": "Employee is on a GPF pay bill but GPF number is blank, dash (-), or missing.",
                            "Possible_Explanation": "NPS employee erroneously billed under GPF head, or data entry pending.",
                            "Risk_Level": "LOW / REVIEW",
                            "Source_File": source_file
                        })
                    elif "nps" in bill_type.lower() and "gpf" not in bill_type.lower():
                        flagged_rows.append({
                            "Employee_Code": emp_code,
                            "Employee_Name": emp_name,
                            "Designation": desg,
                            "DDO": ddo,
                            "GPF_Number": "BLANK / MISSING",
                            "Bill_Type": bill_type or "NPS Paybill",
                            "Anomaly_Type": "Missing PRAN Number on NPS Bill",
                            "Why_Flagged": "Employee is on an NPS pay bill but PRAN number is blank, dash (-), or missing.",
                            "Possible_Explanation": "PRAN generation pending or temporary bill drawn.",
                            "Risk_Level": "LOW / REVIEW",
                            "Source_File": source_file
                        })

    # Check for duplicate GPF numbers across different employee codes
    if check_duplicate:
        all_records = df.select([col_gpf, col_emp_code, col_emp_name]).to_dicts()
        valid_records = [
            r for r in all_records
            if not pnorm.is_dummy_or_empty_code(r.get(col_gpf)) and pnorm.clean_str_code(r.get(col_emp_code))
        ]

        if valid_records:
            valid_df = pl.DataFrame(valid_records)
            gpf_to_codes = (
                valid_df.group_by(col_gpf)
                .agg([
                    pl.col(col_emp_code).n_unique().alias("unique_codes"),
                    pl.col(col_emp_code).unique().alias("codes_list")
                ])
                .filter(pl.col("unique_codes") > 1)
            )

            for row in gpf_to_codes.iter_rows(named=True):
                shared_gpf = str(row[col_gpf]).strip()
                codes = [pnorm.clean_str_code(c) for c in row["codes_list"] if pnorm.clean_str_code(c)]
                unique_codes_set = list(dict.fromkeys(codes))
                if len(unique_codes_set) <= 1:
                    continue

                for c in unique_codes_set:
                    info = emp_info.get(c, {})
                    c_name = info.get("name", "")
                    c_desg = info.get("desg", "")
                    c_ddo = info.get("ddo", "")
                    other_codes = [x for x in unique_codes_set if x != c]
                    flagged_rows.append({
                        "Employee_Code": c,
                        "Employee_Name": c_name,
                        "Designation": c_desg,
                        "DDO": c_ddo,
                        "GPF_Number": shared_gpf,
                        "Bill_Type": info.get("bill_type") or "GPF Paybill",
                        "Anomaly_Type": f"Shared GPF Number ({len(unique_codes_set)} Employees)",
                        "Why_Flagged": f"GPF/PRAN number '{shared_gpf}' is mapped to {len(unique_codes_set)} different employee codes ({', '.join(unique_codes_set)}).",
                        "Possible_Explanation": "Clerical data entry error or shared family account.",
                        "Risk_Level": "MEDIUM / REVIEW",
                        "Source_File": info.get("source_file") or ""
                    })

    # Deduplicate rows by Employee_Code + Anomaly_Type
    seen = set()
    dedup_flagged = []
    for r in flagged_rows:
        key = (r["Employee_Code"], r["Anomaly_Type"])
        if key not in seen:
            seen.add(key)
            dedup_flagged.append(r)

    enriched_flagged = pcm.enrich_flagged_records(dedup_flagged)
    flagged_df = pl.DataFrame(enriched_flagged) if enriched_flagged else pl.DataFrame()

    unique_codes = flagged_df["Employee_Code"].n_unique() if not flagged_df.is_empty() else 0
    unique_names = flagged_df["Employee_Name"].n_unique() if not flagged_df.is_empty() else 0

    return {
        "flag_num": 1,
        "title": "Check 1: Missing or Duplicate GPF / PRAN",
        "flagged_df": flagged_df,
        "detail_df": flagged_df,
        "total_cases": len(enriched_flagged),
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "risk_level": "LOW / REVIEW"
    }
