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



