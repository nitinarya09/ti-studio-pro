# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — Infrastructure: Database Manager
High-performance analytical database engine using embedded DuckDB.
Provides vectorized SQL querying over pandas DataFrames and SQLite files
with zero lock contention and multi-threaded analytical aggregations.
"""
import os
import sys
import threading
import pandas as pd
import duckdb
from typing import Optional, List, Dict, Any, Tuple


import tempfile

# Global DuckDB safety patch: prevent spilling to .tmp in current working directory on Windows
_ORIG_DUCKDB_CONNECT = duckdb.connect


def _recommended_duckdb_limits() -> Tuple[str, int]:
    """Derives safe DuckDB memory & thread limits from host RAM / hardware_config."""
    mem_gb = 2
    threads = 4
    try:
        from hardware_config import get_hardware_profile
        prof = get_hardware_profile()
        ram_gb = float(prof.get("ram_gb", 4) or 4)
        mem_gb = max(1, min(8, int(ram_gb // 2)))
        threads = max(2, min(8, int(prof.get("cpu_cores", 4) or 4)))
    except Exception:
        try:
            cpu_cnt = os.cpu_count() or 4
            threads = max(2, min(8, cpu_cnt))
        except Exception:
            pass
    return f"{mem_gb}GB", threads


def _safe_duckdb_connect(*args, **kwargs):
    temp_dir = os.path.join(tempfile.gettempdir(), "ti_studio_duckdb").replace("\\", "/")
    try:
        os.makedirs(temp_dir, exist_ok=True)
    except Exception:
        pass

    con = _ORIG_DUCKDB_CONNECT(*args, **kwargs)
    mem_limit, threads = _recommended_duckdb_limits()
    try:
        con.execute(f"SET temp_directory='{temp_dir}';")
        con.execute(f"SET max_memory='{mem_limit}';")
        con.execute(f"PRAGMA threads={threads};")
    except Exception:
        pass
    return con


duckdb.connect = _safe_duckdb_connect


def open_sqlite(db_path: str, timeout: float = 30.0, read_only: bool = False):
    """Opens SQLite connection with consistent busy timeout and WAL concurrency settings."""
    import sqlite3
    if read_only:
        norm = os.path.abspath(db_path).replace("\\", "/")
        conn = sqlite3.connect(f"file:{norm}?mode=ro", uri=True, timeout=timeout)
        conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)};")
        return conn
    conn = sqlite3.connect(db_path, timeout=timeout)
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)};")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    except Exception:
        pass
    return conn


def cleanup_stale_temp_dirs(max_age_hours: int = 24) -> int:
    """Reclaims orphaned TI Studio temp directories older than max_age_hours."""
    import shutil
    import time
    prefixes = ("ti_payroll_zip_", "ti_audit_export_", "voud_cdp_", "voud_state_", "voud_shared_cdp_")
    tmp_root = tempfile.gettempdir()
    cutoff = time.time() - (max_age_hours * 3600)
    removed = 0
    try:
        for entry in os.scandir(tmp_root):
            if entry.is_dir() and any(entry.name.startswith(p) for p in prefixes):
                try:
                    if entry.stat().st_mtime <= cutoff:
                        shutil.rmtree(entry.path, ignore_errors=True)
                        removed += 1
                except Exception:
                    pass
    except Exception:
        pass
    return removed


def trim_process_memory():
    """Reclaims unused Python heap objects safely without forcing OS working-set eviction."""
    import gc
    gc.collect()


def get_duckdb_connection(database: str = ":memory:", read_only: bool = False, memory_limit: str = "2GB", threads: int = 4):
    """Factory creating a constrained DuckDB connection with safe memory and temp settings."""
    con = duckdb.connect(database=database, read_only=read_only)
    try:
        con.execute(f"PRAGMA memory_limit='{memory_limit}'; PRAGMA threads={threads};")
    except Exception:
        pass
    return con



class DBManager:
    """Singleton/Thread-safe DuckDB manager for in-process analytical execution."""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(DBManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, db_path: Optional[str] = None):
        if self._initialized:
            return
        self.db_path = db_path
        self._con_lock = threading.Lock()
        # Create an in-memory DuckDB connection with memory bounds
        self._conn = get_duckdb_connection(database=":memory:")
        self._initialized = True

    def get_connection(self):
        """Return a thread-safe connection cursor."""
        return self._conn.cursor()

    def query_df(self, df: pd.DataFrame, sql: str, params: Optional[List[Any]] = None) -> pd.DataFrame:
        """
        Execute an analytical SQL query on a pandas DataFrame using DuckDB with zero-copy.
        The DataFrame is available in the SQL query under the table name `tbl`.
        """
        if df is None or df.empty:
            return pd.DataFrame()

        with self._con_lock:
            cur = self.get_connection()
            try:
                cur.register("tbl", df)
                if params:
                    result_df = cur.execute(sql, params).df()
                else:
                    result_df = cur.execute(sql).df()
                return result_df
            finally:
                try:
                    cur.unregister("tbl")
                except Exception:
                    pass

    def get_summary_metrics(self, df: pd.DataFrame, amount_col: str = "amount") -> Dict[str, Any]:
        """
        Fast analytical calculation of summary statistics (count, total, mean, min, max)
        for any dataset using DuckDB vectorized execution.
        """
        if df is None or df.empty:
            return {"count": 0, "total": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0}

        # Check if amount column exists (case-insensitive)
        matched_col = None
        for col in df.columns:
            if col.strip().lower() == amount_col.strip().lower():
                matched_col = col
                break

        if not matched_col:
            return {"count": len(df), "total": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0}

        sql = f"""
            SELECT 
                COUNT(*) AS total_count,
                COALESCE(SUM(TRY_CAST("{matched_col}" AS DOUBLE)), 0.0) AS sum_amount,
                COALESCE(AVG(TRY_CAST("{matched_col}" AS DOUBLE)), 0.0) AS avg_amount,
                COALESCE(MIN(TRY_CAST("{matched_col}" AS DOUBLE)), 0.0) AS min_amount,
                COALESCE(MAX(TRY_CAST("{matched_col}" AS DOUBLE)), 0.0) AS max_amount
            FROM tbl
        """
        res_df = self.query_df(df, sql)
        if not res_df.empty:
            row = res_df.iloc[0]
            return {
                "count": int(row["total_count"]),
                "total": float(row["sum_amount"]),
                "mean": float(row["avg_amount"]),
                "min": float(row["min_amount"]),
                "max": float(row["max_amount"])
            }
        return {"count": len(df), "total": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0}

    def paginate_dataframe(
        self,
        df: pd.DataFrame,
        search: str = "",
        sort_by: str = "",
        sort_desc: bool = False,
        offset: int = 0,
        limit: int = 500
    ) -> Tuple[pd.DataFrame, int]:
        """
        High performance cursor slicing and multi-column sorting using DuckDB.
        """
        if df is None or df.empty:
            return pd.DataFrame(), 0

        with self._con_lock:
            cur = self.get_connection()
            try:
                cur.register("tbl", df)
                where_clauses = []
                params = []

                if search and str(search).strip():
                    search_term = f"%{str(search).strip().lower()}%"
                    # Build search over all text columns
                    str_cols = [c for c in df.columns if not c.startswith("_")]
                    sub_clauses = [f'LOWER(CAST("{c}" AS VARCHAR)) LIKE ?' for c in str_cols]
                    if sub_clauses:
                        where_clauses.append("(" + " OR ".join(sub_clauses) + ")")
                        params.extend([search_term] * len(sub_clauses))

                where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

                # Get filtered count
                count_sql = f"SELECT COUNT(*) FROM tbl {where_sql}"
                total_filtered = cur.execute(count_sql, params).fetchone()[0]

                # Order by (with true calendar date parsing for date columns)
                order_sql = ""
                if sort_by and sort_by in df.columns:
                    direction = "DESC" if sort_desc else "ASC"
                    if "date" in sort_by.lower():
                        order_sql = f'ORDER BY TRY_STRPTIME(CAST("{sort_by}" AS VARCHAR), \'%d/%m/%Y\') {direction} NULLS LAST'
                    else:
                        order_sql = f'ORDER BY "{sort_by}" {direction} NULLS LAST'
                elif "_sort_rank" in df.columns:
                    if any(c.lower().replace(" ", "_") in ("date_of_payment", "payment_date", "date") for c in df.columns):
                        date_c = next(c for c in df.columns if c.lower().replace(" ", "_") in ("date_of_payment", "payment_date", "date"))
                        order_sql = f'ORDER BY "_sort_rank" ASC, TRY_STRPTIME(CAST("{date_c}" AS VARCHAR), \'%d/%m/%Y\') ASC NULLS LAST'
                    else:
                        order_sql = 'ORDER BY "_sort_rank" ASC'
                elif "_group_rank" in df.columns:
                    order_sql = 'ORDER BY "_group_rank" ASC'
                elif any(c.lower().replace(" ", "_") in ("date_of_payment", "payment_date", "date") for c in df.columns):
                    date_c = next(c for c in df.columns if c.lower().replace(" ", "_") in ("date_of_payment", "payment_date", "date"))
                    direction = "DESC" if sort_desc else "ASC"
                    order_sql = f'ORDER BY TRY_STRPTIME(CAST("{date_c}" AS VARCHAR), \'%d/%m/%Y\') {direction} NULLS LAST'

                # Slice
                slice_sql = f"SELECT * FROM tbl {where_sql} {order_sql} LIMIT {limit} OFFSET {offset}"
                sliced_df = cur.execute(slice_sql, params).df()

                return sliced_df, int(total_filtered)
            finally:
                try:
                    cur.unregister("tbl")
                except Exception:
                    pass
