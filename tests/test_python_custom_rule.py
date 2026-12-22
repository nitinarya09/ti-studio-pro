# -*- coding: utf-8 -*-
"""
Automated unit tests for TI Studio Pro v3.3 Custom Python Script Rules.
Verifies:
1. Python custom rule execution with def audit_check(df)
2. Python custom rule execution with result_df assignment
3. Global exclusion filtering applied automatically to Python rule outputs
4. test_custom_rule preview and execute_custom_rule full generation
"""
import os
import sys
import pytest
import pandas as pd
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
POL_DIR = os.path.join(REPO_ROOT, "POL Analyser")
if POL_DIR not in sys.path:
    sys.path.insert(0, POL_DIR)

import custom_rules_manager
import settings_manager


def test_python_custom_rule_audit_check_function():
    # Sample POL test data
    df = pd.DataFrame({
        "Account_Number": ["1111", "2222", "3333", "4444"],
        "Party_Name": ["RAMESH TRADERS", "SURESH ENTERPRISES", "BSNL REWA", "MAHESH CONTRACTOR"],
        "Amount_Paid": [250000.0, 750000.0, 900000.0, 1200000.0],
        "Date_of_Payment": ["10/05/2024", "15/05/2024", "18/05/2024", "20/05/2024"]
    })

    # Rule: Flag payments >= 500,000
    py_rule = {
        "id": "test_py_500k",
        "name": "Payments >= 5 Lakhs",
        "description": "High value payment test",
        "risk_level": "HIGH",
        "rule_type": "python",
        "python_code": """
def audit_check(df):
    amounts = pd.to_numeric(df['Amount_Paid'], errors='coerce').fillna(0)
    return df[amounts >= 500000].copy()
"""
    }

    # Test preview
    test_res = custom_rules_manager.test_custom_rule(py_rule, df)
    assert test_res.get("status") == "success", f"Test preview failed: {test_res}"
    # BSNL REWA is an institutional exclusion keyword, so it should be automatically excluded!
    # Remaining >= 500k rows: SURESH ENTERPRISES (750k) and MAHESH CONTRACTOR (1200k) = 2 rows
    assert test_res["total_count"] == 2, f"Expected 2 rows after BSNL exclusion, got {test_res['total_count']}"
    assert test_res["total_amount"] == 1950000.0

    # Test full execution
    exec_res = custom_rules_manager.execute_custom_rule(py_rule, df)
    assert exec_res.get("error") is None, f"Execution failed: {exec_res.get('error')}"
    assert exec_res["total_cases"] == 2
    assert exec_res["total_amount"] == 1950000.0
    assert "BSNL REWA" not in exec_res["flagged_df"]["Party_Name"].values
    print("Python custom rule test passed successfully!")


def test_python_custom_rule_result_df():
    df = pd.DataFrame({
        "Account_Number": ["1111", "2222"],
        "Party_Name": ["ALPHA", "BETA"],
        "Amount_Paid": [100.0, 200.0]
    })

    py_rule = {
        "id": "test_py_result_df",
        "name": "Result DF test",
        "risk_level": "LOW",
        "rule_type": "python",
        "python_code": "result_df = df[df['Amount_Paid'] > 150]"
    }

    exec_res = custom_rules_manager.execute_custom_rule(py_rule, df)
    assert exec_res.get("error") is None
    assert exec_res["total_cases"] == 1
    assert exec_res["flagged_df"].iloc[0]["Party_Name"] == "BETA"


def test_python_custom_rule_security_sandbox():
    df = pd.DataFrame({"Account_Number": ["1111"], "Party_Name": ["ALPHA"], "Amount_Paid": [100.0]})

    # 1. Reject import os
    rule_import = {
        "id": "malicious_import",
        "rule_type": "python",
        "python_code": "import os\ndef audit_check(df): return df"
    }
    res = custom_rules_manager.test_custom_rule(rule_import, df)
    assert "error" in res
    assert "Security Sandbox" in res["error"]
    assert "import" in res["error"].lower()

    # 2. Reject open() file access
    rule_open = {
        "id": "malicious_open",
        "rule_type": "python",
        "python_code": "f = open('test.txt', 'w')\ndef audit_check(df): return df"
    }
    res = custom_rules_manager.test_custom_rule(rule_open, df)
    assert "error" in res
    assert "Security Sandbox" in res["error"]
    assert "open" in res["error"]

    # 3. Reject dunder attribute access (__subclasses__)
    rule_dunder = {
        "id": "malicious_dunder",
        "rule_type": "python",
        "python_code": "x = ().__class__.__subclasses__()\ndef audit_check(df): return df"
    }
    res = custom_rules_manager.test_custom_rule(rule_dunder, df)
    assert "error" in res
    assert "Security Sandbox" in res["error"]

    # 4. Infinite loop timeout
    with pytest.raises(TimeoutError):
        custom_rules_manager._run_python_script(
            "while True: pass\ndef audit_check(df): return df", df, timeout_seconds=1
        )


if __name__ == "__main__":
    test_python_custom_rule_audit_check_function()
    test_python_custom_rule_result_df()
    test_python_custom_rule_security_sandbox()
    print("ALL PYTHON CUSTOM RULE TESTS PASSED!")
