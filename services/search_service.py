# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.2 — Omni-Search & Global Entity Dossier Service
Provides Google-like instant entity lookup across POL, VLC, and PayRoll datasets.
Returns a 360-degree forensic dossier for any Bank Account, Beneficiary Name,
Voucher Number, UTR Number, or DDO Code.
"""
import os
import time
import sqlite3
import pandas as pd
from services.common import clean_nans, clean_df_for_json


class SearchService:
    def __init__(self, api):
        self.api = api

    @property
    def _db_path(self):
        if self.api is not None and hasattr(self.api, "get_active_db_path"):
            try:
                p = self.api.get_active_db_path()
                if p and os.path.exists(p) and os.path.getsize(p) > 0:
                    return p
            except Exception:
                pass
        try:
            import merge_logic
            active_db = getattr(merge_logic, "DB_NAME", None)
            if active_db and os.path.exists(active_db):
                return active_db
        except Exception:
            active_db = None
        direct = os.path.join(self.api._base_dir, "POL Analyser", "payments.db")
        if os.path.exists(direct):
            return direct
        return active_db or direct

    @property
    def _payroll_db_path(self):
        if self.api is not None and hasattr(self.api, "get_active_payroll_db_path"):
            try:
                p = self.api.get_active_payroll_db_path()
                if p and os.path.exists(p) and os.path.getsize(p) > 0:
                    return p
            except Exception:
                pass
        try:
            import payroll_merge_logic
            active_db = getattr(payroll_merge_logic, "DB_NAME", None)
            if active_db and os.path.exists(active_db):
                return active_db
        except Exception:
            active_db = None
        direct = os.path.join(self.api._base_dir, "PayRoll Analyser", "salary_data.db")
        if os.path.exists(direct):
            return direct
        return active_db or direct

    def search_entity(self, query):
        """
        Executes a global search across all datasets.
        Returns a comprehensive list of matching entities with 360-degree forensic dossiers.
        """
        q = str(query or "").strip()
        if not q or len(q) < 2:
            return {
                "query": q,
                "found": False,
                "total_matches": 0,
                "elapsed_seconds": 0.0,
                "results": [],
                "error": "Search query must be at least 2 characters."
            }

        t0 = time.perf_counter()
        clean_q = q.replace("'", "''")

        results_list = []
        recent_rows = []
        recent_cols = []
        payroll_acc_set = set()
        payroll_name_set = set()

        # 1. Cross-check PayRoll Database for fast indexing
        payroll_db = self._payroll_db_path
        if os.path.exists(payroll_db):
            try:
                con_pay = sqlite3.connect(f"file:{os.path.abspath(payroll_db)}?mode=ro", uri=True, timeout=2.0)
                cur_pay = con_pay.cursor()
                pay_tables = [r[0] for r in cur_pay.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
                for p_tbl in ("salary_records", "master_employees", "clean_salary_data"):
                    if p_tbl in pay_tables:
                        cols = [c[1] for c in cur_pay.execute(f"PRAGMA table_info({p_tbl});").fetchall()]
                        p_acc = next((c for c in cols if "account" in c.lower() or "acc" in c.lower()), None)
                        p_name = next((c for c in cols if "name" in c.lower() or "emp" in c.lower()), None)
                        p_desig = next((c for c in cols if "desig" in c.lower() or "post" in c.lower()), None)
                        p_net = next((c for c in cols if "net" in c.lower() or "gross" in c.lower() or "salary" in c.lower()), None)

                        conds = []
                        params = []
                        if p_acc:
                            conds.append(f'CAST("{p_acc}" AS TEXT) LIKE ?')
                            params.append(f"%{q}%")
                        if p_name:
                            conds.append(f'lower(CAST("{p_name}" AS TEXT)) LIKE ?')
                            params.append(f"%{q.lower()}%")

                        if conds:
                            sql = f'SELECT * FROM "{p_tbl}" WHERE {" OR ".join(conds)} LIMIT 20;'
                            for row in cur_pay.execute(sql, params).fetchall():
                                m = {cols[i]: row[i] for i in range(len(cols))}
                                a_val = str(m.get(p_acc, "")).strip().replace(".0", "")
                                n_val = str(m.get(p_name, "")).strip()
                                if a_val:
                                    payroll_acc_set.add(a_val)
                                    payroll_acc_set.add(a_val.lstrip("0"))
                                if n_val:
                                    payroll_name_set.add(n_val.lower())

                                results_list.append({
                                    "type": "payroll_employee",
                                    "key": a_val or n_val,
                                    "value": a_val or n_val,
                                    "party_name": n_val or "Employee",
                                    "designation": str(m.get(p_desig, "Govt Employee")),
                                    "total_amount": float(pd.to_numeric(m.get(p_net, 0), errors="coerce") or 0),
                                    "count": 1,
                                    "ddo_count": 1,
                                    "ddo_list": [str(m.get("DDO_CODE", m.get("ddo", "PayRoll")))],
                                    "account_list": [a_val] if a_val else [],
                                    "vouchers": [],
                                    "in_payroll": True
                                })
                con_pay.close()
            except Exception as e:
                print(f"PayRoll scan error: {e}")

        # 2. Query POL Database directly via SQLite (Indexed B-Tree Accelerated)
        pol_db = self._db_path
        if os.path.exists(pol_db):
            try:
                con = sqlite3.connect(f"file:{os.path.abspath(pol_db)}?mode=ro", uri=True)
                con.row_factory = sqlite3.Row
                cur = con.cursor()

                # Verify table exists
                tbl_check = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='ddo_payments';").fetchone()
                if tbl_check:
                    cols = [c[1] for c in cur.execute("PRAGMA table_info(ddo_payments);").fetchall()]
                    norm_cols = {c.lower().replace(" ", "_").replace(".", ""): c for c in cols}
                    acc_col = norm_cols.get("account_number") or norm_cols.get("accountnumber") or norm_cols.get("acc_no")
                    name_col = norm_cols.get("party_name") or norm_cols.get("partyname") or norm_cols.get("beneficiary_name")
                    vch_col = norm_cols.get("voucher_number") or norm_cols.get("vouchernumber") or norm_cols.get("vch_no")
                    amt_col = norm_cols.get("amount_paid") or norm_cols.get("amountpaid") or norm_cols.get("amount")
                    utr_col = norm_cols.get("utr_number") or norm_cols.get("utr")
                    ddo_col = norm_cols.get("vlc_ddo_cd") or norm_cols.get("ddo_code") or norm_cols.get("source_file")

                    is_digits = q.isdigit()
                    is_pure_text = q.replace(" ", "").isalpha()
                    amt_sql_expr = f"COALESCE(CAST(NULLIF(replace(replace(replace(trim(CAST(\"{amt_col}\" AS TEXT)), ',', ''), '₹', ''), ' ', ''), '') AS REAL), 0.0)"

                    matches_rows = []

                    if is_digits:
                        # 1. Exact match on Account_Number (instant O(1) B-tree lookup, ~2ms)
                        if acc_col:
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{acc_col}" = ?
                            LIMIT 300;"""
                            cur.execute(sql, (q,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                        # 2. If exact returned 0 rows, check prefix match on Account_Number
                        if not matches_rows and acc_col:
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{acc_col}" LIKE ? || '%'
                            LIMIT 150;"""
                            cur.execute(sql, (q,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                        # 3. If still 0 rows, check Voucher Number prefix
                        if not matches_rows and vch_col:
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{vch_col}" LIKE ? || '%'
                            LIMIT 100;"""
                            cur.execute(sql, (q,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                    elif is_pure_text:
                        # 1. Prefix match on Party_Name (indexed B-tree range scan, ~15ms)
                        # Handles variable whitespace between words (e.g. 'VISHWAS  RAWAT')
                        q_words = [w.strip() for w in q.split() if w.strip()]
                        if name_col:
                            if len(q_words) > 1:
                                prefix_pat = q_words[0] + "%" + "%".join(q_words[1:]) + "%"
                            else:
                                prefix_pat = q + "%"
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{name_col}" LIKE ?
                            LIMIT 500;"""
                            cur.execute(sql, (prefix_pat,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                        # 2. Substring / multi-word match on Party_Name only if prefix returned few results and query is at least 3 chars
                        if len(matches_rows) < 30 and len(q) >= 3 and name_col:
                            if len(q_words) > 1:
                                and_clauses = " AND ".join([f'"{name_col}" LIKE ?' for _ in q_words])
                                params = [f'%{w}%' for w in q_words]
                                sql = f"""SELECT 
                                    trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                    trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                    trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                    {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                    {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                    {amt_sql_expr} as Amount
                                FROM ddo_payments
                                WHERE {and_clauses}
                                LIMIT {500 - len(matches_rows)};"""
                                cur.execute(sql, tuple(params))
                                existing_keys = {(r["Account_Number"], r["Voucher_Number"], r["Amount"]) for r in matches_rows}
                                for r in cur.fetchall():
                                    d = dict(r)
                                    k = (d["Account_Number"], d["Voucher_Number"], d["Amount"])
                                    if k not in existing_keys:
                                        matches_rows.append(d)
                                        existing_keys.add(k)
                            else:
                                sql = f"""SELECT 
                                    trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                    trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                    trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                    {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                    {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                    {amt_sql_expr} as Amount
                                FROM ddo_payments
                                WHERE "{name_col}" LIKE '%' || ? || '%' AND NOT ("{name_col}" LIKE ? || '%')
                                LIMIT {500 - len(matches_rows)};"""
                                cur.execute(sql, (q, q))
                                matches_rows.extend([dict(r) for r in cur.fetchall()])

                    else:
                        # Alphanumeric / mixed (e.g. Voucher Number with slashes, Party Name with numbers, or UTR)
                        q_words = [w.strip() for w in q.split() if w.strip()]
                        if name_col:
                            prefix_pat = (q_words[0] + "%" + "%".join(q_words[1:]) + "%") if len(q_words) > 1 else (q + "%")
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{name_col}" LIKE ?
                            LIMIT 300;"""
                            cur.execute(sql, (prefix_pat,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                        if len(matches_rows) < 50 and vch_col:
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{vch_col}" LIKE ? || '%'
                            LIMIT 100;"""
                            cur.execute(sql, (q,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                        if len(matches_rows) < 50 and utr_col:
                            sql = f"""SELECT 
                                trim(CAST("{acc_col}" AS TEXT)) as Account_Number,
                                trim(CAST("{name_col}" AS TEXT)) as Party_Name,
                                trim(CAST("{vch_col}" AS TEXT)) as Voucher_Number,
                                {f'trim(CAST("{utr_col}" AS TEXT))' if utr_col else "''"} as UTR_Number,
                                {f'trim(CAST("{ddo_col}" AS TEXT))' if ddo_col else "''"} as DDO_Code,
                                {amt_sql_expr} as Amount
                            FROM ddo_payments
                            WHERE "{utr_col}" LIKE ? || '%'
                            LIMIT 100;"""
                            cur.execute(sql, (q,))
                            matches_rows.extend([dict(r) for r in cur.fetchall()])

                    if matches_rows:
                        matches_df = pd.DataFrame(matches_rows)
                        recent_rows, recent_cols = clean_df_for_json(matches_df.head(50), limit=50)

                        # Group by Account Number
                        acc_groups = matches_df.groupby("Account_Number")
                        for acc, grp in acc_groups:
                            s_acc = str(acc).strip()
                            if s_acc and s_acc.lower() != "nan" and s_acc != "None":
                                is_in_pay = (s_acc in payroll_acc_set or s_acc.lstrip("0") in payroll_acc_set)
                                top_party = str(grp["Party_Name"].mode().iloc[0] if not grp["Party_Name"].empty else "N/A")
                                vchs = [{"voucher_no": str(r["Voucher_Number"]), "amount": float(r["Amount"])} for _, r in grp.head(10).iterrows()]
                                
                                # Query total transactions & amount directly for this account to guarantee 100% synchronization
                                # with Account search and Excel export dossier!
                                try:
                                    cur.execute(f'''SELECT count(1), COALESCE(sum(CAST(NULLIF(replace(replace(replace(trim(CAST("{amt_col}" AS TEXT)), ',', ''), '₹', ''), ' ', ''), '') AS REAL)), 0.0)
                                                   FROM ddo_payments
                                                   WHERE "{acc_col}" = ? OR "{acc_col}" = ?''', (s_acc, s_acc.lstrip("0") if s_acc.lstrip("0") else s_acc))
                                    acc_stat = cur.fetchone()
                                    total_acc_count = int(acc_stat[0]) if acc_stat and acc_stat[0] else len(grp)
                                    total_acc_amt = float(acc_stat[1]) if acc_stat and acc_stat[1] is not None else float(grp["Amount"].sum())
                                except Exception:
                                    total_acc_count = len(grp)
                                    total_acc_amt = float(grp["Amount"].sum())

                                results_list.append({
                                    "type": "account",
                                    "key": s_acc,
                                    "value": s_acc,
                                    "party_name": top_party,
                                    "total_amount": total_acc_amt,
                                    "count": total_acc_count,
                                    "ddo_count": int(len([x for x in grp["DDO_Code"].unique() if str(x).strip() and str(x).lower() not in ("nan", "none")])),
                                    "ddo_list": [str(x) for x in grp["DDO_Code"].unique() if str(x).strip() and str(x).lower() not in ("nan", "none")][:10],
                                    "account_list": [s_acc],
                                    "vouchers": vchs,
                                    "in_payroll": is_in_pay
                                })

                        # Group by Party Name if query was text
                        name_groups = matches_df.groupby("Party_Name")
                        q_words = [w.lower() for w in q.split() if w]
                        for name, grp in name_groups:
                            s_name = str(name).strip()
                            norm_name = " ".join(s_name.lower().split())
                            matches_q = all(w in norm_name for w in q_words) if q_words else (q.lower() in norm_name)
                            if s_name and s_name.lower() != "nan" and matches_q:
                                is_in_pay = (s_name.lower() in payroll_name_set)
                                vchs = [{"voucher_no": str(r["Voucher_Number"]), "amount": float(r["Amount"])} for _, r in grp.head(10).iterrows()]
                                results_list.append({
                                    "type": "name",
                                    "key": s_name,
                                    "value": s_name,
                                    "party_name": s_name,
                                    "total_amount": float(grp["Amount"].sum()),
                                    "count": len(grp),
                                    "ddo_count": int(len([x for x in grp["DDO_Code"].unique() if str(x).strip() and str(x).lower() not in ("nan", "none")])),
                                    "ddo_list": [str(x) for x in grp["DDO_Code"].unique() if str(x).strip() and str(x).lower() not in ("nan", "none")][:10],
                                    "account_list": [str(x) for x in grp["Account_Number"].unique() if str(x).strip()][:10],
                                    "vouchers": vchs,
                                    "in_payroll": is_in_pay
                                })

                        # Add Voucher matches
                        if vch_col:
                            vch_matches = matches_df[matches_df["Voucher_Number"].astype(str).str.lower().str.contains(q.lower())]
                            for _, r in vch_matches.head(10).iterrows():
                                v_no = str(r["Voucher_Number"]).strip()
                                if v_no:
                                    results_list.append({
                                        "type": "voucher",
                                        "key": v_no,
                                        "value": v_no,
                                        "party_name": str(r["Party_Name"]),
                                        "total_amount": float(r["Amount"]),
                                        "count": 1,
                                        "ddo_count": 1,
                                        "ddo_list": [str(r["DDO_Code"])],
                                        "account_list": [str(r["Account_Number"])],
                                        "vouchers": [{"voucher_no": v_no, "amount": float(r["Amount"])}],
                                        "in_payroll": False
                                    })

                        # Add UTR matches
                        if utr_col and "UTR_Number" in matches_df.columns:
                            utr_matches = matches_df[matches_df["UTR_Number"].astype(str).str.lower().str.contains(q.lower())]
                            for _, r in utr_matches.head(10).iterrows():
                                u_no = str(r["UTR_Number"]).strip()
                                if u_no and u_no.lower() != "nan":
                                    results_list.append({
                                        "type": "utr",
                                        "key": u_no,
                                        "value": u_no,
                                        "party_name": str(r["Party_Name"]),
                                        "total_amount": float(r["Amount"]),
                                        "count": 1,
                                        "ddo_count": 1,
                                        "ddo_list": [str(r["DDO_Code"])],
                                        "account_list": [str(r["Account_Number"])],
                                        "vouchers": [{"voucher_no": str(r["Voucher_Number"]), "amount": float(r["Amount"])}],
                                        "in_payroll": False
                                    })

                con.close()
            except Exception as e:
                print(f"POL query error: {e}")

        # Sort by total amount descending
        results_list.sort(key=lambda x: x.get("total_amount", 0.0), reverse=True)

        # 3. Check which audit flags were triggered (Direct SQLite Indexed Check - Ultra Fast)
        triggered_flags = []
        matched_accs = {str(r.get("key", "")).strip() for r in results_list if r.get("type") == "account"}
        for r in results_list:
            for a in r.get("account_list", []):
                s = str(a).strip()
                if s:
                    matched_accs.add(s)
                    matched_accs.add(s.lstrip("0"))
        if q.isdigit():
            matched_accs.add(q)
            matched_accs.add(q.lstrip("0"))

        matched_vchs = {str(v.get("voucher_no", "")).strip() for r in results_list for v in r.get("vouchers", []) if str(v.get("voucher_no", "")).strip()}
        matched_names = {str(r.get("party_name", "")).strip().lower() for r in results_list if r.get("party_name")}
        if q:
            matched_names.add(q.lower())

        if os.path.exists(pol_db):
            try:
                con_f = sqlite3.connect(f"file:{os.path.abspath(pol_db)}?mode=ro", uri=True)
                cur_f = con_f.cursor()
                flag_tables = [r[0] for r in cur_f.execute("SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE 'flag_%_summary' OR name LIKE 'flag_%_detail');").fetchall()]
                
                # Check each flag table with indexed lookups
                for tbl in flag_tables:
                    parts = tbl.split('_')
                    f_id = '_'.join(parts[1:-1]) if len(parts) >= 3 else parts[1]
                    cols_info = [r[1] for r in cur_f.execute(f'PRAGMA table_info("{tbl}");').fetchall()]
                    acc_c = next((c for c in cols_info if 'account' in c.lower() or 'acc' in c.lower()), None)
                    vch_c = next((c for c in cols_info if 'voucher' in c.lower() or 'vch' in c.lower()), None)

                    hit = False
                    if acc_c and matched_accs:
                        placeholders = ",".join(["?"] * len(matched_accs))
                        cur_f.execute(f'SELECT 1 FROM "{tbl}" WHERE "{acc_c}" IN ({placeholders}) LIMIT 1;', list(matched_accs))
                        if cur_f.fetchone():
                            hit = True
                    # Only fallback to voucher check if no accounts were matched (e.g. pure voucher search)
                    elif not matched_accs and vch_c and matched_vchs:
                        sample_vchs = list(matched_vchs)[:5]
                        placeholders = ",".join(["?"] * len(sample_vchs))
                        cur_f.execute(f'SELECT 1 FROM "{tbl}" WHERE "{vch_c}" IN ({placeholders}) LIMIT 1;', sample_vchs)
                        if cur_f.fetchone():
                            hit = True

                    if hit:
                        try:
                            triggered_flags.append(int(f_id))
                        except Exception:
                            triggered_flags.append(str(f_id))

                con_f.close()
            except Exception as e:
                print(f"Flag index lookup error: {e}")

        # Fallback to in-memory _current_results if SQLite tables weren't populated yet
        if not triggered_flags and hasattr(self.api, "_current_results") and self.api._current_results:
            for f_num, f_res in self.api._current_results.items():
                if isinstance(f_res, dict):
                    f_df = f_res.get("detail_df")
                    if f_df is None or getattr(f_df, "empty", True):
                        f_df = f_res.get("flagged_df")
                    if f_df is not None and not getattr(f_df, "empty", True):
                        cols_map = {str(c).lower(): c for c in f_df.columns}
                        acc_c = next((cols_map[c] for c in cols_map if "account" in c or "acc" in c), None)
                        if acc_c and matched_accs:
                            # Quick set intersection without converting entire df to strings
                            try:
                                sample_series = f_df[acc_c].dropna()
                                if any(str(x).strip() in matched_accs for x in sample_series.iloc[:1000]):
                                    try:
                                        triggered_flags.append(int(f_num))
                                    except Exception:
                                        triggered_flags.append(str(f_num))
                            except Exception:
                                pass

        flags_sorted = sorted(list(set(triggered_flags)), key=lambda x: (isinstance(x, str), str(x)))
        for item in results_list:
            item["audit_flags_triggered"] = flags_sorted

        elapsed = round(time.perf_counter() - t0, 3)

        return {
            "query": q,
            "found": len(results_list) > 0,
            "total_matches": len(results_list),
            "elapsed_seconds": elapsed,
            "results": results_list,
            "entity_type": results_list[0]["type"] if results_list else "Unknown",
            "total_disbursed": float(sum(r.get("total_amount", 0.0) for r in results_list if r.get("type") in ("account", "name"))),
            "recent_transactions": recent_rows,
            "columns": recent_cols,
            "audit_flags_triggered": flags_sorted
        }

    def get_entity_dossier(self, entity_type, entity_key):
        """
        Retrieves a deep forensic dossier for a specific entity.
        """
        return self.search_entity(entity_key)

    def search_accounting_heads(self, query, limit=50):
        """
        Fast in-memory search across the Madhya Pradesh Accounting Heads Directory
        (Major Heads, Minor Heads, Object Heads, Demands for Grants, Budget Segments).
        """
        import json
        import sys
        import re
        q = str(query or "").strip().lower()
        if not q:
            return {"results": [], "total": 0}

        if not hasattr(self, "_accounting_dir_cache") or self._accounting_dir_cache is None:
            candidates = []
            if hasattr(self, "api") and getattr(self.api, "_base_dir", None):
                candidates.append(os.path.join(self.api._base_dir, "data", "accounting_directory.json"))
            if hasattr(sys, "_MEIPASS"):
                candidates.append(os.path.join(sys._MEIPASS, "data", "accounting_directory.json"))
            # Executable folder fallbacks (for standalone and portable installations)
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "data", "accounting_directory.json"))
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "_internal", "data", "accounting_directory.json"))
            # Module file relative fallback
            candidates.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "accounting_directory.json"))
            # Working directory fallback
            candidates.append(os.path.join(os.getcwd(), "data", "accounting_directory.json"))

            dir_path = next((p for p in candidates if p and os.path.exists(p) and os.path.getsize(p) > 0), None)
            if dir_path:
                try:
                    with open(dir_path, "r", encoding="utf-8") as f:
                        self._accounting_dir_cache = json.load(f)
                except Exception as e:
                    print(f"Error loading accounting directory from {dir_path}: {e}")
                    self._accounting_dir_cache = []
            else:
                self._accounting_dir_cache = []

        clean_q = re.sub(r'^(mh|major head|minor head)\s*[-:]*\s*', '', q).strip() or q
        matches = []
        for item in self._accounting_dir_cache:
            code = str(item.get("code", "")).lower()
            name = str(item.get("name", "")).lower()
            full_title = str(item.get("full_title", "")).lower()
            details = str(item.get("details", "")).lower()
            cat = str(item.get("category", "")).lower()
            major_code = str(item.get("major_code", "")).lower()
            minor_code = str(item.get("minor_code", "")).lower()

            score = 0
            if code == clean_q:
                score = 100
            elif major_code == clean_q:
                score = 95
            elif minor_code == clean_q:
                score = 90
            elif code.startswith(clean_q):
                score = 80
            elif major_code.startswith(clean_q):
                score = 75
            elif clean_q in name:
                score = 60
            elif clean_q in full_title or clean_q in details:
                score = 40
            elif clean_q in cat:
                score = 20

            if score > 0:
                matches.append((score, item))

        matches.sort(key=lambda x: x[0], reverse=True)
        results = []
        for m in matches[:limit]:
            head_item = dict(m[1])
            head_item["type"] = "head"
            head_item["is_accounting_head"] = True
            head_item["key"] = head_item.get("code", "")
            head_item["party_name"] = head_item.get("name", "")
            results.append(head_item)
        return {
            "query": query,
            "total": len(matches),
            "results": results
        }
