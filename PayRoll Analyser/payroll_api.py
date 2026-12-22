# -*- coding: utf-8 -*-
"""
PayRoll Analyser — Dedicated Backend API Manager
Handles all PayRoll dataset merging, UC-1 through UC-10 flag analysis,
statutory compliance checks, case management, settings, timeline inspection,
and multi-sheet audit Excel export.
"""

import os
import sys
import threading
import traceback
import sqlite3
import re
import json
import datetime
import tempfile
import zipfile
import shutil
import pandas as pd
import xlsxwriter
from typing import Dict, Any, List, Optional

# Add current folder to sys.path so local modules are imported cleanly in source/dev mode
_PAYROLL_DIR = os.path.dirname(os.path.abspath(__file__))
if not getattr(sys, "frozen", False) and _PAYROLL_DIR not in sys.path:
    sys.path.insert(0, _PAYROLL_DIR)

import payroll_merge_logic
import payroll_settings_manager
import payroll_normalizer as pnorm
import payroll_rule_engine as pre
import payroll_case_manager as pcm
import payroll_exporter

PAYROLL_CHECK_TITLES = {
    1: "Check 1: Missing or Duplicate GPF / PRAN",
    2: "Check 2: Abnormal Basic Pay Exceeding Scale",
    3: "Check 3: HRA Exceeding Permissible Ceiling",
    4: "Check 4: HRA Drawn Without Basic Pay (Regular Bills)",
    5: "Check 5: Multiple Designations for Same Employee",
    6: "Check 6: Multiple Names for Same Employee",
    7: "Check 7: Shared Bank Account Across Codes",
    8: "Check 8: High Salary Bill Frequency (Multiple / Duplicate Bills)",
    9: "Check 9: Irregular Basic Pay Variations",
    10: "Check 10: Wrong DA Percentage",
    11: "Check 11: Manpower Working vs Sanctioned Posts",
    101: "Check 12: Minimum GPF Deduction Compliance (6%)",
    102: "Check 13: Income Tax TDS Compliance",
}


class PayRollAPI:
    def __init__(self, api_bridge):
        """
        api_bridge: reference to main TIStudioAPI bridge instance (used for push_call)
        """
        self.api_bridge = api_bridge
        self._merge_lock = threading.Lock()
        self._cancel_merge = threading.Event()
        self._results_cache = {}

    def _get_active_db_path(self, for_write: bool = False) -> str:
        """Resolves workspace-isolated PayRoll SQLite path for the active user/treasury."""
        ws_path = None
        if self.api_bridge and hasattr(self.api_bridge, "get_active_payroll_db_path"):
            try:
                ws_path = self.api_bridge.get_active_payroll_db_path()
            except Exception:
                ws_path = None
        if for_write and ws_path:
            return ws_path
        if ws_path and os.path.exists(ws_path) and os.path.getsize(ws_path) > 0:
            return ws_path
        legacy = getattr(payroll_merge_logic, "DB_NAME", None)
        if legacy and os.path.exists(legacy) and os.path.getsize(legacy) > 0:
            return legacy
        return ws_path or legacy

    def _push_call(self, func_name, data):
        if self.api_bridge and hasattr(self.api_bridge, "_push_call"):
            self.api_bridge._push_call(func_name, data)

    # ── Merge Files ──────────────────────────────────────────────────────
    def start_payroll_merge(self, file_paths):
        if not self._merge_lock.acquire(blocking=False):
            return {"error": "Merge already in progress"}
        self._cancel_merge.clear()
        thread = threading.Thread(
            target=self._payroll_merge_worker, args=(file_paths,), daemon=True
        )
        thread.start()
        return {"status": "started"}

    def cancel_payroll_merge(self):
        self._cancel_merge.set()
        return {"status": "cancelling"}

    def _payroll_merge_worker(self, file_paths):
        try:
            self._results_cache.clear()
            self._push_call("onPayrollMergeProgress", {"percent": 5, "message": "Starting payroll merge..."})

            def progress_cb(percent, message=None):
                self._push_call("onPayrollMergeProgress", {
                    "percent": percent, "message": message or "Merging payroll files..."
                })

            active_db = self._get_active_db_path(for_write=True)
            total_rows, preview_df, skipped = payroll_merge_logic.merge_and_save_to_sql(
                file_paths, progress_callback=progress_cb, cancel_callback=self._cancel_merge.is_set,
                db_path=active_db,
            )

            if self._cancel_merge.is_set():
                raise InterruptedError("Payroll merge cancelled by user.")

            self._push_call("onPayrollMergeProgress", {"percent": 95, "message": "Finalizing..."})

            columns = list(preview_df.columns) if preview_df is not None else []
            preview = preview_df.head(100).to_dict("records") if preview_df is not None else []

            if self.api_bridge and hasattr(self.api_bridge, "save_treasury_session_state"):
                self.api_bridge.save_treasury_session_state({"last_selected_payroll_files": file_paths})

            self._push_call("onPayrollMergeComplete", {
                "total_rows": int(total_rows),
                "columns": columns,
                "preview": preview,
                "skipped_files": skipped or [],
            })
        except InterruptedError:
            self._push_call("onPayrollMergeCancelled", {"message": "Payroll merge operation was cancelled by user."})
        except Exception as e:
            self._push_call("onPayrollMergeError", {"message": str(e)})
            traceback.print_exc()
        finally:
            self._merge_lock.release()

    # ── Flag Analysis ────────────────────────────────────────────────────
    def run_payroll_flag_analysis(self, flag_num, custom_params=None):
        thread = threading.Thread(
            target=self._payroll_analysis_worker, args=(int(flag_num), custom_params), daemon=True
        )
        thread.start()
        return {"status": "started"}

    def _payroll_analysis_worker(self, flag_num, custom_params=None):
        try:
            DB = self._get_active_db_path()
            TABLE = payroll_merge_logic.TABLE_NAME

            # Automatically load saved settings if custom_params is not passed
            if custom_params is None:
                custom_params = payroll_settings_manager.get_all_settings_for_flag(f"flag_{flag_num}")

            self._push_call("onPayrollAnalysisProgress", {"percent": 10, "message": "Loading data..."})

            result = self._run_payroll_flag_function(flag_num, DB, TABLE, custom_params)

            self._push_call("onPayrollAnalysisProgress", {"percent": 80, "message": "Preparing results..."})

            if result is None:
                result = {"error": f"Payroll Flag {flag_num} not implemented"}

            error = result.get("error")
            if error:
                self._push_call("onPayrollAnalysisError", {"message": error, "flag_num": flag_num})
                return

            # B-19: give every flagged row a stable Case_ID before caching, so auditor
            # decisions can be saved against it and joined back into the Excel export.
            try:
                uc_code = str(result.get("uc_code") or f"Check {flag_num}")
                _df = result.get("flagged_df")
                if _df is not None:
                    if hasattr(_df, "to_dicts"):
                        _recs = _df.to_dicts()
                        kind = "polars"
                    elif hasattr(_df, "to_dict"):
                        _recs = _df.to_dict("records")
                        kind = "pandas"
                    else:
                        _recs = None
                        kind = None
                    if _recs:
                        pcm.attach_case_ids(_recs, uc_code)
                        try:
                            if kind == "polars":
                                import polars as _pl
                                result["flagged_df"] = _pl.DataFrame(_recs)
                            elif kind == "pandas":
                                result["flagged_df"] = pd.DataFrame(_recs)
                        except Exception:
                            pass
            except Exception:
                pass

            # Save in memory cache for multi-sheet export
            self._results_cache[flag_num] = result

            flagged_df = result.get("flagged_df")
            detail_df = result.get("detail_df")
            if detail_df is None:
                detail_df = result.get("raw_flagged_df")

            # Convert Polars to Pandas for clean_df_for_json compatibility
            if flagged_df is not None and hasattr(flagged_df, "to_pandas"):
                flagged_df = flagged_df.to_pandas()
            if detail_df is not None and hasattr(detail_df, "to_pandas"):
                detail_df = detail_df.to_pandas()

            flagged, flagged_columns = [], []
            detail, detail_columns = [], []
            try:
                from services.common import clean_df_for_json
                flagged, flagged_columns = clean_df_for_json(flagged_df, limit=2500)
                detail, detail_columns = clean_df_for_json(detail_df, limit=2500)
            except Exception:
                if self.api_bridge and hasattr(self.api_bridge, "clean_df_for_json"):
                    flagged, flagged_columns = self.api_bridge.clean_df_for_json(flagged_df, limit=2500)
                    detail, detail_columns = self.api_bridge.clean_df_for_json(detail_df, limit=2500)
                else:
                    import api
                    flagged, flagged_columns = api.clean_df_for_json(flagged_df, limit=2500)
                    detail, detail_columns = api.clean_df_for_json(detail_df, limit=2500)

            total_flagged = len(flagged_df) if flagged_df is not None else 0
            total_detail = len(detail_df) if detail_df is not None else 0
            has_detail = total_detail > 0

            stats = {}
            for key in ["total_cases", "unique_codes", "unique_names", "total_excess_amount"]:
                if key in result:
                    val = result[key]
                    stats[key] = float(val) if isinstance(val, (int, float)) else val

            data = {
                "flag_num": flag_num,
                "uc_code": result.get("uc_code", f"Check {flag_num}"),
                "title": result.get("title") or PAYROLL_CHECK_TITLES.get(flag_num, f"Check {flag_num}"),
                "risk_level": result.get("risk_level", "REVIEW"),
                "flagged": flagged,
                "flagged_columns": flagged_columns,
                "detail": detail,
                "detail_columns": detail_columns,
                "flagged_count": total_flagged,
                "detail_count": total_detail,
                "has_detail": has_detail,
                "stats": stats,
                "error": None,
            }

            self._push_call("onPayrollAnalysisProgress", {"percent": 100, "message": "Complete!"})
            self._push_call("onPayrollAnalysisComplete", data)

        except Exception as e:
            self._push_call("onPayrollAnalysisError", {"message": str(e), "flag_num": flag_num})
            traceback.print_exc()

    def _run_payroll_flag_function(self, flag_num, db, table, custom_params=None):
        self._push_call("onPayrollAnalysisProgress", {"percent": 30, "message": f"Running Payroll Flag {flag_num} analysis..."})

        # UC-1 through UC-10 mappings
        if flag_num == 1:
            import payroll_uc1
            return payroll_uc1.run_analysis(db, table, custom_params)
        elif flag_num == 2:
            import payroll_uc2
            return payroll_uc2.run_analysis(db, table, custom_params)
        elif flag_num == 3:
            import payroll_uc3a
            return payroll_uc3a.run_analysis(db, table, custom_params)
        elif flag_num == 4:
            import payroll_uc3b
            return payroll_uc3b.run_analysis(db, table, custom_params)
        elif flag_num == 5:
            import payroll_uc4
            return payroll_uc4.run_analysis(db, table, custom_params)
        elif flag_num == 6:
            import payroll_uc5
            return payroll_uc5.run_analysis(db, table, custom_params)
        elif flag_num == 7:
            import payroll_uc6
            return payroll_uc6.run_analysis(db, table, custom_params)
        elif flag_num == 8:
            import payroll_uc7
            return payroll_uc7.run_analysis(db, table, custom_params)
        elif flag_num == 9:
            import payroll_uc8
            return payroll_uc8.run_analysis(db, table, custom_params)
        elif flag_num == 10:
            import payroll_uc9
            return payroll_uc9.run_analysis(db, table, custom_params)
        elif flag_num == 11:
            import payroll_uc10
            return payroll_uc10.run_analysis(db, table, custom_params)
        # Statutory Flags (Checks 12 & 13)
        elif flag_num == 101:
            import payroll_flag_3
            res = payroll_flag_3.run_analysis(db, table, custom_params)
            if res and "error" not in res:
                res["uc_code"] = "Check 12"
                res["title"] = "Check 12: Minimum GPF Deduction Compliance (6%)"
                res["risk_level"] = "LOW / REVIEW"
            return res
        elif flag_num == 102:
            import payroll_flag_4
            res = payroll_flag_4.run_analysis(db, table, custom_params)
            if res and "error" not in res:
                res["uc_code"] = "Check 13"
                res["title"] = "Check 13: Income Tax TDS Compliance"
                res["risk_level"] = "MEDIUM / REVIEW"
            return res
        else:
            return {"error": f"Unknown payroll flag number: {flag_num}"}

    # ── Dashboard & Stats ────────────────────────────────────────────────
    def get_payroll_dashboard_stats(self):
        """Returns high-level statistics for the Payroll Red Flag Dashboard."""
        try:
            db_path = self._get_active_db_path()
            table_name = payroll_merge_logic.TABLE_NAME

            total_records = 0
            unique_employees = 0
            unique_ddos = 0

            if db_path and os.path.exists(db_path):
                conn = sqlite3.connect(db_path, timeout=30.0)
                try:
                    cursor = conn.cursor()
                    cursor.execute(f"SELECT COUNT(*), COUNT(DISTINCT Employee_Code), COUNT(DISTINCT ddo_code) FROM {table_name}")
                    row = cursor.fetchone()
                    if row:
                        total_records = row[0] or 0
                        unique_employees = row[1] or 0
                        unique_ddos = row[2] or 0
                finally:
                    conn.close()

            review_summary = pcm.get_all_cases_summary()

            return {
                "total_records": total_records,
                "unique_employees": unique_employees,
                "unique_ddos": unique_ddos,
                "reviews": review_summary,
                "cached_flags_count": len(self._results_cache)
            }
        except Exception as e:
            return {"error": str(e)}

    # ── Audit Case Management ────────────────────────────────────────────
    def update_payroll_case_status(self, case_id, status, remark="", reviewer="Auditor"):
        """Updates auditor review status and remark for a specific case."""
        try:
            # Parse uc_code and employee_code from case_id
            parts = str(case_id).split("-")
            uc_code = parts[1] if len(parts) > 1 else "UC"
            emp_code = parts[2] if len(parts) > 2 else ""
            period = parts[3] if len(parts) > 3 else ""

            ok = pcm.save_review(case_id, uc_code, emp_code, period, status, remark, reviewer)

            # Update cache if present
            for f_num, res in self._results_cache.items():
                flagged_df = res.get("flagged_df")
                if flagged_df is not None:
                    # If pandas
                    if hasattr(flagged_df, "loc"):
                        mask = flagged_df["Case_ID"] == case_id
                        if mask.any():
                            flagged_df.loc[mask, "Auditor_Status"] = status.upper().replace(" ", "_")
                            flagged_df.loc[mask, "Auditor_Remark"] = remark
                    # If Polars
                    elif hasattr(flagged_df, "iter_rows"):
                        # Re-enrich
                        recs = flagged_df.to_dicts()
                        for r in recs:
                            if r.get("Case_ID") == case_id:
                                r["Auditor_Status"] = status.upper().replace(" ", "_")
                                r["Auditor_Remark"] = remark
                        import polars as pl
                        res["flagged_df"] = pl.DataFrame(recs)

            return {"success": True, "case_id": case_id, "status": status, "remark": remark}
        except Exception as e:
            return {"error": str(e)}

    # ── Employee Timeline & Inspector ────────────────────────────────────
    def get_employee_payroll_timeline(self, employee_code):
        """
        Returns full monthly payment timeline and components for an employee
        across all loaded payroll periods.
        """
        clean_code = pnorm.clean_str_code(employee_code)
        if not clean_code:
            return {"error": "Invalid employee code"}

        try:
            db_path = self._get_active_db_path()
            table_name = payroll_merge_logic.TABLE_NAME

            if not db_path or not os.path.exists(db_path):
                return {"error": "Database file not found"}

            conn = sqlite3.connect(db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                cursor = conn.cursor()
                cursor.execute(f"SELECT * FROM {table_name} WHERE Employee_Code = ?", (clean_code,))
                rows = cursor.fetchall()
            finally:
                conn.close()

            if not rows:
                return {"error": f"No records found for employee {clean_code}"}

            timeline = []
            for r in rows:
                r_dict = dict(r)
                m_val = r_dict.get("month_year", "")
                b_val = r_dict.get("bill_date", "")
                y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
                r_dict["_sort_key"] = sort_k
                r_dict["_period_label"] = p_label
                r_dict["_fy"] = fy
                timeline.append(r_dict)

            timeline.sort(key=lambda x: x["_sort_key"])

            # Clean timeline items for frontend display
            clean_timeline = []
            for item in timeline:
                clean_timeline.append({
                    "period": item["_period_label"],
                    "financial_year": item["_fy"],
                    "bill_type": item.get("bill_type", ""),
                    "bill_id": item.get("bill_id", ""),
                    "bill_date": item.get("bill_date", ""),
                    "basic_pay": pnorm.clean_num(item.get("Basic_Pay")),
                    "da": pnorm.clean_num(item.get("DA")),
                    "hra": pnorm.clean_num(item.get("HRA")),
                    "grade_pay": pnorm.clean_num(item.get("Grade_Pay")),
                    "gross_salary": pnorm.clean_num(item.get("Gross_Salary")),
                    "gpf_deduction": pnorm.clean_num(item.get("GPF") or item.get("GPF_DPF_PRAN_A_c_No")),
                    "income_tax": pnorm.clean_num(item.get("Income_Tax")),
                    "total_deductions": pnorm.clean_num(item.get("Total_Deduction")),
                    "net_salary": pnorm.clean_num(item.get("Net_Salary")),
                    "designation": item.get("Designation", ""),
                    "ddo": item.get("ddo_name") or item.get("ddo_code", ""),
                    "bank_account_masked": pnorm.mask_bank_account(item.get("Bank_A_c_No")),
                    "gpf_no": item.get("GPF_DPF_PRAN_A_c_No", ""),
                    "source_file": str(item.get("source_file") or "").strip(),
                    "source_file_name": str(item.get("source_file_name") or "").strip()
                })

            emp_info = {
                "employee_code": clean_code,
                "employee_name": timeline[0].get("Employee_Name", ""),
                "designation": timeline[-1].get("Designation", ""),
                "ddo": timeline[-1].get("ddo_name") or timeline[-1].get("ddo_code", ""),
                "treasury": timeline[-1].get("treasury_location", ""),
                "bank_account_masked": pnorm.mask_bank_account(timeline[-1].get("Bank_A_c_No")),
                "gpf_no": timeline[-1].get("GPF_DPF_PRAN_A_c_No", ""),
                "pay_scale": timeline[-1].get("PAY_SCALE", ""),
                "total_months": len(clean_timeline)
            }

            # Gather all red flags on this employee from results cache
            associated_flags = []
            for f_num, res in self._results_cache.items():
                flagged_df = res.get("flagged_df")
                if flagged_df is not None:
                    recs = flagged_df.to_dicts() if hasattr(flagged_df, "to_dicts") else (flagged_df.to_dict("records") if hasattr(flagged_df, "to_dict") else [])
                    for r in recs:
                        if str(r.get("Employee_Code")) == clean_code:
                            associated_flags.append({
                                "flag_num": f_num,
                                "uc_code": res.get("uc_code", f"FLAG-{f_num}"),
                                "title": res.get("title", ""),
                                "case_id": r.get("Case_ID", ""),
                                "why_flagged": r.get("Why_Flagged", ""),
                                "possible_explanation": r.get("Possible_Explanation", ""),
                                "status": r.get("Auditor_Status", "PENDING_REVIEW"),
                                "remark": r.get("Auditor_Remark", "")
                            })

            return {
                "employee": emp_info,
                "timeline": clean_timeline,
                "flags": associated_flags
            }

        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    # ── Bank Account & Manpower Timeline Drilldowns ───────────────────────
    def get_bank_account_payroll_timeline(self, bank_account):
        """
        Returns all transactions credited to a specific bank account across all loaded periods.
        """
        raw_acc = str(bank_account or "").strip()
        clean_acc = pnorm.clean_str_code(raw_acc)
        if not clean_acc:
            return {"error": "Invalid bank account"}

        try:
            db_path = self._get_active_db_path()
            table_name = payroll_merge_logic.TABLE_NAME

            if not db_path or not os.path.exists(db_path):
                return {"error": "Database file not found"}

            conn = sqlite3.connect(db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                cursor = conn.cursor()

                cursor.execute(f"SELECT * FROM {table_name} WHERE Bank_A_c_No = ? OR REPLACE(REPLACE(REPLACE(Bank_A_c_No, ' ', ''), '-', ''), '''', '') = ?", (raw_acc, clean_acc))
                rows = cursor.fetchall()
            finally:
                conn.close()

            if not rows:
                return {"error": f"No records found for bank account {raw_acc}"}

            tx_list = []
            for r in rows:
                r_dict = dict(r)
                m_val = r_dict.get("month_year", "")
                b_val = r_dict.get("bill_date", "")
                y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
                tx_list.append({
                    "period": p_label,
                    "financial_year": fy,
                    "_sort_key": sort_k,
                    "employee_code": pnorm.clean_str_code(r_dict.get("Employee_Code")),
                    "employee_name": str(r_dict.get("Employee_Name") or "").strip(),
                    "designation": str(r_dict.get("Designation") or "").strip(),
                    "ddo": str(r_dict.get("ddo_name") or r_dict.get("ddo_code") or "").strip(),
                    "bill_type": str(r_dict.get("bill_type") or "").strip(),
                    "bill_no": str(r_dict.get("bill_no") or "").strip(),
                    "bill_date": str(r_dict.get("bill_date") or "").strip(),
                    "basic_pay": pnorm.clean_num(r_dict.get("Basic_Pay")),
                    "gross_salary": pnorm.clean_num(r_dict.get("Gross_Salary")),
                    "net_salary": pnorm.clean_num(r_dict.get("Net_Salary") or r_dict.get("Gross_Salary")),
                    "source_file": str(r_dict.get("source_file") or "").strip(),
                    "source_file_name": str(r_dict.get("source_file_name") or "").strip()
                })

            tx_list.sort(key=lambda x: (x["_sort_key"], x["employee_name"]))

            unique_codes = list(dict.fromkeys(t["employee_code"] for t in tx_list if t["employee_code"]))
            unique_names = list(dict.fromkeys(t["employee_name"] for t in tx_list if t["employee_name"]))
            total_net = sum(t["net_salary"] for t in tx_list)

            return {
                "bank_account_clean": clean_acc,
                "bank_account_masked": pnorm.mask_bank_account(clean_acc),
                "total_transactions": len(tx_list),
                "unique_employees_count": len(unique_codes),
                "employee_codes": unique_codes,
                "employee_names": unique_names,
                "total_net_amount": total_net,
                "transactions": tx_list
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def get_designation_manpower_timeline(self, designation, financial_year=None, ddo=None):
        """
        Returns all employee records for a specific designation and financial year (Check 11 drill-down).
        """
        try:
            db_path = self._get_active_db_path()
            table_name = payroll_merge_logic.TABLE_NAME

            if not db_path or not os.path.exists(db_path):
                return {"error": "Database file not found"}

            conn = sqlite3.connect(db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                cursor = conn.cursor()

                query = f"SELECT * FROM {table_name} WHERE Designation = ?"
                params = [designation]
                if ddo:
                    query += " AND (ddo_name = ? OR ddo_code = ?)"
                    params.extend([ddo, ddo])

                cursor.execute(query, tuple(params))
                rows = cursor.fetchall()
            finally:
                conn.close()

            tx_list = []
            for r in rows:
                r_dict = dict(r)
                m_val = r_dict.get("month_year", "")
                b_val = r_dict.get("bill_date", "")
                y, m, sort_k, p_label, fy = pnorm.parse_period(m_val, b_val)
                if financial_year and fy != financial_year:
                    continue
                tx_list.append({
                    "period": p_label,
                    "financial_year": fy,
                    "_sort_key": sort_k,
                    "employee_code": pnorm.clean_str_code(r_dict.get("Employee_Code")),
                    "employee_name": str(r_dict.get("Employee_Name") or "").strip(),
                    "designation": str(r_dict.get("Designation") or "").strip(),
                    "ddo": str(r_dict.get("ddo_name") or r_dict.get("ddo_code") or "").strip(),
                    "basic_pay": pnorm.clean_num(r_dict.get("Basic_Pay")),
                    "gross_salary": pnorm.clean_num(r_dict.get("Gross_Salary")),
                    "bill_type": str(r_dict.get("bill_type") or "").strip(),
                    "source_file": str(r_dict.get("source_file") or "").strip(),
                    "source_file_name": str(r_dict.get("source_file_name") or "").strip()
                })

            tx_list.sort(key=lambda x: (x["_sort_key"], x["employee_name"]))

            unique_codes = list(dict.fromkeys(t["employee_code"] for t in tx_list if t["employee_code"]))
            unique_names = list(dict.fromkeys(t["employee_name"] for t in tx_list if t["employee_name"]))

            return {
                "designation": designation,
                "financial_year": financial_year,
                "ddo": ddo,
                "total_working_employees": len(unique_codes),
                "total_records": len(tx_list),
                "employees": tx_list
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    # ── Multi-Sheet Audit Export ─────────────────────────────────────────
    def export_payroll_audit_report(self, unmask_accounts=False, mask_sensitive=None):
        """
        Executes all UC checks in batch (if not already cached) and creates a comprehensive
        multi-sheet Excel report with Summary, UC-1 to UC-10, Sustained Cases, and Auditor Remarks.
        """
        try:
            if mask_sensitive is not None:
                unmask_accounts = not bool(mask_sensitive)
            DB = self._get_active_db_path()
            TABLE = payroll_merge_logic.TABLE_NAME

            # If results cache is already populated (e.g. from restored session), DB is not strictly required
            if not self._results_cache and not os.path.exists(DB):
                return {"error": "Database not found. Please merge files or restore a session first."}

            self._push_call("onPayrollExportProgress", {"percent": 10, "message": "Collecting flag results..."})

            # Ensure all checks (1..11, 101, 102) are computed
            checks_to_run = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102]
            for f_idx, f_num in enumerate(checks_to_run):
                if f_num not in self._results_cache and os.path.exists(DB):
                    pct = 10 + int((f_idx / len(checks_to_run)) * 60)
                    self._push_call("onPayrollExportProgress", {"percent": pct, "message": f"Running Check {f_num}..."})
                    res = self._run_payroll_flag_function(f_num, DB, TABLE)
                    if res and "error" not in res:
                        self._results_cache[f_num] = res

            self._push_call("onPayrollExportProgress", {"percent": 75, "message": "Building Excel workbook sheets..."})

            # Prompt user for destination file path
            filename = f"Payroll_Full_Audit_Report_{datetime_now_str()}.xlsx"
            out_path = None
            if self.api_bridge and hasattr(self.api_bridge, "save_file_dialog"):
                out_path = self.api_bridge.save_file_dialog(filename)
                if not out_path:
                    return {"cancelled": True}
            else:
                export_dir = os.path.join(os.path.expanduser("~"), "Downloads")
                if not os.path.exists(export_dir):
                    export_dir = _PAYROLL_DIR
                out_path = os.path.join(export_dir, filename)

            if not out_path.lower().endswith(".xlsx"):
                out_path += ".xlsx"

            wb = payroll_exporter.create_payroll_audit_workbook(self._results_cache, unmask_accounts=unmask_accounts)
            wb.save(out_path)

            self._push_call("onPayrollExportProgress", {"percent": 100, "message": "Export complete!"})
            return {"success": True, "filepath": out_path, "filename": os.path.basename(out_path)}

        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    # ── Single Check Table Export (Excel / CSV) ─────────────────────────
    def export_payroll_check_table(self, flag_num, view_type="summary", format_type="excel", mask_sensitive=None):
        """
        Exports the current table (summary or detail) of a payroll check to Excel (.xlsx) or CSV (.csv).
        Uses a native Save File Dialog so the user can choose the file destination.
        """
        try:
            from services.privacy_masker import mask_dataframe, resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api_bridge)
            flag_num = int(flag_num)
            view_clean = str(view_type or "summary").lower()
            fmt_clean = str(format_type or "excel").lower()

            res = self._results_cache.get(flag_num)
            DB = self._get_active_db_path()
            TABLE = payroll_merge_logic.TABLE_NAME

            # If not in cache, try running it if DB exists
            if not res and os.path.exists(DB):
                res = self._run_payroll_flag_function(flag_num, DB, TABLE)
                if res and "error" not in res:
                    self._results_cache[flag_num] = res

            if not res or res.get("error"):
                return {"error": f"No analysis results available for Check {flag_num}. Please run the check first."}

            # Extract records
            df = None
            if view_clean == "detail":
                df = res.get("detail_df")
                if df is None:
                    df = res.get("raw_flagged_df")
                if df is None and res.get("detail"):
                    df = pd.DataFrame(res["detail"])
            else:
                df = res.get("flagged_df")
                if df is None and res.get("flagged"):
                    df = pd.DataFrame(res["flagged"])

            if df is None or (hasattr(df, "is_empty") and df.is_empty()) or (hasattr(df, "empty") and df.empty):
                return {"error": f"Check {flag_num} contains no records in {view_clean} view."}

            if hasattr(df, "to_pandas"):
                df = df.to_pandas()

            # Clean columns
            cols_to_drop = [c for c in df.columns if str(c).startswith("_") or c in ["Case_ID", "CASE_ID", "id", "Auditor_Status", "Auditor_Remark", "Reviewed_By", "UC_Code", "uc_code"]]
            if cols_to_drop:
                df = df.drop(columns=cols_to_drop, errors="ignore")
            df = mask_dataframe(df, mask_sensitive=mask_on)

            # Clean title for filename
            title = res.get("title") or PAYROLL_CHECK_TITLES.get(flag_num, f"Check {flag_num}")
            clean_title = re.sub(r'[\\/*?:"<>|]', "", title).replace(" ", "_")
            if len(clean_title) > 40:
                clean_title = clean_title[:40]

            ext = ".csv" if fmt_clean == "csv" else ".xlsx"
            default_name = f"{clean_title}_{view_clean.capitalize()}{ext}"

            # Prompt user for destination file path
            filepath = None
            if self.api_bridge and hasattr(self.api_bridge, "save_file_dialog"):
                filepath = self.api_bridge.save_file_dialog(default_name)
            else:
                downloads = os.path.join(os.path.expanduser("~"), "Downloads")
                filepath = os.path.join(downloads, default_name)

            if not filepath:
                return {"cancelled": True}

            if not filepath.lower().endswith(ext):
                filepath += ext

            if fmt_clean == "csv":
                df.to_csv(filepath, index=False, encoding="utf-8-sig")
            else:
                # Beautiful Excel export with xlsxwriter
                wb = xlsxwriter.Workbook(filepath, {"constant_memory": True})
                sheet_title = f"{view_clean.capitalize()} View"[:31]
                ws = wb.add_worksheet(sheet_title)
                ws.hide_gridlines(False)

                fmt_title = wb.add_format({
                    "font_name": "Calibri", "font_size": 13, "bold": True, "font_color": "#FFFFFF",
                    "bg_color": "#1E3A8A", "align": "center", "valign": "vcenter"
                })
                fmt_header = wb.add_format({
                    "font_name": "Calibri", "font_size": 10, "bold": True, "font_color": "#FFFFFF",
                    "bg_color": "#2563EB", "align": "center", "valign": "vcenter", "border": 1, "border_color": "#CBD5E1"
                })
                fmt_cell = wb.add_format({
                    "font_name": "Calibri", "font_size": 9, "valign": "vcenter", "border": 1, "border_color": "#E2E8F0"
                })
                fmt_cell_alt = wb.add_format({
                    "font_name": "Calibri", "font_size": 9, "valign": "vcenter", "bg_color": "#F8FAFC", "border": 1, "border_color": "#E2E8F0"
                })
                fmt_num = wb.add_format({
                    "font_name": "Calibri", "font_size": 9, "align": "right", "valign": "vcenter", "border": 1, "border_color": "#E2E8F0", "num_format": "#,##0"
                })
                fmt_curr = wb.add_format({
                    "font_name": "Calibri", "font_size": 9, "align": "right", "valign": "vcenter", "border": 1, "border_color": "#E2E8F0", "num_format": "#,##0.00"
                })

                cols = list(df.columns)
                col_lens = [max(len(str(c).replace("_", " ")), 10) for c in cols]

                # Title banner
                ws.merge_range(0, 0, 0, len(cols) - 1, f"PAYROLL AUDIT — {title} ({view_clean.upper()} VIEW)", fmt_title)
                ws.set_row(0, 30)

                # Header row
                ws.set_row(1, 22)
                for ci, col in enumerate(cols):
                    ws.write_string(1, ci, str(col).replace("_", " "), fmt_header)

                # Data rows
                for ri, row_vals in enumerate(df.itertuples(index=False), start=2):
                    is_alt = (ri % 2 == 0)
                    base_fmt = fmt_cell_alt if is_alt else fmt_cell
                    ws.set_row(ri, 18)
                    for ci, val in enumerate(row_vals):
                        if pd.isna(val) or val is None:
                            ws.write_string(ri, ci, "", base_fmt)
                        elif isinstance(val, (int, float)):
                            col_name = str(cols[ci]).lower()
                            if any(w in col_name for w in ["amount", "pay", "da", "hra", "deduction", "excess", "gross", "net", "diff"]):
                                ws.write_number(ri, ci, float(val), fmt_curr)
                            else:
                                ws.write_number(ri, ci, val, fmt_num)
                            col_lens[ci] = max(col_lens[ci], len(f"{val:,.2f}"))
                        else:
                            sval = str(val)
                            ws.write_string(ri, ci, sval, base_fmt)
                            col_lens[ci] = max(col_lens[ci], min(len(sval), 40))

                for ci, clen in enumerate(col_lens):
                    ws.set_column(ci, ci, min(clen + 3, 50))

                wb.close()

            return {
                "success": True,
                "filepath": filepath,
                "filename": os.path.basename(filepath),
                "total_rows": len(df)
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    # ── Batch Export All Checks (ZIP) ───────────────────────────────────
    def export_all_payroll_checks_zip(self, target_filepath=None, only_with_flags=True, export_format="excel", mask_sensitive=None):
        """
        Batch exports all payroll checks into a single compressed ZIP archive.
        Supports:
        - 'excel': Formatted .xlsx workbook for each check + Full Multi-Sheet Audit Dossier.
        - 'csv': Individual Summary and Detail .csv files + Audit Summary CSV.
        """
        try:
            from services.privacy_masker import mask_records, resolve_mask_flag
            mask_on = resolve_mask_flag(mask_sensitive, self.api_bridge)
            fmt_clean = str(export_format or "excel").lower()
            timestamp = datetime_now_str()
            default_zip = f"Payroll_Audit_Checks_CSV_{timestamp}.zip" if fmt_clean == "csv" else f"Payroll_Audit_Checks_Export_{timestamp}.zip"

            if not target_filepath:
                if self.api_bridge and hasattr(self.api_bridge, "save_file_dialog"):
                    target_filepath = self.api_bridge.save_file_dialog(default_zip)
                else:
                    target_filepath = os.path.join(os.path.expanduser("~"), "Downloads", default_zip)

            if not target_filepath:
                return {"cancelled": True}

            if not target_filepath.lower().endswith(".zip"):
                target_filepath += ".zip"

            def _do_batch_export():
                temp_dir = tempfile.mkdtemp(prefix="ti_payroll_zip_")
                try:
                    all_checks = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 101, 102]
                    tot = len(all_checks)
                    exported_files = []
                    DB = self._get_active_db_path()
                    TABLE = payroll_merge_logic.TABLE_NAME

                    for idx, f_num in enumerate(all_checks, start=1):
                        title = PAYROLL_CHECK_TITLES.get(f_num, f"Check {f_num}")
                        pct = int((idx / (tot + 1)) * 100)
                        self._push_call("onPayrollExportAllProgress", {
                            "current": idx,
                            "total": tot,
                            "flag": title,
                            "percent": pct
                        })

                        res = self._results_cache.get(f_num)
                        if not res and os.path.exists(DB):
                            res = self._run_payroll_flag_function(f_num, DB, TABLE)
                            if res and "error" not in res:
                                self._results_cache[f_num] = res

                        if not res or res.get("error"):
                            continue

                        # Check row counts
                        s_df = res.get("flagged_df")
                        d_df = res.get("detail_df")
                        if d_df is None:
                            d_df = res.get("raw_flagged_df")

                        s_recs = []
                        if s_df is not None and not (hasattr(s_df, "is_empty") and s_df.is_empty()):
                            s_recs = s_df.to_dicts() if hasattr(s_df, "to_dicts") else (s_df.to_dict("records") if hasattr(s_df, "to_dict") else list(s_df))
                        elif res.get("flagged"):
                            s_recs = res.get("flagged")

                        d_recs = []
                        if d_df is not None and not (hasattr(d_df, "is_empty") and d_df.is_empty()):
                            d_recs = d_df.to_dicts() if hasattr(d_df, "to_dicts") else (d_df.to_dict("records") if hasattr(d_df, "to_dict") else list(d_df))
                        elif res.get("detail"):
                            d_recs = res.get("detail")

                        case_count = len(s_recs) if s_recs else 0
                        if only_with_flags and case_count == 0 and len(d_recs) == 0:
                            continue

                        # Clean check title
                        uc_code = res.get("uc_code") or f"Check_{f_num}"
                        clean_name = re.sub(r'[\\/*?:"<>|]', "", f"{uc_code}_{title}").replace(" ", "_")
                        if len(clean_name) > 45:
                            clean_name = clean_name[:45]

                        if mask_on:
                            s_recs = mask_records(s_recs, mask_sensitive=True)
                            d_recs = mask_records(d_recs, mask_sensitive=True)

                        if fmt_clean == "csv":
                            if s_recs:
                                s_path = os.path.join(temp_dir, f"{clean_name}_Summary.csv")
                                pd.DataFrame(s_recs).to_csv(s_path, index=False, encoding="utf-8-sig")
                                exported_files.append(s_path)
                            if d_recs:
                                d_path = os.path.join(temp_dir, f"{clean_name}_Detail.csv")
                                pd.DataFrame(d_recs).to_csv(d_path, index=False, encoding="utf-8-sig")
                                exported_files.append(d_path)
                        else:
                            # Excel with Summary & Detail sheets
                            x_path = os.path.join(temp_dir, f"{clean_name}.xlsx")
                            wb = xlsxwriter.Workbook(x_path, {"constant_memory": True})
                            fmt_hdr = wb.add_format({"font_name": "Calibri", "font_size": 10, "bold": True, "font_color": "#FFFFFF", "bg_color": "#2563EB", "border": 1, "border_color": "#CBD5E1"})
                            fmt_cell = wb.add_format({"font_name": "Calibri", "font_size": 9, "border": 1, "border_color": "#E2E8F0"})

                            def _write_sheet(sheet_name, recs_list):
                                if not recs_list:
                                    return
                                ws = wb.add_worksheet(sheet_name)
                                ws.hide_gridlines(False)
                                cols = [c for c in recs_list[0].keys() if not str(c).startswith("_") and c not in ["Case_ID", "CASE_ID", "id", "Auditor_Status", "Auditor_Remark", "Reviewed_By", "UC_Code", "uc_code"]]
                                for ci, col in enumerate(cols):
                                    ws.write_string(0, ci, str(col).replace("_", " "), fmt_hdr)
                                for ri, row_dict in enumerate(recs_list, start=1):
                                    for ci, col in enumerate(cols):
                                        val = row_dict.get(col, "")
                                        if isinstance(val, (int, float)):
                                            ws.write_number(ri, ci, val, fmt_cell)
                                        else:
                                            ws.write_string(ri, ci, str(val) if val is not None else "", fmt_cell)

                            if s_recs:
                                _write_sheet("Summary View", s_recs)
                            if d_recs:
                                _write_sheet("Detail View", d_recs)
                            wb.close()
                            exported_files.append(x_path)

                    # Also generate Master Audit Report
                    try:
                        master_wb_path = os.path.join(temp_dir, "00_Payroll_Full_Audit_Report.xlsx")
                        payroll_exporter.export_payroll_audit_workbook(self._results_cache, master_wb_path, unmask_accounts=not mask_on)
                        exported_files.append(master_wb_path)
                    except Exception as e_master:
                        print("Error creating master workbook in zip:", e_master)

                    # Create ZIP
                    with zipfile.ZipFile(target_filepath, "w", zipfile.ZIP_DEFLATED) as zf:
                        for f in exported_files:
                            arcname = os.path.basename(f)
                            zf.write(f, arcname=arcname)

                    self._push_call("onPayrollExportAllComplete", {
                        "path": target_filepath,
                        "files_count": len(exported_files)
                    })
                except Exception as ex:
                    traceback.print_exc()
                    self._push_call("onPayrollExportAllError", {"error": str(ex)})
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)

            threading.Thread(target=_do_batch_export, daemon=True).start()
            return {"success": True, "target_filepath": target_filepath, "started": True}
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    # ── Flag Settings ────────────────────────────────────────────────────
    # ── Flag Settings ────────────────────────────────────────────────────
    def get_payroll_flag_settings(self, flag_num):
        flag_num = int(flag_num)
        try:
            key = f"flag_{flag_num}"

            # 1. Gather all bill types from:
            #   a) Standard MP IFMS types/categories
            #   b) Actual distinct values in salary_data.db
            #   c) Saved values in salary_settings.json
            seen_lowers = set()
            all_bill_types = []

            def _add_bt(candidate):
                if not candidate:
                    return
                c_clean = str(candidate).strip()
                c_lower = c_clean.lower()
                if any(bad in c_lower for bad in ["ddo code", "ddo name", "ddo_code", "treasury", "tan no", "pan no", "office of", "order no"]):
                    return
                if c_lower not in seen_lowers:
                    seen_lowers.add(c_lower)
                    all_bill_types.append(c_clean)

            # Add standard types
            for st in getattr(payroll_settings_manager, "STANDARD_PAYROLL_BILL_TYPES", []):
                _add_bt(st)

            # Add from salary_data.db
            try:
                db_path = self._get_active_db_path()
                if db_path and os.path.exists(db_path):
                    payroll_merge_logic.ensure_classified_payroll_bill_types(db_path)
                    conn = sqlite3.connect(db_path, timeout=30.0)
                    try:
                        cursor = conn.cursor()
                        cursor.execute("SELECT DISTINCT bill_type FROM salary_data WHERE bill_type IS NOT NULL AND bill_type != ''")
                        rows = cursor.fetchall()
                    finally:
                        conn.close()
                    for r in rows:
                        _add_bt(r[0])
            except Exception as e:
                print(f"Error querying bill types from database: {e}")

            # Add from saved settings
            try:
                cur_settings = payroll_settings_manager.get_all_settings_for_flag(key)
                saved_bts = cur_settings.get("bill_types", "")
                if saved_bts and saved_bts not in ("default", "all"):
                    for piece in str(saved_bts).split(","):
                        _add_bt(piece.strip())
            except Exception:
                pass

            # Determine selected bill types for this flag
            current_val_str = payroll_settings_manager.get_setting(key, "bill_types")
            if current_val_str is None or str(current_val_str).lower().strip() == "default":
                # Default for regular checks: select regular, non-arrear paybill types
                selected_types = [
                    bt for bt in all_bill_types 
                    if payroll_settings_manager.is_default_payroll_bill_type(bt)
                ]
            elif str(current_val_str).lower().strip() == "all":
                selected_types = list(all_bill_types)
            elif str(current_val_str).lower().strip() in ("none", ""):
                selected_types = []
            else:
                raw_selected = [x.strip() for x in str(current_val_str).split(",") if x.strip()]
                clean_selected = [x for x in raw_selected if not any(bad in x.lower() for bad in ["ddo code", "ddo name", "ddo_code", "treasury"])]
                selected_types = [
                    bt for bt in all_bill_types
                    if payroll_settings_manager.matches_payroll_bill_type(bt, clean_selected)
                ]

            options = [{"label": bt, "value": bt, "selected": bt in selected_types} for bt in all_bill_types]

            excl_arr = payroll_settings_manager.get_setting(key, "exclude_arrear_bills")
            if excl_arr is None:
                excl_arr = True if flag_num == 4 else False
            else:
                excl_arr = bool(excl_arr)

            fields = [
                {
                    "key": "bill_types",
                    "label": "Eligible Bill Types (Select Multiple)",
                    "type": "multiselect",
                    "options": options,
                    "default": "all",
                    "value": selected_types
                },
                {
                    "key": "exclude_arrear_bills",
                    "label": "Exclude All Arrear & Supplementary Bills",
                    "type": "boolean",
                    "default": True if flag_num == 4 else False,
                    "value": excl_arr
                }
            ]

            # Custom logical fields per check
            if flag_num == 1:  # Check 1: Missing or Duplicate GPF/PRAN
                ch_missing = payroll_settings_manager.get_setting(key, "check_missing_gpf")
                ch_dup = payroll_settings_manager.get_setting(key, "check_duplicate_gpf")
                fields.extend([
                    {
                        "key": "check_missing_gpf",
                        "label": "Flag Missing / Blank GPF or PRAN Account Numbers",
                        "type": "boolean",
                        "default": True,
                        "value": True if ch_missing is None else bool(ch_missing)
                    },
                    {
                        "key": "check_duplicate_gpf",
                        "label": "Flag Duplicate GPF / PRAN Shared Across Different Employees",
                        "type": "boolean",
                        "default": True,
                        "value": True if ch_dup is None else bool(ch_dup)
                    }
                ])
            elif flag_num == 2:  # Check 2: Abnormal Basic Pay Exceeding Scale
                ch_scale = payroll_settings_manager.get_setting(key, "check_scale_exceeded")
                ch_step = payroll_settings_manager.get_setting(key, "check_step_increase")
                fields.extend([
                    {
                        "key": "max_increase_pct",
                        "label": "Abnormal Basic Pay Increase Threshold (%)",
                        "type": "number",
                        "min": 1.0,
                        "max": 100.0,
                        "step": 1.0,
                        "default": 15.0,
                        "value": float(payroll_settings_manager.get_setting(key, "max_increase_pct") or pre.get_basic_increase_threshold())
                    },
                    {
                        "key": "check_scale_exceeded",
                        "label": "Flag Basic Pay Exceeding Cadre Scale Maximum",
                        "type": "boolean",
                        "default": True,
                        "value": True if ch_scale is None else bool(ch_scale)
                    },
                    {
                        "key": "check_step_increase",
                        "label": "Flag Irregular Step Pay Increases (> Annual Increment)",
                        "type": "boolean",
                        "default": True,
                        "value": True if ch_step is None else bool(ch_step)
                    }
                ])
            elif flag_num == 3:  # Check 3: HRA Exceeding Ceiling
                fields.extend([
                    {
                        "key": "hra_rate",
                        "label": "Standard HRA Rate Ceiling (%)",
                        "type": "number",
                        "min": 0.0,
                        "max": 100.0,
                        "step": 0.5,
                        "default": 10.0,
                        "value": float(payroll_settings_manager.get_setting(key, "hra_rate") or pre.get_expected_hra_rate())
                    },
                    {
                        "key": "ias_hra_rate",
                        "label": "IAS Cadre HRA Rate Ceiling (%)",
                        "type": "number",
                        "min": 0.0,
                        "max": 100.0,
                        "step": 0.5,
                        "default": 20.0,
                        "value": float(payroll_settings_manager.get_setting(key, "ias_hra_rate") or pre.get_expected_hra_rate(is_ias=True))
                    },
                    {
                        "key": "tolerance",
                        "label": "Permissible Ceiling Tolerance (₹)",
                        "type": "number",
                        "min": 0.0,
                        "max": 500.0,
                        "step": 5.0,
                        "default": 50.0,
                        "value": float(payroll_settings_manager.get_setting(key, "tolerance") or 50.0)
                    }
                ])
            elif flag_num == 4:  # Check 4: HRA Without Basic Pay
                fields.append({
                    "key": "min_hra_amount",
                    "label": "Minimum Flagged HRA Amount (₹)",
                    "type": "number",
                    "min": 0.0,
                    "max": 100000.0,
                    "step": 10.0,
                    "default": 1.0,
                    "value": float(payroll_settings_manager.get_setting(key, "min_hra_amount") or 1.0)
                })
            elif flag_num == 5:  # Check 5: Multiple Designations
                only_simul = payroll_settings_manager.get_setting(key, "only_simultaneous_clash")
                fields.append({
                    "key": "only_simultaneous_clash",
                    "label": "Only Flag Simultaneous Designations in Same Month (Ignore promotions across months)",
                    "type": "boolean",
                    "default": False,
                    "value": bool(only_simul) if only_simul is not None else False
                })
            elif flag_num == 6:  # Check 6: Multiple Names
                flg_benign = payroll_settings_manager.get_setting(key, "flag_benign_variations")
                fields.append({
                    "key": "flag_benign_variations",
                    "label": "Flag Minor Spelling Variations / Likely Marriage Surname Changes",
                    "type": "boolean",
                    "default": True,
                    "value": True if flg_benign is None else bool(flg_benign)
                })
            elif flag_num == 7:  # Check 7: Shared Bank Account
                ign_trunc = payroll_settings_manager.get_setting(key, "ignore_truncated_accounts")
                ign_spouse = payroll_settings_manager.get_setting(key, "ignore_spouse_accounts")
                fields.extend([
                    {
                        "key": "ignore_truncated_accounts",
                        "label": "Ignore Excel Floating-Point Truncated Accounts (Ending with 0000)",
                        "type": "boolean",
                        "default": True,
                        "value": True if ign_trunc is None else bool(ign_trunc)
                    },
                    {
                        "key": "ignore_spouse_accounts",
                        "label": "Ignore Suspected Joint / Spouse Shared Accounts",
                        "type": "boolean",
                        "default": False,
                        "value": bool(ign_spouse) if ign_spouse is not None else False
                    }
                ])
            elif flag_num == 8:  # Check 8: High Salary Bill Frequency
                ch_month_dup = payroll_settings_manager.get_setting(key, "check_same_month_duplicate")
                cur_tx = payroll_settings_manager.get_setting(key, "max_tx_count") or payroll_settings_manager.get_setting(key, "max_tx_threshold") or 14
                fields.extend([
                    {
                        "key": "max_tx_count",
                        "label": "Max Salary Transactions in Financial Year (Threshold)",
                        "type": "number",
                        "min": 12,
                        "max": 36,
                        "step": 1,
                        "default": 14,
                        "value": int(cur_tx)
                    },
                    {
                        "key": "check_same_month_duplicate",
                        "label": "Flag Multiple Regular Bills Drawn in Same Month",
                        "type": "boolean",
                        "default": True,
                        "value": True if ch_month_dup is None else bool(ch_month_dup)
                    }
                ])
            elif flag_num == 9:  # Check 9: Irregular Basic Pay Variations
                flg_dec = payroll_settings_manager.get_setting(key, "flag_pay_decreases")
                flg_mult = payroll_settings_manager.get_setting(key, "flag_multiple_changes")
                fields.extend([
                    {
                        "key": "max_pay_jump_pct",
                        "label": "Abnormal Basic Pay Jump Threshold (%)",
                        "type": "number",
                        "min": 1.0,
                        "max": 100.0,
                        "step": 1.0,
                        "default": 15.0,
                        "value": float(payroll_settings_manager.get_setting(key, "max_pay_jump_pct") or 15.0)
                    },
                    {
                        "key": "flag_pay_decreases",
                        "label": "Flag Basic Pay Decreases Across Months",
                        "type": "boolean",
                        "default": True,
                        "value": True if flg_dec is None else bool(flg_dec)
                    },
                    {
                        "key": "flag_multiple_changes",
                        "label": "Flag Multiple Basic Pay Changes in Same Financial Year",
                        "type": "boolean",
                        "default": True,
                        "value": True if flg_mult is None else bool(flg_mult)
                    }
                ])
            elif flag_num == 10:  # Check 10: Wrong DA Percentage
                fields.extend([
                    {
                        "key": "da_tolerance",
                        "label": "DA Calculation Rounding Tolerance (₹)",
                        "type": "number",
                        "min": 0.0,
                        "max": 500.0,
                        "step": 5.0,
                        "default": 50.0,
                        "value": float(payroll_settings_manager.get_setting(key, "da_tolerance") or 50.0)
                    },
                    {
                        "key": "da_rate_7cpc_override",
                        "label": "Custom 7th CPC DA Rate Override (%) [0 = Auto-detect from Schedule]",
                        "type": "number",
                        "min": 0.0,
                        "max": 100.0,
                        "step": 1.0,
                        "default": 0.0,
                        "value": float(payroll_settings_manager.get_setting(key, "da_rate_7cpc_override") or 0.0)
                    },
                    {
                        "key": "da_rate_6cpc_override",
                        "label": "Custom 6th CPC DA Rate Override (%) [0 = Auto-detect from Schedule]",
                        "type": "number",
                        "min": 0.0,
                        "max": 300.0,
                        "step": 1.0,
                        "default": 0.0,
                        "value": float(payroll_settings_manager.get_setting(key, "da_rate_6cpc_override") or 0.0)
                    }
                ])
            elif flag_num == 11:  # Check 11: Manpower Working vs Sanctioned Posts
                only_excess = payroll_settings_manager.get_setting(key, "only_flag_excess")
                posts_table = pre.get_sanctioned_strength_table()
                posts_text = "\n".join(f"{k.title()} = {v}" for k, v in sorted(posts_table.items()))
                fields.extend([
                    {
                        "key": "only_flag_excess",
                        "label": "Only Flag When Working Count Exceeds Sanctioned Strength (Suppress normal posts)",
                        "type": "boolean",
                        "default": True,
                        "value": True if only_excess is None else bool(only_excess)
                    },
                    {
                        "key": "min_working_threshold",
                        "label": "Minimum Working Count to Highlight When Sanctioned Strength Not Set",
                        "type": "number",
                        "min": 1,
                        "max": 500,
                        "step": 1,
                        "default": 20,
                        "value": int(payroll_settings_manager.get_setting(key, "min_working_threshold") or 20)
                    },
                    {
                        "key": "default_sanctioned_strength",
                        "label": "Default Sanctioned Strength for Unlisted Designations",
                        "type": "number",
                        "min": 0,
                        "max": 1000,
                        "step": 1,
                        "default": 0,
                        "value": int(payroll_settings_manager.get_setting(key, "default_sanctioned_strength") or 0)
                    },
                    {
                        "key": "sanctioned_posts",
                        "label": "Sanctioned Posts Configuration (Format: Designation = Strength)",
                        "type": "textarea",
                        "rows": 8,
                        "default": "",
                        "value": posts_text
                    }
                ])
            elif flag_num == 101:  # Check 12 (Minimum GPF)
                fields.append({
                    "key": "gpf_rate",
                    "label": "Minimum GPF Contribution Rate (%)",
                    "type": "number",
                    "min": 0.0,
                    "max": 100.0,
                    "step": 0.5,
                    "default": 6.0,
                    "value": float(payroll_settings_manager.get_setting(key, "gpf_rate") or pre.get_gpf_minimum_rate())
                })
            elif flag_num == 102:  # Check 13 (Income Tax TDS)
                fields.extend([
                    {
                        "key": "taxable_threshold",
                        "label": "Minimum Taxable Income Threshold (₹)",
                        "type": "number",
                        "min": 0.0,
                        "max": 10000000.0,
                        "step": 10000.0,
                        "default": 1275000.0,
                        "value": float(payroll_settings_manager.get_setting(key, "taxable_threshold") or 1275000.0)
                    },
                    {
                        "key": "tds_percent",
                        "label": "Required TDS Deduction Rate (%)",
                        "type": "number",
                        "min": 0.0,
                        "max": 100.0,
                        "step": 1.0,
                        "default": 90.0,
                        "value": float(payroll_settings_manager.get_setting(key, "tds_percent") or 90.0)
                    }
                ])

            return {"fields": fields}
        except Exception as e:
            traceback.print_exc()
            return {"fields": [], "error": str(e)}

    def save_payroll_flag_settings(self, flag_num, values):
        flag_num = int(flag_num)
        try:
            key = f"flag_{flag_num}"
            for k, v in values.items():
                if k == "sanctioned_posts":
                    mapping = {}
                    if isinstance(v, str):
                        for line in v.split("\n"):
                            line = line.strip()
                            if not line or line.startswith("#"):
                                continue
                            delimiter = ":" if ":" in line else ("=" if "=" in line else None)
                            if delimiter:
                                parts = line.split(delimiter, 1)
                                try:
                                    mapping[parts[0].strip().lower()] = int(parts[1].strip())
                                except (ValueError, TypeError):
                                    pass
                    elif isinstance(v, dict):
                        mapping = {str(dk).strip().lower(): int(dv) for dk, dv in v.items()}
                    pre.save_sanctioned_strength_table(mapping)
                    payroll_settings_manager.set_setting(key, "sanctioned_posts", mapping)
                    payroll_settings_manager.set_setting("uc_10", "sanctioned_posts", mapping)
                    continue

                if k in ["da_rate", "hra_rate", "gpf_rate", "taxable_threshold", "tds_percent", "multiplier", "max_increase_pct", "ias_hra_rate", "gp_da_rate", "max_pay_jump_pct", "da_tolerance", "tolerance", "min_hra_amount", "da_rate_7cpc_override", "da_rate_6cpc_override"]:
                    try:
                        v = float(v)
                    except (ValueError, TypeError):
                        pass
                elif k in ["max_tx_count", "max_tx_threshold", "min_working_threshold", "default_sanctioned_strength"]:
                    try:
                        v = int(v)
                        if k == "max_tx_count":
                            payroll_settings_manager.set_setting(key, "max_tx_threshold", v)
                    except (ValueError, TypeError):
                        pass
                elif k in ["exclude_arrear_bills", "check_missing_gpf", "check_duplicate_gpf", "check_scale_exceeded", "check_step_increase", "only_simultaneous_clash", "flag_benign_variations", "ignore_truncated_accounts", "ignore_spouse_accounts", "check_same_month_duplicate", "flag_pay_decreases", "flag_multiple_changes", "only_flag_excess"]:
                    v = bool(v) if not isinstance(v, str) else (v.lower() in ["true", "1", "yes"])

                payroll_settings_manager.set_setting(key, k, v)

            # Invalidate cache for this flag so next run picks up new settings
            if flag_num in self._results_cache:
                del self._results_cache[flag_num]

            return True
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def get_payroll_flag_more_rows(self, flag_num, view_type="flagged", offset=2500, limit=5000):
        """Zero-copy cursor streaming pagination endpoint for PayRoll Analyser."""
        flag_id = int(flag_num)
        offset = int(offset)
        limit = int(limit)

        res = self._results_cache.get(flag_id)
        if res is None:
            # Run check on demand if not cached
            DB = self._get_active_db_path()
            TABLE = payroll_merge_logic.TABLE_NAME
            if DB and os.path.exists(DB):
                custom_params = payroll_settings_manager.get_all_settings_for_flag(f"flag_{flag_id}")
                res = self._run_payroll_flag_function(flag_id, DB, TABLE, custom_params)
                if res and "error" not in res:
                    self._results_cache[flag_id] = res

        if not res or "error" in res:
            return {"rows": [], "columns": [], "total_rows": 0, "offset": offset, "limit": limit}

        df = None
        if view_type == "detail":
            df = res.get("detail_df")
            if df is None:
                df = res.get("raw_flagged_df")
        else:
            df = res.get("flagged_df")

        if df is None or (hasattr(df, "is_empty") and df.is_empty()) or (hasattr(df, "empty") and df.empty):
            return {"rows": [], "columns": [], "total_rows": 0, "offset": offset, "limit": limit}

        if hasattr(df, "to_pandas"):
            df = df.to_pandas()

        total_rows = len(df)
        from services.common import clean_df_for_json
        rows, cols = clean_df_for_json(df, offset=offset, limit=limit)
        return {"rows": rows, "columns": cols, "total_rows": total_rows, "offset": offset, "limit": limit}

    def get_payroll_flag_all_rows(self, flag_num, view_type="flagged"):
        """Returns all remaining rows for export or complete rendering."""
        return self.get_payroll_flag_more_rows(flag_num, view_type=view_type, offset=0, limit=10000000)

    # ── Session Management ────────────────────────────────────────────────
    def _active_settings(self):
        return getattr(self.api_bridge, "_settings", None) if self.api_bridge else None

    def _get_payroll_sessions_dir(self, create=True):
        legacy_dir = os.path.join(os.path.dirname(_PAYROLL_DIR), "USER_DATA", "payroll_sessions")
        try:
            from services.common import resolve_user_data_dir
            sessions_dir = resolve_user_data_dir(
                "payroll_sessions",
                settings=self._active_settings(),
                legacy_base=os.path.dirname(_PAYROLL_DIR),
                create=create,
            )
        except Exception:
            sessions_dir = legacy_dir
            if create:
                os.makedirs(sessions_dir, exist_ok=True)
        return sessions_dir

    def _all_payroll_session_dirs(self):
        dirs = []
        primary = self._get_payroll_sessions_dir(create=False)
        if primary:
            dirs.append(primary)
        legacy_dir = os.path.join(os.path.dirname(_PAYROLL_DIR), "USER_DATA", "payroll_sessions")
        if legacy_dir and os.path.normcase(os.path.abspath(legacy_dir)) != os.path.normcase(os.path.abspath(primary or "")):
            dirs.append(legacy_dir)
        return dirs

    def list_payroll_sessions(self):
        try:
            sessions = []
            seen_names = set()
            for s_dir in self._all_payroll_session_dirs():
                if not s_dir or not os.path.isdir(s_dir):
                    continue
                for item in os.listdir(s_dir):
                    if item in seen_names:
                        continue
                    sub = os.path.join(s_dir, item)
                    if os.path.isdir(sub):
                        state_file = os.path.join(sub, "session_state.json")
                        if os.path.exists(state_file):
                            seen_names.add(item)
                            try:
                                import json
                                with open(state_file, "r", encoding="utf-8") as f:
                                    sdata = json.load(f)
                                sessions.append(sdata)
                            except Exception:
                                sessions.append({"session_name": item, "timestamp": "", "row_count": 0})
            sessions.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
            return {"status": "success", "sessions": sessions}
        except Exception as e:
            return {"error": str(e), "sessions": []}

    def save_payroll_session(self, session_name, treasury_name=""):
        try:
            clean_name = "".join(c for c in str(session_name or "").strip() if c.isalnum() or c in (" ", "_", "-")).strip()
            if not clean_name:
                clean_name = f"Session_{datetime_now_str()}"

            db_path = self._get_active_db_path()
            if not db_path or not os.path.exists(db_path):
                return {"error": "No payroll database found. Please merge files first."}

            s_dir = self._get_payroll_sessions_dir()
            target_dir = os.path.join(s_dir, clean_name)
            os.makedirs(target_dir, exist_ok=True)

            # 1. Copy SQLite database safely
            target_db = os.path.join(target_dir, "payroll_dataset.db")
            import shutil
            try:
                src_conn = sqlite3.connect(db_path, timeout=30.0)
                dst_conn = sqlite3.connect(target_db, timeout=30.0)
                with dst_conn:
                    src_conn.backup(dst_conn)
                dst_conn.close()
                src_conn.close()
            except Exception:
                shutil.copy2(db_path, target_db)

            # Get row count
            total_rows = 0
            try:
                c = sqlite3.connect(target_db, timeout=30.0)
                cur = c.cursor()
                cur.execute(f"SELECT COUNT(*) FROM {payroll_merge_logic.TABLE_NAME}")
                total_rows = cur.fetchone()[0]
                c.close()
            except Exception:
                pass

            # 2. Save session state
            import json, datetime
            state = {
                "session_name": clean_name,
                "treasury_name": str(treasury_name or "").strip(),
                "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "row_count": total_rows,
                "cached_flags_count": len(self._results_cache)
            }
            with open(os.path.join(target_dir, "session_state.json"), "w", encoding="utf-8") as f:
                json.dump(state, f, indent=4, ensure_ascii=False)

            # 3. Save results cache
            cached_export = {}
            for f_num, res in self._results_cache.items():
                try:
                    flagged_df = res.get("flagged_df")
                    detail_df = res.get("detail_df")
                    if flagged_df is not None and hasattr(flagged_df, "to_pandas"):
                        flagged_df = flagged_df.to_pandas()
                    if detail_df is not None and hasattr(detail_df, "to_pandas"):
                        detail_df = detail_df.to_pandas()

                    flagged, flagged_cols = [], []
                    detail, detail_cols = [], []
                    try:
                        from services.common import clean_df_for_json
                        flagged, flagged_cols = clean_df_for_json(flagged_df, limit=2500)
                        detail, detail_cols = clean_df_for_json(detail_df, limit=2500)
                    except Exception:
                        if self.api_bridge and hasattr(self.api_bridge, "clean_df_for_json"):
                            flagged, flagged_cols = self.api_bridge.clean_df_for_json(flagged_df, limit=2500)
                            detail, detail_cols = self.api_bridge.clean_df_for_json(detail_df, limit=2500)
                        else:
                            import api
                            flagged, flagged_cols = api.clean_df_for_json(flagged_df, limit=2500)
                            detail, detail_cols = api.clean_df_for_json(detail_df, limit=2500)

                    cached_export[str(f_num)] = {
                        "flag_num": f_num,
                        "uc_code": res.get("uc_code", f"Check {f_num}"),
                        "title": res.get("title", f"Check {f_num}"),
                        "risk_level": res.get("risk_level", "REVIEW"),
                        "flagged": flagged,
                        "flagged_columns": flagged_cols,
                        "detail": detail,
                        "detail_columns": detail_cols,
                        "flagged_count": len(flagged_df) if flagged_df is not None else 0,
                        "detail_count": len(detail_df) if detail_df is not None else 0,
                        "has_detail": len(detail) > 0,
                        "stats": res.get("stats", {})
                    }
                except Exception as ex:
                    print(f"Error serializing flag {f_num} for session: {ex}")

            with open(os.path.join(target_dir, "session_results.json"), "w", encoding="utf-8") as f:
                json.dump(cached_export, f, ensure_ascii=False)

            # 4. Copy settings if exists
            if os.path.exists(payroll_settings_manager.SETTINGS_FILE):
                shutil.copy2(payroll_settings_manager.SETTINGS_FILE, os.path.join(target_dir, "salary_settings.json"))

            return {"status": "success", "session_name": clean_name, "path": target_dir, "total_rows": total_rows}
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def restore_payroll_session(self, session_name):
        try:
            target_dir = None
            for s_dir in self._all_payroll_session_dirs():
                candidate = os.path.join(s_dir, session_name)
                if os.path.exists(candidate):
                    target_dir = candidate
                    break
            if not target_dir:
                return {"error": f"Session '{session_name}' not found."}

            # 1. Restore DB
            src_db = os.path.join(target_dir, "payroll_dataset.db")
            dst_db = self._get_active_db_path(for_write=True)
            if os.path.exists(src_db):
                import shutil
                try:
                    src_conn = sqlite3.connect(src_db, timeout=30.0)
                    dst_conn = sqlite3.connect(dst_db, timeout=30.0)
                    with dst_conn:
                        src_conn.backup(dst_conn)
                    dst_conn.close()
                    src_conn.close()
                except Exception:
                    shutil.copy2(src_db, dst_db)

            # 2. Restore settings
            sess_settings = os.path.join(target_dir, "salary_settings.json")
            if os.path.exists(sess_settings):
                import shutil
                shutil.copy2(sess_settings, payroll_settings_manager.SETTINGS_FILE)
                payroll_settings_manager.load_settings()

            # 3. Read metadata & preview
            import json
            sdata = {}
            state_file = os.path.join(target_dir, "session_state.json")
            if os.path.exists(state_file):
                with open(state_file, "r", encoding="utf-8") as f:
                    sdata = json.load(f)

            preview_data = self.get_payroll_preview_data()

            # 4. Restore cached results
            results_file = os.path.join(target_dir, "session_results.json")
            restored_results = {}
            if os.path.exists(results_file):
                try:
                    with open(results_file, "r", encoding="utf-8") as f:
                        restored_results = json.load(f)
                except Exception:
                    pass

            for k, v in restored_results.items():
                try:
                    self._results_cache[int(k)] = v
                except Exception:
                    pass

            return {
                "status": "success",
                "session_name": session_name,
                "treasury_name": sdata.get("treasury_name", ""),
                "total_rows": preview_data.get("total_rows", 0),
                "columns": preview_data.get("columns", []),
                "preview": preview_data.get("preview", []),
                "results": restored_results
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def get_payroll_preview_data(self):
        try:
            db_path = self._get_active_db_path()
            if not db_path or not os.path.exists(db_path):
                return {"total_rows": 0, "columns": [], "preview": []}

            conn = sqlite3.connect(db_path, timeout=30.0)
            try:
                cursor = conn.cursor()
                cursor.execute(f"SELECT COUNT(*) FROM {payroll_merge_logic.TABLE_NAME}")
                row = cursor.fetchone()
                total_rows = row[0] if row else 0

                import pandas as pd
                df = pd.read_sql_query(f"SELECT * FROM {payroll_merge_logic.TABLE_NAME} LIMIT 100", conn)
            finally:
                conn.close()

            columns = list(df.columns)
            if self.api_bridge and hasattr(self.api_bridge, "clean_df_for_json"):
                preview, _ = self.api_bridge.clean_df_for_json(df)
            else:
                import api
                preview, _ = api.clean_df_for_json(df)

            return {
                "total_rows": total_rows,
                "columns": columns,
                "preview": preview
            }
        except Exception as e:
            return {"error": str(e), "total_rows": 0, "columns": [], "preview": []}

    def reset_payroll_analyser(self):
        """Reset the payroll analyser: delete DB and clear session."""
        try:
            db_path = self._get_active_db_path(for_write=True)
            payroll_merge_logic.clear_payroll_df_cache(db_path)
            self._results_cache.clear()
            paths_to_clean = [p for p in dict.fromkeys([db_path, payroll_merge_logic.DB_NAME]) if p]
            for p_db in paths_to_clean:
                if os.path.exists(p_db):
                    try:
                        os.remove(p_db)
                    except Exception:
                        pass
                for ext in ["-journal", "-wal", "-shm"]:
                    extra = p_db + ext
                    if os.path.exists(extra):
                        try:
                            os.remove(extra)
                        except Exception:
                            pass
            return {"status": "success"}
        except Exception as e:
            return {"error": str(e)}


def datetime_now_str():
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
