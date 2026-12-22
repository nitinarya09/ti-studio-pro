# -*- coding: utf-8 -*-
"""
TI Studio Pro — Centralized DDO Resolution Helper
Provides high-speed extraction of official DDO Codes and lookup of
official DDO Names from the bundled MP Treasury DDO directory (ddo.txt).
"""

import os
import sys
import re
import functools

_DDO_MAP = None
_DDO_REGEX = re.compile(r'(?:^|[_/\-\s])(\d{7,10})(?:[_/\-\s\.]|$)')


def get_ddo_master_map() -> dict:
    """
    Loads and returns the in-memory dictionary of {ddo_code: ddo_name}
    from the bundled POL Downloader/ddo.txt file.
    """
    global _DDO_MAP
    if _DDO_MAP is not None:
        return _DDO_MAP

    _DDO_MAP = {}
    candidates = [
        os.path.join(os.path.dirname(__file__), "..", "POL Downloader", "ddo.txt"),
        os.path.join(os.path.dirname(__file__), "ddo.txt"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "POL Downloader", "ddo.txt"),
        os.path.join(os.getcwd(), "POL Downloader", "ddo.txt"),
        os.path.join(os.path.dirname(sys.executable), "POL Downloader", "ddo.txt"),
    ]

    ddo_file = None
    for p in candidates:
        if os.path.isfile(p):
            ddo_file = os.path.abspath(p)
            break

    if ddo_file:
        try:
            with open(ddo_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if "-" in line and not line.startswith("="):
                        parts = line.split("-", 1)
                        c = parts[0].strip()
                        n = parts[1].strip()
                        if c.isdigit():
                            _DDO_MAP[c] = n
        except Exception as e:
            print(f"[ddo_helper] Notice loading ddo.txt: {e}")

    return _DDO_MAP


@functools.lru_cache(maxsize=4096)
def extract_ddo_code(val) -> str:
    """
    Extracts a 7-10 digit DDO code from a filename, column value, or code string.
    e.g. 'Raw_File_RIS_2902003008_Jul_2024.xlsx' -> '2902003008'
    """
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "-", "unknown"):
        return ""

    # Direct digit match
    if s.isdigit() and 7 <= len(s) <= 10:
        return s

    # Regex search
    m = _DDO_REGEX.search(s)
    if m:
        return m.group(1)

    # Fallback to general digit sequence if any
    digits = re.findall(r'\d{7,10}', s)
    if digits:
        return digits[0]

    return ""


_DDO_HEADER_REGEX = re.compile(r'(?:^|[\s_])(\d{7,10})\s*[:\-]\s*([^>]+?)(?:\s*>>|$)')


def extract_ddo_info_from_text(val: str) -> tuple:
    """
    Extracts (ddo_code, ddo_name) from a section header string in raw POL files.
    e.g. '2902003008 : Block Education Officer (Begumganj), RAISEN >> BANK OF BARODA >> DHAR BRANCH'
    returns ('2902003008', 'Block Education Officer (Begumganj), RAISEN')
    """
    if val is None or not isinstance(val, str):
        return "", ""
    s = val.strip()
    if not s or s.lower() in ("nan", "none", "null", "total", "-", "nil"):
        return "", ""

    m = _DDO_HEADER_REGEX.search(s)
    if m:
        code = m.group(1).strip()
        name = m.group(2).strip(' -:\t\r\n')
        if not name or len(name) < 2 or name.isdigit():
            name = get_ddo_name(code)
        return code, name

    # If string starts with 7-10 digits followed by optional name
    m2 = re.match(r'^(\d{7,10})(?:\s*[:\-]\s*(.*))?$', s)
    if m2:
        code = m2.group(1).strip()
        name = m2.group(2).strip(' -:\t\r\n') if m2.group(2) else ""
        if not name or len(name) < 2:
            name = get_ddo_name(code)
        return code, name

    return "", ""


@functools.lru_cache(maxsize=4096)
def get_ddo_name(ddo_code: str) -> str:
    """
    Returns the human-readable official DDO name from ddo.txt,
    or falls back to an empty string if unknown.
    """
    if not ddo_code:
        return ""
    code_str = str(ddo_code).strip()
    m_map = get_ddo_master_map()
    if code_str in m_map:
        return m_map[code_str]

    # Try extracted code
    code_clean = extract_ddo_code(code_str)
    if code_clean in m_map:
        return m_map[code_clean]

    return ""


def resolve_ddo(val) -> tuple:
    """
    Returns (ddo_code, ddo_name) tuple for any given raw value / filename.
    """
    code = extract_ddo_code(val)
    name = get_ddo_name(code)
    return code, name


CANONICAL_PRIORITY_ORDER = [
    # 1. Primary identifier
    ("account", ["account_number", "account number", "account_no", "account no", "acc_no", "acc_number", "account"]),
    # 2. Beneficiary Name
    ("name", ["party_name", "party name", "beneficiary_name", "beneficiary name", "party", "beneficiary", "name"]),
    # 3. Amount (Transaction / Exemplar amount)
    ("amount", ["amount_paid", "amount paid", "amount", "amt_paid", "amt", "amount paid (rs.)"]),
    # 4. Transaction Count
    ("tx_count", ["tx_count", "transaction_count", "transaction count", "count", "number_of_gpf_bills", "number_of_ddos", "total_bills", "bill_count", "transactions"]),
    # 5. Deviation
    ("deviation", ["deviation", "max_deviation", "deviation_pct", "dev"]),
    # 6. Party Share / DDO Share
    ("party_share", ["party_share_pct", "party share", "party_share", "ddo_share_pct", "ddo share %", "share_pct", "share"]),
    # 7. Summary Total Amounts
    ("total_amount", ["total_amount_paid", "total amount paid", "total_amount", "total amount", "total_account_disbursed", "name_total_amount", "ddo_total_amount", "bracket_total_amount", "total_repeated_amount"]),
    # 8. Summary Meta / Clustering
    ("summary_metrics", ["beneficiary_cluster", "cluster", "threshold_bracket", "bracket", "total_split_bills", "n_groups", "unique_vouchers"]),
    # 9. Date of Payment
    ("date", ["date_of_payment", "date of payment", "payment_date", "payment date", "date"]),
    # 10. Voucher Number
    ("voucher", ["voucher_number", "voucher number", "raw_voucher_number", "voucher_no_full", "voucher"]),
    # 11. Detailed voucher number columns (POL strictly, no VLC)
    ("treasury", ["treasury", "treasury_code"]),
    ("major_head", ["major_head", "major head", "mh"]),
    ("month", ["month"]),
    ("year", ["year"]),
    ("voucher_no", ["voucher_no", "voucher no"]),
    # 12. Bill Type
    ("bill_type", ["bill_type", "bill type", "type_of_bill", "bill_category"]),
    # 13. DDO Code
    ("ddo_code", ["ddo_code", "ddo code", "ddocode", "ddo_cd", "ddo", "ddo_no"]),
    # 14. DDO Name
    ("ddo_name", ["ddo_name", "ddo name", "ddoname", "ddo_desc", "ddo_description"]),
    # 15. IFSC Code
    ("ifsc", ["ifsc_code", "ifsc code", "ifsc", "ifsc_no"]),
    # 16. Party Code
    ("party_code", ["party_code", "party code", "party_id", "beneficiary_code"]),
    # 17. Secondary transaction fields
    ("payment_mode", ["payment_mode", "payment mode", "mode"]),
    ("bill_ref", ["bill_reference_no", "bill reference no", "bill_ref_no", "bill_ref"]),
    ("advice", ["advice_number", "advice number", "advice_no"]),
    ("cheque", ["cheque_number", "cheque number", "cheque_no"]),
    ("efile", ["efile_number", "efile number", "efile_no"]),
    ("utr", ["utr_number", "utr number", "utr_no"]),
    # 18. VLC Detailed Classification fields (isolated after secondary transaction fields, before Source_File)
    ("vlc_sec_mhcd", ["vlc_sec_mhcd", "sec_mhcd", "vlc_major_head"]),
    ("vlc_vou_no", ["vlc_vou_no", "vlc_voucher_no"]),
    ("vlc_month", ["vlc_month"]),
    ("vlc_year", ["vlc_year"]),
    ("vlc_gncd", ["vlc_gncd", "gncd", "vlc_grant_no"]),
    ("vlc_ghcd", ["vlc_ghcd", "ghcd", "vlc_group_head"]),
    ("vlc_shcd", ["vlc_shcd", "shcd", "vlc_scheme_head"]),
    ("vlc_dhcd", ["vlc_dhcd", "dhcd", "vlc_detail_head"]),
    ("vlc_sdcd", ["vlc_sdcd", "sdcd", "vlc_sub_detail_head"]),
    ("vlc_amount", ["vlc_amount", "vlc_amt"]),
    ("vlc_refund", ["vlc_refund"]),
    ("vlc_ddo_cd", ["vlc_ddo_cd", "vlc_ddo"]),
]


def canonical_column_sort(columns, prioritize_ddo=False, drop_synonyms=True) -> list:
    """
    Sorts a collection of column names according to the system canonical priority:
    Account Number, Beneficiary Name, Amount, Transaction Count, Deviation, Party Share,
    Date of Payment, Voucher Number, Decomposed voucher columns (POL strictly), Bill Type,
    DDO Code, DDO Name, IFSC Code, etc., with VLC details isolated before Source_File.
    If prioritize_ddo is True, DDO Code and DDO Name are placed immediately after Account Number.
    If drop_synonyms is True, duplicate synonym columns (e.g. Account_Number when Account Number is present)
    are skipped to avoid duplicate columns in UI tables.
    """
    cols = list(columns)
    ordered = []
    seen = set()
    seen_groups = set()
    seen_norm = set()

    order_tuples = list(CANONICAL_PRIORITY_ORDER)
    if prioritize_ddo:
        ddo_items = [item for item in order_tuples if item[0] in ("ddo_code", "ddo_name")]
        non_ddo = [item for item in order_tuples if item[0] not in ("ddo_code", "ddo_name")]
        try:
            acc_idx = next(i for i, item in enumerate(non_ddo) if item[0] == "account")
            order_tuples = non_ddo[:acc_idx + 1] + ddo_items + non_ddo[acc_idx + 1:]
        except StopIteration:
            order_tuples = ddo_items + non_ddo

    for group_key, aliases in order_tuples:
        for c in cols:
            if c in seen:
                continue
            c_str = str(c).strip()
            c_clean = c_str.lower().replace(".", "").replace("-", "_").replace(" ", "_")
            c_norm = re.sub(r'[\s_\-\.]+', '', c_str.lower())

            if c_clean in aliases or c_str.lower() in aliases:
                # If drop_synonyms is True and this semantic group or exact norm has already matched:
                if drop_synonyms and (group_key in seen_groups or c_norm in seen_norm):
                    seen.add(c)
                    continue

                ordered.append(c)
                seen.add(c)
                seen_groups.add(group_key)
                seen_norm.add(c_norm)

    source_cols = []
    for c in cols:
        if c not in seen:
            c_str = str(c).strip()
            c_norm = re.sub(r'[\s_\-\.]+', '', c_str.lower())
            if drop_synonyms and c_norm in seen_norm:
                seen.add(c)
                continue
            if c_str.lower().replace(" ", "_") in ("source_file", "source file", "source", "raw_file"):
                source_cols.append(c)
            elif not c_str.startswith("_"):
                ordered.append(c)
                seen.add(c)
                seen_norm.add(c_norm)

    ordered.extend(source_cols)
    return ordered


def get_duckdb_ddo_code_expr(source_col: str, ddo_col: str = None) -> str:
    """
    Generates a DuckDB SQL expression that extracts the 7-10 digit DDO Code.
    """
    if ddo_col and source_col and ddo_col != source_col:
        return f"""COALESCE(
            NULLIF(regexp_extract(CAST("{ddo_col}" AS VARCHAR), '(\\d{{7,10}})', 1), ''),
            NULLIF(trim(CAST("{ddo_col}" AS VARCHAR)), ''),
            NULLIF(regexp_extract(CAST("{source_col}" AS VARCHAR), '(\\d{{7,10}})', 1), ''),
            trim(CAST("{source_col}" AS VARCHAR))
        )"""
    col = ddo_col or source_col
    return f"""COALESCE(
        NULLIF(regexp_extract(CAST("{col}" AS VARCHAR), '(\\d{{7,10}})', 1), ''),
        trim(CAST("{col}" AS VARCHAR))
    )"""
