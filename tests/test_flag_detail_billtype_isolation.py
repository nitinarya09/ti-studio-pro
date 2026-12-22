import copy
import os
import sqlite3
import tempfile
import unittest

import pandas as pd

import merge_logic
import settings_manager
from services.audit_service import AuditService
from services.export_service import ExportService


def _make_sample_db(db_path: str, with_vlc: bool = False):
    conn = sqlite3.connect(db_path)
    extra_cols = ", VLC_DHCD TEXT, VLC_SHCD TEXT" if with_vlc else ""
    conn.execute(
        f"""CREATE TABLE ddo_payments (
            DDO_Code TEXT, DDO_Name TEXT, Party_Code TEXT, Account_Number TEXT, Party_Name TEXT,
            Bill_Reference_No TEXT, Bill_Type TEXT, Gross_Amount REAL, Amount_Paid REAL,
            Voucher_Number TEXT, Payment_Date TEXT, Treasury TEXT, Major_Head TEXT,
            Month TEXT, Year TEXT, Voucher_No TEXT, Detail_Head TEXT, Narration TEXT, IFSC TEXT, Aadhaar_Number TEXT
            {extra_cols}
        )"""
    )
    rows = []
    # 12 monthly Pay Bills (jump to 900,000 in Dec triggers Flag 12)
    for m in range(1, 13):
        amt = 40000 if m < 12 else 900000
        base = [
            "D1", "DDO One", "P1", "ACC_M", "Ben M", f"PAY BILL/2025/{m}", "Pay Bill",
            amt, amt, f"T01/2055/{m:02d}/2025/{m:04d}", f"2025-{m:02d}-28",
            "T01", "2055", f"{m:02d}", "2025", f"{m:04d}", "01", "Salary", "SBIN0001", "1111"
        ]
        if with_vlc:
            base.extend(["01", "SH1"])
        rows.append(tuple(base))
    # 2 DPF/GPF bills on ACC_2 (tests min_gpf_bills default/fallback = 2)
    for k in range(1, 3):
        base = [
            "D1", "DDO One", "P2", "ACC_2", "Ben Two", f"DPF/GPF/2025/{k}", "DPF/GPF",
            15000, 15000, f"T01/2055/04/2025/{100+k:04d}", f"2025-04-{10+k:02d}",
            "T01", "2055", "04", "2025", f"{100+k:04d}", "01", "GPF", "SBIN0002", "2222"
        ]
        if with_vlc:
            base.extend(["01", "SH1"])
        rows.append(tuple(base))
    base_p2 = [
        "D1", "DDO One", "P2", "ACC_2", "Ben Two", "PAY/2/1", "Pay Bill",
        50000, 50000, "T01/2055/04/2025/0999", "2025-04-28",
        "T01", "2055", "04", "2025", "0999", "01", "Salary", "SBIN0002", "2222"
    ]
    if with_vlc:
        base_p2.extend(["01", "SH1"])
    rows.append(tuple(base_p2))
    # 3 DPF/GPF bills on ACC_M (alongside Pay Bills & TA Bill)
    for k in range(1, 4):
        base = [
            "D1", "DDO One", "P1", "ACC_M", "Ben M", f"DPF/GPF/2025/{10+k}", "DPF/GPF",
            15000, 15000, f"T01/2055/04/2025/{110+k:04d}", f"2025-04-{10+k:02d}",
            "T01", "2055", "04", "2025", f"{110+k:04d}", "01", "GPF", "SBIN0001", "1111"
        ]
        if with_vlc:
            base.extend(["12", "SH2"])
        rows.append(tuple(base))
    base_ta = [
        "D1", "DDO One", "P1", "ACC_M", "Ben M", "TA/1", "TA Bill",
        250000, 250000, "T01/2055/05/2025/0201", "2025-05-11",
        "T01", "2055", "05", "2025", "0201", "12", "TA", "SBIN0001", "1111"
    ]
    if with_vlc:
        base_ta.extend(["12", "SH_BIG"])
    rows.append(tuple(base_ta))

    placeholders = ",".join(["?"] * (22 if with_vlc else 20))
    conn.executemany(f"INSERT INTO ddo_payments VALUES ({placeholders})", rows)
    conn.commit()
    conn.close()


class _DummyApi:
    def __init__(self, base_dir, active_db):
        self._base_dir = base_dir
        self._active_db = active_db
        self._mask_sensitive = False
        self.audit = None
        self.export = None
        self._current_results = {}

    def get_active_db_path(self):
        return self._active_db

    def _get_current_db_path(self):
        return self._active_db

    def _push_call(self, *args, **kwargs):
        pass


class TestFlagDetailBillTypeIsolation(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.orig_db_name = merge_logic.DB_NAME
        self.orig_settings_file = settings_manager.SETTINGS_FILE
        self.orig_settings_dict = copy.deepcopy(settings_manager._current_settings)
        settings_manager.SETTINGS_FILE = os.path.join(self.td.name, "test_settings_pro.json")
        settings_manager._current_settings = copy.deepcopy(settings_manager.DEFAULT_SETTINGS)
        merge_logic.clear_memory_caches()

    def tearDown(self):
        merge_logic.DB_NAME = self.orig_db_name
        settings_manager.SETTINGS_FILE = self.orig_settings_file
        settings_manager._current_settings = self.orig_settings_dict
        merge_logic.clear_memory_caches()
        self.td.cleanup()

    def test_flag7_detail_tier2_tier3_and_export_exclude_pay_bills(self):
        default_db = os.path.join(self.td.name, "default_stale.db")
        sqlite3.connect(default_db).close()
        active_db = os.path.join(self.td.name, "treasury_a", "payments.db")
        os.makedirs(os.path.dirname(active_db), exist_ok=True)
        _make_sample_db(active_db)

        api = _DummyApi(self.base_dir, active_db)
        audit = AuditService(api)
        export = ExportService(api)
        api.audit = audit
        api.export = export
        api._current_results = audit._current_results

        # Also test unset min_gpf_bills fallback (must still default to 2)
        settings_manager._current_settings["flag_7"]["min_gpf_bills"] = None

        # Simulate stale merge_logic.DB_NAME pointing elsewhere (multi-treasury / Web session)
        merge_logic.DB_NAME = default_db
        audit._analysis_worker(7)
        res = audit._current_results[7]
        self.assertEqual(res["total_flagged_rows"], 2)

        # Force Tier 2 SQLite lookup by dropping in-memory detail_df
        res["detail_df"] = None
        res.pop("full_detail_df", None)
        tier2 = audit.get_flag_detail_rows(7, limit=100)
        self.assertEqual({r["Bill_Type"] for r in tier2["rows"]}, {"DPF/GPF"})
        self.assertEqual(len(tier2["rows"]), 5)

        # Force Tier 3 fallback & ExportService._ensure_physical_detail_table by dropping flag_7_detail
        conn = sqlite3.connect(active_db)
        conn.execute("DROP TABLE IF EXISTS flag_7_detail")
        conn.commit()
        conn.close()

        tier3 = audit.get_flag_detail_rows(7, limit=100)
        self.assertEqual({r["Bill_Type"] for r in tier3["rows"]}, {"DPF/GPF"})
        self.assertEqual(len(tier3["rows"]), 5)

        # Even if export materializes directly after dropping flag_7_detail again
        conn = sqlite3.connect(active_db)
        row = conn.execute("SELECT type FROM sqlite_master WHERE name='flag_7_detail'").fetchone()
        if row:
            conn.execute(f"DROP {row[0].upper()} IF EXISTS flag_7_detail")
        conn.commit()
        conn.close()
        export._ensure_physical_detail_table(7, active_db)
        conn = sqlite3.connect(active_db)
        bts = [r[0] for r in conn.execute("SELECT DISTINCT Bill_Type FROM flag_7_detail").fetchall()]
        conn.close()
        self.assertEqual(bts, ["DPF/GPF"])

    def test_flag12_detail_view_and_export_only_pay_bills(self):
        active_db = os.path.join(self.td.name, "payments12.db")
        _make_sample_db(active_db)
        api = _DummyApi(self.base_dir, active_db)
        audit = AuditService(api)
        export = ExportService(api)
        api.audit = audit
        api.export = export
        api._current_results = audit._current_results

        merge_logic.DB_NAME = active_db
        audit._analysis_worker(12)

        conn = sqlite3.connect(active_db)
        view_bts = [r[0] for r in conn.execute("SELECT DISTINCT Bill_Type FROM flag_12_detail").fetchall()]
        conn.close()
        self.assertEqual(view_bts, ["Pay Bill"])

        ui = audit.get_flag_detail_rows(12, limit=100)
        self.assertEqual({r["Bill_Type"] for r in ui["rows"]}, {"Pay Bill"})

        _, det_df = export._load_flag_dfs(12)
        self.assertIsNotNone(det_df)
        self.assertEqual(set(det_df["Bill_Type"].unique()), {"Pay Bill"})

    def test_flag18_works_when_vlc_month_absent_using_month_year(self):
        active_db = os.path.join(self.td.name, "payments_vlc18.db")
        _make_sample_db(active_db, with_vlc=True)
        api = _DummyApi(self.base_dir, active_db)
        audit = AuditService(api)
        api.audit = audit
        api._current_results = audit._current_results
        merge_logic.DB_NAME = active_db
        audit._analysis_worker(18)
        res18 = audit._current_results.get(18, {})
        self.assertIsNone(res18.get("error"))
        self.assertGreaterEqual(res18.get("total_flagged_rows", 0), 1)

    def test_get_cached_df_does_not_bleed_across_real_dbs(self):
        db_a = os.path.join(self.td.name, "a.db")
        db_b = os.path.join(self.td.name, "b.db")
        for db_p, acc_val in ((db_a, "ACC_A"), (db_b, "ACC_B")):
            conn = sqlite3.connect(db_p)
            conn.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Party_Name TEXT, Bill_Type TEXT, Amount_Paid REAL)")
            conn.execute("INSERT INTO ddo_payments VALUES (?, ?, ?, ?)", (acc_val, f"Party {acc_val}", "Pay Bill", 1000.0))
            conn.commit()
            conn.close()

        df_a = merge_logic.get_cached_df(db_a, "ddo_payments", apply_exclusions=True)
        df_b = merge_logic.get_cached_df(db_b, "ddo_payments", apply_exclusions=True)
        self.assertEqual(list(df_a["Account_Number"].astype(str)), ["ACC_A"])
        self.assertEqual(list(df_b["Account_Number"].astype(str)), ["ACC_B"])

    def test_flag5_view_normalized_acc_and_legacy_nul_sanitization(self):
        active_db = os.path.join(self.td.name, "legacy_f5.db")
        conn = sqlite3.connect(active_db)
        conn.execute(
            """CREATE TABLE ddo_payments (
                DDO_Code TEXT, DDO_Name TEXT, Account_Number TEXT, Party_Name TEXT,
                Bill_Reference_No TEXT, Bill_Type TEXT, Amount_Paid REAL,
                Voucher_Number TEXT, Payment_Date TEXT, Treasury TEXT, Major_Head TEXT,
                Month TEXT, Year TEXT, Voucher_No TEXT
            )"""
        )
        # Account formatted with hyphen + embedded NUL byte in Pay Bill string (legacy pre-fix DB)
        conn.executemany(
            "INSERT INTO ddo_payments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("D1", "DDO1", "111-222", "Ben 1", "P/1", "P\x00a\x00y\x00 \x00B\x00i\x00l\x00l", 50000, "T01/2055/04/2025/0001", "2025-04-28", "T01", "2055", "04", "2025", "0001"),
                ("D1", "DDO1", "111 222", "Ben 1", "F/1", "F\x00V\x00C\x00 \x00B\x00i\x00l\x00l", 25000, "T01/2055/04/2025/0002", "2025-04-29", "T01", "2055", "04", "2025", "0002"),
            ],
        )
        conn.commit()
        conn.close()

        api = _DummyApi(self.base_dir, active_db)
        audit = AuditService(api)
        api.audit = audit
        api._current_results = audit._current_results
        merge_logic.DB_NAME = active_db

        audit._analysis_worker(5)
        res5 = audit._current_results.get(5, {})
        self.assertEqual(res5.get("total_flagged_rows"), 2)
        conn = sqlite3.connect(active_db)
        view_cnt = conn.execute("SELECT COUNT(*) FROM flag_5_detail").fetchone()[0]
        nul_cnt = conn.execute("SELECT COUNT(*) FROM ddo_payments WHERE instr(Bill_Type, char(0)) > 0").fetchone()[0]
        conn.close()
        self.assertEqual(nul_cnt, 0)
        self.assertEqual(view_cnt, 2)

    def test_payroll_cache_invalidates_on_mtime_change(self):
        import payroll_merge_logic
        import time

        pr_db = os.path.join(self.td.name, "salary_mtime.db")
        orig_pr = payroll_merge_logic.DB_NAME
        payroll_merge_logic.clear_payroll_df_cache()
        try:
            for idx, emp in enumerate(("E100", "E200")):
                conn = sqlite3.connect(pr_db)
                conn.execute("CREATE TABLE IF NOT EXISTS salary_data (Employee_Code TEXT, bill_type TEXT, GPF TEXT, DPF TEXT, GPF_DPF_PRAN_A_c_No TEXT)")
                conn.execute("DELETE FROM salary_data")
                conn.execute("INSERT INTO salary_data VALUES (?, ?, ?, ?, ?)", (emp, "Paybill", "0", "0", "123456789012"))
                conn.commit()
                conn.close()
                # Bump mtime deterministically so cached dict must reload
                os.utime(pr_db, (time.time() + idx * 5, time.time() + idx * 5))
                df = payroll_merge_logic.get_payroll_database_df(pr_db, "salary_data")
                self.assertEqual(df["Employee_Code"].to_list(), [emp])
        finally:
            payroll_merge_logic.DB_NAME = orig_pr
            payroll_merge_logic.clear_payroll_df_cache()

    def test_save_file_dialog_desktop_window_prompts_and_respects_cancel(self):
        from services.workspace_service import WorkspaceService

        export_dir = os.path.join(self.td.name, "exports")
        os.makedirs(export_dir, exist_ok=True)
        chosen_path = os.path.join(self.td.name, "Picked_Merged.csv")

        class _MockWindow:
            def __init__(self, result):
                self.result = result
                self.calls = []

            def create_file_dialog(self, *args, **kwargs):
                self.calls.append((args, kwargs))
                return self.result

        class _DialogApi:
            def __init__(self, base_dir, win):
                self._base_dir = base_dir
                self._window = win
                self._settings = {"export_folder": export_dir}

            def _get_base_dir(self):
                return self._base_dir

        win_cancel = _MockWindow(None)
        ws_cancel = WorkspaceService(_DialogApi(self.td.name, win_cancel))
        res_cancel = ws_cancel.save_file_dialog("Merged_Test.csv")
        self.assertIsNone(res_cancel)
        self.assertEqual(len(win_cancel.calls), 1)

        win_pick = _MockWindow([chosen_path])
        ws_pick = WorkspaceService(_DialogApi(self.td.name, win_pick))
        res_pick = ws_pick.save_file_dialog("Merged_Test.csv")
        self.assertEqual(res_pick, chosen_path)
        self.assertEqual(len(win_pick.calls), 1)

    def test_export_mask_default_off_label_and_single_definition(self):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        app_js = os.path.join(base_dir, "web", "js", "app.js")
        with open(app_js, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertEqual(content.count("function renderExportMaskToggleHtml("), 1)
        self.assertIn("Default: OFF", content)
        analyser_js = os.path.join(base_dir, "web", "js", "analyser.js")
        with open(analyser_js, "r", encoding="utf-8") as fh:
            analyser_text = fh.read()
        self.assertIn("onExportComplete(res.filepath, exportPlan.fmt)", analyser_text)

    def test_export_service_eval_js_routes_via_api_in_web_mode(self):
        captured = []

        class _WebModeApi:
            _window = None
            _current_results = {}

            def evaluate_js(self, code):
                captured.append(code)

        svc = ExportService(_WebModeApi())
        svc._eval_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
        self.assertEqual(captured, ["if(typeof hideExportSpinner==='function')hideExportSpinner();"])

    def test_cross_recon_and_analytics_export_prompt_and_cancel(self):
        from services.cross_audit_service import CrossAuditService

        class _ReconApi:
            def __init__(self, base_dir):
                self._base_dir = base_dir
                self._window = object()
                self._settings = {}
                self.dialog_calls = []

            def _get_base_dir(self):
                return self._base_dir

            def save_file_dialog(self, default_name="export.xlsx"):
                self.dialog_calls.append(default_name)
                return None

        r_api = _ReconApi(self.td.name)
        ca = CrossAuditService(r_api)
        ca._results_cache = {"MASTER": [{"a": 1}]}
        res = ca.export_reconciliation_report(filepath=None)
        self.assertEqual(res, {"cancelled": True})
        self.assertEqual(len(r_api.dialog_calls), 1)

    def test_frontend_export_completion_dialogs_use_showExportDoneDialog(self):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        with open(os.path.join(base_dir, "web", "js", "analytics_dashboard.js"), "r", encoding="utf-8") as fh:
            ad_txt = fh.read()
        self.assertNotIn("showExportDoneModal", ad_txt)
        self.assertGreaterEqual(ad_txt.count("showExportDoneDialog("), 2)

        with open(os.path.join(base_dir, "web", "js", "cross_reconciliation.js"), "r", encoding="utf-8") as fh:
            cr_txt = fh.read()
        self.assertIn("showExportDoneDialog(", cr_txt)

        with open(os.path.join(base_dir, "web", "js", "payroll.js"), "r", encoding="utf-8") as fh:
            pr_txt = fh.read()
        self.assertGreaterEqual(pr_txt.count("showExportDoneDialog("), 2)
        self.assertIn("maskFlag", pr_txt)


if __name__ == "__main__":
    unittest.main()
