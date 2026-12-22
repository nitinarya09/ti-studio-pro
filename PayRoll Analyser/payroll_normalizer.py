# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll Data Normalization Layer
Provides common normalization routines, string preservation for codes,
period standardization, text normalization, and false-alarm detection helpers.
"""

import re
import math
from typing import Dict, Any, Tuple, Optional
import polars as pl

# Month names mapping
MONTH_NAME_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12
}

MONTH_SHORT_NAMES = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"
}

HONORIFICS = ["dr.", "dr", "shri", "smt.", "smt", "mr.", "mr", "mrs.", "mrs", "ms.", "ms", "km.", "km", "kumari"]


def clean_num(val: Any) -> float:
    """Safely parses float from any numeric or string representation."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        if math.isnan(val):
            return 0.0
        return float(val)
    s = str(val).replace(",", "").strip()
    if not s or s.lower() in ("none", "null", "nan", "-"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        m = re.search(r"[-+]?\d*\.?\d+", s)
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                pass
        return 0.0


def is_dummy_or_empty_code(val: Any) -> bool:
    """Checks if a code (GPF, PRAN, Bank Acc) is empty, blank, dash, zero, or placeholder."""
    if val is None:
        return True
    s = str(val).strip().lower()
    if not s or s in ("none", "null", "nan", "-", "--", "---", "----", "na", "n/a", "nil", "0", "00", "000", "0000", "blank", "not available", "not_available"):
        return True
    # If all characters are dashes, zeroes, slashes, or spaces
    if all(c in "0-/ \\." for c in s):
        return True
    return False


def clean_str_code(val: Any) -> str:
    """Preserves codes (Employee Code, Bank Acc, GPF, DDO) as clean strings with leading zeroes intact."""
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in ("none", "null", "nan", "-", "--", "---", "n/a", "na", "nil"):
        return ""
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s


from functools import lru_cache

@lru_cache(maxsize=4096)
def _parse_period_cached(s: str, b: str) -> Tuple[int, int, int, str, str]:
    year = 1900
    month = 1
    parsed = False

    if s and s.lower() not in ("none", "null"):
        m_name = re.search(r"([a-zA-Z]+)\s*[\/\-]?\s*(20\d{2})", s)
        if m_name:
            m_str = m_name.group(1).lower()
            if m_str in MONTH_NAME_MAP:
                month = MONTH_NAME_MAP[m_str]
                year = int(m_name.group(2))
                parsed = True

        if not parsed:
            m_yyyymm = re.search(r"^(20\d{2})(0[1-9]|1[0-2])$", s)
            if m_yyyymm:
                year = int(m_yyyymm.group(1))
                month = int(m_yyyymm.group(2))
                parsed = True

        if not parsed:
            m_mmyyyy = re.search(r"^(0?[1-9]|1[0-2])[\/\-](20\d{2})$", s)
            if m_mmyyyy:
                month = int(m_mmyyyy.group(1))
                year = int(m_mmyyyy.group(2))
                parsed = True

        if not parsed:
            m_yyyymm2 = re.search(r"^(20\d{2})[\/\-](0?[1-9]|1[0-2])$", s)
            if m_yyyymm2:
                year = int(m_yyyymm2.group(1))
                month = int(m_yyyymm2.group(2))
                parsed = True

    if not parsed and b:
        m_date = re.search(r"(\d{1,2})[\/\-](0?[1-9]|1[0-2])[\/\-](20\d{2})", b)
        if m_date:
            month = int(m_date.group(2))
            year = int(m_date.group(3))
            parsed = True

    sort_key = year * 100 + month
    month_name = MONTH_SHORT_NAMES.get(month, "Unknown")
    period_label = f"{month_name} {year}" if year > 1900 else "Unknown Period"

    if year > 1900:
        if month >= 4:
            fy = f"{year}-{str(year + 1)[-2:]}"
        else:
            fy = f"{year - 1}-{str(year)[-2:]}"
    else:
        fy = "Unknown FY"

    return year, month, sort_key, period_label, fy


def parse_period(month_year_val: Any, bill_date_val: Any = None) -> Tuple[int, int, int, str, str]:
    """
    Parses month/year or bill_date into:
    (year, month, sort_key, period_label, financial_year)
    sort_key is e.g. 202504 (YYYYMM)
    period_label is e.g. 'Apr 2025'
    financial_year is e.g. '2024-25' or '2025-26'
    """
    s = str(month_year_val or "").strip()
    b = str(bill_date_val or "").strip() if bill_date_val else ""
    return _parse_period_cached(s, b)


def mask_bank_account(acc: Any) -> str:
    """Masks first 2 and last 2 digits of bank account for privacy (e.g. XX3456XX)."""
    s = clean_str_code(acc)
    if not s:
        return "N/A"
    if len(s) <= 4:
        return "X" * len(s)
    return f"XX{s[2:-2]}XX"


def is_excel_truncated_account(acc: Any) -> bool:
    """Detects DADSS / Excel 14-digit floating point truncation artifact."""
    s = clean_str_code(acc)
    if not s:
        return False
    if "e+" in s.lower():
        return True
    if len(s) >= 14 and s.endswith("0000"):
        return True
    return False


def extract_probation_base_code(emp_code: str) -> str:
    """Detects and strips probation prefix (C, D, A) from employee code."""
    s = clean_str_code(emp_code)
    if not s:
        return ""
    if len(s) > 4 and s[0].upper() in ("C", "D", "A") and s[1:].isdigit():
        return s[1:]
    return s


def normalize_name(name: str) -> str:
    """Normalizes employee name: lowercases, strips honorifics and extra whitespace."""
    if not name:
        return ""
    tokens = re.split(r"\s+", str(name).strip().lower())
    clean_tokens = [t for t in tokens if t and t not in HONORIFICS and not t.endswith(".")]
    return " ".join(clean_tokens)


def are_names_similar_or_married(name1: str, name2: str) -> Tuple[bool, str]:
    """Compares two employee names for surname change, initials, or minor spelling variation."""
    n1 = normalize_name(name1)
    n2 = normalize_name(name2)
    if not n1 or not n2:
        return False, ""
    if n1 == n2:
        return True, "Identical names"

    tokens1 = n1.split()
    tokens2 = n2.split()

    if len(tokens1) >= 2 and len(tokens2) >= 2:
        if tokens1[0] == tokens2[0] and (len(tokens1) == 2 and len(tokens2) == 2):
            return True, f"Possible surname change after marriage ({tokens1[-1]} ➔ {tokens2[-1]})"

    if len(tokens1) > 0 and len(tokens2) > 0:
        if tokens1[-1] == tokens2[-1]:
            in1 = "".join(t[0] for t in tokens1[:-1])
            in2 = "".join(t[0] for t in tokens2[:-1])
            if in1 == in2 or in1 in in2 or in2 in in1:
                return True, "Initials vs Expanded Name"

    if abs(len(n1) - len(n2)) <= 2:
        diff_count = sum(1 for a, b in zip(n1, n2) if a != b) + abs(len(n1) - len(n2))
        if diff_count <= 2:
            return True, "Minor typographical/spelling variation"

    return False, "Distinct employee names"


def normalize_designation(desg: str) -> str:
    """Normalizes designation string for comparison."""
    if not desg:
        return ""
    s = str(desg).lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    replacements = {
        "asst": "assistant",
        "sr": "senior",
        "jr": "junior",
        "off": "officer",
        "offr": "officer",
        "dr": "doctor",
        "gr 1": "grade 1",
        "gr 2": "grade 2",
        "gr 3": "grade 3",
        "gr i": "grade 1",
        "gr ii": "grade 2",
        "gr iii": "grade 3",
        "grade i": "grade 1",
        "grade ii": "grade 2",
        "grade iii": "grade 3",
    }
    tokens = s.split()
    tokens = [replacements.get(t, t) for t in tokens]
    return " ".join(tokens)


def parse_pay_scale_limits(pay_scale_str: Any) -> Tuple[Optional[float], Optional[float]]:
    """Parses minimum and maximum boundaries from a PAY_SCALE string."""
    if not pay_scale_str:
        return None, None
    s = str(pay_scale_str).replace(",", "").strip()
    nums = re.findall(r"\d+", s)
    if len(nums) >= 2:
        try:
            val1 = float(nums[0])
            val2 = float(nums[1])
            return min(val1, val2), max(val1, val2)
        except ValueError:
            return None, None
    elif len(nums) == 1:
        try:
            return float(nums[0]), float(nums[0])
        except ValueError:
            return None, None
    return None, None


def filter_df_by_custom_params(df: pl.DataFrame, col_bill_type: Optional[str], custom_params: Optional[Dict[str, Any]]) -> pl.DataFrame:
    """
    Applies custom bill type filtering and arrear exclusion to a Polars DataFrame.
    """
    if df.is_empty() or not custom_params or not col_bill_type or col_bill_type not in df.columns:
        return df

    import payroll_settings_manager

    # 1. Filter by specific allowed bill types if provided
    if "bill_types" in custom_params:
        selected_bts = custom_params["bill_types"]
        if selected_bts is not None:
            if str(selected_bts).strip().lower() == "default":
                df = df.filter(
                    pl.col(col_bill_type).map_elements(
                        payroll_settings_manager.is_default_payroll_bill_type,
                        return_dtype=pl.Boolean
                    )
                )
            elif str(selected_bts).strip().lower() in ("all", "*"):
                pass
            elif isinstance(selected_bts, (list, tuple, set)):
                clean_list = [str(x).strip() for x in selected_bts if str(x).strip()]
                if not clean_list:
                    return df.clear()
                df = df.filter(
                    pl.col(col_bill_type).map_elements(
                        lambda bt: payroll_settings_manager.matches_payroll_bill_type(bt, clean_list),
                        return_dtype=pl.Boolean
                    )
                )
            elif isinstance(selected_bts, str):
                parts = [x.strip() for x in selected_bts.split(",") if x.strip()]
                if not parts:
                    return df.clear()
                df = df.filter(
                    pl.col(col_bill_type).map_elements(
                        lambda bt: payroll_settings_manager.matches_payroll_bill_type(bt, parts),
                        return_dtype=pl.Boolean
                    )
                )

    # 2. Exclude arrear bills if requested
    if custom_params.get("exclude_arrear_bills") is True:
        df = df.filter(
            ~pl.col(col_bill_type).cast(pl.Utf8).str.to_lowercase().str.contains("arrear|supplementary|withheld|surrender|bonus|encashment")
        )

    return df

