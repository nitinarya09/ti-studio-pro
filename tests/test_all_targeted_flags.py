# -*- coding: utf-8 -*-
"""Hermetic smoke test for targeted flag dispatch across core and VLC forensic checks."""
import sqlite3
import merge_logic
from api import TIStudioAPI
from services.audit_service import AuditService


def _create_synthetic_pol_db(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE ddo_payments (
            Treasury TEXT,
            Year TEXT,
            Month TEXT,
            DDO_Code TEXT,
            Major_Head TEXT,
            Bill_Type TEXT,
            Bill_Reference_No TEXT,
            Voucher_Number TEXT,
            Date_Of_Payment TEXT,
            Account_Number TEXT,
            Party_Name TEXT,
            Party_Code TEXT,
            Amount_Paid REAL,
            Narration TEXT,
            VLC_VOU_NO TEXT,
            VLC_AMOUNT REAL,
            VLC_DHCD TEXT,
            VLC_SHCD TEXT,
            VLC_GHCD TEXT,
            VLC_SEC_MHCD TEXT,
            VLC_DDO_CD TEXT,
            VLC_MONTH TEXT,
            VLC_YEAR TEXT
        )
        """
    )
    rows = [
        ("0100", "2025-26", "01", "DDO1", "2055", "FVC Bill", "R1", "VCH01", "10/01/2026", "1100112233", "RAMESH KUMAR", "P1", 19800.0, "Daily labour mazdoor wages", "VCH01", 19800.0, "02", "0101", "101", "2055", "DDO1", "01", "2026"),
        ("0100", "2025-26", "01", "DDO1", "2055", "FVC Bill", "R1", "VCH01", "10/01/2026", "1100112233", "SURESH VERMA", "P2", 198000.0, "Office furniture", "VCH01", 198000.0, "31", "0101", "101", "2055", "DDO1", "01", "2026"),
        ("0100", "2025-26", "02", "DDO2", "2245", "FVC Bill", "R2", "VCH02", "12/02/2026", "2200334455", "APEX RELIEF", "P3", 120000.0, "Aapda disaster relief", "VCH02", 100000.0, "50", "0102", "102", "2245", "DDO2", "02", "2026"),
        ("0100", "2025-26", "02", "DDO1", "2055", "TA Bill", "R3", "VCH03", "15/02/2026", "3300445566", "STAFF TA", "P4", 45000.0, "TA journey", "VCH03", 45000.0, "11", "0101", "101", "2055", "DDO1", "02", "2026"),
        ("0100", "2025-26", "03", "DDO1", "2055", "Medical Bill", "R4", "VCH04", "20/03/2026", "4400556677", "STAFF MED", "P5", 95000.0, "Medical reimbursement", "VCH04", 95000.0, "12", "0101", "101", "2055", "DDO1", "03", "2026"),
        ("0100", "2025-26", "03", "DDO1", "2055", "Pay Bill", "R5", "VCH05", "25/03/2026", "5500667788", "HIGH PAYEE", "P6", 250000.0, "Monthly pay", "VCH05", 250000.0, "01", "0101", "101", "2055", "DDO1", "03", "2026"),
    ]
    conn.executemany(f"INSERT INTO ddo_payments VALUES ({','.join(['?'] * 23)})", rows)
    conn.commit()
    conn.close()


def test_targeted_flags_dispatch(tmp_path, monkeypatch):
    """Verify core and VLC targeted flags execute cleanly via AuditService on synthetic DB."""
    db_path = tmp_path / "payments.db"
    _create_synthetic_pol_db(db_path)

    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")

    api = TIStudioAPI({"storage_root": str(tmp_path / "storage")}, str(tmp_path))
    svc = AuditService(api)
    for flag_num in [1, 3, 4, 6, 8, 9, 12, 16, 17, 23, 32, 33, 34]:
        res = svc._run_flag_function(flag_num, str(db_path), "ddo_payments")
        assert res is not None, f"Flag {flag_num} returned None"
        assert res.get("error") is None, f"Flag {flag_num} failed: {res.get('error')}"


if __name__ == "__main__":
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db = tmp / "payments.db"
        _create_synthetic_pol_db(db)
        api = TIStudioAPI({"storage_root": str(tmp / "storage")}, str(tmp))
        svc = AuditService(api)
        for f in [1, 3, 4, 6, 8, 9, 12, 16, 17, 23, 32, 33, 34]:
            r = svc._run_flag_function(f, str(db), "ddo_payments")
            print(f"Flag {f}: error={r.get('error') if r else 'None'}")
