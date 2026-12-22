# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.5 — Hermetic Security, Concurrency, Check Parity & Coverage Tests
Covers:
  - Phase A: Web Server static confinement, download allowlist, RPC allowlist & RBAC,
             rate limiting, dossier traversal, externalized Oracle config, opt-in telemetry.
  - Phase B: WAL open_sqlite concurrency, settings.json last_selected_files cap,
             VouD headless Web IPC dispatch & stop-thread gating.
  - Phase C: Check 32 canonical rule (DHCD='02' + > Rs. 2,00,000 FY cumulative),
             flag_7/17/21, vlc_flag_18..20, payroll_flag_1..6 & payroll_uc1..10.
"""
import json
import os
import sqlite3
import tempfile
import threading
from pathlib import Path

import pandas as pd
import pytest

from infrastructure.db_manager import open_sqlite
from services.vlc_service import DEFAULT_ORACLE_CONFIG, VLCService, _missing_oracle_fields
from services.telemetry_service import is_telemetry_enabled, track_event
from services.workspace_service import WorkspaceService
from services.epay_service import EpayService


# ── Phase A: Security, Credentials & Opt-In Telemetry ─────────────────────────
def test_oracle_credentials_externalized_by_default():
    assert DEFAULT_ORACLE_CONFIG["password"] == ""
    assert "password" in _missing_oracle_fields(DEFAULT_ORACLE_CONFIG)

    svc = VLCService(None)
    p4 = next(p for p in svc.get_vlc_presets() if p["id"] == "p4_check_32_labour")
    assert "DHCD = '32'" not in p4["sql_template"]
    assert "'02'" in p4["sql_template"]


def test_telemetry_opt_in_default_off(monkeypatch):
    monkeypatch.delenv("TI_TELEMETRY_ENABLED", raising=False)
    assert is_telemetry_enabled() is False
    assert track_event("UNIT_TEST") is False


def test_web_server_security_gates(tmp_path, monkeypatch):
    monkeypatch.setenv("TI_INIT_ADMIN_PASSWORD", "V35SecureAdmin!99")
    from fastapi.testclient import TestClient
    import server
    from infrastructure.auth_manager import AuthManager

    auth_db = tmp_path / "users.db"
    isolated_auth = AuthManager(db_path=str(auth_db))
    monkeypatch.setattr(server, "auth_mgr", isolated_auth)
    server._LOGIN_ATTEMPTS.clear()

    client = TestClient(server.app)

    # 1. /static must not leak root secrets/source
    for bad in [
        "/static/server.py",
        "/static/settings.json",
        "/static/infrastructure/users_registry.json",
        "/static/../api.py",
    ]:
        resp = client.get(bad)
        assert resp.status_code in (403, 404), f"Static leak on {bad}"
    assert client.get("/static/Icon.png").status_code == 200

    # 2. Sliding-window login rate limit
    for _ in range(5):
        r = client.post("/api/auth/login", json={"username": "admin", "password": "bad"}, headers={"X-Forwarded-For": "10.1.2.3"})
        assert r.status_code == 401
    r_429 = client.post("/api/auth/login", json={"username": "admin", "password": "bad"}, headers={"X-Forwarded-For": "10.1.2.3"})
    assert r_429.status_code == 429

    # 3. Valid login + restricted downloads & RPC RBAC
    r_ok = client.post("/api/auth/login", json={"username": "admin", "password": "V35SecureAdmin!99"}, headers={"X-Forwarded-For": "10.1.2.4"})
    assert r_ok.status_code == 200
    assert client.get("/api/files/download", params={"path": os.path.abspath(server.__file__)}).status_code == 403
    assert client.post("/api/rpc/open_folder", json={"args": []}).status_code == 403
    assert client.post("/api/rpc/_private_helper", json={"args": []}).status_code == 403
    r_ver = client.post("/api/rpc/get_app_version", json={"args": []})
    assert r_ver.status_code == 200 and r_ver.json()["data"] == "3.5.2"

    # 4. Auditor role cannot call admin-only RPC methods
    res_aud = isolated_auth.create_user("aud_test", "auditor_pass_123!", role="auditor")
    assert res_aud.get("success") is True
    r_aud = client.post("/api/auth/login", json={"username": "aud_test", "password": "auditor_pass_123!"}, headers={"X-Forwarded-For": "10.1.2.5"})
    assert r_aud.status_code == 200
    assert client.post("/api/rpc/set_storage_root", json={"args": ["C:/tmp"]}).status_code == 403

    # 5. Shared dossier path traversal blocked
    assert server.workspace_mgr.import_shared_dossier("aud_test", "../../Windows")["success"] is False


# ── Phase B: SQLite WAL, Settings Cap & VouD Web IPC ──────────────────────────
def test_open_sqlite_concurrent_wal(tmp_path):
    dbp = tmp_path / "concurrent.db"
    with open_sqlite(str(dbp), timeout=30.0) as conn:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, val TEXT)")
        conn.commit()

    errors = []

    def writer(tid):
        try:
            with open_sqlite(str(dbp), timeout=30.0) as c:
                for i in range(15):
                    c.execute("INSERT INTO t (val) VALUES (?)", (f"{tid}-{i}",))
                c.commit()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(k,)) for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_settings_json_caps_last_selected_files(tmp_path, monkeypatch):
    import services.workspace_service as ws_mod
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(ws_mod, "SETTINGS_FILE", str(settings_file))
    class _DummyAPI:
        _settings = {}
        _base_dir = str(tmp_path)
    ws = WorkspaceService(_DummyAPI())
    huge = [f"C:/files/pol_{i}.xls" for i in range(500)]
    ws.save_settings({"last_selected_files": huge})
    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert len(saved["last_selected_files"]) == 50


def test_epay_voud_web_ipc_without_window(monkeypatch, tmp_path):
    calls = []

    class _MockAPI:
        _window = None
        _base_dir = str(tmp_path)
        _settings = {}
        def _push_call(self, fn, data):
            calls.append((fn, data))
        def evaluate_js(self, code):
            pass

    svc = EpayService(_MockAPI())

    class _FakeScraper:
        @staticmethod
        def run_scraper(config, log_callback, progress_callback, stop_event):
            log_callback("Started batch", "info")
            progress_callback({"current": 1, "total": 2, "success": 1, "fail": 0})
            stop_event.wait(0.05)

    monkeypatch.setattr("services.common.load_voud_scraper", lambda: _FakeScraper)
    monkeypatch.setattr(svc, "save_config", lambda cfg: True)
    started = svc.start_scraping({"username": "u", "password": "p", "output_dir": str(tmp_path)})
    assert started is True
    assert svc.stop_scraping() is True
    for _ in range(30):
        if svc._scraping_thread is None:
            break
        threading.Event().wait(0.05)
    assert any(fn == "voudPushLog" for fn, _ in calls)
    assert any(fn == "voudUpdateProgress" for fn, _ in calls)
    assert any(fn == "voudSetRunning" and data.get("running") is False for fn, data in calls)


# ── Phase C: Check 32 Canonical Rule, Remaining POL/VLC & PayRoll Checks ──────
def test_check_32_canonical_dh02_and_2l_fy_threshold(tmp_path):
    import flag_32
    dbp = tmp_path / "pol_check32.db"
    conn = sqlite3.connect(str(dbp))
    conn.execute("""
        CREATE TABLE ddo_payments (
            DDO_Code TEXT, Major_Head TEXT, Bill_Type TEXT, Voucher_Number TEXT,
            Date_Of_Payment TEXT, Month TEXT, Year TEXT, Account_Number TEXT,
            Party_Name TEXT, Amount_Paid REAL, VLC_DHCD TEXT, VLC_SEC_MHCD TEXT
        )
    """)
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # Group 1: Two DH 02 payments in FY 2024-25 summing 2,15,000 (> 2L) -> FLAGGED
            ("D1", "2055", "FVC Bill", "V1", "10/05/2024", "5", "2024", "ACC_OVER_2L", "SHRAMIK ONE", 110000.0, "02", "2055"),
            ("D1", "2055", "FVC Bill", "V2", "15/02/2025", "2", "2025", "ACC_OVER_2L", "SHRAMIK ONE", 105000.0, "02", "2055"),
            # Group 2: Two DH 02 payments split across two DIFFERENT FYs (1.5L each) -> NOT FLAGGED
            ("D1", "2055", "FVC Bill", "V3", "10/03/2025", "3", "2025", "ACC_SPLIT_FY", "SHRAMIK TWO", 150000.0, "02", "2055"),
            ("D1", "2055", "FVC Bill", "V4", "10/04/2025", "4", "2025", "ACC_SPLIT_FY", "SHRAMIK TWO", 150000.0, "02", "2055"),
            # Group 3: DH 32 high value -> NOT DH 02 -> NOT FLAGGED
            ("D1", "2055", "FVC Bill", "V5", "10/05/2024", "5", "2024", "ACC_DH32", "OTHER VENDOR", 500000.0, "32", "2055"),
        ],
    )
    conn.commit()
    conn.close()

    res = flag_32.run_analysis(str(dbp), "ddo_payments", {})
    assert res.get("error") is None
    sdf = res["flagged_df"]
    assert len(sdf) == 1
    assert str(sdf.iloc[0]["Account Number"]) == "ACC_OVER_2L"
    assert sdf.iloc[0]["Financial Year"] == "FY 2024-25"
    assert float(sdf.iloc[0]["Total Amount (Rs)"]) == 215000.0


def test_uncovered_pol_and_vlc_flags_execute(tmp_path):
    import flag_7
    import flag_17
    import flag_21_march_rush
    import vlc_flag_18
    import vlc_flag_19
    import vlc_flag_20

    dbp = tmp_path / "pol_misc.db"
    conn = sqlite3.connect(str(dbp))
    conn.execute("""
        CREATE TABLE ddo_payments (
            DDO_Code TEXT, Major_Head TEXT, Bill_Type TEXT, Voucher_Number TEXT,
            Date_Of_Payment TEXT, Month TEXT, Year TEXT, Account_Number TEXT,
            Party_Name TEXT, Amount_Paid REAL, VLC_DHCD TEXT, VLC_SHCD TEXT,
            VLC_SEC_MHCD TEXT, VLC_DDO_CD TEXT, VLC_MONTH TEXT, VLC_YEAR TEXT
        )
    """)
    conn.executemany(
        "INSERT INTO ddo_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("D1", "2055", "GPF", "V1", "01/05/2025", "5", "2025", "1001", "EMP A", 20000.0, "12", "2018", "2055", "D1", "5", "2025"),
            ("D1", "2055", "GPF", "V2", "02/06/2025", "6", "2025", "1001", "EMP A", 20000.0, "12", "2018", "2055", "D1", "6", "2025"),
            ("D1", "2055", "GPF", "V3", "03/07/2025", "7", "2025", "1001", "EMP A", 20000.0, "12", "2018", "2055", "D1", "7", "2025"),
            ("D1", "2055", "FVC Bill", "V4", "28/03/2026", "3", "2026", "2001", "VENDOR B", 300000.0, "12", "2018", "2055", "D1", "3", "2026"),
            ("D1", "2055", "FVC Bill", "V5", "29/03/2026", "3", "2026", "2002", "VENDOR C", 300000.0, "12", "2018", "2055", "D1", "3", "2026"),
            ("D1", "2055", "FVC Bill", "V4", "28/03/2026", "3", "2026", "2002", "VENDOR C", 50000.0, "12", "2018", "2055", "D1", "3", "2026"),
        ],
    )
    conn.commit()
    conn.close()

    assert flag_7.run_analysis_flag7(str(dbp), "ddo_payments").get("error") is None
    assert flag_17.run_analysis(str(dbp), "ddo_payments").get("error") is None
    assert flag_21_march_rush.run_analysis(str(dbp), "ddo_payments").get("error") is None

    df = pd.read_sql_query("SELECT * FROM ddo_payments", sqlite3.connect(str(dbp)))
    assert vlc_flag_18.run_vlc_flag_18(df).get("error") is None
    assert vlc_flag_19.run_vlc_flag_19(df).get("error") is None
    assert vlc_flag_20.run_vlc_flag_20(df).get("error") is None


def test_payroll_all_flags_and_ucs_smoke(tmp_path):
    import payroll_flag_1, payroll_flag_2, payroll_flag_3, payroll_flag_4, payroll_flag_5, payroll_flag_6
    import payroll_uc1, payroll_uc2, payroll_uc3a, payroll_uc3b, payroll_uc4, payroll_uc5, payroll_uc6, payroll_uc7, payroll_uc8, payroll_uc9, payroll_uc10

    dbp = tmp_path / "salary_data.db"
    conn = sqlite3.connect(str(dbp))
    conn.execute("""
        CREATE TABLE salary_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            Employee_Code TEXT, Employee_Name TEXT, Designation TEXT,
            Bank_A_c_No TEXT, GPF_PRAN_No TEXT, PAY_SCALE TEXT,
            Basic REAL, DA REAL, HRA REAL, GPF REAL, IT REAL,
            Gross_Salary REAL, Net_Salary REAL,
            month_year TEXT, bill_date TEXT, bill_type TEXT,
            ddo_code TEXT, ddo_name TEXT, voucher_no TEXT, source_file TEXT
        )
    """)
    conn.executemany(
        "INSERT INTO salary_data (Employee_Code, Employee_Name, Designation, Bank_A_c_No, GPF_PRAN_No, PAY_SCALE, Basic, DA, HRA, GPF, IT, Gross_Salary, Net_Salary, month_year, bill_date, bill_type, ddo_code, ddo_name, voucher_no, source_file) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("E001", "RAMESH KUMAR", "CLERK", "9900112233", "GPF123", "19500-62000", 40000, 22000, 12000, 1000, 0, 74000, 73000, "01/2025", "2025-01-31", "Regular Salary", "DDO1", "Office 1", "V1", "f1.xls"),
            ("E001", "RAMESH VERMA", "OFFICER", "9900112233", "GPF123", "19500-62000", 85000, 45000, 15000, 1000, 0, 145000, 144000, "02/2025", "2025-02-28", "Regular Salary", "DDO1", "Office 1", "V2", "f2.xls"),
            ("E002", "SURESH SHARMA", "CLERK", "9900112233", "", "19500-62000", 0, 0, 5000, 0, 0, 5000, 5000, "02/2025", "2025-02-28", "Regular Salary", "DDO1", "Office 1", "V3", "f2.xls"),
        ],
    )
    conn.commit()
    conn.close()

    for mod in [payroll_flag_1, payroll_flag_2, payroll_flag_3, payroll_flag_4, payroll_flag_5, payroll_flag_6]:
        res = mod.run_analysis(str(dbp), "salary_data")
        assert isinstance(res, dict) and res.get("error") is None, f"{mod.__name__} failed: {res}"

    for mod in [payroll_uc1, payroll_uc2, payroll_uc3a, payroll_uc3b, payroll_uc4, payroll_uc5, payroll_uc6, payroll_uc7, payroll_uc8, payroll_uc9, payroll_uc10]:
        res = mod.run_analysis(str(dbp), "salary_data")
        assert isinstance(res, dict) and res.get("error") is None, f"{mod.__name__} failed: {res}"


def test_privacy_masker_and_export_toggle(tmp_path):
    import openpyxl
    from services.privacy_masker import (
        mask_account_value,
        mask_aadhaar_value,
        mask_dataframe,
        mask_embedded_sensitive_text,
        resolve_mask_flag,
    )
    import export_helper
    import analytics_service
    from services.feedback_engine import AuditFeedbackEngine
    from services.audit_service import AuditService
    from services.pol_service import POLService

    # 1. Default toggle state MUST be OFF
    class _FakeAPI:
        def __init__(self, settings=None, save_path=None):
            self._settings = settings or {}
            self._base_dir = str(tmp_path)
            self._save_path = save_path

        def save_file_dialog(self, default_name="export.xlsx"):
            return self._save_path

        def get_active_db_path(self):
            return str(tmp_path / "payments.db")

    assert resolve_mask_flag(None, _FakeAPI({})) is False
    assert resolve_mask_flag(None, _FakeAPI({"mask_sensitive_export": True})) is True
    assert resolve_mask_flag(False, _FakeAPI({"mask_sensitive_export": True})) is False

    # 2. Field masking rules (mask first 2 & last 2 digits; preserve non-PII counts/amounts)
    assert mask_account_value("314589001234") == "XX45890012XX"
    assert mask_account_value(314589001234.0) == "XX45890012XX"
    assert mask_account_value("Ramesh | 314589001234") == "Ramesh | XX45890012XX"
    assert mask_account_value("XX45890012XX") == "XX45890012XX"  # idempotent
    assert mask_aadhaar_value("482910384712") == "XX29103847XX"
    assert mask_aadhaar_value("4829-1038-4712") == "XX29-1038-47XX"
    assert "Account XX45890012XX" in mask_embedded_sensitive_text("Account 314589001234 repeated across 2 vouchers")
    assert "XX29-1038-47XX" in mask_embedded_sensitive_text("Aadhaar 4829-1038-4712 matched")

    df = pd.DataFrame([
        {
            "Voucher_Number": "V1001",
            "Account_Number": "314589001234",
            "Bank_Account_Full": "314589001234",
            "Aadhaar_No": "4829-1038-4712",
            "Distinct_Accounts": 5,
            "Amount_Paid": 15000.0,
            "Anomaly_Reason": "Account 314589001234 flagged",
        },
        {
            "Voucher_Number": "V1002",
            "Account_Number": "994589001288",
            "Bank_Account_Full": "994589001288",
            "Aadhaar_No": "112233445566",
            "Distinct_Accounts": 3,
            "Amount_Paid": 25000.0,
            "Anomaly_Reason": "Standard",
        },
    ])

    unmasked_df = mask_dataframe(df, mask_sensitive=False)
    assert unmasked_df["Account_Number"].tolist() == ["314589001234", "994589001288"]
    assert "Bank_Account_Full" in unmasked_df.columns

    masked_df = mask_dataframe(df, mask_sensitive=True)
    assert masked_df["Account_Number"].tolist() == ["XX45890012XX", "XX45890012XX"]
    assert masked_df["Aadhaar_No"].tolist() == ["XX29-1038-47XX", "XX22334455XX"]
    assert masked_df["Distinct_Accounts"].tolist() == [5, 3]
    assert "Bank_Account_Full" not in masked_df.columns
    assert "XX45890012XX" in masked_df["Anomaly_Reason"].iloc[0]

    # 3. Excel export helper preserves alternating groups even when masked middle digits match
    xlsx_masked = tmp_path / "masked.xlsx"
    xlsx_unmasked = tmp_path / "unmasked.xlsx"
    export_helper.stream_to_excel(str(xlsx_masked), {"Sheet1": df}, group_by_cols=["Account_Number"], mask_sensitive=True)
    export_helper.stream_to_excel(str(xlsx_unmasked), {"Sheet1": df}, group_by_cols=["Account_Number"], mask_sensitive=False)

    wb_m = openpyxl.load_workbook(str(xlsx_masked))
    ws_m = wb_m["Sheet1"]
    headers_m = [ws_m.cell(1, c).value for c in range(1, ws_m.max_column + 1)]
    assert "Bank_Account_Full" not in headers_m
    acc_col_m = headers_m.index("Account_Number") + 1
    assert ws_m.cell(2, acc_col_m).value == "XX45890012XX"
    # Group alternating bg must differ between 314589001234 and 994589001288 even after masking
    assert ws_m.cell(2, acc_col_m).fill.start_color.rgb != ws_m.cell(3, acc_col_m).fill.start_color.rgb
    wb_m.close()

    wb_u = openpyxl.load_workbook(str(xlsx_unmasked))
    ws_u = wb_u["Sheet1"]
    headers_u = [ws_u.cell(1, c).value for c in range(1, ws_u.max_column + 1)]
    assert ws_u.cell(2, headers_u.index("Account_Number") + 1).value == "314589001234"
    wb_u.close()

    # 4. CSV streaming respects mask_sensitive
    csv_masked = tmp_path / "masked.csv"
    export_helper.stream_to_csv_text(str(csv_masked), df, "CSV", mask_sensitive=True)
    csv_txt = csv_masked.read_text(encoding="utf-8")
    assert "314589001234" not in csv_txt
    assert "4829-1038-4712" not in csv_txt
    assert "XX45890012XX" in csv_txt
    assert "XX29-1038-47XX" in csv_txt

    # 5. Preview export & Analytics export respect mask_sensitive
    dbp = tmp_path / "payments.db"
    conn = sqlite3.connect(str(dbp))
    conn.execute("""
        CREATE TABLE ddo_payments (
            SrNo INTEGER, Voucher_Number TEXT, Date_of_Payment TEXT,
            DDO_Code TEXT, Bill_Type TEXT, Major_Head TEXT,
            Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL,
            Financial_Year TEXT, Month TEXT, Year TEXT
        )
    """)
    conn.execute(
        "INSERT INTO ddo_payments VALUES (1, 'V99', '2025-01-10', 'D1', 'FVC', '2055', '556677889900', 'Test Payee', 50000.0, 'FY 2024-25', '01', '2025')"
    )
    conn.commit()
    conn.close()

    import merge_logic
    orig_db = merge_logic.DB_NAME
    try:
        merge_logic.DB_NAME = str(dbp)
        pol_csv = tmp_path / "pol_masked.csv"
        fake_api = _FakeAPI({"mask_sensitive_export": True}, save_path=str(pol_csv))
        pol_svc = POLService(fake_api)
        res_pol = pol_svc.export_preview_filtered({}, export_format="csv", mask_sensitive=True)
        assert res_pol.get("status") == "success"
        pol_txt = pol_csv.read_text(encoding="utf-8-sig")
        assert "556677889900" not in pol_txt
        assert "XX66778899XX" in pol_txt

        ana_xlsx = tmp_path / "ana_masked.xlsx"
        res_ana = analytics_service.export_analytics_excel(str(dbp), str(ana_xlsx), mask_sensitive=True)
        assert res_ana.get("success") is True
        wb_a = openpyxl.load_workbook(str(ana_xlsx))
        top_acc_vals = [str(c.value) for row in wb_a["Top Beneficiaries"].iter_rows() for c in row]
        wb_a.close()
        assert "556677889900" not in " ".join(top_acc_vals)
        assert any("XX66778899XX" in v for v in top_acc_vals)
    finally:
        merge_logic.DB_NAME = orig_db


def test_web_ipc_bridge_push_js_guarded_and_multiarg_calls():
    from core.gateway.web_ipc_bridge import WebIPCBridge

    bridge = WebIPCBridge("auditor")
    sent = []
    bridge._broadcast_json = lambda payload: sent.append(payload)

    # 1. Guarded multi-arg export callback (regression test: previously emitted func='if')
    fp = r"C:\Temp\Flag_04_Duplicate.xlsx"
    bridge.push_js(f"if(typeof onExportComplete==='function')onExportComplete({json.dumps(fp)},'excel')")
    assert len(sent) == 1
    assert sent[0]["func"] == "onExportComplete"
    assert sent[0]["data"] == fp
    assert sent[0]["args"] == [fp, "excel"]

    # 2. Zero-arg guarded callback
    bridge.push_js("if(typeof hideExportSpinner==='function')hideExportSpinner();")
    assert sent[1]["func"] == "hideExportSpinner"
    assert sent[1]["args"] == []

    # 3. Unquoted-key JS object literal (export-all progress)
    bridge.push_js('if(typeof onExportAllProgress==="function")onExportAllProgress({current:2, total:5, flag:"Check 4", percent:40})')
    assert sent[2]["func"] == "onExportAllProgress"
    assert sent[2]["data"] == {"current": 2, "total": 5, "flag": "Check 4", "percent": 40}

    # 4. Multi-statement JS remains blocked
    before = len(sent)
    bridge.push_js("switchTab('x'); foo('y');")
    assert len(sent) == before


def test_stream_to_excel_handles_pd_na(tmp_path):
    import export_helper
    df = pd.DataFrame({
        "Account_Number": pd.Series(["314589001234", pd.NA], dtype="string"),
        "Party_Name": ["ALPHA", "BETA"],
        "Amount_Paid": [1000.0, 2000.0],
        "VLC_DHCD": pd.Series([pd.NA, "02"], dtype="string"),
    })
    out_xlsx = tmp_path / "na_safe.xlsx"
    ok = export_helper.stream_to_excel(str(out_xlsx), {"Summary View": df}, group_by_cols=["account"], mask_sensitive=False)
    assert ok is not False
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 0
    import openpyxl
    wb = openpyxl.load_workbook(str(out_xlsx), read_only=True)
    rows = list(wb["Summary View"].iter_rows(values_only=True))
    wb.close()
    assert len(rows) == 3
