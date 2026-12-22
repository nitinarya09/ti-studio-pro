# -*- coding: utf-8 -*-
"""
Verification test for AuditService workspace DB resolution and Flag checks execution in Web Server Edition.
Ensures that when a database is loaded in an isolated user workspace (e.g. USER_DATA/workspaces/<user>/data/<treasury>/payments.db),
AuditService correctly resolves the active database path, executes flag checks without "No database loaded" error,
and properly populates the Red Flag Dashboard KPIs.
"""
import os
import sys
import sqlite3
import tempfile
import pytest

# Ensure project paths in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
for sub in ["POL Analyser", "services", "infrastructure", "core"]:
    p = os.path.join(BASE_DIR, sub)
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from services.audit_service import AuditService


class DummyWorkspace:
    def __init__(self, treasury_dir):
        self._dir = treasury_dir

    def _get_treasury_dir(self, username=None, treasury_name=None):
        return self._dir

    def save_flag_result(self, flag_num, data):
        pass


class DummyAPI:
    def __init__(self, db_path, treasury_dir):
        self._db_path = db_path
        self._base_dir = BASE_DIR
        self._current_treasury = "Indore"
        self._current_results = {}
        self.workspace = DummyWorkspace(treasury_dir)
        self.events = []

    def get_active_db_path(self, treasury_name=None):
        return self._db_path

    def _push_call(self, event_name, payload):
        self.events.append((event_name, payload))


def create_sample_workspace_db(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE ddo_payments (
            SrNo INTEGER PRIMARY KEY,
            Account_Number TEXT,
            Party_Name TEXT,
            Party_Code TEXT,
            Amount_Paid REAL,
            Date_Of_Payment TEXT,
            Voucher_Number TEXT,
            Treasury TEXT,
            Major_Head TEXT,
            Month TEXT,
            Year TEXT,
            Voucher_No TEXT,
            Bill_Type TEXT,
            DDO_Code TEXT,
            DDO_Name TEXT
        )
    """)
    # Insert test rows
    rows = [
        (1, "111122223333", "ALICE SHARMA", "P001", 10000.0, "01/04/2021", "170/2029/042021-22/0001", "170", "2029", "04", "2021", "0001", "FVC Bill", "DDO1", "Collector Office"),
        (2, "111122223333", "BOB VERMA", "P002", 15000.0, "02/04/2021", "170/2029/042021-22/0002", "170", "2029", "04", "2021", "0002", "FVC Bill", "DDO1", "Collector Office"),
        (3, "999988887777", "CHARLIE CONSTRUCTION", "P003", 50000.0, "03/04/2021", "170/2029/042021-22/0003", "170", "2029", "04", "2021", "0003", "Works Bill", "DDO2", "PWD Division"),
        (4, "999988887777", "CHARLIE CONSTRUCTION", "P003", 50000.0, "04/04/2021", "170/2029/042021-22/0004", "170", "2029", "04", "2021", "0004", "Works Bill", "DDO2", "PWD Division"),
    ]
    cur.executemany("INSERT INTO ddo_payments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()


def test_audit_service_resolves_workspace_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        tr_dir = os.path.join(tmpdir, "USER_DATA", "workspaces", "testuser", "data", "Indore")
        ws_db = os.path.join(tr_dir, "payments.db")
        create_sample_workspace_db(ws_db)

        api = DummyAPI(ws_db, tr_dir)
        audit = AuditService(api)

        # 1. Test _get_active_db_path returns user's workspace db
        resolved_path = audit._get_active_db_path()
        assert os.path.normpath(resolved_path) == os.path.normpath(ws_db)

        # 2. Test get_dashboard_data computes KPIs from workspace DB
        dash = audit.get_dashboard_data()
        assert "error" not in dash or dash.get("error") is None
        assert "kpis" in dash
        kpis = dash["kpis"]
        assert kpis["total_transactions"] == 4
        assert kpis["unique_accounts"] == 2
        assert kpis["total_amount"] == 125000.0

        # 3. Test _analysis_worker runs Flag 1 without "No database loaded" error
        audit._analysis_worker(1)
        err_events = [p for name, p in api.events if name == "onAnalysisError"]
        assert len(err_events) == 0, f"Expected 0 errors, got: {err_events}"

        done_events = [p for name, p in api.events if name == "onAnalysisComplete"]
        assert len(done_events) >= 1
        f1_res = done_events[-1]
        assert f1_res["flag_num"] == 1
        # Check 1 flags single account with multiple party names (Alice and Bob have account 111122223333)
        assert f1_res["total_flagged_rows"] >= 1

        # 4. Test _analysis_worker runs Flag 3 (Multiple payments into same account)
        api.events.clear()
        audit._analysis_worker(3)
        err_events = [p for name, p in api.events if name == "onAnalysisError"]
        assert len(err_events) == 0, f"Expected 0 errors on Check 3, got: {err_events}"
        done_events = [p for name, p in api.events if name == "onAnalysisComplete"]
        assert len(done_events) >= 1

        import merge_logic, gc
        merge_logic.clear_memory_caches(ws_db)
        gc.collect()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
