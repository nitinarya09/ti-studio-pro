# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll Rule Engine
Manages configurable rules for DA (6th/7th CPC), HRA limits, GPF prefixes,
Pay Scale limits, and Sanctioned vs Working posts.
"""

from typing import Dict, Any, Optional, Tuple
from functools import lru_cache
import payroll_settings_manager


# Default DA Rates Schedule
# Periods format: (start_sort_key YYYYMM, end_sort_key YYYYMM, rate_percent)
DEFAULT_DA_SCHEDULE_7CPC = [
    (202301, 202306, 42.0),
    (202307, 202312, 46.0),
    (202401, 202406, 50.0),
    (202407, 209912, 53.0),
]

DEFAULT_DA_SCHEDULE_6CPC = [
    (202301, 202306, 221.0),
    (202307, 202312, 230.0),
    (202401, 202406, 239.0),
    (202407, 209912, 246.0),
]

DEFAULT_GPF_PREFIXES = ["PH", "M", "GA", "ED", "AG", "PW", "WR", "FO", "PO"]


@lru_cache(maxsize=1024)
def get_expected_da_rate(period_sort_key: int, is_6cpc: bool = False, custom_rate: Optional[float] = None) -> float:
    """
    Returns the official DA rate percentage for a given period.

    Order of precedence (B-08):
      1. The published 6th/7th CPC time-phased schedule is authoritative.
      2. An explicit ``custom_rate`` argument is an intentional local override and wins only
         for periods the schedule does not cover.
      3. The configured `flag_10` rate is a fallback for uncovered periods only.
      4. Otherwise clamp to the nearest end of the schedule.

    ``flag_1.da_rate`` is deliberately NOT read here: it is an "excess DA" threshold,
    not the official DA rate.
    """
    schedule = DEFAULT_DA_SCHEDULE_6CPC if is_6cpc else DEFAULT_DA_SCHEDULE_7CPC

    try:
        key = int(period_sort_key)
    except (TypeError, ValueError):
        key = 0

    for start_k, end_k, rate in schedule:
        if start_k <= key <= end_k:
            return float(rate)

    # Period is outside the published schedule — allow an explicit override.
    if custom_rate is not None and custom_rate > 0:
        return float(custom_rate)

    setting_key = "gp_da_rate" if is_6cpc else "da_rate"
    configured_rate = payroll_settings_manager.get_setting("flag_10", setting_key)
    if configured_rate:
        try:
            return float(configured_rate)
        except (ValueError, TypeError):
            pass

    # Clamp to the nearest end of the known schedule.
    if not schedule:
        return 0.0
    if key < schedule[0][0]:
        return float(schedule[0][2])
    return float(schedule[-1][2])


def get_expected_hra_rate(bill_type: str = "", is_ias: bool = False, custom_rate: Optional[float] = None) -> float:
    """Returns applicable HRA rate percentage (default 10%, IAS 20%)."""
    if custom_rate is not None and custom_rate > 0:
        return float(custom_rate)

    bt_lower = str(bill_type or "").lower()
    if is_ias or "ias" in bt_lower:
        configured_ias = payroll_settings_manager.get_setting("flag_3", "ias_hra_rate") or payroll_settings_manager.get_setting("flag_1", "ias_hra_rate")
        try:
            return float(configured_ias) if configured_ias else 20.0
        except (ValueError, TypeError):
            return 20.0

    configured_hra = payroll_settings_manager.get_setting("flag_3", "hra_rate") or payroll_settings_manager.get_setting("flag_1", "hra_rate")
    try:
        return float(configured_hra) if configured_hra else 10.0
    except (ValueError, TypeError):
        return 10.0


def get_expected_gpf_prefixes() -> list:
    """Returns list of expected GPF series prefixes."""
    val = payroll_settings_manager.get_setting("flag_1", "expected_prefixes") or payroll_settings_manager.get_setting("uc_1", "expected_prefixes")
    if val:
        if isinstance(val, list):
            return [str(p).strip().upper() for p in val if str(p).strip()]
        elif isinstance(val, str):
            return [p.strip().upper() for p in val.split(",") if p.strip()]
    return DEFAULT_GPF_PREFIXES


def get_gpf_minimum_rate() -> float:
    """Returns minimum required GPF deduction percentage (default 6%)."""
    val = payroll_settings_manager.get_setting("flag_101", "gpf_rate") or payroll_settings_manager.get_setting("flag_3", "gpf_rate")
    try:
        return float(val) if val else 6.0
    except (ValueError, TypeError):
        return 6.0


def get_basic_increase_threshold() -> float:
    """Returns maximum expected Basic Pay increase percentage (default 10%)."""
    val = payroll_settings_manager.get_setting("flag_2", "max_increase_pct") or payroll_settings_manager.get_setting("flag_6", "max_increase_pct")
    try:
        return float(val) if val else 10.0
    except (ValueError, TypeError):
        return 10.0


def get_sanctioned_strength_table() -> Dict[str, int]:
    """Returns mapping of { normalized_designation: sanctioned_post_count }."""
    val = payroll_settings_manager.get_setting("flag_11", "sanctioned_posts") or payroll_settings_manager.get_setting("uc_10", "sanctioned_posts")
    if isinstance(val, dict):
        return {str(k).strip().lower(): int(v) for k, v in val.items()}
    elif isinstance(val, str):
        # Allow multiline string format: "Designation: Count" or "Designation = Count"
        mapping = {}
        for line in val.split("\n"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            delimiter = ":" if ":" in line else ("=" if "=" in line else None)
            if delimiter:
                parts = line.split(delimiter, 1)
                desg = parts[0].strip().lower()
                try:
                    cnt = int(parts[1].strip())
                    if cnt >= 0:
                        mapping[desg] = cnt
                except ValueError:
                    pass
        return mapping
    return {}


def save_sanctioned_strength_table(mapping: Dict[str, int]) -> bool:
    """Saves mapping of sanctioned posts into settings."""
    clean = {str(k).strip().lower(): int(v) for k, v in mapping.items() if int(v) >= 0}
    payroll_settings_manager.set_setting("flag_11", "sanctioned_posts", clean)
    payroll_settings_manager.set_setting("uc_10", "sanctioned_posts", clean)
    return True
