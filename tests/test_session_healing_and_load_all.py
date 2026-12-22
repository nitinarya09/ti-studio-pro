# -*- coding: utf-8 -*-
"""
Regression tests for:
1. Voucher Downloader automatic session-expiry detection (including ifms.htm frames & popups)
   and coordinated auto-relogin + resume inside multiprocess_worker.
2. Flag Detail View "Load All" + Select All beyond the 5,000 / 5,001 row crash in
   appendDataTableRows (_normalizeGroupKeyParts scoping & filtered subset streaming).
"""
import os
import sys
import queue
import shutil
import threading
import subprocess
import tempfile
import types
import pytest

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VOUD_DIR = os.path.join(BASE_DIR, "web", "voud")
for p in (BASE_DIR, VOUD_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import standalone_voucher_automation as sva


class _FakeLocator:
    def __init__(self, count_val=0):
        self._count = count_val

    def count(self):
        return self._count


class _FakeFrame:
    def __init__(self, selectors=None, body_text=""):
        self._selectors = selectors or {}
        self._body_text = body_text

    def locator(self, sel):
        return _FakeLocator(self._selectors.get(sel, 0))

    def inner_text(self, sel):
        return self._body_text if sel == "body" else ""


class _FakePage:
    def __init__(self, url, selectors=None, body_text="", frames=None, closed=False):
        self.url = url
        self._selectors = selectors or {}
        self._body_text = body_text
        self.frames = frames or []
        self._closed = closed

    def is_closed(self):
        return self._closed

    def locator(self, sel):
        return _FakeLocator(self._selectors.get(sel, 0))

    def inner_text(self, sel):
        return self._body_text if sel == "body" else ""


class _FakeContext:
    def __init__(self, pages):
        self.pages = pages


def test_is_session_expired_handles_ifms_htm_iframes_and_context_popups():
    # 1. URL says ifms.htm, yet DOM body indicates "Invalid Session"
    pg_invalid_sess = _FakePage(
        url="https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise",
        body_text="Error: Invalid Session. Always make proper logout."
    )
    assert sva.is_session_expired(pg_invalid_sess) is True

    # 2. URL says ifms.htm, main DOM is empty, login form sits inside child iframe
    iframe_login = _FakeFrame(selectors={"input[name='j_username']": 1}, body_text="")
    pg_iframe = _FakePage(
        url="https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise",
        frames=[iframe_login],
    )
    assert sva.is_session_expired(pg_iframe) is True

    # 3. Healthy main search page + expired bill popup page -> context check catches it
    pg_ok = _FakePage(
        url="https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise",
        body_text="Approved Bills List",
    )
    pg_popup_expired = _FakePage(
        url="https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp",
        selectors={"input[name='j_username']": 1},
    )
    ctx = _FakeContext([pg_ok, pg_popup_expired])
    assert sva.is_session_expired(pg_ok) is False
    assert sva.is_context_session_expired(ctx, pg_ok) is True


def test_multiprocess_worker_auto_heals_logged_out_session_and_resumes(monkeypatch):
    """
    Simulate mid-batch IFMIS logout on Voucher #1 (raising SessionExpiredError once).
    Worker must grab reauth_lock, invoke login_portal once, bump auth_epoch,
    reconnect with updated storage_state, retry Voucher #1, and finish Voucher #2.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        state_file = os.path.join(tmpdir, "browser_state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            f.write('{"cookies": [{"name": "JSESSIONID", "value": "OLD", "domain": "ifmisprod.mptreasury.gov.in", "path": "/"}]}')

        login_calls = []
        processed_vouchers = []
        fail_first_voucher_once = {"done": False}

        class _MockPage:
            def __init__(self, url="https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358"):
                self.url = url
                self.frames = []
                self.context = None

            def add_init_script(self, *_args, **_kwargs):
                pass

            def goto(self, url, **_kwargs):
                self.url = url

            def is_closed(self):
                return False

            def locator(self, sel):
                return _FakeLocator(1 if sel == "#cmbTreasuryCodeName" else 0)

            def inner_text(self, _sel):
                return "Approved Bills"

        class _MockContext:
            def __init__(self):
                self.pages = []

            def new_page(self):
                p = _MockPage()
                p.context = self
                self.pages.append(p)
                return p

            def storage_state(self, path=None):
                if path:
                    with open(path, "w", encoding="utf-8") as fp:
                        fp.write('{"cookies": [{"name": "JSESSIONID", "value": "NEW", "domain": "ifmisprod.mptreasury.gov.in", "path": "/"}]}')

            def close(self):
                pass

        class _MockBrowser:
            def new_context(self, **_kwargs):
                return _MockContext()

            def close(self):
                pass

        class _MockChromium:
            def connect_over_cdp(self, _url):
                return _MockBrowser()

        class _MockPlaywrightCM:
            def __enter__(self):
                obj = types.SimpleNamespace()
                obj.chromium = _MockChromium()
                return obj

            def __exit__(self, *_args):
                return False

        fake_pw_mod = types.ModuleType("playwright.sync_api")
        fake_pw_mod.sync_playwright = lambda: _MockPlaywrightCM()
        monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_pw_mod)

        def fake_process_voucher(context, page, row_data, output_root, **_kwargs):
            vou = row_data.get("voucher")
            if vou == "0001" and not fail_first_voucher_once["done"]:
                fail_first_voucher_once["done"] = True
                raise sva.SessionExpiredError("Session timed out mid-batch")
            processed_vouchers.append(vou)
            return True

        def fake_login_portal(page, username, password, log_cb=None, stop_event=None):
            login_calls.append((username, password))
            return page

        monkeypatch.setattr(sva, "process_voucher", fake_process_voucher)
        monkeypatch.setattr(sva, "login_portal", fake_login_portal)

        task_q = queue.Queue()
        task_q.put({"voucher": "0001"})
        task_q.put({"voucher": "0002"})
        result_q = queue.Queue()
        cdp_info = {"cdp_url": "http://127.0.0.1:9222", "headful": False, "auth_epoch": 0}
        reauth_lock = threading.Lock()
        stop_evt = threading.Event()

        sva.multiprocess_worker(
            worker_id=1,
            cdp_info_dict=cdp_info,
            state_file_path=state_file,
            task_queue=task_q,
            result_queue=result_q,
            output_dir=tmpdir,
            download_paybills=False,
            search_lock=None,
            pdf_lock=None,
            username="test_user",
            password="test_password",
            reauth_lock=reauth_lock,
            stop_event=stop_evt,
        )

        stats = []
        logs = []
        while not result_q.empty():
            item = result_q.get_nowait()
            if item[0] == "stats":
                stats.append(item[1])
            elif item[0] == "log":
                logs.append(item[1])

        assert len(login_calls) == 1, f"Expected 1 auto-relogin call, got {login_calls}"
        assert cdp_info["auth_epoch"] == 1
        assert processed_vouchers == ["0001", "0002"], f"All vouchers must finish after resume, got: {processed_vouchers}"
        assert stats == ["success", "success"], f"Expected both vouchers to succeed, got stats={stats}, logs={logs}"


def test_flag_detail_load_all_and_select_all_exceeds_5001_cap():
    """
    Verify components.js + flag_panel.js handle Flag 4 detail Load All (9,500 rows)
    for both Load-All-then-Select-All and Select-All-then-Load-All without stopping at 5,001.
    """
    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("Node.js runtime not installed")

    js_script = r"""
const fs = require('fs');
const vm = require('vm');
const noop = () => {};
const elStub = () => ({ style:{}, dataset:{}, classList:{add:noop,remove:noop,contains:()=>false}, addEventListener:noop, querySelectorAll:()=>[], querySelector:()=>null, innerHTML:'', textContent:'', value:'', checked:false, scrollTop:0, clientHeight:500, scrollHeight:1000, setAttribute:noop, remove:noop, appendChild:noop });
const els = {};
const getEl = (id) => (els[id] = els[id] || elStub());
const sandbox = {
  window: {}, addEventListener: noop, innerHeight: 900, innerWidth: 1400,
  fetch: async () => ({ json: async () => ({}) }),
  document: { getElementById: getEl, querySelectorAll: ()=>[], addEventListener:noop, createElement: elStub, body: {appendChild:noop} },
  navigator:{}, console, setTimeout, clearTimeout, setInterval: noop, clearInterval: noop, requestAnimationFrame: cb => cb(),
  Intl, Math, Number, String, Array, Object, Set, Map, RegExp, JSON,
  formatIndianCurrency: n => String(n), formatIndianNumber: n => String(n),
  showToast: noop, showTaskDock: noop, updateTaskDock: noop, hideTaskDock: noop,
  showConfirmDialog: async () => true,
  pywebview: { api: {
    get_flag_detail_rows: async (fn, off, lim) => {
      const all = Array.from({length: 9500}, (_, i) => ({
        Account_Number: 'ACC_' + (i >> 1),
        Amount_Paid: 1000 + (i >> 1),
        Voucher_Number: 'V' + i,
        Date_Of_Payment: '01/01/2026',
        IFSC_Code: 'SBIN0001'
      }));
      return { rows: all.slice(off, off + lim), columns: ['Account_Number','Amount_Paid','Voucher_Number','Date_Of_Payment','IFSC_Code'], total_rows: 9500, offset: off, limit: lim };
    },
    get_flag_more_rows: async (fn, view, off, lim) => sandbox.pywebview.api.get_flag_detail_rows(fn, off, lim)
  }}
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync('web/js/components.js', 'utf8'), sandbox);
vm.runInContext(fs.readFileSync('web/js/flag_panel.js', 'utf8'), sandbox);

(async () => {
  sandbox.currentFlag = 4;

  // Case 1: Detail View -> Load All -> Select All
  sandbox.renderFlagPanel({ flag_num: 4, flagged: [{Account_Number:'ACC_0', Amount_Paid:1000}], total_flagged_rows: 4750, has_detail: true, total_detail_rows: 9500 });
  await sandbox.toggleFlagView();
  await sandbox.loadAllFlagRows();
  sandbox.toggleAllCheckboxes(true, 'flag-table-container');
  const c1 = sandbox.getCheckedRows().length;

  // Case 2: Detail View -> Select All -> Load All
  sandbox.renderFlagPanel({ flag_num: 4, flagged: [{Account_Number:'ACC_0', Amount_Paid:1000}], total_flagged_rows: 4750, has_detail: true, total_detail_rows: 9500 });
  await sandbox.toggleFlagView();
  sandbox.toggleAllCheckboxes(true, 'flag-table-container');
  await sandbox.loadAllFlagRows();
  const c2 = sandbox.getCheckedRows().length;

  if (c1 !== 9500 || c2 !== 9500) {
    console.error('Mismatch counts:', c1, c2);
    process.exit(1);
  }
  console.log('OK:' + c1 + ':' + c2);
})();
"""
    proc = subprocess.run(
        [node_exe, "-e", js_script],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "OK:9500:9500" in proc.stdout
