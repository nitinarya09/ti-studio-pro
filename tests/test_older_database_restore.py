import os
import sqlite3
import pytest
from services.workspace_service import WorkspaceService


@pytest.fixture
def temp_ws(tmp_path, monkeypatch):
    class DummyAPI:
        def __init__(self, base_dir):
            self._base_dir = str(base_dir)
            self._settings = {
                "storage_root": str(base_dir / "storage"),
                "username": "testuser",
            }
            self._current_results = {}
            self._db_treasury = None
            self.pol = None
        def get_database_info(self):
            db = os.path.join(self._base_dir, "POL Analyser", "payments.db")
            if not os.path.exists(db):
                return {"row_count": 0, "columns": []}
            with sqlite3.connect(db) as conn:
                cnt = conn.execute("SELECT count(*) FROM ddo_payments").fetchone()[0]
                return {"row_count": cnt, "columns": ["Account_Number", "Amount_Paid", "Treasury"]}

    monkeypatch.setattr("services.common.SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr("services.common.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.workspace_service.EXE_DIR", str(tmp_path))
    monkeypatch.setattr("services.voucher_session_manager.EXE_DIR", str(tmp_path))

    pol_dir = tmp_path / "POL Analyser"
    pol_dir.mkdir(parents=True, exist_ok=True)
    api = DummyAPI(tmp_path)
    ws = WorkspaceService(api)
    return ws, api, tmp_path


def test_get_database_validity_and_row_count(temp_ws):
    ws, api, tmp_path = temp_ws

    # 1. Nonexistent file
    v, cnt, tbl = ws._get_database_validity_and_row_count(str(tmp_path / "none.db"))
    assert not v
    assert cnt == 0

    # 2. Empty / 0-table DB
    empty_db = tmp_path / "empty.db"
    with sqlite3.connect(str(empty_db)) as conn:
        conn.execute("VACUUM;")
    v, cnt, tbl = ws._get_database_validity_and_row_count(str(empty_db))
    assert not v
    assert cnt == 0

    # 3. Valid DB with ddo_payments
    valid_db = tmp_path / "valid.db"
    with sqlite3.connect(str(valid_db)) as conn:
        conn.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Amount_Paid REAL, Treasury TEXT);")
        conn.execute("INSERT INTO ddo_payments VALUES ('123', 500.0, '330');")
    v, cnt, tbl = ws._get_database_validity_and_row_count(str(valid_db))
    assert v
    assert cnt == 1
    assert tbl == "ddo_payments"

    # 4. Legacy table name (e.g. 'payments')
    legacy_db = tmp_path / "legacy.db"
    with sqlite3.connect(str(legacy_db)) as conn:
        conn.execute("CREATE TABLE payments (Account_Number TEXT, Amount_Paid REAL, Treasury TEXT);")
        conn.execute("INSERT INTO payments VALUES ('456', 1000.0, '330');")
    v, cnt, tbl = ws._get_database_validity_and_row_count(str(legacy_db))
    assert v
    assert cnt == 1
    assert tbl == "payments"


def test_is_database_matching_treasury(temp_ws):
    ws, api, tmp_path = temp_ws

    # Empty DB must NOT match any treasury
    empty_db = tmp_path / "empty2.db"
    with sqlite3.connect(str(empty_db)) as conn:
        conn.execute("VACUUM;")
    assert not ws._is_database_matching_treasury(str(empty_db), "Sagar")
    assert not ws._is_database_matching_treasury(str(empty_db), "Bhopal")

    # DB with Sagar code (330)
    sagar_db = tmp_path / "sagar.db"
    with sqlite3.connect(str(sagar_db)) as conn:
        conn.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Amount_Paid REAL, Treasury TEXT);")
        conn.execute("INSERT INTO ddo_payments VALUES ('123', 500.0, '330');")
    assert ws._is_database_matching_treasury(str(sagar_db), "Sagar")
    assert not ws._is_database_matching_treasury(str(sagar_db), "Bhopal")


def test_safe_copy_safety_guard_prevents_empty_overwrite(temp_ws):
    ws, api, tmp_path = temp_ws

    # Create destination DB with valid data
    dest_db = tmp_path / "dest.db"
    with sqlite3.connect(str(dest_db)) as conn:
        conn.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Amount_Paid REAL, Treasury TEXT);")
        for i in range(10):
            conn.execute("INSERT INTO ddo_payments VALUES (?, 100.0, '330')", (str(i),))

    # Create source DB with 0 rows
    src_db = tmp_path / "empty_src.db"
    with sqlite3.connect(str(src_db)) as conn:
        conn.execute("CREATE TABLE _session_metadata (key TEXT, value TEXT);")

    # Attempt to copy empty source over valid destination
    copied = ws._safe_copy_sqlite_db(str(src_db), str(dest_db))
    assert not copied  # Must be blocked by safety guard!

    # Verify destination data is intact
    v, cnt, _ = ws._get_database_validity_and_row_count(str(dest_db))
    assert v
    assert cnt == 10
