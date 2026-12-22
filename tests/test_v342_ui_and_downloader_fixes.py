import os
import re
import pytest

def test_standalone_voucher_automation_exports():
    """Verify that search_voucher, wait_for_page_ready, and wait_and_get_locator are properly defined and callable."""
    from web.voud import standalone_voucher_automation as sva
    assert hasattr(sva, "search_voucher"), "search_voucher must be exported"
    assert hasattr(sva, "wait_for_page_ready"), "wait_for_page_ready must be exported"
    assert hasattr(sva, "wait_and_get_locator"), "wait_and_get_locator must be exported"
    assert callable(sva.search_voucher)
    assert callable(sva.wait_for_page_ready)
    assert callable(sva.wait_and_get_locator)

def test_payroll_downloader_service_imports():
    """Verify services.payroll_downloader_service imports cleanly without NameError or ImportError."""
    import services.payroll_downloader_service as pld
    assert hasattr(pld, "PayrollDownloaderService")

def test_pol_downloader_n5_no_firefox():
    """Verify POL Downloader n5.py no longer launches Firefox and uses Chrome, Edge, Chromium."""
    n5_path = os.path.join(os.path.dirname(__file__), "..", "POL Downloader", "n5.py")
    assert os.path.exists(n5_path)
    with open(n5_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Assert firefox launch attempt is completely gone
    assert '("firefox",' not in content, "Firefox launch attempt should be removed"
    assert 'p.firefox.launch' not in content, "p.firefox.launch should be removed"
    assert 'No browser (Chrome / Edge / Firefox) could be launched' not in content
    
    # Assert Chrome, Edge, and Chromium are present in order
    assert '("chrome",' in content
    assert '("msedge",' in content
    assert '("chromium",' in content
    assert '--disable-blink-features=AutomationControlled' in content

def test_payroll_downloader_copy_logs_ui():
    """Verify web/js/payroll_downloader.js includes Copy Logs button and functions."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "web", "js", "payroll_downloader.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    assert 'pld-copy-logs-btn' in content, "Copy logs button id must exist"
    assert 'pldCopyLogs()' in content, "pldCopyLogs function call must exist"
    assert 'function pldCopyLogs()' in content, "pldCopyLogs function must be defined"
    assert 'function pldFallbackCopyText(' in content, "pldFallbackCopyText function must be defined"

def test_collapsible_checks_sidebar_ui():
    """Verify collapsible checks sidebar implementation in analyser.js and styles.css."""
    analyser_js = os.path.join(os.path.dirname(__file__), "..", "web", "js", "analyser.js")
    with open(analyser_js, "r", encoding="utf-8") as f:
        js_content = f.read()
    
    assert 'flagSidebarCollapsed' in js_content
    assert 'toggleFlagSidebar' in js_content
    assert 'runSingleCheck' in js_content
    assert 'flag-sidebar-toggle' in js_content
    assert 'flag-sidebar-treasury-pill' in js_content
    assert 'flag-sidebar-footer' in js_content
    assert 'flag-item-collapsed' in js_content
    assert 'flag-collapsed-num' in js_content
    # User directive: No extra spark (⚡) button cluttering check items
    assert 'flag-collapsed-run-btn' not in js_content
    assert 'flag-run-icon-btn' not in js_content

    styles_css = os.path.join(os.path.dirname(__file__), "..", "web", "css", "styles.css")
    with open(styles_css, "r", encoding="utf-8") as f:
        css_content = f.read()

    assert '.flag-sidebar.collapsed' in css_content
    assert '.flag-sidebar-header' in css_content
    assert '.flag-sidebar-toggle-btn' in css_content
    assert '.flag-item-collapsed' in css_content
    assert '.flag-sidebar.collapsed #flag-sidebar-treasury-pill' in css_content

def test_active_treasury_display():
    """Verify active treasury is displayed at bottom of sidebars and removed from topbar/toolbar."""
    index_html = os.path.join(os.path.dirname(__file__), "..", "web", "index.html")
    with open(index_html, "r", encoding="utf-8") as f:
        html_content = f.read()
    # Home sidebar status pill exists
    assert 'workspace-status-pill' in html_content
    # Redundant topbar workspace pill removed
    assert 'topbar-workspace-pill' not in html_content

    analyser_js = os.path.join(os.path.dirname(__file__), "..", "web", "js", "analyser.js")
    with open(analyser_js, "r", encoding="utf-8") as f:
        analyser_content = f.read()
    assert 'flag-sidebar-treasury-pill' in analyser_content
    assert 'flag-sidebar-footer' in analyser_content

    app_js = os.path.join(os.path.dirname(__file__), "..", "web", "js", "app.js")
    with open(app_js, "r", encoding="utf-8") as f:
        app_content = f.read()
    assert 'flag-sidebar-treasury-pill' in app_content
    assert 'topbar-workspace-pill' not in app_content

    flag_panel_js = os.path.join(os.path.dirname(__file__), "..", "web", "js", "flag_panel.js")
    with open(flag_panel_js, "r", encoding="utf-8") as f:
        panel_content = f.read()
    assert 'flag-panel-treasury-pill' not in panel_content

def test_excel_paybill_routing_uses_approved_bills_not_salary_loop():
    """Verify that _worker_voucher_excel queries approved bills and never touches monthly salary loop."""
    pld_path = os.path.join(os.path.dirname(__file__), "..", "services", "payroll_downloader_service.py")
    with open(pld_path, "r", encoding="utf-8") as f:
        content = f.read()

    # AgTreasuryMonthlyAccountReport must NEVER be used in voucher excel loop
    assert 'actionFlag=AgTreasuryMonthlyAccountReport' not in content[content.find("def _worker_voucher_excel"):]
    # Must use approved bills page
    assert 'rnd-toApprovedBillsTreasuryWise' in content
    assert 'lstBillRegTxnVO' in content
    assert 'retrievePayrollBillEmpDetails' in content

def test_session_keepalive_and_logout_lock_release():
    """Verify session keepalive reuse, auto-clear on 'User is already Logged-In', and safe logout in POL and voucher downloaders."""
    # 1. Standalone voucher automation
    sva_path = os.path.join(os.path.dirname(__file__), "..", "web", "voud", "standalone_voucher_automation.py")
    with open(sva_path, "r", encoding="utf-8") as f:
        sva_content = f.read()

    assert "Checking for existing active IFMIS portal session..." in sva_content
    assert "rnd-toApprovedBillsTreasuryWise" in sva_content
    assert "actionFlag=logout" in sva_content

    # 2. POL Downloader n5.py
    n5_path = os.path.join(os.path.dirname(__file__), "..", "POL Downloader", "n5.py")
    with open(n5_path, "r", encoding="utf-8") as f:
        n5_content = f.read()

    assert "def safe_logout_session" in n5_content
    assert "Checking for active IFMS session..." in n5_content
    assert "actionFlag=logout" in n5_content

def test_paybill_search_waiting_and_bill_control_parsing():
    """Verify paybill downloader searches use robust wait loops and correctly parse slash-delimited bill control numbers."""
    pld_path = os.path.join(os.path.dirname(__file__), "..", "services", "payroll_downloader_service.py")
    with open(pld_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Must NOT have tr[id^='row'] check which caused false "No record found"
    assert "active_page.locator(\"tr[id^='row']\").count()" not in content
    # Must wait for showBillDtlByCtrlNo
    assert "showBillDtlByCtrlNo" in content
    assert "Record found for Vou #" in content
    assert "window._last_dialog_msg" in content

    # Test the bill control regex with real IFMIS sample
    sample_col0 = '<td align="center"><a href="javascript:void(0)" onclick="showBillDtlByCtrlNo(\'5102506001/05-2023/00014\', \'510\');">5102506001/05-2023/00014</a></td>'
    m_ctrl = re.search(r"showBillDtlByCtrlNo\s*\(\s*['\"]([^'\"]+)", sample_col0)
    assert m_ctrl is not None
    assert m_ctrl.group(1).strip() == "5102506001/05-2023/00014"


def test_voucher_downloader_threading_and_freeze_support():
    """Verify app.py has freeze_support and voucher downloaders use threading instead of multiprocessing."""
    # 1. app.py freeze_support check
    app_path = os.path.join(os.path.dirname(__file__), "..", "app.py")
    with open(app_path, "r", encoding="utf-8") as f:
        app_content = f.read()
    assert "multiprocessing.freeze_support()" in app_content, "app.py must call freeze_support() for PyInstaller"
    
    # 2. web/voud/standalone_voucher_automation.py checks
    sva_web = os.path.join(os.path.dirname(__file__), "..", "web", "voud", "standalone_voucher_automation.py")
    with open(sva_web, "r", encoding="utf-8") as f:
        sva_web_content = f.read()
        
    assert "multiprocessing.Process(" not in sva_web_content, "Must not spawn multiprocessing.Process"
    assert "multiprocessing.Manager(" not in sva_web_content, "Must not use multiprocessing.Manager"
    assert "threading.Thread(" in sva_web_content
    assert "queue.Queue()" in sva_web_content
    
    # 3. Single canonical VouD source (no diverged POL Analyser/VouD duplicate)
    sva_pol = os.path.join(os.path.dirname(__file__), "..", "POL Analyser", "VouD", "standalone_voucher_automation.py")
    assert not os.path.exists(sva_pol), "Duplicate POL Analyser/VouD copy must not exist"


def test_flag_2_row_clusters_defined():
    """Verify flag_2 _build_flag2_summary_and_detail executes properly without NameError: name 'row_clusters' is not defined."""
    import sys
    pol_dir = os.path.join(os.path.dirname(__file__), "..", "POL Analyser")
    if pol_dir not in sys.path:
        sys.path.insert(0, pol_dir)
    import pandas as pd
    import flag_2

    test_df = pd.DataFrame({
        "Account_No": ["11223344", "11223344", "55667788", "55667788"],
        "Party_Code": ["PC001", "PC002", "PC003", "PC004"],
        "Party_Name": ["Anil Sharma", "Sunil Verma", "Ravi Patel", "Amit Kumar"],
        "Amount": [12000.0, 15000.0, 8000.0, 9500.0],
        "Voucher_No": ["VCH-1", "VCH-2", "VCH-3", "VCH-4"],
        "Date_of_Payment": ["10/05/2023", "12/05/2023", "15/05/2023", "18/05/2023"]
    })

    summary_df, detail_df, total_cases, detail_rows, unique_accounts, unique_codes, total_amount = flag_2._build_flag2_summary_and_detail(
        test_df, "Account_No", "Party_Code", "Amount", "Party_Name", "Date_of_Payment", "Voucher_No"
    )

    assert total_cases == 4
    assert detail_rows == 4
    assert unique_accounts == 2
    assert unique_codes == 4
    assert total_amount == 44500.0
    assert "Beneficiary_Cluster" in summary_df.columns
    assert "Deviation" in summary_df.columns
    assert "Beneficiary_Cluster" in detail_df.columns
    assert "Deviation" in detail_df.columns


def test_pol_downloader_heartbeat_session_ddo_and_lock_fixes(tmp_path, monkeypatch):
    """Verify POL Downloader n5.py + pol_service.py + downloader.js implement heartbeat, session reuse, lock release, and frozen ddo.txt resolution."""
    import types
    import n5
    from services.pol_service import POLService, PlaywrightBridgeRunner

    base_dir = os.path.join(os.path.dirname(__file__), "..")
    n5_path = os.path.join(base_dir, "POL Downloader", "n5.py")
    pol_svc_path = os.path.join(base_dir, "services", "pol_service.py")
    dl_js_path = os.path.join(base_dir, "web", "js", "downloader.js")

    with open(n5_path, "r", encoding="utf-8") as f:
        n5_src = f.read()
    with open(pol_svc_path, "r", encoding="utf-8") as f:
        svc_src = f.read()
    with open(dl_js_path, "r", encoding="utf-8") as f:
        js_src = f.read()

    # 1. Heartbeat + CDP reuse + 3-endpoint lock release + no unconditional browser.close() before download
    assert "get_or_launch_cdp_browser" in n5_src
    assert "_start_heartbeat" in n5_src
    assert "removeSessionIdFromMap" in n5_src
    assert "j_spring_security_logout" in n5_src
    assert "Portal session lock detected after submit" in n5_src
    assert "Closing login browser. Downloading will continue in the background..." not in n5_src

    # 2. RPC thread must not call active_browser.close()
    assert "self._downloader_runner.active_browser.close()" not in svc_src
    assert "PlaywrightBridgeRunner._resolve_ddo_file_path" in svc_src

    # 3. downloader.js date IDs fixed in retryFailed and ddo_full_list forwarded + UI controls present
    assert "dl-from-date" not in js_src
    assert "dl-to-date" not in js_src
    assert "ddo_full_list" in js_src
    for marker in ("dlOpenFolder", "dlLogoutSession", "dl-keep-alive", "dlCopyLogs", "dlClearLogs", "dl-session-badge"):
        assert marker in js_src, f"Missing UI control {marker} in downloader.js"
    for svc_marker in ("def open_pol_download_folder", "def get_pol_session_status", "def logout_pol_session"):
        assert svc_marker in svc_src, f"Missing service method {svc_marker} in pol_service.py"

    # 4. _resolve_ddo_file_path finds _internal/POL Downloader/ddo.txt in frozen mode
    fake_exe_dir = tmp_path / "AppRoot"
    internal_ddo = fake_exe_dir / "_internal" / "POL Downloader" / "ddo.txt"
    internal_ddo.parent.mkdir(parents=True)
    internal_ddo.write_text("===330-SAG-Sagar Treasury===\n3300101001-COLLECTOR SAGAR\n", encoding="utf-8")

    class _DummyAPI:
        _settings = {}
        _base_dir = str(tmp_path)
        is_web_mode = False
        def _push_call(self, *args, **kwargs):
            pass

    runner = PlaywrightBridgeRunner(_DummyAPI(), {"treasury": "330-SAG-Sagar Treasury", "operator": "u", "password": "p"})
    monkeypatch.setattr(n5.sys, "frozen", True, raising=False)
    monkeypatch.setattr(n5.sys, "executable", str(fake_exe_dir / "TI_Studio_Pro.exe"), raising=False)
    monkeypatch.setattr(n5.sys, "_MEIPASS", str(fake_exe_dir / "_internal"), raising=False)

    # Clear local n5.__file__ directory hit by pointing DOWNLOADER_DIR into fake _internal
    import services.common as sc
    monkeypatch.setattr(sc, "DOWNLOADER_DIR", str(internal_ddo.parent))
    resolved = runner._resolve_ddo_file_path()
    assert os.path.normcase(resolved) == os.path.normcase(str(internal_ddo))
    loaded = runner.load_ddos_from_local("330-SAG-Sagar Treasury")
    assert loaded == ["3300101001-COLLECTOR SAGAR"]

    # 5. Empty DDO selection aborts cleanly before launching Playwright
    svc = POLService(_DummyAPI())
    monkeypatch.setattr(svc, "get_ddo_list", lambda _tr: [])
    res_empty = svc.start_pol_download({
        "treasury": "330-SAG-Sagar Treasury",
        "operator": "u",
        "password": "p",
        "ddo_list": [],
    })
    assert "error" in res_empty


def test_pol_session_recovery_worker_and_login_fixes(tmp_path, monkeypatch):
    """Verify Auto Re-login targets login.jsp / _locate_login_page, http_only heartbeat safety, and clean worker recovery."""
    import json
    import queue
    import threading
    import time
    import requests
    import n5
    from services.pol_service import PlaywrightBridgeRunner
    from services.voucher_session_manager import VoucherSessionManager

    base_dir = os.path.join(os.path.dirname(__file__), "..")
    n5_path = os.path.join(base_dir, "POL Downloader", "n5.py")
    vsm_path = os.path.join(base_dir, "services", "voucher_session_manager.py")

    with open(n5_path, "r", encoding="utf-8") as f:
        n5_src = f.read()
    with open(vsm_path, "r", encoding="utf-8") as f:
        vsm_src = f.read()

    # 1. Auto Re-login uses login.jsp directly + _locate_login_page + _send_playwright_heartbeat
    assert "https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp" in n5_src
    assert "def _locate_login_page" in n5_src
    assert "def _send_playwright_heartbeat" in n5_src
    assert "sm._start_heartbeat(http_only=True)" in n5_src
    assert "openloginwindow" in n5_src
    assert "always make proper logout" in n5_src
    assert "def _start_heartbeat(self, http_only: bool = False)" in vsm_src

    # 2. PlaywrightBridgeRunner initializes locks/flags & binds helper methods
    class _DummyAPI:
        _settings = {}
        _base_dir = str(tmp_path)
        is_web_mode = False
        def _push_call(self, *args, **kwargs):
            pass

    runner = PlaywrightBridgeRunner(_DummyAPI(), {"treasury": "330-SAG-Sagar Treasury", "operator": "u", "password": "p"})
    assert hasattr(runner, "relogin_lock")
    assert runner.needs_relogin is False
    assert runner.relogin_succeeded is False
    assert runner.session_generation == 0
    assert callable(getattr(runner, "_locate_login_page", None))
    assert callable(getattr(runner, "_send_playwright_heartbeat", None))

    # 3. Behavioral test: download_worker_loop triggers auto re-login cleanly without duplicate queue/failure
    state_file = tmp_path / "session_state.json"
    state_file.write_text(json.dumps({"cookies": [{"name": "JSESSIONID", "value": "OLD_COOKIE"}]}), encoding="utf-8")

    dl_dir = tmp_path / "pol_out"
    dl_dir.mkdir()
    success_file = dl_dir / "Success_Summary.txt"
    failed_file = dl_dir / "Failed_Summary.txt"
    success_file.write_text("", encoding="utf-8")
    failed_file.write_text("", encoding="utf-8")

    runner.global_ddo_cache["11416"] = {"3300101001": "3300101001-3300101001"}
    runner.global_total_steps = 1

    post_cookies_seen = []

    class _FakeResp:
        def __init__(self, url, text, status_code=200):
            self.url = url
            self.text = text
            self.status_code = status_code

    def _fake_post(self_sess, url, data=None, headers=None, timeout=None):
        jsess = self_sess.cookies.get("JSESSIONID")
        post_cookies_seen.append(jsess)
        if jsess == "OLD_COOKIE":
            return _FakeResp("https://ifmisprod.mptreasury.gov.in/IFMS/logout.jsp", "<p>Always make proper logout.</p>")
        return _FakeResp(url, "<table><tr><th>Voucher Number</th><th>Amount Paid</th></tr><tr><td>V-101</td><td>5000</td></tr></table>")

    monkeypatch.setattr(requests.Session, "post", _fake_post)

    # Background coordinator simulates Playwright Auto Re-login refreshing session_state.json
    def _coordinator():
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if runner.needs_relogin:
                with runner.relogin_lock:
                    state_file.write_text(json.dumps({"cookies": [{"name": "JSESSIONID", "value": "NEW_COOKIE"}]}), encoding="utf-8")
                    runner.relogin_succeeded = True
                    runner.session_generation += 1
                    runner.needs_relogin = False
                return
            time.sleep(0.05)

    tq = queue.Queue()
    tq.put({
        "ddo_name": "3300101001-COLLECTOR SAGAR",
        "seg_from": "01/04/2025",
        "seg_to": "30/04/2025",
        "month_year": "04_2025",
        "download_dir": str(dl_dir),
        "success_path": str(success_file),
        "failed_path": str(failed_file),
        "clean_treasury": "Sagar",
        "short_code": "SAG",
        "target_val": "11416~330~Sagar Treasury",
    })

    coord = threading.Thread(target=_coordinator, daemon=True)
    coord.start()
    runner.download_worker_loop(tq, str(state_file), 1, "11416~330~Sagar Treasury")
    coord.join(timeout=2.0)

    assert post_cookies_seen == ["OLD_COOKIE", "NEW_COOKIE"]
    assert runner.global_failed_count == 0
    assert runner.global_downloaded_count == 1
    assert runner.global_step_counter == 1
    assert runner.failed_ddos_list == []
    assert failed_file.read_text(encoding="utf-8").strip() == ""


def test_pol_and_voud_audit_fixes(tmp_path):
    """Verify POL Stop/Retry/Cap/DDO-cache fixes and VouD Heartbeat/Login/Sanction/UI fixes."""
    from services.pol_service import POLService, PlaywrightBridgeRunner

    base_dir = os.path.join(os.path.dirname(__file__), "..")
    n5_src = open(os.path.join(base_dir, "POL Downloader", "n5.py"), encoding="utf-8").read()
    dl_js = open(os.path.join(base_dir, "web", "js", "downloader.js"), encoding="utf-8").read()
    voud_py = open(os.path.join(base_dir, "web", "voud", "standalone_voucher_automation.py"), encoding="utf-8").read()
    voud_js = open(os.path.join(base_dir, "web", "voud", "app.js"), encoding="utf-8").read()
    voud_html = open(os.path.join(base_dir, "web", "voud", "index.html"), encoding="utf-8").read()
    epay_src = open(os.path.join(base_dir, "services", "epay_service.py"), encoding="utf-8").read()

    # 1. POL Stop keeps persistent session when keep_alive=True during DOWNLOAD
    class _DummyAPI:
        _settings = {}
        _base_dir = str(tmp_path)
        is_web_mode = False
        def _push_call(self, *args, **kwargs):
            pass

    svc = POLService(_DummyAPI())
    runner = PlaywrightBridgeRunner(_DummyAPI(), {"treasury": "330-SAG-Sagar Treasury", "operator": "u", "password": "p"})
    runner.keep_alive = True
    runner.current_action = "DOWNLOAD"
    svc._downloader_runner = runner

    assert svc.stop_pol_download() is True
    assert runner.download_stop_event.is_set()
    assert not runner.abort_event.is_set()

    # When keep_alive is False, abort_event IS set so state machine exits cleanly
    runner2 = PlaywrightBridgeRunner(_DummyAPI(), {"treasury": "330-SAG-Sagar Treasury", "operator": "u", "password": "p"})
    runner2.keep_alive = False
    runner2.current_action = "DOWNLOAD"
    svc._downloader_runner = runner2
    assert svc.stop_pol_download() is True
    assert runner2.download_stop_event.is_set()
    assert runner2.abort_event.is_set()

    # 2. _resolve_selected_ddos resolves full code-name strings for rerun_skipped & start_pol_download
    runner.live_ddos_list = ["3300101001-COLLECTOR SAGAR", "3300101002-COMMISSIONER SAGAR"]
    resolved = svc._resolve_selected_ddos(runner, {"treasury": "330-SAG-Sagar Treasury", "ddo_list": ["3300101002"]})
    assert resolved == ["3300101002-COMMISSIONER SAGAR"]

    # 3. downloader.js retryFailed & retrySkipped forward keep_alive and ddo_full_list
    assert dl_js.count("keep_alive:") >= 4
    assert "ddo_full_list" in dl_js.split("async function retrySkipped")[1]

    # 4. n5.py caps auto_retry_count and checks DDO cache expiry
    assert "auto_retry_count" in n5_src
    assert "_is_ifmis_response_expired(resp_ddo)" in n5_src
    assert "_wait_and_refresh_session" in n5_src

    # 5. VouD login_portal handles post-submit lock/CAPTCHA rejection, Method 2 propagates SessionExpiredError,
    #    both sequential and parallel paths sync HTTP session + call on_batch_finished, and UI has Copy Logs + keep-alive restore
    assert "def _clear_ifmis_lock(" in voud_py
    assert "Portal session lock detected after submit" in voud_py
    assert voud_py.count("session_manager.get_http_session()") >= 4
    assert voud_py.count("session_manager.on_batch_finished(keep_alive=keep_alive") >= 2
    assert "except SessionExpiredError:\n                raise\n            except Exception:\n                pass" in voud_py
    assert "copyLogs" in voud_html and "btn-copy-logs" in voud_html
    assert "function copyLogs()" in voud_js
    assert "setChecked('keep-alive'" in voud_js
    assert "setDisabled('keep-alive', isRunning)" in voud_js
    assert "'Session: Logged Out'" in voud_js
    assert "stopped = self.stop_scraping()" in epay_src


def test_5min_portal_lock_cooldown_and_clean_exit_logout(monkeypatch):
    """Verify 5-minute IFMIS portal lock cooldown retry and clean exit IFMIS logout hooks."""
    import types
    import threading
    import services.voucher_session_manager as vsm

    base_dir = os.path.join(os.path.dirname(__file__), "..")
    n5_src = open(os.path.join(base_dir, "POL Downloader", "n5.py"), encoding="utf-8").read()
    voud_src = open(os.path.join(base_dir, "web", "voud", "standalone_voucher_automation.py"), encoding="utf-8").read()
    app_src = open(os.path.join(base_dir, "app.py"), encoding="utf-8").read()

    assert "def _wait_out_portal_lock" in n5_src
    assert "max_lock_wait_s = 340.0" in n5_src
    assert "max_relog_lock_s = 340.0" in n5_src
    assert "def _wait_out_portal_lock(" in voud_src
    assert "max_lock_wait_s = 340.0" in voud_src
    assert "cleanup_active_sessions_on_exit" in app_src

    server_py = os.path.join(base_dir, "server.py")
    if os.path.exists(server_py):
        srv_src = open(server_py, encoding="utf-8").read()
        assert "get_pol_session_status" in srv_src
        assert "logout_pol_session" in srv_src
        assert "cleanup_active_sessions_on_exit" in srv_src

    # Verify VouD _wait_out_portal_lock aborts immediately on stop_event
    from services.common import load_voud_scraper
    voud_mod = load_voud_scraper()
    stop_ev = threading.Event()
    stop_ev.set()
    logs = []
    assert voud_mod._wait_out_portal_lock(stop_event=stop_ev, wait_seconds=20.0, elapsed_s=20.0, max_wait_s=340.0, log_cb=lambda m, t="info": logs.append(m)) is False
    assert any("5 min" in m for m in logs)

    # Verify cleanup_active_sessions_on_exit invokes safe_logout when session is active
    called = {"pol": False, "epay": False, "logout": False}
    dummy_pol = types.SimpleNamespace(
        _downloader_runner=types.SimpleNamespace(keep_alive=True),
        stop_pol_download=lambda: called.__setitem__("pol", True),
    )
    dummy_epay = types.SimpleNamespace(
        stop_scraping=lambda: called.__setitem__("epay", True),
    )
    monkeypatch.setattr(vsm.session_manager, "get_status", lambda: {"status": "active", "browser_alive": True, "has_state_file": False})
    monkeypatch.setattr(vsm.session_manager, "safe_logout", lambda silent=True: called.__setitem__("logout", True) or True)

    vsm.cleanup_active_sessions_on_exit(dummy_pol, dummy_epay)
    assert called == {"pol": True, "epay": True, "logout": True}
    assert dummy_pol._downloader_runner.keep_alive is False






