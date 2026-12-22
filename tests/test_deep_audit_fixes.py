# -*- coding: utf-8 -*-
"""
Regression tests for deep-audit persistent bug fixes across v3.5.2:
1. POLService & AuditService multi-user DB isolation (must use active workspace DB, not stale global DB_NAME).
2. PayRollAPI & ExportService workspace DB isolation for salary_data.db.
3. CrossAuditService.export_reconciliation_report exports complete datasets (>20,000 rows without silent LIMIT 20000).
4. Web Server Edition /api/system_resource_metrics auth enforcement & route availability.
5. Frontend UI completeness & version badge checks.
"""

import os
import sqlite3
import sys
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pytest

PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POL_DIR = os.path.join(PROJ_ROOT, "POL Analyser")
PAYROLL_DIR = os.path.join(PROJ_ROOT, "PayRoll Analyser")
for _p in (PROJ_ROOT, POL_DIR, PAYROLL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import merge_logic
import payroll_merge_logic
from services.pol_service import POLService
from services.audit_service import AuditService
from services.cross_audit_service import CrossAuditService
from services.export_service import ExportService
from payroll_api import PayRollAPI


def _make_pol_db(db_path, party_name, vlc_shcd="0101"):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """CREATE TABLE ddo_payments (
                SrNo INTEGER,
                Party_Name TEXT,
                Account_Number TEXT,
                Amount_Paid REAL,
                Bill_Type TEXT,
                Date_Of_Payment TEXT,
                Treasury TEXT,
                DDO_Code TEXT,
                VLC_MONTH TEXT,
                VLC_SHCD TEXT
            )"""
        )
        conn.execute(
            "INSERT INTO ddo_payments VALUES (1, ?, '9988776655', 15000.0, 'Vendor', '01/05/2026', '070', '3401902001', '05', ?)",
            (party_name, vlc_shcd),
        )
        conn.execute(
            """CREATE TABLE flag_4_summary (
                Account_Number TEXT,
                Party_Name TEXT,
                Total_Disbursed REAL,
                DDO_Code TEXT
            )"""
        )
        conn.execute(
            "INSERT INTO flag_4_summary VALUES ('9988776655', ?, 15000.0, '3401902001')",
            (party_name,),
        )
        conn.execute(
            """CREATE TABLE flag_1_summary (
                Account_Number TEXT,
                Party_Name TEXT,
                Total_Disbursed REAL,
                DDO_Code TEXT
            )"""
        )
        conn.execute(
            "INSERT INTO flag_1_summary VALUES ('9988776655', ?, 15000.0, '3401902001')",
            (party_name,),
        )
        conn.commit()


def test_pol_and_audit_services_use_active_workspace_db_not_global(tmp_path, monkeypatch):
    user_a_db = str(tmp_path / "user_a" / "payments.db")
    user_b_db = str(tmp_path / "user_b" / "payments.db")
    _make_pol_db(user_a_db, "USER_A_VENDOR")
    _make_pol_db(user_b_db, "USER_B_VENDOR")

    # Point global singleton merge_logic.DB_NAME to User A while API belongs to User B
    monkeypatch.setattr(merge_logic, "DB_NAME", user_a_db)

    fake_api = SimpleNamespace(
        _base_dir=PROJ_ROOT,
        _settings={"current_treasury": "Bhopal"},
        _current_results={},
        workspace=SimpleNamespace(_get_treasury_dir=lambda treasury_name=None: os.path.dirname(user_b_db)),
        get_active_db_path=lambda treasury_name=None: user_b_db,
        _push_call=lambda *a, **kw: None,
    )

    pol_svc = POLService(fake_api)
    preview = pol_svc.query_preview_data(page=1, page_size=50)
    assert preview["total_db_rows"] == 1
    assert preview["rows"][0]["Party_Name"] == "USER_B_VENDOR"
    assert preview["vlc_stats"]["matched_rows"] == 1

    audit_svc = AuditService(fake_api)
    page = audit_svc.get_flag_page(4, view_type="summary", offset=0, limit=50)
    assert page["total"] == 1
    assert page["rows"][0]["Party_Name"] == "USER_B_VENDOR"

    radar = audit_svc.get_high_risk_beneficiary_radar(min_checks=2)
    assert radar["total_rows"] == 1
    assert radar["rows"][0]["party_name"] == "USER_B_VENDOR"


def test_payroll_api_uses_isolated_active_payroll_db(tmp_path, monkeypatch):
    global_db = str(tmp_path / "global_salary.db")
    ws_db = str(tmp_path / "ws_user_b" / "salary_data.db")
    os.makedirs(os.path.dirname(ws_db), exist_ok=True)

    for db_p, emp_name in [(global_db, "GLOBAL_EMP"), (ws_db, "ISOLATED_EMP")]:
        with sqlite3.connect(db_p) as conn:
            conn.execute(
                """CREATE TABLE salary_data (
                    Employee_Code TEXT,
                    Employee_Name TEXT,
                    Designation TEXT,
                    ddo_code TEXT,
                    Bank_A_c_No TEXT,
                    bill_type TEXT,
                    Basic_Pay REAL,
                    Gross_Salary REAL,
                    Net_Salary REAL
                )"""
            )
            conn.execute(
                "INSERT INTO salary_data VALUES ('E100', ?, 'Clerk', '3401902001', '1234567890', 'NPS Paybill', 30000, 40000, 35000)",
                (emp_name,),
            )
            conn.commit()

    monkeypatch.setattr(payroll_merge_logic, "DB_NAME", global_db)

    out_csv = tmp_path / "out_payroll.csv"
    fake_bridge = SimpleNamespace(
        _base_dir=PROJ_ROOT,
        _settings={},
        _window=None,
        get_active_payroll_db_path=lambda treasury_name=None: ws_db,
        clean_df_for_json=lambda df, offset=0, limit=None: (df.to_dict("records"), list(df.columns)),
        save_file_dialog=lambda def_name: str(out_csv),
        _push_call=lambda *a, **kw: None,
        evaluate_js=lambda *a, **kw: None,
    )
    p_api = PayRollAPI(fake_bridge)

    prev = p_api.get_payroll_preview_data()
    assert prev["total_rows"] == 1
    assert prev["preview"][0]["Employee_Name"] == "ISOLATED_EMP"

    stats = p_api.get_payroll_dashboard_stats()
    assert stats["total_records"] == 1

    # Export merged payroll must also read from ws_db rather than global_db
    import time as _t
    exp_svc = ExportService(fake_bridge)
    res = exp_svc.export_merged_payroll(format_type="csv", mask_sensitive=False)
    assert res and res.get("started") is True
    for _ in range(50):
        if out_csv.exists() and out_csv.stat().st_size > 0:
            break
        _t.sleep(0.05)
    assert out_csv.exists()
    csv_txt = out_csv.read_text(encoding="utf-8")
    assert "ISOLATED_EMP" in csv_txt
    assert "GLOBAL_EMP" not in csv_txt


def test_cross_reconciliation_export_does_not_truncate_at_20000(tmp_path):
    recon_db = tmp_path / "cross_recon.db"
    n_rows = 21500
    with sqlite3.connect(str(recon_db)) as conn:
        df = pd.DataFrame({
            "Employee_Code": [f"EMP{i:06d}" for i in range(n_rows)],
            "POL_Amount_Paid": [1000.0] * n_rows,
            "PayBill_Net_Salary": [1000.0] * n_rows,
            "Net_Difference": [0.0] * n_rows,
            "Audit_Flag": ["CR-01: GHOST_DIVERTED_ACCOUNT"] * n_rows,
        })
        df.to_sql("unified_audit_master", conn, index=False, if_exists="replace")
        pd.DataFrame(columns=["Employee_Code", "total_salary_received_in_month"]).to_sql(
            "cr03_dual_salary", conn, index=False, if_exists="replace"
        )
        conn.commit()

    svc = CrossAuditService(SimpleNamespace(_base_dir=PROJ_ROOT, _push_call=lambda *a, **kw: None))
    svc._dataset_metadata = {"master_db": str(recon_db)}
    svc._summary_stats = {
        "total_unified_records": n_rows,
        "total_flagged_cases": n_rows,
        "cr01_diverted_accounts": n_rows,
        "cr01_amount": float(n_rows * 1000),
        "cr02_excess_drawals": 0,
        "cr02_variance": 0.0,
        "cr03_dual_salaries": 0,
        "cr03_amount": 0.0,
        "cr04_off_the_book": 0,
        "cr04_amount": 0.0,
        "cr05_unrealized_bills": 0,
        "cr05_amount": 0.0,
        "cr06_vendor_to_staff": 0,
        "cr06_amount": 0.0,
    }
    svc._results_cache = {"MASTER": df.head(20000), "CR_01": df.head(20000)}

    out_xlsx = tmp_path / "cross_audit_complete.xlsx"
    res = svc.export_reconciliation_report(filepath=str(out_xlsx), mask_sensitive=False)
    assert res.get("success") is True

    wb = openpyxl.load_workbook(str(out_xlsx), read_only=True)
    try:
        ws = wb["CR-01 Diverted Accounts"]
        data_rows = sum(1 for _ in ws.iter_rows(min_row=2, values_only=True))
        assert data_rows == n_rows
    finally:
        wb.close()


def test_web_server_system_resource_metrics_route_requires_auth():
    from fastapi.testclient import TestClient
    import server

    client = TestClient(server.app)
    r_unauth = client.get("/api/system_resource_metrics")
    assert r_unauth.status_code == 401

    server.app.dependency_overrides[server.get_current_user] = lambda: {"username": "tester", "role": "auditor"}
    try:
        r_ok = client.get("/api/system_resource_metrics")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert isinstance(body, dict)
    finally:
        server.app.dependency_overrides.clear()


def test_frontend_pagination_and_version_badge():
    comp_src = open(os.path.join(PROJ_ROOT, "web", "js", "components.js"), encoding="utf-8").read()
    assert "var excChunk = 5000;" in comp_src and "excOffset >= res.total_rows" in comp_src
    assert "var vchChunk = 10000;" in comp_src and "vchOffset >= detRes.total_rows" in comp_src

    an_src = open(os.path.join(PROJ_ROOT, "web", "js", "analyser.js"), encoding="utf-8").read()
    assert "_previewFilteredRows.slice(0, 1000)" not in an_src
    assert "_previewFilteredRows.slice(0, 500)" not in an_src

    set_src = open(os.path.join(PROJ_ROOT, "web", "js", "settings_ui.js"), encoding="utf-8").read()
    assert "v3.5.2 Pro" in set_src
