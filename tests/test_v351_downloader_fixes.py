# -*- coding: utf-8 -*-
"""
Regression tests for TI Studio Pro v3.5.1 IFMIS & E-Payment Downloader fixes:
1. Reject wrong-month / mismatched (Year, Month, Account, Amount, Party) epay_*.xls files.
2. Reject IFMIS loading spinner PDFs saved as Sanction_Order_*.pdf.
3. Reject IFMIS HelpDesk error alert PDFs saved as Show_MPTC.pdf & gate SUCCESS.marker.
4. Use Landscape + fit-to-width scale for wide M.P.T.C. 24 (Pay Bill) Show_MPTC.pdf.
5. Scrape Bill Control No. and cmbChallanNum from IFMIS Bill DOM into metadata.json & Exported_Vouchers_Manifest.xlsx.
6. Capture Tab 1 (Tally_Tab1_BillDetails.pdf) & Tab 2 (Tally_Tab2_SubVouchers.pdf) in Landscape A4.
"""

import json
import os
import shutil
import sys
from unittest.mock import MagicMock

import pandas as pd
import pytest

PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POL_DIR = os.path.join(PROJ_ROOT, "POL Analyser")
VOUD_DIR = os.path.join(PROJ_ROOT, "web", "voud")
for _p in (PROJ_ROOT, POL_DIR, VOUD_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import epayment_downloader as epd
import standalone_voucher_automation as sva

ISSUES_DIR = os.path.abspath(os.path.join(PROJ_ROOT, "..", "TI_Studio_Downloader_Issues"))


def _build_html_epay_bytes(year_str, month_str, acc, amount, party, vch_date="15/05/2026"):
    html = f"""
    <html><body><table>
      <tr><td>E-Payment Status</td></tr>
      <tr><td>Year(YYYY):: {year_str} , Month(MM):: {month_str} , Account No:: {acc} , IFSC CODE: TEST0001</td></tr>
      <tr><td></td></tr>
      <tr><th>DDO</th><th>Voucher Date</th><th>Cheque No</th><th>Amount</th><th>Party Name</th><th>UTR No</th><th>Status</th></tr>
      <tr><td>3401902001</td><td>{vch_date}</td><td>CHQ1</td><td>{amount}</td><td>{party}</td><td>/XUTR/123</td><td>Success</td></tr>
    </table></body></html>
    """
    return html.encode("utf-8")


def test_epay_content_validation_rejects_wrong_month_and_mismatch():
    # Synthetic verification (always runs regardless of external sample folder)
    wrong_mo = _build_html_epay_bytes("2026", "09", "827520316", "126529513", "MS TATA CONSULTANCY SERVICES LTD")
    ok, reason = epd.verify_epay_xls_content(
        wrong_mo, expected_year="2026", expected_month="03",
        expected_acc="827520316", expected_amount="126529513",
        expected_party="TATA CONSULTANCY SERVICES",
    )
    assert not ok
    assert "Month" in reason

    # Wrong amount / wrong party
    ok_amt, reason_amt = epd.verify_epay_xls_content(
        wrong_mo, expected_year="2026", expected_month="09",
        expected_acc="827520316", expected_amount="999999",
        expected_party="TATA CONSULTANCY SERVICES",
    )
    assert not ok_amt
    assert "amount" in reason_amt.lower()

    ok_pty, reason_pty = epd.verify_epay_xls_content(
        wrong_mo, expected_year="2026", expected_month="09",
        expected_acc="827520316", expected_amount="126529513",
        expected_party="COMPLETELY DIFFERENT VENDOR",
    )
    assert not ok_pty
    assert "party" in reason_pty.lower()

    # Exact match passes
    ok_good, reason_good = epd.verify_epay_xls_content(
        wrong_mo, expected_year="2026", expected_month="09",
        expected_acc="827520316", expected_amount="126529513",
        expected_party="TATA CONSULTANCY",
    )
    assert ok_good, reason_good

    # Select filter option matching (e.g., "3" vs "03")
    html_sel = '<select name="Month"><option value="3">Mar</option><option value="11">Nov</option></select>'
    assert epd._resolve_select_filter_value(html_sel, "Month", "03") == "3"
    assert epd._resolve_select_filter_value(html_sel, "Month", "11") == "11"


def test_epay_validation_against_real_wrong_month_samples():
    if not os.path.isdir(ISSUES_DIR):
        pytest.skip("TI_Studio_Downloader_Issues folder not present")

    # 1) Paid in 05/2026, downloaded 06/2026
    s1 = os.path.join(ISSUES_DIR, "01_wrong_month_epay_1882_paid_21-05_got_06.xls")
    with open(s1, "rb") as f:
        raw1 = f.read()
    ok1, r1 = epd.verify_epay_xls_content(raw1, "2026", "05", "925030055359909", "7854214", "XTRANET TECHNOLOGIES LIMITED")
    assert not ok1 and "Month" in r1
    # Matches when expected month is the actual month inside the file + valid amount & party
    ok1_true, r1_true = epd.verify_epay_xls_content(raw1, "2026", "06", "925030055359909", "7854214", "XTRANET TECHNOLOGIES LIMITED")
    assert ok1_true, r1_true

    # 2) Paid in 03/2026, downloaded 09/2026
    s2 = os.path.join(ISSUES_DIR, "01_wrong_month_epay_3054_paid_29-03_got_09.xls")
    with open(s2, "rb") as f:
        raw2 = f.read()
    ok2, r2 = epd.verify_epay_xls_content(raw2, "2026", "03", "827520316", "126529513", "TATA CONSULTANCY")
    assert not ok2 and "Month" in r2

    # 3) Paid in 11/2026, downloaded 09/2026
    s3 = os.path.join(ISSUES_DIR, "01_wrong_month_epay_458_paid_04-11_got_09.xls")
    with open(s3, "rb") as f:
        raw3 = f.read()
    ok3, r3 = epd.verify_epay_xls_content(raw3, "2026", "11", "18810100003051", "614802", "NANAK RAJANI")
    assert not ok3 and "Month" in r3


def test_pdf_spinner_and_helpdesk_error_rejection_and_success_gate(tmp_path):
    # Text classifier unit assertions
    assert sva.is_spinner_or_error_pdf_text("Please wait\nYour Request is in progress...\nPlease Do NOT Click")[0]
    assert sva.is_spinner_or_error_pdf_text("Alert\nYour request cannot be currently processed. Please contact HelpDesk.")[0]
    assert not sva.is_spinner_or_error_pdf_text("FORM M.P.T.C. 34 FULLY VOUCHERED CONTINGENT BILL")[0]

    if os.path.isdir(ISSUES_DIR):
        spinner1 = os.path.join(ISSUES_DIR, "02_spinner_Sanction_Order_200014809760.pdf")
        spinner2 = os.path.join(ISSUES_DIR, "02_spinner_Sanction_Order_200015873366.pdf")
        good_sanc = os.path.join(ISSUES_DIR, "02_GOOD_Sanction_Order_603376.pdf")
        err_mptc1 = os.path.join(ISSUES_DIR, "03_error_Show_MPTC_workid2_304764.pdf")
        err_mptc2 = os.path.join(ISSUES_DIR, "03_error_Show_MPTC_workid_354490.pdf")
        good_mptc = os.path.join(ISSUES_DIR, "03_GOOD_Show_MPTC_373.pdf")

        assert not sva.validate_downloaded_file(spinner1)
        assert not sva.validate_downloaded_file(spinner2)
        assert sva.validate_downloaded_file(good_sanc)
        assert not sva.validate_downloaded_file(err_mptc1)
        assert not sva.validate_downloaded_file(err_mptc2)
        assert sva.validate_downloaded_file(good_mptc)

        # Verify SUCCESS.marker gate cleans broken error/spinner files & removes SUCCESS.marker
        v_dir = tmp_path / "101_0001"
        v_dir.mkdir()
        shutil.copy2(err_mptc1, v_dir / "Show_MPTC.pdf")
        (v_dir / "SUCCESS.marker").write_text("DONE", encoding="utf-8")

        done_ok, reason = sva.verify_voucher_folder_complete(str(v_dir))
        assert not done_ok
        assert not (v_dir / "Show_MPTC.pdf").exists()
        assert not (v_dir / "SUCCESS.marker").exists()

        # Verify valid Show_MPTC + spinner Sanction_Order also clears SUCCESS.marker
        shutil.copy2(good_mptc, v_dir / "Show_MPTC.pdf")
        shutil.copy2(spinner1, v_dir / "Sanction_Order_200014809760.pdf")
        (v_dir / "SUCCESS.marker").write_text("DONE", encoding="utf-8")
        done_ok2, _ = sva.verify_voucher_folder_complete(str(v_dir))
        assert not done_ok2
        assert not (v_dir / "Sanction_Order_200014809760.pdf").exists()
        assert not (v_dir / "SUCCESS.marker").exists()

        # Good Show_MPTC + good Sanction_Order passes completeness gate
        shutil.copy2(good_sanc, v_dir / "Sanction_Order_603376.pdf")
        (v_dir / "SUCCESS.marker").write_text("DONE", encoding="utf-8")
        done_ok3, reason3 = sva.verify_voucher_folder_complete(str(v_dir))
        assert done_ok3 and reason3 == "ok"


def test_mptc24_uses_landscape_and_fit_scale():
    opts_24 = sva.compute_mptc_pdf_options("M.P.T.C. 24\n[See Subsidiary Rule 256(1)]\nESTABLISHMENT PAY BILL", scroll_width=1180)
    assert opts_24["landscape"] is True
    assert opts_24["preferCSSPageSize"] is False
    assert 0.55 <= opts_24["scale"] < 1.0

    opts_34 = sva.compute_mptc_pdf_options("FORM M.P.T.C. 34\nFULLY VOUCHERED CONTINGENT BILL", scroll_width=700)
    assert opts_34["landscape"] is False
    assert opts_34["preferCSSPageSize"] is True


def test_ifmis_dom_challan_scraping_and_manifest_export(tmp_path):
    if not os.path.isdir(ISSUES_DIR):
        html_35 = """
        <html><body>
          <div>Bill Control No. <b>3401902001/07-2026/00039</b></div>
          <input type="text" name="cmbChallanNum" id="cmbChallanNum0" value="340/9999999/8443/06/26/000096" />
        </body></html>
        """
        html_58 = """
        <html><body>
          <div>Bill Control No. <b>3401902001/07-2026/00066</b></div>
          <input type="text" name="cmbChallanNum" id="cmbChallanNum0" value="340/9999999/8443/06/26/000132" />
        </body></html>
        """
    else:
        html_35 = open(os.path.join(ISSUES_DIR, "05_ifmis_dom_35.html"), encoding="utf-8", errors="ignore").read()
        html_58 = open(os.path.join(ISSUES_DIR, "05_ifmis_dom_58.html"), encoding="utf-8", errors="ignore").read()

    m35 = sva.extract_ifmis_dom_metadata(html_35)
    m58 = sva.extract_ifmis_dom_metadata(html_58)

    assert m35["bill_control_no"] == "3401902001/07-2026/00039"
    assert "340/9999999/8443/06/26/000096" in m35["cmb_challan_nums"]

    assert m58["bill_control_no"] == "3401902001/07-2026/00066"
    assert "340/9999999/8443/06/26/000132" in m58["cmb_challan_nums"]

    f35 = tmp_path / "35_340_8443_072026-27_0035"
    f58 = tmp_path / "58_340_8443_072026-27_0058"
    f35.mkdir()
    f58.mkdir()

    sva.save_voucher_metadata_and_manifest(
        str(tmp_path), str(f35),
        {"s_no": "35", "voucher": "0035", "voucher_raw": "340/8443/072026-27/0035", "mh": "8443", "treasury": "340", "amount": 2096467, "month": 7, "year": 2026},
        m35,
    )
    sva.save_voucher_metadata_and_manifest(
        str(tmp_path), str(f58),
        {"s_no": "58", "voucher": "0058", "voucher_raw": "340/8443/072026-27/0058", "mh": "8443", "treasury": "340", "amount": 2096467, "month": 7, "year": 2026},
        m58,
    )

    # Verify per-voucher metadata.json + Exported_Vouchers_Manifest.xlsx
    j35 = json.loads((f35 / "metadata.json").read_text(encoding="utf-8"))
    j58 = json.loads((f58 / "metadata.json").read_text(encoding="utf-8"))
    assert j35["cmbChallanNum"] == "340/9999999/8443/06/26/000096"
    assert j58["cmbChallanNum"] == "340/9999999/8443/06/26/000132"
    assert j35["Bill_Control_No"] != j58["Bill_Control_No"]

    manifest_xlsx = tmp_path / "Exported_Vouchers_Manifest.xlsx"
    assert manifest_xlsx.exists()
    df_m = pd.read_excel(manifest_xlsx, dtype=str)
    assert len(df_m) == 2
    assert set(df_m["cmbChallanNum"]) == {
        "340/9999999/8443/06/26/000096",
        "340/9999999/8443/06/26/000132",
    }


def test_capture_bill_tab_pdf_real_browser_if_available(tmp_path):
    """Exercise Tab 1 / Tab 2 fit-to-page Landscape capture (no horizontal or vertical clipping) + DOM scraping."""
    from playwright.sync_api import sync_playwright
    import fitz

    # Validate compute_tab_pdf_options helper directly
    tab_opts = sva.compute_tab_pdf_options(scroll_width=1650, scroll_height=900)
    assert tab_opts["landscape"] is True
    assert tab_opts["scale"] < 0.65
    tab2_fit = sva.compute_tab_pdf_options(scroll_width=1050, scroll_height=760)
    assert tab2_fit["scale"] * 760 <= 715.0

    party_rows_html = "".join(
        f"<tr><td>E-Payment</td><td>Vendor</td><td>V{i}</td><td>Party {i}</td><td>12500{i}</td>"
        f"<td>SBI</td><td>BR</td><td>SBIN0001</td><td>Account</td><td>{'ROW_12_VERTICAL' if i == 12 else '10000.00'}</td></tr>"
        for i in range(1, 13)
    )

    html_content = f"""
    <html>
    <head>
      <style>
        .tabcontentstyle {{ width: 100%; height: 660px; overflow: hidden; border: 2px solid #555; }}
        .tabcontent {{ width: 99%; height: 100%; overflow: auto; }}
      </style>
    </head>
    <body>
      <div>Bill Control No. <b>3401902001/07-2026/00039</b></div>
      <a id="tab1" rel="tcontent0" onclick="document.getElementById('tcontent0').style.display='block';document.getElementById('tcontent1').style.display='none';">Bill Details</a>
      <a id="tab2" rel="tcontent1" onclick="document.getElementById('tcontent1').style.display='block';document.getElementById('tcontent0').style.display='none'; setTimeout(function(){{ var st=document.getElementById('statusattachmentRnd'); if(st) st.style.display='none'; var tb=document.getElementById('myTableattachmentRnd'); if(tb && !document.getElementById('late_att_row')){{ var tr=document.createElement('tr'); tr.id='late_att_row'; tr.innerHTML='<td>Late AJAX Doc</td><td>delayed_voucher_bill.pdf</td><td><a onclick=&quot;openDocumentOnClick(777)&quot;>View</a></td>'; tb.appendChild(tr); }} }}, 450);">WorkID</a>
      <div id="divApprvdId" class="tabcontentstyle">
        <div id="tcontent0" class="tabcontent" style="display:block; width:99%; overflow:auto; height:100%;">
          <h2>Tab 1 Bill Details</h2>
          <div style="width:100%; height:250px; overflow:auto;">
            <table style="width:1650px; table-layout:fixed; border-collapse:collapse;">
              <tr>
                <th>Payment Type</th><th>Payee Type</th><th>Party Code</th><th>Payee Name</th><th>Account</th>
                <th>Bank</th><th>Branch</th><th>IFSC</th><th>Mode (Account / Aadhaar)</th><th>FAR_RIGHT_MARKER_AMOUNT</th>
              </tr>
              {party_rows_html}
            </table>
          </div>
        </div>
        <div id="tcontent1" class="tabcontent" style="display:none; height:100%;">
          <h2>Tab 2 Sub Vouchers</h2>
          <input id="cmbChallanNum0" name="cmbChallanNum" value="340/9999999/8443/06/26/000096" />
          <div id="fvcBillTbl" style="width:100%; height:250px; overflow:auto;">
            <table style="width:1550px;"><tr><td>Cash Memo</td><td>Description</td><td>SUBVOUCHER_FAR_RIGHT</td></tr></table>
          </div>
          <div id="tblFileUpload" style="width:98%; overflow:scroll;">
            <fieldset id="wfNoAttach" class="tabstyle">
              <legend><b>Attachments Upload</b></legend>
              <div id="statusattachmentRnd"><span>Please wait... Your Request is in progress</span></div>
              <table id="myTableattachmentRnd">
                <tr><th>Description</th><th>Document Name</th><th>Actions</th></tr>
                <tr><td>Work Order</td><td>invoice_scan.pdf</td><td><a onclick="openDocumentOnClick('doc123')">View</a></td></tr>
              </table>
              <a href="#" onclick="openSnctionViewWindow('999')">Sanction_Order_999</a>
            </fieldset>
          </div>
          <iframe id="extraSubVoucherFrame" style="width:95%; height:20px; border:0;" srcdoc="<p>IFRAME_ATTACHMENT_LINK <a onclick=&quot;openDocumentOnClick('ifdoc')&quot;>View</a></p>"></iframe>
          <iframe id="target_uploadattachmentRnd" style="display:none;"></iframe>
          <div style="height:200px;"></div>
          <input type="button" value="Close" />
        </div>
      </div>
    </body></html>
    """
    html_file = tmp_path / "bill_dom.html"
    html_file.write_text(html_content, encoding="utf-8")

    with sync_playwright() as p:
        browser = None
        for ch in ("msedge", "chrome", None):
            try:
                kw = {"headless": True}
                if ch:
                    kw["channel"] = ch
                browser = p.chromium.launch(**kw)
                break
            except Exception:
                continue
        if browser is None:
            pytest.skip("No headless Edge/Chrome/Chromium binary installed")

        try:
            # Small 1000x700 viewport just like an IFMIS popup window
            ctx = browser.new_context(viewport={"width": 1000, "height": 700})
            page = ctx.new_page()
            page.goto(html_file.as_uri(), wait_until="domcontentloaded")

            meta = sva.scrape_ifmis_bill_metadata(page)
            assert meta["bill_control_no"] == "3401902001/07-2026/00039"
            assert "340/9999999/8443/06/26/000096" in meta["cmb_challan_nums"]

            t1_pdf = tmp_path / "Tally_Tab1_BillDetails.pdf"
            t2_pdf = tmp_path / "Tally_Tab2_SubVouchers.pdf"

            assert sva.capture_bill_tab_pdf(page, ["#tab1"], str(t1_pdf), None, wait_s=0.1)
            assert page.evaluate("() => document.getElementById('_ti_print_fit_css') === null")
            assert sva.capture_bill_tab_pdf(page, ["#tab2"], str(t2_pdf), None, wait_s=0.1)
            assert t1_pdf.exists() and t1_pdf.stat().st_size >= 2000
            assert t2_pdf.exists() and t2_pdf.stat().st_size >= 2000

            with fitz.open(str(t1_pdf)) as d1:
                t1_txt = "\n".join(pg.get_text() for pg in d1)
                assert "Tab 1 Bill Details" in t1_txt
                assert "FAR_RIGHT_MARKER_AMOUNT" in t1_txt, "Rightmost column must not be clipped horizontally"
                assert "ROW_12_VERTICAL" in t1_txt, "Row 12 inside 250px overflow div must not be clipped vertically"
                assert d1[0].rect.width > d1[0].rect.height

            with fitz.open(str(t2_pdf)) as d2:
                t2_txt = "\n".join(pg.get_text() for pg in d2)
                assert "Tab 2 Sub Vouchers" in t2_txt
                assert "SUBVOUCHER_FAR_RIGHT" in t2_txt, "Tab 2 wide table must not be clipped horizontally"
                assert "Attachments Upload" in t2_txt, "Tab 2 Attachments Upload fieldset must NOT be hidden"
                assert "invoice_scan.pdf" in t2_txt, "Tab 2 attachment document name must appear in PDF"
                assert "delayed_voucher_bill.pdf" in t2_txt, "Tab 2 AJAX-loaded attachment row must appear in PDF"
                assert "View" in t2_txt, "Tab 2 attachment View link must appear in PDF"
                assert "Sanction_Order_999" in t2_txt, "Tab 2 sanction link must appear in PDF"
                assert "IFRAME_ATTACHMENT_LINK" in t2_txt, "Tab 2 visible iframe attachment content must expand and appear in PDF"
                assert "request is in progress" not in t2_txt.lower(), "Leaf loading overlay must still stay hidden"
                assert d2[0].rect.width > d2[0].rect.height
        finally:
            browser.close()


def test_epay_pinned_dns_routing_and_failover():
    import socket

    fallback_sentinel = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("9.9.9.9", 443))]
    orig_called = []

    def fake_orig(host, port, family=0, type=0, proto=0, flags=0):
        orig_called.append((host, port))
        return fallback_sentinel

    pinned_fn, rotate_fn, active_fn = epd.create_pinned_getaddrinfo(
        ["61.246.102.201", "117.240.217.51", "61.0.175.204"],
        fake_orig,
        "mptreasury.gov.in",
    )
    assert active_fn() == "61.246.102.201"

    # Must return only 1 pinned IP per lookup so GET/POST/ExportReport stay on one backend
    res1 = pinned_fn("mptreasury.gov.in", 443)
    assert len(res1) == 1
    assert res1[0][4] == ("61.246.102.201", 443)

    # Concurrent failure notices for the same stale IP only rotate once
    assert rotate_fn("61.246.102.201") == "117.240.217.51"
    assert rotate_fn("61.246.102.201") == "117.240.217.51"
    res2 = pinned_fn("mptreasury.gov.in", 443)
    assert res2[0][4] == ("117.240.217.51", 443)

    # Other hosts (e.g. IFMIS) always pass through untouched
    other = pinned_fn("ifmisprod.mptreasury.gov.in", 443)
    assert other == fallback_sentinel
    assert orig_called == [("ifmisprod.mptreasury.gov.in", 443)]


def test_epay_same_account_serialization_and_stop_failure_accounting(tmp_path, monkeypatch):
    import builtins
    import threading
    import time as _time
    import socket
    from types import SimpleNamespace
    import services.common as common_mod

    treasury_dir = tmp_path / "DATA" / "Bhopal"
    treasury_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(common_mod, "load_runtime_settings", lambda: {"username": "tester", "current_treasury": "Bhopal"})
    monkeypatch.setattr(common_mod, "resolve_user_treasury_dir", lambda *a, **kw: str(treasury_dir))

    # Avoid real DNS / network calls in _get_working_ips_for_host
    class DummySock:
        def settimeout(self, t): pass
        def connect(self, addr): pass
        def close(self): pass

    monkeypatch.setattr(socket, "socket", lambda *a, **kw: DummySock())
    orig_ga = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("61.246.102.201", 443))])
    real_sleep = _time.sleep
    monkeypatch.setattr(epd.time, "sleep", lambda s: real_sleep(0.001) if s < 0.05 else None)

    in_flight_lock = threading.Lock()
    in_flight_per_acc = {}
    max_concurrent_same_acc = {}

    # Shared fake Session tracking active per-account HTTP calls and triggering stop after failure
    class FakeResp:
        def __init__(self, text="", content=b"", status_code=200):
            self.text = text
            self.content = content
            self.status_code = status_code

    class FakeSession:
        def __init__(self):
            self.headers = {}
            self._year = "2026"
            self._month = "01"
            self._acc = ""
            self._amt = "0"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def mount(self, *a, **kw): pass

        def get(self, url, **kw):
            if "viewName=myEPaymentStatusReport" in url:
                return FakeResp(
                    text='<input name="CSRFCookieRequestId" value="tok1">'
                         '<select name="Year"><option value="2026">2026</option></select>'
                         '<select name="Month"><option value="01">Jan</option><option value="02">Feb</option><option value="03">Mar</option></select>'
                )
            # ExportReport GET
            key_acc = self._acc
            if key_acc == "999900001111":
                # Deliberately wrong month on every attempt to trigger Pass-1 failure
                content = _build_html_epay_bytes("2026", "09", key_acc, self._amt, "VENDOR FAIL", "15/03/2026")
                return FakeResp(content=content, status_code=200)
            content = _build_html_epay_bytes(self._year, self._month, key_acc, self._amt, f"PARTY {key_acc}", f"15/{self._month}/2026")
            return FakeResp(content=content, status_code=200)

        def post(self, url, data=None, **kw):
            data = data or {}
            self._year = str(data.get("Year", "2026"))
            self._month = str(data.get("Month", "01")).zfill(2)
            self._acc = str(data.get("accountNo", ""))
            self._amt = "250000" if self._acc == "111122223333" else "500000"
            with in_flight_lock:
                cur = in_flight_per_acc.get(self._acc, 0) + 1
                in_flight_per_acc[self._acc] = cur
                max_concurrent_same_acc[self._acc] = max(max_concurrent_same_acc.get(self._acc, 0), cur)
            real_sleep(0.02)
            with in_flight_lock:
                in_flight_per_acc[self._acc] = max(0, in_flight_per_acc.get(self._acc, 1) - 1)
            return FakeResp(text='<a href="?actionFlag=reportService&reportCode=13131313&action=ExportReport&ExportFormat=4&registered=N">XLS</a>')

    monkeypatch.setattr(epd.requests, "Session", FakeSession)

    panel = SimpleNamespace(
        is_mock=True,
        stop_requested=False,
        pause_requested=False,
        logs=[],
        stats=[],
        infos=[],
    )

    def _log(msg, color="#ffffff"):
        panel.logs.append((str(msg), color))
        # Simulate user hitting Stop right after Pass-1 reports "Failed after all attempts."
        if "Failed after all attempts." in str(msg):
            panel.stop_requested = True

    monkeypatch.setattr(builtins, "log", lambda m: _log(m), raising=False)
    panel.log = _log
    panel.update_stats = lambda s, sk, f, p, t, c="": panel.stats.append((s, sk, f, p, t, c))
    panel.show_info = lambda title, text: panel.infos.append((title, text))
    panel.show_error = lambda title, text: panel.infos.append((title, text))

    df = pd.DataFrame([
        {"SRNO": 1, "DATE_OF_PAYMENT": "10/01/2026", "IFSC_CODE": "SBIN0001", "ACCOUNT_NUMBER": "111122223333", "AMOUNT_PAID": 250000, "PARTY_NAME": "PARTY 111122223333", "VOUCHER_NUMBER": "340/01"},
        {"SRNO": 2, "DATE_OF_PAYMENT": "12/02/2026", "IFSC_CODE": "SBIN0001", "ACCOUNT_NUMBER": "111122223333", "AMOUNT_PAID": 250000, "PARTY_NAME": "PARTY 111122223333", "VOUCHER_NUMBER": "340/02"},
        {"SRNO": 3, "DATE_OF_PAYMENT": "15/03/2026", "IFSC_CODE": "SBIN0002", "ACCOUNT_NUMBER": "999900001111", "AMOUNT_PAID": 500000, "PARTY_NAME": "VENDOR FAIL", "VOUCHER_NUMBER": "340/03"},
    ])

    try:
        epd.run_epay_automation(panel, df, "Flag_Test", max_workers=3)
    finally:
        socket.getaddrinfo = orig_ga

    # Same account across Jan & Feb must NEVER run concurrently
    assert max_concurrent_same_acc.get("111122223333", 0) == 1
    assert panel.stats, "Expected stats callbacks"
    last_stat = panel.stats[-1]
    assert last_stat[0] == 2  # Saved: 2
    assert last_stat[2] == 1  # Failed: 1 (must NOT be 0!)
    assert last_stat[5] == "Stopped by user"

    assert any("Stopped by user! Saved: 2, Skipped: 0, Failed: 1" in msg for msg, _ in panel.logs), panel.logs
    assert (treasury_dir / "epay_failed_summary.txt").exists()
    failed_txt = (treasury_dir / "epay_failed_summary.txt").read_text(encoding="utf-8")
    assert "999900001111" in failed_txt


def test_epay_js_default_workers_is_balanced():
    js_path = os.path.join(PROJ_ROOT, "web", "js", "epay_downloader.js")
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()
    assert '<option value="5" selected>' in src
    assert '<option value="20" selected>' not in src


def test_mptc_failure_still_downloads_party_details_and_attachments(tmp_path, monkeypatch):
    """
    When Show_MPTC.pdf fails after all retries, process_voucher() must skip MPTC
    and CONTINUE downloading Party Details PDF and Tab 2 attachments, keeping all
    saved valid files on disk while withholding SUCCESS.marker.
    """
    out_root = tmp_path / "vouchers"
    out_root.mkdir()
    logs = []
    calls = []

    class FakeDownload:
        def __init__(self, name):
            self.suggested_filename = name
        def save_as(self, path):
            calls.append(f"save_as:{os.path.basename(path)}")
            with open(path, "wb") as f:
                f.write(b"%PDF-1.4\n" + b"X" * 3000)

    class FakeCtxMgr:
        def __init__(self, value=None, exc=None):
            self.value = value
            self.exc = exc
        def __enter__(self):
            if self.exc:
                raise self.exc
            return self
        def __exit__(self, exc_type, exc, tb):
            return False

    class FakeLocator:
        def __init__(self, kind, items=None):
            self.kind = kind
            self._items = items or []
        def count(self):
            return len(self._items) if self._items else 1
        @property
        def first(self):
            return self
        def all(self):
            return self._items
        def click(self, timeout=None):
            calls.append(f"click:{self.kind}")
            if self.kind == "mptc":
                raise RuntimeError("IFMIS MPTC timeout")
        def wait_for(self, state=None, timeout=None):
            return None

    class FakeFrame:
        def __init__(self, attach_links):
            self._attach_links = attach_links
        def locator(self, sel):
            if "openDocumentOnClick" in sel and "openSnctionViewWindow" in sel:
                return FakeLocator("both", self._attach_links)
            if "openDocumentOnClick" in sel:
                return FakeLocator("attach_links", self._attach_links)
            if "openSnctionViewWindow" in sel:
                return FakeLocator("sanction_links", [])
            return FakeLocator("empty", [])

    attach_link = FakeLocator("attach_0")
    fake_frame = FakeFrame([attach_link])

    class FakeBillPage:
        frames = [fake_frame]
        def is_closed(self):
            return False
        def close(self):
            calls.append("bill_page.close")
        def wait_for_load_state(self, *a, **kw):
            pass
        def expect_download(self, timeout=None):
            return FakeCtxMgr(value=FakeDownload("Party_Details.pdf"))
        def locator(self, sel):
            return FakeLocator(sel, [])
        def screenshot(self, path=None):
            pass

    class FakeMainPage:
        def on(self, *a, **kw): pass
        def remove_listener(self, *a, **kw): pass
        def screenshot(self, path=None): pass
        def locator(self, sel): return FakeLocator(sel, [])
        def evaluate(self, *a, **kw): return None
        def fill(self, *a, **kw): pass
        def content(self): return "<html><body>results</body></html>"

    class FakeContext:
        def __init__(self, bill_page):
            self.pages = [bill_page]
        def expect_page(self, timeout=None):
            return FakeCtxMgr(value=self.pages[0])

    bill_page = FakeBillPage()
    main_page = FakeMainPage()
    ctx = FakeContext(bill_page)

    monkeypatch.setattr(sva, "setup_page_dialog_bypass", lambda pg: ([None], lambda *a, **kw: None))
    monkeypatch.setattr(sva, "resilient_goto", lambda *a, **kw: None)
    monkeypatch.setattr(sva, "select_dropdown", lambda *a, **kw: True)
    monkeypatch.setattr(sva, "search_voucher", lambda *a, **kw: True)
    monkeypatch.setattr(sva, "is_session_expired", lambda *a, **kw: False)
    monkeypatch.setattr(sva, "is_context_session_expired", lambda *a, **kw: False)
    monkeypatch.setattr(sva, "resilient_wait_for", lambda *a, **kw: None)
    monkeypatch.setattr(sva, "wait_for_ifmis_content_ready", lambda *a, **kw: "ok")
    monkeypatch.setattr(sva, "verify_voucher_folder_complete", lambda *a, **kw: (False, "no_marker"))
    monkeypatch.setattr(sva, "capture_bill_tab_pdf", lambda *a, **kw: False)
    monkeypatch.setattr(sva, "scrape_ifmis_bill_metadata", lambda *a, **kw: {})
    monkeypatch.setattr(sva, "save_voucher_metadata_and_manifest", lambda *a, **kw: None)
    monkeypatch.setattr(sva, "validate_downloaded_file", lambda p: os.path.exists(p) and os.path.getsize(p) > 2000)
    monkeypatch.setattr(sva, "compress_pdf_file", lambda p: None)
    monkeypatch.setattr(sva.time, "sleep", lambda *a, **kw: None)

    def fake_get_loc(pg, sel):
        if "Show MPTC" in sel:
            return FakeLocator("mptc")
        if "Download Party Details PDF" in sel:
            return FakeLocator("party")
        if sel == "#tab2":
            return FakeLocator("tab2")
        if sel == "#tab1":
            return FakeLocator("tab1")
        return FakeLocator("other")

    monkeypatch.setattr(sva, "get_locator_in_frames", fake_get_loc)
    monkeypatch.setattr(sva, "extract_pdf_text", lambda *a, **kw: "attachments upload document name view")

    def fake_capture_attachment(context, bp, frame, link, folder, idx, pdf_lock=None, timeout_ms=120000):
        out_p = os.path.join(folder, f"attachment_{idx+1}.pdf")
        with open(out_p, "wb") as f:
            f.write(b"%PDF-1.4\n" + b"A" * 3000)
        calls.append(f"attachment:{idx+1}")
        return out_p

    monkeypatch.setattr(sva, "capture_attachment_file", fake_capture_attachment)

    row = {
        "s_no": "1",
        "mh": "2202",
        "treasury": "340",
        "voucher": "0099",
        "voucher_raw": "340/2202/012025-26/0099",
        "amount": "5000",
        "month": "1",
        "year": "2026",
        "folder_name": "1_0099_5000",
    }

    ok = sva.process_voucher(
        ctx, main_page, row, str(out_root),
        download_paybills=False,
        log_cb=lambda msg, lvl="info": logs.append((lvl, msg)),
    )

    assert ok is False, "Voucher must NOT be marked complete when Show_MPTC.pdf failed"
    folders = [d for d in out_root.iterdir() if d.is_dir()]
    assert len(folders) == 1
    vf = folders[0]
    assert not (vf / "Show_MPTC.pdf").exists()
    assert not (vf / "SUCCESS.marker").exists()
    assert (vf / "Party_Details.pdf").exists(), "Party Details PDF must STILL be downloaded after MPTC fails!"
    assert (vf / "attachment_1.pdf").exists(), "Tab 2 attachment must STILL be downloaded after MPTC fails!"
    assert any("skipping MPTC and continuing" in m for _, m in logs), logs
    assert "attachment:1" in calls
    assert "save_as:Party_Details.pdf" in calls
