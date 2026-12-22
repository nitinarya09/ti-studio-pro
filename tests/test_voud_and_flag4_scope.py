# -*- coding: utf-8 -*-
"""
Regression suite for v3.4.4 fixes:
1. EpayService VouD downloader bridge methods and expand_voucher_rows alignment.
2. PayrollService timeline delegation wrappers & TIStudioAPI JS/API method coverage.
3. Flag 11 & Flag 13 DuckDB date regex escaping (no {4}/{1,2} f-string evaluation errors).
4. Flag 4 Detailed Filter Options (Year, FY 2025-26, unpadded Month '4'/'Apr', Treasury,
   .0 float normalization, Date_Of_Payment fallback, blank amount_deviation -> 0%,
   DuckDB + Pandas + AuditService Universal Filter + 0-row SQLite stale table cleanup
   + rapid sequential re-run without spurious 'already_running').
5. settings_manager frozen EXE_DIR path resolution.
"""
import os
import re
import sys
import json
import sqlite3
import threading
import pytest
import pandas as pd

PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POL_DIR = os.path.join(PROJ_ROOT, "POL Analyser")
for _p in (PROJ_ROOT, POL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import settings_manager
import merge_logic
import flag_4
import flag_11
import flag_13
from api import TIStudioAPI
from services.epay_service import EpayService, expand_voucher_rows


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Isolate settings_manager and merge_logic globals to a temporary workspace."""
    orig_settings_file = settings_manager.SETTINGS_FILE
    orig_db = getattr(merge_logic, "DB_NAME", None)
    orig_tbl = getattr(merge_logic, "TABLE_NAME", None)
    orig_raw = getattr(merge_logic, "_DF_CACHE_RAW", None)
    orig_flt = getattr(merge_logic, "_DF_CACHE_FILTERED", None)

    tmp_settings = tmp_path / "settings_pro.json"
    src_settings = os.path.join(PROJ_ROOT, "settings_pro.json")
    if os.path.exists(src_settings):
        with open(src_settings, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        data = {}
    # Keep tests hermetic regardless of live user filter selections in repo settings_pro.json
    data["flag_4"] = {"min_amount": 0.0, "amount_deviation": 0.0, "parallel_workers": 4}
    with open(tmp_settings, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=4)

    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    settings_manager.load_settings()

    yield tmp_path

    settings_manager.SETTINGS_FILE = orig_settings_file
    settings_manager.load_settings()
    merge_logic.DB_NAME = orig_db
    merge_logic.TABLE_NAME = orig_tbl
    merge_logic._DF_CACHE_RAW = orig_raw
    merge_logic._DF_CACHE_FILTERED = orig_flt


def _create_flag4_test_db(db_path: str, include_ym_cols: bool = True):
    rows = [
        # FY 2024-25 (Jan/Mar 2025): Acc A1 duplicate 10000 x2
        ("1", "A10001", "ALPHA SUPPLIERS", 10000.0, "15/03/2025", "330/2056/032024-25/0001", "330", "2056", "03", "2025", "FVC Bill"),
        ("2", "A10001", "ALPHA SUPPLIERS", 10000.0, "20/03/2025", "330/2056/032024-25/0002", "330", "2056", "03", "2025", "FVC Bill"),
        # FY 2025-26 (Apr 2025): Acc B1 duplicate 20000 x2
        ("3", "B20002", "BETA TRADERS", 20000.0, "17/04/2025", "330/2056/042025-26/0010", "330", "2056", "04", "2025", "FVC Bill"),
        ("4", "B20002", "BETA TRADERS", 20000.0, "25/04/2025", "330/2056/042025-26/0011", "330", "2056", "04", "2025", "FVC Bill"),
        # FY 2025-26 (Feb 2026): Acc C1 duplicate 30000 x2
        ("5", "C30003", "GAMMA CORP", 30000.0, "12/02/2026", "330/2056/022025-26/0020", "330", "2056", "02", "2026", "FVC Bill"),
        ("6", "C30003", "GAMMA CORP", 30000.0, "18/02/2026", "330/2056/022025-26/0021", "330", "2056", "02", "2026", "FVC Bill"),
        # Different treasury 190 (2025, month 04): Acc D1 duplicate 15000 x2
        ("7", "D40004", "DELTA ENTERPRISES", 15000.0, "05/04/2025", "190/2056/042025-26/0005", "190", "2056", "04", "2025", "FVC Bill"),
        ("8", "D40004", "DELTA ENTERPRISES", 15000.0, "09/04/2025", "190/2056/042025-26/0006", "190", "2056", "04", "2025", "FVC Bill"),
        # Distinct amount in 2025 + Distinct near-match (0.5% diff) to test default dev=0% vs 1%
        ("9", "E50005", "EPSILON WORKS", 10000.0, "10/05/2025", "330/2056/052025-26/0030", "330", "2056", "05", "2025", "FVC Bill"),
        ("10", "E50005", "EPSILON WORKS", 10050.0, "11/05/2025", "330/2056/052025-26/0031", "330", "2056", "05", "2025", "FVC Bill"),
    ]
    cols = ["SrNo", "Account_Number", "Party_Name", "Amount_Paid", "Date_Of_Payment", "Voucher_Number", "Treasury", "Major_Head", "Month", "Year", "Bill_Type"]
    df = pd.DataFrame(rows, columns=cols)
    if not include_ym_cols:
        df = df.drop(columns=["Year", "Month"])
    conn = sqlite3.connect(db_path)
    df.to_sql("ddo_payments", conn, if_exists="replace", index=False)
    conn.commit()
    conn.close()
    return df


def test_epay_voud_methods_and_all_api_delegations():
    """Verify all EpayService VouD methods, expand_voucher_rows, PayrollService, and JS API surface."""
    for attr in (
        "launch_voud_downloader",
        "load_vouchers_from_excel",
        "get_voucher_download_dir",
        "open_voucher_download_folder",
        "get_voucher_session_status",
        "logout_voucher_session",
        "stop_voucher_download",
    ):
        assert hasattr(EpayService, attr), f"Missing EpayService method: {attr}"

    expanded = expand_voucher_rows([{
        "Account_Number": "1234567890",
        "Duplicate_Amount": 5000.0,
        "Beneficiary_Names": "TEST VENDOR",
        "Voucher_Numbers": "330/2056/042025-26/0001, 330/2056/052025-26/0002",
    }])
    assert len(expanded) == 2
    assert expanded[0]["Voucher_No"] == "0001"
    assert expanded[1]["Voucher_No"] == "0002"
    assert expanded[0]["SrNo"] != expanded[1]["SrNo"]

    api = TIStudioAPI(settings={}, base_dir=PROJ_ROOT)
    # Check every JS pywebview.api.<fn> resolves on TIStudioAPI
    js_calls = set()
    web_dir = os.path.join(PROJ_ROOT, "web")
    for dp, _, fs in os.walk(web_dir):
        for fn in fs:
            if fn.endswith((".js", ".html")):
                txt = open(os.path.join(dp, fn), encoding="utf-8", errors="ignore").read()
                js_calls.update(re.findall(r"pywebview\.api\.([a-zA-Z_][a-zA-Z0-9_]*)", txt))
    missing_js = [m for m in sorted(js_calls) if not hasattr(api, m)]
    assert not missing_js, f"Missing JS API methods on TIStudioAPI: {missing_js}"

    # Check every service delegation inside api.py resolves cleanly
    api_src = open(os.path.join(PROJ_ROOT, "api.py"), encoding="utf-8").read()
    for svc_name, method_name in sorted(set(re.findall(
        r"self\.(workspace|audit|epay|export|payroll|updater|diagnostics|devtools)\.([a-zA-Z_][a-zA-Z0-9_]*)",
        api_src,
    ))):
        assert hasattr(getattr(api, svc_name), method_name), f"Broken api.py delegation: {svc_name}.{method_name}"


def test_flag11_and_flag13_duckdb_ddmmyyyy_date_extraction(isolated_env):
    """Ensure Check 11 & Check 13 DuckDB SQL properly escape regex braces for DD/MM/YYYY dates."""
    db_path = str(isolated_env / "f11_13.db")
    df = pd.DataFrame([
        {"Account_Number": "ACC999001", "Party_Name": "EMP ONE", "Amount_Paid": 40000.0, "Bill_Type": "Pay Bill", "Date_Of_Payment": "05/04/2025", "Voucher_Number": "V1", "DDO_Code": "D1"},
        {"Account_Number": "ACC999001", "Party_Name": "EMP ONE", "Amount_Paid": 45000.0, "Bill_Type": "Pay Bill", "Date_Of_Payment": "12/04/2025", "Voucher_Number": "V2", "DDO_Code": "D1"},
        {"Account_Number": "ACC999002", "Party_Name": "EMP TWO", "Amount_Paid": 30000.0, "Bill_Type": "Pay Bill", "Date_Of_Payment": "05/05/2025", "Voucher_Number": "V3", "DDO_Code": "D1"},
        {"Account_Number": "ACC999003", "Party_Name": "EMP THREE", "Amount_Paid": 60000.0, "Bill_Type": "Pay Bill", "Date_Of_Payment": "15/06/2025", "Voucher_Number": "V4", "DDO_Code": "D1"},
        {"Account_Number": "ACC999003", "Party_Name": "EMP THREE", "Amount_Paid": 60000.0, "Bill_Type": "Pay Bill", "Date_Of_Payment": "20/06/2025", "Voucher_Number": "V5", "DDO_Code": "D1"},
    ])
    conn = sqlite3.connect(db_path)
    df.to_sql("ddo_payments", conn, if_exists="replace", index=False)
    conn.commit()
    conn.close()
    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"

    settings_manager.set_setting("flag_11", "min_pay_bills", 2)
    res11 = flag_11.run_analysis(db_path, "ddo_payments")
    assert res11.get("error") is None
    assert set(res11["flagged_df"]["Account Number"]) == {"ACC999001", "ACC999003"}
    m11 = dict(zip(res11["flagged_df"]["Account Number"], res11["flagged_df"]["Month_Year"]))
    assert m11["ACC999001"] == "2025-04"
    assert m11["ACC999003"] == "2025-06"

    res13 = flag_13.run_analysis(db_path, "ddo_payments")
    assert res13.get("error") is None
    assert list(res13["flagged_df"]["Account Number"]) == ["ACC999003"]
    assert res13["flagged_df"]["Month_Year"].iloc[0] == "2025-06"


def test_flag4_scope_filters_duckdb_and_pandas_and_date_fallback(isolated_env):
    """Test Year, FY ('2025-26'), unpadded Month ('4'), Apr, Treasury, blank dev, and Date_Of_Payment fallback."""
    db_path = str(isolated_env / "flag4_scope.db")
    _create_flag4_test_db(db_path, include_ym_cols=True)
    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"

    # Default (no scope filter, blank amount_deviation -> 0.0% so EPSILON 10000 vs 10050 NOT flagged)
    res_all = flag_4.run_analysis(db_path, "ddo_payments", {"year": "", "month": "", "treasury": "", "amount_deviation": ""})
    assert res_all.get("error") is None
    assert res_all["total_cases"] == 4  # A1, B1, C1, D1

    # Calendar Year 2025 -> A1 (Mar 2025), B1 (Apr 2025), D1 (Apr 2025) = 3 cases
    res_2025 = flag_4.run_analysis(db_path, "ddo_payments", {"year": "2025", "amount_deviation": ""})
    assert res_2025["total_cases"] == 3
    assert set(res_2025["flagged_df"]["Account_Number"]) == {"A10001", "B20002", "D40004"}

    # Float '.0' string Year '2026.0' -> C1 = 1 case
    res_2026 = flag_4.run_analysis(db_path, "ddo_payments", {"year": "2026.0"})
    assert res_2026["total_cases"] == 1
    assert set(res_2026["flagged_df"]["Account_Number"]) == {"C30003"}

    # Financial Year '2025-26' -> Apr 2025 to Mar 2026 -> B1, C1, D1 = 3 cases (excludes A1 Mar 2025)
    res_fy = flag_4.run_analysis(db_path, "ddo_payments", {"year": "2025-26"})
    assert res_fy["total_cases"] == 3
    assert set(res_fy["flagged_df"]["Account_Number"]) == {"B20002", "C30003", "D40004"}

    # Unpadded Month '4' + Month abbreviation 'Apr' -> B1, D1 = 2 cases
    res_m4 = flag_4.run_analysis(db_path, "ddo_payments", {"month": "4"})
    assert res_m4["total_cases"] == 2
    assert set(res_m4["flagged_df"]["Account_Number"]) == {"B20002", "D40004"}

    res_mapr = flag_4.run_analysis(db_path, "ddo_payments", {"month": "Apr"})
    assert res_mapr["total_cases"] == 2

    # Combined Year + Treasury -> B1 only
    res_tr = flag_4.run_analysis(db_path, "ddo_payments", {"year": "2025-26", "month": "4", "treasury": "330"})
    assert res_tr["total_cases"] == 1
    assert list(res_tr["flagged_df"]["Account_Number"]) == ["B20002"]

    # Date_Of_Payment fallback when DB lacks Year/Month columns completely
    db_nodate_cols = str(isolated_env / "flag4_noym.db")
    df_noym = _create_flag4_test_db(db_nodate_cols, include_ym_cols=False)
    res_noym_fy = flag_4.run_analysis(db_nodate_cols, "ddo_payments", {"year": "2025-26", "month": "4"})
    assert res_noym_fy["total_cases"] == 2
    assert set(res_noym_fy["flagged_df"]["Account_Number"]) == {"B20002", "D40004"}

    # Pandas Attempt 2 fallback (missing physical DB / DuckDB bypassed -> merge_logic cache)
    merge_logic._DF_CACHE_RAW = df_noym.copy()
    merge_logic._DF_CACHE_FILTERED = df_noym.copy()
    res_pd = flag_4.run_analysis(str(isolated_env / "nonexistent_pandas_only.db"), "ddo_payments", {"year": "2025-26", "treasury": "330"})
    assert res_pd.get("error") is None
    assert res_pd["total_cases"] == 2  # B1 (Apr 2025) & C1 (Feb 2026)
    assert set(res_pd["flagged_df"]["Account_Number"]) == {"B20002", "C30003"}


def test_audit_service_rapid_rerun_and_empty_sqlite_cleanup(isolated_env):
    """Verify rapid Save & Apply re-run never triggers already_running and 0-row filter clears stale SQLite."""
    db_path = str(isolated_env / "audit_flow.db")
    _create_flag4_test_db(db_path, include_ym_cols=True)
    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"

    api = TIStudioAPI(settings={"username": "Auditor", "storage_root": str(isolated_env), "downloader_folder": str(isolated_env)}, base_dir=PROJ_ROOT)
    events = []
    ev = threading.Event()

    def _push(fn, payload):
        if fn in ("onAnalysisComplete", "onAnalysisError"):
            events.append((fn, payload))
            ev.set()

    api._push_call = _push

    def _run_with_year(yr_val: str):
        cfg = api.audit.get_flag_settings("4")
        vals = {f["key"]: f["value"] for f in cfg["fields"]}
        vals["year"] = yr_val
        vals["amount_deviation"] = "0"
        api.audit.save_flag_settings("4", vals)
        ev.clear()
        ret = api.audit.run_flag_analysis("4")
        assert ret == {"status": "started"}, f"Unexpected status on yr={yr_val!r}: {ret}"
        assert ev.wait(timeout=15), f"Timed out waiting for analysis on yr={yr_val!r}"
        fn, payload = events[-1]
        assert fn == "onAnalysisComplete", f"Unexpected error event: {payload}"
        return payload

    # 1. Unfiltered (4 cases)
    p1 = _run_with_year("")
    assert p1["total_flagged_rows"] == 4

    # 2. Immediate re-run with FY '2025-26' right after onAnalysisComplete (must NOT say already_running)
    p2 = _run_with_year("2025-26")
    assert p2["total_flagged_rows"] == 3
    pg2 = api.audit.get_flag_page(4, view_type="flagged", offset=0, limit=50, search="")
    assert pg2["total"] == 3

    # 3. Immediate re-run yielding 0 rows must overwrite/clear stale flag_4_summary & flag_4_detail
    p3 = _run_with_year("1999")
    assert p3["total_flagged_rows"] == 0
    pg3 = api.audit.get_flag_page(4, view_type="flagged", offset=0, limit=50, search="")
    assert pg3["total"] == 0
    pg3_det = api.audit.get_flag_page(4, view_type="detail", offset=0, limit=50, search="")
    assert pg3_det["total"] == 0


def test_settings_manager_frozen_exe_dir_resolution(tmp_path):
    """Verify frozen builds resolve settings_pro.json to EXE_DIR (seeding from _MEIPASS if missing)."""
    import importlib
    exe_dir = tmp_path / "app"
    meipass_dir = exe_dir / "_internal"
    exe_dir.mkdir()
    meipass_dir.mkdir()
    with open(meipass_dir / "settings_pro.json", "w", encoding="utf-8") as fh:
        json.dump({"flag_4": {"year": ""}}, fh)

    orig_frozen = getattr(sys, "frozen", False)
    orig_exec = sys.executable
    orig_meipass = getattr(sys, "_MEIPASS", None)
    orig_sf = settings_manager.SETTINGS_FILE
    try:
        sys.frozen = True
        sys.executable = str(exe_dir / "TI Studio Pro.exe")
        sys._MEIPASS = str(meipass_dir)
        reloaded = importlib.reload(settings_manager)
        assert os.path.normpath(reloaded.SETTINGS_FILE) == os.path.normpath(str(exe_dir / "settings_pro.json"))
        assert os.path.exists(reloaded.SETTINGS_FILE)
    finally:
        if orig_frozen:
            sys.frozen = orig_frozen
        elif hasattr(sys, "frozen"):
            delattr(sys, "frozen")
        sys.executable = orig_exec
        if orig_meipass is not None:
            sys._MEIPASS = orig_meipass
        elif hasattr(sys, "_MEIPASS"):
            delattr(sys, "_MEIPASS")
        importlib.reload(settings_manager)
        settings_manager.SETTINGS_FILE = orig_sf
        settings_manager.load_settings()


def test_playwright_flag4_settings_save_and_apply_e2e(isolated_env):
    """End-to-end browser UI test driving real TIStudioAPI + AuditService through Flag 4 Settings."""
    playwright_sync = pytest.importorskip("playwright.sync_api")
    import http.server
    import socketserver

    db_path = str(isolated_env / "ui_flag4.db")
    _create_flag4_test_db(db_path, include_ym_cols=True)
    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"

    api = TIStudioAPI(settings={"username": "Auditor", "storage_root": str(isolated_env), "downloader_folder": str(isolated_env)}, base_dir=PROJ_ROOT)
    push_queue = []
    push_lock = threading.Lock()
    done_event = threading.Event()

    def _push(fn, payload):
        with push_lock:
            push_queue.append((fn, payload))
        if fn in ("onAnalysisComplete", "onAnalysisError"):
            done_event.set()

    api._push_call = _push

    web_dir = os.path.join(PROJ_ROOT, "web")
    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=web_dir, **kwargs)
        def log_message(self, format, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), _QuietHandler)
    port = httpd.server_address[1]
    srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv_thread.start()

    try:
        with playwright_sync.sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception:
                browser = p.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            js_errors = []
            page.on("pageerror", lambda e: js_errors.append(str(e)))
            # Keep web_bridge.js in offline test mode without FastAPI session redirect
            page.route("**/api/auth/me", lambda r: r.fulfill(status=200, content_type="application/json", body='{"user":{"username":"Auditor","display_name":"Auditor","role":"user"}}'))
            page.route("**/api/rpc/*", lambda r: r.fulfill(status=200, content_type="application/json", body='{"success":true,"data":{}}'))
            page.goto(f"http://127.0.0.1:{port}/index.html")

            def _py_get_flag_settings(fn):
                return api.audit.get_flag_settings(fn)

            def _py_save_flag_settings(fn, vals):
                return api.audit.save_flag_settings(fn, vals)

            def _py_run_flag_analysis(fn):
                done_event.clear()
                return api.audit.run_flag_analysis(fn)

            def _py_get_flag_page(fn, view_type="flagged", offset=0, limit=500, search=""):
                return api.audit.get_flag_page(fn, view_type=view_type, offset=offset, limit=limit, search=search)

            def _py_wait_and_flush():
                assert done_event.wait(timeout=15), "Timed out waiting for AuditService completion"
                with push_lock:
                    items = list(push_queue)
                    push_queue.clear()
                return json.dumps(items, default=str)

            page.expose_function("pyGetFlagSettings", _py_get_flag_settings)
            page.expose_function("pySaveFlagSettings", _py_save_flag_settings)
            page.expose_function("pyRunFlagAnalysis", _py_run_flag_analysis)
            page.expose_function("pyGetFlagPage", _py_get_flag_page)
            page.expose_function("pyWaitAndFlush", _py_wait_and_flush)

            # Initialize analyzer DOM container + bridge pywebview.api to real Python TIStudioAPI
            page.evaluate("""() => {
                window.mergeResult = { total_rows: 10, columns: ['Account_Number', 'Year', 'Month'] };
                window.pywebview = {
                    api: {
                        get_flag_settings: (fn) => window.pyGetFlagSettings(fn),
                        save_flag_settings: (fn, vals) => window.pySaveFlagSettings(fn, vals),
                        run_flag_analysis: async (fn) => {
                            const res = await window.pyRunFlagAnalysis(fn);
                            if (res && res.status === 'started') {
                                setTimeout(async () => {
                                    const events = JSON.parse(await window.pyWaitAndFlush());
                                    for (const [evName, payload] of events) {
                                        if (typeof window[evName] === 'function') {
                                            window[evName](payload);
                                        }
                                    }
                                }, 10);
                            }
                            return res;
                        },
                        get_flag_page: (fn, vt, off, lim, s) => window.pyGetFlagPage(fn, vt, off, lim, s),
                        save_session_state: async () => ({ status: 'ok' }),
                        exclude_party: async () => ({ status: 'ok' })
                    }
                };
                if (!document.getElementById('flag-content')) {
                    const div = document.createElement('div');
                    div.id = 'flag-content';
                    document.body.appendChild(div);
                }
            }""")

            # Step 1: Load initial Flag 4 (4 cases)
            page.evaluate("() => loadFlag(4)")
            page.wait_for_function("() => (document.getElementById('flag-record-badge')?.innerText || '').includes('Cases:') && (document.getElementById('flag-record-badge')?.innerText || '').includes('4')")

            # Step 2: Open Settings -> set Year='2025-26' -> Save & Apply -> badge updates to Cases: 3 and A10001 excluded
            page.evaluate("() => openFlagSettings(4)")
            page.wait_for_selector("#fs-year")
            page.fill("#fs-year", "2025-26")
            page.click("#flag-settings-modal button.btn-primary")
            page.wait_for_function("() => (document.getElementById('flag-record-badge')?.innerText || '').includes('3')")
            table_text = page.locator("#flag-table-container").inner_text()
            assert "B20002" in table_text and "C30003" in table_text and "A10001" not in table_text

            # Step 3: Filter yielding 0 rows ('1999') renders clear empty-state message (never stale or blank)
            page.evaluate("() => openFlagSettings(4)")
            page.wait_for_selector("#fs-year")
            page.fill("#fs-year", "1999")
            page.click("#flag-settings-modal button.btn-primary")
            page.wait_for_function("() => (document.getElementById('flag-record-badge')?.innerText || '').includes('0')")
            empty_text = page.locator("#flag-table-container").inner_text()
            assert "No Matching Flagged Records Found" in empty_text

            # Step 4: Blank amount_deviation + Month '4' + Treasury '330' -> 1 case (B20002)
            page.evaluate("() => openFlagSettings(4)")
            page.wait_for_selector("#fs-year")
            page.fill("#fs-year", "")
            page.fill("#fs-month", "4")
            page.fill("#fs-treasury", "330")
            page.click("#flag-settings-modal button.btn-primary")
            page.wait_for_function("() => (document.getElementById('flag-record-badge')?.innerText || '').includes('1')")
            filtered_text = page.locator("#flag-table-container").inner_text()
            assert "B20002" in filtered_text and "D40004" not in filtered_text
            assert not js_errors, f"Unexpected browser JS errors: {js_errors}"
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_flag4_complete_records_mixed_mh_formats_and_amounts(isolated_env, monkeypatch):
    """Flag 4 must return all 3+ matching rows across NULL/.0 Major_Head, comma/₹ amounts, formatted accounts, and timestamps."""
    import exclusion_helper
    from services.audit_service import AuditService

    db_path = str(isolated_env / "flag4_complete.db")
    df = pd.DataFrame([
        {
            "Account_Number": "220880058477593",
            "Party_Name": "manshuklal gond",
            "Amount_Paid": "4,00,000",
            "Date_Of_Payment": "03/11/2025",
            "Voucher_Number": "340/2245/112025-26/0008",
            "Treasury": "340",
            "Major_Head": "2245",
            "Bill_Type": "FVC Bill",
            "DDO_Code": "3400709006",
            "Month": "11",
            "Year": "2025",
        },
        {
            "Account_Number": "220880058477593.0",
            "Party_Name": "manshuklal gond",
            "Amount_Paid": 400000,
            "Date_Of_Payment": "05/10/2026 00:00:00",
            "Voucher_Number": "340/2245/102026-27/0019",
            "Treasury": "340",
            "Major_Head": "2245.0",
            "Bill_Type": "FVC Bill",
            "DDO_Code": "3400709006",
            "Month": "10",
            "Year": "2026",
        },
        {
            "Account_Number": "2208 8005 8477 593",
            "Party_Name": "manshuklal gond",
            "Amount_Paid": "₹4,00,000.00",
            "Date_Of_Payment": "15-Nov-2025",
            "Voucher_Number": "340/2245/112025-26/0099",
            "Treasury": "340",
            "Major_Head": None,
            "Bill_Type": "GR Bill",
            "DDO_Code": "3400709006",
            "Month": "11",
            "Year": "2025",
        },
        {
            "Account_Number": "999900001111222",
            "Party_Name": "salaried staff",
            "Amount_Paid": "50,000",
            "Date_Of_Payment": "03/11/2025",
            "Voucher_Number": "340/2245/112025-26/0100",
            "Treasury": "340",
            "Major_Head": "2245",
            "Bill_Type": "Pay Bill",
            "DDO_Code": "3400709006",
            "Month": "11",
            "Year": "2025",
        },
        {
            "Account_Number": "999900001111222",
            "Party_Name": "salaried staff",
            "Amount_Paid": "50,000",
            "Date_Of_Payment": "03/12/2025",
            "Voucher_Number": "340/2245/122025-26/0101",
            "Treasury": "340",
            "Major_Head": "2245",
            "Bill_Type": "Pay Bill",
            "DDO_Code": "3400709006",
            "Month": "12",
            "Year": "2025",
        },
    ])

    with sqlite3.connect(db_path) as con:
        df.to_sql("ddo_payments", con, if_exists="replace", index=False)

    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"
    settings_manager.set_setting("flag_4", "min_amount", 0.0)
    settings_manager.set_setting("flag_4", "max_amount", 999999999.0)
    settings_manager.set_setting("flag_4", "amount_deviation", 0.0)
    settings_manager.set_setting("flag_4", "major_head", ["2245"])

    # 1) DuckDB exact engine
    res_exact = flag_4.run_analysis(db_path, "ddo_payments", params={"amount_deviation": 0.0, "major_head": ["2245"]})
    assert res_exact.get("error") is None
    assert len(res_exact["flagged_df"]) == 1
    assert int(res_exact["flagged_df"].iloc[0]["Duplicate_Count"]) == 3
    assert len(res_exact["detail_df"]) == 3
    assert "999900001111222" not in set(res_exact["detail_df"]["Account_Number"].astype(str))

    # 2) DuckDB tolerance (> 0) engine
    res_tol = flag_4.run_analysis(db_path, "ddo_payments", params={"amount_deviation": 5.0, "major_head": ["2245"]})
    assert res_tol.get("error") is None
    assert len(res_tol["detail_df"]) == 3

    # 3) Pandas fallback engine (empty db_name + monkeypatched cache forces Pandas fallback)
    monkeypatch.setattr(merge_logic, "get_cached_df", lambda *_a, **_kw: df.copy())
    res_pd = flag_4.run_analysis("", "ddo_payments", params={"amount_deviation": 0.0, "major_head": ["2245"]})
    assert res_pd.get("error") is None
    assert len(res_pd["detail_df"]) == 3
    assert int(res_pd["flagged_df"].iloc[0]["Duplicate_Count"]) == 3

    # 4) AuditService.get_flag_detail_rows compound key matches formatted Account_Number + comma amount
    class _DummyAPI:
        _base_dir = str(isolated_env)
        def emit_progress(self, *a, **kw): pass
        def emit_log(self, *a, **kw): pass

    svc = AuditService(_DummyAPI())
    svc._current_results[4] = res_exact
    checked_rows = svc.get_flag_detail_rows(4, limit=100, checked_accounts=["220880058477593_400000"], group_col="Account_Number")
    assert checked_rows["total_rows"] == 3, f"Expected all 3 rows from AuditService compound lookup, got {checked_rows['total_rows']}"
    assert len(checked_rows["rows"]) == 3


def test_checks_2_3_11_12_13_17_and_search_completeness(isolated_env):
    """Checks 2, 3, 11, 12, 13, 17 and SearchService must include formatted accounts, comma amounts, and NULL/.0 Major_Head rows."""
    import flag_2
    import flag_3
    import flag_12
    import flag_17
    from services.search_service import SearchService

    db_path = str(isolated_env / "all_checks_complete.db")
    df = pd.DataFrame([
        # Trigger Flag 2 (multi party_code), Flag 3 (multi bill_type), Search comma sum (4,00,000)
        {
            "Account_Number": "555500001111", "Party_Code": "PC1", "Party_Name": "Vendor Alpha",
            "Amount_Paid": "2,50,000", "Date_Of_Payment": "01/05/2025",
            "Voucher_Number": "340/2245/052025-26/0001", "Treasury": "340",
            "Major_Head": "2245.0", "Bill_Type": "FVC Bill", "DDO_Code": "DDO1", "Month": "5", "Year": "2025",
        },
        {
            "Account_Number": "5555 0000 1111.0", "Party_Code": "PC2", "Party_Name": "Vendor Alpha",
            "Amount_Paid": "1,50,000.00", "Date_Of_Payment": "15-May-2025",
            "Voucher_Number": "340/2245/052025-26/0002", "Treasury": "340",
            "Major_Head": None, "Bill_Type": "MPTC 66", "DDO_Code": "DDO1", "Month": "5", "Year": "2025",
        },
        # Trigger Flag 17 (same acc + same comma/numeric amount across 2 vouchers under 2245) + Flag 3
        {
            "Account_Number": "666600003333", "Party_Code": "PC4", "Party_Name": "Supplier Gamma",
            "Amount_Paid": "60,000", "Date_Of_Payment": "02/06/2025",
            "Voucher_Number": "340/2245/062025-26/0020", "Treasury": "340",
            "Major_Head": "2245", "Bill_Type": "FVC Bill", "DDO_Code": "DDO3", "Month": "6", "Year": "2025",
        },
        {
            "Account_Number": "6666-0000-3333.0", "Party_Code": "PC4", "Party_Name": "Supplier Gamma",
            "Amount_Paid": 60000, "Date_Of_Payment": "15/06/2025",
            "Voucher_Number": "340/2245/062025-26/0021", "Treasury": "340",
            "Major_Head": None, "Bill_Type": "FVC Bill", "DDO_Code": "DDO3", "Month": "6", "Year": "2025",
        },
        # Trigger Flag 11 (3 Pay Bills in June 2025), Flag 12 (>= 2,00,000), & Flag 13 (2x same Pay Bill amount in June 2025)
        {
            "Account_Number": "777700002222", "Party_Code": "PC3", "Party_Name": "Employee Beta",
            "Amount_Paid": "2,50,000", "Date_Of_Payment": "02/06/2025 10:30:00",
            "Voucher_Number": "340/2245/062025-26/0010", "Treasury": "340",
            "Major_Head": "2245", "Bill_Type": "Pay Bill", "DDO_Code": "DDO2", "Month": "6", "Year": "2025",
        },
        {
            "Account_Number": "7777-0000-2222", "Party_Code": "PC3", "Party_Name": "Employee Beta",
            "Amount_Paid": 250000, "Date_Of_Payment": "10/06/2025",
            "Voucher_Number": "340/2245/062025-26/0011", "Treasury": "340",
            "Major_Head": None, "Bill_Type": "Pay Bill", "DDO_Code": "DDO2", "Month": "6", "Year": "2025",
        },
        {
            "Account_Number": "777700002222.0", "Party_Code": "PC3", "Party_Name": "Employee Beta",
            "Amount_Paid": "₹1,20,000", "Date_Of_Payment": "20-Jun-2025",
            "Voucher_Number": "340/2245/062025-26/0012", "Treasury": "340",
            "Major_Head": "2245.0", "Bill_Type": "Pay Bill", "DDO_Code": "DDO2", "Month": "6", "Year": "2025",
        },
    ])

    with sqlite3.connect(db_path) as con:
        df.to_sql("ddo_payments", con, if_exists="replace", index=False)

    merge_logic.DB_NAME = db_path
    merge_logic.TABLE_NAME = "ddo_payments"

    # Flag 2: normalized detail join finds both rows despite spaces + .0
    res2 = flag_2.run_analysis_flag2(db_path, "ddo_payments")
    assert res2.get("error") is None
    assert len(res2["flagged_df"]) >= 1
    with sqlite3.connect(db_path) as con:
        f2_rows = con.execute("SELECT count(*) FROM flag_2_detail").fetchone()[0]
    assert f2_rows == 2, f"flag_2_detail should have 2 rows, got {f2_rows}"

    # Flag 3: normalized detail join + no LIMIT 5000 truncation (all 3 accounts: 2 + 2 + 3 = 7 rows)
    res3 = flag_3.run_analysis(db_path, "ddo_payments")
    assert res3.get("error") is None
    assert len(res3["flagged_df"]) >= 3
    with sqlite3.connect(db_path) as con:
        f3_rows = con.execute("SELECT count(*) FROM flag_3_detail").fetchone()[0]
    assert f3_rows == 7, f"flag_3_detail should have 7 rows across all formatted accounts, got {f3_rows}"

    # Flag 11 (2245 filter): comma amounts & NULL/.0 Major_Head & timestamp dates -> all 3 matching Pay Bill rows
    settings_manager.set_setting("flag_11", "major_head", ["2245"])
    res11 = flag_11.run_analysis(db_path, "ddo_payments")
    assert res11.get("error") is None
    assert res11["total_payments"] == 3
    with sqlite3.connect(db_path) as con:
        f11_cnt = con.execute("SELECT count(*) FROM flag_11_detail").fetchone()[0]
    assert f11_cnt == 3, f"flag_11_detail expected 3 rows, got {f11_cnt}"

    # Flag 12: Account 777700002222 Pay Bills (`2,50,000` + `250000` + `₹1,20,000`) -> all 3 rows in flag_12_detail
    settings_manager.set_setting("flag_12", "major_head", ["2245"])
    res12 = flag_12.run_analysis_flag12(db_path, "ddo_payments", high_amount=200000.0, suspicious_amount=200000.0, suspicious_count=1)
    assert res12.get("error") is None
    with sqlite3.connect(db_path) as con:
        f12_cnt = con.execute("SELECT count(*) FROM flag_12_detail").fetchone()[0]
    assert f12_cnt == 3, f"flag_12_detail expected 3 rows, got {f12_cnt}"

    # Flag 13 (2+ same-amount Pay Bills in June 2025 under 2245) -> both 2,50,000 rows in flag_13_detail
    settings_manager.set_setting("flag_13", "major_head", ["2245"])
    res13 = flag_13.run_analysis(db_path, "ddo_payments")
    assert res13.get("error") is None
    with sqlite3.connect(db_path) as con:
        f13_cnt = con.execute("SELECT count(*) FROM flag_13_detail").fetchone()[0]
    assert f13_cnt == 2, f"flag_13_detail expected 2 rows, got {f13_cnt}"

    # Flag 17 (same acc + same comma/int amount across 2 FVC vouchers under 2245)
    res17 = flag_17.run_analysis(db_path, "ddo_payments", custom_params={"min_accounts_per_voucher": 1, "min_vouchers_sharing_set": 2, "major_head": ["2245"]})
    assert res17.get("error") is None
    assert len(res17["flagged_df"]) >= 1
    assert res17["detail_rows"] == 2

    # SearchService strips commas & ₹ before summing (`2,50,000` + `1,50,000` -> 400000.0)
    class _SearchAPI:
        _base_dir = str(isolated_env)
        def get_active_db_path(self): return db_path
        def get_active_payroll_db_path(self): return str(isolated_env / "no_pay.db")

    srch = SearchService(_SearchAPI()).search_entity("Vendor Alpha")
    assert srch["found"] is True
    assert srch["results"][0]["total_amount"] == pytest.approx(400000.0, abs=0.01)


@pytest.fixture(autouse=True)
def _isolate_voud_scope_runtime_dirs(tmp_path, monkeypatch):
    """Ensure VouD/Flag 4 tests never create USER_DATA or settings under repo root."""
    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.workspace_service.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.voucher_session_manager.EXE_DIR", str(tmp_path))

