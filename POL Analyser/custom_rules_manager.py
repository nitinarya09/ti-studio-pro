# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.1 — Dynamic Custom Rules Manager (Next-Level Edition)
Allows auditors to define, edit, test, and execute custom audit checks
across 4 Audit Archetypes:
1. Field Filter & Threshold
2. Near-Duplicate & Deviation Hunter (with deviation tolerance slider)
3. Cross-Entity Conflict (Ghost/Mule Accounts, Multi-DDOs)
4. Frequency & Aggregation Anomaly (Disbursal Bursts)

Includes 1-Click Recipe Library and CAG Audit Pro-Tips.
Stored in custom_rules.json in the application root directory.
"""
import os
import re
import json
import ast
import math
import threading
import ctypes
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import duckdb
import pandas as pd
import numpy as np
from datetime import datetime

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if os.path.basename(_SCRIPT_DIR) == "POL Analyser":
    _BASE_DIR = os.path.dirname(_SCRIPT_DIR)
else:
    _BASE_DIR = _SCRIPT_DIR

CUSTOM_RULES_FILE = os.path.join(_BASE_DIR, "custom_rules.json")

PRESET_RECIPES = [
    {
        "id": "recipe_tender_splitting",
        "name": "Tender Splitting Evasion (Rs 48,000 - 49,999)",
        "description": "Detects repetitive disbursements strictly between Rs 48,000 and 49,999 structured to circumvent public tender quotation limits.",
        "risk_level": "HIGH",
        "rule_type": "filter",
        "criteria": [
            {"id": 1, "field": "Amount_Paid", "operator": "between", "val1": "48000", "val2": "49999"}
        ],
        "match_mode": "AND",
        "condition": "TRY_CAST(regexp_replace(CAST(Amount_Paid AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE) BETWEEN 48000 AND 49999"
    },
    {
        "id": "recipe_near_duplicate",
        "name": "Near-Duplicate Invoices (1.0% Deviation Tolerance)",
        "description": "Identifies payments into the same bank account where amounts differ by less than 1.0% (e.g. Rs 5,00,000 vs 4,95,000 or 5,05,000).",
        "risk_level": "HIGH",
        "rule_type": "deviation",
        "archetype_config": {
            "group_field": "Account_Number",
            "amount_field": "Amount_Paid",
            "deviation_pct": 1.0
        },
        "criteria": [],
        "match_mode": "AND",
        "condition": ""
    },
    {
        "id": "recipe_mule_accounts",
        "name": "Mule / Conduit Accounts (1 Acc, 3+ Distinct Names)",
        "description": "Flags single bank accounts receiving treasury payments under 3 or more distinct beneficiary names (indicative of conduit or ghost accounts).",
        "risk_level": "HIGH",
        "rule_type": "conflict",
        "archetype_config": {
            "group_field": "Account_Number",
            "distinct_field": "Party_Name",
            "min_distinct": 3
        },
        "criteria": [],
        "match_mode": "AND",
        "condition": ""
    },
    {
        "id": "recipe_march_rush",
        "name": "March Rush Spending (March 21-31 Year-End)",
        "description": "Flags transactions disbursed in the final 10 days of the financial year (March 21 to March 31), prone to hasty budget exhaustion.",
        "risk_level": "MEDIUM",
        "rule_type": "filter",
        "criteria": [
            {"id": 1, "field": "Date_of_Payment", "operator": "is_march", "val1": "", "val2": ""}
        ],
        "match_mode": "AND",
        "condition": "EXTRACT(MONTH FROM COALESCE(TRY_STRPTIME(Date_of_Payment, '%d/%m/%Y'), TRY_STRPTIME(Date_of_Payment, '%d-%m-%Y'), TRY_CAST(Date_of_Payment AS DATE))) = 3 AND EXTRACT(DAY FROM COALESCE(TRY_STRPTIME(Date_of_Payment, '%d/%m/%Y'), TRY_STRPTIME(Date_of_Payment, '%d-%m-%Y'), TRY_CAST(Date_of_Payment AS DATE))) >= 21"
    },
    {
        "id": "recipe_multi_ddo",
        "name": "Multi-DDO Collusion (1 Account across 2+ DDOs)",
        "description": "Detects bank accounts receiving funds from 2 or more distinct Drawing & Disbursing Officers (DDOs), indicating cross-department vendor collusion.",
        "risk_level": "HIGH",
        "rule_type": "conflict",
        "archetype_config": {
            "group_field": "Account_Number",
            "distinct_field": "DDO_Code",
            "min_distinct": 2
        },
        "criteria": [],
        "match_mode": "AND",
        "condition": ""
    },
    {
        "id": "recipe_high_frequency",
        "name": "High-Frequency Disbursals (8+ Payments per Account)",
        "description": "Flags bank accounts receiving 8 or more individual payments in the audit period.",
        "risk_level": "MEDIUM",
        "rule_type": "aggregation",
        "archetype_config": {
            "group_field": "Account_Number",
            "amount_field": "Amount_Paid",
            "min_count": 8,
            "min_sum": 0
        },
        "criteria": [],
        "match_mode": "AND",
        "condition": ""
    },
    {
        "id": "recipe_high_value_sanction",
        "name": "High-Value Payments (Rs 10 Lakhs & Above)",
        "description": "Flags all individual disbursements exceeding Rs 10,00,000 for mandatory senior officer sanction verification.",
        "risk_level": "HIGH",
        "rule_type": "filter",
        "criteria": [
            {"id": 1, "field": "Amount_Paid", "operator": "gte", "val1": "1000000", "val2": ""}
        ],
        "match_mode": "AND",
        "condition": "TRY_CAST(regexp_replace(CAST(Amount_Paid AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE) >= 1000000"
    },
    {
        "id": "recipe_weekend_payments",
        "name": "Weekend / Non-Working Day Payments",
        "description": "Detects transactions with payment dates recorded on Sunday (unauthorized off-hours treasury processing).",
        "risk_level": "MEDIUM",
        "rule_type": "filter",
        "criteria": [
            {"id": 1, "field": "Date_of_Payment", "operator": "is_sunday", "val1": "", "val2": ""}
        ],
        "match_mode": "AND",
        "condition": "dayofweek(COALESCE(TRY_STRPTIME(Date_of_Payment, '%d/%m/%Y'), TRY_STRPTIME(Date_of_Payment, '%d-%m-%Y'), TRY_CAST(Date_of_Payment AS DATE))) IN (0, 7)"
    },
    {
        "id": "recipe_python_weekend_highval",
        "name": "Python Script: Weekend High-Value Disbursals (> 5 Lakhs)",
        "description": "Uses Python pandas to detect payments exceeding 5 Lakhs disbursed on Saturdays or Sundays.",
        "risk_level": "HIGH",
        "rule_type": "python",
        "python_code": "# Custom Python Audit Rule\\n# df: Input DataFrame with POL transaction columns (Amount_Paid, Date_of_Payment, etc.)\\n# pd, np, re, datetime are pre-imported\\n\\ndef audit_check(df):\\n    d_col = 'Date_of_Payment' if 'Date_of_Payment' in df.columns else None\\n    if not d_col:\\n        return pd.DataFrame()\\n    \\n    dates = pd.to_datetime(df[d_col], format='%d/%m/%Y', errors='coerce')\\n    amounts = pd.to_numeric(df['Amount_Paid'], errors='coerce').fillna(0)\\n    \\n    # Flag payments >= 500,000 on Saturday (5) or Sunday (6)\\n    is_weekend = dates.dt.dayofweek.isin([5, 6])\\n    is_high_val = amounts >= 500000\\n    \\n    flagged = df[is_weekend & is_high_val].copy()\\n    return flagged\\n"
    }
]

DEFAULT_CUSTOM_RULES = [
    {
        "id": "custom_1",
        "name": "High-Value Payments (Rs 10 Lakhs & Above)",
        "description": "Flags all individual payments exceeding Rs 10,00,000 for mandatory senior management sanction and voucher verification.",
        "risk_level": "HIGH",
        "rule_type": "filter",
        "condition": "TRY_CAST(regexp_replace(CAST(Amount_Paid AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE) >= 1000000",
        "match_mode": "AND",
        "criteria": [
            {"id": 1, "field": "Amount_Paid", "operator": "gte", "val1": "1000000", "val2": ""}
        ],
        "enabled": True,
        "created_at": "2026-01-01 00:00:00"
    },
    {
        "id": "custom_2",
        "name": "Near-Duplicate Invoices (1.0% Deviation)",
        "description": "Identifies payments into the same bank account where amounts differ by less than 1.0% (e.g. Rs 5,00,000 vs 4,95,000 or 5,05,000).",
        "risk_level": "HIGH",
        "rule_type": "deviation",
        "archetype_config": {
            "group_field": "Account_Number",
            "amount_field": "Amount_Paid",
            "deviation_pct": 1.0
        },
        "condition": "",
        "match_mode": "AND",
        "criteria": [],
        "enabled": True,
        "created_at": "2026-01-01 00:00:00"
    }
]


def load_custom_rules() -> list:
    """Loads custom audit rules from custom_rules.json."""
    if os.path.exists(CUSTOM_RULES_FILE):
        try:
            with open(CUSTOM_RULES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception as e:
            print(f"Error loading custom rules: {e}")
    save_custom_rules(DEFAULT_CUSTOM_RULES)
    return DEFAULT_CUSTOM_RULES


def save_custom_rules(rules: list) -> bool:
    """Saves custom audit rules list to custom_rules.json."""
    try:
        with open(CUSTOM_RULES_FILE, "w", encoding="utf-8") as f:
            json.dump(rules, f, indent=4, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"Error saving custom rules: {e}")
        return False


def get_preset_recipes() -> list:
    return PRESET_RECIPES


def get_custom_rule(rule_id: str) -> dict | None:
    rules = load_custom_rules()
    for r in rules:
        if str(r.get("id")) == str(rule_id):
            return r
    return None


def save_or_update_rule(rule_data: dict) -> dict:
    rules = load_custom_rules()
    rule_id = str(rule_data.get("id") or "").strip()
    
    if not rule_id:
        existing_ids = set(str(r.get("id")) for r in rules)
        idx = 1
        while f"custom_{idx}" in existing_ids:
            idx += 1
        rule_id = f"custom_{idx}"
        rule_data["id"] = rule_id

    rule_data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if "created_at" not in rule_data:
        rule_data["created_at"] = rule_data["updated_at"]

    updated = False
    for i, r in enumerate(rules):
        if str(r.get("id")) == rule_id:
            rules[i] = rule_data
            updated = True
            break
            
    if not updated:
        rules.append(rule_data)

    save_custom_rules(rules)
    return {"status": "success", "rule": rule_data}


def delete_custom_rule(rule_id: str) -> bool:
    rules = load_custom_rules()
    filtered = [r for r in rules if str(r.get("id")) != str(rule_id)]
    if len(filtered) != len(rules):
        save_custom_rules(filtered)
        return True
    return False


def _build_duckdb_connection(db_name_or_df, table_name="ddo_payments"):
    con = duckdb.connect()
    try:
        import hardware_config
        hardware_config.configure_duckdb_connection(con)
    except Exception:
        try:
            con.execute("PRAGMA memory_limit='4GB'; PRAGMA threads=4;")
        except Exception:
            pass
    if isinstance(db_name_or_df, pd.DataFrame):
        con.register("pol_data", db_name_or_df)
        table_ref = "pol_data"
        cols = list(db_name_or_df.columns)
    else:
        db_path = os.path.abspath(str(db_name_or_df)).replace('\\', '/')
        if not os.path.exists(db_path):
            raise FileNotFoundError(f"Database not found: {db_path}")
        try:
            import merge_logic
            merge_logic.ensure_decomposed_voucher_columns(db_path, table_name)
        except Exception:
            pass
        con.execute(f"ATTACH '{db_path}' AS sqldb (TYPE SQLITE);")
        table_ref = f'sqldb."{table_name}"'
        cols = [r[1] for r in con.execute(f"PRAGMA table_info('{table_ref}')").fetchall()]
    return con, table_ref, cols


def _resolve_col_name(cols: list, target_name: str) -> str:
    target_clean = target_name.lower().replace(" ", "").replace("_", "").replace(".", "")
    for c in cols:
        if c.lower().replace(" ", "").replace("_", "").replace(".", "") == target_clean:
            return c
    for c in cols:
        if target_clean in c.lower().replace(" ", "").replace("_", "").replace(".", ""):
            return c
    return target_name


def build_rule_base_query(rule_dict: dict, table_ref: str, cols: list) -> tuple[str | None, str | None]:
    """
    Compiles any of the 4 audit archetypes into DuckDB SQL.
    Returns (sql_query, error_string)
    """
    rule_type = str(rule_dict.get("rule_type") or "filter").lower()
    condition = str(rule_dict.get("condition") or "").strip()
    config = rule_dict.get("archetype_config") or {}

    amt_col = _resolve_col_name(cols, config.get("amount_field") or "Amount_Paid")
    acc_col = _resolve_col_name(cols, config.get("group_field") or "Account_Number")

    if rule_type == "deviation":
        grp_fld = _resolve_col_name(cols, config.get("group_field") or acc_col)
        amt_fld = _resolve_col_name(cols, config.get("amount_field") or amt_col)
        try:
            dev_pct = float(config.get("deviation_pct", 1.0))
        except Exception:
            dev_pct = 1.0

        where_extra = f" AND ({condition})" if condition else ""

        sql = f"""
        WITH base_sorted AS (
            SELECT *,
                   TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE) as _norm_amt,
                   LAG(TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE)) 
                       OVER (PARTITION BY "{grp_fld}" ORDER BY TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE)) as _prev_amt,
                   LEAD(TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE)) 
                       OVER (PARTITION BY "{grp_fld}" ORDER BY TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE)) as _next_amt
            FROM {table_ref}
            WHERE "{grp_fld}" IS NOT NULL AND "{amt_fld}" IS NOT NULL{where_extra}
        ),
        matched_rows AS (
            SELECT * EXCLUDE(_norm_amt, _prev_amt, _next_amt)
            FROM base_sorted
            WHERE (_prev_amt IS NOT NULL AND ABS(_norm_amt - _prev_amt) <= (_norm_amt * ({dev_pct} / 100.0)))
               OR (_next_amt IS NOT NULL AND ABS(_next_amt - _norm_amt) <= (_next_amt * ({dev_pct} / 100.0)))
        )
        SELECT * FROM matched_rows
        """
        return sql, None

    elif rule_type == "conflict":
        grp_fld = _resolve_col_name(cols, config.get("group_field") or acc_col)
        dist_fld = _resolve_col_name(cols, config.get("distinct_field") or "Party_Name")
        try:
            min_dist = int(config.get("min_distinct", 2))
        except Exception:
            min_dist = 2
        where_extra = f" AND ({condition})" if condition else ""

        sql = f"""
        WITH conflicting_groups AS (
            SELECT CAST("{grp_fld}" AS VARCHAR) as _grp
            FROM {table_ref}
            WHERE "{grp_fld}" IS NOT NULL AND "{dist_fld}" IS NOT NULL{where_extra}
            GROUP BY CAST("{grp_fld}" AS VARCHAR)
            HAVING count(DISTINCT TRIM(CAST("{dist_fld}" AS VARCHAR))) >= {min_dist}
        )
        SELECT * FROM {table_ref}
        WHERE CAST("{grp_fld}" AS VARCHAR) IN (SELECT _grp FROM conflicting_groups){where_extra}
        """
        return sql, None

    elif rule_type == "aggregation":
        grp_fld = _resolve_col_name(cols, config.get("group_field") or acc_col)
        amt_fld = _resolve_col_name(cols, config.get("amount_field") or amt_col)
        try:
            min_cnt = int(config.get("min_count", 2))
        except Exception:
            min_cnt = 2
        try:
            min_sum = float(config.get("min_sum", 0))
        except Exception:
            min_sum = 0.0
        where_extra = f" AND ({condition})" if condition else ""

        sql = f"""
        WITH burst_groups AS (
            SELECT CAST("{grp_fld}" AS VARCHAR) as _grp
            FROM {table_ref}
            WHERE "{grp_fld}" IS NOT NULL{where_extra}
            GROUP BY CAST("{grp_fld}" AS VARCHAR)
            HAVING count(*) >= {min_cnt}
               AND COALESCE(sum(TRY_CAST(regexp_replace(CAST("{amt_fld}" AS VARCHAR), '[^0-9.]', '', 'g') AS DOUBLE)), 0) >= {min_sum}
        )
        SELECT * FROM {table_ref}
        WHERE CAST("{grp_fld}" AS VARCHAR) IN (SELECT _grp FROM burst_groups){where_extra}
        """
        return sql, None

    else:
        # Standard Filter
        if not condition:
            return None, "Rule criteria condition is empty."
        sql = f"SELECT * FROM {table_ref} WHERE ({condition})"
        return sql, None


def validate_rule_condition(condition_str: str, db_name_or_df, table_name="ddo_payments") -> dict:
    if not condition_str or not condition_str.strip():
        return {"valid": False, "error": "Condition expression cannot be empty."}
    try:
        con, table_ref, _ = _build_duckdb_connection(db_name_or_df, table_name)
        test_sql = f"EXPLAIN SELECT * FROM {table_ref} WHERE ({condition_str}) LIMIT 1;"
        con.execute(test_sql)
        con.close()
        return {"valid": True}
    except Exception as e:
        return {"valid": False, "error": str(e)}


SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bin": bin,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "format": format,
    "hex": hex,
    "int": int,
    "isinstance": isinstance,
    "issubclass": issubclass,
    "iter": iter,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "next": next,
    "oct": oct,
    "ord": ord,
    "pow": pow,
    "print": print,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "type": type,
    "zip": zip,
    "True": True,
    "False": False,
    "None": None,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "IndexError": IndexError,
    "KeyError": KeyError,
    "Exception": Exception,
}

DISALLOWED_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "globals", "locals",
    "getattr", "setattr", "delattr", "breakpoint", "input", "exit", "quit",
    "help", "memoryview", "super"
}


def validate_python_script_ast(script_code: str) -> None:
    """
    Parses and inspects AST of user-defined audit script to ensure security sandbox compliance.
    Rejects module imports, dunder attribute access, and prohibited built-in function calls.
    """
    try:
        tree = ast.parse(script_code)
    except SyntaxError as se:
        raise ValueError(f"Python script syntax error (line {se.lineno}): {se.msg}")

    for node in ast.walk(tree):
        # 1. Reject import statements (import os, sys, etc.)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mod_name = getattr(node, "module", None) or ", ".join(alias.name for alias in getattr(node, "names", []))
            raise PermissionError(
                f"Security Sandbox: Module import ('{mod_name}') is strictly prohibited in custom audit scripts. "
                "Standard data libraries (pd, np, re, datetime, math) and the dataset 'df' are already pre-loaded."
            )

        # 2. Reject dunder attribute exploration (__class__, __subclasses__, __globals__, etc.)
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                raise PermissionError(
                    f"Security Sandbox: Access to internal attribute '{node.attr}' is prohibited in custom audit scripts."
                )

        # 3. Reject dangerous function calls (open(), eval(), exec(), __import__(), etc.)
        if isinstance(node, ast.Call):
            func = node.func
            func_name = None
            if isinstance(func, ast.Name):
                func_name = func.id
            elif isinstance(func, ast.Attribute):
                func_name = func.attr

            if func_name in DISALLOWED_NAMES:
                raise PermissionError(
                    f"Security Sandbox: Call to '{func_name}()' is prohibited for system security."
                )


def _run_python_script(script_code: str, df: pd.DataFrame, timeout_seconds: int = 30) -> pd.DataFrame:
    """Safely executes custom Python check script within an AST-validated sandbox and returns resulting DataFrame."""
    if not script_code or not script_code.strip():
        raise ValueError("Python script cannot be empty.")

    # Unescape literal newlines if passed from JSON with escaped newlines
    if "\\n" in script_code and "\n" not in script_code:
        script_code = script_code.replace("\\n", "\n").replace("\\t", "    ")

    # Strict AST security inspection before execution
    validate_python_script_ast(script_code)

    exec_globals = {
        "__builtins__": SAFE_BUILTINS,
        "pd": pd,
        "np": np,
        "re": re,
        "datetime": datetime,
        "math": math,
        "df": df.copy() if df is not None else pd.DataFrame()
    }
    exec_locals = {}

    import threading
    import ctypes

    worker_tid = None

    def _execute_wrapper():
        nonlocal worker_tid
        worker_tid = threading.get_ident()
        # Execute user code with globals providing standard audit libraries
        exec(script_code, exec_globals, exec_locals)

        result = None
        # Check both locals and globals
        combined = dict(exec_globals)
        combined.update(exec_locals)

        if "audit_check" in combined and callable(combined["audit_check"]):
            result = combined["audit_check"](df)
        elif "result_df" in combined and isinstance(combined["result_df"], pd.DataFrame):
            result = combined["result_df"]
        elif "flagged_df" in combined and isinstance(combined["flagged_df"], pd.DataFrame):
            result = combined["flagged_df"]
        else:
            raise ValueError("Script must define 'def audit_check(df): return flagged_df' or assign 'result_df'.")

        if not isinstance(result, pd.DataFrame):
            raise TypeError(f"Expected a pandas DataFrame, got {type(result).__name__}")

        # Enforce global exclusions on the result
        try:
            import merge_logic
            result = merge_logic._apply_global_exclusions(result)
        except Exception:
            pass

        return result

    # Execute with timeout watchdog to prevent infinite loops from locking the thread
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(_execute_wrapper)
        return future.result(timeout=timeout_seconds)
    except TimeoutError:
        if worker_tid:
            try:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_ulong(worker_tid), ctypes.py_object(TimeoutError)
                )
            except Exception:
                pass
        executor.shutdown(wait=False, cancel_futures=True)
        raise TimeoutError(f"Custom Python script timed out after {timeout_seconds} seconds. Please check for infinite loops or excessive computation.")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def test_python_rule(rule_dict: dict, db_name_or_df, table_name="ddo_payments") -> dict:
    """Tests a Python script rule and returns sample matches and stats."""
    try:
        if isinstance(db_name_or_df, pd.DataFrame):
            df = db_name_or_df
        else:
            import merge_logic
            df = merge_logic.get_cached_df(db_name_or_df, table_name, apply_exclusions=True)

        code = rule_dict.get("python_code") or rule_dict.get("code") or ""
        flagged = _run_python_script(code, df)

        amt_col = next((c for c in flagged.columns if "amount" in c.lower() or "amt" in c.lower()), "Amount_Paid")
        total_count = len(flagged)
        total_amount = float(pd.to_numeric(flagged[amt_col], errors="coerce").fillna(0).sum()) if (amt_col in flagged.columns and not flagged.empty) else 0.0

        sample_df = flagged.head(5)
        sample_records = sample_df.to_dict(orient="records") if not sample_df.empty else []

        return {
            "status": "success",
            "total_count": total_count,
            "total_amount": total_amount,
            "sample_rows": sample_records,
            "columns": list(flagged.columns) if not flagged.empty else (list(df.columns)[:8] if df is not None else [])
        }
    except Exception as e:
        return {"error": str(e)}


def execute_python_rule(rule_dict: dict, db_name_or_df, table_name="ddo_payments") -> dict:
    """Executes a Python script rule for the full audit run."""
    rule_id = str(rule_dict.get("id", "custom_py_rule"))
    rule_name = rule_dict.get("name", "Custom Python Audit Check")
    description = rule_dict.get("description", "User-defined Python audit check.")
    risk_level = str(rule_dict.get("risk_level", "MEDIUM")).upper()

    try:
        if isinstance(db_name_or_df, pd.DataFrame):
            df = db_name_or_df
        else:
            import merge_logic
            df = merge_logic.get_cached_df(db_name_or_df, table_name, apply_exclusions=True)

        code = rule_dict.get("python_code") or rule_dict.get("code") or ""
        flagged = _run_python_script(code, df)

        if flagged.empty:
            return {
                "flag_num": rule_id,
                "flag_name": rule_name,
                "rule_id": rule_id.upper(),
                "rule_name": rule_name,
                "description": description,
                "risk_level": risk_level,
                "flagged_df": pd.DataFrame(),
                "detail_df": pd.DataFrame(),
                "total_cases": 0,
                "unique_accounts": 0,
                "total_amount": 0.0,
                "stats": {
                    "total_cases": 0,
                    "unique_accounts": 0,
                    "total_amount": 0.0,
                    "n_groups": 0
                },
                "total_flagged_rows": 0,
                "total_detail_rows": 0,
                "error": None
            }

        if "Risk Level" not in flagged.columns:
            flagged["Risk Level"] = risk_level
        if "Audit Observation" not in flagged.columns and "Observation" not in flagged.columns:
            flagged["Audit Observation"] = f"Triggered Python check '{rule_name}' ({description})"

        acc_col = next((c for c in flagged.columns if "acc" in c.lower()), None)
        amt_col = next((c for c in flagged.columns if "amount" in c.lower() or "amt" in c.lower()), None)

        total_cases = len(flagged)
        unique_accounts = int(flagged[acc_col].nunique()) if acc_col and acc_col in flagged.columns else total_cases
        total_amount = float(pd.to_numeric(flagged[amt_col], errors="coerce").fillna(0).sum()) if amt_col and amt_col in flagged.columns else 0.0

        stats = {
            "total_cases": total_cases,
            "unique_accounts": unique_accounts,
            "total_amount": total_amount,
            "n_groups": unique_accounts
        }

        return {
            "flag_num": rule_id,
            "flag_name": rule_name,
            "rule_id": rule_id.upper(),
            "rule_name": rule_name,
            "description": description,
            "risk_level": risk_level,
            "flagged_df": flagged,
            "detail_df": flagged.copy(),
            "total_cases": total_cases,
            "unique_accounts": unique_accounts,
            "total_amount": total_amount,
            "stats": stats,
            "total_flagged_rows": total_cases,
            "total_detail_rows": total_cases,
            "error": None
        }
    except Exception as e:
        return {"error": f"Error executing Python custom rule '{rule_name}': {str(e)}"}


def test_custom_rule(rule_dict: dict, db_name_or_df=None, table_name="ddo_payments") -> dict:
    if db_name_or_df is None:
        import merge_logic
        db_name_or_df = merge_logic.DB_NAME
    if str(rule_dict.get("rule_type") or "").lower() == "python":
        return test_python_rule(rule_dict, db_name_or_df, table_name)
    try:
        con, table_ref, cols = _build_duckdb_connection(db_name_or_df, table_name)

        base_sql, err = build_rule_base_query(rule_dict, table_ref, cols)
        if err or not base_sql:
            con.close()
            return {"error": err or "Failed to compile rule SQL"}

        # Global exclusions
        excl_pattern = None
        excl_cte = ""
        excl_where = ""
        try:
            import settings_manager
            if settings_manager.get_setting("global_exclusions", "enabled", True):
                kws = settings_manager.get_setting("global_exclusions", "party_name_keywords", [])
                clean_kws = [re.escape(str(k).strip()) for k in kws if str(k).strip()]
                pname_col = next((c for c in cols if "party" in c.lower() or "beneficiary" in c.lower()), None)
                acc_col = next((c for c in cols if "acc" in c.lower()), None)
                if clean_kws and pname_col and acc_col:
                    excl_pattern = "|".join(clean_kws)
                    excl_cte = f"""
                    WITH excluded_accounts AS (
                        SELECT DISTINCT CAST("{acc_col}" AS VARCHAR) as acc
                        FROM {table_ref}
                        WHERE "{acc_col}" IS NOT NULL 
                          AND "{pname_col}" IS NOT NULL
                          AND regexp_matches(CAST("{pname_col}" AS VARCHAR), '(?i)(' || ? || ')')
                    )"""
                    excl_where = f' AND CAST("{acc_col}" AS VARCHAR) NOT IN (SELECT acc FROM excluded_accounts WHERE acc IS NOT NULL)'
        except Exception:
            pass

        amt_col = next((c for c in cols if "amount" in c.lower() or "amt" in c.lower()), "Amount_Paid")

        if excl_cte:
            wrapped_sql = f"{excl_cte} SELECT * FROM ({base_sql}) AS _sub WHERE 1=1{excl_where}"
        else:
            wrapped_sql = base_sql

        count_sql = f'SELECT count(*) as cnt, COALESCE(sum(TRY_CAST(regexp_replace(CAST("{amt_col}" AS VARCHAR), \'[^0-9.]\', \'\', \'g\') AS DOUBLE)), 0.0) as total_amt FROM ({wrapped_sql})'
        preview_sql = f"SELECT * FROM ({wrapped_sql}) LIMIT 5"

        params = [excl_pattern] if excl_pattern else []
        c_res = con.execute(count_sql, params).fetchone()
        total_count = int(c_res[0]) if c_res else 0
        total_amount = float(c_res[1]) if c_res else 0.0

        preview_df = con.execute(preview_sql, params).df()
        con.close()

        sample_records = preview_df.to_dict(orient="records") if not preview_df.empty else []
        return {
            "status": "success",
            "total_count": total_count,
            "total_amount": total_amount,
            "sample_rows": sample_records,
            "columns": list(preview_df.columns) if not preview_df.empty else cols[:8]
        }
    except Exception as e:
        return {"error": str(e)}


def execute_custom_rule(rule_id_or_dict, db_name_or_df, table_name="ddo_payments") -> dict:
    if isinstance(rule_id_or_dict, dict):
        rule = rule_id_or_dict
    else:
        rule = get_custom_rule(str(rule_id_or_dict))
        if not rule:
            return {"error": f"Custom rule '{rule_id_or_dict}' not found."}

    rule_id = str(rule.get("id", "custom_rule"))
    rule_name = rule.get("name", "Custom Audit Check")
    description = rule.get("description", "User-defined audit check.")
    risk_level = str(rule.get("risk_level", "MEDIUM")).upper()

    if str(rule.get("rule_type") or "").lower() == "python":
        return execute_python_rule(rule, db_name_or_df, table_name)

    try:
        con, table_ref, cols = _build_duckdb_connection(db_name_or_df, table_name)

        base_sql, err = build_rule_base_query(rule, table_ref, cols)
        if err or not base_sql:
            con.close()
            return {"error": err or "Failed to compile custom rule SQL"}

        pname_col = next((c for c in cols if "party" in c.lower() or "beneficiary" in c.lower()), None)
        acc_col = next((c for c in cols if "acc" in c.lower()), None)
        amt_col = next((c for c in cols if "amount" in c.lower() or "amt" in c.lower()), None)

        # Global Exclusions
        excl_pattern = None
        excl_cte = ""
        excl_where = ""
        try:
            import settings_manager
            if settings_manager.get_setting("global_exclusions", "enabled", True):
                kws = settings_manager.get_setting("global_exclusions", "party_name_keywords", [])
                clean_kws = [re.escape(str(k).strip()) for k in kws if str(k).strip()]
                if clean_kws and pname_col and acc_col:
                    excl_pattern = "|".join(clean_kws)
                    excl_cte = f"""
                    WITH excluded_accounts AS (
                        SELECT DISTINCT CAST("{acc_col}" AS VARCHAR) as acc
                        FROM {table_ref}
                        WHERE "{acc_col}" IS NOT NULL 
                          AND "{pname_col}" IS NOT NULL
                          AND regexp_matches(CAST("{pname_col}" AS VARCHAR), '(?i)(' || ? || ')')
                    )"""
                    excl_where = f' AND CAST("{acc_col}" AS VARCHAR) NOT IN (SELECT acc FROM excluded_accounts WHERE acc IS NOT NULL)'
        except Exception:
            pass

        if excl_cte:
            full_query = f"{excl_cte} SELECT * FROM ({base_sql}) AS _sub WHERE 1=1{excl_where}"
        else:
            full_query = base_sql

        params = [excl_pattern] if excl_pattern else []
        df = con.execute(full_query, params).df()
        con.close()

        if df.empty:
            return {
                "flag_num": rule_id,
                "flag_name": rule_name,
                "rule_id": rule_id.upper(),
                "rule_name": rule_name,
                "description": description,
                "risk_level": risk_level,
                "flagged_df": pd.DataFrame(),
                "detail_df": pd.DataFrame(),
                "total_cases": 0,
                "unique_accounts": 0,
                "total_amount": 0.0,
                "stats": {
                    "total_cases": 0,
                    "unique_accounts": 0,
                    "total_amount": 0.0,
                    "n_groups": 0
                },
                "total_flagged_rows": 0,
                "total_detail_rows": 0,
                "error": None
            }

        if "Risk Level" not in df.columns:
            df["Risk Level"] = risk_level
        if "Audit Observation" not in df.columns and "Observation" not in df.columns:
            df["Audit Observation"] = f"Triggered custom rule '{rule_name}' ({description})"

        total_cases = len(df)
        unique_accounts = int(df[acc_col].nunique()) if acc_col and acc_col in df.columns else total_cases
        total_amount = float(pd.to_numeric(df[amt_col], errors="coerce").fillna(0).sum()) if amt_col and amt_col in df.columns else 0.0

        stats = {
            "total_cases": total_cases,
            "unique_accounts": unique_accounts,
            "total_amount": total_amount,
            "n_groups": unique_accounts
        }

        return {
            "flag_num": rule_id,
            "flag_name": rule_name,
            "rule_id": rule_id.upper(),
            "rule_name": rule_name,
            "description": description,
            "risk_level": risk_level,
            "flagged_df": df,
            "detail_df": df.copy(),
            "total_cases": total_cases,
            "unique_accounts": unique_accounts,
            "total_amount": total_amount,
            "stats": stats,
            "total_flagged_rows": total_cases,
            "total_detail_rows": total_cases,
            "error": None
        }
    except Exception as e:
        return {"error": f"Error executing custom rule '{rule_name}': {str(e)}"}
