# -*- coding: utf-8 -*-
from PySide6.QtWidgets import QMenu, QMessageBox, QFileDialog, QHeaderView, QStyle, QStyleOptionButton
from PySide6.QtCore import Qt, QThread, Signal, QRect, QObject

import os
import sys
import re
import json
import shutil
import datetime
import time
import subprocess
import csv
import pandas as pd
import xlsxwriter
import numpy as np


def resolve_group_cols(df, group_by_cols=None):
    """
    Resolves grouping columns case-insensitively and ignoring underscores/spaces.
    Matches targets substring-wise against column names.
    If group_by_cols is None or empty, auto-detects primary grouping columns (account, party, benef, ddo).
    """
    if df is None or df.empty:
        return []
        
    df_cols = list(df.columns)
    
    if not group_by_cols:
        group_by_cols = ["account", "partycode", "benef", "ddo"]

    if isinstance(group_by_cols, str):
        group_by_cols = [group_by_cols]
        
    resolved_cols = []
    for target in group_by_cols:
        target_norm = target.lower().replace(" ", "").replace("_", "")
        matched_col = None
        for col in df_cols:
            col_norm = col.lower().replace(" ", "").replace("_", "")
            if target_norm in col_norm or col_norm in target_norm:
                matched_col = col
                break
        if matched_col and matched_col not in resolved_cols:
            resolved_cols.append(matched_col)
            
    return resolved_cols


def insert_group_spacers(df, group_by_cols=None):
    """
    Inserts a blank spacer row (with "-" values) between different groups
    based on the specified grouping columns at the DataFrame level.
    """
    resolved_cols = resolve_group_cols(df, group_by_cols)
    if df is None or df.empty or not resolved_cols:
        return df
        
    df_cols = list(df.columns)
    col_indices = [df_cols.index(col) for col in resolved_cols if col in df_cols]
    
    vals = df.values
    new_rows = []
    prev_key = None
    
    for r_idx in range(len(vals)):
        row = vals[r_idx]
        current_key = tuple(str(row[c_idx]).strip() if not pd.isna(row[c_idx]) else "" for c_idx in col_indices)
        
        if r_idx > 0 and current_key != prev_key:
            new_rows.append(["-"] * len(df_cols))
            
        new_rows.append(row.tolist())
        prev_key = current_key
        
    return pd.DataFrame(new_rows, columns=df_cols)


MAX_ROWS_PER_SHEET = 1000000


def write_flag1_reference_workbook(
    filepath,
    clean_records_df,
    clean_summary_df,
    removed_records_df,
    cleaning_summary_df,
    summary_view_df=None,
    detail_view_df=None,
    mask_sensitive=False,
    progress_callback=None,
):
    """
    Write the exact 4-sheet layout matching single_acc_multi_bene_cleaned.xlsx,
    plus raw Summary View and Detail View sheets appended at the end:
      1. Clean_Records          (group-banded #FFFFFF / #B4C6E7, freeze A2, autofilter)
      2. Clean_Account_Summary  (zebra #FFFFFF / #F2F5F9, live Total formulas, freeze A2, autofilter)
      3. Removed_Records_Audit  (group-banded #FFFFFF / #B4C6E7 + Removal_Reason, freeze A2, autofilter)
      4. Cleaning_Summary       (merged banner, green Kept row, live SUM/% formulas, horizontal BarChart)
      5. Summary View           (raw Check 1 summary view, freeze A2, autofilter)
      6. Detail View            (raw Check 1 detail view, freeze A2, autofilter)
    Masking (first-2 / last-2) runs strictly at cell-write time when mask_sensitive=True and never masks totals.
    """
    total_rows = sum(
        len(d) for d in (clean_records_df, clean_summary_df, removed_records_df, cleaning_summary_df, summary_view_df, detail_view_df) if d is not None
    )
    use_const_mem = total_rows > 250000
    workbook = xlsxwriter.Workbook(filepath, {"constant_memory": use_const_mem})

    # Shared styles matching single_acc_multi_bene_cleaned.xlsx
    hdr_left = workbook.add_format({
        "font_name": "Calibri", "font_size": 11, "bold": True,
        "font_color": "#FFFFFF", "bg_color": "#1F4E79",
        "border": 1, "border_color": "#D9D9D9",
        "align": "left", "valign": "vcenter", "text_wrap": True,
    })
    hdr_center = workbook.add_format({
        "font_name": "Calibri", "font_size": 11, "bold": True,
        "font_color": "#FFFFFF", "bg_color": "#1F4E79",
        "border": 1, "border_color": "#D9D9D9",
        "align": "center", "valign": "vcenter", "text_wrap": True,
    })
    banner_fmt = workbook.add_format({
        "font_name": "Calibri", "font_size": 14, "bold": True,
        "font_color": "#FFFFFF", "bg_color": "#1F4E79",
        "align": "left", "valign": "vcenter",
    })

    def _mk(bg, bold=False, align="left", nf=None, wrap=False):
        cfg = {
            "font_name": "Calibri", "font_size": 11, "bold": bold,
            "font_color": "#000000", "bg_color": bg,
            "border": 1, "border_color": "#D9D9D9",
            "align": align, "valign": "vcenter",
        }
        if nf:
            cfg["num_format"] = nf
        if wrap:
            cfg["text_wrap"] = True
        return workbook.add_format(cfg)

    def _write_record_sheet(sheet_name, df):
        ws = workbook.add_worksheet(sheet_name)
        if df is None or df.empty:
            ws.write(0, 0, "No records", hdr_left)
            return

        # Keep clean reference columns if present; order cleanly without scrambling
        headers = [c for c in df.columns if not str(c).startswith("_") and str(c).lower() != "rowid"]
        work_df = df[headers]

        mask_kinds = None
        keep_indices = list(range(len(headers)))
        if mask_sensitive:
            from services.privacy_masker import classify_columns, mask_cell
            raw_kinds = classify_columns(headers)
            keep_indices = [i for i, k in enumerate(raw_kinds) if k != "drop"]
            headers = [headers[i] for i in keep_indices]
            mask_kinds = [raw_kinds[i] for i in keep_indices]

        ws.set_row(0, 30)
        ws.write_row(0, 0, headers, hdr_left)

        # Column types & widths
        col_widths_map = {
            "party_code": 16, "party_name": 32, "voucher_number": 25,
            "date_of_payment": 17, "amount_paid": 15, "ifsc_code": 15,
            "account_number": 19, "bill_reference_no": 24, "ddo_code": 42,
            "ddo_name": 36, "removal_reason": 38, "beneficiary_cluster": 36,
            "utr_number": 24, "source_file": 24,
        }
        col_types = []
        for idx, h in enumerate(headers):
            hl = str(h).lower().replace(" ", "_")
            w = col_widths_map.get(hl, max(13, min(32, len(str(h)) + 4)))
            ws.set_column(idx, idx, w)
            hcl = hl.replace("_", "").replace(".", "")
            if any(kw in hcl for kw in ("amount", "paid", "refund", "amt", "sum")):
                col_types.append(2)
            elif any(kw in hcl for kw in ("account", "code", "voucher", "vch", "ifsc", "phone", "mobile", "ref", "month", "year", "ddo", "aadhaar", "utr", "cheque", "advice", "efile")):
                col_types.append(1)
            elif hcl in ("sr", "serial", "sno", "srno"):
                col_types.append(3)
            elif "date" in hcl:
                col_types.append(4)
            else:
                col_types.append(0)

        fmt_a = (_mk("#FFFFFF"), _mk("#FFFFFF", nf="0.00", align="right"), _mk("#FFFFFF", align="center"))
        fmt_b = (_mk("#B4C6E7"), _mk("#B4C6E7", nf="0.00", align="right"), _mk("#B4C6E7", align="center"))

        # Group-band alternating colors on UNMASKED Account_Number
        acc_col = next((c for c in work_df.columns if "account" in str(c).lower()), None)
        if acc_col:
            acc_s = work_df[acc_col].astype(str)
            diff_m = acc_s != acc_s.shift(1)
            diff_m.iloc[0] = False
            is_b = (np.cumsum(diff_m.to_numpy(dtype=bool)) % 2 != 0)
        else:
            is_b = np.zeros(len(work_df), dtype=bool)

        for r_i, row in enumerate(work_df.itertuples(index=False, name=None)):
            er = r_i + 1
            f_def, f_amt, f_int = fmt_b if is_b[r_i] else fmt_a
            for out_i in range(len(headers)):
                orig_i = keep_indices[out_i]
                val = row[orig_i]
                if val is None or val is pd.NA or val != val or val == "":
                    ws.write_blank(er, out_i, "", f_def)
                    continue
                if mask_kinds and mask_kinds[out_i]:
                    val = mask_cell(val, mask_kinds[out_i])
                ct = col_types[out_i]
                if ct == 1:
                    s = str(val).strip()
                    if s.endswith(".0"):
                        s = s[:-2]
                    ws.write_string(er, out_i, s, f_def)
                elif ct == 2:
                    try:
                        ws.write_number(er, out_i, float(val), f_amt)
                    except (ValueError, TypeError):
                        ws.write(er, out_i, str(val), f_def)
                elif ct == 3:
                    try:
                        ws.write_number(er, out_i, int(float(val)), f_int)
                    except (ValueError, TypeError):
                        ws.write(er, out_i, str(val), f_def)
                elif ct == 4:
                    s = str(val).strip()
                    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
                    if m_iso:
                        s = f"{int(m_iso.group(3)):02d}/{int(m_iso.group(2)):02d}/{int(m_iso.group(1)):04d}"
                    ws.write_string(er, out_i, s, f_def)
                else:
                    ws.write(er, out_i, str(val), f_def)

        ws.freeze_panes(1, 0)
        ws.autofilter(0, 0, len(work_df), len(headers) - 1)

    try:
        # ── 1. Clean_Records ──────────────────────────────────────────────────
        _write_record_sheet("Clean_Records", clean_records_df)

        # ── 2. Clean_Account_Summary (Exact reference layout + live formulas) ─
        ws_cas = workbook.add_worksheet("Clean_Account_Summary")
        cas_headers = [
            "S.No.", "Account_Number", "IFSC_Code(s)", "Distinct_Beneficiaries",
            "Unique_Names_Count", "Voucher_Count", "Total_Amount_Paid", "DDO_Code(s)",
        ]
        cas_widths = [8, 19, 26, 46, 16, 15, 18, 55]
        cas_hdr_fmts = [hdr_center, hdr_left, hdr_left, hdr_left, hdr_center, hdr_center, hdr_left, hdr_left]
        ws_cas.set_row(0, 28)
        for ci, (h, w, hf) in enumerate(zip(cas_headers, cas_widths, cas_hdr_fmts)):
            ws_cas.set_column(ci, ci, w)
            ws_cas.write(0, ci, h, hf)

        cas_data = pd.DataFrame(columns=cas_headers)
        if clean_summary_df is not None and not clean_summary_df.empty:
            cas_data = clean_summary_df[clean_summary_df["S.No."].astype(str).str.strip().str.lower() != "total"].reset_index(drop=True)

        mask_acc_fn = None
        if mask_sensitive:
            from services.privacy_masker import mask_account_value as mask_acc_fn

        zebra = [
            (_mk("#FFFFFF", align="center"), _mk("#FFFFFF", align="left"), _mk("#FFFFFF", align="left", wrap=True), _mk("#FFFFFF", align="right", nf="0.00")),
            (_mk("#F2F5F9", align="center"), _mk("#F2F5F9", align="left"), _mk("#F2F5F9", align="left", wrap=True), _mk("#F2F5F9", align="right", nf="0.00")),
        ]
        for r_i, row in cas_data.iterrows():
            er = r_i + 1
            ws_cas.set_row(er, 30)
            f_c, f_l, f_w, f_amt = zebra[r_i % 2]
            acc_v = str(row.get("Account_Number", "") or "").strip()
            if acc_v.endswith(".0"):
                acc_v = acc_v[:-2]
            if mask_acc_fn:
                acc_v = str(mask_acc_fn(acc_v))
            ws_cas.write_number(er, 0, r_i + 1, f_c)
            ws_cas.write_string(er, 1, acc_v, f_l)
            ws_cas.write_string(er, 2, str(row.get("IFSC_Code(s)", "") or ""), f_l)
            ws_cas.write_string(er, 3, str(row.get("Distinct_Beneficiaries", "") or ""), f_w)
            try:
                ws_cas.write_number(er, 4, int(float(row.get("Unique_Names_Count", 0) or 0)), f_c)
            except (ValueError, TypeError):
                ws_cas.write(er, 4, str(row.get("Unique_Names_Count", "") or ""), f_c)
            try:
                ws_cas.write_number(er, 5, int(float(row.get("Voucher_Count", 0) or 0)), f_c)
            except (ValueError, TypeError):
                ws_cas.write(er, 5, str(row.get("Voucher_Count", "") or ""), f_c)
            try:
                ws_cas.write_number(er, 6, float(row.get("Total_Amount_Paid", 0) or 0), f_amt)
            except (ValueError, TypeError):
                ws_cas.write(er, 6, 0.0, f_amt)
            ws_cas.write_string(er, 7, str(row.get("DDO_Code(s)", "") or ""), f_w)

        n_cas = len(cas_data)
        tot_r_cas = n_cas + 1
        ft_c = _mk("#D9E1F2", bold=True, align="center")
        ft_l = _mk("#D9E1F2", bold=True, align="left")
        ft_amt = _mk("#D9E1F2", bold=True, align="right", nf="0.00")
        ws_cas.set_row(tot_r_cas, 24)
        ws_cas.write(tot_r_cas, 0, "Total", ft_c)
        if n_cas > 0:
            ws_cas.write_formula(tot_r_cas, 1, f"=COUNTA(B2:B{n_cas + 1})", ft_c, value=n_cas)
            ws_cas.write_formula(tot_r_cas, 5, f"=SUM(F2:F{n_cas + 1})", ft_c, value=int(pd.to_numeric(cas_data["Voucher_Count"], errors="coerce").fillna(0).sum()))
            ws_cas.write_formula(tot_r_cas, 6, f"=SUM(G2:G{n_cas + 1})", ft_amt, value=round(float(pd.to_numeric(cas_data["Total_Amount_Paid"], errors="coerce").fillna(0).sum()), 2))
        else:
            ws_cas.write_number(tot_r_cas, 1, 0, ft_c)
            ws_cas.write_number(tot_r_cas, 5, 0, ft_c)
            ws_cas.write_number(tot_r_cas, 6, 0.0, ft_amt)
        for empty_c in (2, 3, 4, 7):
            ws_cas.write_blank(tot_r_cas, empty_c, "", ft_l)
        ws_cas.freeze_panes(1, 0)
        if n_cas > 0:
            ws_cas.autofilter(0, 0, n_cas, 7)

        # ── 3. Removed_Records_Audit ──────────────────────────────────────────
        _write_record_sheet("Removed_Records_Audit", removed_records_df)

        # ── 4. Cleaning_Summary (Banner + KPI Table + Live Formulas + BarChart)
        ws_kpi = workbook.add_worksheet("Cleaning_Summary")
        kpi_widths = [42, 20, 16, 15, 20, 15]
        for ci, w in enumerate(kpi_widths):
            ws_kpi.set_column(ci, ci, w)
        ws_kpi.set_row(0, 32)
        ws_kpi.merge_range("A1:F1", "Single Account Multi-Beneficiary — Data Cleaning Summary", banner_fmt)
        ws_kpi.set_row(2, 26)
        kpi_headers = ["Category", "Action", "Account_Blocks", "Voucher_Rows", "Total_Amount_Paid", "% of Accounts"]
        kpi_hfmts = [hdr_left, hdr_center, hdr_center, hdr_center, hdr_center, hdr_center]
        for ci, (h, hf) in enumerate(zip(kpi_headers, kpi_hfmts)):
            ws_kpi.write(2, ci, h, hf)

        kpi_rows_df = pd.DataFrame(columns=kpi_headers)
        if cleaning_summary_df is not None and not cleaning_summary_df.empty:
            kpi_rows_df = cleaning_summary_df[
                ~cleaning_summary_df["Category"].astype(str).str.startswith("Total")
            ].reset_index(drop=True)

        n_kpi = len(kpi_rows_df)
        tot_r_excel = 4 + n_kpi  # 1-indexed Excel row number for Total
        tot_blocks_py = int(pd.to_numeric(kpi_rows_df["Account_Blocks"], errors="coerce").fillna(0).sum()) if n_kpi else 0
        tot_vchs_py = int(pd.to_numeric(kpi_rows_df["Voucher_Rows"], errors="coerce").fillna(0).sum()) if n_kpi else 0
        tot_amt_py = round(float(pd.to_numeric(kpi_rows_df["Total_Amount_Paid"], errors="coerce").fillna(0).sum()), 2) if n_kpi else 0.0

        kept_fmts = (
            _mk("#E2EFDA", bold=True, align="left"),
            _mk("#E2EFDA", bold=True, align="center"),
            _mk("#E2EFDA", bold=True, align="center"),
            _mk("#E2EFDA", bold=True, align="center"),
            _mk("#E2EFDA", bold=True, align="right", nf="0.00"),
            _mk("#E2EFDA", bold=True, align="center", nf="0.0%"),
        )
        rem_fmts_w = (
            _mk("#FFFFFF", align="left"),
            _mk("#FFFFFF", align="center"),
            _mk("#FFFFFF", align="center"),
            _mk("#FFFFFF", align="center"),
            _mk("#FFFFFF", align="right", nf="0.00"),
            _mk("#FFFFFF", align="center", nf="0.0%"),
        )
        rem_fmts_s = (
            _mk("#F2F5F9", align="left"),
            _mk("#F2F5F9", align="center"),
            _mk("#F2F5F9", align="center"),
            _mk("#F2F5F9", align="center"),
            _mk("#F2F5F9", align="right", nf="0.00"),
            _mk("#F2F5F9", align="center", nf="0.0%"),
        )

        for r_i, kr in kpi_rows_df.iterrows():
            er = 3 + r_i  # 0-indexed xlsxwriter row (row 4 in Excel)
            excel_r = er + 1
            ws_kpi.set_row(er, 22)
            is_kept = "KEPT" in str(kr.get("Action", "")).upper()
            f_cat, f_act, f_blk, f_vch, f_amt, f_pct = kept_fmts if is_kept else (rem_fmts_w if r_i % 2 == 1 else rem_fmts_s)
            blk_v = int(pd.to_numeric(kr.get("Account_Blocks", 0), errors="coerce") or 0)
            vch_v = int(pd.to_numeric(kr.get("Voucher_Rows", 0), errors="coerce") or 0)
            amt_v = round(float(pd.to_numeric(kr.get("Total_Amount_Paid", 0.0), errors="coerce") or 0.0), 2)
            pct_v = (blk_v / tot_blocks_py) if tot_blocks_py else 0.0
            ws_kpi.write(er, 0, str(kr.get("Category", "")), f_cat)
            ws_kpi.write(er, 1, str(kr.get("Action", "")), f_act)
            ws_kpi.write_number(er, 2, blk_v, f_blk)
            ws_kpi.write_number(er, 3, vch_v, f_vch)
            ws_kpi.write_number(er, 4, amt_v, f_amt)
            ws_kpi.write_formula(er, 5, f"=IF($C${tot_r_excel}>0,C{excel_r}/$C${tot_r_excel},0)", f_pct, value=pct_v)

        tot_er = 3 + n_kpi
        last_cat_excel = 3 + n_kpi
        kt_l = _mk("#D9E1F2", bold=True, align="left")
        kt_c = _mk("#D9E1F2", bold=True, align="center")
        kt_amt = _mk("#D9E1F2", bold=True, align="right", nf="0.00")
        kt_pct = _mk("#D9E1F2", bold=True, align="center", nf="0.0%")
        ws_kpi.set_row(tot_er, 24)
        ws_kpi.write(tot_er, 0, "Total (Original Dataset)", kt_l)
        ws_kpi.write(tot_er, 1, "—", kt_c)
        if n_kpi > 0:
            ws_kpi.write_formula(tot_er, 2, f"=SUM(C4:C{last_cat_excel})", kt_c, value=tot_blocks_py)
            ws_kpi.write_formula(tot_er, 3, f"=SUM(D4:D{last_cat_excel})", kt_c, value=tot_vchs_py)
            ws_kpi.write_formula(tot_er, 4, f"=SUM(E4:E{last_cat_excel})", kt_amt, value=tot_amt_py)
            ws_kpi.write_formula(tot_er, 5, f"=SUM(F4:F{last_cat_excel})", kt_pct, value=1.0 if tot_blocks_py else 0.0)
        else:
            ws_kpi.write_number(tot_er, 2, 0, kt_c)
            ws_kpi.write_number(tot_er, 3, 0, kt_c)
            ws_kpi.write_number(tot_er, 4, 0.0, kt_amt)
            ws_kpi.write_number(tot_er, 5, 0.0, kt_pct)

        # Horizontal Bar Chart matching single_acc_multi_bene_cleaned.xlsx
        if n_kpi > 0:
            chart = workbook.add_chart({"type": "bar"})
            pts = [{"fill": {"color": "#70AD47"}} if "KEPT" in str(kpi_rows_df.iloc[i].get("Action", "")).upper() else {"fill": {"color": "#4472C4"}} for i in range(n_kpi)]
            chart.add_series({
                "name": "=Cleaning_Summary!$C$3",
                "categories": f"=Cleaning_Summary!$A$4:$A${last_cat_excel}",
                "values": f"=Cleaning_Summary!$C$4:$C${last_cat_excel}",
                "points": pts,
                "data_labels": {"value": True},
            })
            chart.set_title({"name": "Account Blocks Breakdown (Kept vs Removed)"})
            chart.set_legend({"none": True})
            chart.set_x_axis({"name": "Account Blocks"})
            chart.set_y_axis({"reverse": True})
            chart.set_size({"width": 600, "height": 300})
            ws_kpi.insert_chart(tot_er + 2, 0, chart)

        # ── 5 & 6. Raw Summary View and Detail View (preserved as requested) ─
        if summary_view_df is not None and not summary_view_df.empty:
            _write_record_sheet("Summary View", summary_view_df)
        if detail_view_df is not None and not detail_view_df.empty:
            _write_record_sheet("Detail View", detail_view_df)

        if progress_callback:
            progress_callback(100)
        return True
    finally:
        workbook.close()


def stream_to_excel(filepath, df_data, group_by_cols=None, progress_callback=None, cancel_check=None, mask_sensitive=False):
    if not isinstance(df_data, dict):
        df_dict = {"Sheet1": df_data}
    else:
        df_dict = df_data
        
    total_rows = sum(len(df) for df in df_dict.values() if df is not None)
    if total_rows == 0:
        total_rows = 1
        
    rows_written = 0
    workbook = xlsxwriter.Workbook(filepath, {'constant_memory': True})
    
    # Premium Header style
    header_format = workbook.add_format({
        'bold': True,
        'bg_color': '#1F4E79',
        'font_color': '#FFFFFF',
        'border': 1,
        'border_color': '#D9D9D9',
        'align': 'left',
        'valign': 'vcenter'
    })
    
    # Group A (White bg)
    fmt_a_def = workbook.add_format({'bg_color': '#FFFFFF', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter'})
    fmt_a_int = workbook.add_format({'bg_color': '#FFFFFF', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter', 'num_format': '#,##0'})
    fmt_a_flt = workbook.add_format({'bg_color': '#FFFFFF', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter', 'num_format': '#,##0.00'})
    
    # Group B (Soft Accent Blue bg)
    fmt_b_def = workbook.add_format({'bg_color': '#B4C6E7', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter'})
    fmt_b_int = workbook.add_format({'bg_color': '#B4C6E7', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter', 'num_format': '#,##0'})
    fmt_b_flt = workbook.add_format({'bg_color': '#B4C6E7', 'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter', 'num_format': '#,##0.00'})

    try:
        expanded_sheets = []
        for s_name, s_df in df_dict.items():
            if s_df is None or s_df.empty:
                continue

            # Canonical column sorting with DDO and Source_File positioning
            # Preserve exact curated column order for Clean_Account_Summary and Cleaning_Summary
            _preserve_order = str(s_name) in ("Clean_Account_Summary", "Cleaning_Summary")
            if not _preserve_order:
                try:
                    import ddo_helper
                    first_few = [str(c).lower().replace(" ", "_") for c in s_df.columns[:4]]
                    prioritize_ddo = any("ddo" in c for c in first_few)
                    cols_sorted = ddo_helper.canonical_column_sort(s_df.columns, prioritize_ddo=prioritize_ddo)
                    if cols_sorted:
                        s_df = s_df[cols_sorted]
                except Exception:
                    if 'Source_File' in s_df.columns:
                        cols = [c for c in s_df.columns if c != 'Source_File'] + ['Source_File']
                        s_df = s_df[cols]
                    ddo_cols = [c for c in ['DDO_Code', 'DDO Code', 'DDO_Name', 'DDO Name'] if c in s_df.columns]
                    if ddo_cols:
                        acc_col = next((c for c in s_df.columns if "account" in str(c).lower() or str(c).lower() in ("acc", "acc_no")), None)
                        other_cols = [c for c in s_df.columns if c not in ddo_cols]
                        if acc_col and acc_col in other_cols:
                            acc_idx = other_cols.index(acc_col) + 1
                            s_df = s_df[other_cols[:acc_idx] + ddo_cols + other_cols[acc_idx:]]

            n = len(s_df)
            if n > MAX_ROWS_PER_SHEET:
                num_parts = (n + MAX_ROWS_PER_SHEET - 1) // MAX_ROWS_PER_SHEET
                for p in range(num_parts):
                    part_title = f"{s_name} - Part {p + 1}"
                    if len(part_title) > 31:
                        part_title = f"{s_name[:22]} - Part {p + 1}"
                    sub_df = s_df.iloc[p * MAX_ROWS_PER_SHEET : (p + 1) * MAX_ROWS_PER_SHEET]
                    expanded_sheets.append((part_title, sub_df))
            else:
                expanded_sheets.append((s_name, s_df))

        for sheet_name, df in expanded_sheets:
            worksheet = workbook.add_worksheet(sheet_name)
            
            headers = list(df.columns)
            mask_kinds = None
            keep_indices = list(range(len(headers)))
            if mask_sensitive:
                from services.privacy_masker import classify_columns, mask_cell
                raw_kinds = classify_columns(headers)
                keep_indices = [i for i, k in enumerate(raw_kinds) if k != "drop"]
                headers = [headers[i] for i in keep_indices]
                mask_kinds = [raw_kinds[i] for i in keep_indices]

            worksheet.write_row(0, 0, headers, header_format)
            worksheet.set_row(0, 24)
            
            resolved_cols = resolve_group_cols(df, group_by_cols)
            col_indices = [df.columns.get_loc(col) for col in resolved_cols if col in df.columns]

            # Precompute column classification codes:
            # 1: id_str (accounts, vouchers), 2: amount_flt, 3: sr_int, 0: default
            col_types = []
            for col_name in headers:
                cl = str(col_name).lower().replace(" ", "").replace("_", "").replace(".", "")
                if any(kw in cl for kw in ["amount", "paid", "refund", "amt", "sum", "total_amt"]):
                    col_types.append(2)
                elif any(kw in cl for kw in ["account", "code", "voucher", "vch", "ifsc", "phone", "mobile", "ref", "month", "year", "mhcd", "vno", "gncd", "ghcd", "shcd", "dhcd", "sdcd", "ddo", "aadhaar", "aadhar", "adhaar"]):
                    col_types.append(1)
                elif any(kw in cl for kw in ["sr", "serial", "sno", "s.no"]):
                    col_types.append(3)
                elif any(kw in cl for kw in ["date", "dob", "doj"]):
                    col_types.append(4)
                else:
                    col_types.append(0)

            # Precompute formats per column to avoid conditionals in the loop
            col_fmts_a = [fmt_a_flt if ct == 2 else (fmt_a_int if ct == 3 else fmt_a_def) for ct in col_types]
            col_fmts_b = [fmt_b_flt if ct == 2 else (fmt_b_int if ct == 3 else fmt_b_def) for ct in col_types]
            
            n_rows = len(df)
            n_cols = len(headers)

            # Fast vectorized group identification on REAL (unmasked) group columns BEFORE masking
            if col_indices and n_rows > 0:
                group_sub = df.iloc[:, col_indices].astype(str)
                diff_mask = (group_sub != group_sub.shift(1)).any(axis=1)
                diff_mask.iloc[0] = False
                group_ids = np.cumsum(diff_mask.to_numpy(dtype=bool))
                is_group_b = (group_ids % 2 != 0)
            else:
                is_group_b = np.zeros(n_rows, dtype=bool)

            current_excel_row = 1
            ws_write_blank = worksheet.write_blank
            ws_write_string = worksheet.write_string
            ws_write_number = worksheet.write_number
            ws_write = worksheet.write

            sno_orig_idx = df.columns.get_loc("S.No.") if "S.No." in df.columns else -1
            # Direct tuple stream: Bypasses df.values memory duplication
            for r_idx, row in enumerate(df.itertuples(index=False, name=None)):
                if cancel_check and r_idx % 2500 == 0 and cancel_check():
                    workbook.close()
                    try:
                        if os.path.exists(filepath):
                            os.remove(filepath)
                    except Exception:
                        pass
                    return False

                row_fmts = col_fmts_b if is_group_b[r_idx] else col_fmts_a
                is_total_summary_row = (sheet_name == "Clean_Account_Summary" and sno_orig_idx >= 0 and str(row[sno_orig_idx]).strip() == "Total")

                for out_i in range(n_cols):
                    orig_i = keep_indices[out_i]
                    val = row[orig_i]
                    fmt = row_fmts[out_i]

                    # Fast single-opcode check for empty / pd.NA / NaN
                    if val is None or val is pd.NA or val != val or val == "":
                        ws_write_blank(current_excel_row, out_i, '', fmt)
                        continue

                    if mask_kinds and mask_kinds[out_i] and not is_total_summary_row:
                        val = mask_cell(val, mask_kinds[out_i])

                    ctype = col_types[out_i]
                    if ctype == 1:
                        # Strings/Accounts: preserve leading zeroes and prevent scientific notation
                        s = str(val).strip()
                        if s.endswith('.0'):
                            s = s[:-2]
                        ws_write_string(current_excel_row, out_i, s, fmt)
                    elif ctype == 2:
                        try:
                            ws_write_number(current_excel_row, out_i, float(val), fmt)
                        except (ValueError, TypeError):
                            ws_write(current_excel_row, out_i, str(val), fmt)
                    elif ctype == 3:
                        try:
                            ws_write_number(current_excel_row, out_i, int(float(val)), fmt)
                        except (ValueError, TypeError):
                            ws_write(current_excel_row, out_i, str(val), fmt)
                    elif ctype == 4:
                        s = str(val).strip()
                        m_iso = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
                        if m_iso:
                            s = f"{int(m_iso.group(3)):02d}/{int(m_iso.group(2)):02d}/{int(m_iso.group(1)):04d}"
                        elif re.match(r'^\d{1,2}-\d{1,2}-\d{4}', s):
                            p = s.split('-')
                            s = f"{int(p[0]):02d}/{int(p[1]):02d}/{p[2]}"
                        ws_write_string(current_excel_row, out_i, s, fmt)
                    elif isinstance(val, (int, np.integer)):
                        ws_write_number(current_excel_row, out_i, int(val), fmt)
                    elif isinstance(val, (float, np.floating)):
                        ws_write_number(current_excel_row, out_i, float(val), fmt)
                    else:
                        ws_write(current_excel_row, out_i, str(val), fmt)

                current_excel_row += 1
                rows_written += 1
                if progress_callback and rows_written % 5000 == 0:
                    progress_callback(rows_written, total_rows)

        if progress_callback:
            progress_callback(total_rows, total_rows)

    finally:
        if not getattr(workbook, "fileclosed", False):
            workbook.close()
        # Clean up in-memory references and trigger garbage collection immediately
        import gc
        gc.collect()


def stream_to_csv_text(filepath, df_data, format_type, group_by_cols=None, progress_callback=None, mask_sensitive=False):
    if isinstance(df_data, dict):
        if "Detail View" in df_data and df_data["Detail View"] is not None:
            df = df_data["Detail View"]
            apply_spacers = False
        else:
            first_key = list(df_data.keys())[0]
            df = df_data[first_key]
            apply_spacers = (first_key == "Raw Flagged Rows")
    else:
        df = df_data
        apply_spacers = True
        
    total_rows = len(df)
    if total_rows == 0:
        total_rows = 1
        
    delimiter = '\t' if format_type == "Text" else ','

    try:
        import ddo_helper
        first_few = [str(c).lower().replace(" ", "_") for c in df.columns[:4]]
        prioritize_ddo = any("ddo" in c for c in first_few)
        cols_sorted = ddo_helper.canonical_column_sort(df.columns, prioritize_ddo=prioritize_ddo)
        if cols_sorted:
            df = df[cols_sorted]
    except Exception:
        pass
    
    if mask_sensitive:
        from services.privacy_masker import mask_dataframe
        df = mask_dataframe(df, mask_sensitive=True)

    with open(filepath, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f, delimiter=delimiter)
        
        headers = list(df.columns)
        writer.writerow(headers)
        
        resolved_cols = []
        if group_by_cols and apply_spacers:
            resolved_cols = resolve_group_cols(df, group_by_cols)
            
        col_indices = [df.columns.get_loc(col) for col in resolved_cols if col in df.columns]
        
        vals = df.values
        n_rows, n_cols = vals.shape

        # Precompute column classifications once outside the row loop (eliminates millions of string ops)
        col_is_id = []
        col_is_sr = []
        for col_name in headers:
            col_name_lower = str(col_name).lower().replace(" ", "").replace("_", "").replace(".", "")
            is_id = any(kw in col_name_lower for kw in ["account", "code", "voucher", "vch", "ifsc", "phone", "mobile", "ref"])
            is_sr = any(kw in col_name_lower for kw in ["sr", "serial", "sno", "s.no"])
            col_is_id.append(is_id)
            col_is_sr.append(is_sr)
        
        prev_key = None
        rows_written = 0
        
        for r_idx in range(n_rows):
            row_val = vals[r_idx]
            
            cleaned_row = []
            for c_idx, val in enumerate(row_val):
                is_id_col = col_is_id[c_idx]
                is_sr_col = col_is_sr[c_idx]
                
                if pd.isna(val) or str(val) == "NaT":
                    cleaned_row.append("")
                elif is_id_col:
                    val_str = ""
                    if isinstance(val, (float, np.floating)):
                        if val.is_integer():
                            val_str = str(int(val))
                        else:
                            val_str = str(val)
                    elif isinstance(val, (int, np.integer)):
                        val_str = str(int(val))
                    else:
                        val_str = str(val).strip()
                    cleaned_row.append(val_str)
                elif is_sr_col:
                    try:
                        val_int = int(float(val))
                        cleaned_row.append(str(val_int))
                    except Exception:
                        cleaned_row.append(str(val))
                elif isinstance(val, (float, np.floating)):
                    if val.is_integer():
                        cleaned_row.append(str(int(val)))
                    else:
                        cleaned_row.append(str(val))
                else:
                    cleaned_row.append(str(val))
                    
            writer.writerow(cleaned_row)
            
            rows_written += 1
            if progress_callback and rows_written % 5000 == 0:
                progress_callback(rows_written, total_rows)
                
        if progress_callback:
            progress_callback(total_rows, total_rows)


class ExportWorker(QThread):
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, df_data, format_type, filepath, group_by_cols=None):
        super().__init__()
        self.df_data = df_data
        self.format_type = format_type
        self.filepath = filepath
        self.group_by_cols = group_by_cols

    def run(self):
        try:
            self.progress.emit(5, "Preparing export...")
            time.sleep(0.1)
            
            def progress_cb(written, total):
                percent = 15 + int((written / total) * 70)
                percent = min(85, max(15, percent))
                self.progress.emit(percent, f"Writing to {self.format_type}: {percent}%...")
                
            self.progress.emit(15, f"Writing to {self.format_type}...")
            
            if self.format_type == "Excel":
                stream_to_excel(self.filepath, self.df_data, self.group_by_cols, progress_cb)
            else:
                stream_to_csv_text(self.filepath, self.df_data, self.format_type, self.group_by_cols, progress_cb)
                
            self.progress.emit(90, "Finalizing file...")
            time.sleep(0.2)
            self.progress.emit(100, "Export complete!")
            time.sleep(0.1)
            
            self.finished.emit(True, "")
        except Exception as e:
            self.finished.emit(False, str(e))


class ExportReceiver(QObject):
    def __init__(self, main_win, filepath, format_type, button_widget):
        super().__init__()
        self.main_win = main_win
        self.filepath = filepath
        self.format_type = format_type
        self.button_widget = button_widget

    def on_progress(self, percent, text):
        if hasattr(self.main_win, "update_progress_overlay"):
            self.main_win.update_progress_overlay(percent, text)

    def on_finished(self, success, err_msg):
        if hasattr(self.main_win, "end_progress_overlay"):
            self.main_win.end_progress_overlay()
        if success:
            ans = QMessageBox.question(
                self.main_win,
                "Export Completed",
                "Data Export Completed Successfully. Do you want to open the file?",
                QMessageBox.Yes | QMessageBox.No
            )
            if ans == QMessageBox.Yes:
                try:
                    import os
                    os.startfile(self.filepath)
                except Exception as e:
                    QMessageBox.warning(self.main_win, "Error Opening File", f"Could not open file:\n\n{e}")
        else:
            QMessageBox.critical(self.main_win, "Export Error", f"Failed to export to {self.format_type}:\n\n{err_msg}")
        self.button_widget._export_worker = None
        self.button_widget._export_receiver = None


def export_file(button_widget, df_data, format_type, default_filename, group_by_cols=None):
    # Walk up the widget tree to find the parent that has progress overlay methods
    main_win = button_widget
    while main_win is not None:
        if hasattr(main_win, "start_progress_overlay"):
            break
        main_win = main_win.parent()
    if main_win is None:
        main_win = button_widget.window()
    
    if format_type == "Excel":
        ext = ".xlsx"
        filter_str = "Excel files (*.xlsx);;All files (*.*)"
    elif format_type == "CSV":
        ext = ".csv"
        filter_str = "CSV files (*.csv);;All files (*.*)"
    else:
        ext = ".txt"
        filter_str = "Text files (*.txt);;All files (*.*)"
        
    filepath, _ = QFileDialog.getSaveFileName(
        main_win,
        f"Export to {format_type}",
        f"{default_filename}{ext}",
        filter_str
    )
    
    if not filepath:
        return
        
    if hasattr(main_win, "start_progress_overlay"):
        main_win.start_progress_overlay(f"Exporting to {format_type}... Please wait.")
        
    # Create thread-safe worker and receiver, holding references to prevent garbage collection
    worker = ExportWorker(df_data, format_type, filepath, group_by_cols)
    receiver = ExportReceiver(main_win, filepath, format_type, button_widget)
    
    button_widget._export_worker = worker
    button_widget._export_receiver = receiver
    
    worker.progress.connect(receiver.on_progress, Qt.QueuedConnection)
    worker.finished.connect(receiver.on_finished, Qt.QueuedConnection)
    worker.start()


def show_export_menu(button_widget, df_data, default_filename="export", group_by_cols=None):
    if isinstance(df_data, dict):
        is_empty = all(df.empty for df in df_data.values())
    else:
        is_empty = df_data is None or df_data.empty

    if is_empty:
        QMessageBox.warning(button_widget.window(), "No Data", "There is no data to export.")
        return

    menu = QMenu(button_widget)
    menu.setObjectName("export_menu")
    menu.setStyleSheet("""
        QMenu#export_menu {
            background-color: #17191d;
            border: 1px solid #4b4f57;
            border-radius: 4px;
            padding: 4px;
        }
        QMenu#export_menu::item {
            padding: 6px 20px;
            color: #f0f0f0;
        }
        QMenu#export_menu::item:selected {
            background-color: #0288d1;
            color: white;
        }
    """)
    
    act_excel = menu.addAction("Excel")
    act_csv = menu.addAction("CSV")
    act_text = menu.addAction("Text")
    
    # Show menu right below button
    pos = button_widget.mapToGlobal(button_widget.rect().bottomLeft())
    selected_action = menu.exec(pos)
    
    if selected_action == act_excel:
        export_file(button_widget, df_data, "Excel", default_filename, group_by_cols)
    elif selected_action == act_csv:
        export_file(button_widget, df_data, "CSV", default_filename, group_by_cols)
    elif selected_action == act_text:
        export_file(button_widget, df_data, "Text", default_filename, group_by_cols)


class CheckBoxHeader(QHeaderView):
    clicked = Signal(bool)

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.isChecked = True

    def paintSection(self, painter, rect, logicalIndex):
        painter.save()
        super().paintSection(painter, rect, logicalIndex)
        painter.restore()

        if logicalIndex == 0:
            option = QStyleOptionButton()
            box_width = 14
            box_height = 14
            x = rect.left() + (rect.width() - box_width) // 2
            y = rect.top() + (rect.height() - box_height) // 2
            option.rect = QRect(x, y, box_width, box_height)
            option.state = QStyle.State_Enabled
            if self.isChecked:
                option.state |= QStyle.State_On
            else:
                option.state |= QStyle.State_Off
            self.style().drawControl(QStyle.CE_CheckBox, option, painter)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.pos() if hasattr(event, "pos") else event.position().toPoint()
            logicalIndex = self.logicalIndexAt(pos)
            if logicalIndex == 0:
                self.isChecked = not self.isChecked
                self.viewport().update()
                self.clicked.emit(self.isChecked)
                return
        super().mousePressEvent(event)

    def setChecked(self, checked):
        if self.isChecked != checked:
            self.isChecked = checked
            self.viewport().update()


def setup_header_checkbox(ui_instance, table_view, toggle_callback, update_callback_attr="_update_header_checkbox_state"):
    # Store reference to toggle_callback
    ui_instance.header_cb_toggle = toggle_callback

    # Create the custom header if not already set
    header = table_view.horizontalHeader()
    if not isinstance(header, CheckBoxHeader):
        custom_header = CheckBoxHeader(Qt.Horizontal, table_view)
        custom_header.setSectionsClickable(True)
        custom_header.setHighlightSections(True)
        table_view.setHorizontalHeader(custom_header)
        custom_header.setVisible(True)
        header = custom_header
        
        # Connect clicked signal to toggle_callback
        header.clicked.connect(ui_instance.header_cb_toggle)

        # Reconnect SheetFilterManager if it exists on ui_instance
        if hasattr(ui_instance, "_filter_manager") and ui_instance._filter_manager is not None:
            ui_instance._filter_manager.setup_headings()

    def update_state():
        model = table_view.model()
        if not model:
            return

        if hasattr(model, "_df") and model._df is not None:
            df = model._df
        elif hasattr(ui_instance, "_result") and ui_instance._result:
            if hasattr(ui_instance, "_current_view") and ui_instance._current_view == "raw":
                df = ui_instance._result.get("raw_flagged_df", None)
            else:
                df = ui_instance._result.get("flagged_df", None)
        elif hasattr(ui_instance, "df"):
            df = ui_instance.df
        else:
            return

        if df is None or df.empty or not hasattr(ui_instance, "row_idx_map") or not ui_instance.row_idx_map:
            return

        all_checked = True
        has_any = False
        for orig_idx in ui_instance.row_idx_map:
            if orig_idx is not None and not isinstance(orig_idx, dict):
                has_any = True
                if "_selected" in df.columns:
                    try:
                        if not df.at[orig_idx, "_selected"]:
                            all_checked = False
                            break
                    except Exception as e:
                        print(f"[DEBUG update_state] Exception during checkbox sync: {e}")
                        print(f"  orig_idx: {orig_idx} (type: {type(orig_idx)})")
                        print(f"  df type: {type(df)}")
                        print(f"  df shape: {df.shape}")
                        print(f"  df index: {df.index}")
                        print(f"  df columns: {df.columns}")
                        print(f"  row_idx_map: {ui_instance.row_idx_map}")
                        raise e
                else:
                    all_checked = False
                    break

        header = table_view.horizontalHeader()
        if hasattr(header, "setChecked"):
            header.setChecked(all_checked if has_any else False)

    setattr(ui_instance, update_callback_attr, update_state)


def auto_fit_columns(table_view):
    model = table_view.model()
    if not model:
        return
        
    col_count = model.columnCount()
    row_count = model.rowCount()
    
    # If it is a PandasTableModel, use fast character length estimation
    if hasattr(model, "display_rows") and hasattr(model, "headers_list"):
        sample_size = min(100, row_count)
        for col_idx in range(col_count):
            header_text = str(model.headers_list[col_idx] or "").strip()
            clean_header = header_text.replace("  ▲", "").replace("  ▼", "").replace("  [🔍]", "").strip()
            if clean_header == "e":
                table_view.setColumnWidth(col_idx, 35)
                continue
            if clean_header.lower() == "party name":
                table_view.setColumnWidth(col_idx, 250)
                continue
                
            max_len = len(clean_header)
            for r_idx in range(sample_size):
                if r_idx < len(model.display_rows) and col_idx < len(model.display_rows[r_idx]):
                    val = str(model.display_rows[r_idx][col_idx] or "")
                    max_len = max(max_len, len(val))
                
            if col_idx == 0:
                pixel_width = max(45, max_len * 8 + 15)
            else:
                pixel_width = max(80, min(300, max_len * 8 + 15))
            table_view.setColumnWidth(col_idx, pixel_width)
    else:
        # Fallback to standard resize but only for small row count to prevent lag
        for col_idx in range(col_count):
            header_text = str(model.headerData(col_idx, Qt.Horizontal, Qt.DisplayRole) or "").strip()
            clean_header = header_text.replace("  ▲", "").replace("  ▼", "").replace("  [🔍]", "").strip()
            if clean_header == "📁":
                table_view.setColumnWidth(col_idx, 35)
                continue
            if clean_header == "e":
                table_view.setColumnWidth(col_idx, 30)
                continue
            if clean_header.lower() == "party name":
                table_view.setColumnWidth(col_idx, 250)
            else:
                if row_count < 200:
                    table_view.resizeColumnToContents(col_idx)
                    if col_idx == 0:
                        table_view.setColumnWidth(col_idx, max(45, table_view.columnWidth(col_idx)))
                    else:
                        table_view.setColumnWidth(col_idx, max(80, table_view.columnWidth(col_idx)))
                else:
                    table_view.setColumnWidth(col_idx, 150 if col_idx > 0 else 45)


def clean_folder_name(s):
    import re
    return re.sub(r'[\/\\:\*\?"<>\|]', '_', str(s)).strip()


def parse_date_part_to_m_lbl(date_part):
    import re
    date_part = str(date_part).strip()
    m_val = None
    y_val = None
    
    m_match = re.match(r'^(\d{2})', date_part)
    if m_match:
        m_val = int(m_match.group(1))
    
    fy_match = re.search(r'(\d{4})\s*-\s*(\d{2})', date_part)
    if fy_match:
        fy_start = int(fy_match.group(1))
        fy_end = 2000 + int(fy_match.group(2))
        if m_val is not None and 1 <= m_val <= 3:
            y_val = fy_end
        else:
            y_val = fy_start
    else:
        yr_match = re.search(r'\d{4}', date_part)
        if yr_match:
            y_val = int(yr_match.group(0))
            
    if m_val and y_val:
        return f"{m_val:02d}_{y_val}"
    return date_part


def get_voucher_folder_name(row_data):
    import datetime
    cols = [str(c).lower() for c in row_data.index]
    col_map = {str(c).lower(): c for c in row_data.index}
    
    sr_col = next((col_map[c] for c in cols if "s.no" in c or "s. no" in c or "s no" in c or "sr.no" in c or "sr. no" in c or "sr no" in c or "sno" in c or "srno" in c or "serial" in c), None)
    sr_val = ""
    if sr_col:
        sr_val = str(row_data.get(sr_col, "")).strip()
        if sr_val.endswith(".0"):
            sr_val = sr_val[:-2]
    else:
        if hasattr(row_data, "name") and isinstance(row_data.name, (int, float)):
            sr_val = str(int(row_data.name) + 1)

    vch_col = next((col_map[c] for c in ["voucher no", "voucher_no", "vch_no", "voucher no.", "vou no"] if c in col_map), None)
    if not vch_col:
        vch_col = next((col_map[c] for c in cols if "voucher" in c), None)
    if not vch_col:
        return None

    val = str(row_data.get(vch_col, "")).strip()
    if not val:
        return None

    amt_col = next((col_map[c] for c in ["amount", "amount paid", "amt", "amount_paid", "vch_amt", "voucher_amount"] if c in col_map), None)
    if not amt_col:
        amt_col = next((col_map[c] for c in cols if "amount" in c or "amt" in c), None)
    amount_str = str(row_data.get(amt_col, "")).strip() if amt_col else ""
    if amount_str.endswith(".0"):
        amount_str = amount_str[:-2]

    parts = val.split('/')
    if len(parts) >= 4:
        treasury = parts[0]
        major_head = parts[1]
        date_part = parts[2]
        voucher_no = parts[3]
        
        clean_tr = clean_folder_name(treasury)
        clean_vch = clean_folder_name(str(voucher_no).strip().lstrip("0"))
        if not clean_vch:
            clean_vch = "0"
            
        clean_amt = clean_folder_name(amount_str) if amount_str else ""
        m_lbl = parse_date_part_to_m_lbl(date_part)
        
        folder_parts = []
        if sr_val:
            folder_parts.append(sr_val)
        folder_parts.extend([clean_tr, major_head, m_lbl, clean_vch])
        if clean_amt:
            folder_parts.append(clean_amt)
        return clean_folder_name("_".join(folder_parts))
    else:
        tr_col = next((col_map[c] for c in cols if "treasury" in c or "try" in c), None)
        mh_col = next((col_map[c] for c in cols if "major head" in c or "mh" in c or "major_head" in c), None)
        mo_col = next((col_map[c] for c in cols if "month" in c), None)
        yr_col = next((col_map[c] for c in cols if "year" in c or "yr" in c), None)

        tr_val = str(row_data.get(tr_col, "")).strip() if tr_col else ""
        mh_val = str(row_data.get(mh_col, "")).strip() if mh_col else ""
        mo_val = str(row_data.get(mo_col, datetime.datetime.now().month)).strip() if mo_col else ""
        yr_val = str(row_data.get(yr_col, datetime.datetime.now().year)).strip() if yr_col else ""

        if val and tr_val and mh_val:
            clean_tr = clean_folder_name(tr_val)
            clean_vch = clean_folder_name(str(val).strip().lstrip("0"))
            if not clean_vch:
                clean_vch = "0"
            clean_amt = clean_folder_name(amount_str) if amount_str else ""
            
            try:
                mo_int = int(float(mo_val))
                mo_str = f"{mo_int:02d}"
            except Exception:
                mo_str = str(mo_val)
            
            try:
                yr_int = int(float(yr_val))
                yr_str = str(yr_int)
            except Exception:
                yr_str = str(yr_val)

            folder_parts = []
            if sr_val:
                folder_parts.append(sr_val)
            folder_parts.extend([clean_tr, mh_val, f"{mo_str}_{yr_str}", clean_vch])
            if clean_amt:
                folder_parts.append(clean_amt)
            return clean_folder_name("_".join(folder_parts))
            
    return None


def _import_treasury_resolver():
    """Import TreasuryResolver from services without polluting frozen sys.path."""
    import sys, os
    try:
        from services.treasury_helper import TreasuryResolver
        return TreasuryResolver
    except ImportError:
        if not getattr(sys, "frozen", False):
            parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if parent_dir not in sys.path:
                sys.path.insert(0, parent_dir)
        from services.treasury_helper import TreasuryResolver
        return TreasuryResolver


def _get_scoped_voucher_search_dirs_for_row(row_data, default_tr=None):
    """
    Collects all directories where vouchers for this row's treasury might reside,
    ensuring strict isolation from other districts.
    """
    import os, json
    TreasuryResolver = _import_treasury_resolver()

    row_code = ""
    row_aliases = set()
    if row_data:
        row_code, row_aliases = TreasuryResolver.extract_treasury_from_row(row_data)

    def_code = TreasuryResolver.normalize_code(default_tr) if default_tr else ""
    def_aliases = TreasuryResolver.get_aliases(def_code) if def_code else set()

    canonical_code = {c for c in [def_code, row_code] if c}
    aliases = def_aliases | row_aliases

    search_dirs = []
    seen = set()

    def add_dir(d):
        if d and os.path.exists(d) and d not in seen:
            if not canonical_code or any(TreasuryResolver.is_directory_for_treasury(d, c) for c in canonical_code):
                search_dirs.append(d)
                seen.add(d)

    # 1. Inspect global settings
    try:
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
        else:
            app_dir = os.path.dirname(os.path.abspath(__file__))
            exe_dir = os.path.dirname(app_dir)
        cfg_paths = [os.path.join(exe_dir, "settings.json"), os.path.join(os.path.dirname(exe_dir), "settings.json")]
        for gp in cfg_paths:
            if os.path.exists(gp):
                with open(gp, "r", encoding="utf-8") as f:
                    g_data = json.load(f)
                    base_dl = g_data.get("downloader_folder") or g_data.get("storage_root")
                    uname = g_data.get("username", "")
                    clean_u = "".join(c for c in str(uname) if c.isalnum() or c in (' ', '_')).strip().replace(' ', '_').lower() or "user"
                    if base_dl and os.path.exists(base_dl):
                        for a in aliases:
                            add_dir(os.path.join(base_dl, clean_u, a))
                            add_dir(os.path.join(base_dl, a))
                        try:
                            for u_cand in os.listdir(base_dl):
                                u_full = os.path.join(base_dl, u_cand)
                                if os.path.isdir(u_full):
                                    for a in aliases:
                                        add_dir(os.path.join(u_full, a))
                        except Exception:
                            pass
                break
    except Exception:
        pass

    # 2. Inspect Desktop locations (OneDrive and local)
    desktops = []
    try:
        from desktop_helper import get_real_desktop
        desktops.append(get_real_desktop())
    except Exception:
        pass
    desktops.append(os.path.join(os.path.expanduser("~"), "Desktop"))

    try:
        from services.export_service import get_all_desktop_dirs
        desktops.extend(get_all_desktop_dirs())
    except Exception:
        pass

    for d in set(desktops):
        if not d or not os.path.exists(d):
            continue
        ti_dir = os.path.join(d, "TI Studio")
        if os.path.exists(ti_dir):
            for a in aliases:
                add_dir(os.path.join(ti_dir, a))
            try:
                for sub in os.listdir(ti_dir):
                    sub_full = os.path.join(ti_dir, sub)
                    if os.path.isdir(sub_full):
                        for a in aliases:
                            add_dir(os.path.join(sub_full, a))
            except Exception:
                pass

    return canonical_code, aliases, search_dirs


def open_voucher_folder_for_row(parent_widget, row_data):
    import sys, os, subprocess
    from PySide6.QtWidgets import QMessageBox
    TreasuryResolver = _import_treasury_resolver()
    
    folder_name = get_voucher_folder_name(row_data)
    if not folder_name:
        QMessageBox.warning(parent_widget, "Voucher Error", "Could not parse voucher details from this row.")
        return

    import datetime
    cols = [str(c).lower() for c in row_data.index]
    col_map = {str(c).lower(): c for c in row_data.index}
    
    vch_col = next((col_map[c] for c in ["voucher no", "voucher_no", "vch_no", "voucher no.", "vou no"] if c in col_map), None)
    if not vch_col:
        vch_col = next((col_map[c] for c in cols if "voucher" in c), None)
    
    val = str(row_data.get(vch_col, "")).strip() if vch_col else ""
    
    amt_col = next((col_map[c] for c in ["amount", "amount paid", "amt", "amount_paid", "vch_amt", "voucher_amount"] if c in col_map), None)
    if not amt_col:
        amt_col = next((col_map[c] for c in cols if "amount" in c or "amt" in c), None)
    amount_str = str(row_data.get(amt_col, "")).strip() if amt_col else ""
    if amount_str.endswith(".0"):
        amount_str = amount_str[:-2]

    clean_tr = ""
    major_head = ""
    m_lbl = ""
    clean_vch = ""
    clean_amt = clean_folder_name(amount_str) if amount_str else ""

    parts = val.split('/')
    if len(parts) >= 4:
        clean_tr = clean_folder_name(parts[0])
        major_head = parts[1]
        m_lbl = parse_date_part_to_m_lbl(parts[2])
        clean_vch = clean_folder_name(str(parts[3]).strip().lstrip("0"))
        if not clean_vch:
            clean_vch = "0"
    else:
        tr_col = next((col_map[c] for c in cols if "treasury" in c or "try" in c), None)
        mh_col = next((col_map[c] for c in cols if "major head" in c or "mh" in c or "major_head" in c), None)
        mo_col = next((col_map[c] for c in cols if "month" in c), None)
        yr_col = next((col_map[c] for c in cols if "year" in c or "yr" in c), None)

        tr_val = str(row_data.get(tr_col, "")).strip() if tr_col else ""
        mh_val = str(row_data.get(mh_col, "")).strip() if mh_col else ""
        mo_val = str(row_data.get(mo_col, datetime.datetime.now().month)).strip() if mo_col else ""
        yr_val = str(row_data.get(yr_col, datetime.datetime.now().year)).strip() if yr_col else ""

        clean_tr = clean_folder_name(tr_val)
        major_head = mh_val
        clean_vch = clean_folder_name(str(val).strip().lstrip("0"))
        if not clean_vch:
            clean_vch = "0"
        
        try:
            mo_int = int(float(mo_val))
            mo_str = f"{mo_int:02d}"
        except Exception:
            mo_str = str(mo_val)
        
        try:
            yr_int = int(float(yr_val))
            yr_str = str(yr_int)
        except Exception:
            yr_str = str(yr_val)
        m_lbl = f"{mo_str}_{yr_str}"

    suffix = None
    suffix_amt = None
    if clean_tr and major_head and m_lbl and clean_vch:
        suffix = f"_{clean_tr}_{major_head}_{m_lbl}_{clean_vch}"
        if clean_amt:
            suffix_amt = f"{suffix}_{clean_amt}"

    canonical_code, aliases, search_dirs = _get_scoped_voucher_search_dirs_for_row(row_data, default_tr=clean_tr)

    target_path = None
    for sdir in search_dirs:
        direct_path = os.path.join(sdir, folder_name)
        if os.path.exists(direct_path) and TreasuryResolver.verify_folder_treasury(direct_path, canonical_code):
            target_path = direct_path
            break
        
        for root, dirs, files in os.walk(sdir):
            for d in dirs:
                full_d = os.path.join(root, d)
                if not TreasuryResolver.verify_folder_treasury(full_d, canonical_code):
                    continue
                d_lower = d.lower()
                if d_lower == folder_name.lower():
                    target_path = full_d
                    break
                if suffix_amt and d_lower.endswith(suffix_amt.lower()):
                    target_path = full_d
                    break
                if suffix and d_lower.endswith(suffix.lower()):
                    target_path = full_d
                    break
                if clean_vch and (d_lower.endswith(f"_{clean_vch}") or d_lower == clean_vch or f"_{clean_vch}_" in d_lower):
                    target_path = full_d
                    break
            if target_path:
                break
        if target_path:
            break

    if target_path and os.path.exists(target_path):
        try:
            if sys.platform == "win32":
                os.startfile(target_path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target_path])
            else:
                subprocess.Popen(["xdg-open", target_path])
        except Exception as e:
            QMessageBox.warning(parent_widget, "Error", f"Could not open directory:\n{e}")
    else:
        tr_label = TreasuryResolver.get_canonical_name(canonical_code) if canonical_code else "the active treasury"
        QMessageBox.warning(parent_widget, "Not Downloaded", f"Voucher is not downloaded in {tr_label}.")


def open_epay_folder_for_row(parent_widget, row_data, flag_name):
    import sys, os, subprocess
    from PySide6.QtWidgets import QMessageBox
    TreasuryResolver = _import_treasury_resolver()
    
    cols = [str(c).lower() for c in row_data.index]
    col_map = {str(c).lower(): c for c in row_data.index}
    
    sr_col = next((col_map[c] for c in ["srno", "sr_no", "s.no.", "s.no", "sno", "serial", "sr.no."] if c in col_map), None)
    sr_val = ""
    if sr_col:
        sr_val = str(row_data.get(sr_col, "")).strip()
        if sr_val.endswith(".0"):
            sr_val = sr_val[:-2]
    else:
        if hasattr(row_data, "name") and isinstance(row_data.name, (int, float)):
            sr_val = str(int(row_data.name) + 1)
            
    if not sr_val:
        QMessageBox.warning(parent_widget, "E-Payment Error", "Could not parse serial number from this row.")
        return

    amt_col = next((col_map[c] for c in ["amount", "amount paid", "amt", "amount_paid", "vch_amt", "voucher_amount"] if c in col_map), None)
    if not amt_col:
        amt_col = next((col_map[c] for c in cols if "amount" in c or "amt" in c), None)
    amount_str = str(row_data.get(amt_col, "")).strip() if amt_col else ""
    if amount_str.endswith(".0"):
        amount_str = amount_str[:-2]
        
    clean_amt = clean_folder_name(amount_str) if amount_str else ""

    canonical_code, aliases, search_dirs = _get_scoped_voucher_search_dirs_for_row(row_data, default_tr=None)
    
    target_path = None
    for sdir in search_dirs:
        for check_dir in [os.path.join(sdir, flag_name), sdir]:
            if not os.path.exists(check_dir):
                continue
            for root, dirs, files in os.walk(check_dir):
                for d in dirs:
                    full_d = os.path.join(root, d)
                    if not TreasuryResolver.verify_folder_treasury(full_d, canonical_code):
                        continue
                    d_lower = d.lower()
                    if clean_amt and d_lower == f"{sr_val}_{clean_amt}".lower():
                        target_path = full_d
                        break
                    
                    import re
                    range_match = re.match(r'^(\d+)_to_(\d+)_(.+)$', d)
                    if range_match:
                        try:
                            start_val = int(range_match.group(1))
                            end_val = int(range_match.group(2))
                            d_amt = range_match.group(3)
                            sr_int = int(sr_val)
                            if start_val <= sr_int <= end_val and d_amt.lower() == clean_amt.lower():
                                target_path = full_d
                                break
                        except ValueError:
                            pass
                    
                    if clean_amt and d_lower == clean_amt.lower():
                        target_path = full_d
                        break
                if target_path:
                    break
            if target_path:
                break
        if target_path:
            break

    if target_path and os.path.exists(target_path):
        try:
            if sys.platform == "win32":
                os.startfile(target_path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target_path])
            else:
                subprocess.Popen(["xdg-open", target_path])
        except Exception as e:
            QMessageBox.warning(parent_widget, "Error", f"Could not open directory:\n{e}")
    else:
        tr_label = TreasuryResolver.get_canonical_name(canonical_code) if canonical_code else "the active treasury"
        QMessageBox.warning(parent_widget, "Not Downloaded", f"E-Payment status file is not downloaded in {tr_label}.")




