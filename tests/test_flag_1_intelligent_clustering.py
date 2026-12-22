# -*- coding: utf-8 -*-
"""
Unit and integration tests for Flag 1: Single Account, Multiple Beneficiaries.
Tests 4-tier semantic name matching, bilingual Hindi Devanagari normalization,
clerical typo tolerance, false-positive elimination, representative cluster summary rows,
and priority sorting (maximum difference first).
"""

import os
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
import tempfile
import sqlite3
import pandas as pd
import pytest

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "POL Analyser"))
import indic_name_normalizer
import flag_1


def test_name_comparator_same_person():
    """Verify that alias, abbreviation, order, and typo variants resolve to the SAME person."""
    same_person_pairs = [
        # Initials & abbreviations
        ("Nitin Kumar Arya", "N K Arya"),
        ("Nitin Kumar Arya", "NK Arya"),
        ("Nitin Kumar Arya", "Nitin Arya"),
        # Token permutations
        ("Nitin Kumar Arya", "Arya Nitin"),
        ("Nitin Kumar Arya", "Arya Nitin Kumar"),
        ("Nitin Arya", "Arya Nitin"),
        # Clerical typos & misspellings
        ("Nitin Arya", "Nitn Arya"),
        ("Nitin Arya", "Nitiin Arya"),
        ("Nitin Arya", "Netin Arya"),
        ("Nitin Arya", "Nitin Ary"),
        ("Nitin Kumar Arya", "Nitin Kumaar"),
    ]

    for n1, n2 in same_person_pairs:
        is_same, score, reason = indic_name_normalizer.are_names_same_person(n1, n2)
        assert is_same is True, f"Expected '{n1}' and '{n2}' to match as same person! Got score={score}, reason={reason}"
        assert score >= 85.0


def test_name_comparator_different_persons():
    """Verify that genuinely distinct individuals are recognized as CONFLICTS."""
    different_person_pairs = [
        ("Nitin Kumar Arya", "Ajay Arya"),       # Conflicting first name
        ("Nitin Kumar Arya", "Ajay Kumar"),      # Conflicting first name
        ("Nitin Kumar Arya", "Nitin Sharma"),    # Conflicting surname
        ("Nitin Kumar Arya", "Harsha Arya"),     # Conflicting first name
        ("Nitin Kumar Arya", "Sachin Bansal"),   # Disjoint identity
        ("Nitin Kumar Arya", "Pawan Sharma"),    # Disjoint identity
        ("Nitin Kumar Arya", "Pawan Kumar Arya"),# Conflicting first name (Nitin vs Pawan)
    ]

    for n1, n2 in different_person_pairs:
        is_same, score, reason = indic_name_normalizer.are_names_same_person(n1, n2)
        assert is_same is False, f"Expected '{n1}' and '{n2}' to be DIFFERENT persons! Got score={score}, reason={reason}"
        assert score < 60.0


def test_bilingual_hindi_devanagari_resolution():
    """Verify that Hindi Devanagari and English cross-script matches work seamlessly."""
    bilingual_same = [
        ("Nitin Arya", "नितिन आर्य"),
        ("Nitin Kumar Arya", "नितिन कुमार आर्य"),
        ("N K Arya", "नितिन कुमार आर्य"),
        ("Arya Nitin", "नितिन आर्य"),
        ("Pawan Sharma", "पवन शर्मा"),
        ("Ajay Arya", "अजय आर्य"),
        ("श्री नितिन आर्य", "Nitin Arya"),
        ("डॉ. नितिन आर्य", "Dr. Nitin Arya"),
    ]

    for eng, hin in bilingual_same:
        is_same, score, reason = indic_name_normalizer.are_names_same_person(eng, hin)
        assert is_same is True, f"Expected bilingual match for '{eng}' vs '{hin}'! Got score={score}, reason={reason}"

    bilingual_diff = [
        ("Nitin Arya", "अजय आर्य"),
        ("Pawan Sharma", "नितिन आर्य"),
    ]

    for eng, hin in bilingual_diff:
        is_same, score, reason = indic_name_normalizer.are_names_same_person(eng, hin)
        assert is_same is False, f"Expected bilingual CONFLICT for '{eng}' vs '{hin}'! Got score={score}, reason={reason}"


def test_flag_1_full_pipeline_summary_and_detail():
    """
    Simulates real database with:
    1. Account 1: 50 transactions (46 Nitin Kumar Arya / aliases + 2 Pawan Sharma + 2 Pawan Kumar Arya)
       -> Flagged with 3 representative summary rows, 50 detail rows.
    2. Account 2: 15 transactions (all Nitin Kumar Arya / aliases / Hindi)
       -> MUST NOT BE FLAGGED! (Zero false positives)
    3. Account 3: 2 transactions (Sachin Bansal vs Nitin Kumar Arya)
       -> Flagged with 2 representative summary rows.
    """
    rows = []

    # Account 1: 50 transactions
    for i in range(40):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "Nitin Kumar Arya", "Amount_Paid": 1000.0, "Date_of_Payment": "01/04/2021", "Voucher_Number": f"V1_{i}"})
    for i in range(4):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "N K Arya", "Amount_Paid": 1000.0, "Date_of_Payment": "02/04/2021", "Voucher_Number": f"V2_{i}"})
    for i in range(1):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "NK ARYA", "Amount_Paid": 1000.0, "Date_of_Payment": "03/04/2021", "Voucher_Number": "V3"})
    for i in range(1):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "Nitin Arya", "Amount_Paid": 1000.0, "Date_of_Payment": "04/04/2021", "Voucher_Number": "V4"})
    for i in range(2):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "Pawan Sharma", "Amount_Paid": 5000.0, "Date_of_Payment": "05/04/2021", "Voucher_Number": f"V5_{i}"})
    for i in range(2):
        rows.append({"Account_Number": "ACC_MULTI_1", "Party_Name": "Pawan Kumar Arya", "Amount_Paid": 3000.0, "Date_of_Payment": "06/04/2021", "Voucher_Number": f"V6_{i}"})

    # Account 2: 15 transactions (Aliases only - should NOT be flagged)
    for i in range(5):
        rows.append({"Account_Number": "ACC_ALIASES_ONLY", "Party_Name": "Nitin Kumar Arya", "Amount_Paid": 2000.0, "Date_of_Payment": "10/04/2021", "Voucher_Number": f"V_A{i}"})
    for i in range(4):
        rows.append({"Account_Number": "ACC_ALIASES_ONLY", "Party_Name": "N K Arya", "Amount_Paid": 2000.0, "Date_of_Payment": "11/04/2021", "Voucher_Number": f"V_B{i}"})
    for i in range(3):
        rows.append({"Account_Number": "ACC_ALIASES_ONLY", "Party_Name": "Arya Nitin", "Amount_Paid": 2000.0, "Date_of_Payment": "12/04/2021", "Voucher_Number": f"V_C{i}"})
    for i in range(3):
        rows.append({"Account_Number": "ACC_ALIASES_ONLY", "Party_Name": "नितिन आर्य", "Amount_Paid": 2000.0, "Date_of_Payment": "13/04/2021", "Voucher_Number": f"V_D{i}"})

    # Account 3: 2 transactions (Sachin Bansal vs Nitin Kumar Arya)
    rows.append({"Account_Number": "ACC_SACHIN", "Party_Name": "Sachin Bansal", "Amount_Paid": 25000.0, "Date_of_Payment": "20/04/2021", "Voucher_Number": "V_S1"})
    rows.append({"Account_Number": "ACC_SACHIN", "Party_Name": "Nitin Kumar Arya", "Amount_Paid": 25000.0, "Date_of_Payment": "21/04/2021", "Voucher_Number": "V_S2"})

    df = pd.DataFrame(rows)
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "test_f1_pipeline.db")
    conn = sqlite3.connect(db_path)
    df.to_sql("ddo_payments", conn, index=False)
    conn.close()

    res = flag_1.run_analysis(db_path, "ddo_payments")

    try:
        os.remove(db_path)
        os.rmdir(temp_dir)
    except Exception:
        pass

    assert res.get("error") is None, f"Analysis failed: {res.get('error')}"

    sum_df = res["flagged_df"]
    det_df = res["detail_df"]

    # 1. Zero False Positives
    flagged_accs = set(sum_df["Account_Number"].unique())
    assert "ACC_ALIASES_ONLY" not in flagged_accs, "False positive detected: ACC_ALIASES_ONLY was falsely flagged!"
    assert "ACC_MULTI_1" in flagged_accs
    assert "ACC_SACHIN" in flagged_accs

    # 2. Check 1 representative transaction per distinct name entry type under the account group
    acc1_rows = sum_df[sum_df["Account_Number"] == "ACC_MULTI_1"]
    assert len(acc1_rows) == 6, f"Expected 6 distinct name entries for ACC_MULTI_1, got {len(acc1_rows)}"

    # Maximum difference first: Top row of ACC_MULTI_1 is Pawan Sharma (100.0% deviation)
    top_entry = acc1_rows.iloc[0]
    assert top_entry["Party_Name"] == "Pawan Sharma"
    assert top_entry["Deviation"] == 100.0
    assert "Doubtful Conflict" in top_entry["Beneficiary_Cluster"]

    # Pawan Kumar Arya has >50% deviation (~63.3%)
    pawan_k = acc1_rows[acc1_rows["Party_Name"] == "Pawan Kumar Arya"].iloc[0]
    assert pawan_k["Deviation"] > 50.0
    assert "Doubtful Conflict" in pawan_k["Beneficiary_Cluster"]

    # Primary entry (Nitin Kumar Arya) has 0.0% deviation, 40 transactions, and 40000 total
    primary_entry = acc1_rows[acc1_rows["Party_Name"] == "Nitin Kumar Arya"].iloc[0]
    assert primary_entry["Tx_Count"] == 40
    assert primary_entry["Amount_Paid"] == 1000.0
    assert primary_entry["Name_Total_Amount"] == 40000.0
    assert primary_entry["Deviation"] == 0.0
    assert "Primary Beneficiary" in primary_entry["Beneficiary_Cluster"]

    # Legitimate alias variations have 0.0% deviation (same person)
    nk_entry = acc1_rows[acc1_rows["Party_Name"] == "N K Arya"].iloc[0]
    assert nk_entry["Deviation"] == 0.0
    assert "Primary Beneficiary" in nk_entry["Beneficiary_Cluster"]

    # 3. Detail view has all 52 flagged transactions (50 from ACC_MULTI_1 + 2 from ACC_SACHIN)
    assert len(det_df) == 52
    assert "Beneficiary_Cluster" in det_df.columns

    # 4. Sorting: Maximum difference first across all flagged cases
    assert sum_df["Deviation"].iloc[0] >= sum_df["Deviation"].iloc[-1]
    assert sum_df["Deviation"].iloc[0] == 100.0
    print("\n✓ All Flag 1 intelligent clustering and pipeline tests passed successfully!")


def test_enhanced_guide_rules_relations_designations_portal_and_joint_guards():
    """
    Verify refined audit-safe rules derived from account_beneficiary_cleaning_logic_python_guide.md:
    - S/O, W/O, D/O, C/O, Pita relation variants resolve cleanly without swallowing conflicting guardians.
    - Occupational designation suffixes (SWEEPER, PEON, CHOWKIDAR, etc.) do not trigger false positives.
    - Portal Hindi->English auto-translations (EARNING LION <-> KAMTA SINGH, FLOWER SINGER <-> PHOOL SINGH,
      HAPPINESS RED <-> SUKHLAL, VICTORY <-> VIJAY, BORDER <-> SEEMA) resolve without suppressing real conflicts.
    - Short-stem orthographic variants (VERMA/VARMA, AHIRWAR/AHIRVAR, KEWAT/KEVATA) match cleanly.
    - Joint payee entries ('RAMESH & SURESH' vs 'RAMESH') are retained as conflicts, not collapsed.
    """
    same_pairs = [
        ("RAM GOPAL VERMA", "RAMGOPAL SO PALTU CHAMAR"),
        ("RAM GOPAL VERMA", "RAM GOPAL S/O PALTU"),
        ("रमेश वर्मा", "RAMESH VERMA"),
        ("RAMESH VARMA", "RAMESH VERMA"),
        ("SURESH AHIRVAR", "SURESH AHIRWAR"),
        ("RAMLAL", "RAMLAL SWEEPER"),
        ("MOHAN", "MOHAN CHOWKIDAR"),
        ("MO SHABBIR", "MOHAMMAD SHABBIR"),
        ("KAMTA SINGH", "EARNING LION"),
        ("PHOOL SINGH", "FLOWER SINGER"),
        ("SUKHLAL", "HAPPINESS RED"),
        ("VIJAY KUMAR", "VICTORY KUMAR"),
        ("SEEMA SHARMA", "BORDER SHARMA"),
        ("SHARMA & BROTHERS", "SHARMA BROTHERS"),
        ("RAMESH & SURESH", "SURESH AND RAMESH"),
    ]
    for a, b in same_pairs:
        ok, score, reason = indic_name_normalizer.are_names_same_person(a, b)
        assert ok is True, f"Expected SAME person for '{a}' vs '{b}', got score={score}, reason={reason}"

    conflict_pairs = [
        ("RAMESH S/O MOHAN", "RAMESH S/O DINESH"),
        ("RAMESH S/O MAHESH", "RAMESH S/O SURESH PRAJAPATI"),
        ("AJAY S/O MOHAN", "VIJAY S/O MOHAN"),
        ("RAMESH", "RAMESH & SURESH"),
        ("RAMESH & SURESH", "RAMESH & MAHESH"),
        ("EARNING LION", "VIJAY KUMAR"),
        ("RAMLAL DRIVER", "SURESH DRIVER"),
        ("TIWARI RAMESH", "MISHRA RAMESH"),
    ]
    for a, b in conflict_pairs:
        ok, score, reason = indic_name_normalizer.are_names_same_person(a, b)
        assert ok is False, f"Expected CONFLICT for '{a}' vs '{b}', got score={score}, reason={reason}"


def test_flag_1_enhanced_pipeline_integration(tmp_path):
    """End-to-end SQLite+DuckDB Flag 1 test for relation, portal translation, designation, and joint conflicts."""
    db_path = str(tmp_path / "test_f1_enhanced.db")
    conn = sqlite3.connect(db_path)
    pd.DataFrame([
        # Same person via S/O + designation -> MUST NOT flag
        {"Account_Number": "ACC_CLEAN_REL", "Party_Name": "RAM GOPAL VERMA", "Amount_Paid": 1000.0, "Date_of_Payment": "01/04/2025", "Voucher_Number": "V1"},
        {"Account_Number": "ACC_CLEAN_REL", "Party_Name": "RAMGOPAL SO PALTU", "Amount_Paid": 1200.0, "Date_of_Payment": "02/04/2025", "Voucher_Number": "V2"},
        {"Account_Number": "ACC_CLEAN_REL", "Party_Name": "RAM GOPAL PEON", "Amount_Paid": 1200.0, "Date_of_Payment": "03/04/2025", "Voucher_Number": "V3"},
        # Same person via Portal Auto-Translation + Hindi Verma/Varma -> MUST NOT flag
        {"Account_Number": "ACC_CLEAN_TR", "Party_Name": "KAMTA SINGH", "Amount_Paid": 2000.0, "Date_of_Payment": "01/04/2025", "Voucher_Number": "V4"},
        {"Account_Number": "ACC_CLEAN_TR", "Party_Name": "EARNING LION", "Amount_Paid": 2000.0, "Date_of_Payment": "02/04/2025", "Voucher_Number": "V5"},
        # Conflicting father names -> MUST flag
        {"Account_Number": "ACC_DIFF_FATHER", "Party_Name": "RAMESH S/O MOHAN", "Amount_Paid": 5000.0, "Date_of_Payment": "01/04/2025", "Voucher_Number": "V6"},
        {"Account_Number": "ACC_DIFF_FATHER", "Party_Name": "RAMESH S/O DINESH", "Amount_Paid": 5000.0, "Date_of_Payment": "02/04/2025", "Voucher_Number": "V7"},
        # Joint vs single beneficiary -> MUST flag
        {"Account_Number": "ACC_JOINT_CONFLICT", "Party_Name": "SURESH KUMAR", "Amount_Paid": 3000.0, "Date_of_Payment": "01/04/2025", "Voucher_Number": "V8"},
        {"Account_Number": "ACC_JOINT_CONFLICT", "Party_Name": "SURESH KUMAR & MAHESH KUMAR", "Amount_Paid": 3500.0, "Date_of_Payment": "02/04/2025", "Voucher_Number": "V9"},
    ]).to_sql("ddo_payments", conn, index=False)
    conn.close()

    indic_name_normalizer.clear_name_cache()
    res = flag_1.run_analysis(db_path, "ddo_payments")
    assert res.get("error") is None
    flagged_accs = set(res["flagged_df"]["Account_Number"].unique())
    assert "ACC_CLEAN_REL" not in flagged_accs
    assert "ACC_CLEAN_TR" not in flagged_accs
    assert "ACC_DIFF_FATHER" in flagged_accs
    assert "ACC_JOINT_CONFLICT" in flagged_accs


def test_chi_real_world_name_variants_and_treasury_memo_curation():
    """
    Verify Chhindwara POL real-world patterns and Final Treasury Memo sheet triage:
    - Glued honorifics, glued initials, CamelCase, middle-filler differences, and phonetic pairs resolve.
    - Statutory/Govt entities and single-firm spelling/branch variants route to Review.
    - Genuine distinct beneficiaries (Salary/Pay P1 vs Same-first-name/Family/Proprietor P2)
      populate Final Treasury Memo with clean Draft_Audit_Observation remarks.
    """
    chi_same_pairs = [
        ("SMTASHA BHALAVI", "ASHA BHALAVI"),
        ("RAMESHWAR PRASAD RAJPOOT", "RAMESHWAR SINGH RAJPUT"),
        ("RAJENDRA PRASAD SONI", "rpsoni"),
        ("NANDLAL WATRI", "NLBatri Teacher"),
        ("RAMDAS UIKEY", "RBUIKEY"),
        ("DAMODAR SINDRAM", "DEMODER SINDRAM"),
        ("Aasiya Begam", "AYSHIA BEGUM"),
        ("Line Wankhede", "REKHA WANKHADE"),
        ("SABIR FAROOQUI", "SABIR FARUKI"),
        ("UMA KHUSHRAM", "Uama Kusram"),
        ("NARAYANPRASAD KUMRE", "NARAYAN KUMARE"),
        ("B G Construction Chhindwara", "B G CONSTRUCTION CWA"),
        ("MAHENDRASAHU", "MAHENDRA KUMAR SAHU"),
        ("DINESHKUMAR UIKEY", "DINESH"),
        ("FAKIR CHAND PAHADE", "FCPAHDE ASTTEACHAR"),
        ("SHRISUMARLAL", "Sumar lal Bharti"),
    ]
    indic_name_normalizer.clear_name_cache()
    for a, b in chi_same_pairs:
        ok, score, reason = indic_name_normalizer.are_names_same_person(a, b)
        assert ok is True, f"Expected SAME person for '{a}' vs '{b}', got score={score}, reason={reason}"
    assert indic_name_normalizer.are_names_same_person("DINESHKUMAR UIKEY", "DINESH SHARMA")[0] is False

    summary_df = pd.DataFrame([
        # P1 Salary cross-individual -> must appear first in Final Treasury Memo
        {"Account_Number": "ACC_P1_SAL", "IFSC_Code": "SBIN0001", "Party_Name": "MAHENDRA KUMAR CHOURASIA", "Tx_Count": 10, "Name_Total_Amount": 500000.0, "Total_Account_Disbursed": 620000.0, "Bill_Type": "Pay Bill", "Major_Head": "2202", "DDO_Code": "701902001", "DDO_Name": "BEO", "Voucher_Number": "V1"},
        {"Account_Number": "ACC_P1_SAL", "IFSC_Code": "SBIN0001", "Party_Name": "MUKESH SINGOTIYA", "Tx_Count": 2, "Name_Total_Amount": 120000.0, "Total_Account_Disbursed": 620000.0, "Bill_Type": "FVC Bill", "Major_Head": "2202", "DDO_Code": "701902001", "DDO_Name": "BEO", "Voucher_Number": "V2"},
        # P2 Same First Name, different surname (possible marriage/maiden surname change)
        {"Account_Number": "ACC_P2_FN", "IFSC_Code": "SBIN0002", "Party_Name": "OJASVI SHARMA", "Tx_Count": 5, "Name_Total_Amount": 300000.0, "Total_Account_Disbursed": 450000.0, "Bill_Type": "Pay Bill", "Major_Head": "2202", "DDO_Code": "701902002", "DDO_Name": "DEO", "Voucher_Number": "V3"},
        {"Account_Number": "ACC_P2_FN", "IFSC_Code": "SBIN0002", "Party_Name": "OJASVI KALE", "Tx_Count": 3, "Name_Total_Amount": 150000.0, "Total_Account_Disbursed": 450000.0, "Bill_Type": "Pay Bill", "Major_Head": "2202", "DDO_Code": "701902002", "DDO_Name": "DEO", "Voucher_Number": "V4"},
        # Govt Board -> must go to Institutional & Firm Review (NOT Final Treasury Memo)
        {"Account_Number": "ACC_GOVT", "IFSC_Code": "PUNB0130", "Party_Name": "SACHIV MP BHAVAN AND ANYA SANIRMAN KARMAKAR MANDAL", "Tx_Count": 4, "Name_Total_Amount": 1000000.0, "Total_Account_Disbursed": 1500000.0, "Bill_Type": "WorkID", "Major_Head": "8443", "DDO_Code": "701902001", "DDO_Name": "PWD", "Voucher_Number": "V5"},
        {"Account_Number": "ACC_GOVT", "IFSC_Code": "PUNB0130", "Party_Name": "Secr MP Build n Other co construction labour", "Tx_Count": 6, "Name_Total_Amount": 500000.0, "Total_Account_Disbursed": 1500000.0, "Bill_Type": "WorkID", "Major_Head": "8443", "DDO_Code": "701902001", "DDO_Name": "PWD", "Voucher_Number": "V6"},
        # Single Commercial Firm CamelCase/location variant -> must go to Institutional & Firm Review
        {"Account_Number": "ACC_FIRM", "IFSC_Code": "SBIN0003", "Party_Name": "SHRI KRISHNA TRADERS", "Tx_Count": 8, "Name_Total_Amount": 400000.0, "Total_Account_Disbursed": 500000.0, "Bill_Type": "WorkID", "Major_Head": "2210", "DDO_Code": "701903001", "DDO_Name": "PWD", "Voucher_Number": "V7"},
        {"Account_Number": "ACC_FIRM", "IFSC_Code": "SBIN0003", "Party_Name": "KrishnaTraders Mohgoun", "Tx_Count": 2, "Name_Total_Amount": 100000.0, "Total_Account_Disbursed": 500000.0, "Bill_Type": "WorkID", "Major_Head": "2210", "DDO_Code": "701903001", "DDO_Name": "PWD", "Voucher_Number": "V8"},
    ])

    memo_df, review_df = flag_1.build_flag1_treasury_memo_sheets(summary_df, mask_account=False)
    assert list(memo_df["Account_Number"]) == ["ACC_P1_SAL", "ACC_P2_FN"]
    assert memo_df.iloc[0]["Memo_Priority"].startswith("P1")
    assert "Salary / Pay" in memo_df.iloc[0]["Observation_Category"]
    assert "MAHENDRA KUMAR CHOURASIA" in memo_df.iloc[0]["Draft_Audit_Observation"]
    assert "MUKESH SINGOTIYA" in memo_df.iloc[0]["Draft_Audit_Observation"]
    assert memo_df.iloc[1]["Memo_Priority"].startswith("P2")
    assert "Same First Name" in memo_df.iloc[1]["Observation_Category"]
    assert set(review_df["Account_Number"]) == {"ACC_GOVT", "ACC_FIRM"}

    # Masking check on Draft_Audit_Observation (first 2 & last 2 masked)
    memo_masked, _ = flag_1.build_flag1_treasury_memo_sheets(summary_df, mask_account=True)
    assert "ACC_P1_SAL" not in memo_masked.iloc[0]["Draft_Audit_Observation"]
    assert "XXC_P1_SXX" in memo_masked.iloc[0]["Draft_Audit_Observation"]


def test_flag_1_memo_package_reconciliation_and_new_normalizer_guards():
    """
    Verify the 4-sheet Treasury Memo/IR package reconciles 100% of accounts/vouchers/amounts,
    and verify tightened normalizer rules from Satna Memo/IR benchmark:
    - 'AK SHRIVASTAV' <-> 'ARUN KUMAR SHRIVASTAVA' (glued initial pair with leading vowel)
    - 'Shri Nivash' <-> 'shriniwas' (SHRI prefix + orthographic synonym)
    - 'ritu' != 'seetu' (short token initial mismatch guard)
    - 'Devi Kewat' != 'Fulkumari Kewat' (do not strip sole given name DEVI)
    - Same-brand hospitals/vendors ('REWA HOSPITAL AND RESEARCH CENTER REWA' <-> 'rewa hospital and reacrch center')
      segregate cleanly into Company / Firm / Office.
    """
    indic_name_normalizer.clear_name_cache()
    assert indic_name_normalizer.are_names_same_person("AK SHRIVASTAV", "ARUN KUMAR SHRIVASTAVA")[0] is True
    assert indic_name_normalizer.are_names_same_person("Shri Nivash", "shriniwas")[0] is True
    assert indic_name_normalizer.are_names_same_person("ritu", "seetu")[0] is False
    assert indic_name_normalizer.are_names_same_person("Devi Kewat", "Fulkumari Kewat")[0] is False

    summary_df = pd.DataFrame([
        # Genuine distinct conflict -> Kept
        {"Account_Number": "1234567890", "IFSC_Code": "SBIN0001", "Party_Name": "Devi Kewat", "Tx_Count": 1, "Name_Total_Amount": 10000.0, "Total_Account_Disbursed": 25000.0, "Bill_Type": "Pay Bill"},
        {"Account_Number": "1234567890", "IFSC_Code": "SBIN0001", "Party_Name": "Fulkumari Kewat", "Tx_Count": 1, "Name_Total_Amount": 15000.0, "Total_Account_Disbursed": 25000.0, "Bill_Type": "Pay Bill"},
        # Same hospital spelling variant -> Removed (Company / Firm / Office)
        {"Account_Number": "9876543210", "IFSC_Code": "PUNB0002", "Party_Name": "REWA HOSPITAL AND RESEARCH CENTER REWA", "Tx_Count": 2, "Name_Total_Amount": 40000.0, "Total_Account_Disbursed": 60000.0, "Bill_Type": "FVC Bill"},
        {"Account_Number": "9876543210", "IFSC_Code": "PUNB0002", "Party_Name": "rewa hospital and reacrch center", "Tx_Count": 1, "Name_Total_Amount": 20000.0, "Total_Account_Disbursed": 60000.0, "Bill_Type": "FVC Bill"},
        # Auto-resolved glued initial -> Removed (Initials / Short Name)
        {"Account_Number": "5555666677", "IFSC_Code": "SBIN0003", "Party_Name": "AK SHRIVASTAV", "Tx_Count": 1, "Name_Total_Amount": 5000.0, "Total_Account_Disbursed": 12000.0, "Bill_Type": "Pay Bill"},
        {"Account_Number": "5555666677", "IFSC_Code": "SBIN0003", "Party_Name": "ARUN KUMAR SHRIVASTAVA", "Tx_Count": 1, "Name_Total_Amount": 7000.0, "Total_Account_Disbursed": 12000.0, "Bill_Type": "Pay Bill"},
    ])
    detail_df = pd.DataFrame([
        {"Account_Number": "1234567890", "Party_Name": "Devi Kewat", "Amount_Paid": 10000.0, "Voucher_Number": "V1"},
        {"Account_Number": "1234567890", "Party_Name": "Fulkumari Kewat", "Amount_Paid": 15000.0, "Voucher_Number": "V2"},
        {"Account_Number": "9876543210", "Party_Name": "REWA HOSPITAL AND RESEARCH CENTER REWA", "Amount_Paid": 20000.0, "Voucher_Number": "V3"},
        {"Account_Number": "9876543210", "Party_Name": "REWA HOSPITAL AND RESEARCH CENTER REWA", "Amount_Paid": 20000.0, "Voucher_Number": "V4"},
        {"Account_Number": "9876543210", "Party_Name": "rewa hospital and reacrch center", "Amount_Paid": 20000.0, "Voucher_Number": "V5"},
        {"Account_Number": "5555666677", "Party_Name": "AK SHRIVASTAV", "Amount_Paid": 5000.0, "Voucher_Number": "V6"},
        {"Account_Number": "5555666677", "Party_Name": "ARUN KUMAR SHRIVASTAVA", "Amount_Paid": 7000.0, "Voucher_Number": "V7"},
    ])

    clean_sum, clean_rec, kpi, rem_rec = flag_1.build_flag1_memo_package(summary_df, detail_df, mask_account=False)
    expected_cas_cols = [
        "S.No.", "Account_Number", "IFSC_Code(s)", "Distinct_Beneficiaries",
        "Unique_Names_Count", "Voucher_Count", "Total_Amount_Paid", "DDO_Code(s)",
    ]
    assert list(clean_sum.columns) == expected_cas_cols
    assert list(clean_sum["S.No."]) == [1, "Total"]
    assert clean_sum.iloc[0]["Account_Number"] == "1234567890"
    assert clean_sum.iloc[0]["Distinct_Beneficiaries"] == "Devi Kewat | Fulkumari Kewat"
    assert int(clean_sum.iloc[1]["Account_Number"]) == 1
    assert int(clean_sum.iloc[1]["Voucher_Count"]) == 2
    assert float(clean_sum.iloc[1]["Total_Amount_Paid"]) == pytest.approx(25000.0)
    assert len(clean_rec) == 2
    assert len(rem_rec) == 5
    assert "Removal_Reason" in rem_rec.columns
    hosp_reasons = set(rem_rec[rem_rec["Account_Number"] == "9876543210"]["Removal_Reason"])
    assert hosp_reasons == {"Company / Firm / Office"}

    # Verify KPI table reconciles 100% of accounts, rows, and amounts
    tot_row = kpi[kpi["Category"] == "Total (Original Dataset)"].iloc[0]
    assert int(tot_row["Account_Blocks"]) == 3
    assert int(tot_row["Voucher_Rows"]) == 7
    assert float(tot_row["Total_Amount_Paid"]) == pytest.approx(97000.0)
    assert float(tot_row["% of Accounts"]) == pytest.approx(100.0)

    # Verify ExportService attaches exact 4-sheet layout matching single_acc_multi_bene_cleaned.xlsx
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from services.export_service import ExportService
    from services.privacy_masker import mask_dataframe
    svc = ExportService(api=None)
    attached = svc._attach_flag1_memo_sheets({"Summary View": summary_df, "Detail View": detail_df}, "1", summary_df, detail_df, mask_sensitive=False)
    assert list(attached.keys()) == [
        "Clean_Records",
        "Clean_Account_Summary",
        "Removed_Records_Audit",
        "Cleaning_Summary",
        "Summary View",
        "Detail View",
    ]
    # Analysis & default export must remain 100% UNMASKED
    assert attached["Clean_Account_Summary"].iloc[0]["Account_Number"] == "1234567890"

    # When mask_sensitive=True at export time, masking runs cleanly without double-masking
    attached_masked = svc._attach_flag1_memo_sheets({"Summary View": summary_df, "Detail View": detail_df}, "1", summary_df, detail_df, mask_sensitive=True)
    # Account_Number stays unmasked inside memo DataFrame until stream_to_excel masks the cell
    assert attached_masked["Clean_Account_Summary"].iloc[0]["Account_Number"] == "1234567890"
    exported_masked = mask_dataframe(attached_masked["Clean_Account_Summary"].iloc[:1], mask_sensitive=True)
    assert exported_masked.iloc[0]["Account_Number"] == "XX345678XX"

    # Verify 3 previously remaining false negatives are now kept as DISTINCT beneficiaries
    assert indic_name_normalizer.are_names_same_person("Maha Devi", "Maya Devi Sen")[0] is False
    assert indic_name_normalizer.are_names_same_person("BUDHH", "buddy singh")[0] is False
    assert indic_name_normalizer.are_names_same_person("Bhadur", "Gyan Bahadur Singh")[0] is False

    # Verify new Satna FP guards
    assert indic_name_normalizer.are_names_same_person("SHRINIWAS SONI", "Shri Nivash Soni")[0] is True
    assert indic_name_normalizer.are_names_same_person("OM KAR TIWARI", "ONKAR TIWARI")[0] is True
    assert indic_name_normalizer.are_names_same_person("Archana Dahiya", "MIS ARCHANA WO VEERAN DAHAYAT")[0] is True
    assert indic_name_normalizer.are_names_same_person("KRSHN KUMAR GAUTAM", "Shrikrishan Gautam")[0] is True
    assert indic_name_normalizer.are_names_same_person("BAIJ NATH SHUKLA", "Badyanath shukla")[0] is True
    assert indic_name_normalizer.are_names_same_person("HUMANITY CHAUDHARI", "MANVATI CHAUDHARY")[0] is True
    assert indic_name_normalizer.are_names_same_person("RAMSHARAN MAWASI", "Ram Sharan Mehvasi")[0] is True

    # Verify Latest_Flag_01 real unmasked export fixes:
    # 1) Pass 0 must not steal exact token 'LAL' (fixes ACCHE LAL MISHRA & PURUSHOTTAM LAL BANSAL)
    assert indic_name_normalizer.are_names_same_person("ACCHE LAL MISHRA", "ACHCHHE LAL MISHRA")[0] is True
    assert indic_name_normalizer.are_names_same_person("PURUSHOTTAM LAL BANSAL", "Purushottam Lal")[0] is True
    # 2) 'Wof' relation marker stripped cleanly
    assert indic_name_normalizer.parse_name_and_guardian("smt RAJSHRI Wof SURENDRA SINGH")[0].strip() == "smt RAJSHRI"
    # 2b) Top-8 NOW_Flag_01 FP fixes
    assert indic_name_normalizer.are_names_same_person("HARESHWAR RAI", "HARESHWAR ROY")[0] is True
    assert indic_name_normalizer.are_names_same_person("Aseer", "MOHD ASEER")[0] is True
    assert indic_name_normalizer.are_names_same_person("BRIJMANI KOL", "Brijmni Call")[0] is True
    assert indic_name_normalizer.are_names_same_person("RAM SEVAK CALLS", "RAMSEVAK KOL")[0] is True
    assert indic_name_normalizer.are_names_same_person("SHIV BRAMH NARAYAN MISHRA", "SHIVBHARMNARAYAN MISHRA")[0] is True
    assert flag_1._classify_soft_same_person(["RUBI KUMARI", "RUBI JHA"], ["RUBI KUMARI", "RUBI JHA"]) == "Same Person (Spelling/Spacing/Title)"
    assert flag_1._classify_soft_same_person(
        ["CHHOTAN DEVI", "RAMAKANT PANDEY"],
        ["CHHOTAN DEVI BEVA RMAGOVIND RAMAKANT SHRIKANT SO RAMAGOVIND BRA", "RAMAKANT PANDEY"],
    ) == "Joint Owner / Multiple Names Entry"
    # 2c) Chhindwara (CHI) real-world fixes: designations, portal translation, firms, gram panchayats
    assert indic_name_normalizer.are_names_same_person("VINAY KUMAR MANDLOI", "Vinay Mandloi Ast Adhyapak")[0] is True
    assert indic_name_normalizer.are_names_same_person("DHEERAJ KUMAR THAKUR", "DHEERAJ THAKUR SDAO CHHINDWARA")[0] is True
    assert indic_name_normalizer.are_names_same_person("ANITA CHAKRAWARTY", "Anita Cyclone")[0] is True
    assert indic_name_normalizer.are_names_same_person("HIGHWAY FUEL BHARAT PETROLIUM NGP ROAD CWA", "Hiway Fuiles Chhindwara")[0] is True
    assert flag_1._GOVT_INSTITUTIONAL_RE.search("MULBHUT GRAM KOSH GRAM KHIRETI") is not None
    assert flag_1._GOVT_INSTITUTIONAL_RE.search("DISSTRICT COOP UNION CHHINDWARA") is not None
    assert flag_1._COMMERCIAL_FIRM_RE.search("SHARDA WIRE") is not None
    assert flag_1._COMMERCIAL_FIRM_RE.search("MADHAVLAL PATROL PUMP CHHINDWARA") is not None
    # 2d) Statewide MP rules (Dewas, Chhatarpur, Bhopal)
    assert indic_name_normalizer.are_names_same_person("MOHAN DAS BAIRAGI", "Mohandas recluse")[0] is True
    assert indic_name_normalizer.are_names_same_person("UMA KAPOOR", "XUMA KAPOOR")[0] is True
    assert indic_name_normalizer.are_names_same_person("KISHOR KANGALI", "Teen Kangali")[0] is True
    assert indic_name_normalizer.parse_name_and_guardian("KALOCHARAN TANAY CHOTELAL")[0].strip() == "KALOCHARAN"
    assert flag_1._matches_govt_re("National Informatics Centre Services Inc") is True
    assert flag_1._matches_govt_re("JilaSahkariKendriyaBank") is True
    assert flag_1._matches_govt_re("JAWAHARLAL NEHRU CANCER HOSPITAL AND REASERCH CENTRE") is True
    assert flag_1._matches_govt_re("M P HINDI GRANTH ACADEMY BHOPAL") is True
    assert flag_1._matches_firm_re("SAGARTRAVELSBHOPAL") is True
    assert flag_1._matches_firm_re("AARIFBROTHERS") is True
    # 3) write_flag1_reference_workbook produces EXACT reference sheets, formulas, freeze panes, autofilter, BarChart, and unmasked Total row
    import export_helper, openpyxl
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
        tmp_xlsx = tf.name
    try:
        export_helper.write_flag1_reference_workbook(
            tmp_xlsx,
            clean_rec,
            clean_sum,
            rem_rec,
            kpi,
            summary_view_df=summary_df,
            detail_view_df=detail_df,
            mask_sensitive=True,
        )
        wb_chk = openpyxl.load_workbook(tmp_xlsx, data_only=False)
        assert wb_chk.sheetnames == [
            "Clean_Records",
            "Clean_Account_Summary",
            "Removed_Records_Audit",
            "Cleaning_Summary",
            "Summary View",
            "Detail View",
        ]
        ws_cas = wb_chk["Clean_Account_Summary"]
        assert [ws_cas.cell(1, c).value for c in range(1, 9)] == expected_cas_cols
        assert ws_cas.freeze_panes == "A2"
        assert ws_cas.cell(2, 2).value == "XX345678XX"
        assert str(ws_cas.cell(3, 2).value).startswith("=COUNTA(")
        assert str(ws_cas.cell(3, 6).value).startswith("=SUM(")
        assert str(ws_cas.cell(3, 7).value).startswith("=SUM(")
        ws_kpi = wb_chk["Cleaning_Summary"]
        assert "A1:F1" in [str(m) for m in ws_kpi.merged_cells.ranges]
        assert len(ws_kpi._charts) == 1
        assert type(ws_kpi._charts[0]).__name__ == "BarChart"
        wb_chk.close()
        wb_val = openpyxl.load_workbook(tmp_xlsx, data_only=True)
        assert wb_val["Clean_Account_Summary"].cell(3, 2).value == 1  # cached Total count NOT masked to 'XXX'
        wb_val.close()
    finally:
        if os.path.exists(tmp_xlsx):
            os.remove(tmp_xlsx)


def test_flag_1_check_level_commercial_vendor_exclusion_vs_mixed_person_firm(tmp_path):
    """
    Verify Check 1 excludes pure commercial vendor/stationery accounts (Tier B) cleanly
    while keeping accounts that mix a personal individual and a commercial firm flagged.
    """
    db_path = str(tmp_path / "test_f1_vendors.db")
    conn = sqlite3.connect(db_path)
    pd.DataFrame([
        # Pure commercial stationery/book depot variants -> excluded from Check 1
        {"Account_Number": "ACC_BOOK_FIRM", "Party_Name": "JANTA PUSTAK BHANDAR", "Amount_Paid": 12000.0, "Date_Of_Payment": "01/04/2025", "Voucher_Number": "V1"},
        {"Account_Number": "ACC_BOOK_FIRM", "Party_Name": "KUMAR PRINTERS & STATIONERS", "Amount_Paid": 15000.0, "Date_Of_Payment": "02/04/2025", "Voucher_Number": "V2"},
        # Personal individual + commercial firm in same account -> MUST stay flagged!
        {"Account_Number": "ACC_PERSON_AND_FIRM", "Party_Name": "VINITA CHOUDHARY", "Amount_Paid": 7000.0, "Date_Of_Payment": "01/04/2025", "Voucher_Number": "V3"},
        {"Account_Number": "ACC_PERSON_AND_FIRM", "Party_Name": "GULJAR FILLING STATION", "Amount_Paid": 50000.0, "Date_Of_Payment": "02/04/2025", "Voucher_Number": "V4"},
    ]).to_sql("ddo_payments", conn, index=False)
    conn.close()

    indic_name_normalizer.clear_name_cache()
    res = flag_1.run_analysis(db_path, "ddo_payments")
    assert res.get("error") is None
    flagged_accs = set(res["flagged_df"]["Account_Number"].unique())
    assert "ACC_BOOK_FIRM" not in flagged_accs
    assert "ACC_PERSON_AND_FIRM" in flagged_accs


if __name__ == "__main__":
    test_name_comparator_same_person()
    test_name_comparator_different_persons()
    test_bilingual_hindi_devanagari_resolution()
    test_flag_1_full_pipeline_summary_and_detail()
    test_enhanced_guide_rules_relations_designations_portal_and_joint_guards()
    print("\n🎉 ALL TESTS IN test_flag_1_intelligent_clustering.py PASSED!")
