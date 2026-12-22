# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll Service
Coordinates with PayRoll Analyser operations (payroll_api.py).
"""


class PayrollService:
    def __init__(self, api):
        self.api = api

    @property
    def payroll_api(self):
        return self.api.payroll_api

    def start_payroll_merge(self, file_paths):
        return self.payroll_api.start_payroll_merge(file_paths)

    def cancel_payroll_merge(self):
        return self.payroll_api.cancel_payroll_merge()

    def reset_payroll_analyser(self):
        return self.payroll_api.reset_payroll_analyser()

    def run_payroll_flag_analysis(self, flag_num, custom_params=None):
        return self.payroll_api.run_payroll_flag_analysis(flag_num, custom_params)

    def get_payroll_flag_settings(self, flag_num):
        return self.payroll_api.get_payroll_flag_settings(flag_num)

    def save_payroll_flag_settings(self, flag_num, values):
        return self.payroll_api.save_payroll_flag_settings(flag_num, values)

    def get_payroll_dashboard_stats(self):
        return self.payroll_api.get_payroll_dashboard_stats()

    def update_payroll_case_status(self, case_id, status, remark="", reviewer="Auditor"):
        return self.payroll_api.update_payroll_case_status(case_id, status, remark, reviewer)

    def get_employee_payroll_timeline(self, employee_code):
        return self.payroll_api.get_employee_payroll_timeline(employee_code)

    def export_payroll_audit_report(self, unmask_accounts=False, mask_sensitive=None):
        return self.payroll_api.export_payroll_audit_report(unmask_accounts, mask_sensitive=mask_sensitive)

    def export_payroll_check_table(self, flag_num, view_type="summary", format_type="excel", mask_sensitive=None):
        return self.payroll_api.export_payroll_check_table(flag_num, view_type, format_type, mask_sensitive=mask_sensitive)

    def export_all_payroll_checks_zip(self, target_filepath=None, only_with_flags=True, export_format="excel", mask_sensitive=None):
        return self.payroll_api.export_all_payroll_checks_zip(target_filepath, only_with_flags, export_format, mask_sensitive=mask_sensitive)

    def export_merged_payroll(self, format_type="excel", large_format_choice=None, mask_sensitive=None):
        return self.api.export.export_merged_payroll(format_type, large_format_choice, mask_sensitive=mask_sensitive)

    def save_payroll_session(self, session_name, treasury_name=""):
        return self.payroll_api.save_payroll_session(session_name, treasury_name)

    def restore_payroll_session(self, session_name):
        return self.payroll_api.restore_payroll_session(session_name)

    def list_payroll_sessions(self):
        return self.payroll_api.list_payroll_sessions()

    def get_payroll_preview_data(self):
        return self.payroll_api.get_payroll_preview_data()

    def get_payroll_flag_more_rows(self, flag_num, view_type="flagged", offset=2500, limit=5000):
        return self.payroll_api.get_payroll_flag_more_rows(flag_num, view_type, offset, limit)

    def get_payroll_flag_all_rows(self, flag_num, view_type="flagged"):
        return self.payroll_api.get_payroll_flag_all_rows(flag_num, view_type)

    def get_bank_account_payroll_timeline(self, bank_account):
        return self.payroll_api.get_bank_account_payroll_timeline(bank_account)

    def get_designation_manpower_timeline(self, designation, financial_year=None, ddo=None):
        return self.payroll_api.get_designation_manpower_timeline(designation, financial_year=financial_year, ddo=ddo)
