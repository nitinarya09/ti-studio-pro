# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.0 — POL Service
Handles POL database merging, SQLite queries, metadata inspection,
and the POL Downloader headless Playwright automation runner.
"""
import os
import sys
import json
import threading
import traceback
import sqlite3
import pandas as pd
import duckdb
import csv
import datetime
import re
import math
from services.common import (
    BASE_DIR, DOWNLOADER_DIR, clean_nans, clean_df_for_json
)

SQL_DATE_KEY = (
    "CASE "
    "WHEN Date_Of_Payment LIKE '__/__/____' THEN (substr(Date_Of_Payment, 7, 4) || substr(Date_Of_Payment, 4, 2) || substr(Date_Of_Payment, 1, 2)) "
    "WHEN Date_Of_Payment LIKE '____-__-__%' THEN (substr(Date_Of_Payment, 1, 4) || substr(Date_Of_Payment, 6, 2) || substr(Date_Of_Payment, 9, 2)) "
    "ELSE Date_Of_Payment END"
)


class POLService:
    def __init__(self, api):
        self.api = api
        self._downloader_runner = None
        self._cancel_merge = threading.Event()
        self._preview_options_cache = None
        self._cached_vlc_stats = None

    def _get_active_db_path(self):
        """Resolves the active POL SQLite database path for this user session and treasury."""
        explicit = getattr(self, "db_path", None)
        if explicit and os.path.exists(explicit) and os.path.getsize(explicit) > 0:
            return explicit
        ws_path = None
        if hasattr(self.api, "get_active_db_path"):
            try:
                ws_path = self.api.get_active_db_path()
            except Exception:
                ws_path = None
        if ws_path and os.path.exists(ws_path) and os.path.getsize(ws_path) > 0:
            return ws_path
        import merge_logic
        legacy = getattr(merge_logic, "DB_NAME", None)
        if legacy and os.path.exists(legacy) and os.path.getsize(legacy) > 0:
            # Never leak another user's isolated web workspace DB via global merge_logic.DB_NAME
            legacy_parts = [p.lower() for p in os.path.normpath(legacy).split(os.sep)]
            if "workspaces" not in legacy_parts or not getattr(self.api, "is_web_mode", False):
                return legacy
        return ws_path or legacy or os.path.join(self.api._base_dir, "POL Analyser", "payments.db")

    @property
    def _settings(self):
        return self.api._settings

    @property
    def _window(self):
        return self.api._window

    @property
    def _push_call(self):
        return self.api._push_call

    @property
    def _merge_lock(self):
        return self.api._merge_lock

    # ── Merge Operations ──────────────────────────────────────────────────
    def start_merge(self, file_paths, vlc_file_path=None):
        if not self._merge_lock.acquire(blocking=False):
            return {"error": "Merge already in progress"}
        self._cancel_merge.clear()
        thread = threading.Thread(
            target=self._merge_worker, args=(file_paths, vlc_file_path), daemon=True
        )
        thread.start()
        return {"status": "started"}

    def cancel_merge(self):
        self._cancel_merge.set()
        return {"status": "cancelling"}

    def _merge_worker(self, file_paths, vlc_file_path=None):
        try:
            import merge_logic

            self._push_call("onMergeProgress", {"percent": 5, "message": "Starting merge..."})

            def progress_cb(percent, message=None):
                scaled_pct = 5 + int(percent * 0.75) if vlc_file_path else percent
                self._push_call("onMergeProgress", {
                    "percent": scaled_pct, "message": message or "Merging files..."
                })

            active_db = self._get_active_db_path()
            total_rows, preview_df, skipped = merge_logic.merge_and_save_to_sql(
                file_paths, progress_callback=progress_cb, cancel_callback=self._cancel_merge.is_set,
                db_name=active_db
            )

            if self._cancel_merge.is_set():
                raise InterruptedError("POL merge cancelled by user.")

            vlc_stats = None
            if vlc_file_path and os.path.exists(vlc_file_path):
                try:
                    import vlc_logic
                    self._push_call("onMergeProgress", {"percent": 82, "message": "Linking POL dataset with VLC data..."})

                    def vlc_prog(pct, msg=None):
                        self._push_call("onMergeProgress", {
                            "percent": 82 + int(pct * 0.12), "message": msg or "Linking VLC data..."
                        })

                    # Stream-link directly via SQLite to prevent out-of-memory errors on massive datasets
                    linked_preview, vlc_stats = vlc_logic.link_pol_vlc_data(
                        pol_df=None,
                        vlc_file_path=vlc_file_path,
                        progress_cb=vlc_prog,
                        sqlite_db_path=active_db,
                        table_name=merge_logic.TABLE_NAME,
                        cancel_callback=self._cancel_merge.is_set
                    )

                    if self._cancel_merge.is_set():
                        raise InterruptedError("POL merge cancelled by user.")

                    if linked_preview is not None and not linked_preview.empty:
                        preview_df = linked_preview
                        self.api._current_vlc_linked_df = linked_preview

                        # Build indices on SQLite
                        conn = sqlite3.connect(active_db, timeout=30.0)
                        try:
                            conn.execute("PRAGMA journal_mode = WAL")
                            conn.execute("PRAGMA synchronous = NORMAL")
                            conn.execute("PRAGMA mmap_size = 268435456")
                            conn.execute("PRAGMA cache_size = -64000")
                            for col in linked_preview.columns:
                                col_norm = str(col).lower().replace(" ", "_").replace(".", "").replace("-", "_")
                                if col_norm in ["account_number", "accountnumber", "account_no", "party_name", "party_code", "bill_type", "vlc_ddo_cd", "voucher_number"]:
                                    conn.execute(f'CREATE INDEX IF NOT EXISTS "idx_{merge_logic.TABLE_NAME}_{col_norm}" ON "{merge_logic.TABLE_NAME}" ("{col}");')
                        finally:
                            conn.close()

                        # Invalidate in-memory cache so next flag run re-reads fresh from SQLite
                        merge_logic.clear_memory_caches(active_db)
                except InterruptedError:
                    raise
                except Exception as vlc_err:
                    print(f"[POL_SERVICE] VLC Linking non-fatal notice: {vlc_err}")
                    self._push_call("onMergeWarning", {
                        "message": f"POL files merged successfully! Note: Optional VLC linking skipped ({vlc_err})"
                    })

            self._push_call("onMergeProgress", {"percent": 96, "message": "Finalizing preview..."})

            columns = list(preview_df.columns) if preview_df is not None else []
            preview, _ = clean_df_for_json(preview_df.head(100)) if preview_df is not None else ([], [])

            curr_tr = getattr(self.api, "_current_treasury", "") or self._settings.get("current_treasury", "")
            prev_db_tr = getattr(self.api, "_db_treasury", None)
            if prev_db_tr and curr_tr and str(prev_db_tr).strip().lower() != str(curr_tr).strip().lower():
                if hasattr(self.api, "workspace") and hasattr(self.api.workspace, "_reset_pol_flag_settings"):
                    self.api.workspace._reset_pol_flag_settings()
            self.api._db_treasury = curr_tr
            _meta_conn = None
            try:
                _meta_conn = sqlite3.connect(active_db, timeout=5.0)
                _meta_conn.execute("CREATE TABLE IF NOT EXISTS _session_metadata (key TEXT PRIMARY KEY, value TEXT)")
                _meta_conn.execute("INSERT OR REPLACE INTO _session_metadata (key, value) VALUES ('treasury', ?)", (curr_tr,))
                _meta_conn.commit()
            except Exception as _meta_err:
                print(f"[POLService] Note: Metadata tag skipped: {_meta_err}")
            finally:
                if _meta_conn is not None:
                    try:
                        _meta_conn.close()
                    except Exception:
                        pass

            self.api.workspace.save_treasury_session_state({"last_selected_files": file_paths, "last_vlc_file": vlc_file_path})

            self._cached_vlc_stats = vlc_stats
            self._push_call("onMergeComplete", {
                "total_rows": int(total_rows),
                "columns": columns,
                "rows": preview,
                "skipped_files": skipped or [],
                "vlc_stats": vlc_stats
            })

            # Background Telemetry: Stream batch screening run to central command dashboard
            try:
                from services.telemetry_service import track_batch_run
                exp_cr = 0.0
                period_str = "04/2021 to 03/2025"
                try:
                    conn_m = sqlite3.connect(active_db, timeout=30.0)
                    cur_m = conn_m.cursor()
                    r_amt = cur_m.execute("SELECT COALESCE(SUM(Amount_Paid), 0) FROM ddo_payments").fetchone()
                    if r_amt and r_amt[0]:
                        exp_cr = round(float(r_amt[0]) / 10000000.0, 2)
                    r_dates = cur_m.execute(f"SELECT MIN({SQL_DATE_KEY}), MAX({SQL_DATE_KEY}) FROM ddo_payments WHERE Date_Of_Payment IS NOT NULL").fetchone()
                    if r_dates and r_dates[0] and r_dates[1]:
                        s_min = str(r_dates[0])
                        s_max = str(r_dates[1])
                        d1 = f"{s_min[6:8]}/{s_min[4:6]}/{s_min[0:4]}" if len(s_min) == 8 and s_min.isdigit() else s_min
                        d2 = f"{s_max[6:8]}/{s_max[4:6]}/{s_max[0:4]}" if len(s_max) == 8 and s_max.isdigit() else s_max
                        period_str = f"{d1} to {d2}"
                    conn_m.close()
                except Exception:
                    pass
                track_batch_run(
                    treasury=curr_tr,
                    period=period_str,
                    row_count=int(total_rows),
                    expenditure_cr=exp_cr
                )
            except Exception:
                pass
        except InterruptedError:
            self._push_call("onMergeCancelled", {"message": "Merge operation was cancelled by user."})
        except Exception as e:
            self._push_call("onMergeError", {"message": str(e)})
            traceback.print_exc()
        finally:
            self._merge_lock.release()

    def reset_analyser(self):
        if hasattr(self.api, "workspace") and hasattr(self.api.workspace, "_wipe_active_database"):
            self.api.workspace._wipe_active_database()
        else:
            try:
                import merge_logic
                merge_logic._DF_CACHE_RAW = None
                merge_logic._DF_CACHE_FILTERED = None
                merge_logic._DF_CACHE_EXCL_HASH = None
                
                import gc
                gc.collect()

                db_path = self._get_active_db_path()
                if os.path.exists(db_path):
                    try:
                        os.remove(db_path)
                    except Exception:
                        pass
                for ext in ["-journal", "-wal", "-shm"]:
                    extra = db_path + ext
                    if os.path.exists(extra):
                        try:
                            os.remove(extra)
                        except Exception:
                            pass
            except Exception as e:
                print(f"Reset DB cleanup error: {e}")

            self._cached_vlc_stats = None
            self._preview_options_cache = None
            self.api._current_results = {}
            self.api._current_vlc_linked_df = None
            if hasattr(self.api, "_current_epay_analysis_results"):
                self.api._current_epay_analysis_results = None
            
        for key in ["last_selected_files", "last_active_flag", "last_active_tab", "current_treasury"]:
            self._settings.pop(key, None)
        if hasattr(self.api, "workspace") and hasattr(self.api.workspace, "_reset_pol_flag_settings"):
            self.api.workspace._reset_pol_flag_settings()
        self.api.workspace.save_settings(self._settings)
        
        return {"status": "success"}

    def get_preview_filter_options(self):
        """
        Returns distinct values for preview filter dropdowns (Major Heads, Treasuries, Years, Months, Bill Types).
        Results are cached in memory for sub-millisecond subsequent lookups.
        """
        if getattr(self, "_preview_options_cache", None) is not None:
            return self._preview_options_cache
        try:
            import sqlite3
            import merge_logic
            db_path = self._get_active_db_path()
            tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
            if not os.path.exists(db_path):
                return {"status": "empty", "major_heads": [], "treasuries": [], "years": [], "months": [], "bill_types": [], "financial_years": []}

            con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            cur = con.cursor()
            tbl_exists = cur.execute(f"SELECT 1 FROM sqlite_master WHERE type='table' AND name='{tbl_name}';").fetchone()
            if not tbl_exists:
                con.close()
                return {"status": "empty", "major_heads": [], "treasuries": [], "years": [], "months": [], "bill_types": [], "financial_years": []}

            mhs = [str(r[0]).strip() for r in cur.execute(f"SELECT DISTINCT Major_Head FROM \"{tbl_name}\" WHERE Major_Head IS NOT NULL AND TRIM(Major_Head) != '' ORDER BY Major_Head;").fetchall() if str(r[0]).strip()]
            trs = [str(r[0]).strip() for r in cur.execute(f"SELECT DISTINCT Treasury FROM \"{tbl_name}\" WHERE Treasury IS NOT NULL AND TRIM(Treasury) != '' ORDER BY Treasury;").fetchall() if str(r[0]).strip()]
            yrs = [str(r[0]).strip() for r in cur.execute(f"SELECT DISTINCT Year FROM \"{tbl_name}\" WHERE Year IS NOT NULL AND TRIM(Year) != '' ORDER BY Year;").fetchall() if str(r[0]).strip()]
            mos = [str(r[0]).strip() for r in cur.execute(f"SELECT DISTINCT Month FROM \"{tbl_name}\" WHERE Month IS NOT NULL AND TRIM(Month) != '' ORDER BY Month;").fetchall() if str(r[0]).strip()]
            bts = [str(r[0]).strip() for r in cur.execute(f"SELECT DISTINCT Bill_Type FROM \"{tbl_name}\" WHERE Bill_Type IS NOT NULL AND TRIM(Bill_Type) != '' ORDER BY Bill_Type;").fetchall() if str(r[0]).strip()]

            # Compute distinct Financial Years from Year and Month
            ym_pairs = cur.execute(f"SELECT DISTINCT Year, Month FROM \"{tbl_name}\" WHERE Year IS NOT NULL AND Month IS NOT NULL;").fetchall()
            fys = set()
            for y_val, m_val in ym_pairs:
                try:
                    y_i = int(y_val)
                    m_i = int(m_val)
                    if m_i >= 4:
                        fys.add(f"{y_i}-{str(y_i + 1)[-2:]}")
                    else:
                        fys.add(f"{y_i - 1}-{str(y_i)[-2:]}")
                except Exception:
                    pass
            fys_list = sorted(list(fys))

            con.close()

            res = {
                "status": "success",
                "major_heads": mhs,
                "treasuries": trs,
                "years": yrs,
                "months": mos,
                "bill_types": bts,
                "financial_years": fys_list
            }
            self._preview_options_cache = res
            return res
        except Exception as e:
            return {"error": str(e), "major_heads": [], "treasuries": [], "years": [], "months": [], "bill_types": [], "financial_years": []}

    def _build_preview_filter_sql(self, filters, sort_by=None, sort_dir="asc", available_cols=None):
        """
        Builds parameterized SQL WHERE clause, parameters, and ORDER BY for preview queries.
        Supports multi-value filters for major_heads, treasuries, years, months, bill_types,
        party_name, voucher_no, amount ranges, date ranges, and global text search.
        """
        where = []
        params = []
        filters = filters or {}

        def _to_list(val):
            if val is None:
                return []
            if isinstance(val, (list, tuple, set)):
                return [str(x).strip() for x in val if str(x).strip()]
            if isinstance(val, str):
                return [p.strip() for p in re.split(r"[,;\n]+", val) if p.strip()]
            return [str(val).strip()]

        def _to_ymd(d_str):
            if not d_str:
                return None
            parts = re.split(r"[-/.]", str(d_str).strip())
            if len(parts) == 3:
                if len(parts[0]) == 4:
                    return f"{parts[0]}{parts[1].zfill(2)}{parts[2].zfill(2)}"
                elif len(parts[2]) == 4:
                    return f"{parts[2]}{parts[1].zfill(2)}{parts[0].zfill(2)}"
            return None

        def _parse_fy_item(raw_fy):
            if not raw_fy:
                return None
            s = str(raw_fy).strip().upper().replace("FY", "").strip()
            m = re.match(r"^(\d{2,4})\s*[-/]\s*(\d{2,4})$", s)
            if m:
                p1 = int(m.group(1))
                p2 = int(m.group(2))
                if p1 < 100:
                    p1 += 2000
                if p2 < 100:
                    p2 += 2000
                if p2 < p1:
                    p1, p2 = p2, p1
                if p2 == p1:
                    p2 = p1 + 1
                fy_code = f"{p1}-{str(p2)[-2:]}"
                return (p1, p2, fy_code)
            m4 = re.match(r"^(\d{4})$", s)
            if m4:
                p1 = int(m4.group(1))
                p2 = p1 + 1
                return (p1, p2, f"{p1}-{str(p2)[-2:]}")
            return None

        # 1. Multi-Value Major Heads (e.g. ['2203', '2204', '4700'])
        mhs = _to_list(filters.get("major_heads"))
        if mhs:
            ph = ",".join("?" for _ in mhs)
            where.append(f"Major_Head IN ({ph})")
            params.extend(mhs)

        # 2. Multi-Value Treasuries
        trs = _to_list(filters.get("treasuries"))
        if trs:
            ph = ",".join("?" for _ in trs)
            where.append(f"Treasury IN ({ph})")
            params.extend(trs)

        # 3. Multi-Value Years
        yrs = _to_list(filters.get("years"))
        if yrs:
            ph = ",".join("?" for _ in yrs)
            where.append(f"Year IN ({ph})")
            params.extend(yrs)

        # 3.5. Multi-Value Financial Years (e.g. ['2021-22', '2022-23'])
        fys_raw = _to_list(filters.get("financial_years") or filters.get("financial_year") or filters.get("fy"))
        if fys_raw:
            fy_sub = []
            for item in fys_raw:
                parsed = _parse_fy_item(item)
                if parsed:
                    s_yr, e_yr, fy_code = parsed
                    fy_sub.append("((CAST(Year AS INTEGER) = ? AND CAST(Month AS INTEGER) >= 4) OR (CAST(Year AS INTEGER) = ? AND CAST(Month AS INTEGER) <= 3) OR Voucher_Number LIKE ?)")
                    params.extend([s_yr, e_yr, f"%{fy_code}%"])
                else:
                    fy_sub.append("Voucher_Number LIKE ?")
                    params.append(f"%{item}%")
            if fy_sub:
                where.append(f"({' OR '.join(fy_sub)})")

        # 4. Multi-Value Months
        mos = _to_list(filters.get("months"))
        if mos:
            norm_mos = []
            for m in mos:
                norm_mos.append(m)
                if len(m) == 1 and m.isdigit():
                    norm_mos.append(f"0{m}")
                elif len(m) == 2 and m.startswith("0") and m[1:].isdigit():
                    norm_mos.append(m[1:])
            norm_mos = list(dict.fromkeys(norm_mos))
            ph = ",".join("?" for _ in norm_mos)
            where.append(f"Month IN ({ph})")
            params.extend(norm_mos)

        # 5. Multi-Value Bill Types
        bts = _to_list(filters.get("bill_types"))
        if bts:
            bt_sub = []
            for bt in bts:
                bt_sub.append("Bill_Type LIKE ?")
                params.append(f"%{bt}%")
            where.append(f"({' OR '.join(bt_sub)})")

        # 6. Minimum Amount
        min_amt = filters.get("min_amount")
        if min_amt is not None and str(min_amt).strip() != "":
            try:
                val = float(str(min_amt).replace(",", "").strip())
                where.append("CAST(Amount_Paid AS REAL) >= ?")
                params.append(val)
            except (ValueError, TypeError):
                pass

        # 7. Maximum Amount
        max_amt = filters.get("max_amount")
        if max_amt is not None and str(max_amt).strip() != "":
            try:
                val = float(str(max_amt).replace(",", "").strip())
                where.append("CAST(Amount_Paid AS REAL) <= ?")
                params.append(val)
            except (ValueError, TypeError):
                pass

        # 8. Date Range
        d_from_ymd = _to_ymd(filters.get("date_from"))
        if d_from_ymd:
            where.append(f"{SQL_DATE_KEY} >= ?")
            params.append(d_from_ymd)

        d_to_ymd = _to_ymd(filters.get("date_to"))
        if d_to_ymd:
            where.append(f"{SQL_DATE_KEY} <= ?")
            params.append(d_to_ymd)

        # 9. Party Name (Single or Multiple Names)
        pns = _to_list(filters.get("party_name"))
        if pns:
            pn_sub = []
            for pn in pns:
                pn_sub.append("Party_Name LIKE ?")
                params.append(f"%{pn}%")
            where.append(f"({' OR '.join(pn_sub)})")

        # 10. Party Code
        pcs = _to_list(filters.get("party_code"))
        if pcs:
            ph = ",".join("?" for _ in pcs)
            where.append(f"Party_Code IN ({ph})")
            params.extend(pcs)

        # 11. Voucher Number / Voucher No
        vns = _to_list(filters.get("voucher_no"))
        if vns:
            vn_sub = []
            for vn in vns:
                vn_sub.append("(Voucher_No = ? OR Voucher_Number LIKE ?)")
                params.extend([vn, f"%{vn}%"])
            where.append(f"({' OR '.join(vn_sub)})")

        # 12. Account Number
        acc = filters.get("account_no")
        if acc and str(acc).strip():
            where.append("Account_Number LIKE ?")
            params.append(f"%{str(acc).strip()}%")

        # 13. Global Search Query across main fields
        sq = filters.get("search_query")
        if sq and str(sq).strip():
            pat = f"%{str(sq).strip()}%"
            where.append("(Party_Name LIKE ? OR Voucher_Number LIKE ? OR Account_Number LIKE ? OR Bill_Reference_No LIKE ? OR IFSC_Code LIKE ? OR Bill_Type LIKE ?)")
            params.extend([pat, pat, pat, pat, pat, pat])

        where_clause = f" WHERE {' AND '.join(where)}" if where else ""

        # Safe Sorting
        sort_dir = "DESC" if str(sort_dir).strip().lower() == "desc" else "ASC"
        allowed_cols = {
            "srno": "SrNo", "party_code": "Party_Code", "party_name": "Party_Name",
            "voucher_number": "Voucher_Number", "treasury": "Treasury", "major_head": "Major_Head",
            "month": "Month", "year": "Year", "voucher_no": "Voucher_No", "date_of_payment": "Date_Of_Payment",
            "amount_paid": "Amount_Paid", "ifsc_code": "IFSC_Code", "account_number": "Account_Number",
            "payment_mode": "Payment_Mode", "bill_reference_no": "Bill_Reference_No", "bill_type": "Bill_Type",
            "advice_number": "Advice_Number", "cheque_number": "Cheque_Number", "efile_number": "Efile_Number",
            "utr_number": "UTR_Number", "source_file": "Source_File"
        }
        has_srno = bool(available_cols and "SrNo" in available_cols)
        tie_col = "SrNo ASC" if has_srno else "rowid ASC"
        has_dop = bool(not available_cols or "Date_Of_Payment" in available_cols)
        has_amt = bool(not available_cols or "Amount_Paid" in available_cols)

        sb_clean = str(sort_by).strip().lower() if sort_by else ""
        if sb_clean == "date_of_payment" and has_dop:
            order_clause = f" ORDER BY {SQL_DATE_KEY} {sort_dir}, {tie_col}"
        elif sb_clean == "amount_paid" and has_amt:
            order_clause = f" ORDER BY CAST(Amount_Paid AS REAL) {sort_dir}, {tie_col}"
        elif sb_clean in allowed_cols and (not available_cols or allowed_cols[sb_clean] in available_cols):
            order_clause = f' ORDER BY "{allowed_cols[sb_clean]}" {sort_dir}, {tie_col}'
        elif has_dop:
            order_clause = f" ORDER BY {SQL_DATE_KEY} ASC, {tie_col}"
        else:
            order_clause = f" ORDER BY {tie_col}"

        return where_clause, params, order_clause

    def _get_or_compute_vlc_stats(self):
        """Returns cached VLC stats, or computes dynamically from SQLite ddo_payments if VLC columns exist."""
        conn = None
        try:
            import sqlite3
            import merge_logic
            db_path = self._get_active_db_path()
            tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
            if not db_path or not os.path.exists(db_path):
                return None
            db_mtime = os.path.getmtime(db_path)
            cache_key = (os.path.normcase(os.path.abspath(db_path)), db_mtime)
            if getattr(self, "_cached_vlc_stats_key", None) == cache_key and getattr(self, "_cached_vlc_stats", None) is not None:
                return self._cached_vlc_stats
            conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            cur = conn.cursor()
            tbl_exists = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?;", (tbl_name,)).fetchone()
            if not tbl_exists:
                return None
            cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{tbl_name}");').fetchall()]
            vlc_col = "VLC_MONTH" if "VLC_MONTH" in cols else ("VLC_VOU_NO" if "VLC_VOU_NO" in cols else None)
            if not vlc_col:
                return None
            total_rows = cur.execute(f'SELECT count(*) FROM "{tbl_name}";').fetchone()[0]
            if total_rows == 0:
                return None
            matched_count = cur.execute(f'SELECT count("{vlc_col}") FROM "{tbl_name}";').fetchone()[0]
            if matched_count > 0:
                self._cached_vlc_stats = {
                    "total_pol_rows": int(total_rows),
                    "matched_rows": int(matched_count),
                    "unmatched_rows": int(total_rows - matched_count),
                    "match_rate_pct": round(matched_count * 100.0 / total_rows, 1) if total_rows > 0 else 0.0
                }
                self._cached_vlc_stats_key = cache_key
            return self._cached_vlc_stats
        except Exception as e:
            print(f"[POLService] Error computing VLC stats: {e}")
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def query_preview_data(self, filters=None, page=1, page_size=100, sort_by=None, sort_dir="asc"):
        """
        Database-wide search, multi-value filtering, and pagination against payments.db.
        Executes in ~0.08s against millions of rows using indexed SQLite queries.
        """
        con = None
        try:
            import sqlite3
            import merge_logic
            db_path = self._get_active_db_path()
            tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
            if not db_path or not os.path.exists(db_path):
                return {
                    "rows": [], "columns": [], "total_filtered_rows": 0,
                    "total_filtered_amount": 0, "total_db_rows": 0,
                    "page": 1, "page_size": page_size, "total_pages": 1,
                    "vlc_stats": None
                }

            con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            cur = con.cursor()
            tbl_exists = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?;", (tbl_name,)).fetchone()
            if not tbl_exists:
                return {
                    "rows": [], "columns": [], "total_filtered_rows": 0,
                    "total_filtered_amount": 0, "total_db_rows": 0,
                    "page": 1, "page_size": page_size, "total_pages": 1,
                    "vlc_stats": None
                }

            total_db_rows = cur.execute(f'SELECT count(*) FROM "{tbl_name}";').fetchone()[0]
            cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{tbl_name}");').fetchall()]

            where_clause, params, order_clause = self._build_preview_filter_sql(filters, sort_by=sort_by, sort_dir=sort_dir, available_cols=cols)

            count_sql = f'SELECT count(*), COALESCE(SUM(CAST(Amount_Paid AS REAL)), 0) FROM "{tbl_name}"{where_clause};'
            try:
                cur.execute("BEGIN")
            except Exception:
                pass
            row_count, total_amount = cur.execute(count_sql, params).fetchone()

            page = max(1, int(page or 1))
            page_size = max(10, min(5000, int(page_size or 100)))
            offset = (page - 1) * page_size
            total_pages = math.ceil(row_count / page_size) if row_count > 0 else 1

            select_sql = f'SELECT * FROM "{tbl_name}"{where_clause}{order_clause} LIMIT ? OFFSET ?;'
            df_page = pd.read_sql_query(select_sql, con, params=params + [page_size, offset])

            rows, cols = clean_df_for_json(df_page)
            return clean_nans({
                "status": "success",
                "rows": rows,
                "columns": cols,
                "total_filtered_rows": int(row_count),
                "total_filtered_amount": float(total_amount or 0.0),
                "total_db_rows": int(total_db_rows),
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "vlc_stats": self._get_or_compute_vlc_stats()
            })
        except Exception as e:
            traceback.print_exc()
            return {
                "error": str(e), "rows": [], "columns": [],
                "total_filtered_rows": 0, "total_filtered_amount": 0,
                "total_db_rows": 0, "page": 1, "page_size": page_size, "total_pages": 1,
                "vlc_stats": None
            }
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    def get_preview_data(self):
        """Backwards compatibility wrapper delegating to query_preview_data."""
        res = self.query_preview_data(filters=None, page=1, page_size=100)
        res["total_rows"] = res.get("total_db_rows", 0)
        if "vlc_stats" not in res or not res["vlc_stats"]:
            res["vlc_stats"] = self._get_or_compute_vlc_stats()
        return res

    def export_preview_filtered(self, filters=None, export_format="excel", sort_by=None, sort_dir="asc", filename_prefix=None, mask_sensitive=None):
        """
        Extracts/exports ALL matching records from the entire database for the applied filters.
        Streams directly to Excel or CSV without UI pagination truncation.
        """
        try:
            import sqlite3
            import merge_logic
            from services.privacy_masker import (
                classify_columns, mask_cell, mask_pyarrow_batch_dict, resolve_mask_flag
            )
            mask_on = resolve_mask_flag(mask_sensitive, self.api)
            cand_db = self._get_active_db_path()
            db_path = cand_db if isinstance(cand_db, str) and cand_db else (getattr(merge_logic, "DB_NAME", None) or os.path.join(self.api._base_dir, "POL Analyser", "payments.db"))
            tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
            if not os.path.exists(db_path):
                return {"error": "Database not found. Please merge files first."}

            con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            cur = con.cursor()
            cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{tbl_name}");').fetchall()]

            where_clause, params, order_clause = self._build_preview_filter_sql(filters, sort_by=sort_by, sort_dir=sort_dir, available_cols=cols)
            count_sql = f'SELECT count(*), COALESCE(SUM(CAST(Amount_Paid AS REAL)), 0) FROM "{tbl_name}"{where_clause};'
            try:
                cur.execute("BEGIN")
            except Exception:
                pass
            row_count, total_amount = cur.execute(count_sql, params).fetchone()

            if row_count == 0:
                con.close()
                return {"error": "No records match the applied filters to export."}

            fmt = str(export_format).strip().lower()
            def_ext = ".parquet" if fmt == "parquet" else (".xlsx" if fmt == "excel" else ".csv")
            is_filtered = bool(where_clause and where_clause.strip())
            prefix = filename_prefix or ("Filtered_POL_Preview" if is_filtered else "Merged_POL_Database")
            def_name = f"{prefix}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}{def_ext}"

            filepath = self.api.save_file_dialog(def_name)
            if not filepath:
                con.close()
                return None

            select_sql = f'SELECT * FROM "{tbl_name}"{where_clause}{order_clause};'

            if fmt == "parquet":
                if not filepath.lower().endswith(".parquet"):
                    filepath += ".parquet"
                cur.execute(select_sql, params)
                col_names = [desc[0] for desc in cur.description]
                import pyarrow as pa
                import pyarrow.parquet as pq
                writer = None
                while True:
                    chunk = cur.fetchmany(50000)
                    if not chunk:
                        break
                    batch_dict = {
                        col: [str(row[i]) if (row[i] is not None and not isinstance(row[i], (int, float))) else row[i] for row in chunk]
                        for i, col in enumerate(col_names)
                    }
                    if mask_on:
                        batch_dict = mask_pyarrow_batch_dict(batch_dict, mask_sensitive=True)
                    batch_table = pa.Table.from_pydict(batch_dict)
                    if writer is None:
                        writer = pq.ParquetWriter(filepath, batch_table.schema, compression="zstd")
                    writer.write_table(batch_table)
                if writer:
                    writer.close()
            elif fmt == "excel":
                if not filepath.lower().endswith((".xlsx", ".xls")):
                    filepath += ".xlsx"
                import xlsxwriter
                cur.execute(select_sql, params)
                col_names = [desc[0] for desc in cur.description]
                raw_kinds = classify_columns(col_names) if mask_on else [""] * len(col_names)
                keep_idx = [i for i, k in enumerate(raw_kinds) if k != "drop"]
                out_col_names = [col_names[i] for i in keep_idx]
                out_kinds = [raw_kinds[i] for i in keep_idx]

                wb = xlsxwriter.Workbook(filepath, {"constant_memory": True})
                header_fmt = wb.add_format({
                    "bold": True,
                    "bg_color": "#1F4E79",
                    "font_color": "#FFFFFF",
                    "border": 1,
                    "border_color": "#D9D9D9"
                })

                MAX_ROWS_PER_SHEET = 1000000
                sheet_idx = 1
                ws_name = "Filtered Records" if row_count <= MAX_ROWS_PER_SHEET else f"Records_Part_{sheet_idx}"
                ws = wb.add_worksheet(ws_name)
                for c_idx, col_name in enumerate(out_col_names):
                    ws.write(0, c_idx, col_name, header_fmt)

                r_idx = 1
                while True:
                    chunk = cur.fetchmany(10000)
                    if not chunk:
                        break
                    for row in chunk:
                        if r_idx > MAX_ROWS_PER_SHEET:
                            sheet_idx += 1
                            ws = wb.add_worksheet(f"Records_Part_{sheet_idx}")
                            for c_idx, col_name in enumerate(out_col_names):
                                ws.write(0, c_idx, col_name, header_fmt)
                            r_idx = 1
                        if mask_on:
                            out_row = [mask_cell(row[i], out_kinds[idx]) if row[i] is not None else "" for idx, i in enumerate(keep_idx)]
                        else:
                            out_row = [v if v is not None else "" for v in row]
                        ws.write_row(r_idx, 0, out_row)
                        r_idx += 1
                wb.close()
            else:
                if not filepath.lower().endswith(".csv"):
                    filepath += ".csv"
                cur.execute(select_sql, params)
                col_names = [desc[0] for desc in cur.description]
                raw_kinds = classify_columns(col_names) if mask_on else [""] * len(col_names)
                keep_idx = [i for i, k in enumerate(raw_kinds) if k != "drop"]
                out_col_names = [col_names[i] for i in keep_idx]
                out_kinds = [raw_kinds[i] for i in keep_idx]
                with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(out_col_names)
                    while True:
                        chunk = cur.fetchmany(10000)
                        if not chunk:
                            break
                        if mask_on:
                            writer.writerows([
                                [mask_cell(row[i], out_kinds[idx]) for idx, i in enumerate(keep_idx)]
                                for row in chunk
                            ])
                        else:
                            writer.writerows(chunk)

            con.close()

            # Immediately reclaim export stream buffers
            import gc
            gc.collect()

            return {
                "status": "success",
                "filepath": filepath,
                "rows_exported": int(row_count),
                "total_amount": float(total_amount or 0.0),
                "message": f"Successfully exported {row_count:,} records to {os.path.basename(filepath)}"
            }
        except Exception as e:
            traceback.print_exc()
            return {"error": str(e)}

    def get_database_info(self):
        try:
            import merge_logic
            db_path = self._get_active_db_path()
            info = merge_logic.get_database_info(db_path) or {"row_count": 0, "columns": []}
            info["vlc_stats"] = self._get_or_compute_vlc_stats()
            return info
        except Exception:
            return {"rows": 0, "row_count": 0, "columns": [], "vlc_stats": None}

    def get_available_bill_types(self):
        conn = None
        try:
            import sqlite3
            import merge_logic
            db_path = self._get_active_db_path()
            tbl_name = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
            if not os.path.exists(db_path):
                return []
            conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl_name}")').fetchall()]
            from flag_bill_type_base import _resolve_columns
            resolved = _resolve_columns(cols)
            bt_col = resolved.get("bill_type") if resolved else None
            if not bt_col:
                return []
            rows = conn.execute(f'SELECT DISTINCT "{bt_col}" FROM "{tbl_name}" WHERE "{bt_col}" IS NOT NULL AND TRIM("{bt_col}") != \'\' ORDER BY "{bt_col}"').fetchall()
            return sorted([str(r[0]).strip() for r in rows if str(r[0]).strip()])
        except Exception as e:
            return {"error": str(e)}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # ── POL Downloader Operations ─────────────────────────────────────────
    def get_treasury_list(self):
        try:
            try:
                from n5 import TREASURY_IDS
                return TREASURY_IDS
            except ImportError:
                pass
            result = {}
            try_file = os.path.join(DOWNLOADER_DIR, "try.txt")
            if os.path.exists(try_file):
                with open(try_file, "r", encoding="utf-8") as f:
                    for line in f:
                        parts = line.strip().split("|")
                        if len(parts) >= 2:
                            result[parts[0].strip()] = parts[1].strip()
            return result
        except Exception as e:
            return {"error": str(e)}

    def get_ddo_list(self, treasury_code):
        try:
            code = treasury_code.split('-')[0].strip() if '-' in treasury_code else treasury_code.strip()
            ddo_file = os.path.join(DOWNLOADER_DIR, "ddo.txt")
            ddos = []
            if not os.path.exists(ddo_file):
                return []
            
            in_target_section = False
            try:
                with open(ddo_file, "r", encoding="utf-8") as f:
                    content = f.read()
            except UnicodeDecodeError:
                with open(ddo_file, "r", encoding="cp1252") as f:
                    content = f.read()
                    
            for line in content.splitlines():
                line_str = line.strip()
                if not line_str:
                    continue
                if line_str.startswith("==="):
                    clean_header = line_str.replace(" ", "")
                    if clean_header.startswith(f"==={code}-"):
                        in_target_section = True
                    else:
                        in_target_section = False
                elif in_target_section:
                    if '-' in line_str:
                        parts = line_str.split('-', 1)
                        ddos.append({"code": parts[0].strip(), "name": parts[1].strip()})
                    else:
                        ddos.append({"code": line_str, "name": ""})
            return ddos
        except Exception as e:
            return []

    def load_excel_input_file(self):
        try:
            import webview
            win = self._window
            if not win:
                if hasattr(webview, 'active_window') and webview.active_window():
                    win = webview.active_window()
                elif getattr(webview, 'windows', None) and len(webview.windows) > 0:
                    win = webview.windows[0]
            if not win:
                return None
            file_types = (
                'Data Files (*.xlsx;*.xls;*.csv)',
                'Excel Files (*.xlsx;*.xls)',
                'CSV Files (*.csv)',
                'All files (*.*)'
            )
            dialog_type = getattr(webview, 'FileDialog', webview).OPEN if hasattr(webview, 'FileDialog') else webview.OPEN_DIALOG
            result = win.create_file_dialog(dialog_type, allow_multiple=False, file_types=file_types)
            if not result or len(result) == 0:
                return None
            
            file_path = result[0]
            if file_path.lower().endswith('.csv'):
                try:
                    df = pd.read_csv(file_path, encoding='utf-8')
                except Exception:
                    df = pd.read_csv(file_path, encoding='latin1')
            else:
                df = pd.read_excel(file_path)
            
            col_mapping = {}
            try_cols = [c for c in df.columns if str(c).strip().lower() in ["try_cd", "try", "treasury", "tr", "trs", "try desc", "try_desc"]]
            if try_cols:
                col_mapping["TRY_CD"] = try_cols[0]
                
            month_cols = [c for c in df.columns if str(c).strip().lower() in ["month", "mon", "mnth", "m"]]
            if month_cols:
                col_mapping["MONTH"] = month_cols[0]
                
            year_cols = [c for c in df.columns if str(c).strip().lower() in ["year", "yr", "y"]]
            if year_cols:
                col_mapping["YEAR"] = year_cols[0]
                
            ddo_cols = [c for c in df.columns if str(c).strip().lower() in ["ddo_cd", "ddo", "ddo_code", "ddo_c", "ddo desc", "ddo_desc"]]
            if ddo_cols:
                col_mapping["DDO_CD"] = ddo_cols[0]
                
            missing = [c for c in ["TRY_CD", "MONTH", "YEAR", "DDO_CD"] if c not in col_mapping]
            if missing:
                return {"error": f"Missing required columns in Excel: {', '.join(missing)}. Found: {list(df.columns)}"}
                
            tasks = []
            for idx, row in df.iterrows():
                try_val = str(row[col_mapping["TRY_CD"]]).strip()
                month_val = str(row[col_mapping["MONTH"]]).strip()
                year_val = str(row[col_mapping["YEAR"]]).strip()
                ddo_val = str(row[col_mapping["DDO_CD"]]).strip()
                
                if not try_val or not month_val or not year_val or not ddo_val or try_val == "nan" or month_val == "nan" or year_val == "nan" or ddo_val == "nan":
                    continue
                
                if month_val.endswith(".0"): month_val = month_val[:-2]
                if year_val.endswith(".0"): year_val = year_val[:-2]
                if ddo_val.endswith(".0"): ddo_val = ddo_val[:-2]
                
                tasks.append({
                    "TRY_CD": try_val,
                    "MONTH": month_val,
                    "YEAR": year_val,
                    "DDO_CD": ddo_val
                })
                
            if not tasks:
                return {"error": "No valid data rows found in selected Excel file."}
                
            return {"success": True, "filename": os.path.basename(file_path), "tasks": tasks}
        except Exception as e:
            return {"error": str(e)}

    def fetch_ddo_from_ifms(self, config):
        try:
            import n5
            import time

            # Reuse active connected session instead of killing browser & orphaning IFMIS lock
            if (
                self._downloader_runner
                and getattr(self._downloader_runner, 'is_session_active', False)
                and self._downloader_runner._is_browser_alive_safe()
            ):
                runner = self._downloader_runner
                runner.current_treasury = config.get("treasury", "")
                runner.entry_user.val = config.get("operator", "")
                runner.entry_pwd.val = config.get("password", "")
                runner.abort_event.clear()
                runner.download_stop_event.clear()
                runner.current_action = "REFETCH"
                runner.action_event.set()
                runner.log("⚡ Reusing active IFMS browser session to fetch DDOs...", tag="success")
                return {"status": "started"}

            if self._downloader_runner:
                try:
                    self._downloader_runner.download_stop_event.set()
                    self._downloader_runner.abort_event.set()
                    if hasattr(self._downloader_runner, 'action_event'):
                        self._downloader_runner.action_event.set()
                    # Never call active_browser.close() from RPC thread (Playwright greenlet affinity)
                    time.sleep(0.4)
                except Exception:
                    pass

            self._downloader_runner = PlaywrightBridgeRunner(self.api, config)
            self._downloader_runner.current_action = "FETCH"

            user = config.get("operator", "")
            pwd = config.get("password", "")

            thread = threading.Thread(
                target=n5.ReportAutomationGUI._playwright_state_machine,
                args=(self._downloader_runner, user, pwd),
                daemon=True
            )
            thread.start()
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def start_pol_download(self, config):
        try:
            import n5
            import time

            excel_tasks = config.get("excel_tasks")

            has_live_session = (
                self._downloader_runner
                and getattr(self._downloader_runner, 'is_session_active', False)
                and self._downloader_runner._is_browser_alive_safe()
            )
            if has_live_session:
                runner = self._downloader_runner
                runner.entry_user.val = config.get("operator", "") or runner.entry_user.val
                runner.entry_pwd.val = config.get("password", "") or runner.entry_pwd.val
                if not excel_tasks:
                    from_date_raw = config.get("date_from", "")
                    to_date_raw = config.get("date_to", "")
                    runner.from_date = runner._format_date(from_date_raw)
                    runner.to_date = runner._format_date(to_date_raw)
                    runner.entry_from.val = runner.from_date
                    runner.entry_to.val = runner.to_date
                    runner.sna_dropdown.val = config.get("type", "Non-SNA")
                runner.threads_dropdown.val = str(config.get("threads", "2"))
            else:
                if self._downloader_runner:
                    try:
                        self._downloader_runner.download_stop_event.set()
                        self._downloader_runner.abort_event.set()
                        if hasattr(self._downloader_runner, 'action_event'):
                            self._downloader_runner.action_event.set()
                        # Never call active_browser.close() from RPC thread (Playwright greenlet affinity)
                        time.sleep(0.4)
                    except Exception:
                        pass
                self._downloader_runner = PlaywrightBridgeRunner(self.api, config)
                runner = self._downloader_runner

            if excel_tasks:
                runner.excel_tasks = excel_tasks
                runner.download_params = {
                    "is_excel": True,
                    "is_retry": False
                }
            else:
                runner.excel_tasks = None
                selected_ddos_full = self._resolve_selected_ddos(runner, config)

                if not selected_ddos_full:
                    err_msg = "No matching DDOs found for the selected treasury. Please re-fetch DDOs and try again."
                    runner.log(f"❌ Error: {err_msg}", tag="failed")
                    self._push_call("onDownloadError", {"message": err_msg})
                    return {"error": err_msg}

                runner.ddo_checkboxes = {ddo: MockQtWidget(True) for ddo in selected_ddos_full}
                runner.ddo_widgets = {ddo: MockQtWidget() for ddo in selected_ddos_full}

                clean_treasury = config.get("treasury", "").split("-")[-1].replace(" Treasury", "").replace(" TREASURY", "").replace(" District", "").replace(" Office", "").strip()
                runner.download_params = {
                    "ddos": selected_ddos_full,
                    "from_date": runner.from_date,
                    "to_date": runner.to_date,
                    "sna_val": "1" if config.get("type", "Non-SNA") == "Non-SNA" else "0",
                    "clean_treasury": clean_treasury,
                    "treasury_name": config.get("treasury", ""),
                    "is_retry": False
                }

            user = config.get("operator", "")
            pwd = config.get("password", "")

            runner.abort_event.clear()
            runner.download_stop_event.clear()
            runner.keep_alive = bool(config.get("keep_alive", True))
            runner.current_action = "DOWNLOAD"
            runner.action_event.set()

            if not has_live_session:
                thread = threading.Thread(
                    target=n5.ReportAutomationGUI._playwright_state_machine,
                    args=(runner, user, pwd),
                    daemon=True
                )
                thread.start()

            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def stop_pol_download(self):
        if self._downloader_runner:
            try:
                if hasattr(self._downloader_runner, 'pause_event'):
                    self._downloader_runner.pause_event.set()
                self._downloader_runner.download_stop_event.set()
                keep_alive = bool(getattr(self._downloader_runner, 'keep_alive', True))
                cur_action = str(getattr(self._downloader_runner, 'current_action', '') or '').upper()
                if (not keep_alive) or (cur_action in ('FETCH', 'REFETCH', 'LOGIN', '')):
                    self._downloader_runner.abort_event.set()
                if hasattr(self._downloader_runner, 'action_event'):
                    self._downloader_runner.action_event.set()
                # Never close active_browser from an RPC thread (Playwright greenlet affinity):
                # the worker thread checks download_stop_event/abort_event and manages cleanup/WAIT.
            except Exception as stop_err:
                print(f"[POLService] Warning signaling download stop: {stop_err}")
            return True
        return False

    def pause_pol_download(self):
        if self._downloader_runner:
            self._downloader_runner.pause_pol_download()
            return {"status": "paused"}
        return {"error": "No active downloader session."}

    def resume_pol_download(self):
        if self._downloader_runner:
            self._downloader_runner.resume_pol_download()
            return {"status": "resumed"}
        return {"error": "No active downloader session."}

    def get_pol_download_dir(self):
        """Resolve the active POL downloads directory on disk."""
        target = ""
        try:
            target = self.api.workspace._get_treasury_dir() or ""
        except Exception:
            target = ""
        if not target:
            target = self._settings.get("downloader_folder", "")
        if not target:
            target = os.path.join(self.api._base_dir, "downloads")
        return target

    def open_pol_download_folder(self):
        """Open the active POL downloads directory in File Explorer (Desktop mode)."""
        target = self.get_pol_download_dir()
        if target:
            os.makedirs(target, exist_ok=True)
            if os.path.exists(target):
                self.api.open_file(target)
                return {"status": "opened", "path": target}
        return {"error": "Downloads folder not found"}

    def get_pol_session_status(self):
        """Return live POL / IFMIS portal session status including heartbeat state."""
        try:
            from services.voucher_session_manager import session_manager
            session_manager.sync_storage_paths(self._settings)
            st = session_manager.get_status()
            runner = self._downloader_runner
            if runner and getattr(runner, "is_session_active", False) and runner._is_browser_alive_safe():
                st["browser_alive"] = True
                if st.get("status") in ("idle", "logged_out"):
                    st["status"] = "active"
            return st
        except Exception as e:
            return {"status": "idle", "error": str(e)}

    def logout_pol_session(self):
        """Safely stop any active POL session and log out on IFMIS to release portal lock."""
        try:
            if self._downloader_runner:
                try:
                    if hasattr(self._downloader_runner, "pause_event"):
                        self._downloader_runner.pause_event.set()
                    self._downloader_runner.download_stop_event.set()
                    self._downloader_runner.abort_event.set()
                    if hasattr(self._downloader_runner, "action_event"):
                        self._downloader_runner.action_event.set()
                    self._downloader_runner.is_session_active = False
                except Exception:
                    pass
            from services.voucher_session_manager import session_manager
            session_manager.sync_storage_paths(self._settings)
            def _log_cb(msg, lvl="info"):
                if self._downloader_runner:
                    self._downloader_runner.log(msg, tag="success" if lvl == "success" else ("failed" if lvl == "error" else "normal"))
            ok = session_manager.safe_logout(log_cb=_log_cb, silent=False)
            return {"status": "logged_out" if ok else "error"}
        except Exception as e:
            return {"error": str(e)}

    def _resolve_selected_ddos(self, runner, config):
        """Resolve full 'code-name' DDO labels from live list, local ddo.txt, or payload fallback."""
        all_ddos = list(getattr(runner, "live_ddos_list", None) or [])
        treasury = config.get("treasury", "")
        if not all_ddos and treasury:
            all_ddos = runner.load_ddos_from_local(treasury)
        if not all_ddos and treasury:
            all_ddos = [
                f"{d['code']}-{d['name']}" if d.get("name") else d["code"]
                for d in (self.get_ddo_list(treasury) or [])
                if d.get("code")
            ]
        if not all_ddos and config.get("ddo_full_list"):
            all_ddos = list(config.get("ddo_full_list") or [])

        selected_ddos_full = []
        requested_codes = {
            (str(c).split("-")[0].strip() if "-" in str(c) else str(c).strip())
            for c in (config.get("ddo_list") or [])
            if str(c).strip()
        }
        for ddo_str in all_ddos:
            code = ddo_str.split("-")[0].strip() if "-" in ddo_str else ddo_str.strip()
            if code in requested_codes:
                selected_ddos_full.append(ddo_str)

        if not selected_ddos_full and config.get("ddo_full_list"):
            selected_ddos_full = [str(s).strip() for s in config.get("ddo_full_list") if str(s).strip()]
        return selected_ddos_full

    @staticmethod
    def _normalize_sna_val(type_value) -> str:
        """Maps the UI bill-type label to the SNA flag used by the downloader ('1'/'0')."""
        raw = str(type_value if type_value is not None else "").strip()
        if raw in ("0", "1"):
            return raw
        return "1" if raw.lower().replace(" ", "-") == "non-sna" else "0"

    def retry_pol_download(self, config=None):
        try:
            if not self._downloader_runner:
                self._downloader_runner = PlaywrightBridgeRunner(self.api, config or {})

            if config and isinstance(config, dict):
                operator = config.get("operator", "").strip()
                password = config.get("password", "").strip()
                runner = self._downloader_runner

                # B-17: a retry must reproduce the original request exactly.
                # The primary path formats dates to DD/MM/YYYY and maps the bill type
                # to the '1'/'0' SNA flag; the retry path previously did neither.
                from_date = runner._format_date(config.get("date_from", ""))
                to_date = runner._format_date(config.get("date_to", ""))
                sna_val = self._normalize_sna_val(config.get("type", "Non-SNA"))

                excel_tasks = config.get("excel_tasks") or []
                is_excel = len(excel_tasks) > 0
                if not is_excel and (not from_date or not to_date):
                    return {"error": "Retry requires the original date range (date_from/date_to)."}

                clean_treasury = str(config.get("treasury", "") or "")
                clean_treasury = (clean_treasury.split("-")[-1]
                                  .replace(" Treasury", "").replace(" TREASURY", "")
                                  .replace(" District", "").replace(" Office", "").strip())

                update = {
                    "operator": operator,
                    "password": password,
                    "is_excel": is_excel,
                    "excel_tasks": excel_tasks,
                    "from_date": from_date,
                    "to_date": to_date,
                    "type": sna_val,
                    "sna_val": sna_val,
                    "threads": config.get("threads", 2),
                    "clean_treasury": clean_treasury,
                    "treasury_name": config.get("treasury", ""),
                    # Recorded so a completed retry can be verified against what was asked for.
                    "requested_from_date": from_date,
                    "requested_to_date": to_date,
                }
                # Only replace the DDO list when the caller supplied one; otherwise keep the
                # full "code - name" entries captured by the original download.
                if config.get("ddo_list"):
                    resolved_ddos = self._resolve_selected_ddos(runner, config)
                    update["ddos"] = resolved_ddos or config.get("ddo_list", [])

                runner.keep_alive = bool(config.get("keep_alive", getattr(runner, "keep_alive", True)))
                runner.abort_event.clear()
                runner.download_stop_event.clear()
                runner.download_params.update(update)

            thread = threading.Thread(
                target=self._downloader_runner.trigger_retry_phase,
                args=(self._downloader_runner.download_params,),
                daemon=True
            )
            thread.start()
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}

    def rerun_skipped_pol_download(self, config):
        try:
            if not config:
                return {"error": "Invalid configuration."}
            
            operator = config.get("operator", "").strip()
            password = config.get("password", "").strip()
            
            if not operator or not password:
                return {"error": "Username and Password are required."}

            if not self._downloader_runner:
                self._downloader_runner = PlaywrightBridgeRunner(self.api, config)

            runner = self._downloader_runner
            # B-17: same request reproduction rules as retry_pol_download.
            from_date = runner._format_date(config.get("date_from", ""))
            to_date = runner._format_date(config.get("date_to", ""))
            sna_val = self._normalize_sna_val(config.get("type", "Non-SNA"))
            clean_treasury = str(config.get("treasury", "") or "")
            clean_treasury = (clean_treasury.split("-")[-1]
                              .replace(" Treasury", "").replace(" TREASURY", "")
                              .replace(" District", "").replace(" Office", "").strip())

            is_excel = bool(config.get("excel_tasks"))
            resolved_ddos = [] if is_excel else (self._resolve_selected_ddos(runner, config) or config.get("ddo_list", []))
            runner.keep_alive = bool(config.get("keep_alive", getattr(runner, "keep_alive", True)))
            runner.abort_event.clear()
            runner.download_stop_event.clear()

            runner.download_params = {
                "operator": operator,
                "password": password,
                "is_excel": is_excel,
                "excel_tasks": config.get("excel_tasks", []),
                "ddos": resolved_ddos,
                "from_date": from_date,
                "to_date": to_date,
                "type": sna_val,
                "sna_val": sna_val,
                "threads": config.get("threads", 2),
                "clean_treasury": clean_treasury,
                "treasury_name": config.get("treasury", ""),
                "requested_from_date": from_date,
                "requested_to_date": to_date,
            }

            thread = threading.Thread(
                target=self._downloader_runner.trigger_rerun_skipped_phase,
                args=(self._downloader_runner.download_params,),
                daemon=True
            )
            thread.start()
            
            return {"status": "started"}
        except Exception as e:
            return {"error": str(e)}


# ── POL Downloader Playwright Bridge Helper Classes ───────────────────
class MockQtWidget:
    def __init__(self, val="", name=""):
        self.val = val
        self.name = name
        self.api = None

    def get(self):
        return self.val

    def currentText(self):
        return str(self.val)

    def text(self):
        return str(self.val)

    def setText(self, text):
        self.val = str(text)
        if not self.api:
            return
        if self.name == "downloaded" and "Downloaded:" in self.val:
            try:
                count = int(self.val.split(":")[-1].strip())
                self.api._push_call("onDownloadStatsUpdate", {"downloaded": count})
            except: pass
        elif self.name == "skipped" and "Skipped:" in self.val:
            try:
                count = int(self.val.split(":")[-1].strip())
                self.api._push_call("onDownloadStatsUpdate", {"skipped": count})
            except: pass
        elif self.name == "failed" and "Failed:" in self.val:
            try:
                count = int(self.val.split(":")[-1].strip())
                self.api._push_call("onDownloadStatsUpdate", {"failed": count})
            except: pass

    def configure(self, *args, **kwargs):
        if "text" in kwargs:
            self.setText(kwargs["text"])
        text = kwargs.get("text", "")
        if self.name == "btn_run" and text == "Start Download" and self.api:
            self.api._push_call("onDownloadComplete", {})

    def setEnabled(self, *args, **kwargs):
        pass

    def show(self):
        if self.name == "fetch_overlay" and self.api:
            self.api._push_call("showProgress", "Fetching DDOs from IFMS...")

    def hide(self):
        if self.name == "fetch_overlay" and self.api:
            self.api._push_call("hideProgress", {})

    def __getattr__(self, name):
        widget = MockQtWidget(name=name)
        widget.api = self.api
        setattr(self, name, widget)
        return widget

    def __call__(self, *args, **kwargs):
        return self

    def set(self, val):
        if self.name == "progress_bar" and self.api:
            try:
                self.api._push_call("onDownloadProgress", {"percent": float(val) * 100})
            except Exception:
                pass


class PlaywrightBridgeRunner:
    def __init__(self, api_instance, config=None):
        config = config or {}
        self.api = api_instance
        self.config = config
        self.global_ddo_cache = {}
        self.global_ddo_cache_lock = threading.Lock()
        
        self.current_treasury = config.get("treasury", "")
        
        self.entry_user = MockQtWidget(config.get("operator", ""))
        self.entry_pwd = MockQtWidget(config.get("password", ""))
        self.threads_dropdown = MockQtWidget(str(config.get("threads", "2")))
        self.sna_dropdown = MockQtWidget(config.get("type", "Non-SNA"))
        
        from_date_raw = config.get("date_from", "")
        to_date_raw = config.get("date_to", "")
        
        self.from_date = self._format_date(from_date_raw)
        self.to_date = self._format_date(to_date_raw)
        
        self.entry_from = MockQtWidget(self.from_date)
        self.entry_to = MockQtWidget(self.to_date)
        
        self.btn_run = MockQtWidget(name="btn_run")
        self.btn_run.api = api_instance
        self.btn_fetch_ddo = MockQtWidget()
        self.btn_fetch_local_ddo = MockQtWidget()
        self.btn_treasury = MockQtWidget()
        self.fetch_overlay = MockQtWidget(name="fetch_overlay")
        self.fetch_overlay.api = api_instance
        self.progress_bar = MockQtWidget(name="progress_bar")
        self.progress_bar.api = api_instance
        self.pct_label = MockQtWidget()
        self.btn_retry = MockQtWidget()
        self.btn_stop = MockQtWidget()
        self.btn_date_from = MockQtWidget()
        self.btn_date_to = MockQtWidget()
        self.select_all_cb = MockQtWidget()
        self.select_all_var = MockQtWidget(False)
        self.lbl_selected_count = MockQtWidget()
        
        self.lbl_downloaded = MockQtWidget("Downloaded: 0", name="downloaded")
        self.lbl_downloaded.api = api_instance
        self.lbl_skipped = MockQtWidget("Skipped: 0", name="skipped")
        self.lbl_skipped.api = api_instance
        self.lbl_failed = MockQtWidget("Failed: 0", name="failed")
        self.lbl_failed.api = api_instance
        
        self.ddo_checkboxes = {ddo: MockQtWidget(True) for ddo in config.get("ddo_list", [])}
        self.ddo_widgets = {ddo: MockQtWidget() for ddo in config.get("ddo_list", [])}
        
        self.live_ddos_list = []
        self.failed_ddos_list = []
        self.excel_tasks = None
        self.download_params = {}
        
        self.global_downloaded_count = 0
        self.global_skipped_count = 0
        self.global_failed_count = 0
        self.global_step_counter = 0
        self.global_total_steps = 0
        self.session_expired = False
        self.needs_relogin = False
        self.relogin_succeeded = False
        self.session_generation = 0
        self.auto_retry_count = 0
        self.relogin_lock = threading.Lock()
        
        self.stats_lock = threading.Lock()
        self.abort_event = threading.Event()
        self.download_stop_event = threading.Event()
        self.action_event = threading.Event()
        
        self.current_action = "DOWNLOAD"
        self.active_browser = None
        self.is_session_active = False
        self.stop_browser_monitor = True
        
    def _format_date(self, date_str):
        if not date_str:
            return ""
        try:
            parts = date_str.split('-')
            if len(parts) == 3:
                return f"{parts[2]}/{parts[1]}/{parts[0]}"
        except Exception:
            pass
        return date_str
        
    def get_downloader_folder(self):
        try:
            configured = self.api.workspace._get_treasury_dir()
            if configured:
                return configured
        except Exception:
            pass
        return self.api._settings.get("downloader_folder", "")
        
    def log(self, message, tag="normal"):
        color_map = {
            "success": "#10b981",
            "failed": "#ef4444",
            "skipped": "#f59e0b"
        }
        color = color_map.get(tag, "var(--text-primary)")
        self.api._push_call("onDownloadLog", {"text": message, "color": color})
        
    def update_progress(self, val, text=""):
        self.api._push_call("onDownloadProgress", {"percent": val * 100})
        
    def after(self, delay, callback):
        if delay == 0:
            callback()
        else:
            threading.Timer(delay / 1000.0, callback).start()
            
    def _populate_ddos(self, ddos):
        self.live_ddos_list = ddos
        parsed_ddos = []
        for ddo in ddos:
            if '-' in ddo:
                parts = ddo.split('-', 1)
                parsed_ddos.append({"code": parts[0].strip(), "name": parts[1].strip()})
            else:
                parsed_ddos.append({"code": ddo, "name": ""})
        
        self.ddo_checkboxes = {ddo: MockQtWidget(True) for ddo in ddos}
        self.ddo_widgets = {ddo: MockQtWidget() for ddo in ddos}
        
        self.api._push_call("onDDOsFetchedFromIFMS", parsed_ddos)

    def _is_browser_alive_safe(self):
        try:
            br = getattr(self, "active_browser", None)
            pg = getattr(self, "active_page", None)
            if not br or not br.is_connected():
                return False
            if pg is not None and pg.is_closed():
                return False
            return True
        except Exception:
            return False

    def set_page_title(self, page): pass
    def maximize_browser_window(self): pass
    def start_browser_minimized_monitor(self): pass


# Dynamic binding of n5.py methods to PlaywrightBridgeRunner
try:
    import n5
    PlaywrightBridgeRunner._playwright_state_machine = n5.ReportAutomationGUI._playwright_state_machine
    PlaywrightBridgeRunner.download_worker_loop = n5.ReportAutomationGUI.download_worker_loop
    PlaywrightBridgeRunner.trigger_download_phase = n5.ReportAutomationGUI.trigger_download_phase
    PlaywrightBridgeRunner.trigger_retry_phase = n5.ReportAutomationGUI.trigger_retry_phase
    PlaywrightBridgeRunner.update_selected_count = n5.ReportAutomationGUI.update_selected_count
    PlaywrightBridgeRunner.save_credentials = n5.ReportAutomationGUI.save_credentials
    PlaywrightBridgeRunner._resolve_ddo_file_path = n5.ReportAutomationGUI._resolve_ddo_file_path
    PlaywrightBridgeRunner._get_pol_session_manager = n5.ReportAutomationGUI._get_pol_session_manager
    PlaywrightBridgeRunner._is_browser_dead = n5.ReportAutomationGUI._is_browser_dead
    PlaywrightBridgeRunner._clear_ifmis_server_lock = n5.ReportAutomationGUI._clear_ifmis_server_lock
    PlaywrightBridgeRunner._persist_session_cookies = n5.ReportAutomationGUI._persist_session_cookies
    PlaywrightBridgeRunner._locate_login_page = n5.ReportAutomationGUI._locate_login_page
    PlaywrightBridgeRunner._wait_out_portal_lock = n5.ReportAutomationGUI._wait_out_portal_lock
    PlaywrightBridgeRunner._send_playwright_heartbeat = n5.ReportAutomationGUI._send_playwright_heartbeat
    PlaywrightBridgeRunner.safe_logout_session = n5.ReportAutomationGUI.safe_logout_session
    PlaywrightBridgeRunner.load_ddos_from_local = n5.ReportAutomationGUI.load_ddos_from_local
    PlaywrightBridgeRunner.disable_all_ui = n5.ReportAutomationGUI.disable_all_ui
    PlaywrightBridgeRunner.enable_download_ui = n5.ReportAutomationGUI.enable_download_ui
    PlaywrightBridgeRunner.setup_network_logging = n5.ReportAutomationGUI.setup_network_logging
    PlaywrightBridgeRunner.find_treasury_key = n5.ReportAutomationGUI.find_treasury_key
    PlaywrightBridgeRunner.load_all_local_ddo_map = n5.ReportAutomationGUI.load_all_local_ddo_map
    PlaywrightBridgeRunner.pause_pol_download = n5.ReportAutomationGUI.pause_pol_download
    PlaywrightBridgeRunner.resume_pol_download = n5.ReportAutomationGUI.resume_pol_download
    PlaywrightBridgeRunner.trigger_rerun_skipped_phase = n5.ReportAutomationGUI.trigger_rerun_skipped_phase
except Exception as e:
    print(f"Warning: n5 module binding deferred or unavailable: {e}")
