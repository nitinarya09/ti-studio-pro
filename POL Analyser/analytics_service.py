"""
POL Analyser - Executive Audit Analytics Service
Dynamic forensic aggregator. Auto-detects table and columns.
Caches result payloads in Python memory for 0ms subsequent modal loads.
"""

import os
import sqlite3
import math

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

_PAYLOAD_CACHE = {
    "db_mtime": None,
    "db_size": None,
    "payload": None
}

MAJOR_HEAD_TITLES = {
    "2014": "Administration of Justice", "2029": "Land Revenue",
    "2030": "Stamps & Registration", "2040": "Taxes on Sales/Trade",
    "2055": "Police", "2070": "Other Admin Services",
    "2071": "Pensions & Misc. General", "2202": "General Education",
    "2203": "Technical Education", "2210": "Medical & Public Health",
    "2211": "Family Welfare", "2215": "Water Supply & Sanitation",
    "2217": "Urban Development", "2225": "Welfare of SC/ST/OBC",
    "2230": "Labour & Employment", "2235": "Social Security & Welfare",
    "2401": "Crop Husbandry", "2501": "Rural Development",
    "3054": "Roads & Bridges", "4059": "Capital Outlay: Public Works",
    "5054": "Capital Outlay: Roads & Bridges", "8009": "State Provident Funds",
    "8342": "Other Deposits", "8443": "Civil Deposits"
}

BENFORD_EXPECTED = {1: 30.1, 2: 17.6, 3: 12.5, 4: 9.7, 5: 7.9, 6: 6.7, 7: 5.8, 8: 5.1, 9: 4.6}

FINANCIAL_YEAR_MONTHS = [
    ("04", "Apr"), ("05", "May"), ("06", "Jun"),
    ("07", "Jul"), ("08", "Aug"), ("09", "Sep"),
    ("10", "Oct"), ("11", "Nov"), ("12", "Dec"),
    ("01", "Jan"), ("02", "Feb"), ("03", "Mar")
]

def _format_inr(val):
    if val is None or math.isnan(val):
        return "0.00"
    val = float(val)
    if abs(val) >= 10000000:
        return f"{val / 10000000:,.2f} Cr"
    elif abs(val) >= 100000:
        return f"{val / 100000:,.2f} L"
    return f"{val:,.2f}"

def _resolve_db_and_schema(preferred_db=None):
    candidates = []
    if preferred_db:
        candidates.append(preferred_db)
    candidates.extend([
        os.path.join(_SCRIPT_DIR, "payments.db"),
        os.path.join(os.path.dirname(_SCRIPT_DIR), "payments.db"),
        os.path.abspath("payments.db"),
        os.path.abspath("POL Analyser/payments.db")
    ])
    db_path = next((p for p in candidates if p and os.path.exists(p)), None)
    if not db_path:
        return None, None, None

    conn = sqlite3.connect(db_path, timeout=30.0)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    tables = [r[0] for r in cur.fetchall()]
    table_name = tables[0] if tables else "ddo_payments"

    cur.execute(f"PRAGMA table_info('{table_name}')")
    cols = [r[1] for r in cur.fetchall()]
    conn.close()

    cols_lower = {c.lower(): c for c in cols}
    def find_col(cands, default):
        for c in cands:
            if c.lower() in cols_lower:
                return cols_lower[c.lower()]
        return default

    col_map = {
        "amount": find_col(["Amount_Paid", "Amount", "Gross_Amount", "Net_Amount"], "Amount_Paid"),
        "account": find_col(["Account_Number", "Account_No", "AccountNo", "Acc_No"], "Account_Number"),
        "party": find_col(["Party_Name", "Beneficiary_Name", "Beneficiary", "Party"], "Party_Name"),
        "voucher": find_col(["Voucher_Number", "Voucher_No", "VoucherNumber"], "Voucher_Number"),
        "month": find_col(["Month", "Month_Code", "Voucher_Month"], "Month"),
        "major_head": find_col(["Major_Head", "MajorHead", "MH"], "Major_Head"),
        "ddo": find_col(["DDO_Code", "DDO", "Ddo_Code", "Office_Code"], None),
        "ddo_name": find_col(["DDO_Name", "Ddo_Name", "Office_Name"], None),
        "bill_type": find_col(["Bill_Type", "BillType", "Bill_Type_Code", "Type_of_Bill"], "Bill_Type"),
        "date": find_col(["Date_of_Payment", "Date_Of_Payment", "Payment_Date", "Voucher_Date", "Date"], "Date_of_Payment")
    }
    return db_path, table_name, col_map

def get_analytics_payload(db_path=None):
    global _PAYLOAD_CACHE

    try:
        resolved_path, table_name, col_map = _resolve_db_and_schema(db_path)
    except TypeError:
        resolved_path, table_name, col_map = _resolve_db_and_schema()
    active_db = db_path if (db_path and os.path.exists(db_path)) else resolved_path

    if not active_db or not os.path.exists(active_db):
        return {"error": "Database file (payments.db) not found. Please merge files first."}

    cur_mtime = os.path.getmtime(active_db)
    cur_size = os.path.getsize(active_db)
    if _PAYLOAD_CACHE["payload"] and _PAYLOAD_CACHE["db_mtime"] == cur_mtime and _PAYLOAD_CACHE["db_size"] == cur_size:
        return _PAYLOAD_CACHE["payload"]

    conn = sqlite3.connect(active_db, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA cache_size = -64000;")
    cur.execute("PRAGMA mmap_size = 268435456;")
    cur.execute("PRAGMA synchronous = OFF;")
    cur.execute("PRAGMA temp_store = MEMORY;")

    c_amt = col_map["amount"]
    c_acc = col_map["account"]
    c_party = col_map["party"]
    c_vch = col_map["voucher"]
    c_month = col_map["month"]
    c_mh = col_map["major_head"]
    c_ddo = col_map["ddo"] or c_party
    c_bt = col_map.get("bill_type")
    c_date = col_map.get("date") or "Date_of_Payment"

    payload = {}

    try:
        cur.execute(f"""
            SELECT 
                COUNT(*),
                COALESCE(SUM({c_amt}), 0),
                COUNT(DISTINCT {c_acc}),
                COUNT(DISTINCT {c_vch})
            FROM "{table_name}"
        """)
        row = cur.fetchone()
        payload["kpis"] = {
            "total_transactions": f"{row[0]:,}",
            "total_disbursed_raw": row[1],
            "total_disbursed_formatted": _format_inr(row[1]),
            "unique_accounts": f"{row[2]:,}",
            "unique_vouchers": f"{row[3]:,}"
        }

        cur.execute(f"""
            SELECT {c_month}, COUNT(*), COALESCE(SUM({c_amt}), 0)
            FROM "{table_name}"
            WHERE {c_month} IS NOT NULL AND {c_month} != ''
            GROUP BY {c_month}
        """)
        monthly_raw = {str(r[0]).zfill(2): (r[1], float(r[2])) for r in cur.fetchall()}

        monthly_trend = []
        for code, label in FINANCIAL_YEAR_MONTHS:
            cnt, amt = monthly_raw.get(code, (0, 0.0))
            monthly_trend.append({
                "month_code": code,
                "month_label": label,
                "transaction_count": cnt,
                "amount": round(amt, 2),
                "amount_inr": _format_inr(amt),
                "amount_cr": round(amt / 10000000.0, 2)
            })
        payload["monthly_trend"] = monthly_trend

        cur.execute(f"""
            SELECT COALESCE({c_mh}, 'Unclassified') AS mh, COALESCE(SUM({c_amt}), 0) AS total_amt, COUNT(*)
            FROM "{table_name}"
            GROUP BY mh
            ORDER BY total_amt DESC
        """)
        all_mh = cur.fetchall()
        top_mh, others_amt, others_cnt = [], 0.0, 0
        for idx, (mh_code, amt, cnt) in enumerate(all_mh):
            mh_str = str(mh_code).strip()
            if idx < 8:
                top_mh.append({
                    "major_head": mh_str,
                    "description": MAJOR_HEAD_TITLES.get(mh_str, "Treasury Head"),
                    "amount_cr": round(float(amt) / 10000000.0, 2),
                    "amount_formatted": _format_inr(amt),
                    "transaction_count": cnt
                })
            else:
                others_amt += float(amt)
                others_cnt += cnt

        if others_amt > 0:
            top_mh.append({
                "major_head": "Other Heads",
                "description": "Remaining Heads",
                "amount_cr": round(others_amt / 10000000.0, 2),
                "amount_formatted": _format_inr(others_amt),
                "transaction_count": others_cnt
            })
        payload["major_heads"] = top_mh

        # Map Name + Account Tail (e.g. "MP SADAK VIKAS NIGA (..1844)")
        cur.execute(f"""
            SELECT 
                {c_acc},
                COALESCE(MAX({c_party}), 'Unknown') AS primary_name,
                COUNT(DISTINCT {c_party}) AS distinct_names,
                COUNT(*) AS total_txns,
                COALESCE(SUM({c_amt}), 0) AS total_disbursed
            FROM "{table_name}"
            WHERE {c_acc} IS NOT NULL AND {c_acc} != ''
            GROUP BY {c_acc}
            ORDER BY total_disbursed DESC
            LIMIT 10
        """)
        top_accounts = []
        for r in cur.fetchall():
            acc_str = str(r[0]).strip()
            tail = f"..{acc_str[-4:]}" if len(acc_str) >= 4 else acc_str
            clean_name = str(r[1]).strip()
            short_name = (clean_name[:18] + "..") if len(clean_name) > 20 else clean_name
            display_label = f"{short_name} ({tail})" if short_name else tail

            top_accounts.append({
                "account_number": acc_str,
                "display_label": display_label,
                "full_name": clean_name,
                "distinct_beneficiaries": r[2],
                "transaction_count": r[3],
                "total_disbursed_cr": round(float(r[4]) / 10000000.0, 2),
                "total_disbursed_formatted": _format_inr(r[4])
            })
        payload["top_accounts"] = top_accounts

        cur.execute(f"""
            WITH valid_txns AS (
                SELECT CAST(SUBSTR(CAST(CAST({c_amt} AS BIGINT) AS TEXT), 1, 1) AS INTEGER) AS first_digit
                FROM "{table_name}"
                WHERE {c_amt} >= 10.0
            )
            SELECT first_digit, COUNT(*) 
            FROM valid_txns
            WHERE first_digit BETWEEN 1 AND 9
            GROUP BY first_digit
            ORDER BY first_digit
        """)
        benford_raw = dict(cur.fetchall())
        total_benford = sum(benford_raw.values()) or 1
        benford_dist, mad_score = [], 0.0

        for digit in range(1, 10):
            obs_cnt = benford_raw.get(digit, 0)
            obs_pct = round((obs_cnt * 100.0) / total_benford, 2)
            exp_pct = BENFORD_EXPECTED[digit]
            dev = round(obs_pct - exp_pct, 2)
            mad_score += abs(dev)
            benford_dist.append({
                "digit": digit,
                "observed_percent": obs_pct,
                "expected_percent": exp_pct,
                "deviation": dev
            })

        payload["benford_analysis"] = {
            "distribution": benford_dist,
            "mad_score": round(mad_score / 9.0, 2),
            "compliance_rating": "Conforming" if (mad_score / 9.0) < 1.5 else "Non-Conforming (High Deviation)"
        }

        # Threshold Clumping
        cur.execute(f"""
            SELECT 
                CASE 
                    WHEN {c_amt} >= 45000 AND {c_amt} < 50000 THEN '45K - <50K (Sub-50K Limit)'
                    WHEN {c_amt} >= 90000 AND {c_amt} < 100000 THEN '90K - <1L (Sub-1L Limit)'
                    WHEN {c_amt} >= 180000 AND {c_amt} < 200000 THEN '1.8L - <2L (Sub-2L Limit)'
                    WHEN {c_amt} >= 450000 AND {c_amt} < 500000 THEN '4.5L - <5L (Sub-5L Limit)'
                    WHEN {c_amt} >= 900000 AND {c_amt} < 1000000 THEN '9L - <10L (Sub-10L Limit)'
                    ELSE NULL 
                END AS band,
                COUNT(*) AS cnt,
                COALESCE(SUM({c_amt}), 0) AS total_val
            FROM "{table_name}"
            WHERE ({c_amt} >= 45000 AND {c_amt} < 50000)
               OR ({c_amt} >= 90000 AND {c_amt} < 100000)
               OR ({c_amt} >= 180000 AND {c_amt} < 200000)
               OR ({c_amt} >= 450000 AND {c_amt} < 500000)
               OR ({c_amt} >= 900000 AND {c_amt} < 1000000)
            GROUP BY band
            ORDER BY total_val DESC
        """)
        threshold_bands = []
        for r in cur.fetchall():
            threshold_bands.append({
                "band": str(r[0]),
                "count": r[1],
                "total_cr": round(float(r[2]) / 10000000.0, 2),
                "total_formatted": _format_inr(r[2])
            })
        payload["threshold_clumping"] = threshold_bands

        # High-Risk DDO League (ranked by sub-ceiling tender splitting and volume)
        cur.execute(f"""
            SELECT 
                COALESCE({c_ddo}, 'Unspecified Office') AS ddo_code,
                COUNT(*) AS txn_count,
                COALESCE(SUM({c_amt}), 0) AS total_disbursed,
                COUNT(DISTINCT {c_acc}) AS distinct_accounts,
                SUM(CASE WHEN {c_amt} >= 45000 AND {c_amt} < 50000 THEN 1 ELSE 0 END) AS splitting_cnt
            FROM "{table_name}"
            WHERE {c_ddo} IS NOT NULL AND {c_ddo} != ''
            GROUP BY ddo_code
            ORDER BY splitting_cnt DESC, total_disbursed DESC
            LIMIT 15
        """)
        high_risk_ddos = []
        for r in cur.fetchall():
            clean_ddo = str(r[0]).strip()
            txns = r[1]
            tot_amt = float(r[2])
            dist_acc = r[3]
            split_cnt = r[4] or 0
            if split_cnt >= 500 or tot_amt >= 500000000:
                risk_lvl = "CRITICAL"
            elif split_cnt >= 100 or tot_amt >= 100000000:
                risk_lvl = "HIGH"
            else:
                risk_lvl = "MEDIUM"

            high_risk_ddos.append({
                "ddo": clean_ddo,
                "ddo_code": clean_ddo,
                "txn_count": txns,
                "total_cr": round(tot_amt / 10000000.0, 2),
                "total_formatted": _format_inr(tot_amt),
                "distinct_accounts": dist_acc,
                "sub_ceiling_count": split_cnt,
                "risk_level": risk_lvl
            })
        payload["high_risk_ddos"] = high_risk_ddos
        payload["top_ddos"] = high_risk_ddos[:8]

        # High-Risk Bill Types Analysis
        high_risk_bill_types = []
        if c_bt:
            cur.execute(f"""
                SELECT 
                    COALESCE({c_bt}, 'Unclassified') AS bt_name,
                    COUNT(*) AS txn_count,
                    COALESCE(SUM({c_amt}), 0) AS total_disbursed,
                    SUM(CASE WHEN {c_amt} >= 45000 AND {c_amt} < 50000 THEN 1 ELSE 0 END) AS splitting_cnt
                FROM "{table_name}"
                GROUP BY bt_name
                ORDER BY total_disbursed DESC
                LIMIT 15
            """)
            for r in cur.fetchall():
                bt_name = str(r[0]).strip()
                txns = r[1]
                tot_amt = float(r[2])
                split_cnt = r[3] or 0
                pct = round((split_cnt * 100.0) / max(txns, 1), 2)
                bt_upper = bt_name.upper()
                if any(k in bt_upper for k in ["FVC", "CONTINGENT", "WORKS", "WORKID", "AC/DC"]):
                    risk_lvl = "CRITICAL" if split_cnt > 100 else "HIGH"
                elif any(k in bt_upper for k in ["REFUND", "GRANT", "MED", "TA"]):
                    risk_lvl = "HIGH" if split_cnt > 50 else "MEDIUM"
                else:
                    risk_lvl = "LOW"
                high_risk_bill_types.append({
                    "bill_type": bt_name,
                    "txn_count": txns,
                    "total_cr": round(tot_amt / 10000000.0, 2),
                    "total_formatted": _format_inr(tot_amt),
                    "sub_ceiling_count": split_cnt,
                    "sub_ceiling_pct": pct,
                    "risk_level": risk_lvl
                })
        payload["high_risk_bill_types"] = high_risk_bill_types

    finally:
        conn.close()

    _PAYLOAD_CACHE["db_mtime"] = cur_mtime
    _PAYLOAD_CACHE["db_size"] = cur_size
    _PAYLOAD_CACHE["payload"] = payload

    return payload


def get_drilldown_data(dimension_type, dimension_value, db_path=None, limit=250):
    """
    Fetches drill-down transactions for interactive chart inspection.
    """
    try:
        resolved_path, table_name, col_map = _resolve_db_and_schema(db_path)
    except TypeError:
        resolved_path, table_name, col_map = _resolve_db_and_schema()
    active_db = db_path if (db_path and os.path.exists(db_path)) else resolved_path
    if not active_db or not os.path.exists(active_db):
        return {"error": "Database not found"}

    conn = sqlite3.connect(active_db, timeout=30.0)
    cur = conn.cursor()

    c_amt = col_map["amount"]
    c_acc = col_map["account"]
    c_party = col_map["party"]
    c_vch = col_map["voucher"]
    c_month = col_map["month"]
    c_mh = col_map["major_head"]
    c_ddo = col_map["ddo"] or c_party
    c_bt = col_map.get("bill_type") or "Bill_Type"
    c_date = col_map.get("date") or "Date_of_Payment"

    where_clause = "1=1"
    params = []

    if dimension_type == "ddo":
        where_clause = f"{c_ddo} = ?"
        params.append(str(dimension_value).strip())
    elif dimension_type == "bill_type":
        where_clause = f"{c_bt} = ?"
        params.append(str(dimension_value).strip())
    elif dimension_type == "month":
        where_clause = f"{c_month} = ?"
        params.append(str(dimension_value).strip().zfill(2))
    elif dimension_type == "major_head":
        where_clause = f"{c_mh} = ?"
        params.append(str(dimension_value).strip())
    elif dimension_type == "threshold":
        # e.g. "45K - <50K" or "90K - <1L"
        val = str(dimension_value)
        if "45K" in val:
            where_clause = f"{c_amt} >= 45000 AND {c_amt} < 50000"
        elif "90K" in val:
            where_clause = f"{c_amt} >= 90000 AND {c_amt} < 100000"
        elif "1.8L" in val:
            where_clause = f"{c_amt} >= 180000 AND {c_amt} < 200000"
        elif "4.5L" in val:
            where_clause = f"{c_amt} >= 450000 AND {c_amt} < 500000"
        elif "9L" in val:
            where_clause = f"{c_amt} >= 900000 AND {c_amt} < 1000000"
        else:
            where_clause = f"{c_amt} >= 45000 AND {c_amt} < 50000"
    elif dimension_type == "account":
        where_clause = f"{c_acc} = ?"
        params.append(str(dimension_value).strip())

    try:
        # Get count and sum
        cur.execute(f"SELECT COUNT(*), COALESCE(SUM({c_amt}), 0) FROM \"{table_name}\" WHERE {where_clause}", params)
        total_count, total_sum = cur.fetchone()

        # Fetch top records
        cur.execute(f"""
            SELECT 
                COALESCE(SrNo, ROW_NUMBER() OVER()) AS sr,
                COALESCE({c_vch}, '') AS vch,
                COALESCE({c_date}, '') AS dt,
                COALESCE({c_ddo}, '') AS ddo,
                COALESCE({c_bt}, '') AS bt,
                COALESCE({c_acc}, '') AS acc,
                COALESCE({c_party}, '') AS party,
                COALESCE({c_amt}, 0) AS amt
            FROM "{table_name}"
            WHERE {where_clause}
            ORDER BY {c_amt} DESC
            LIMIT {limit}
        """, params)

        records = []
        for r in cur.fetchall():
            records.append({
                "SrNo": r[0],
                "Voucher_Number": r[1],
                "Date_of_Payment": r[2],
                "DDO_Code": r[3],
                "Bill_Type": r[4],
                "Account_Number": r[5],
                "Party_Name": r[6],
                "Amount_Paid": float(r[7]),
                "Amount_Formatted": _format_inr(r[7])
            })

        return {
            "dimension": dimension_type,
            "value": str(dimension_value),
            "total_count": total_count,
            "total_sum": float(total_sum),
            "total_formatted": _format_inr(total_sum),
            "records": records
        }
    finally:
        conn.close()


def export_analytics_excel(db_path=None, output_path=None, mask_sensitive=False):
    """
    Generates a comprehensive multi-tab Excel analytics workbook.
    """
    import datetime
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        return {"error": "openpyxl library not installed"}

    payload = get_analytics_payload(db_path)
    if not payload or payload.get("error"):
        return {"error": payload.get("error", "Failed to retrieve analytics payload")}

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    accent_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    accent_font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
    kpi_title_font = Font(name="Calibri", size=10, bold=True, color="64748B")
    kpi_val_font = Font(name="Calibri", size=16, bold=True, color="0F172A")
    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )

    # 1. Executive Summary Sheet
    ws_kpi = wb.active
    ws_kpi.title = "Executive Summary"
    ws_kpi.append(["TI STUDIO PRO — TREASURY EXPENDITURE ANALYTICS & FORENSIC DOSSIER"])
    ws_kpi.cell(row=1, column=1).font = accent_font
    ws_kpi.cell(row=1, column=1).fill = accent_fill
    ws_kpi.merge_cells("A1:E1")
    ws_kpi.append([f"Report Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"])
    ws_kpi.append([])

    kpis = payload.get("kpis", {})
    ben = payload.get("benford_analysis", {})
    ws_kpi.append(["KEY PERFORMANCE INDICATORS", "", "", "BENFORD CONFORMITY", ""])
    ws_kpi.cell(row=4, column=1).font = Font(bold=True)
    ws_kpi.cell(row=4, column=4).font = Font(bold=True)

    ws_kpi.append(["Total Expenditure Disbursed", "₹" + str(kpis.get("total_disbursed_formatted")), "", "Conformity Status", ben.get("compliance_rating", "")])
    ws_kpi.append(["Total Transactions", kpis.get("total_transactions"), "", "Mean Absolute Deviation (MAD)", ben.get("mad_score", 0)])
    ws_kpi.append(["Unique Beneficiary Accounts", kpis.get("unique_accounts"), "", "Evaluation Standard", "Drake & Nigrini (2000)"])
    ws_kpi.append(["Unique Vouchers / Tokens", kpis.get("unique_vouchers"), "", "", ""])

    ws_kpi.append([])
    ws_kpi.append(["Benford First-Digit Distribution Breakdown"])
    ws_kpi.cell(row=10, column=1).font = Font(bold=True)
    ws_kpi.append(["Digit", "Observed %", "Expected %", "Deviation %"])
    for cell in ws_kpi[11]:
        cell.fill = header_fill
        cell.font = header_font
    for b in ben.get("distribution", []):
        ws_kpi.append([b["digit"], b["observed_percent"], b["expected_percent"], b["deviation"]])

    # 2. High-Risk DDO League Sheet
    ws_ddo = wb.create_sheet(title="High-Risk DDOs")
    ws_ddo.append(["HIGH-RISK DDO & DRAWING OFFICER FORENSIC LEAGUE"])
    ws_ddo.cell(row=1, column=1).font = accent_font
    ws_ddo.cell(row=1, column=1).fill = accent_fill
    ws_ddo.merge_cells("A1:G1")
    ws_ddo.append([])
    ws_ddo.append(["DDO Code / Office", "Risk Level", "Transactions", "Sub-Ceiling (45K-50K)", "Distinct Accounts", "Total Disbursed (₹)", "Total (Cr)"])
    for cell in ws_ddo[3]:
        cell.fill = header_fill
        cell.font = header_font
    for d in payload.get("high_risk_ddos", []):
        ws_ddo.append([d["ddo"], d["risk_level"], d["txn_count"], d["sub_ceiling_count"], d["distinct_accounts"], d["total_formatted"], d["total_cr"]])

    # 3. High-Risk Bill Types Sheet
    ws_bt = wb.create_sheet(title="Bill Types Risk")
    ws_bt.append(["BILL TYPES EXPENDITURE & SUB-CEILING STRUCTURING ANALYSIS"])
    ws_bt.cell(row=1, column=1).font = accent_font
    ws_bt.cell(row=1, column=1).fill = accent_fill
    ws_bt.merge_cells("A1:F1")
    ws_bt.append([])
    ws_bt.append(["Bill Type", "Risk Rating", "Transactions", "Sub-Ceiling (45K-50K)", "Sub-Ceiling %", "Total Disbursed (₹)", "Total (Cr)"])
    for cell in ws_bt[3]:
        cell.fill = header_fill
        cell.font = header_font
    for b in payload.get("high_risk_bill_types", []):
        ws_bt.append([b["bill_type"], b["risk_level"], b["txn_count"], b["sub_ceiling_count"], f"{b['sub_ceiling_pct']}%", b["total_formatted"], b["total_cr"]])

    # 4. Threshold Clumping Sheet
    ws_tc = wb.create_sheet(title="Threshold Clumping")
    ws_tc.append(["SUB-CEILING TRANSACTION STRUCTURING (TENDER SPLITTING BANDS)"])
    ws_tc.cell(row=1, column=1).font = accent_font
    ws_tc.cell(row=1, column=1).fill = accent_fill
    ws_tc.merge_cells("A1:D1")
    ws_tc.append([])
    ws_tc.append(["Ceiling Band Description", "Voucher Count", "Total Value (₹)", "Total (Cr)"])
    for cell in ws_tc[3]:
        cell.fill = header_fill
        cell.font = header_font
    for t in payload.get("threshold_clumping", []):
        ws_tc.append([t["band"], t["count"], t["total_formatted"], t["total_cr"]])

    # 5. Monthly Trend Sheet
    ws_mo = wb.create_sheet(title="Monthly Trend")
    ws_mo.append(["MONTHLY EXPENDITURE TIMELINE (FINANCIAL YEAR PATTERNS)"])
    ws_mo.cell(row=1, column=1).font = accent_font
    ws_mo.cell(row=1, column=1).fill = accent_fill
    ws_mo.merge_cells("A1:E1")
    ws_mo.append([])
    ws_mo.append(["Month Code", "Month Label", "Transactions", "Amount (₹)", "Amount (Cr)"])
    for cell in ws_mo[3]:
        cell.fill = header_fill
        cell.font = header_font
    for m in payload.get("monthly_trend", []):
        ws_mo.append([m["month_code"], m["month_label"], m["transaction_count"], m["amount_inr"], m["amount_cr"]])

    # 6. Major Heads Sheet
    ws_mh = wb.create_sheet(title="Major Heads")
    ws_mh.append(["FUNCTIONAL CLASSIFICATION (MAJOR HEADS OF ACCOUNT)"])
    ws_mh.cell(row=1, column=1).font = accent_font
    ws_mh.cell(row=1, column=1).fill = accent_fill
    ws_mh.merge_cells("A1:E1")
    ws_mh.append([])
    ws_mh.append(["Major Head", "Head Description", "Transactions", "Amount (₹)", "Amount (Cr)"])
    for cell in ws_mh[3]:
        cell.fill = header_fill
        cell.font = header_font
    for h in payload.get("major_heads", []):
        ws_mh.append([h["major_head"], h["description"], h["transaction_count"], h["amount_formatted"], h["amount_cr"]])

    # 7. Top Concentrated Payees Sheet
    ws_acc = wb.create_sheet(title="Top Beneficiaries")
    ws_acc.append(["TOP BENEFICIARIES & HIGH-CONCENTRATION PAYEE ACCOUNTS"])
    ws_acc.cell(row=1, column=1).font = accent_font
    ws_acc.cell(row=1, column=1).fill = accent_fill
    ws_acc.merge_cells("A1:F1")
    ws_acc.append([])
    ws_acc.append(["Account Number", "Primary Beneficiary Name", "Distinct Names", "Transactions", "Total Disbursed (₹)", "Total (Cr)"])
    for cell in ws_acc[3]:
        cell.fill = header_fill
        cell.font = header_font
    from services.privacy_masker import mask_account_value
    for a in payload.get("top_accounts", []):
        acc_val = mask_account_value(a["account_number"]) if mask_sensitive else a["account_number"]
        ws_acc.append([acc_val, a["full_name"], a["distinct_beneficiaries"], a["transaction_count"], a["total_disbursed_formatted"], a["total_disbursed_cr"]])

    # Auto-adjust column widths across all sheets
    for sheet in wb.worksheets:
        for col in sheet.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val_str = str(cell.value or "")
                if len(val_str) > max_len and len(val_str) < 50:
                    max_len = len(val_str)
            sheet.column_dimensions[col_letter].width = max(max_len + 3, 12)

    # Determine save path
    if not output_path:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            from services.common import resolve_default_export_dir
            export_dir = resolve_default_export_dir(create=True)
        except Exception:
            export_dir = os.path.join(os.path.expanduser("~"), "Desktop")
            if not os.path.exists(export_dir):
                export_dir = os.getcwd()
        output_path = os.path.join(export_dir, f"TI_Studio_Treasury_Analytics_Report_{ts}.xlsx")

    wb.save(output_path)
    return {
        "success": True,
        "file_path": output_path,
        "file_name": os.path.basename(output_path)
    }


def export_drilldown_excel(dimension_type, dimension_value, db_path=None, output_path=None, mask_sensitive=False):
    """
    Exports a specific drilldown selection (e.g. all transactions of a DDO or Bill Type) to Excel.
    """
    import datetime
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return {"error": "openpyxl library not installed"}

    res = get_drilldown_data(dimension_type, dimension_value, db_path, limit=2000)
    if not res or res.get("error"):
        return {"error": res.get("error", "Failed to retrieve drilldown data")}

    records = res.get("records", [])
    if not records:
        return {"error": "No records found for this drilldown"}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Drilldown_{str(dimension_value)[:20]}"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    accent_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    accent_font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")

    from services.privacy_masker import mask_account_value
    disp_dim_val = mask_account_value(dimension_value) if (mask_sensitive and str(dimension_type).lower() == "account") else dimension_value
    ws.append([f"TI STUDIO PRO — DRILLDOWN INSPECTION: {str(dimension_type).upper()} = {str(disp_dim_val)}"])
    ws.cell(row=1, column=1).font = accent_font
    ws.cell(row=1, column=1).fill = accent_fill
    ws.merge_cells("A1:H1")

    ws.append([f"Total Records: {res.get('total_count')}", f"Total Amount: ₹{res.get('total_formatted')}"])
    ws.append([])

    headers = ["SrNo", "Voucher Number", "Payment Date", "DDO Code", "Bill Type", "Account Number", "Party Name", "Amount Paid (₹)"]
    ws.append(headers)
    for cell in ws[4]:
        cell.fill = header_fill
        cell.font = header_font

    for r in records:
        acc_val = mask_account_value(r["Account_Number"]) if mask_sensitive else r["Account_Number"]
        ws.append([
            r["SrNo"],
            r["Voucher_Number"],
            r["Date_of_Payment"],
            r["DDO_Code"],
            r["Bill_Type"],
            acc_val,
            r["Party_Name"],
            r["Amount_Paid"]
        ])

    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or "")
            if len(val_str) > max_len and len(val_str) < 50:
                max_len = len(val_str)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    if not output_path:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_val = "".join([c if c.isalnum() else "_" for c in str(dimension_value)])[:20]
        try:
            from services.common import resolve_default_export_dir
            export_dir = resolve_default_export_dir(create=True)
        except Exception:
            export_dir = os.path.join(os.path.expanduser("~"), "Desktop")
            if not os.path.exists(export_dir):
                export_dir = os.getcwd()
        output_path = os.path.join(export_dir, f"Drilldown_{dimension_type}_{safe_val}_{ts}.xlsx")

    wb.save(output_path)
    return {
        "success": True,
        "file_path": output_path,
        "file_name": os.path.basename(output_path)
    }
