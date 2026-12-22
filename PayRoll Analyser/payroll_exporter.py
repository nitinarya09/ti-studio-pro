# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Payroll Multi-Sheet Audit Report Exporter (High-Performance Engine)
Powered by xlsxwriter with constant_memory streaming.
Generates Excel workbooks with:
1. Summary Overview
2. UC-1 to UC-11 Dedicated Sheets
3. Sustained Cases
4. Not Sustained Cases
5. Auditor Remarks
"""

import os
import re
import xlsxwriter
from typing import Dict, Any, List


class PayrollAuditWorkbook:
    """Wrapper that preserves the .save(filepath) API for seamless backward compatibility."""
    def __init__(self, flag_results: Dict[int, Dict[str, Any]], unmask_accounts: bool = False):
        self.flag_results = flag_results
        self.unmask_accounts = unmask_accounts

    def save(self, filepath: str):
        export_payroll_audit_workbook(self.flag_results, filepath, self.unmask_accounts)


def create_payroll_audit_workbook(flag_results: Dict[int, Dict[str, Any]], unmask_accounts: bool = False) -> PayrollAuditWorkbook:
    """Returns a high-performance streaming payroll audit workbook wrapper."""
    return PayrollAuditWorkbook(flag_results, unmask_accounts=unmask_accounts)


def export_payroll_audit_workbook(flag_results: Dict[int, Dict[str, Any]], filepath: str, unmask_accounts: bool = False):
    """
    Builds a beautifully styled multi-sheet payroll audit report using xlsxwriter.
    Fast, streaming execution with constant memory footprint (<20MB RAM).
    """
    workbook = xlsxwriter.Workbook(filepath, {"constant_memory": True})

    # Styling formats
    fmt_title = workbook.add_format({
        "font_name": "Calibri", "font_size": 15, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#1E3A8A", "align": "center", "valign": "vcenter"
    })
    fmt_header_blue = workbook.add_format({
        "font_name": "Calibri", "font_size": 11, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#2563EB", "align": "center", "valign": "vcenter",
        "border": 1, "border_color": "#CBD5E1"
    })
    fmt_header_sustained = workbook.add_format({
        "font_name": "Calibri", "font_size": 11, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#DC2626", "align": "center", "valign": "vcenter",
        "border": 1, "border_color": "#CBD5E1"
    })
    fmt_header_not_sustained = workbook.add_format({
        "font_name": "Calibri", "font_size": 11, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#16A34A", "align": "center", "valign": "vcenter",
        "border": 1, "border_color": "#CBD5E1"
    })

    # Data row formats (even / odd zebra)
    fmt_regular_white = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "valign": "vcenter",
        "bg_color": "#FFFFFF", "border": 1, "border_color": "#CBD5E1"
    })
    fmt_regular_alt = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "valign": "vcenter",
        "bg_color": "#F8FAFC", "border": 1, "border_color": "#CBD5E1"
    })

    fmt_center_white = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "center", "valign": "vcenter",
        "bg_color": "#FFFFFF", "border": 1, "border_color": "#CBD5E1"
    })
    fmt_center_alt = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "center", "valign": "vcenter",
        "bg_color": "#F8FAFC", "border": 1, "border_color": "#CBD5E1"
    })

    fmt_num_white = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "right", "valign": "vcenter",
        "bg_color": "#FFFFFF", "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0"
    })
    fmt_num_alt = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "right", "valign": "vcenter",
        "bg_color": "#F8FAFC", "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0"
    })

    fmt_currency_white = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "right", "valign": "vcenter",
        "bg_color": "#FFFFFF", "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0.00"
    })
    fmt_currency_alt = workbook.add_format({
        "font_name": "Calibri", "font_size": 10, "align": "right", "valign": "vcenter",
        "bg_color": "#F8FAFC", "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0.00"
    })

    uc_order = [
        (1, "Check 1", "Missing or Duplicate GPF / PRAN", "Officers on deputation / MP Finance Service transfer (0 sustained)"),
        (2, "Check 2", "Abnormal Basic Pay Exceeding Scale", "Senior Grade, MACP / Time scale, 7th Pay Table fixation (0 sustained)"),
        (3, "Check 3", "HRA Exceeding Permissible Ceiling", "10% drawn on 7th CPC instead of 6th CPC last pay (3 SUSTAINED)"),
        (4, "Check 4", "HRA Drawn Without Basic Pay (Regular Bills)", "Arrear bills excluded; separate HRA arrear under Head 11-006 (1 SUSTAINED)"),
        (5, "Check 5", "Multiple Designations for Same Employee", "Promotion/upgradation while employee code unchanged (0 sustained)"),
        (6, "Check 6", "Multiple Names for Same Employee", "Surname change after marriage / clerical spelling mistake (0 sustained)"),
        (7, "Check 7", "Shared Bank Account Across Codes", "Probation prefix removal, Joint family accounts, Excel truncation (0 sustained)"),
        (8, "Check 8", "High Salary Bill Frequency (Multiple / Duplicate Bills)", "Release of withheld salary after leave, regular pay arrears (0 sustained)"),
        (9, "Check 9", "Irregular Basic Pay Variations", "3% annual increments, senior grade, time-scale fixation (0 sustained)"),
        (10, "Check 10", "Wrong DA Percentage", "7th CPC DA paid at unauthorized rate (2 SUSTAINED)"),
        (11, "Check 11", "Manpower Working vs Sanctioned Posts", "Actual working staff exceeded sanctioned cadre strength (83 SUSTAINED)"),
        (101, "Check 12", "Minimum GPF Deduction Compliance (6%)", "Statutory Rule: Employees must contribute minimum 6% of (Basic + DA) to GPF/DPF"),
        (102, "Check 13", "Income Tax TDS Compliance", "Statutory Rule: TDS deducted on taxable salary"),
    ]

    all_flagged_cases = []

    # ── 1. Summary Sheet ─────────────────────────────────────────
    ws_sum = workbook.add_worksheet("Audit Summary")
    ws_sum.hide_gridlines(False)

    # Title row
    ws_sum.merge_range("A1:G1", "TREASURY INSPECTION — PAYROLL AUDIT & RED FLAG SUMMARY", fmt_title)
    ws_sum.set_row(0, 36)
    ws_sum.set_row(1, 10)  # gap

    # Headers
    headers_sum = ["Sr No", "Check ID", "Check Description", "Total Cases", "Risk Level", "Field Audit Context"]
    ws_sum.set_row(2, 24)
    for c_idx, h in enumerate(headers_sum):
        ws_sum.write(2, c_idx, h, fmt_header_blue)

    col_max_lens = [len(h) for h in headers_sum]

    for sr_no, (f_num, uc_code, title, audit_context) in enumerate(uc_order, start=1):
        res = flag_results.get(f_num, {})
        flagged_df = res.get("flagged_df")
        recs = []
        if flagged_df is not None and not (hasattr(flagged_df, "is_empty") and flagged_df.is_empty()):
            recs = flagged_df.to_dicts() if hasattr(flagged_df, "to_dicts") else (flagged_df.to_dict("records") if hasattr(flagged_df, "to_dict") else list(flagged_df))
        elif res.get("flagged"):
            recs = res.get("flagged")

        cases_count = len(recs) if recs else (res.get("stats", {}).get("total_cases", 0) or res.get("flagged_count", 0))
        risk = res.get("risk_level", "REVIEW")

        if recs:
            for r in recs:
                if isinstance(r, dict):
                    r = dict(r)
                    r.setdefault("UC_Code", uc_code)
                all_flagged_cases.append(r)

        row_idx = 2 + sr_no
        is_alt = (sr_no % 2 == 0)
        c_fmt = fmt_center_alt if is_alt else fmt_center_white
        r_fmt = fmt_regular_alt if is_alt else fmt_regular_white
        n_fmt = fmt_num_alt if is_alt else fmt_num_white

        ws_sum.set_row(row_idx, 20)
        ws_sum.write_number(row_idx, 0, sr_no, c_fmt)
        ws_sum.write_string(row_idx, 1, uc_code, c_fmt)
        ws_sum.write_string(row_idx, 2, title, r_fmt)
        ws_sum.write_number(row_idx, 3, cases_count, n_fmt)
        ws_sum.write_string(row_idx, 4, risk, c_fmt)
        ws_sum.write_string(row_idx, 5, audit_context, r_fmt)

        # Track col widths
        col_max_lens[0] = max(col_max_lens[0], len(str(sr_no)))
        col_max_lens[1] = max(col_max_lens[1], len(uc_code))
        col_max_lens[2] = max(col_max_lens[2], len(title))
        col_max_lens[3] = max(col_max_lens[3], len(str(cases_count)))
        col_max_lens[4] = max(col_max_lens[4], len(risk))
        col_max_lens[5] = max(col_max_lens[5], min(60, len(audit_context)))

    for c_idx, m_len in enumerate(col_max_lens):
        ws_sum.set_column(c_idx, c_idx, max(m_len + 3, 12))

    # ── 2. Add individual Check sheets ──────────────────────────────
    for f_num, uc_code, title, _ in uc_order:
        res = flag_results.get(f_num)
        if not res:
            continue
        flagged_df = res.get("flagged_df")
        recs = []
        if flagged_df is not None and not (hasattr(flagged_df, "is_empty") and flagged_df.is_empty()):
            recs = flagged_df.to_dicts() if hasattr(flagged_df, "to_dicts") else (flagged_df.to_dict("records") if hasattr(flagged_df, "to_dict") else list(flagged_df))
        elif res.get("flagged"):
            recs = res.get("flagged")
        if not recs:
            continue

        ws_uc = workbook.add_worksheet(uc_code)
        ws_uc.hide_gridlines(False)

        cols = [c for c in recs[0].keys() if not c.startswith("_") and c not in [
            "Case_ID", "CASE_ID", "Auditor_Status", "Auditor_Remark", "Reviewed_By", "UC_Code", "uc_code"
        ]]
        if not unmask_accounts and "Bank_Account_Full" in cols:
            cols.remove("Bank_Account_Full")
        if not unmask_accounts:
            from services.privacy_masker import classify_columns, mask_cell
            mask_kinds = classify_columns(cols)
        else:
            mask_kinds = [""] * len(cols)

        ws_uc.set_row(0, 24)
        uc_col_lens = []
        col_is_amount = []
        col_is_id = []

        for c_idx, col_name in enumerate(cols):
            disp_name = col_name.replace("_", " ")
            ws_uc.write_string(0, c_idx, disp_name, fmt_header_blue)
            uc_col_lens.append(len(disp_name))

            c_lower = col_name.lower()
            col_is_amount.append(any(k in c_lower for k in ["amount", "basic", "pay", "da", "hra", "allowance", "deduction", "net", "gross", "salary", "arrear", "diff"]))
            col_is_id.append(any(k in c_lower for k in ["account", "acc", "code", "gpf", "pran", "ddo", "treasury", "bill_no", "voucher", "token"]))

        # Write data rows
        for r_idx, r in enumerate(recs, start=1):
            ws_uc.set_row(r_idx, 19)
            is_alt = (r_idx % 2 == 1)
            reg_fmt = fmt_regular_alt if is_alt else fmt_regular_white
            curr_fmt = fmt_currency_alt if is_alt else fmt_currency_white

            for c_idx, col_name in enumerate(cols):
                val = r.get(col_name)
                val_str = "" if val is None else str(val).strip()

                if val is None or val_str in ("", "None", "nan", "NaN"):
                    ws_uc.write_blank(r_idx, c_idx, "", reg_fmt)
                elif col_is_amount[c_idx]:
                    try:
                        clean_num = float(str(val).replace(",", "").replace("₹", "").strip())
                        ws_uc.write_number(r_idx, c_idx, clean_num, curr_fmt)
                        uc_col_lens[c_idx] = max(uc_col_lens[c_idx], len(f"{clean_num:,.2f}"))
                    except Exception:
                        ws_uc.write_string(r_idx, c_idx, val_str, reg_fmt)
                        uc_col_lens[c_idx] = max(uc_col_lens[c_idx], len(val_str))
                elif col_is_id[c_idx]:
                    if mask_kinds[c_idx]:
                        val_str = str(mask_cell(val, mask_kinds[c_idx])).strip()
                    elif val_str.endswith(".0"):
                        val_str = val_str[:-2]
                    ws_uc.write_string(r_idx, c_idx, val_str, reg_fmt)
                    uc_col_lens[c_idx] = max(uc_col_lens[c_idx], len(val_str))
                elif isinstance(val, (int, float)):
                    if isinstance(val, float) and val == int(val):
                        ws_uc.write_number(r_idx, c_idx, int(val), reg_fmt)
                    else:
                        ws_uc.write_number(r_idx, c_idx, val, reg_fmt)
                    uc_col_lens[c_idx] = max(uc_col_lens[c_idx], len(str(val)))
                else:
                    ws_uc.write_string(r_idx, c_idx, val_str, reg_fmt)
                    uc_col_lens[c_idx] = max(uc_col_lens[c_idx], min(45, len(val_str)))

        # Set column widths
        for c_idx, m_len in enumerate(uc_col_lens):
            ws_uc.set_column(c_idx, c_idx, max(m_len + 3, 12))

    # ── 2b. Join auditor decisions (B-19) ────────────────────────
    # Decisions are stored in payroll_case_reviews / settings.json keyed by Case_ID.
    # The old exporter filtered on an `Auditor_Status` field that no analysis ever
    # populated, so the "Sustained Cases" sheet was always empty.
    reviews = {}
    pcm_mod = None
    try:
        import payroll_case_manager as pcm_mod
        reviews = pcm_mod.load_all_reviews() or {}
    except Exception:
        reviews = {}

    def _lookup_review(rec, uc):
        cid = str(rec.get("Case_ID") or "").strip()
        if cid and cid in reviews:
            return reviews[cid]
        # Fallback for reviews saved before Case_IDs were generated.
        emp = str(rec.get("Employee_Code") or rec.get("employee_code") or "").strip()
        per = str(rec.get("Period") or rec.get("period") or "").strip()
        if not emp and not per:
            return None
        for rv in reviews.values():
            if str(rv.get("uc_code", "")).strip() != str(uc or "").strip():
                continue
            if emp and str(rv.get("employee_code", "")).strip() != emp:
                continue
            if per and str(rv.get("period", "")).strip() not in ("", per):
                continue
            return rv
        return None

    for rec in all_flagged_cases:
        if not isinstance(rec, dict):
            continue
        uc = rec.get("UC_Code", "")
        if not rec.get("Case_ID") and pcm_mod is not None:
            try:
                rec["Case_ID"] = pcm_mod.build_case_id(uc, rec)
            except Exception:
                pass
        rv = _lookup_review(rec, uc)
        if rv:
            rec["Auditor_Status"] = str(rv.get("status") or "PENDING_REVIEW").upper()
            rec["Auditor_Remark"] = rv.get("remark") or ""
            rec["Reviewed_By"] = rv.get("reviewer") or ""
            rec["Review_Date"] = rv.get("updated_at") or ""
        else:
            rec.setdefault("Auditor_Status", "PENDING_REVIEW")
            rec.setdefault("Auditor_Remark", "")

    _decided = {"SUSTAINED", "NOT_SUSTAINED", "EXCLUDED", "VALIDATED"}

    # ── 3. Sustained Cases Sheet ─────────────────────────────────
    sustained_cases = [r for r in all_flagged_cases if str(r.get("Auditor_Status", "")).upper() == "SUSTAINED"]
    ws_sust = workbook.add_worksheet("Sustained Cases")
    ws_sust.hide_gridlines(False)
    _write_case_subset_sheet_xlsxwriter(ws_sust, sustained_cases, fmt_header_sustained, fmt_regular_white, fmt_regular_alt)

    # ── 4. Not Sustained Cases Sheet ─────────────────────────────
    not_sustained_cases = [r for r in all_flagged_cases if str(r.get("Auditor_Status", "")).upper() in ("NOT_SUSTAINED", "EXCLUDED", "VALIDATED")]
    ws_not_sust = workbook.add_worksheet("Not Sustained Cases")
    ws_not_sust.hide_gridlines(False)
    _write_case_subset_sheet_xlsxwriter(ws_not_sust, not_sustained_cases, fmt_header_not_sustained, fmt_regular_white, fmt_regular_alt)

    # ── 4b. Pending Review Sheet (Q10b = A: unreviewed work stays visible) ──
    pending_cases = [r for r in all_flagged_cases if str(r.get("Auditor_Status", "")).upper() not in _decided]
    ws_pending = workbook.add_worksheet("Pending Review")
    ws_pending.hide_gridlines(False)
    _write_case_subset_sheet_xlsxwriter(ws_pending, pending_cases, fmt_header_blue, fmt_regular_white, fmt_regular_alt)

    # ── 5. Auditor Remarks Sheet ─────────────────────────────────
    remarked_cases = [r for r in all_flagged_cases if str(r.get("Auditor_Remark") or "").strip()]
    ws_rem = workbook.add_worksheet("Auditor Remarks")
    ws_rem.hide_gridlines(False)
    _write_case_subset_sheet_xlsxwriter(ws_rem, remarked_cases, fmt_header_blue, fmt_regular_white, fmt_regular_alt)

    workbook.close()


def _write_case_subset_sheet_xlsxwriter(ws, cases, fmt_header, fmt_white, fmt_alt):
    """Helper to write subset case lists with xlsxwriter."""
    ws.set_row(0, 24)
    cols = ["Case_ID", "UC_Code", "Employee_Code", "Employee_Name", "Designation", "DDO", "Auditor_Status", "Auditor_Remark", "Why_Flagged"]

    if not cases:
        ws.write_string(0, 0, "No cases in this category yet.", fmt_white)
        ws.set_column(0, 0, 30)
        return

    col_lens = []
    for c_idx, c_name in enumerate(cols):
        disp = c_name.replace("_", " ")
        ws.write_string(0, c_idx, disp, fmt_header)
        col_lens.append(len(disp))

    for r_idx, r in enumerate(cases, start=1):
        ws.set_row(r_idx, 19)
        cur_fmt = fmt_alt if (r_idx % 2 == 1) else fmt_white
        for c_idx, c_name in enumerate(cols):
            val_str = str(r.get(c_name, "") or "").strip()
            if c_name in ("Employee_Code", "DDO") and val_str.endswith(".0"):
                val_str = val_str[:-2]
            if c_name == "Auditor_Status" and val_str:
                val_str = val_str.replace("_", " ").title()
            ws.write_string(r_idx, c_idx, val_str, cur_fmt)
            col_lens[c_idx] = max(col_lens[c_idx], min(45, len(val_str)))

    for c_idx, m_len in enumerate(col_lens):
        ws.set_column(c_idx, c_idx, max(m_len + 3, 12))
