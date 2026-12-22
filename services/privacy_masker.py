# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.5 — Export Privacy Masking Utility
Provides centralized, export-only masking for Bank Account Numbers and Aadhaar Numbers
across Excel, CSV, Parquet, Draft Annexure, and JSON-derived reports.

Default mode is OFF (`mask_sensitive_export = False`); masking runs only when
explicitly enabled by the auditor or passed `mask_sensitive=True`.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None


_EXPLICIT_DROP_FULL_COLS = frozenset({
    "bank_account_full",
    "full_account_no",
    "full_account_number",
    "account_full",
    "aadhaar_full",
    "full_aadhaar",
})

_NON_PII_ACCOUNT_HINTS = (
    "count",
    "cnt",
    "unique",
    "distinct",
    "num_acc",
    "total_acc",
    "head",
    "accountant",
    "accounting",
    "type",
    "status",
    "flag",
    "check",
    "ratio",
    "pct",
    "percent",
    "share",
)

_ACCOUNT_COL_EXACT = frozenset({
    "acc",
    "acno",
    "accno",
    "acc_no",
    "acc_num",
    "acc_number",
    "acct",
    "acct_no",
    "account",
    "account_no",
    "account_num",
    "account_number",
    "accountnumber",
    "accountno",
    "bank_acc",
    "bank_acct",
    "bank_account",
    "bank_account_no",
    "bank_account_number",
    "bank_account_masked",
    "bank_account_full",
    "beneficiary_acc",
    "beneficiary_account",
    "beneficiary_account_no",
    "payee_account",
    "payee_account_no",
    "credited_bank_a_c",
    "disbursed_pol_account",
    "registered_paybill_account",
    "pol_account",
    "paybill_account",
    "iban",
})

_AADHAAR_COL_HINTS = (
    "aadhaar",
    "aadhar",
    "adhaar",
    "uidai",
    "uid_no",
    "uidno",
    "uid_number",
)

_TEXT_SCAN_HINTS = (
    "reason",
    "remark",
    "narration",
    "description",
    "purpose",
    "particular",
    "audit_note",
    "anomaly",
    "finding",
    "detail_summary",
    "advisory",
)

_RE_EMBEDDED_ACCOUNT = re.compile(
    r"(?i)\b((?:bank\s+)?account(?:\s+(?:no\.?|number))?|a/c(?:\s+no\.?)?)\s*[:#-]?\s*([A-Za-z0-9]{5,})\b"
)
_RE_EMBEDDED_AADHAAR_LABEL = re.compile(
    r"(?i)\b(aadhaar|aadhar|adhaar|uid(?:ai)?)\s*(?:no\.?|number|id)?\s*[:#-]?\s*(\d{4}[\s-]?\d{4}[\s-]?\d{4})\b"
)
_RE_EMBEDDED_AADHAAR_GROUPED = re.compile(
    r"\b(\d{4})([\s-])(\d{4})\2(\d{4})\b"
)


def _norm_col_key(col_name: Any) -> str:
    s = str(col_name or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def is_account_column(col_name: Any) -> bool:
    """Return True if a column holds bank account numbers (excluding counts and heads)."""
    norm = _norm_col_key(col_name)
    if not norm:
        return False
    if norm in _EXPLICIT_DROP_FULL_COLS and "account" in norm:
        return True
    if norm in _ACCOUNT_COL_EXACT:
        return True
    if any(bad in norm for bad in _NON_PII_ACCOUNT_HINTS):
        return False
    tokens = norm.split("_")
    if "account" in tokens or "acct" in tokens or "acc" in tokens or "acno" in tokens:
        return True
    return ("account_no" in norm) or ("bank_acc" in norm) or ("beneficiary_acc" in norm)


def is_aadhaar_column(col_name: Any) -> bool:
    """Return True if a column holds Aadhaar/UIDAI numbers (excluding UUID/GUID)."""
    norm = _norm_col_key(col_name)
    if not norm or "uuid" in norm or "guid" in norm or "count" in norm:
        return False
    return any(hint in norm for hint in _AADHAAR_COL_HINTS)


def is_text_scan_column(col_name: Any) -> bool:
    """Return True if free-text remarks/reason column may embed an account or Aadhaar ID."""
    norm = _norm_col_key(col_name)
    if not norm:
        return False
    return any(hint in norm for hint in _TEXT_SCAN_HINTS)


def is_full_unmasked_duplicate_column(col_name: Any) -> bool:
    """Return True for raw duplicate columns like Bank_Account_Full dropped when masking is ON."""
    return _norm_col_key(col_name) in _EXPLICIT_DROP_FULL_COLS


def _clean_scalar(val: Any) -> str:
    if val is None:
        return ""
    if pd is not None:
        try:
            if pd.isna(val):
                return ""
        except Exception:
            pass
    s = str(val).strip()
    if s.lower() in ("", "nan", "none", "nat", "null"):
        return ""
    if s.endswith(".0") and len(s) > 2:
        prefix = s[:-2]
        if prefix.lstrip("-").isdigit():
            s = prefix
    return s


def mask_account_value(val: Any) -> Any:
    """Mask first 2 and last 2 characters of bank account number (e.g. XX45890012XX)."""
    if val is None:
        return val
    s = _clean_scalar(val)
    if not s:
        return "" if val == "" else val
    if s.upper() in ("N/A", "NA", "NONE", "-", "--"):
        return s

    # Handle compound keys like "Party Name | 314589001234"
    if "|" in s:
        parts = [p.strip() for p in s.split("|")]
        if len(parts) >= 2:
            tail = parts[-1]
            if any(ch.isdigit() for ch in tail):
                parts[-1] = mask_account_value(tail)
                return " | ".join(parts)

    # Preserve already-masked strings cleanly
    if re.fullmatch(r"[Xx*]{2}[A-Za-z0-9_-]*[Xx*]{2}", s) or re.fullmatch(r"[Xx*]{2,}[A-Za-z0-9]{1,4}", s):
        return s

    if len(s) <= 4:
        return "X" * len(s)
    return f"XX{s[2:-2]}XX"


def mask_aadhaar_value(val: Any) -> Any:
    """Mask first 2 and last 2 digits of Aadhaar number (UIDAI 4-4-4 or compact format)."""
    if val is None:
        return val
    s = _clean_scalar(val)
    if not s:
        return "" if val == "" else val
    if s.upper() in ("N/A", "NA", "NONE", "-", "--"):
        return s

    m = _RE_EMBEDDED_AADHAAR_GROUPED.fullmatch(s)
    if m:
        sep = m.group(2)
        return f"XX{m.group(1)[2:]}{sep}{m.group(3)}{sep}{m.group(4)[:2]}XX"

    digits = re.sub(r"[\s-]+", "", s)
    if len(digits) <= 4:
        return "X" * len(digits)
    return f"XX{digits[2:-2]}XX"


def mask_embedded_sensitive_text(text: Any) -> Any:
    """Mask embedded account numbers or Aadhaar numbers inside reason/narration text."""
    if text is None or not isinstance(text, str):
        return text
    s = text
    if not s.strip():
        return text

    def _repl_acc(m: re.Match) -> str:
        prefix = m.group(1)
        token = m.group(2)
        if re.fullmatch(r"[Xx*]{2}[A-Za-z0-9]*[Xx*]{2}", token) or re.fullmatch(r"[Xx*]{2,}[A-Za-z0-9]{1,4}", token):
            return m.group(0)
        return f"{prefix} {mask_account_value(token)}"

    def _repl_uid_label(m: re.Match) -> str:
        return f"{m.group(1)} {mask_aadhaar_value(m.group(2))}"

    def _repl_uid_grouped(m: re.Match) -> str:
        sep = m.group(2)
        return f"XX{m.group(1)[2:]}{sep}{m.group(3)}{sep}{m.group(4)[:2]}XX"

    s = _RE_EMBEDDED_ACCOUNT.sub(_repl_acc, s)
    s = _RE_EMBEDDED_AADHAAR_LABEL.sub(_repl_uid_label, s)
    s = _RE_EMBEDDED_AADHAAR_GROUPED.sub(_repl_uid_grouped, s)
    return s


def classify_columns(col_names: Sequence[Any]) -> List[str]:
    """Classify each column once as 'drop', 'account', 'aadhaar', 'text', or ''."""
    kinds: List[str] = []
    for c in col_names:
        if is_full_unmasked_duplicate_column(c):
            kinds.append("drop")
        elif is_account_column(c):
            kinds.append("account")
        elif is_aadhaar_column(c):
            kinds.append("aadhaar")
        elif is_text_scan_column(c):
            kinds.append("text")
        else:
            kinds.append("")
    return kinds


def mask_cell(val: Any, kind: str) -> Any:
    """Apply pre-classified masking kind to a single cell value."""
    if not kind or val is None:
        return val
    if kind == "account":
        return mask_account_value(val)
    if kind == "aadhaar":
        return mask_aadhaar_value(val)
    if kind == "text":
        return mask_embedded_sensitive_text(val) if isinstance(val, str) else val
    return val


def mask_dataframe(df: Any, mask_sensitive: bool = False, drop_full_account_cols: bool = True) -> Any:
    """
    Return a copy of DataFrame with Account Number and Aadhaar columns masked when
    `mask_sensitive` is True. Returns `df` unchanged when `mask_sensitive` is False.
    """
    if not mask_sensitive or df is None:
        return df

    # Support Polars DataFrame cleanly if passed directly
    is_polars = type(df).__module__.startswith("polars")
    if is_polars:
        pdf = df.to_pandas()
        masked_pdf = mask_dataframe(pdf, mask_sensitive=True, drop_full_account_cols=drop_full_account_cols)
        import polars as pl
        return pl.from_pandas(masked_pdf)

    if not hasattr(df, "columns"):
        return df

    out = df.copy()
    if drop_full_account_cols:
        to_drop = [c for c in out.columns if is_full_unmasked_duplicate_column(c)]
        if to_drop:
            out = out.drop(columns=to_drop, errors="ignore")

    for col in list(out.columns):
        if is_account_column(col):
            out[col] = out[col].map(mask_account_value)
        elif is_aadhaar_column(col):
            out[col] = out[col].map(mask_aadhaar_value)
        elif is_text_scan_column(col):
            out[col] = out[col].map(lambda v: mask_embedded_sensitive_text(v) if isinstance(v, str) else v)
    return out


def mask_records(records: Optional[Iterable[Dict[str, Any]]], mask_sensitive: bool = False) -> List[Dict[str, Any]]:
    """Return masked shallow copies of dict records when `mask_sensitive` is True."""
    items = list(records or [])
    if not mask_sensitive or not items:
        return items

    masked_list: List[Dict[str, Any]] = []
    for rec in items:
        if not isinstance(rec, dict):
            masked_list.append(rec)
            continue
        new_rec: Dict[str, Any] = {}
        for k, v in rec.items():
            if is_full_unmasked_duplicate_column(k):
                continue
            if is_account_column(k):
                new_rec[k] = mask_account_value(v)
            elif is_aadhaar_column(k):
                new_rec[k] = mask_aadhaar_value(v)
            elif is_text_scan_column(k) and isinstance(v, str):
                new_rec[k] = mask_embedded_sensitive_text(v)
            else:
                new_rec[k] = v
        masked_list.append(new_rec)
    return masked_list


def mask_pyarrow_batch_dict(batch_dict: Dict[str, List[Any]], mask_sensitive: bool = False) -> Dict[str, List[Any]]:
    """Mask columnar Arrow batch dict in-place/shallow-copy for Parquet streaming exports."""
    if not mask_sensitive or not batch_dict:
        return batch_dict
    out: Dict[str, List[Any]] = {}
    for col, vals in batch_dict.items():
        if is_full_unmasked_duplicate_column(col):
            continue
        if is_account_column(col):
            out[col] = [str(mask_account_value(v)) if v is not None else None for v in vals]
        elif is_aadhaar_column(col):
            out[col] = [str(mask_aadhaar_value(v)) if v is not None else None for v in vals]
        elif is_text_scan_column(col):
            out[col] = [mask_embedded_sensitive_text(v) if isinstance(v, str) else v for v in vals]
        else:
            out[col] = vals
    return out


def resolve_mask_flag(explicit: Optional[bool], api_obj: Any = None) -> bool:
    """Resolve effective mask flag from explicit call argument or persisted appSettings."""
    if explicit is not None:
        return bool(explicit)
    try:
        settings = getattr(api_obj, "_settings", None)
        if isinstance(settings, dict):
            return bool(settings.get("mask_sensitive_export", False))
    except Exception:
        pass
    return False
