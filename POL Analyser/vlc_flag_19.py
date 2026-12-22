# -*- coding: utf-8 -*-
"""
TI Studio Pro — VLC Flag 22 Module
Flag 19: Scheme Head (Higher Amount) — Flag accounts exceeding specific amount thresholds per Scheme Head in a Financial Year.
Derived strictly from VLC_MONTH and VLC_YEAR.
"""
import pandas as pd
import numpy as np


def derive_financial_year(month_val, year_val):
    """
    Derives Financial Year string (e.g. 'FY 2024-25') from VLC_MONTH and VLC_YEAR.
    Rule:
      Months 1..3 (Jan, Feb, Mar): FY is (YEAR - 1)-(YEAR % 100)
      Months 4..12 (Apr to Dec):   FY is (YEAR)-((YEAR + 1) % 100)
    """
    try:
        if pd.isna(month_val) or pd.isna(year_val) or month_val is None or year_val is None:
            return "Unknown FY"

        m_str = str(month_val).split(',')[0].strip()
        y_str = str(year_val).split(',')[0].strip()

        m = int(float(m_str))
        y = int(float(y_str))

        if m in (1, 2, 3):
            start_y = y - 1
            end_y_short = str(y)[-2:]
            return f"FY {start_y}-{end_y_short}"
        elif 4 <= m <= 12:
            start_y = y
            end_y_short = str(y + 1)[-2:]
            return f"FY {start_y}-{end_y_short}"
    except Exception:
        pass
    return "Unknown FY"


def extract_matching_scheme_heads(shcd_val, target_shcd_set):
    """
    Extracts scheme heads present in shcd_val that match target_shcd_set.
    Handles integers, floats, strings, or comma-separated lists like '2018, 5504'.
    Returns list of matched SHCD strings.
    """
    if pd.isna(shcd_val) or shcd_val is None:
        return []

    s = str(shcd_val).strip()
    if not s:
        return []

    parts = [p.strip() for p in s.split(',')]
    matched = []
    for p in parts:
        try:
            clean_p = str(int(float(p)))
        except (ValueError, TypeError):
            clean_p = p

        if clean_p in target_shcd_set and clean_p not in matched:
            matched.append(clean_p)

    return matched


def run_vlc_flag_19(linked_df, scheme_head_thresholds=None, exclusion_keywords=None, default_threshold=400000):
    """
    Runs Flag 19 detection on VLC linked DataFrame.

    Parameters:
    - linked_df: pd.DataFrame
    - scheme_head_thresholds: dict like {'2018': 400000, '5504': 300000, '6422': 400000, '7249': 400000}
    - exclusion_keywords: list of Party_Name keywords to exclude
    - default_threshold: float, fallback threshold if a scheme head threshold is unspecified

    Steps:
    1. Apply Party_Name keyword exclusions.
    2. Filter rows matching any target scheme head.
    3. Derive Financial Year from VLC_MONTH and VLC_YEAR.
    4. Group by (Financial_Year, Scheme_Head, Account_Number).
    5. Calculate total Amount_Paid per group and compare against that Scheme Head's specific threshold.
    6. Sort detail rows by Account_Number and Date_Of_Payment.

    Returns dict with flagged_df (summary), detail_df (raw rows), and stats.
    """
    if linked_df is None or linked_df.empty:
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": None
        }

    # Normalize scheme_head_thresholds dict
    if scheme_head_thresholds is None:
        scheme_head_thresholds = {
            "2018": 400000,
            "5504": 400000,
            "6422": 400000,
            "7249": 400000
        }

    # Convert all keys in scheme_head_thresholds to clean uppercase string keys
    target_shcd_map = {}
    for k, v in scheme_head_thresholds.items():
        k_clean = str(k).strip()
        try:
            k_clean = str(int(float(k_clean)))
        except (ValueError, TypeError):
            pass
        try:
            thresh_val = float(v)
        except (ValueError, TypeError):
            thresh_val = float(default_threshold)
        target_shcd_map[k_clean] = thresh_val

    target_shcd_set = set(target_shcd_map.keys())

    if not target_shcd_set:
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": "No scheme heads configured for Flag 22 analysis."
        }

    df = linked_df.copy()

    # Find required columns flexibly
    shcd_col = None
    month_col = None
    year_col = None
    acc_col = None
    amt_col = None
    date_col = None

    for col in df.columns:
        c_norm = str(col).strip().upper().replace(' ', '_')
        if c_norm in ('VLC_SHCD', 'SHCD'):
            shcd_col = col
        elif c_norm in ('VLC_MONTH', 'MONTH'):
            month_col = col
        elif c_norm in ('VLC_YEAR', 'YEAR'):
            year_col = col
        elif c_norm in ('ACCOUNT_NUMBER', 'ACCOUNTNUMBER', 'ACCOUNT_NO'):
            acc_col = col
        elif c_norm in ('AMOUNT_PAID', 'AMOUNTPAID', 'AMOUNT'):
            amt_col = col
        elif c_norm in ('DATE_OF_PAYMENT', 'DATEOFPAYMENT', 'PAYMENT_DATE', 'DATE'):
            date_col = col

    if not shcd_col or not acc_col or not amt_col:
        missing_parts = []
        if not shcd_col:
            missing_parts.append("SHCD (VLC Scheme Head)")
        if not acc_col:
            missing_parts.append("Account Number")
        if not amt_col:
            missing_parts.append("Amount Paid")

        err_msg = (
            "VLC data is not linked to this POL dataset. Please extract VLC data using 'Extract from VLC Database' to analyze Scheme Head records."
            if not shcd_col else
            f"Required column(s) missing for Flag 19 analysis: {', '.join(missing_parts)}."
        )
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": err_msg
        }

    # 0. Apply Keyword Exclusions: exclude accounts and rows if Party_Name contains any keyword
    try:
        import exclusion_helper
        name_col = next((c for c in df.columns if str(c).strip().upper().replace(' ', '_') in ('PARTY_NAME', 'PARTYNAME', 'BENEFICIARY_NAME', 'NAME')), None)
        df = exclusion_helper.filter_dataframe_exclusions(df, acc_col=acc_col, name_col=name_col)
    except Exception as _e_excl:
        print(f"[vlc_flag_19] Exclusion application error: {_e_excl}")

    if df.empty:
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": None
        }

    # 1. Filter rows matching target Scheme Heads
    df['_matched_shcds'] = df[shcd_col].apply(lambda x: extract_matching_scheme_heads(x, target_shcd_set))
    sh_mask = df['_matched_shcds'].apply(lambda x: len(x) > 0)
    sh_df = df[sh_mask].copy()

    if sh_df.empty:
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": None
        }

    # Explode rows if a single multi-row voucher matched multiple target scheme heads
    sh_rows = []
    for record in sh_df.to_dict('records'):
        matched_shs = record.get('_matched_shcds', [])
        for sh in matched_shs:
            rec_copy = dict(record)
            rec_copy['Scheme_Head'] = int(sh) if sh.isdigit() else sh
            sh_rows.append(rec_copy)

    exploded_df = pd.DataFrame(sh_rows)

    # 2. Derive Financial Year
    exploded_df['Financial_Year'] = exploded_df.apply(
        lambda r: derive_financial_year(r.get(month_col), r.get(year_col)), axis=1
    )

    # Convert Amount_Paid to numeric
    exploded_df['_amt'] = pd.to_numeric(exploded_df[amt_col], errors='coerce').fillna(0.0)

    # 3. Group by (Financial_Year, Scheme_Head, Account_Number)
    grouped = exploded_df.groupby(['Financial_Year', 'Scheme_Head', acc_col])

    flagged_summary_rows = []
    flagged_keys = set()  # set of (fy, shcd, acc)

    for (fy, sh, acc), group in grouped:
        total_amt = group['_amt'].sum()
        sh_key = str(sh)
        sh_threshold = target_shcd_map.get(sh_key, float(default_threshold))

        if total_amt > sh_threshold:
            flagged_keys.add((fy, sh, acc))

            # Extract party details if available
            party_names = list(group['Party_Name'].dropna().unique()) if 'Party_Name' in group.columns else []
            party_codes = list(group['Party_Code'].dropna().unique()) if 'Party_Code' in group.columns else []

            p_name_str = ', '.join([str(p) for p in party_names[:3]])
            if len(party_names) > 3:
                p_name_str += f" (+{len(party_names)-3} more)"

            p_code_str = ', '.join([str(p) for p in party_codes[:3]])
            if len(party_codes) > 3:
                p_code_str += f" (+{len(party_codes)-3} more)"

            flagged_summary_rows.append({
                'Financial_Year': fy,
                'Scheme_Head': int(sh) if str(sh).isdigit() else sh,
                'Account_Number': acc,
                'Total_Amount_Paid': int(total_amt) if total_amt == int(total_amt) else round(total_amt, 2),
                'Threshold_Amount': int(sh_threshold) if sh_threshold == int(sh_threshold) else round(sh_threshold, 2),
                'Transaction_Count': len(group),
                'Party_Name': p_name_str,
                'Party_Code': p_code_str
            })

    if not flagged_summary_rows:
        return {
            "flagged_df": pd.DataFrame(),
            "detail_df": pd.DataFrame(),
            "total_cases": 0,
            "unique_accounts": 0,
            "total_amount": 0.0,
            "error": None
        }

    flagged_df = pd.DataFrame(flagged_summary_rows)
    # Sort by Financial_Year, Scheme_Head, then Total_Amount_Paid desc
    flagged_df.sort_values(by=['Financial_Year', 'Scheme_Head', 'Total_Amount_Paid'], ascending=[True, True, False], inplace=True)

    # Detail DataFrame: All raw rows for flagged (FY, Scheme_Head, Account) combinations
    exploded_df['_flag_key'] = list(zip(exploded_df['Financial_Year'], exploded_df['Scheme_Head'], exploded_df[acc_col]))
    detail_df = exploded_df[exploded_df['_flag_key'].isin(flagged_keys)].copy()

    # Sort detail_df by Account_Number and Date_Of_Payment (chronologically)
    if date_col and date_col in detail_df.columns:
        detail_df['_dt_sort'] = pd.to_datetime(detail_df[date_col], dayfirst=True, errors='coerce')
        detail_df.sort_values(by=[acc_col, '_dt_sort'], ascending=[True, True], inplace=True)
    else:
        detail_df.sort_values(by=[acc_col], ascending=[True], inplace=True)

    detail_df.drop(columns=['_matched_shcds', '_amt', '_flag_key', '_dt_sort'], inplace=True, errors='ignore')

    unique_accounts = flagged_df['Account_Number'].nunique()
    total_amount = float(flagged_df['Total_Amount_Paid'].sum())

    return {
        "flagged_df": flagged_df,
        "detail_df": detail_df,
        "total_cases": len(flagged_df),
        "unique_accounts": unique_accounts,
        "total_amount": total_amount,
        "error": None
    }


# Backward compatibility aliases
run_vlc_flag_22 = run_vlc_flag_19
run_vlc_flag_18 = run_vlc_flag_19
