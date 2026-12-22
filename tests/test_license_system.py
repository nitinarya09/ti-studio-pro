# -*- coding: utf-8 -*-
"""
tests/test_license_system.py
Unit and integration tests for TI Studio Pro ECDSA P-256 asymmetric licensing system.
"""

import os
import sys
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from services.license_generator import generate_license_key, unlock_master_private_key
from services.license_service import LicenseService
from services.security_service import get_machine_id


def test_passcode_protection():
    # 1991 must unlock successfully
    priv = unlock_master_private_key("1991")
    assert priv is not None

    # Invalid passcode must raise PermissionError
    with pytest.raises(PermissionError):
        unlock_master_private_key("wrong_pass_999")


def test_generate_and_verify_all_durations():
    hwid = "TEST-HWID-AAAA-BBBB-CCCC-DDDD1234"
    ls = LicenseService()

    plans = [
        ("1_week", 7),
        ("1_month", 30),
        ("3_months", 90),
        ("6_months", 180),
        ("1_year", 365),
        ("permanent", -1)
    ]

    for plan_code, expected_days in plans:
        key_info = generate_license_key(hwid=hwid, plan=plan_code, passcode="1991")
        key_str = key_info["license_key"]
        assert key_str.startswith("TISP-ACT-")

        verify_res = ls.verify_key_data(key_str, expected_hwid=hwid)
        assert verify_res["valid"] is True
        assert verify_res["plan"] == plan_code
        if plan_code == "permanent":
            assert verify_res["is_permanent"] is True
            assert verify_res["expires_at"] == 0
        else:
            assert verify_res["is_permanent"] is False
            assert verify_res["days_remaining"] == expected_days


def test_hwid_binding_isolation():
    hwid_a = "MACHINE-A-1111-2222-3333-4444"
    hwid_b = "MACHINE-B-5555-6666-7777-8888"

    key_for_a = generate_license_key(hwid=hwid_a, plan="1_month", passcode="1991")["license_key"]

    ls = LicenseService()
    # Verified against machine A -> Valid
    assert ls.verify_key_data(key_for_a, expected_hwid=hwid_a)["valid"] is True

    # Verified against machine B -> Rejected
    res_b = ls.verify_key_data(key_for_a, expected_hwid=hwid_b)
    assert res_b["valid"] is False
    assert res_b["reason"] == "HWID_MISMATCH"


def test_tampered_key_rejected():
    hwid = "MACHINE-TAMPER-TEST-1234"
    key = generate_license_key(hwid=hwid, plan="permanent", passcode="1991")["license_key"]

    ls = LicenseService()
    # Modify a character in signature
    tampered_sig = key[:-4] + "XXXX"
    assert ls.verify_key_data(tampered_sig, expected_hwid=hwid)["valid"] is False

    # Modify a character in payload
    parts = key.split(".")
    tampered_payload = parts[0][:-2] + "AA." + parts[1]
    assert ls.verify_key_data(tampered_payload, expected_hwid=hwid)["valid"] is False


def test_active_machine_license():
    hwid = get_machine_id()
    ls = LicenseService()
    info = ls.get_license_info()
    assert info["valid"] is True
    assert info["hwid"] == hwid
