# -*- coding: utf-8 -*-
import os
import sys
import pytest
import pandas as pd

# Add repo root and sub-packages to sys.path
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
POL_DIR = os.path.join(REPO_ROOT, "POL Analyser")
if POL_DIR not in sys.path:
    sys.path.insert(0, POL_DIR)

import settings_manager
import merge_logic
from services.audit_service import AuditService


class DummyAPI:
    def __init__(self):
        self._current_results = {}
        self.ipc = None


def test_exclusion_keywords_count_and_coverage():
    """Verify that settings_pro.json has full coverage of institutional keywords."""
    kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
    assert len(kws) >= 200, f"Expected >= 200 keywords, got {len(kws)}"

    # Check key institutional categories
    kws_upper = set(k.upper() for k in kws)
    assert "MPMKVVCL" in kws_upper
    assert "MPPKVVCL" in kws_upper
    assert "MPEB" in kws_upper
    assert "BSNL" in kws_upper
    assert "NAGAR NIGAM" in kws_upper
    assert "NAGAR PALIKA" in kws_upper
    assert "JANPAD PANCHAYAT" in kws_upper
    assert "ZILA PANCHAYAT" in kws_upper
    assert "ROGI KALYAN SAMITI" in kws_upper
    assert "RED CROSS SOCIETY" in kws_upper
    assert "NPS ACCOUNT FOR DWES" in kws_upper
    assert "GSTN BILL" in kws_upper
    assert "INCOME TAX" in kws_upper
    assert "COMMISSIONER COMMERCIAL TAX" in kws_upper
    assert "MARKFED" in kws_upper
    assert "MPLUN" in kws_upper
    assert "CEDMAP" in kws_upper
    assert "MPRDC" in kws_upper


def test_reset_exclusion_keywords(tmp_path, monkeypatch):
    """Verify reset_exclusion_keywords restores audit defaults in isolated settings file."""
    tmp_settings = tmp_path / "settings_pro.json"
    orig_sf = settings_manager.SETTINGS_FILE
    monkeypatch.setattr(settings_manager, "SETTINGS_FILE", str(tmp_settings))
    try:
        settings_manager.load_settings()
        api = DummyAPI()
        audit = AuditService(api)
        res = audit.reset_exclusion_keywords()
        assert "error" not in res
        assert res.get("enabled") is True
        assert res.get("count", 0) >= 200
        assert "MPMKVVCL" in res.get("keywords", [])
    finally:
        settings_manager.SETTINGS_FILE = orig_sf
        settings_manager.load_settings()


def test_exclusion_filtering_and_false_positive_protection():
    """
    Verify that institutional entities are excluded while private individuals
    with shared root words (e.g. Mukesh Nigam, Kalyan Singh, Vikas Sharma) are NOT excluded.
    """
    test_data = [
        # Institutional payees — MUST be excluded (original + Tier A statewide corpus)
        {"Party_Name": "AO CITY CIRCLE MP M K V V CO LTD GWALIOR", "Account_Number": "ACC_1001", "Amount_Paid": 50000},
        {"Party_Name": "REGIONAL ACCT OFFICER JC MPPKVV CO LTD JABALPUR", "Account_Number": "ACC_1002", "Amount_Paid": 75000},
        {"Party_Name": "ACCOUNT OFFICER CASH BSNL BALAGHAT", "Account_Number": "ACC_1003", "Amount_Paid": 12000},
        {"Party_Name": "NAGAR NIGAM BHOPAL", "Account_Number": "ACC_1004", "Amount_Paid": 150000},
        {"Party_Name": "NPS ACCOUNT FOR DWES DIRECTOR DOPPFI BHOPAL", "Account_Number": "ACC_1005", "Amount_Paid": 300000},
        {"Party_Name": "ROGI KALYAN SAMITI DISTRICT HOSPITAL SEHORE", "Account_Number": "ACC_1006", "Amount_Paid": 40000},
        {"Party_Name": "SACHIV MP BHAVAN AND ANYA SANIRMAN KARMAKAR MANDAL", "Account_Number": "ACC_1007", "Amount_Paid": 500000},
        {"Party_Name": "NHM 15 TH FINANCE COMMISSION", "Account_Number": "ACC_1008", "Amount_Paid": 900000},
        {"Party_Name": "DEAN CIMS SWASHASHI", "Account_Number": "ACC_1009", "Amount_Paid": 400000},
        {"Party_Name": "MAHAMAYA SHG BADARA", "Account_Number": "ACC_1010", "Amount_Paid": 25000},
        {"Party_Name": "VAN SURKSHA SAMITI MORGHAT", "Account_Number": "ACC_1011", "Amount_Paid": 60000},
        {"Party_Name": "SARPANCH GRAM PANCHAYAT PALADAUN", "Account_Number": "ACC_1012", "Amount_Paid": 45000},
        {"Party_Name": "PRESIDENT SECRETARY JANBHAGIDARI SAMITI", "Account_Number": "ACC_1013", "Amount_Paid": 85000},

        # Legitimate individual beneficiaries & commercial vendors (Tier B stays out of global exclusions!) — MUST NOT be excluded!
        {"Party_Name": "MUKESH NIGAM", "Account_Number": "ACC_2001", "Amount_Paid": 25000},
        {"Party_Name": "SANJEEV NIGAM", "Account_Number": "ACC_2002", "Amount_Paid": 30000},
        {"Party_Name": "KALYAN SINGH", "Account_Number": "ACC_2003", "Amount_Paid": 18000},
        {"Party_Name": "KALYAN SINGH JATAV", "Account_Number": "ACC_2004", "Amount_Paid": 22000},
        {"Party_Name": "VIKAS SHARMA", "Account_Number": "ACC_2005", "Amount_Paid": 35000},
        {"Party_Name": "VIKASH YADAV", "Account_Number": "ACC_2006", "Amount_Paid": 27000},
        {"Party_Name": "RAMSEVAK SHARMA", "Account_Number": "ACC_2007", "Amount_Paid": 15000},
        {"Party_Name": "HARSEVAK SINGH", "Account_Number": "ACC_2008", "Amount_Paid": 16000},
        {"Party_Name": "JAL SINGH SIKARWAR", "Account_Number": "ACC_2009", "Amount_Paid": 42000},
        {"Party_Name": "OM KARMKAR", "Account_Number": "ACC_2010", "Amount_Paid": 19000},
        {"Party_Name": "SARPANCH DHURVE", "Account_Number": "ACC_2011", "Amount_Paid": 21000},
        {"Party_Name": "ANUP KUMAR MANDAL", "Account_Number": "ACC_2012", "Amount_Paid": 23000},
        {"Party_Name": "STEPHEN SHARMA", "Account_Number": "ACC_2013", "Amount_Paid": 24000},
        {"Party_Name": "AASTHA BOOK DEPOT CHHINDWARA", "Account_Number": "ACC_2014", "Amount_Paid": 50000},
        {"Party_Name": "PRASAD GAONKAR", "Account_Number": "ACC_2015", "Amount_Paid": 26000},
    ]
    df = pd.DataFrame(test_data)

    filtered_df = merge_logic._apply_global_exclusions(df)

    # All institutional accounts must be excluded
    excluded_accs = {f"ACC_100{i}" if i < 10 else f"ACC_10{i}" for i in range(1, 14)}
    retained_accs = set(filtered_df["Account_Number"].tolist())

    for acc in excluded_accs:
        assert acc not in retained_accs, f"Institutional account {acc} should have been excluded!"

    # All individual accounts must be preserved
    beneficiary_accs = {f"ACC_20{i:02d}" for i in range(1, 16)}
    for acc in beneficiary_accs:
        assert acc in retained_accs, f"Legitimate beneficiary account {acc} was falsely excluded!"


@pytest.fixture(autouse=True)
def _isolate_exclusion_payments_db(tmp_path, monkeypatch):
    """Ensure no test in test_exclusion_keywords touches real POL Analyser/payments.db."""
    import sqlite3
    import merge_logic

    db_path = tmp_path / "payments.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE ddo_payments (Account_Number TEXT, Party_Name TEXT, Amount_Paid REAL)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(merge_logic, "DB_NAME", str(db_path))
    monkeypatch.setattr(merge_logic, "TABLE_NAME", "ddo_payments")
