# -*- coding: utf-8 -*-
"""
Flag 17: Multi Vouchers-Same Group of beneficiaries (Vectorized DuckDB Engine)
Identifies instances where the exact same set of beneficiary bank accounts
is used across multiple different payment vouchers.
Supports scrutiny by Same Month and Different DDO.
"""
import os
import re
import time
import pandas as pd
import numpy as np
import exclusion_helper

try:
    import settings_manager
except Exception:
    settings_manager = None


def _extract_year_month(date_val):
    """Robustly extracts (year, month) tuple from various date string formats or datetime objects."""
    if pd.isna(date_val) or date_val is None:
        return None
    if isinstance(date_val, (pd.Timestamp, np.datetime64)):
        try:
            ts = pd.to_datetime(date_val)
            return (ts.year, ts.month)
        except Exception:
            pass
    s = str(date_val).strip()
    if not s or s.lower() in ('nan', 'none', 'nat', 'null'):
        return None
    try:
        dt = pd.to_datetime(s, format="mixed", dayfirst=True, errors='coerce')
        if pd.notna(dt):
            return (dt.year, dt.month)
    except Exception:
        pass
    m = re.search(r'(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})', s)
    if m:
        p1, p2, p3 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if p3 > 1900:
            return (p3, p2)
    m2 = re.search(r'(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})', s)
    if m2:
        return (int(m2.group(1)), int(m2.group(2)))
    return None


def _resolve_columns(df_columns: list) -> dict | None:
    norm_map = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}

    targets = {
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "voucher_no.", "vou_no", "voucher"],
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "account"],
        "name"   : ["party_name", "partyname", "beneficiary_name", "name"],
        "amount" : ["amount_paid", "amountpaid", "amount", "amt_paid", "amt", "net_amount", "gross_amount", "net_amt"],
        "date"   : ["date_of_payment", "payment_date", "date", "voucher_date", "pay_date"],
        "ddo"    : ["ddo_code", "ddocode", "ddo", "vlc_ddo_cd", "source_file"],
        "bill_type": ["bill_type", "billtype", "type_of_bill"],
        "ref_no" : ["bill_reference_no", "bill_ref_no", "reference_no", "ref_no"],
        "major_head": ["major_head", "majorhead", "mh", "major_head_code", "major_head_no", "majorheadno"]
    }

    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm_map:
                resolved[key] = norm_map[candidate]
                break
        if key not in resolved and key in ("voucher", "account", "amount"):
            return None  # Mandatory columns

    return resolved


def _run_duckdb_pipeline(con, source_relation_sql: str, table_cols: list, custom_params: dict = None, db_name: str = None) -> dict:
    """Executes the high-performance SIMD/vectorized cluster detection query inside DuckDB."""
    min_accounts = 2
    min_vouchers = 2
    same_ddo_only = False
    target_bill_types = None
    filter_mode = None
    major_heads = None

    if custom_params:
        min_accounts = int(custom_params.get("min_accounts_per_voucher", 2))
        min_vouchers = int(custom_params.get("min_vouchers_sharing_set", 2))
        raw_same_ddo = custom_params.get("same_ddo_only", False)
        if isinstance(raw_same_ddo, str):
            same_ddo_only = raw_same_ddo.strip().lower() in ("true", "1", "yes")
        else:
            same_ddo_only = bool(raw_same_ddo)
        target_bill_types = custom_params.get("target_bill_types")
        filter_mode = custom_params.get("filter_mode")
        major_heads = custom_params.get("major_heads") or custom_params.get("major_head")

    if settings_manager:
        if not custom_params:
            try:
                min_accounts = int(settings_manager.get_setting("flag_17", "min_accounts_per_voucher", 2))
                min_vouchers = int(settings_manager.get_setting("flag_17", "min_vouchers_sharing_set", 2))
                raw_same_ddo = settings_manager.get_setting("flag_17", "same_ddo_only", False)
                same_ddo_only = bool(raw_same_ddo) if not isinstance(raw_same_ddo, str) else raw_same_ddo.strip().lower() in ("true", "1", "yes")
                target_bill_types = settings_manager.get_setting("flag_17", "target_bill_types", None)
            except Exception:
                pass
        if not major_heads:
            try:
                major_heads = settings_manager.get_setting("flag_17", "major_heads") or settings_manager.get_setting("flag_17", "major_head")
            except Exception:
                pass

    clean_mhs = []
    if major_heads:
        if isinstance(major_heads, str):
            clean_mhs = [x.strip().upper() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]
        elif isinstance(major_heads, (list, tuple, set)):
            clean_mhs = [str(x).strip().upper() for x in major_heads if str(x).strip() and str(x).strip().upper() != "ALL"]

    cols = _resolve_columns(table_cols)
    if cols is None:
        actual = ", ".join(table_cols)
        return {"error": f"Could not find required columns (Voucher Number, Account Number, Amount Paid).\nColumns found: {actual}"}

    vch_col = cols["voucher"]
    acc_col = cols["account"]
    amt_col = cols["amount"]
    name_col = cols.get("name")
    date_col = cols.get("date")
    ddo_col = cols.get("ddo")
    bt_col = cols.get("bill_type")
    mh_col = cols.get("major_head")

    con.execute("DROP TABLE IF EXISTS excluded_accs;")
    con.execute("DROP TABLE IF EXISTS distinct_parties;")
    con.execute("DROP TABLE IF EXISTS filtered_base;")
    con.execute("DROP TABLE IF EXISTS vch_distinct_accs;")
    con.execute("DROP TABLE IF EXISTS vch_acc_amts;")
    con.execute("DROP TABLE IF EXISTS vch_sigs;")
    con.execute("DROP TABLE IF EXISTS clusters;")
    con.execute("DROP TABLE IF EXISTS grp_map;")
    con.execute("DROP TABLE IF EXISTS flagged_vchs;")
    con.execute("DROP TABLE IF EXISTS flagged_summary;")
    con.execute("DROP TABLE IF EXISTS detail_tx;")

    try:
        import tempfile
        temp_dir = tempfile.gettempdir().replace('\\', '/')
        con.execute(f"PRAGMA temp_directory='{temp_dir}';")
        con.execute("PRAGMA memory_limit='1GB';")
    except Exception:
        pass

    # Global party exclusions if enabled (evaluated in 0.1s via DFA regex on distinct names)
    excl_clause = ""
    if settings_manager:
        try:
            excl_enabled = settings_manager.get_setting("global_exclusions", "enabled")
            excl_kws = settings_manager.get_setting("global_exclusions", "party_name_keywords") or []
            clean_kws = [re.escape(str(k).strip()) for k in excl_kws if str(k).strip()]
            if excl_enabled and clean_kws and name_col and name_col in table_cols:
                regex_pattern = "(?i)(" + "|".join(clean_kws) + ")"
                con.execute(f"""
                CREATE TEMP TABLE distinct_parties AS
                SELECT DISTINCT "{name_col}", ltrim(regexp_replace(trim(CAST("{acc_col}" AS VARCHAR)), '\\.0$', ''), '0') as _acc
                FROM {source_relation_sql}
                WHERE "{name_col}" IS NOT NULL AND trim(CAST("{name_col}" AS VARCHAR)) != '';

                CREATE TEMP TABLE excluded_accs AS
                SELECT DISTINCT _acc
                FROM distinct_parties
                WHERE regexp_matches("{name_col}", $${regex_pattern}$$);

                DROP TABLE IF EXISTS distinct_parties;
                """)
                excl_clause = "AND ltrim(regexp_replace(trim(CAST(\"" + acc_col + "\" AS VARCHAR)), '\\.0$', ''), '0') NOT IN (SELECT _acc FROM excluded_accs)"
        except Exception as e:
            pass

    # Build bill type filter clause
    bt_clause = ""
    if bt_col and bt_col in table_cols:
        if target_bill_types is not None:
            if isinstance(target_bill_types, (list, tuple, set)):
                btypes = [str(x).strip().lower() for x in target_bill_types if str(x).strip()]
            elif isinstance(target_bill_types, str):
                btypes = [str(x).strip().lower() for x in target_bill_types.split(",") if str(x).strip()]
            else:
                btypes = []
            if btypes:
                bt_list_sql = ", ".join(f"'{b}'" for b in btypes)
                bt_clause = f"AND lower(trim(CAST(\"{bt_col}\" AS VARCHAR))) IN ({bt_list_sql})"
        else:
            # Default: exclude pay bill and pay arrear
            bt_clause = f"""
            AND (
                "{bt_col}" IS NULL 
                OR NOT (
                    lower(trim(CAST("{bt_col}" AS VARCHAR))) LIKE 'pay bill%' 
                    OR lower(trim(CAST("{bt_col}" AS VARCHAR))) LIKE 'pay bil%'
                    OR lower(trim(CAST("{bt_col}" AS VARCHAR))) LIKE 'pay arrear%'
                )
            )
            """

    # Grouping key logic (Same DDO vs Voucher only)
    if same_ddo_only and ddo_col and ddo_col in table_cols:
        grp_expr = f"trim(CAST(\"{ddo_col}\" AS VARCHAR)) || '|||' || trim(CAST(\"{vch_col}\" AS VARCHAR))"
    else:
        grp_expr = f"trim(CAST(\"{vch_col}\" AS VARCHAR))"

    # Date parsing expression
    if date_col and date_col in table_cols:
        date_expr = f"""
        CASE 
            WHEN regexp_matches(CAST("{date_col}" AS VARCHAR), '^\\d{{1,2}}[/\\-\\.]\\d{{1,2}}[/\\-\\.]\\d{{4}}') THEN
                TRY_CAST(split_part(regexp_replace(CAST("{date_col}" AS VARCHAR), '[-.]', '/', 'g'), '/', 3) AS INTEGER) * 100 +
                TRY_CAST(split_part(regexp_replace(CAST("{date_col}" AS VARCHAR), '[-.]', '/', 'g'), '/', 2) AS INTEGER)
            WHEN regexp_matches(CAST("{date_col}" AS VARCHAR), '^\\d{{4}}[/\\-\\.]\\d{{1,2}}[/\\-\\.]\\d{{1,2}}') THEN
                TRY_CAST(split_part(regexp_replace(CAST("{date_col}" AS VARCHAR), '[-.]', '/', 'g'), '/', 1) AS INTEGER) * 100 +
                TRY_CAST(split_part(regexp_replace(CAST("{date_col}" AS VARCHAR), '[-.]', '/', 'g'), '/', 2) AS INTEGER)
            ELSE NULL
        END
        """
    else:
        date_expr = "NULL"

    # DDO parsing expression
    if ddo_col and ddo_col in table_cols:
        ddo_expr = f"trim(CAST(\"{ddo_col}\" AS VARCHAR))"
    else:
        ddo_expr = "''"

    # Major head filter clause
    mh_clause = exclusion_helper.duck_major_head_clause(
        clean_mhs, table_cols, mh_col=mh_col, vch_col=vch_col
    )

    amt_clean_expr = exclusion_helper.duck_clean_amount_expr(amt_col)

    sql = f"""
    CREATE TEMP TABLE filtered_base AS
    SELECT 
        {grp_expr} as _grp_key,
        trim(CAST("{vch_col}" AS VARCHAR)) as _vch,
        ltrim(regexp_replace(regexp_replace(trim(CAST("{acc_col}" AS VARCHAR)), '[\\s\\-]+', '', 'g'), '\\.0+$', ''), '0') as _acc,
        {amt_clean_expr} as _amt,
        {date_expr} as _ym,
        {ddo_expr} as _ddo
    FROM {source_relation_sql}
    WHERE "{vch_col}" IS NOT NULL 
      AND trim(CAST("{vch_col}" AS VARCHAR)) != ''
      AND lower(trim(CAST("{vch_col}" AS VARCHAR))) != 'nan'
      AND "{acc_col}" IS NOT NULL
      AND trim(CAST("{acc_col}" AS VARCHAR)) != ''
      AND lower(trim(CAST("{acc_col}" AS VARCHAR))) != 'nan'
      {bt_clause}
      {excl_clause}
      {mh_clause};

    -- Accounts and amounts per voucher / grouping key (pre-sorted for zero-RAM streaming string_agg)
    CREATE TEMP TABLE vch_acc_amts AS
    SELECT 
        _grp_key,
        _acc,
        round(sum(COALESCE(_amt, 0.0)), 2) as _acc_amt
    FROM filtered_base
    WHERE _acc != ''
    GROUP BY _grp_key, _acc
    ORDER BY _grp_key, _acc;

    -- Voucher account signatures with identical payee amounts (instant O(1) append)
    CREATE TEMP TABLE vch_sigs AS
    SELECT 
        _grp_key,
        count(_acc) as acc_count,
        string_agg(_acc || ':' || CAST(round(_acc_amt, 2) AS VARCHAR), '|') as acc_sig
    FROM vch_acc_amts
    GROUP BY _grp_key
    HAVING count(_acc) >= {min_accounts};

    DROP TABLE IF EXISTS vch_acc_amts;

    -- Flagged Clusters
    CREATE TEMP TABLE clusters AS
    SELECT 
        acc_sig,
        acc_count as Total_Accounts,
        count(DISTINCT _grp_key) as Voucher_Count,
        'Group ' || CAST(row_number() OVER (ORDER BY acc_count DESC, count(DISTINCT _grp_key) DESC) AS VARCHAR) as Group_ID,
        row_number() OVER (ORDER BY acc_count DESC, count(DISTINCT _grp_key) DESC) as cluster_idx
    FROM vch_sigs
    GROUP BY acc_sig, acc_count
    HAVING count(DISTINCT _grp_key) >= {min_vouchers};

    -- Map grouping key to cluster info
    CREATE TEMP TABLE grp_map AS
    SELECT 
        vs._grp_key,
        c.Group_ID,
        c.cluster_idx,
        c.Total_Accounts,
        c.Voucher_Count
    FROM vch_sigs vs
    INNER JOIN clusters c ON vs.acc_sig = c.acc_sig;

    DROP TABLE IF EXISTS vch_sigs;
    DROP TABLE IF EXISTS clusters;

    -- Screen 1: Cluster summary
    CREATE TEMP TABLE flagged_summary AS
    WITH grp_tx AS (
        SELECT 
            m.Group_ID,
            m.cluster_idx,
            m.Total_Accounts,
            m.Voucher_Count,
            count(*) as Total_Transactions,
            round(sum(COALESCE(f._amt, 0.0)), 2) as Total_Amount,
            count(DISTINCT f._ddo) as distinct_ddos
        FROM filtered_base f
        INNER JOIN grp_map m ON f._grp_key = m._grp_key
        GROUP BY m.Group_ID, m.cluster_idx, m.Total_Accounts, m.Voucher_Count
    ),
    grp_months AS (
        SELECT 
            m.Group_ID,
            f._ym,
            count(DISTINCT f._vch) as vchs_in_month
        FROM filtered_base f
        INNER JOIN grp_map m ON f._grp_key = m._grp_key
        WHERE f._ym IS NOT NULL
        GROUP BY m.Group_ID, f._ym
        HAVING count(DISTINCT f._vch) >= 2
    )
    SELECT 
        t.Group_ID,
        t.Total_Accounts,
        t.Voucher_Count,
        t.Total_Transactions,
        t.Total_Amount,
        CASE WHEN gm.Group_ID IS NOT NULL THEN 'YES' ELSE 'NO' END as Same_Month,
        CASE WHEN t.distinct_ddos >= 2 THEN 'YES' ELSE 'NO' END as Cross_DDO,
        CASE WHEN gm.Group_ID IS NOT NULL THEN true ELSE false END as _has_same_month,
        CASE WHEN t.distinct_ddos >= 2 THEN true ELSE false END as _has_diff_ddo
    FROM grp_tx t
    LEFT JOIN (SELECT DISTINCT Group_ID FROM grp_months) gm ON t.Group_ID = gm.Group_ID
    ORDER BY t.Total_Accounts DESC, t.Voucher_Count DESC, t.Total_Amount DESC;

    -- Screen 2: Flagged vouchers list
    CREATE TEMP TABLE flagged_vchs AS
    SELECT DISTINCT _grp_key, Group_ID, Voucher_Count, cluster_idx FROM grp_map;
    """

    con.execute(sql)

    if source_relation_sql.startswith('sqldb.'):
        # 1. Directly stream summary table into SQLite via DuckDB C++ engine (<0.05s)
        con.execute("CREATE OR REPLACE TABLE sqldb.flag_17_summary AS SELECT * FROM flagged_summary ORDER BY Total_Accounts DESC, Voucher_Count DESC, Total_Amount DESC;")

        mh_select = ""
        if mh_col and mh_col in table_cols:
            mh_select = f'src."{mh_col}" as "{mh_col}",'
        elif "Major_Head" in table_cols:
            mh_select = 'src."Major_Head" as "Major_Head",'

        # 2. Directly stream essential detail columns into SQLite via DuckDB C++ engine (<3.5s for 110k rows)
        detail_cols_sql = f'''
            m.Group_ID,
            src."{vch_col}" as "{vch_col}",
            {'src."' + date_col + '" as "' + date_col + '",' if date_col and date_col in table_cols else ''}
            {mh_select}
            src."{acc_col}" as "{acc_col}",
            {'src."' + name_col + '" as "' + name_col + '",' if name_col and name_col in table_cols else ''}
            src."{amt_col}" as "{amt_col}",
            'Shared in ' || CAST(m.Voucher_Count AS VARCHAR) || ' Vouchers' as Voucher_Match_Status,
            {'src."' + ddo_col + '" as "' + ddo_col + '",' if ddo_col and ddo_col in table_cols else ''}
            {'src."' + bt_col + '" as "' + bt_col + '",' if bt_col and bt_col in table_cols else ''}
            {'src."Source_File" as "Source_File"' if "Source_File" in table_cols else "'' AS Source_File"}
        '''
        if same_ddo_only and ddo_col and ddo_col in table_cols:
            grp_expr_src = f"trim(CAST(src.\"{ddo_col}\" AS VARCHAR)) || '|||' || trim(CAST(src.\"{vch_col}\" AS VARCHAR))"
        else:
            grp_expr_src = f"trim(CAST(src.\"{vch_col}\" AS VARCHAR))"

        con.execute(f"""
        CREATE OR REPLACE TABLE sqldb.flag_17_detail AS
        SELECT {detail_cols_sql}
        FROM {source_relation_sql} src
        INNER JOIN flagged_vchs m ON {grp_expr_src} = m._grp_key;
        """)

        # 3. Pull light preview summary (first 2500 rows) for instantaneous UI rendering
        flagged_df = con.execute("SELECT * FROM sqldb.flag_17_summary LIMIT 2500;").df()

        # 4. Compute exact stats via high-speed SQL without Pandas DataFrame memory footprint
        stats_row = con.execute("""
            SELECT 
                count(*),
                coalesce(sum(Total_Amount), 0.0),
                coalesce(sum(Total_Transactions), 0)
            FROM sqldb.flag_17_summary;
        """).fetchone()

        detail_stats = con.execute(f"""
            SELECT 
                count(*),
                count(DISTINCT "{vch_col}"),
                count(DISTINCT "{acc_col}")
            FROM sqldb.flag_17_detail;
        """).fetchone()

        total_cases = int(stats_row[0] or 0)
        total_amount_sum = float(stats_row[1] or 0.0)
        detail_rows = int(detail_stats[0] or 0)
        unique_vouchers = int(detail_stats[1] or 0)
        unique_accounts = int(detail_stats[2] or 0)

        same_month_groups = []
        diff_ddo_groups = []
        try:
            sm_rows = con.execute("SELECT Group_ID FROM sqldb.flag_17_summary WHERE Same_Month = 'YES';").fetchall()
            same_month_groups = [r[0] for r in sm_rows]
            dd_rows = con.execute("SELECT Group_ID FROM sqldb.flag_17_summary WHERE Cross_DDO = 'YES';").fetchall()
            diff_ddo_groups = [r[0] for r in dd_rows]
        except Exception:
            pass

        return {
            "flagged_df"        : flagged_df,
            "detail_df"         : None,
            "has_detail"        : True,
            "total_cases"       : total_cases,
            "detail_rows"       : detail_rows,
            "total_detail_rows" : detail_rows,
            "unique_vouchers"   : unique_vouchers,
            "unique_accounts"   : unique_accounts,
            "total_amount"      : total_amount_sum,
            "same_month_groups" : same_month_groups,
            "diff_ddo_groups"   : diff_ddo_groups,
            "same_month_count"  : len(same_month_groups),
            "diff_ddo_count"    : len(diff_ddo_groups),
            "error"             : None,
        }

    mh_select = ""
    if mh_col and mh_col in table_cols:
        mh_select = f'src."{mh_col}" as "{mh_col}",'
    elif "Major_Head" in table_cols:
        mh_select = 'src."Major_Head" as "Major_Head",'

    # In-memory DataFrame fallback:
    con.execute(f"""
    CREATE TEMP TABLE detail_tx AS
    SELECT 
        m.Group_ID,
        src."{vch_col}" as "{vch_col}",
        {'src."' + date_col + '" as "' + date_col + '",' if date_col and date_col in table_cols else ''}
        {mh_select}
        src."{acc_col}" as "{acc_col}",
        {'src."' + name_col + '" as "' + name_col + '",' if name_col and name_col in table_cols else ''}
        src."{amt_col}" as "{amt_col}",
        'Shared in ' || CAST(m.Voucher_Count AS VARCHAR) || ' Vouchers' as Voucher_Match_Status
    FROM {source_relation_sql} src
    INNER JOIN flagged_vchs m ON trim(CAST(src."{vch_col}" AS VARCHAR)) = m._grp_key;
    """)


    flagged_df = con.execute("SELECT * FROM flagged_summary;").df()
    detail_df = con.execute("SELECT * FROM detail_tx;").df()

    same_month_groups = flagged_df[flagged_df["_has_same_month"]]["Group_ID"].tolist() if not flagged_df.empty else []
    diff_ddo_groups = flagged_df[flagged_df["_has_diff_ddo"]]["Group_ID"].tolist() if not flagged_df.empty else []

    # Apply filter_mode if requested
    if filter_mode == "same_month":
        valid_grp_set = set(same_month_groups)
        flagged_df = flagged_df[flagged_df["Group_ID"].isin(valid_grp_set)].copy()
        detail_df = detail_df[detail_df["Group_ID"].isin(valid_grp_set)].copy()
    elif filter_mode == "diff_ddo":
        valid_grp_set = set(diff_ddo_groups)
        flagged_df = flagged_df[flagged_df["Group_ID"].isin(valid_grp_set)].copy()
        detail_df = detail_df[detail_df["Group_ID"].isin(valid_grp_set)].copy()

    # Reorder detail columns: primary columns first, then others, with DDO_Code / Source_File at the end
    if not detail_df.empty:
        primary_cols = ["Group_ID", vch_col]
        if date_col and date_col in detail_df.columns:
            primary_cols.append(date_col)
        if mh_col and mh_col in detail_df.columns:
            primary_cols.append(mh_col)
        elif "Major_Head" in detail_df.columns:
            primary_cols.append("Major_Head")
        primary_cols.append(acc_col)

        # Place DDO_Code and DDO_Name right after Account Number
        for ddo_col in ["DDO_Code", "DDO Code", "DDO_Name", "DDO Name"]:
            if ddo_col in detail_df.columns and ddo_col not in primary_cols:
                primary_cols.append(ddo_col)

        if name_col and name_col in detail_df.columns:
            primary_cols.append(name_col)
        primary_cols.append(amt_col)
        primary_cols.append("Voucher_Match_Status")

        remaining_cols = [c for c in detail_df.columns if c not in primary_cols and c != "Source_File"]
        if "Source_File" in detail_df.columns and "Source_File" not in primary_cols:
            remaining_cols.append("Source_File")

        ordered_cols = [c for c in primary_cols if c in detail_df.columns] + remaining_cols
        detail_df = detail_df[ordered_cols]

    # Drop internal columns from flagged_df
    visible_flagged_cols = [c for c in flagged_df.columns if not c.startswith("_")]
    flagged_df = flagged_df[visible_flagged_cols].copy()

    total_amount_sum = float(pd.to_numeric(detail_df[amt_col], errors="coerce").fillna(0).sum()) if not detail_df.empty else 0.0
    active_vouchers = set(detail_df[vch_col].dropna().astype(str).unique()) if not detail_df.empty and vch_col in detail_df.columns else set()
    active_accounts = set(detail_df[acc_col].dropna().astype(str).unique()) if not detail_df.empty and acc_col in detail_df.columns else set()

    return {
        "flagged_df"        : flagged_df,
        "detail_df"         : detail_df,
        "total_cases"       : len(flagged_df),
        "detail_rows"       : len(detail_df),
        "unique_vouchers"   : len(active_vouchers),
        "unique_accounts"   : len(active_accounts),
        "total_amount"      : total_amount_sum,
        "same_month_groups" : same_month_groups,
        "diff_ddo_groups"   : diff_ddo_groups,
        "same_month_count"  : len(same_month_groups),
        "diff_ddo_count"    : len(diff_ddo_groups),
        "error"             : None,
    }


def run_analysis(db_name: str, table_name: str, custom_params: dict = None) -> dict:
    """
    Loads data and detects multi-voucher shared account clusters.
    Uses ultra-fast vectorized DuckDB SQL engine directly on the SQLite database,
    with seamless fallback to in-memory DataFrame processing.
    """
    # Attempt 1: Fast direct DuckDB attach on disk database
    if isinstance(db_name, str) and os.path.isfile(db_name):
        con = None
        try:
            import duckdb
            import tempfile
            con = duckdb.connect()
            temp_dir = tempfile.gettempdir().replace('\\', '/')
            con.execute(f"PRAGMA temp_directory='{temp_dir}';")
            con.execute("PRAGMA memory_limit='1GB';")
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            res = _run_duckdb_pipeline(con, f'sqldb."{table_name}"', table_cols, custom_params, db_name=db_name)
            return res
        except Exception as e:
            print(f"[flag_17] DuckDB direct engine error: {e}")
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None
            if 'res' in locals() and res and isinstance(res, dict) and not res.get("error"):
                try:
                    import sqlite3
                    conn_idx = sqlite3.connect(db_name, timeout=5.0)
                    conn_idx.execute('CREATE INDEX IF NOT EXISTS "idx_flag_17_sum_grp" ON "flag_17_summary"("Group_ID");')
                    conn_idx.execute('CREATE INDEX IF NOT EXISTS "idx_flag_17_det_grp" ON "flag_17_detail"("Group_ID");')
                    conn_idx.close()
                except Exception:
                    pass

    # Attempt 2: Fallback via merge_logic / cached DataFrame
    try:
        import merge_logic
        df = merge_logic.get_cached_df(db_name, table_name, apply_exclusions=True, flag_num=17)
        if df is None or df.empty:
            return {
                "flagged_df"        : pd.DataFrame(),
                "detail_df"         : pd.DataFrame(),
                "total_cases"       : 0,
                "detail_rows"       : 0,
                "unique_vouchers"   : 0,
                "unique_accounts"   : 0,
                "total_amount"      : 0.0,
                "same_month_groups" : [],
                "diff_ddo_groups"   : [],
                "same_month_count"  : 0,
                "diff_ddo_count"    : 0,
                "error"             : None,
            }

        con = None
        try:
            import duckdb
            con = duckdb.connect()
            import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            con.register("df_source", df)
            table_cols = list(df.columns)
            res = _run_duckdb_pipeline(con, "df_source", table_cols, custom_params)
            return res
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
                con = None

        # Attempt 3: Pure Python/Pandas fallback if DuckDB is entirely unavailable
        cols = _resolve_columns(list(df.columns))
        if cols is None:
            return {"error": "Could not find required columns (Voucher Number, Account Number, Amount Paid)."}

        COL_VCH = cols["voucher"]
        COL_ACC = cols["account"]
        COL_AMOUNT = cols["amount"]
        COL_NAME = cols.get("name", "")
        COL_DATE = cols.get("date", "")
        COL_DDO = cols.get("ddo", "")
        COL_MH = cols.get("major_head", "")

        major_heads = (custom_params or {}).get("major_heads") or (custom_params or {}).get("major_head")
        if not major_heads and settings_manager:
            try:
                major_heads = settings_manager.get_setting("flag_17", "major_heads") or settings_manager.get_setting("flag_17", "major_head")
            except Exception:
                pass
        clean_mhs = []
        if major_heads:
            if isinstance(major_heads, str):
                clean_mhs = [x.strip().upper() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]
            elif isinstance(major_heads, (list, tuple, set)):
                clean_mhs = [str(x).strip().upper() for x in major_heads if str(x).strip() and str(x).strip().upper() != "ALL"]

        df_valid = df.dropna(subset=[COL_VCH, COL_ACC]).copy()
        if clean_mhs:
            clean_mhs_norm = [str(m).strip().upper().rstrip(".0") if str(m).strip().upper().endswith(".0") else str(m).strip().upper() for m in clean_mhs]
            clean_mhs_norm = [m[:-2] if str(m).endswith(".0") else m for m in [str(x).strip().upper() for x in clean_mhs]]
            mh_target_col = COL_MH if (COL_MH and COL_MH in df_valid.columns) else ("Major_Head" if "Major_Head" in df_valid.columns else None)
            def _ext_mh(v):
                p = str(v).split('/')
                return p[1].strip().upper() if len(p) >= 2 else ""
            if mh_target_col:
                mh_vals = df_valid[mh_target_col].fillna("").astype(str).str.strip().str.upper().str.replace(r"\.0+$", "", regex=True)
                vch_mhs = df_valid[COL_VCH].apply(_ext_mh)
                mask_mh = mh_vals.isin(clean_mhs_norm) | ((mh_vals == "") & vch_mhs.isin(clean_mhs_norm))
                df_valid = df_valid[mask_mh].copy()
            else:
                df_valid = df_valid[df_valid[COL_VCH].apply(_ext_mh).isin(clean_mhs_norm)].copy()
        df_valid["_vch_str"] = df_valid[COL_VCH].astype(str).str.strip()
        df_valid["_acc_str"] = (
            df_valid[COL_ACC].astype(str).str.strip()
            .str.replace(r"[\s\-]+", "", regex=True)
            .str.replace(r"\.0+$", "", regex=True)
        )
        df_valid["_amt_num"] = pd.to_numeric(
            df_valid[COL_AMOUNT].astype(str).str.replace(",", "", regex=False).str.replace("₹", "", regex=False).str.strip(),
            errors="coerce"
        ).fillna(0.0)
        df_valid = df_valid[(df_valid["_vch_str"] != "") & (df_valid["_acc_str"] != "")]

        vch_sig_map = {}
        for vch_key, grp in df_valid.groupby("_vch_str"):
            acc_amt_pairs = tuple(sorted(
                (acc, round(float(a_grp["_amt_num"].sum()), 2))
                for acc, a_grp in grp.groupby("_acc_str")
                if acc
            ))
            if len(acc_amt_pairs) >= 1:
                vch_sig_map[vch_key] = acc_amt_pairs

        sig_vch_map = {}
        for vk, sig in vch_sig_map.items():
            sig_vch_map.setdefault(sig, []).append(vk)

        flagged_clusters = {s: vks for s, vks in sig_vch_map.items() if len(vks) >= 2}
        if not flagged_clusters:
            return {
                "flagged_df": pd.DataFrame(), "detail_df": pd.DataFrame(),
                "total_cases": 0, "detail_rows": 0, "unique_vouchers": 0,
                "unique_accounts": 0, "total_amount": 0.0, "same_month_groups": [],
                "diff_ddo_groups": [], "same_month_count": 0, "diff_ddo_count": 0, "error": None
            }

        rows = []
        c_idx = 1
        for sig, vks in sorted(flagged_clusters.items(), key=lambda x: (len(x[0]), len(x[1])), reverse=True):
            sub = df_valid[df_valid["_vch_str"].isin(vks)]
            rows.append({
                "Group_ID": f"Group {c_idx}",
                "Total_Accounts": len(sig),
                "Voucher_Count": len(vks),
                "Total_Transactions": len(sub),
                "Total_Amount": float(sub["_amt_num"].sum()),
                "Same_Month": "NO",
                "Cross_DDO": "NO"
            })
            c_idx += 1

        f_df = pd.DataFrame(rows)
        return {
            "flagged_df": f_df, "detail_df": df_valid,
            "total_cases": len(f_df), "detail_rows": len(df_valid),
            "unique_vouchers": int(df_valid[COL_VCH].nunique()),
            "unique_accounts": int(df_valid[COL_ACC].nunique()),
            "total_amount": float(df_valid["_amt_num"].sum()),
            "same_month_groups": [], "diff_ddo_groups": [],
            "same_month_count": 0, "diff_ddo_count": 0, "error": None
        }

    except Exception as e:
        return {"error": f"Error running Flag 17 analysis: {str(e)}"}


def run_flag_17_same_month_analysis(base_res: dict) -> dict:
    """Filters Flag 17 results to retain only clusters having multiple vouchers in the same month."""
    try:
        flagged_df = base_res.get("flagged_df", pd.DataFrame()).copy()
        detail_df = base_res.get("detail_df", pd.DataFrame()).copy()
        same_month_groups = set(base_res.get("same_month_groups", []))

        if flagged_df.empty or detail_df.empty or not same_month_groups:
            return {
                "flagged_df": pd.DataFrame(),
                "detail_df": pd.DataFrame(),
                "total_cases": 0,
                "detail_rows": 0,
                "unique_vouchers": 0,
                "unique_accounts": 0,
                "total_amount": 0.0,
                "same_month_groups": list(same_month_groups),
                "diff_ddo_groups": base_res.get("diff_ddo_groups", []),
                "error": None
            }

        filtered_flagged = flagged_df[flagged_df["Group_ID"].isin(same_month_groups)].copy()
        filtered_detail = detail_df[detail_df["Group_ID"].isin(same_month_groups)].copy()

        amt_col = next((c for c in filtered_detail.columns if "amount" in c.lower()), None)
        tot_amt = float(pd.to_numeric(filtered_detail[amt_col], errors="coerce").fillna(0).sum()) if amt_col else 0.0

        vch_col = next((c for c in filtered_detail.columns if "voucher" in c.lower()), None)
        acc_col = next((c for c in filtered_detail.columns if "account" in c.lower()), None)

        n_vch = int(filtered_detail[vch_col].nunique()) if vch_col else 0
        n_acc = int(filtered_detail[acc_col].nunique()) if acc_col else 0

        return {
            "flagged_df": filtered_flagged,
            "detail_df": filtered_detail,
            "total_cases": len(filtered_flagged),
            "detail_rows": len(filtered_detail),
            "unique_vouchers": n_vch,
            "unique_accounts": n_acc,
            "total_amount": tot_amt,
            "same_month_groups": list(same_month_groups),
            "diff_ddo_groups": base_res.get("diff_ddo_groups", []),
            "error": None
        }
    except Exception as e:
        return {"error": f"Same Month Analysis error: {str(e)}"}


def run_flag_17_diff_ddo_analysis(base_res: dict) -> dict:
    """Filters Flag 17 results to retain only clusters having vouchers from different DDOs."""
    try:
        flagged_df = base_res.get("flagged_df", pd.DataFrame()).copy()
        detail_df = base_res.get("detail_df", pd.DataFrame()).copy()
        diff_ddo_groups = set(base_res.get("diff_ddo_groups", []))

        if flagged_df.empty or detail_df.empty or not diff_ddo_groups:
            return {
                "flagged_df": pd.DataFrame(),
                "detail_df": pd.DataFrame(),
                "total_cases": 0,
                "detail_rows": 0,
                "unique_vouchers": 0,
                "unique_accounts": 0,
                "total_amount": 0.0,
                "same_month_groups": base_res.get("same_month_groups", []),
                "diff_ddo_groups": list(diff_ddo_groups),
                "error": None
            }

        filtered_flagged = flagged_df[flagged_df["Group_ID"].isin(diff_ddo_groups)].copy()
        filtered_detail = detail_df[detail_df["Group_ID"].isin(diff_ddo_groups)].copy()

        amt_col = next((c for c in filtered_detail.columns if "amount" in c.lower()), None)
        tot_amt = float(pd.to_numeric(filtered_detail[amt_col], errors="coerce").fillna(0).sum()) if amt_col else 0.0

        vch_col = next((c for c in filtered_detail.columns if "voucher" in c.lower()), None)
        acc_col = next((c for c in filtered_detail.columns if "account" in c.lower()), None)

        n_vch = int(filtered_detail[vch_col].nunique()) if vch_col else 0
        n_acc = int(filtered_detail[acc_col].nunique()) if acc_col else 0

        return {
            "flagged_df": filtered_flagged,
            "detail_df": filtered_detail,
            "total_cases": len(filtered_flagged),
            "detail_rows": len(filtered_detail),
            "unique_vouchers": n_vch,
            "unique_accounts": n_acc,
            "total_amount": tot_amt,
            "same_month_groups": base_res.get("same_month_groups", []),
            "diff_ddo_groups": list(diff_ddo_groups),
            "error": None
        }
    except Exception as e:
        return {"error": f"Different DDO Analysis error: {str(e)}"}


# Backward compatibility aliases
run_analysis_flag17 = run_analysis
run_analysis_flag20 = run_analysis
run_flag_20_same_month_analysis = run_flag_17_same_month_analysis
run_flag_20_diff_ddo_analysis = run_flag_17_diff_ddo_analysis
