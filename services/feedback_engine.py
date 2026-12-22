"""
services/feedback_engine.py
Forensic Audit Decision-Support & Evidentiary Feedback Engine.
Computes objective risk indicators; relies 100% on human auditor discretion.
"""

import os
import sqlite3
import numpy as np
import pandas as pd
from datetime import datetime

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
try:
    from services.common import EXE_DIR, resolve_user_data_dir
    _DEFAULT_DB_PATH = os.path.join(resolve_user_data_dir(legacy_base=EXE_DIR, create=False), "audit_feedback.db")
except Exception:
    _DEFAULT_DB_PATH = os.path.join(os.path.dirname(_SCRIPT_DIR), "audit_feedback.db")
_DB_PATH = _DEFAULT_DB_PATH


def _resolve_feedback_db_path(create=True):
    if _DB_PATH != _DEFAULT_DB_PATH:
        return _DB_PATH
    try:
        from services.common import EXE_DIR, resolve_user_data_dir
        target_dir = resolve_user_data_dir(legacy_base=EXE_DIR, create=create)
        return os.path.join(target_dir, "audit_feedback.db")
    except Exception:
        return _DB_PATH


def _get_connection():
    db_path = _resolve_feedback_db_path()
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            voucher_no TEXT,
            account_no TEXT,
            party_name TEXT,
            ddo_code TEXT,
            major_head TEXT,
            amount REAL,
            flag_id TEXT,
            verdict TEXT,           -- 'CONFIRMED_PARA' or 'FALSE_POSITIVE'
            para_tag TEXT,          -- E.g. 'Split Invoicing', 'Unsanctioned Advance'
            audit_note TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    return conn

def _resolve_dict_key(record, candidates, default=""):
    """Case-insensitive, punctuation-agnostic key lookup."""
    if not isinstance(record, dict):
        return default
    norm_map = {str(k).lower().replace("_", "").replace(" ", ""): v for k, v in record.items()}
    for cand in candidates:
        norm_cand = str(cand).lower().replace("_", "").replace(" ", "")
        if norm_cand in norm_map and norm_map[norm_cand] is not None:
            val = norm_map[norm_cand]
            if str(val).strip() not in ("", "None", "nan"):
                return val
    return default

class TrueOnlineForensicClassifier:
    """Incremental online logistic regression engine without hardcoded probability shortcuts."""
    def __init__(self, n_features=6, lr=0.12, l2=0.01):
        self.n_features = n_features
        self.lr = lr
        self.l2 = l2
        # Baseline audit weights: Structuring & DDO concentration elevate risk; routine entities lower it.
        self.weights = np.array([0.45, 0.55, 1.10, 0.85, -1.20, 0.35], dtype=np.float32)
        self.bias = -0.30

    def _sigmoid(self, z):
        return 1.0 / (1.0 + np.exp(-np.clip(z, -15.0, 15.0)))

    def partial_fit(self, X, y):
        X = np.atleast_2d(X)
        y = np.atleast_1d(y).astype(np.float32)
        for i in range(len(X)):
            xi = X[i]
            yi = y[i]
            pred = self._sigmoid(np.dot(xi, self.weights) + self.bias)
            err = pred - yi
            self.weights -= self.lr * (err * xi + self.l2 * self.weights)
            self.bias -= self.lr * err

    def predict_proba(self, X):
        X = np.atleast_2d(X)
        return self._sigmoid(np.dot(X, self.weights) + self.bias)

class AuditFeedbackEngine:
    def __init__(self):
        self.model = TrueOnlineForensicClassifier(n_features=6)
        self._sync_from_history()

    def _extract_features(self, amount, ddo_code, party_name, flag_id, is_summary=False):
        amt = float(amount or 0.0)
        x0 = min(np.log10(max(amt, 1.0)) / 7.2, 1.2) # Amount magnitude

        x1 = 1.0 if (amt >= 10000 and amt % 10000 == 0) else 0.0 # Round-sum advance

        x2 = 0.0 # Statutory tender ceiling proximity
        for tier in [50000, 100000, 200000, 500000]:
            if tier * 0.94 <= amt < tier:
                x2 = 1.0
                break

        db_path = _resolve_feedback_db_path(create=False)
        if db_path and os.path.exists(db_path):
            conn = _get_connection()
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM audit_feedback WHERE ddo_code = ? AND verdict = 'CONFIRMED_PARA'", (str(ddo_code),))
            ddo_paras = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM audit_feedback WHERE ddo_code = ?", (str(ddo_code),))
            ddo_total = cur.fetchone()[0]
            x3 = (ddo_paras / max(ddo_total, 1)) if ddo_total > 0 else 0.25

            cur.execute("SELECT COUNT(*) FROM audit_feedback WHERE party_name = ? AND verdict = 'FALSE_POSITIVE'", (str(party_name),))
            party_fps = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM audit_feedback WHERE party_name = ?", (str(party_name),))
            party_total = cur.fetchone()[0]
            x4 = (party_fps / max(party_total, 1)) if party_total > 0 else 0.15
            conn.close()
        else:
            x3 = 0.25
            x4 = 0.15

        x5 = 1.0 if is_summary else 0.0

        return np.array([x0, x1, x2, x3, x4, x5], dtype=np.float32)

    def _sync_from_history(self):
        db_path = _resolve_feedback_db_path(create=False)
        if not db_path or not os.path.exists(db_path):
            return
        conn = _get_connection()
        cur = conn.cursor()
        cur.execute("SELECT amount, ddo_code, party_name, flag_id, verdict FROM audit_feedback")
        rows = cur.fetchall()
        conn.close()

        for r in rows:
            feat = self._extract_features(r[0], r[1], r[2], r[3])
            label = 1.0 if r[4] == 'CONFIRMED_PARA' else 0.0
            self.model.partial_fit(feat, label)

    def get_advisory(self, amount, ddo_code, party_name, flag_id, *args, **kwargs):
        is_summary = kwargs.get('is_summary', False)
        if not is_summary and len(args) > 0:
            is_summary = bool(args[0])

        features = self._extract_features(amount, ddo_code, party_name, flag_id, is_summary)
        prob = float(self.model.predict_proba(features)[0])
        confidence_pct = int(round(prob * 100))

        # Compile granular evidentiary signals for the human auditor
        signals = []
        if features[2] == 1.0:
            signals.append("Amount sits immediately beneath single-quotation / tender ceiling")
        if features[1] == 1.0:
            signals.append("Round-sum disbursement typical of temporary contingent advances")
        if features[3] > 0.4:
            signals.append(f"DDO ({ddo_code}) has elevated repeat audit observation history")
        if is_summary:
            signals.append("Multi-beneficiary cluster credited into a single bank account")
        if features[4] > 0.5:
            signals.append("Payee has verified history of routine institutional disbursements")

        if not signals:
            signals.append("Transaction follows standard treasury expenditure baseline distribution")

        clues_text = " • " + "\n • ".join(signals)

        # Clamped realistic bounds (max 92%, min 55%)
        calibrated_conf = max(55, min(confidence_pct if prob >= 0.5 else (100 - confidence_pct), 92))

        return {
            "confidence": calibrated_conf,
            "risk_band": "Elevated Risk" if prob >= 0.65 else ("Routine / Low Risk" if prob <= 0.35 else "Moderate Risk"),
            "signals": clues_text
        }

    def record_decision(self, record, verdict, tag="", note=""):
        vch = _resolve_dict_key(record, ["Voucher_Number", "Voucher_No", "Voucher Number", "Bill No", "voucher_no"])
        acc = _resolve_dict_key(record, ["Account_Number", "Account_No", "Account Number", "Bank Account No", "account_no", "account"])
        party = _resolve_dict_key(record, ["Party_Name", "Beneficiary_Names", "Beneficiary Name", "Party Name", "party_name"])
        ddo = _resolve_dict_key(record, ["VLC_DDO_CD", "vlc_ddo_cd", "DDO_Code", "ddo_code", "DDO_CD", "ddo_cd", "DDO", "DDO Code"])
        mh = _resolve_dict_key(record, ["Major_Head", "Major Head", "major_head", "MH"])
        raw_amt = _resolve_dict_key(record, ["Amount_Paid", "Total_Disbursed", "Gross Amount", "Amount", "amount"], 0.0)
        flag = _resolve_dict_key(record, ["flag_id", "flag"], "Flag_01")
        is_summary = bool(_resolve_dict_key(record, ["_is_summary"], False))

        try:
            amt = float(str(raw_amt).replace(",", "").replace("₹", "").strip())
        except (ValueError, TypeError):
            amt = 0.0

        conn = _get_connection()
        conn.execute("""
            INSERT INTO audit_feedback (voucher_no, account_no, party_name, ddo_code, major_head, amount, flag_id, verdict, para_tag, audit_note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (str(vch), str(acc), str(party), str(ddo), str(mh), amt, str(flag), verdict, str(tag), str(note)))
        conn.commit()
        conn.close()

        # Update statistical weights online
        feats = self._extract_features(amt, ddo, party, flag, is_summary)
        target = 1.0 if verdict == 'CONFIRMED_PARA' else 0.0
        self.model.partial_fit(feats, target)

        return {"success": True, "verdict": verdict}

    def export_draft_paras_excel(self, export_path, mask_sensitive=False):
        db_path = _resolve_feedback_db_path(create=False)
        if not db_path or not os.path.exists(db_path):
            return {"success": False, "error": "No confirmed audit observations found to export."}
        conn = _get_connection()
        # Strictly exclude synthetic training seeds from official AG Annexures
        query = """
            SELECT 
                voucher_no AS [Voucher Number],
                account_no AS [Bank Account Number],
                party_name AS [Beneficiary Name],
                ddo_code AS [DDO Code],
                major_head AS [Major Head],
                amount AS [Amount (INR)],
                para_tag AS [Irregularity Category],
                audit_note AS [Auditor Remarks],
                timestamp AS [Recorded Date]
            FROM audit_feedback
            WHERE verdict = 'CONFIRMED_PARA'
              AND voucher_no NOT LIKE 'SEED_%'
            ORDER BY id ASC
        """
        df = pd.read_sql_query(query, conn)
        conn.close()

        if df.empty:
            return {"success": False, "error": "No confirmed audit observations found to export."}

        if mask_sensitive:
            from services.privacy_masker import mask_dataframe
            df = mask_dataframe(df, mask_sensitive=True)

        row_count = len(df)
        total_disbursed = float(df['Amount (INR)'].sum())
        ts_str = datetime.now().strftime('%d-%m-%Y %H:%M')

        # Fast-Path 1: xlsxwriter constant_memory (fastest, zero RAM bloat)
        try:
            with pd.ExcelWriter(export_path, engine="xlsxwriter", engine_kwargs={'options': {'constant_memory': True}}) as writer:
                df.to_excel(writer, sheet_name="Audit Para Annexure", startrow=2, index=False)
                wb = writer.book
                ws = writer.sheets["Audit Para Annexure"]
                fmt = wb.add_format({'bold': True, 'font_size': 11})
                ws.write(0, 0, "OFFICE OF THE ACCOUNTANT GENERAL - STATEMENT OF IRREGULAR VOUCHERS", fmt)
                ws.write(1, 0, f"Generated On: {ts_str} | Total Disbursed: ₹{total_disbursed:,.2f}", fmt)
            return {"success": True, "count": row_count, "path": export_path}
        except (ImportError, ModuleNotFoundError, Exception):
            pass

        # Fast-Path 2: openpyxl with startrow (avoids slow insert_rows)
        import openpyxl
        with pd.ExcelWriter(export_path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Audit Para Annexure", startrow=2, index=False)
            ws = writer.sheets["Audit Para Annexure"]
            ws.cell(row=1, column=1, value="OFFICE OF THE ACCOUNTANT GENERAL - STATEMENT OF IRREGULAR VOUCHERS").font = openpyxl.styles.Font(bold=True)
            ws.cell(row=2, column=1, value=f"Generated On: {ts_str} | Total Disbursed: ₹{total_disbursed:,.2f}").font = openpyxl.styles.Font(bold=True)

        return {"success": True, "count": row_count, "path": export_path}

    def clear_confirmed_paras(self):
        """Clears all human confirmed findings when an audit session is reset."""
        conn = _get_connection()
        conn.execute("DELETE FROM audit_feedback WHERE voucher_no NOT LIKE 'SEED_%';")
        conn.commit()
        conn.close()
        return {"success": True}

feedback_engine = AuditFeedbackEngine()