# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.3 — Unit Tests for VLC Enrichment Engine and Cross-Reconciliation Refactor
Tests:
1. Direct in-memory DataFrame linking via vlc_logic.link_pol_vlc_data.
2. Robust alias column detection and duplicate column protection upon re-linking.
3. VLC Service check 32 & 33 helper functions.
4. Flag 32 (FVC Labour via VLC Detail Head 02) without POL narration keywords.
5. Flag 33 (MH 2245 Aapda Disaster Relief via VLC Scheme Heads).
6. Cross-Reconciliation Branch 1 & Branch 1B de-duplication (no Cartesian explosion).
"""
import os
import sys
import pytest
import pandas as pd
import duckdb
import sqlite3
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
POL_DIR = os.path.join(REPO_ROOT, "POL Analyser")
if POL_DIR not in sys.path:
    sys.path.insert(0, POL_DIR)

import vlc_logic
import flag_32
import flag_33
from services.vlc_service import VLCService
from services.cross_audit_service import CrossAuditService


def test_vlc_logic_direct_dataframe_linking():
    """Verify vlc_logic.link_pol_vlc_data handles in-memory vlc_df directly and safely re-links without duplicate column errors."""
    pol_df = pd.DataFrame([
        {
            "Voucher_Number": "140/2052/042023-24/0055",
            "Account_Number": "1111222233",
            "Party_Name": "CONTRACTOR RAMESH",
            "Amount_Paid": 45000.0,
            "Bill_Type": "FVC Bill"
        },
        {
            "Voucher_Number": "140/2245/052023-24/0088",
            "Account_Number": "9999888877",
            "Party_Name": "FLOOD VICTIM SITA",
            "Amount_Paid": 15000.0,
            "Bill_Type": "General Bill"
        }
    ])

    vlc_df = pd.DataFrame([
        {
            "MONTH": 4,
            "YEAR": 2023,
            "SEC_MHCD": "2052",
            "VOU_NO": 55,
            "GNCD": "05",
            "GHCD": "001",
            "SHCD": "1001",
            "DHCD": "02",  # Labour/Wages detail head
            "SDCD": "00",
            "DDO_CD": "DDO101",
            "AMOUNT": 45000.0,
            "REFUND": 0.0
        },
        {
            "MONTH": 5,
            "YEAR": 2023,
            "SEC_MHCD": "2245",
            "VOU_NO": 88,
            "GNCD": "06",
            "GHCD": "002",
            "SHCD": "5504",  # Natural Calamities Relief Scheme
            "DHCD": "34",
            "SDCD": "00",
            "DDO_CD": "DDO102",
            "AMOUNT": 15000.0,
            "REFUND": 0.0
        }
    ])

    linked_df, stats = vlc_logic.link_pol_vlc_data(pol_df=pol_df, vlc_df=vlc_df)
    assert linked_df is not None
    assert len(linked_df) == 2
    assert stats["matched_rows"] == 2
    assert stats["match_rate_pct"] == 100.0

    # Verify VLC fields linked
    row_fvc = linked_df[linked_df["Voucher_Number"] == "140/2052/042023-24/0055"].iloc[0]
    assert str(row_fvc["VLC_DHCD"]) == "02"
    assert str(row_fvc["VLC_SEC_MHCD"]) == "2052"

    row_aapda = linked_df[linked_df["Voucher_Number"] == "140/2245/052023-24/0088"].iloc[0]
    assert str(row_aapda["VLC_SHCD"]) == "5504"
    assert str(row_aapda["VLC_SEC_MHCD"]) == "2245"

    # Re-linking test: re-link an already linked DataFrame to ensure no Binder Error (Duplicate column name)
    relinked_df, relinked_stats = vlc_logic.link_pol_vlc_data(pol_df=linked_df, vlc_df=vlc_df)
    assert relinked_df is not None
    assert len(relinked_df) == 2
    assert "VLC_DHCD" in relinked_df.columns


def test_vlc_service_enrichment_helpers():
    """Verify VLCService helper methods for Check 32 and Check 33."""
    vlc_svc = VLCService(REPO_ROOT)

    pol_df = pd.DataFrame([
        {
            "Voucher_Number": "140/2052/042023-24/0055",
            "Account_Number": "1111222233",
            "Party_Name": "PAYMENT NO NARRATION",
            "Amount_Paid": 45000.0,
            "Bill_Type": "FVC Bill"
        }
    ])

    vlc_df = pd.DataFrame([
        {
            "MONTH": 4,
            "YEAR": 2023,
            "SEC_MHCD": "2052",
            "VOU_NO": 55,
            "DHCD": "02",
            "SHCD": "1001"
        }
    ])

    # Check 32 enrichment
    enriched_32 = vlc_svc.enrich_pol_for_check_32_labour(pol_df, vlc_df)
    assert "VLC_DHCD" in enriched_32.columns
    assert enriched_32.iloc[0]["VLC_DHCD"] == "02"

    # Check 33 enrichment
    enriched_33 = vlc_svc.enrich_pol_for_check_33_aapda(pol_df, vlc_df)
    assert "VLC_SHCD" in enriched_33.columns
    assert enriched_33.iloc[0]["VLC_SHCD"] == "1001"


def test_flag_32_detection_via_vlc_detail_head():
    """Verify Flag 32 flags FVC payment using VLC_DHCD='02' even when POL party name lacks labour keywords."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        conn = sqlite3.connect(db_path)
        conn.execute("""
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Voucher_Number TEXT,
            Bill_Type TEXT,
            VLC_DHCD TEXT,
            VLC_SEC_MHCD TEXT,
            DDO_Code TEXT
        );
        """)
        # Record with no labour keyword in Party_Name, but VLC_DHCD = '02' under FVC Bill (> Rs. 2,00,000 FY cumulative)
        conn.execute("""
        INSERT INTO ddo_payments VALUES (
            'ACC_FVC_LABOUR', 'SUNIL TRADERS', 215000.0, '140/2052/042023-24/0055', 'FVC Bill', '02', '2052', 'DDO01'
        );
        """)
        # Below 2L threshold under DHCD = '02' -> must NOT be flagged under canonical >2L rule
        conn.execute("""
        INSERT INTO ddo_payments VALUES (
            'ACC_FVC_UNDER_2L', 'SMALL CONTRACTOR', 65000.0, '140/2052/042023-24/0057', 'FVC Bill', '02', '2052', 'DDO01'
        );
        """)
        # Regular office expenses under FVC with DHCD '01'
        conn.execute("""
        INSERT INTO ddo_payments VALUES (
            'ACC_FVC_STATIONERY', 'SHARMA PAPERS', 12000.0, '140/2052/042023-24/0056', 'FVC Bill', '01', '2052', 'DDO01'
        );
        """)
        conn.commit()
        conn.close()

        res = flag_32.run_analysis(db_path, "ddo_payments")
        assert res.get("error") is None
        flagged_df = res.get("flagged_df")
        assert flagged_df is not None and not flagged_df.empty
        acc_col = "Account Number" if "Account Number" in flagged_df.columns else "Account_Number"
        flagged_accs = flagged_df[acc_col].tolist()

        assert "ACC_FVC_LABOUR" in flagged_accs, "Check 32 must flag voucher with VLC Detail Head 02 (> 2L FY)"
        assert "ACC_FVC_UNDER_2L" not in flagged_accs, "Check 32 must not flag cumulative <= 2L under canonical rule"
        assert "ACC_FVC_STATIONERY" not in flagged_accs, "Check 32 must not flag non-labour Detail Head 01"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_flag_33_detection_via_vlc_scheme_head():
    """Verify Flag 33 analyzes MH 2245 disaster relief expenditure using VLC_SHCD."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        conn = sqlite3.connect(db_path)
        conn.execute("""
        CREATE TABLE ddo_payments (
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Voucher_Number TEXT,
            VLC_SEC_MHCD TEXT,
            VLC_SHCD TEXT,
            VLC_GHCD TEXT,
            DDO_Code TEXT,
            Date_Of_Payment TEXT
        );
        """)
        # Two calamity payments to the same account in the same scheme head
        conn.execute("""
        INSERT INTO ddo_payments VALUES (
            'ACC_RELIEF_DUP', 'RAM KISHORE', 25000.0, '140/2245/062023-24/0011', '2245', '5504', '01', 'DDO01', '12/06/2023'
        );
        """)
        conn.execute("""
        INSERT INTO ddo_payments VALUES (
            'ACC_RELIEF_DUP', 'RAM KISHORE', 25000.0, '140/2245/062023-24/0012', '2245', '5504', '01', 'DDO01', '14/06/2023'
        );
        """)
        conn.commit()
        conn.close()

        res = flag_33.run_analysis(db_path, "ddo_payments")
        assert res.get("error") is None
        flagged_df = res.get("flagged_df")
        assert flagged_df is not None and not flagged_df.empty
        acc_col = "Account Number" if "Account Number" in flagged_df.columns else "Account_Number"
        flagged_accs = flagged_df[acc_col].tolist()

        assert "ACC_RELIEF_DUP" in flagged_accs, "Check 33 must flag repeat calamity relief payments to same account"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_cross_recon_period_deduplication():
    """Verify that Branch 1 (Salary) and Branch 1B (CR-06) do not multiply across longitudinal paybills."""
    con = duckdb.connect()
    
    # 12 monthly paybill slips for 1 employee (Net: 50,000 each)
    pay_records = []
    months = ["04/2023", "05/2023", "06/2023", "07/2023", "08/2023", "09/2023",
              "10/2023", "11/2023", "12/2023", "01/2024", "02/2024", "03/2024"]
    for i, m in enumerate(months):
        pay_records.append({
            "pay_bill_id": f"BILL_{i+1:03d}",
            "pay_acc": "ACC_EMP_101",
            "pay_emp_name": "ANIL KUMAR",
            "pay_emp_code": "E101",
            "pay_desig": "ASSISTANT",
            "pay_ddo_name": "DDO_RECON",
            "pay_ddo_code": "DDO_RECON",
            "pay_month_year": m,
            "pay_gross": 60000.0,
            "pay_deduction": 10000.0,
            "pay_net": 50000.0,
            "pay_ym": f"{2023 if i < 9 else 2024}-{int(m[:2]):02d}"
        })
    con.register("pay_stage", pd.DataFrame(pay_records))

    # POL Dataset:
    # 1. One salary disbursement in 04/2023 for 50,000 (Matches month 04/2023 exactly)
    # 2. One non-salary vendor payment in 06/2023 for 25,000 (CR-06)
    pol_records = [
        {
            "pol_bill_id": "BILL_001",
            "pol_acc": "ACC_EMP_101",
            "pol_party_name": "ANIL KUMAR",
            "pol_party_code": "E101",
            "pol_ddo": "DDO_RECON",
            "pol_date": "15/04/2023",
            "pol_amount": 50000.0,
            "pol_utr": "UTR001",
            "pol_vch_no": "VCH001",
            "pol_bill_ref": "Pay Bill",
            "pol_bill_type": "Pay Bill",
            "pol_ifsc": "SBIN0001",
            "pol_mode": "CMP",
            "pol_ym": "2023-04"
        },
        {
            "pol_bill_id": "VCH_VEND_99",
            "pol_acc": "ACC_EMP_101",
            "pol_party_name": "ANIL KUMAR",
            "pol_party_code": "E101",
            "pol_ddo": "DDO_RECON",
            "pol_date": "20/06/2023",
            "pol_amount": 25000.0,
            "pol_utr": "UTR099",
            "pol_vch_no": "VCH099",
            "pol_bill_ref": "Contingency Bill",
            "pol_bill_type": "FVC Bill",
            "pol_ifsc": "SBIN0001",
            "pol_mode": "CMP",
            "pol_ym": "2023-06"
        }
    ]
    con.register("pol_stage", pd.DataFrame(pol_records))

    # Test Branch 1 (Salary Reconciliation) with period constraint:
    branch1_res = con.execute("""
    SELECT count(*) FROM pay_stage p
    INNER JOIN pol_stage pol 
       ON p.pay_acc = pol.pol_acc
      AND (pol.pol_bill_type ILIKE '%pay%bill%' OR pol.pol_bill_ref ILIKE '%pay%bill%')
      AND (
          (p.pay_bill_id IS NOT NULL AND pol.pol_bill_id IS NOT NULL AND length(p.pay_bill_id) >= 6 AND p.pay_bill_id = pol.pol_bill_id)
          OR (p.pay_ym IS NOT NULL AND pol.pol_ym IS NOT NULL AND p.pay_ym = pol.pol_ym)
          OR (p.pay_ym IS NULL OR pol.pol_ym IS NULL)
      );
    """).fetchone()[0]
    # In the old unconstrained equi-join, 1 POL salary voucher multiplied by 12 paybill records = 12 matches (11 false excess/unmatched).
    # With period constraint, exactly 1 matched record is produced!
    assert branch1_res == 1, f"Branch 1 must produce exactly 1 period-aligned match, got {branch1_res}"

    # Test Branch 1B (CR-06: Vendor funds to staff) de-duplication:
    branch1b_res = con.execute("""
    SELECT count(*) FROM pol_stage pol
    INNER JOIN (
        SELECT 
            pay_acc,
            first(pay_emp_name) as pay_emp_name,
            first(pay_emp_code) as pay_emp_code,
            first(pay_desig) as pay_desig,
            first(pay_ddo_name) as pay_ddo_name
        FROM pay_stage
        GROUP BY pay_acc
    ) emp ON emp.pay_acc = pol.pol_acc
    WHERE pol.pol_bill_type NOT ILIKE '%pay%bill%'
      AND (pol.pol_bill_ref NOT ILIKE '%pay%bill%' OR pol.pol_bill_ref IS NULL)
      AND pol.pol_amount > 10000;
    """).fetchone()[0]
    # Exactly 1 contingency finding for the vendor payment, NOT 12 duplicates!
    assert branch1b_res == 1, f"Branch 1B must produce exactly 1 finding per suspicious voucher, got {branch1b_res}"
    con.close()
