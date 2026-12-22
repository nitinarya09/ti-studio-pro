# -*- coding: utf-8 -*-
import os
import sys
import pytest
import pandas as pd
import sqlite3

# Ensure POL Analyser is on sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POL_DIR = os.path.join(BASE_DIR, "POL Analyser")
if POL_DIR not in sys.path:
    sys.path.insert(0, POL_DIR)

import indic_name_normalizer


def test_devanagari_detection():
    assert indic_name_normalizer.is_devanagari("शुभम") is True
    assert indic_name_normalizer.is_devanagari("SHUBHAM") is False
    assert indic_name_normalizer.is_devanagari("Shri 123") is False
    assert indic_name_normalizer.is_devanagari("श्री SHUBHAM") is True
    assert indic_name_normalizer.is_devanagari("") is False
    assert indic_name_normalizer.is_devanagari(None) is False


def test_transliteration_accuracy():
    assert indic_name_normalizer.transliterate_devanagari_word("शुभम") == "shubham"
    assert indic_name_normalizer.transliterate_devanagari_word("नामदेव") == "namdev"
    assert indic_name_normalizer.transliterate_devanagari_word("सुरभि") == "surbhi"
    assert indic_name_normalizer.transliterate_devanagari_word("मीना") == "meena"
    assert indic_name_normalizer.transliterate_devanagari_word("सिंह") == "singh"


def test_bilingual_keys_match():
    pairs = [
        ("शुभम नामदेव", "SHUBHAM NAMDEV"),
        ("राहुल सिंह", "RAHUL SINGH"),
        ("रजनीकांत सिंह", "RAJNIKANT SINGH"),
        ("श्रीमती सुरभि मीना", "SURBHI MEENA"),
        ("श्री आराध्य ट्रेडर्स", "ARADHYA TRADERS"),
        ("कमल कुमार", "KAMAL KUMAR"),
        ("महेश चंद्र", "MAHESH CHANDRA"),
        ("महेन्द्र पटेल", "MAHENDRA PATEL"),
        ("दिनेश कुमार जोशी", "DINESH KUMAR JOSHI"),
        ("पूजा शर्मा", "POOJA SHARMA"),
        ("विकास जैन", "VIKAS JAIN"),
        ("विकास जैन", "VIKASH JAIN"),
    ]
    for hindi, eng in pairs:
        sim = indic_name_normalizer.calculate_bilingual_similarity(hindi, eng)
        assert sim >= 85.0, f"Expected similarity >= 85% for '{hindi}' vs '{eng}', got {sim:.1f}%"


def test_fraud_cases_retained_with_low_similarity():
    fraud_pairs = [
        ("SMB HOTELS", "SHRI MESTHAN BHANDAR"),
        ("RAMESH CHANDRA", "DINESH KUMAR"),
        ("KAVITA SINGH", "AMITABH BACHCHAN"),
        ("SUNIL PATIDAR", "ARVIND KEJRIWAL"),
    ]
    for name1, name2 in fraud_pairs:
        sim = indic_name_normalizer.calculate_bilingual_similarity(name1, name2)
        assert sim < 60.0, f"Expected fraud pair '{name1}' vs '{name2}' to have low similarity (<60%), got {sim:.1f}%"


def test_flag_1_cross_script_integration(tmp_path):
    """
    Verifies that Flag 1 run_analysis suppresses accounts where names are merely
    Hindi/English variations of the same beneficiary, but flags accounts with
    genuinely different people.
    """
    import flag_1

    db_path = str(tmp_path / "test_flag1_indic.db")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Create dummy POL table with 3 accounts:
    # Acc 1001: Shubham Namdev in English and Hindi (SAME PERSON -> should NOT be flagged)
    # Acc 1002: Surbhi Meena in English and Hindi with honorifics (SAME PERSON -> should NOT be flagged)
    # Acc 1003: Ramesh Chandra and Dinesh Kumar (DIFFERENT PEOPLE -> MUST BE FLAGGED)
    cursor.execute("""
        CREATE TABLE pol_data (
            Voucher_No TEXT,
            Account_Number TEXT,
            Party_Name TEXT,
            Amount_Paid REAL,
            Bill_Type TEXT
        )
    """)
    rows = [
        ("V001", "1001", "SHUBHAM NAMDEV", 25000.0, "Pay Bill"),
        ("V002", "1001", "शुभम नामदेव", 25000.0, "Pay Bill"),
        ("V003", "1002", "SURBHI MEENA", 15000.0, "Pay Bill"),
        ("V004", "1002", "श्रीमती सुरभि मीना", 15000.0, "Pay Bill"),
        ("V005", "1003", "RAMESH CHANDRA", 50000.0, "Pay Bill"),
        ("V006", "1003", "DINESH KUMAR", 50000.0, "Pay Bill"),
    ]
    cursor.executemany("INSERT INTO pol_data VALUES (?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()

    result = flag_1.run_analysis(db_path, "pol_data")
    assert result["error"] is None

    flagged_df = result["flagged_df"]
    unique_flagged_accs = flagged_df["Account_Number"].unique() if not flagged_df.empty else []

    # Acc 1001 and 1002 must NOT be flagged (false positives suppressed!)
    assert "1001" not in unique_flagged_accs, "Account 1001 (Shubham Namdev Hindi/English) was wrongly flagged!"
    assert "1002" not in unique_flagged_accs, "Account 1002 (Surbhi Meena Hindi/English) was wrongly flagged!"

    # Acc 1003 MUST be flagged (real identity mismatch!)
    assert "1003" in unique_flagged_accs, "Account 1003 (Ramesh Chandra vs Dinesh Kumar) was missed!"
    assert result["unique_accounts"] == 1
