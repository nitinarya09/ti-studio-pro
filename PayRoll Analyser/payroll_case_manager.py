# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Payroll Case Management Layer
Assigns unique Case IDs (e.g. PAY-UC03A-000001), tracks auditor reviews
(Pending Review, Validated, Sustained, Not Sustained, Excluded),
auditor remarks, and persists them across sessions in SQLite and settings.json.
"""

import os
import re
import sqlite3
import datetime
from typing import Dict, Any, List, Optional
import payroll_merge_logic
import payroll_settings_manager

_INITIAL_DB_NAME = payroll_merge_logic.DB_NAME
DB_NAME = _INITIAL_DB_NAME
TABLE_REVIEWS = "payroll_case_reviews"


def _get_db_name() -> str:
    """Resolve current payroll SQLite path dynamically unless explicitly overridden."""
    if DB_NAME != _INITIAL_DB_NAME:
        return DB_NAME
    return getattr(payroll_merge_logic, "DB_NAME", DB_NAME)

VALID_STATUSES = [
    "PENDING_REVIEW",
    "VALIDATED",
    "SUSTAINED",
    "NOT_SUSTAINED",
    "EXCLUDED"
]

STATUS_LABELS = {
    "PENDING_REVIEW": "Pending Review",
    "VALIDATED": "Validated",
    "SUSTAINED": "Sustained",
    "NOT_SUSTAINED": "Not Sustained",
    "EXCLUDED": "Excluded / Legitimate"
}

DECIDED_STATUSES = ("SUSTAINED", "NOT_SUSTAINED", "EXCLUDED", "VALIDATED")


def _slug(value: Any, maxlen: int = 24) -> str:
    """Normalises a value for use inside a stable case identifier."""
    txt = re.sub(r'[^A-Za-z0-9]+', '_', str(value or '')).strip('_').upper()
    return txt[:maxlen]


def build_case_id(uc_code: Any, record: Dict[str, Any]) -> str:
    """
    Builds a deterministic case id from the check code, employee and period.

    Format: PAY-<UC>-<EMPLOYEE>-<PERIOD> (e.g. PAY-CHECK_3-A140407071-2025_04).
    The same record therefore keeps the same id across runs, so auditor decisions
    persist and can be joined back into the exported report.
    """
    rec = record or {}
    uc = _slug(uc_code) or "UC"
    emp = _slug(
        rec.get("Employee_Code") or rec.get("Employee Code") or rec.get("employee_code")
    ) or "NA"
    period = _slug(
        rec.get("Period") or rec.get("period")
        or rec.get("Month_Year") or rec.get("month_year")
        or rec.get("Bill_Date") or rec.get("bill_date")
    ) or "NA"
    return f"PAY-{uc}-{emp}-{period}"


def attach_case_ids(records: List[Dict[str, Any]], uc_code: Any = "") -> List[Dict[str, Any]]:
    """
    Ensures every flagged record carries a `Case_ID` and `UC_Code`.

    Collisions (same employee + period within one check) are disambiguated with
    a numeric suffix so each row remains individually reviewable.
    """
    if not records:
        return records

    seen: Dict[str, int] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        cid = str(rec.get("Case_ID") or rec.get("case_id") or "").strip()
        if not cid:
            base = build_case_id(uc_code, rec)
            count = seen.get(base, 0) + 1
            seen[base] = count
            cid = base if count == 1 else f"{base}-{count}"
            rec["Case_ID"] = cid
        if uc_code and not rec.get("UC_Code"):
            rec["UC_Code"] = str(uc_code)
    return records


def _ensure_reviews_table(conn=None):
    """Ensures the reviews table exists in SQLite, reusing an open connection when given."""
    db_path = _get_db_name()
    if conn is None and not os.path.exists(db_path):
        return
    own_conn = conn is None
    try:
        if own_conn:
            conn = sqlite3.connect(db_path, timeout=30.0)
        cursor = conn.cursor()
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {TABLE_REVIEWS} (
                case_id TEXT PRIMARY KEY,
                uc_code TEXT,
                employee_code TEXT,
                period TEXT,
                status TEXT,
                remark TEXT,
                reviewer TEXT,
                updated_at TEXT
            )
        """)
        if own_conn:
            conn.commit()
    except Exception as e:
        print(f"Error ensuring reviews table: {e}")
    finally:
        if own_conn and conn is not None:
            conn.close()


def load_all_reviews() -> Dict[str, Dict[str, Any]]:
    """Loads all reviews from SQLite and JSON settings."""
    reviews = {}

    # 1. Load from persistent JSON first
    json_reviews = payroll_settings_manager.get_setting("global", "case_reviews")
    if isinstance(json_reviews, dict):
        reviews.update(json_reviews)

    # 2. Overlay from SQLite if available
    db_path = _get_db_name()
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path, timeout=30.0)
            try:
                _ensure_reviews_table(conn)
                cursor = conn.cursor()
                cursor.execute(f"SELECT case_id, uc_code, employee_code, period, status, remark, reviewer, updated_at FROM {TABLE_REVIEWS}")
                rows = cursor.fetchall()
            finally:
                conn.close()
            for r in rows:
                reviews[r[0]] = {
                    "case_id": r[0],
                    "uc_code": r[1],
                    "employee_code": r[2],
                    "period": r[3],
                    "status": r[4],
                    "remark": r[5],
                    "reviewer": r[6],
                    "updated_at": r[7]
                }
        except Exception:
            pass

    return reviews


def save_review(case_id: str, uc_code: str, employee_code: str, period: str, status: str, remark: str = "", reviewer: str = "Auditor") -> bool:
    """Saves or updates an auditor review both in SQLite and JSON settings."""
    status_upper = str(status).upper().strip().replace(" ", "_")
    if status_upper not in VALID_STATUSES:
        status_upper = "PENDING_REVIEW"

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. Save in JSON
    json_reviews = payroll_settings_manager.get_setting("global", "case_reviews")
    if not isinstance(json_reviews, dict):
        json_reviews = {}
    json_reviews[case_id] = {
        "case_id": case_id,
        "uc_code": uc_code,
        "employee_code": str(employee_code),
        "period": str(period),
        "status": status_upper,
        "remark": str(remark or ""),
        "reviewer": str(reviewer or "Auditor"),
        "updated_at": now_str
    }
    payroll_settings_manager.set_setting("global", "case_reviews", json_reviews)

    # 2. Save in SQLite
    db_path = _get_db_name()
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path, timeout=30.0)
            try:
                _ensure_reviews_table(conn)
                cursor = conn.cursor()
                cursor.execute(f"""
                    INSERT INTO {TABLE_REVIEWS} (case_id, uc_code, employee_code, period, status, remark, reviewer, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(case_id) DO UPDATE SET
                        status=excluded.status,
                        remark=excluded.remark,
                        reviewer=excluded.reviewer,
                        updated_at=excluded.updated_at
                """, (case_id, uc_code, str(employee_code), str(period), status_upper, str(remark or ""), str(reviewer or "Auditor"), now_str))
                conn.commit()
            finally:
                conn.close()
        except Exception as e:
            print(f"Error saving review to SQLite: {e}")

    return True


def enrich_flagged_records(records: List[Dict[str, Any]], uc_code: str = "") -> List[Dict[str, Any]]:
    """
    Returns records cleanly without cluttering them with Case_ID or review status columns.
    """
    if not records:
        return []
    return records


def get_all_cases_summary() -> Dict[str, Any]:
    """Computes global review statistics across all cases."""
    reviews = load_all_reviews()
    counts = {
        "total_reviewed": len(reviews),
        "pending": 0,
        "validated": 0,
        "sustained": 0,
        "not_sustained": 0,
        "excluded": 0
    }
    for rev in reviews.values():
        st = rev.get("status", "PENDING_REVIEW")
        if st == "SUSTAINED":
            counts["sustained"] += 1
        elif st == "NOT_SUSTAINED":
            counts["not_sustained"] += 1
        elif st == "VALIDATED":
            counts["validated"] += 1
        elif st == "EXCLUDED":
            counts["excluded"] += 1
        else:
            counts["pending"] += 1
    return counts
