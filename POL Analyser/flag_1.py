import os
import re
import merge_logic
import sqlite3
import pandas as pd
from flag_bill_type_base import PandasTableModel, AnalysisWorker, _resolve_columns
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QProgressBar, QTableView, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
import export_helper
import sheet_filter
import indic_name_normalizer


# ─────────────────────────────────────────────────────────────────────────────
# ANALYSIS FUNCTION  (pure logic, no UI dependency)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_columns(df_columns: list) -> dict | None:
    """
    Finds the actual column names in the DataFrame for the three required
    logical columns, using a case-insensitive lookup.

    Returns a dict like:
        {"account": "account_number", "name": "Party_Name", "amount": "Amount_Paid"}
    or None if any required column cannot be matched.
    """
    norm_map = {c.lower().replace(" ", "_").replace(".", ""): c for c in df_columns}

    targets = {
        "account": ["account_number", "accountnumber", "account_no", "acc_number", "acc_no"],
        "name"   : ["party_name", "partyname", "beneficiary_name", "name"],
        "code"   : ["party_code", "partycode", "beneficiary_code", "code"],
        "amount" : ["amount_paid", "amountpaid", "amount", "amt_paid"],
        "voucher": ["voucher_number", "vouchernumber", "voucher_no", "vch_no", "voucherno"],
        "date"   : ["date_of_payment", "payment_date", "date", "vch_date", "dateofpayment"],
    }

    resolved = {}
    for key, candidates in targets.items():
        for candidate in candidates:
            if candidate in norm_map:
                resolved[key] = norm_map[candidate]
                break
        if key not in resolved and key not in ("code", "voucher", "date"):
            return None   # required column not found

    return resolved


# ─────────────────────────────────────────────────────────────────────────────
# COMMON SYNTHESIS FUNCTION FOR SUMMARY & DETAIL
# ─────────────────────────────────────────────────────────────────────────────
def _build_flag1_summary_and_detail(flagged_df_all, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE=None, COL_VCH=None):
    if flagged_df_all is None or flagged_df_all.empty or not flagged_acc_info:
        empty = pd.DataFrame()
        return empty, empty, 0, 0, 0, 0, 0.0

    # 1. Pre-build lookup maps for unique (acc, name) pairs only (O(unique_pairs) instead of O(rows))
    import numpy as np
    cluster_labels = {}
    dev_map = {}
    primary_cids = {}
    distinct_counts = {}
    max_devs = {}
    dev_cache = {}

    for acc, c_res in flagged_acc_info.items():
        distinct_counts[acc] = c_res.get("distinct_count", 2)
        max_devs[acc] = c_res.get("max_deviation", 0.0)
        name_to_cl = c_res.get("name_to_cluster", {})
        cl_by_id = {cl["cluster_id"]: cl for cl in c_res.get("clusters", [])}
        primary_cl = max(c_res.get("clusters", []), key=lambda cl: cl.get("tx_count", 1))
        primary_cid = primary_cl["cluster_id"]
        primary_canonical = primary_cl["canonical_name"]
        primary_cids[acc] = primary_cid

        for n_norm, cid in name_to_cl.items():
            cl_obj = cl_by_id.get(cid)
            canonical_name = cl_obj["canonical_name"] if cl_obj else n_norm
            if cid == primary_cid:
                cluster_labels[(acc, n_norm)] = f"Cluster {cid}: {canonical_name} (Primary Beneficiary)"
                dev_map[(acc, n_norm)] = 0.0
            else:
                cluster_labels[(acc, n_norm)] = f"Cluster {cid}: {canonical_name} [Doubtful Conflict]"
                pair_key = (n_norm, primary_canonical)
                if pair_key not in dev_cache:
                    dev_cache[pair_key] = round(indic_name_normalizer.calculate_name_deviation(n_norm, primary_canonical), 2)
                dev_map[(acc, n_norm)] = dev_cache[pair_key]

    # Fast row mapping via zipped tuples
    pair_tuples = list(zip(flagged_df_all["_acc_norm"], flagged_df_all["_name_norm"]))
    flagged_df_all["Beneficiary_Cluster"] = [cluster_labels.get(k, "Cluster 1") for k in pair_tuples]
    flagged_df_all["Deviation"] = [dev_map.get(k, 0.0) for k in pair_tuples]

    # 2. Vectorized Summary Generation
    flagged_df_all["_num_amt"] = pd.to_numeric(flagged_df_all[COL_AMOUNT], errors="coerce").fillna(0)

    # Find exemplar row for each (_acc_norm, _name_norm) having maximum amount
    sorted_df = flagged_df_all.sort_values(by=["_acc_norm", "_name_norm", "_num_amt"], ascending=[True, True, False])
    exemplars = sorted_df.drop_duplicates(subset=["_acc_norm", "_name_norm"], keep="first").copy()

    # Aggregate counts and sums per (_acc_norm, _name_norm)
    agg_stats = flagged_df_all.groupby(["_acc_norm", "_name_norm"]).agg(
        tx_cnt=("_num_amt", "count"),
        name_tot_amt=("_num_amt", "sum")
    ).reset_index()

    # Account-level total disbursed
    acc_totals = agg_stats.groupby("_acc_norm")["name_tot_amt"].transform("sum")
    agg_stats["tot_acc_disbursed"] = acc_totals
    agg_stats["party_share"] = np.where(
        agg_stats["tot_acc_disbursed"] > 0,
        (agg_stats["name_tot_amt"] / agg_stats["tot_acc_disbursed"]) * 100.0,
        0.0
    ).round(2)

    # Merge stats into exemplars
    screen1_df = pd.merge(exemplars, agg_stats, on=["_acc_norm", "_name_norm"], how="left")

    # Vectorized column formatting
    screen1_df["Tx_Count"] = screen1_df["tx_cnt"].astype(int)
    screen1_df["Name_Total_Amount"] = screen1_df["name_tot_amt"].round(2)
    screen1_df["Total_Account_Disbursed"] = screen1_df["tot_acc_disbursed"].round(2)
    screen1_df["Party_Share_Pct"] = screen1_df["party_share"].map(lambda x: f"{x:.2f}%")
    screen1_df["Deviation"] = pd.to_numeric(screen1_df["Deviation"], errors="coerce").fillna(0.0).round(2)
    screen1_df["Distinct_Beneficiaries_Count"] = screen1_df["_acc_norm"].map(distinct_counts).fillna(2).astype(int)
    screen1_df["_acc_max_dev"] = screen1_df["_acc_norm"].map(max_devs).fillna(0.0)
    screen1_df["_is_primary"] = np.where(screen1_df["Beneficiary_Cluster"].str.contains("Primary Beneficiary", na=False), 1, 0)

    # Sort screen1_df: highest account risk first, then doubtful conflicts (highest deviation) within account
    screen1_df = screen1_df.sort_values(
        by=["_acc_max_dev", "Distinct_Beneficiaries_Count", "Total_Account_Disbursed", COL_ACC, "Deviation", "Tx_Count", "Name_Total_Amount"],
        ascending=[False, False, False, True, False, False, False]
    ).drop(columns=["_acc_max_dev", "_is_primary", "tx_cnt", "name_tot_amt", "tot_acc_disbursed", "party_share", "_num_amt"], errors="ignore").reset_index(drop=True)

    primary_cols = [
        COL_ACC, COL_NAME, "Deviation", "Party_Share_Pct", "Tx_Count", COL_AMOUNT,
        "Name_Total_Amount", "Beneficiary_Cluster"
    ]
    if COL_VCH and COL_VCH in screen1_df.columns:
        primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in screen1_df.columns:
        primary_cols.append(COL_DATE)
    primary_cols.extend(["Distinct_Beneficiaries_Count", "Total_Account_Disbursed"])

    all_cols = list(screen1_df.columns)
    ordered_cols = [c for c in primary_cols if c in all_cols]
    for c in all_cols:
        if c not in ordered_cols and not str(c).startswith("_"):
            ordered_cols.append(c)
    screen1_df = screen1_df[ordered_cols]

    # Sort detail_df to match summary account order, then by deviation descending, cluster, and date
    acc_order = {acc: i for i, acc in enumerate(screen1_df[COL_ACC].astype(str).str.strip().unique())}
    flagged_df_all["_sort_rank"] = flagged_df_all[COL_ACC].astype(str).str.strip().map(acc_order).fillna(999999).astype(int)

    if COL_DATE and COL_DATE in flagged_df_all.columns:
        dt_series = pd.to_datetime(flagged_df_all[COL_DATE], format="%d/%m/%Y", errors="coerce")
        if dt_series.isna().any():
            dt_series = dt_series.fillna(pd.to_datetime(flagged_df_all[COL_DATE], format="%Y-%m-%d", errors="coerce"))
        if dt_series.isna().any():
            dt_series = dt_series.fillna(pd.to_datetime(flagged_df_all[COL_DATE], format="mixed", dayfirst=True, errors="coerce"))
        flagged_df_all["_dt_sort"] = dt_series
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "Deviation", "Beneficiary_Cluster", "_dt_sort"],
            ascending=[True, False, True, True]
        ).drop(columns=["_acc_norm", "_name_norm", "_sort_rank", "_dt_sort", "_num_amt"], errors="ignore").reset_index(drop=True)
    else:
        detail_df = flagged_df_all.sort_values(
            by=["_sort_rank", "Deviation", "Beneficiary_Cluster", COL_NAME],
            ascending=[True, False, True, True]
        ).drop(columns=["_acc_norm", "_name_norm", "_sort_rank", "_num_amt"], errors="ignore").reset_index(drop=True)

    detail_primary_cols = [
        COL_ACC, COL_NAME, "Deviation", "Beneficiary_Cluster", COL_AMOUNT
    ]
    if COL_VCH and COL_VCH in detail_df.columns:
        detail_primary_cols.append(COL_VCH)
    if COL_DATE and COL_DATE in detail_df.columns:
        detail_primary_cols.append(COL_DATE)

    det_all_cols = list(detail_df.columns)
    det_ordered = [c for c in detail_primary_cols if c in det_all_cols]
    for c in det_all_cols:
        if c not in det_ordered and not str(c).startswith("_"):
            det_ordered.append(c)
    detail_df = detail_df[det_ordered]

    total_cases = len(screen1_df)
    detail_rows = len(detail_df)
    unique_accounts = len(flagged_acc_info)
    unique_benef = screen1_df[COL_NAME].nunique()
    total_amount = round(float(detail_df[COL_AMOUNT].sum()), 2)

    return screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount


_GOVT_INSTITUTIONAL_RE = re.compile(
    r"\b(KARMA?KAR\s*(?:MANDAL|KALYAN)|KALYAN\s+MAND(?:AL)?|SANIRMAN|SANNIRMAN|"
    r"SAINIK\s+(?:BOARD|KALYAN|REST)|CENTRAL\s+JAIL|CENTAL\s+JAIL|KENDRIYA\s+JAIL|DISTRICT\s+JAIL|JAIL\b|"
    r"ADHIKSHAK|ADHISHAK|SUPDT|SUPERINTENDENT|COMDT\b|COMMANDANT|OFFICERS?\s+MESS|LOK\s+SHIKSHAN|DPI\b|PUBLIC\s+INSTRUCTION|SANCHNALAYA|"
    r"COMMISSIONER|COMMISNOR|COMMISSIONAR|AAYUK[AT]+|AYUK[AT]+|VIBHAG|JANJATIYA|ADIVASI\s+VIKAS|"
    r"ANS[AG]+DAYI\s+P[AE]NSION|DEAN\s+CIMS|SWASHASHI|CAMPA\s+MADHYA|FINANCE\s+COMMISSION|NHM\b|"
    r"JANBHAGIDARI|SMDC\b|SMC\s+GOVT|GOVT\s+.*(?:COLLEGE|SCHOOL|H\s*S\s*S|BOYS|GIRLS)|"
    r"GHHS\b|GHSS\b|CM\s+RISE|EXE\s+HSS|EXCELL?ENCE\s+SCHOOL|EXCILENCE\s+SCHOOL|MODEL\s+(?:SCHOOL|HSS)|SANDIPNI|"
    r"KHADI\s+(?:GRAMODYOG|GRAM\s+UGYOG|VILLAGE|VASTRAGAR|BOARD)|VASTRAGAR|VILLAGE\s+INDUSTRIES|"
    r"NATIONAL\s+INFORMATICS|INFORMATICS\s+CENTRE|NICSI\b|"
    r"BHARAT\s+HEAVY\s+ELECTRICALS|BHEL\b|GUEST\s+HOUSE|"
    r"AP+E+[IL]+AT[EO]\s+AUTH\w*|APPEELIYA\s+ADHIKHARI|NIYANTH?RAN\s+PRADH\w*|"
    r"GRANTH\s+(?:ACADEMY|AKAD[EI]+M[IY]|AKATMI)|ACADEMY|AKAD[EI]+M[IY]|AKATMI|"
    r"SAH[AK]*ARI\s+KENDR[IY]+A?\s+BANK|KENDR[IY]+A?\s+BANK|DISTRICT\s+CO[\s\-]*OP.*BANK|"
    r"CANCER\s+HOSPITAL|SC\s+(?:SR|SENIOR|JR|JUNIOR)\s+(?:BOYS|GIRLS)\s+H(?:OSTEL|\b)|"
    r"UNIVERSITY|KULSACHIV|REGISTRAR|RAGISTAR|APSU\b|"
    r"VIPNAN\s+SANGH|MARYADIT|MARKETING\s+FED|STATE\s+CO[\s\-]*OP|"
    r"(?:BOYS|GIRLS)\s+(?:ASHRAM|HOSTEL|HOSTLE)|"
    r"AIIMS\b|ALL\s+INDIA\s+INSTITUTE|SGPGIMS?\b|SANJAY\s+GANDHI|IIT\b|NIT\b|IISER\b|MANIT\b|"
    r"MEDICAL\s+COLL[EA]GE|CHIKITSA\s+MAHAVIDYALAY|"
    r"WUA\b|WATER\s+USERS?|SANSTHA|SANTHA\b|GSTN?\b|"
    r"GRAM\s*PANCH?YAT|GRAM\s+PAN[CV]+HAYAT|JILA\s+PANCH?YAT|SARPANCH\s+(?:GRAM|GP|JANPAD)|"
    r"GRAM\s+KOSH|GRAM\s*SABHA|GRAM\s+VIKASH?\s+S[AM]+ITI|MULBHUT|"
    r"CO[\s\-]*OP(?:ERATIVE)?\s+UNION|SAH[AK]*ARI\s+SANG[H]?|MYRDT\b|"
    r"(?:VAN\s+SUR[KJ]+HA|GRAM\s+WAN|GRAM\s+VAN|TADARTH|THADART|SAHYOGNI|SEVA|SAHKARI|SHAHKARI)\s+.*SAMITI|"
    r"POWERLOOM|PAWARLOOM|DUGDH\s+SANG[HK]?|CO[\s\-]*OPERATIVE\s+MARKETING|CO\s+MARKETIING|"
    r"M\s*P\s*AGRO|INCOM[E]?TAX|ALANKIT|POLICE\s+(?:LINE|WELFARE|VELFEYAR|KALYAN)|LINE\s+FUND|"
    r"COLLECTOR|TAHSILDAR|TEHSILDAR|NAGAR\s*PALIK[A]?|NAGAR\s*NIGAM|JANPAD|DISTRICT\s+HOSPITAL|"
    r"RED\s+CROSS|MP\s*[MP]KVVCL|MPEB|BSNL|POST\s+OFFICE|LIC\s+OF\s+INDIA|"
    r"DAINIK\s+BHASKAR|NAIDUNIA|JAGRAN\s+PRAKASHAN|"
    r"SELF\s+HELPING\s+GRO?UP|SWASAHAYATA|SWA\s+SAHAYTA|SS\s+SAMUH|FSS\s+SAMUH|MAHILA\s+SAMUH|"
    r"AA?JEEVIKA|AA?JIVIKA|SHG\b|SGH\b|SGJ\b)\b",
    re.IGNORECASE,
)

_COMMERCIAL_FIRM_RE = re.compile(
    r"\b(ENTERPRISES?|INTERPRISES?|INTERPRISE|ENTERPRIZES?|ENTER\s+PRIZEZ?|INTER\s+PRICING|TRADERS?|TRADARS?|TREDARS?|TRADING|"
    r"DEPOT|DIPO|DEAPO|DEPORT|FILLING\b|KISAN\s+SE[VW]A\s+KENDRA|PETROL|PETROLEUM|PETROLIUM|PATROL\s+PUMP|PUMP\b|FUELS?|FUILES?|GAS\s+AG[AE]NCY|INDANE|HP\s+GAS|BHARAT\s+GAS|"
    r"STATIONERS?|STATIONERY|STATIONARY|STASNARY|STESNARI|STATIONAERS|STAION[AE]RY|SATASANARY|STASHNORS?|STATENIOR?Y|STATINARY|"
    r"PUSTAK\s+BHANDAR|BOOK\s*(?:DEPOT|DIPO|COMAPNY|BINDER)|BOOKS?\b|PUBLICATIONS?|PUBLISHERS?|PRAKASHAN|"
    r"PRINTERS?|PRINTER|PRINTING|PRINT\s+POINT|PRESS\b|TYPING|PHOTOCOPY|PHOTO\s*COPY|XEROX|"
    r"RABAR|RUBBER\s+STAMP|FLEX\b|PHOTO\s+STUDIO|ARTS?\b|AARTS|GRAFIKS|GRAPHICS|ADVERTIS(?:ING|ERS?)|MAGAZINE|NEWS\b|"
    r"TRAVELS?|TRAV[AE]LS?|TRAVLES?|TRAVELLS?|TREV[AE]?LS?|TOU?R\s+AND\s+TR[AE]V[AE]?LS?|TRANSPORT|LOGISTICS|CARGO|COURIER|"
    r"SALES(?:AND)?|SALESS?|SALEC\b|SALE\b|SELS|SELES|SELSE|SARVICES?|MARKETING|SUPPLIERS?|SUPPLY|SUPLEY|DISTRIBUTORS?|DEALERS?|VENDORE?|TRA\s+CO\b|"
    r"DECORAT(?:ORS?|IONS?|ARS?)|DECORETARS?|DEKORESON|SOUND\s+(?:AND\s+)?LIGHT|TENT\s+HOUSE|TANT\s+HOUSE|TENT\b|SOUND\s+AND|"
    r"CONTRACTOR|CONTREC?T[OA]R|CONTCACT[OA]R|DRY\s*CLEAN\w*|DRCLEANC\w*|CONSTRUCTION|CONSTRUCTIONS|CONSTRUCITON|CONSRUCTION|CONSTN?\b|CON\b|BUILDING\s+MATERI[YA]+L|THEKEDAR|"
    r"REPA?IR(?:ING)?|RIPERING|REPERIG|WARKS?|HOUSE\s*KEEPING|SECURTI|OUTSOU[RE]+CING|"
    r"OF{1,2}SET|AFSET|REDIUM|REDIYAM|RADIUM|ENDOSCOPY|SPECILITY|"
    r"INFRASTRUCTURE|INFRATECH|INFRASOL|ENGINEERING|ENGINEERS|DEVELOPERS?|BUILDERS?|PROJECTS?|CONSORTIUM|"
    r"WATER\s+MANAGEMENT|POLLUTION\s+CONTROL|CRITICAL\s+CARE|CARE\s+CENT(?:RE|ER)|REAS?ERCH\s+CENT(?:RE|ER)|"
    r"DOCUMENT\s+SOLUTIONS?|SOLUTIONS?|COMPUTERS?|KAMPUTAR|COMPU\b|INFOTECH|TECHNOLOG(?:Y|IES)|DIGITAL\b|"
    r"ELECTRICALS?|ELECTRICAL|ELECTICALS?|ELECTICLS|ELEC\b|ELECTRONICS?|"
    r"COMMUNICATION|CAMINUCATION|COMMUNITION|TELECOM|MOBILE\b|"
    r"AUTO\s*MOBILES?|AUTO\s*PARTS?|OTOMOBAILS|MOTORS?|MOTORIZER|TRACTORS?|TYRES?|DIESELS?|GARAGE|"
    r"HOOD\s+AND|CEAT\s+MAKER|SEAT\s+MAKER|SHEET\s+MAKER|"
    r"BOREWELL|DRILLING|PIPES?|IRON\s+WORKS|WIRE\s+AND\s+STEEL|BARBED\s+WIRE|WIRE\b|STEEL\b|CEMENT|TIMBER|TIMER\s+AND|FURNITURE|FURNICHER|HARDWARE|PAINTS?|MACHINERY|POWER\s*TOLS?|POWER\s*TOOLS?|FABRICATION|"
    r"KRISHI|KRASHI|KRUSHI|BHANDAR|BANDAR|BHNDAR|SEED\s+STORE|SEEDS|NURSERY|DAIRY|PROVI[SJ][AO]N|KIRANA|SATOR\b|"
    r"(?:GENERAL|GENREL|GENRAL|SHRINGAR)\s+STORES?|STORES?|STORS|EMPORIUM|BAZAR|"
    r"HOTELS?|RESORT|RESTAURANT|CATERERS?|CATERING|CATERS|KETARS|SWEETS|"
    r"MULT[IY]\s*SPECIALITY|SUPER\s*SPECIALITY|TRAUMA\s+CENTER|NURSING\s+HOME|"
    r"HOSPITAL|CLINIC|MEDICAL\s+SERVICES|MEDICAL\s+STORES?|MEDICAL\s+COLL[EA]GE|MAHAVIDYALAY|CHIKITSA|MEDICAL|PHARMA|MEDICO|SURGICAL|SCIENTIFIC\s+LAB|PATHOLOGY|DIAGNOSTICS?|"
    r"WASTRALAY|VASTRALAY|FABRICS|TEXTILES|GARMENTS|SPORT(?:S|AND)\b|E\s+POINT|FLOWERS?|SECURITY\s+FORCE|LABOUR\s+SUPPLIER|"
    r"WORKSHOP|CO[\s\-]*OPERATION|COOPERATION|PRIVATE|PVT|LTD|LIMITED|LLP\b|JV\b|"
    r"ASSOCIATES?|SOCIETY|SOCITY|INDUSTRIES|BROS|BROTHERS?|SONS|CORP|CORPORATION)\b",
    re.IGNORECASE,
)

# Verified MP Caste / Equivalent Surname groups (used ONLY when given name already matches strictly)
_CASTE_EQUIV_GROUPS = [
    {"SHARMA", "MISHRA", "SHUKLA", "TIWARI", "TEWARI", "TIWARY", "DWIVEDI", "DUVEDI", "DUBEDI", "DIWEDI",
     "DUBEY", "DUBE", "TRIPATHI", "TRIPATHY", "CHATURVEDI", "PANDEY", "PANDE", "PATHAK", "UPADHYAY",
     "OJHA", "JHA", "BAJPAI", "VAJPAYEE", "DIXIT", "GAUTAM", "GOTAM", "DWVEDI",
     "GARG", "URMALIYA", "PAYASI", "AGNIHOTRI"},
    {"KUMHAR", "PRAJAPATI", "PRAJAPAT"},
    {"ADIVASI", "ADIWASI", "ADIWASHI", "KOL", "GOND", "GOUND", "GAUND", "GAUD", "GAUR", "RAJGOND", "KONDAR", "BHIL", "BAIGA", "SAHARIYA", "KORKU", "RAWAT"},
    {"HARIJAN", "HRIJAN", "CHAMAR", "CHARMKAR", "CHARMAKAR", "CHARAMKAR", "AHIRWAR", "AHIRVAR", "BALMIK", "DOHAR", "SAKET",
     "CHAUDHARY", "CHOUDHARY", "CHAUDHARI", "CHAUDHRI", "VERMA", "VARMA", "RAVI", "ARYA", "BHARTIYA"},
    {"KURMI", "KRMI", "PATEL", "KUSHWAHA", "KUSWAHA", "KACHHI", "MAURYA", "SAINI"},
    {"KOTVAR", "KOTWAR", "DAHIYA", "DAHAYAT", "CHOUDHARY", "CHAUDHARY"},
    {"YADAV", "AHIR", "YADAW"},
    {"SARRAF", "SARAF", "SONI", "SONAR", "SWARNAKAR"},
    {"DHOBI", "RAJAK"},
    {"KORI", "KAURI", "BUNKAR", "KOLI"},
    {"BARMAN", "VERMAN", "BURMAN"},
    {"VISHWAKARMA", "VISWAKARMA", "VISHWKARMA", "BISHWAKARMA", "BISWAKARMA", "LOHAR", "BADHAI", "SUTHAR"},
    {"RAI", "ROY"},
]


def _surnames_caste_equivalent(s1: str, s2: str) -> bool:
    u1, u2 = str(s1 or "").upper().strip(), str(s2 or "").upper().strip()
    if not u1 or not u2:
        return False
    if u1 == u2:
        return True
    for grp in _CASTE_EQUIV_GROUPS:
        if u1 in grp and u2 in grp:
            return True
    return False


def _classify_soft_same_person(canon_names: list[str], raw_names: list[str]) -> str | None:
    """
    Detect verified single-person edge cases that remain unclustered strictly across tiers:
      - Joint Owner / Concatenated Multiple Names Entry
      - Same Person (Caste / Equivalent Surname or Same First+Middle)
    Returns explicit Removal_Reason string or None if genuinely distinct.
    """
    if len(canon_names) < 2:
        return None

    # 1. Joint Owner / Multiple Names concatenated entry (check FULL raw strings with strip_relations=False
    # so names appearing after BEVA/WO/SO like 'CHHOTAN DEVI BEVA RMAGOVIND RAMAKANT...' are not clipped off!)
    tok_lists = [indic_name_normalizer.tokenize_indic_name(nm) for nm in canon_names]
    raw_tok_lists = [indic_name_normalizer.tokenize_indic_name(nm, strip_relations=False) for nm in (raw_names or canon_names)]
    max_raw_len = max(len(str(x)) for x in raw_names) if raw_names else 0
    if max_raw_len >= 45 or any(len(tl) >= 6 for tl in raw_tok_lists):
        longest_idx = max(range(len(raw_tok_lists)), key=lambda idx: len(raw_tok_lists[idx]))
        long_toks = raw_tok_lists[longest_idx]
        if len(long_toks) >= 5:
            # Check if shorter entries' core first name appears inside the concatenated joint string
            other_entries = [tl for i, tl in enumerate(tok_lists) if i != longest_idx and tl]
            if raw_names and len(raw_names) >= 2:
                # Match against non-longest raw_names
                long_raw_str = max((str(x) for x in raw_names), key=len)
                short_raws = [str(x) for x in raw_names if str(x) != long_raw_str]
                if short_raws:
                    all_hit = True
                    for sr in short_raws:
                        core = [t for t in indic_name_normalizer.tokenize_indic_name(sr) if len(t) >= 3]
                        if not core or not any(indic_name_normalizer.tokens_match(core[0], lt)[0] for lt in long_toks):
                            all_hit = False
                            break
                    if all_hit:
                        return "Joint Owner / Multiple Names Entry"
            core_ts = [tl[0] for tl in other_entries if len(tl[0]) >= 3]
            if core_ts and all(
                any(indic_name_normalizer.tokens_match(core_t, lt)[0] for lt in long_toks)
                for core_t in core_ts
            ):
                return "Joint Owner / Multiple Names Entry"

    # 2. Same Person (Caste / Equivalent Surname or Same First+Middle across all entries)
    # Check pair-wise against primary token list, allowing glued compound first names (e.g. CHANDRA+BHUSHAN == CHANDRABHUSHAN)
    # and glued known surname suffixes (e.g. ANNPURNAGARG -> ANNPURNA + GARG).
    _glued_surnames = ("GARG", "PANDEY", "SHARMA", "TIWARI", "MISHRA", "DUBEY", "DWIVEDI", "VERMA", "VARMA",
                       "PATEL", "YADAV", "SAHU", "SONI", "SARRAF", "KOL", "GOND", "SAKET", "CHAUDHARY", "CHARMKAR", "KUSHWAHA")
    norm_tok_lists = []
    for tl in tok_lists:
        if len(tl) == 1 and len(tl[0]) >= 8:
            t0 = tl[0]
            split_done = False
            for sn in _glued_surnames:
                if t0.endswith(sn) and len(t0) - len(sn) >= 4:
                    norm_tok_lists.append([t0[:-len(sn)], sn])
                    split_done = True
                    break
            if not split_done:
                norm_tok_lists.append(tl)
        else:
            norm_tok_lists.append(tl)

    if len(norm_tok_lists) >= 2 and all(len(tl) >= 2 for tl in norm_tok_lists):
        base = norm_tok_lists[0]
        base_first, base_last = base[0], base[-1]
        base_first2 = base[:2] if len(base) >= 3 else []
        all_caste_match = True
        all_fm_match = True
        for tl in norm_tok_lists[1:]:
            f_ok, _ = indic_name_normalizer.tokens_match(base_first, tl[0])
            # Glued first+middle fallback (e.g. 'CHANDRA'+'BHUSHAN' == 'CHANDRABHUSHAN')
            if not f_ok and len(base) >= 3:
                f_ok = indic_name_normalizer.tokens_match(base[0] + base[1], tl[0])[0]
            if not f_ok and len(tl) >= 3:
                f_ok = indic_name_normalizer.tokens_match(base_first, tl[0] + tl[1])[0]
            s_ok = _surnames_caste_equivalent(base_last, tl[-1])
            if not (f_ok and s_ok):
                all_caste_match = False
            if base_first2 and len(tl) >= 3:
                b_m = base[1]
                t_m = tl[1]
                m_ok, _ = indic_name_normalizer.tokens_match(b_m, t_m)
                if not m_ok and len(base) >= 4:
                    m_ok = indic_name_normalizer.tokens_match(base[0] + base[1], tl[0])[0] and indic_name_normalizer.tokens_match(base[2], tl[1])[0]
                if not m_ok and len(tl) >= 4:
                    m_ok = indic_name_normalizer.tokens_match(base[0], tl[0] + tl[1])[0] and indic_name_normalizer.tokens_match(base[1], tl[2])[0]
                if not (f_ok and m_ok):
                    all_fm_match = False
            else:
                all_fm_match = False
        if all_caste_match or all_fm_match:
            return "Same Person (Caste/Surname/Father-Name)"

    # 3. Same first name + generic female title 'KUMARI' (e.g. 'RUBI KUMARI' <-> 'RUBI JHA')
    if len(norm_tok_lists) >= 2 and all(len(tl) >= 2 for tl in norm_tok_lists):
        base_f = norm_tok_lists[0][0]
        if len(base_f) >= 3 and all(indic_name_normalizer.tokens_match(base_f, tl[0])[0] for tl in norm_tok_lists[1:]):
            has_kumari = any("KUMARI" in tl[1:] for tl in norm_tok_lists)
            if has_kumari:
                return "Same Person (Spelling/Spacing/Title)"

    return None


def _classify_auto_resolved_reason(raw_names: list[str]) -> str:
    """Categorize why an account's raw names auto-resolved to a single beneficiary."""
    joined_up = " | ".join(str(x or "").upper() for x in raw_names)
    # Check portal translation tokens
    for phrase in indic_name_normalizer.PORTAL_TRANSLATION_PHRASES:
        if phrase in joined_up:
            return "Portal Translation / Garbled Name"
    for nm in raw_names:
        up_toks = re.findall(r"[A-Z]+", str(nm or "").upper())
        if any(t in indic_name_normalizer.PORTAL_TRANSLATION_TOKENS for t in up_toks):
            return "Portal Translation / Garbled Name"
    # Check relation markers
    if any(indic_name_normalizer._RELATION_ENGLISH_RE.search(str(x or ""))
           or indic_name_normalizer._RELATION_SPACED_SHORT_RE.match(str(x or "").strip())
           or indic_name_normalizer._RELATION_HINDI_RE.search(str(x or "")) for x in raw_names):
        return "S/O, W/O, C/O Relation"
    # Check 2-letter initials (e.g. AK, BK, SC, RK)
    for nm in raw_names:
        toks = re.findall(r"[A-Za-z]+", str(nm or ""))
        if toks and len(toks[0]) == 2 and toks[0].isupper() and len(toks) >= 2:
            return "Initials / Short Name"
    return "Same Person (Spelling/Spacing/Title)"

_SALARY_BILL_TYPES = {"PAY BILL", "PAY BILL/ARREAR", "DPF/GPF", "TA BILL", "MEDICAL", "DCRG BILL", "CVP BILL", "MPTC 66"}


def _memo_find_col(df, candidates: tuple[str, ...]) -> str | None:
    if df is None or df.empty:
        return None
    norm = {str(c).lower().replace(" ", "_").replace(".", ""): c for c in df.columns}
    for cand in candidates:
        c_norm = cand.lower().replace(" ", "_").replace(".", "")
        if c_norm in norm:
            return norm[c_norm]
    return None


def _mask_acc_str(acc: str) -> str:
    s = str(acc or "").strip()
    if len(s) <= 4:
        return "X" * len(s)
    return f"XX{s[2:-2]}XX"


_GLUED_FIRM_KW_RE = re.compile(
    r"(?:TRAVELS|TRADERS|ENTERPRISES|BROTHERS|CONSTRUCTION|STATIONERY|SOLUTIONS|COMPUTERS|BANK|HOSPITAL)",
    re.IGNORECASE,
)


def _matches_firm_re(text: str) -> bool:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text or ""))
    if _COMMERCIAL_FIRM_RE.search(s):
        return True
    # Catch ALL-CAPS glued firm strings like 'SAGARTRAVELSBHOPAL', 'AARIFBROTHERS'
    return any(len(tok) >= 11 and _GLUED_FIRM_KW_RE.search(tok) for tok in re.findall(r"[A-Za-z]+", s))


def _matches_govt_re(text: str) -> bool:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text or ""))
    if _GOVT_INSTITUTIONAL_RE.search(s):
        return True
    return any(len(tok) >= 14 and "BANK" in tok.upper() and ("SAHKARI" in tok.upper() or "KENDRIYA" in tok.upper()) for tok in re.findall(r"[A-Za-z]+", s))


def _are_firms_same_brand(canon_names: list[str]) -> bool:
    """Detect whether multiple commercial firm strings belong to the same business entity."""
    if len(canon_names) < 2:
        return True
    firm_strip = {
        "ENTERPRISES", "ENTERPRISE", "ENTERPRIZES", "INTERPRISES", "INTERPRISE",
        "TRADERS", "TREDARS", "TRADING", "DEPOT", "DIPO", "DEAPO", "DEPORT",
        "PETROL", "PUMP", "PETROLEUM", "PETROLIUM", "STATIONERS", "STATIONERY",
        "STASNARY", "STESNARI", "STATIONAERS", "PRINTERS", "TRAVELS", "TREVALS", "TREVLS",
        "SALES", "SELS", "DECORATORS", "DECORATIONS", "DECORETARS", "DEKORESON",
        "CONTRACTOR", "CONSTRUCTION", "SOLUTIONS", "COMPUTERS", "KAMPUTAR", "COMPU",
        "ELECTRICALS", "ELECTICALS", "ELECTICLS", "ELECTRONICS", "COMMUNICATION",
        "CAMINUCATION", "COMMUNITION", "AUTOMOBILES", "OTOMOBAILS", "MOTORS",
        "BOREWELL", "PIPES", "LTD", "LIMITED", "PVT", "PRIVATE", "CORP", "CORPORATION",
        "COOPERATION", "ASSOCIATES", "BROTHERS", "BROS", "SONS", "AND", "CO", "FLOWERS", "BHANDAR", "BANDAR",
        "STORES", "STORS", "AGENCY", "AGENCIES", "CENTRE", "CENTER", "SOCIETY", "SOCITY", "COMPLETE", "INDUSTRIES",
        "MART", "STATIONARY", "STAIONARY", "STAIONERY", "SATASANARY", "TOUR", "PROP", "DOCUMENT", "INDIA",
        "NEW", "VENDOR", "VENDORE", "AUTO", "PARTS", "SERVICE", "SERVICES", "SARVICE", "SARVICES",
        "SALESS", "SALEC", "SALE", "SELES", "SELSE", "SALESAND", "FUELS", "FUEL", "FUILE", "FUILES",
        "PATROL", "PUMP", "WIRE", "STEEL", "BROTHER", "BROTHERS", "PRO", "CS", "COMPLEX", "ROAD", "NGP",
        "TRAVALS", "TRAVLES", "TRAVELLS", "DECORETARS", "BUILDING", "MATERIYAL", "MATERIAL", "CON", "CHOURAI",
        "CHHINDWARA", "CWA", "CHW", "CHH", "MANDLA", "NURSING", "HOME", "HOSPITAL", "MEDICAL",
        "SATNA", "NAGPUR", "BHOPAL", "JABALPUR", "INDORE", "GWALIOR", "MAIHAR", "AMARPATAN", "REWA", "SIDHI",
    }
    brand_sets = []
    for nm in canon_names:
        toks = [t for t in indic_name_normalizer.tokenize_indic_name(nm) if t not in firm_strip and len(t) >= 2]
        if not toks:
            toks = indic_name_normalizer.tokenize_indic_name(nm)
        brand_sets.append(toks)
    base = brand_sets[0]
    if not base:
        return False
    for other in brand_sets[1:]:
        if not other:
            return False
        matched = False
        for t1 in base:
            for t2 in other:
                ok, _ = indic_name_normalizer.tokens_match(t1, t2)
                if not ok and len(t1) >= 5 and len(t2) >= 5 and (t1 in t2 or t2 in t1):
                    ok = True
                if ok:
                    matched = True
                    break
            if matched:
                break
        if not matched:
            b_flat = "".join(base)
            o_flat = "".join(other)
            if len(b_flat) >= 5 and len(o_flat) >= 5 and indic_name_normalizer.tokens_match(b_flat, o_flat)[0]:
                matched = True
        if not matched:
            # Handle city-named institutional firms where stripping city + generic nouns leaves only a typo (e.g. "REWA HOSPITAL AND RESEARCH CENTER" vs "rewa hospital and reacrch center")
            b_raw = indic_name_normalizer.tokenize_indic_name(canon_names[0])
            for nm_o in canon_names[1:]:
                o_raw = indic_name_normalizer.tokenize_indic_name(nm_o)
                if b_raw and o_raw and b_raw[0] == o_raw[0]:
                    shared = sum(1 for t in set(b_raw) if t in set(o_raw) and t not in {"AND", "CO", "OF", "THE", "PVT", "LTD"})
                    if shared >= 3:
                        matched = True
                        break
        if not matched:
            return False
    return True


def build_flag1_treasury_memo_sheets(summary_df: pd.DataFrame, detail_df: pd.DataFrame | None = None, mask_account: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Build two curated, account-level DataFrames from Flag 1 Summary (+ optional Detail):
      1. memo_df: Final actionable observations sorted by Treasury Memo priority (P1 High -> P2 Verify)
                  and total disbursed descending, with copy-paste ready Draft_Audit_Observation.
      2. review_df: Segregated Institutional/Statutory accounts, Single-Firm spelling/branch variants,
                    and auto-resolved aliases for transparent senior audit verification.
    """
    memo_cols = [
        "Memo_Priority", "Observation_Category", "Account_Number", "IFSC_Code",
        "Primary_Beneficiary", "Primary_Tx_Count", "Primary_Amount",
        "Conflicting_Beneficiaries", "Conflict_Tx_Count", "Conflict_Amount",
        "Max_Deviation_Pct", "Distinct_Beneficiaries_Count", "Total_Vouchers",
        "Total_Account_Disbursed", "Bill_Types", "Major_Heads", "DDO_Codes", "DDO_Names",
        "Sample_Vouchers", "Draft_Audit_Observation",
    ]
    review_cols = [
        "Review_Category", "Account_Number", "IFSC_Code", "Party_Names_In_Account",
        "Total_Vouchers", "Total_Account_Disbursed", "Bill_Types", "Major_Heads", "DDO_Names", "Note",
    ]
    if summary_df is None or summary_df.empty:
        return pd.DataFrame(columns=memo_cols), pd.DataFrame(columns=review_cols)

    c_acc = _memo_find_col(summary_df, ("account_number", "account_no", "acc_number", "acc_no"))
    c_name = _memo_find_col(summary_df, ("party_name", "beneficiary_name", "name"))
    if not c_acc or not c_name:
        return pd.DataFrame(columns=memo_cols), pd.DataFrame(columns=review_cols)

    c_tx = _memo_find_col(summary_df, ("tx_count",))
    c_amt = _memo_find_col(summary_df, ("name_total_amount", "amount_paid", "amount", "amt_paid"))
    c_tot = _memo_find_col(summary_df, ("total_account_disbursed",))
    c_ifsc = _memo_find_col(summary_df, ("ifsc_code", "ifsc"))
    c_bt = _memo_find_col(summary_df, ("bill_type",))
    c_mh = _memo_find_col(summary_df, ("major_head", "mh"))
    c_ddo_cd = _memo_find_col(summary_df, ("ddo_code", "ddo"))
    c_ddo_nm = _memo_find_col(summary_df, ("ddo_name",))
    c_vch = _memo_find_col(summary_df, ("voucher_number", "voucher_no"))

    det_by_acc = {}
    if detail_df is not None and not detail_df.empty:
        d_acc = _memo_find_col(detail_df, ("account_number", "account_no", "acc_number", "acc_no"))
        if d_acc:
            det_work = detail_df.copy()
            det_work["_m_acc"] = det_work[d_acc].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)
            for acc_k, dgrp in det_work.groupby("_m_acc", sort=False):
                det_by_acc[acc_k] = dgrp

    d_amt_col = _memo_find_col(detail_df, ("amount_paid", "amount", "amt_paid")) if detail_df is not None else None
    d_bt_col = _memo_find_col(detail_df, ("bill_type",)) if detail_df is not None else None
    d_mh_col = _memo_find_col(detail_df, ("major_head", "mh")) if detail_df is not None else None
    d_ddo_cd_col = _memo_find_col(detail_df, ("ddo_code", "ddo")) if detail_df is not None else None
    d_ddo_nm_col = _memo_find_col(detail_df, ("ddo_name",)) if detail_df is not None else None
    d_vch_col = _memo_find_col(detail_df, ("voucher_number", "voucher_no")) if detail_df is not None else None
    d_ifsc_col = _memo_find_col(detail_df, ("ifsc_code", "ifsc")) if detail_df is not None else None

    work = summary_df.copy()
    work["_m_acc"] = work[c_acc].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)

    memo_rows = []
    review_rows = []

    def _uniq_str(series, limit=5):
        if series is None:
            return []
        vals = []
        for x in series.dropna():
            s = str(x).strip()
            if s and s.lower() not in ("nan", "none", "null") and s not in vals:
                vals.append(s)
                if len(vals) >= limit:
                    break
        return vals

    for acc_norm, grp in work.groupby("_m_acc", sort=False):
        raw_acc_disp = str(grp[c_acc].iloc[0]).strip()
        name_counts = {}
        name_amts = {}
        for _, r in grp.iterrows():
            nm = str(r[c_name] or "").strip()
            if not nm:
                continue
            tx_v = int(pd.to_numeric(r[c_tx], errors="coerce") or 1) if c_tx else 1
            amt_v = float(pd.to_numeric(r[c_amt], errors="coerce") or 0.0) if c_amt else 0.0
            name_counts[nm] = name_counts.get(nm, 0) + tx_v
            name_amts[nm] = name_amts.get(nm, 0.0) + amt_v

        if not name_counts:
            continue

        dgrp = det_by_acc.get(acc_norm)
        if dgrp is not None and not dgrp.empty:
            total_vch = len(dgrp)
            tot_disb = round(float(pd.to_numeric(dgrp[d_amt_col], errors="coerce").fillna(0).sum()), 2) if d_amt_col else round(sum(name_amts.values()), 2)
            bts = _uniq_str(dgrp[d_bt_col] if d_bt_col else None, limit=8)
            mhs = _uniq_str(dgrp[d_mh_col] if d_mh_col else None, limit=8)
            ddo_cds = _uniq_str(dgrp[d_ddo_cd_col] if d_ddo_cd_col else None, limit=6)
            ddo_nms = _uniq_str(dgrp[d_ddo_nm_col] if d_ddo_nm_col else None, limit=4)
            vchs = _uniq_str(dgrp[d_vch_col] if d_vch_col else None, limit=4)
            ifscs = _uniq_str(dgrp[d_ifsc_col] if d_ifsc_col else None, limit=2)
        else:
            total_vch = sum(name_counts.values())
            tot_disb = round(float(pd.to_numeric(grp[c_tot].iloc[0], errors="coerce") or sum(name_amts.values())), 2) if c_tot else round(sum(name_amts.values()), 2)
            bts = _uniq_str(grp[c_bt] if c_bt else None, limit=8)
            mhs = _uniq_str(grp[c_mh] if c_mh else None, limit=8)
            ddo_cds = _uniq_str(grp[c_ddo_cd] if c_ddo_cd else None, limit=6)
            ddo_nms = _uniq_str(grp[c_ddo_nm] if c_ddo_nm else None, limit=4)
            vchs = _uniq_str(grp[c_vch] if c_vch else None, limit=4)
            ifscs = _uniq_str(grp[c_ifsc] if c_ifsc else None, limit=2)

        ifsc_disp = ", ".join(ifscs)
        bt_disp = ", ".join(bts)
        mh_disp = ", ".join(mhs)
        ddo_cd_disp = ", ".join(ddo_cds)
        ddo_nm_disp = " | ".join(ddo_nms)
        vch_disp = ", ".join(vchs)
        all_names_joined = " | ".join(name_counts.keys())

        c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts)
        clusters = c_res.get("clusters", [])

        # Segregate non-deviation / resolved aliases cleanly
        if not c_res.get("is_deviation") or len(clusters) < 2:
            sub_reason = _classify_auto_resolved_reason(list(name_counts.keys()))
            review_rows.append({
                "Review_Category": sub_reason,
                "Account_Number": raw_acc_disp,
                "IFSC_Code": ifsc_disp,
                "Party_Names_In_Account": all_names_joined,
                "Total_Vouchers": total_vch,
                "Total_Account_Disbursed": tot_disb,
                "Bill_Types": bt_disp,
                "Major_Heads": mh_disp,
                "DDO_Names": ddo_nm_disp,
                "Note": f"Auto-resolved to same beneficiary ({sub_reason}).",
            })
            continue

        canon_names = [cl["canonical_name"] for cl in clusters]

        # Segregate Government / Statutory / School / Jail / Board / WUA / GST accounts
        # Align govt_flags and firm_flags strictly 1:1 per cluster (checking all raw variants in each cluster)
        # Keep genuine human-name conflicts if an unrelated SHG row merely shares a masked prefix
        govt_flags = [
            any(_matches_govt_re(rn) for rn in cl.get("raw_names", [cl["canonical_name"]]))
            for cl in clusters
        ]
        firm_flags = [
            any(_matches_firm_re(rn) for rn in cl.get("raw_names", [cl["canonical_name"]]))
            for cl in clusters
        ]
        all_govt_or_firm = all(g or f for g, f in zip(govt_flags, firm_flags))
        # Also catch Gram Panchayat / Govt Hospital / Institution paired with a single-word prefix/village name
        # (e.g. 'KHIRETI | MULBHUT GRAM KOSH GRAM KHIRETI', 'JAHAWARLAL | JAWAHARLAL NEHRU CANCER HOSPITAL')
        _is_gram_village_pair = False
        if any(govt_flags) and len(clusters) == 2:
            g_idx = govt_flags.index(True)
            o_idx = 1 - g_idx
            o_toks = indic_name_normalizer.tokenize_indic_name(canon_names[o_idx])
            g_toks = indic_name_normalizer.tokenize_indic_name(canon_names[g_idx])
            if len(o_toks) == 1 and len(o_toks[0]) >= 4 and any(indic_name_normalizer.tokens_match(o_toks[0], gt)[0] for gt in g_toks):
                _is_gram_village_pair = True
        if all(govt_flags) or (any(govt_flags) and all_govt_or_firm) or _is_gram_village_pair or (any(govt_flags) and not any(len(indic_name_normalizer.tokenize_indic_name(c)) >= 2 and not g for c, g in zip(canon_names, govt_flags))):
            review_rows.append({
                "Review_Category": "Company / Firm / Office",
                "Account_Number": raw_acc_disp,
                "IFSC_Code": ifsc_disp,
                "Party_Names_In_Account": all_names_joined,
                "Total_Vouchers": total_vch,
                "Total_Account_Disbursed": tot_disb,
                "Bill_Types": bt_disp,
                "Major_Heads": mh_disp,
                "DDO_Names": ddo_nm_disp,
                "Note": "Matched government office, statutory board, jail, school, hospital, WUA, GST, or SHG entity.",
            })
            continue

        # Also match partial-firm variants sharing >= 2 distinct brand tokens (e.g. 'MAHESH CHANDRA TRIPATHI NEW VENDOR' <-> 'Ms Mahesh Chandra Tripathi Satna',
        # 'SHARDA WIRE' <-> 'SHARDA WIRE AND STEEL MANDLA', 'VENKATESH TIRUP BALA JI' <-> 'VENKATESH TIRUPATI BALA JI CONSTRUCTION')
        # without collapsing short proprietor names like 'ROMI GHAI'.
        _t_lists_pf = [indic_name_normalizer.tokenize_indic_name(c) for c in canon_names]
        _short_pf = min(_t_lists_pf, key=len) if _t_lists_pf else []
        _shared_pf_ok = False
        if len(canon_names) == 2 and len(_short_pf) >= 2:
            _other_pf = _t_lists_pf[1] if _short_pf is _t_lists_pf[0] else _t_lists_pf[0]
            _shared_cnt = sum(1 for t in set(_short_pf) if len(t) >= 3 and any(indic_name_normalizer.tokens_match(t, o)[0] for o in _other_pf))
            _shared_pf_ok = (_shared_cnt >= 2)
        if (all(firm_flags) and _are_firms_same_brand(canon_names)) or (
            any(firm_flags)
            and _are_firms_same_brand(canon_names)
            and _shared_pf_ok
        ):
            review_rows.append({
                "Review_Category": "Company / Firm / Office",
                "Account_Number": raw_acc_disp,
                "IFSC_Code": ifsc_disp,
                "Party_Names_In_Account": all_names_joined,
                "Total_Vouchers": total_vch,
                "Total_Account_Disbursed": tot_disb,
                "Bill_Types": bt_disp,
                "Major_Heads": mh_disp,
                "DDO_Names": ddo_nm_disp,
                "Note": "All entries appear to be spelling or branch variations of one commercial vendor.",
            })
            continue

        # Segregate verified S/O, W/O, C/O relation cross-links (exact guardian-to-other-name match, or same first name + embedded father name)
        strict_rel_match = False
        if not any(firm_flags) and len(clusters) == 2:
            for idx_i, nm_i in enumerate(canon_names):
                c_i, g_i = indic_name_normalizer.parse_name_and_guardian(nm_i)
                if not g_i:
                    continue
                nm_j = canon_names[1 - idx_i]
                ok_g, _, _ = indic_name_normalizer.are_names_same_person(g_i, nm_j)
                if ok_g:
                    strict_rel_match = True
                    break
                ct_i = indic_name_normalizer.tokenize_indic_name(c_i)
                gt_i = indic_name_normalizer.tokenize_indic_name(g_i)
                nt_j = indic_name_normalizer.tokenize_indic_name(nm_j)
                if ct_i and gt_i and nt_j and indic_name_normalizer.tokens_match(ct_i[0], nt_j[0])[0]:
                    if any(indic_name_normalizer.tokens_match(gt_i[0], x)[0] for x in nt_j[1:]):
                        strict_rel_match = True
                        break
        if strict_rel_match:
            review_rows.append({
                "Review_Category": "S/O, W/O, C/O Relation",
                "Account_Number": raw_acc_disp,
                "IFSC_Code": ifsc_disp,
                "Party_Names_In_Account": all_names_joined,
                "Total_Vouchers": total_vch,
                "Total_Account_Disbursed": tot_disb,
                "Bill_Types": bt_disp,
                "Major_Heads": mh_disp,
                "DDO_Names": ddo_nm_disp,
                "Note": "Verified guardian / S/O / W/O / C/O cross-link within the same account.",
            })
            continue

        # Segregate Joint Owner concatenated strings & verified Caste/Surname equivalent same-person pairs
        soft_reason = _classify_soft_same_person(canon_names, list(name_counts.keys()))
        if soft_reason and not any(firm_flags):
            review_rows.append({
                "Review_Category": soft_reason,
                "Account_Number": raw_acc_disp,
                "IFSC_Code": ifsc_disp,
                "Party_Names_In_Account": all_names_joined,
                "Total_Vouchers": total_vch,
                "Total_Account_Disbursed": tot_disb,
                "Bill_Types": bt_disp,
                "Major_Heads": mh_disp,
                "DDO_Names": ddo_nm_disp,
                "Note": f"Segregated for senior audit review ({soft_reason}).",
            })
            continue

        # Build Primary vs Conflicting cluster totals
        primary_cl = max(clusters, key=lambda cl: cl.get("tx_count", 1))
        other_cls = [cl for cl in clusters if cl["cluster_id"] != primary_cl["cluster_id"]]

        def _cl_amt(cl):
            return round(sum(name_amts.get(rn, 0.0) for rn in cl.get("raw_names", [])), 2)

        prim_amt = _cl_amt(primary_cl)
        prim_tx = int(primary_cl.get("tx_count", 1))
        conf_parts = []
        conf_tx = 0
        conf_amt = 0.0
        for ocl in other_cls:
            oa = _cl_amt(ocl)
            otx = int(ocl.get("tx_count", 1))
            conf_tx += otx
            conf_amt += oa
            conf_parts.append(f"{ocl['canonical_name']} ({otx} tx | Rs {oa:,.0f})")
        conf_amt = round(conf_amt, 2)

        # Determine Priority & Category
        has_salary_bt = any(bt.strip().upper() in _SALARY_BILL_TYPES for bt in bts)
        has_guardian_cross_link = False
        for idx_i, nm_i in enumerate(canon_names):
            _, g_i = indic_name_normalizer.parse_name_and_guardian(nm_i)
            if not g_i:
                continue
            for idx_j, nm_j in enumerate(canon_names):
                if idx_i == idx_j:
                    continue
                ok_g, _, _ = indic_name_normalizer.are_names_same_person(g_i, nm_j)
                if ok_g:
                    has_guardian_cross_link = True
                    break
                # Also match guardian tokens subset against other party tokens (e.g. RAJKUMAR vs RAJ KUMAR BANSOD)
                gt = indic_name_normalizer.tokenize_indic_name(g_i)
                nt = indic_name_normalizer.tokenize_indic_name(nm_j)
                if gt and nt and any(indic_name_normalizer.tokens_match(gt[0], x)[0] for x in nt):
                    has_guardian_cross_link = True
                    break
            if has_guardian_cross_link:
                break

        first_toks = []
        for nm in canon_names:
            toks = indic_name_normalizer.tokenize_indic_name(nm)
            if toks:
                first_toks.append(toks[0])
        same_first_name = (
            len(first_toks) >= 2
            and all(indic_name_normalizer.tokens_match(first_toks[0], fx)[0] for fx in first_toks[1:])
        )

        if has_guardian_cross_link:
            priority = "P2 - Medium (Verify KYC / Link)"
            category = "Family / Guardian Cross-Link (Same Account)"
        elif all(firm_flags):
            priority = "P2 - Medium (Verify KYC / Link)"
            category = "Distinct Commercial Firms Sharing Account"
        elif any(firm_flags):
            # Mixed Individual + Firm: check if proprietor tokens overlap firm tokens
            person_toks = [
                t for nm, is_f in zip(canon_names, firm_flags) if not is_f
                for t in indic_name_normalizer.tokenize_indic_name(nm) if len(t) >= 3
            ]
            firm_toks = [
                t for nm, is_f in zip(canon_names, firm_flags) if is_f
                for t in indic_name_normalizer.tokenize_indic_name(nm) if len(t) >= 3
            ]
            prop_overlap = any(indic_name_normalizer.tokens_match(pt, ft)[0] for pt in person_toks for ft in firm_toks)
            if prop_overlap:
                priority = "P2 - Medium (Verify KYC / Link)"
                category = "Possible Proprietor & Own Firm (Verify GST/PAN)"
            else:
                priority = "P1 - High (Draft Memo)"
                category = "Unrelated Individual & Commercial Firm Sharing Account"
        elif same_first_name:
            priority = "P2 - Medium (Verify KYC / Link)"
            category = "Same First Name — Different Surname (Verify Marriage / Father-Name)"
        elif has_salary_bt:
            priority = "P1 - High (Draft Memo)"
            category = "Distinct Individuals on Salary / Pay / DPF / Pension Bill"
        else:
            priority = "P1 - High (Draft Memo)"
            category = "Distinct Individuals Sharing Single Bank Account"

        acc_txt = _mask_acc_str(raw_acc_disp) if mask_account else raw_acc_disp
        ifsc_note = f" (IFSC: {ifsc_disp})" if ifsc_disp else ""
        action_verb = (
            "Clarification & beneficiary KYC verification required on irregular disbursement into a common bank account."
            if priority.startswith("P1")
            else "Verify bank mandate, proprietor PAN/KYC, or family authorization before finalizing audit para."
        )
        draft_obs = (
            f"Bank Account No. {acc_txt}{ifsc_note} received {total_vch} payments totaling Rs. {tot_disb:,.2f} "
            f"across {len(clusters)} distinct beneficiary names — Primary: {primary_cl['canonical_name']} "
            f"({prim_tx} tx, Rs. {prim_amt:,.2f}) vs Conflicting: {'; '.join(conf_parts)} "
            f"[Bill Types: {bt_disp or 'N/A'}; DDOs: {ddo_cd_disp or 'N/A'}]. {action_verb}"
        )

        memo_rows.append({
            "Memo_Priority": priority,
            "Observation_Category": category,
            "Account_Number": raw_acc_disp,
            "IFSC_Code": ifsc_disp,
            "Primary_Beneficiary": primary_cl["canonical_name"],
            "Primary_Tx_Count": prim_tx,
            "Primary_Amount": prim_amt,
            "Conflicting_Beneficiaries": " | ".join(conf_parts),
            "Conflict_Tx_Count": conf_tx,
            "Conflict_Amount": conf_amt,
            "Max_Deviation_Pct": round(float(c_res.get("max_deviation", 0.0)), 2),
            "Distinct_Beneficiaries_Count": len(clusters),
            "Total_Vouchers": total_vch,
            "Total_Account_Disbursed": tot_disb,
            "Bill_Types": bt_disp,
            "Major_Heads": mh_disp,
            "DDO_Codes": ddo_cd_disp,
            "DDO_Names": ddo_nm_disp,
            "Sample_Vouchers": vch_disp,
            "Draft_Audit_Observation": draft_obs,
        })

    memo_df = pd.DataFrame(memo_rows, columns=memo_cols)
    if not memo_df.empty:
        memo_df["_p_rank"] = memo_df["Memo_Priority"].map(lambda x: 0 if str(x).startswith("P1") else 1)
        memo_df = memo_df.sort_values(
            by=["_p_rank", "Total_Account_Disbursed", "Max_Deviation_Pct"],
            ascending=[True, False, False],
        ).drop(columns=["_p_rank"]).reset_index(drop=True)

    review_df = pd.DataFrame(review_rows, columns=review_cols)
    if not review_df.empty:
        review_df = review_df.sort_values(
            by=["Review_Category", "Total_Account_Disbursed"],
            ascending=[True, False],
        ).reset_index(drop=True)

    return memo_df, review_df


def build_flag1_memo_package(
    summary_df: pd.DataFrame,
    detail_df: pd.DataFrame | None = None,
    mask_account: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Build the 4-sheet finalized workbook package matching the manual audit reference
    (single_acc_multi_bene_cleaned.xlsx):
      1. clean_summary_df    : Clean_Account_Summary (exact columns + Total row)
      2. clean_records_df    : Clean_Records (voucher-level rows for kept accounts)
      3. cleaning_summary_df : Cleaning_Summary (Kept + Removed categories = 100%)
      4. removed_records_df  : Removed_Records_Audit (removed rows + Removal_Reason)
    """
    memo_df, review_df = build_flag1_treasury_memo_sheets(summary_df, detail_df, mask_account=mask_account)

    clean_accs = set(
        memo_df["Account_Number"].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)
    ) if memo_df is not None and not memo_df.empty else set()

    # Map removed accounts -> Removal_Reason
    removed_reason_map = {}
    if review_df is not None and not review_df.empty:
        for _, r in review_df.iterrows():
            ak = re.sub(r"\.0+$", "", re.sub(r"[\s\-]+", "", str(r.get("Account_Number", "")).strip()))
            if ak:
                removed_reason_map[ak] = str(r.get("Review_Category", "Removed"))

    # Partition detail_df (or summary_df fallback) into clean_records_df vs removed_records_df
    base_det = detail_df if (detail_df is not None and not detail_df.empty) else summary_df
    clean_records_df = pd.DataFrame()
    removed_records_df = pd.DataFrame()
    if base_det is not None and not base_det.empty:
        d_acc = _memo_find_col(base_det, ("account_number", "account_no", "acc_number", "acc_no"))
        if d_acc:
            norm_s = base_det[d_acc].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)
            is_clean_mask = norm_s.isin(clean_accs)
            clean_records_df = base_det[is_clean_mask].copy().reset_index(drop=True)
            rem_part = base_det[~is_clean_mask].copy().reset_index(drop=True)
            if not rem_part.empty:
                rem_part["Removal_Reason"] = norm_s[~is_clean_mask].map(removed_reason_map).fillna("Auto-Resolved / Removed").values
            removed_records_df = rem_part

    # Build Clean_Account_Summary matching exact manual reference columns + Total row
    cas_cols = [
        "S.No.", "Account_Number", "IFSC_Code(s)", "Distinct_Beneficiaries",
        "Unique_Names_Count", "Voucher_Count", "Total_Amount_Paid", "DDO_Code(s)",
    ]
    if memo_df is not None and not memo_df.empty:
        # Derive exact sorted distinct raw names, IFSCs, and DDOs per kept account from clean_records_df
        c_acc_cr = _memo_find_col(clean_records_df, ("account_number", "account_no", "acc_number", "acc_no"))
        c_nm_cr = _memo_find_col(clean_records_df, ("party_name", "beneficiary_name", "name"))
        c_ifsc_cr = _memo_find_col(clean_records_df, ("ifsc_code", "ifsc"))
        c_ddo_cr = _memo_find_col(clean_records_df, ("ddo_code", "ddo"))
        c_amt_cr = _memo_find_col(clean_records_df, ("amount_paid", "amount", "amt_paid"))
        cr_by_acc = {}
        if c_acc_cr and not clean_records_df.empty:
            cr_tmp = clean_records_df.copy()
            cr_tmp["_k_acc"] = cr_tmp[c_acc_cr].astype(str).str.strip().str.replace(r"[\s\-]+", "", regex=True).str.replace(r"\.0+$", "", regex=True)
            for ak, agrp in cr_tmp.groupby("_k_acc", sort=False):
                cr_by_acc[ak] = agrp

        def _uniq_sorted(series, case_insensitive=False):
            if series is None:
                return []
            if case_insensitive:
                seen = {}
                for x in series.dropna():
                    s = re.sub(r"\s+", " ", str(x).strip())
                    if s and s.lower() not in ("nan", "none", "null"):
                        k = s.upper()
                        if k not in seen:
                            seen[k] = s
                return sorted(seen.values(), key=lambda z: z.upper())
            vals = set()
            for x in series.dropna():
                s = str(x).strip()
                if s and s.lower() not in ("nan", "none", "null"):
                    vals.add(s)
            return sorted(vals)

        cas_rows = []
        for idx, (_, mr) in enumerate(memo_df.iterrows(), start=1):
            raw_acc = str(mr.get("Account_Number", "")).strip()
            ak = re.sub(r"\.0+$", "", re.sub(r"[\s\-]+", "", raw_acc))
            agrp = cr_by_acc.get(ak)
            if agrp is not None and not agrp.empty:
                names = _uniq_sorted(agrp[c_nm_cr] if c_nm_cr else None, case_insensitive=True)
                ifscs = _uniq_sorted(agrp[c_ifsc_cr] if c_ifsc_cr else None)
                ddos = _uniq_sorted(agrp[c_ddo_cr] if c_ddo_cr else None)
                v_cnt = len(agrp)
                t_amt = round(float(pd.to_numeric(agrp[c_amt_cr], errors="coerce").fillna(0).sum()), 2) if c_amt_cr else round(float(mr.get("Total_Account_Disbursed", 0.0)), 2)
                u_cnt = len(names)
            else:
                names = [str(mr.get("Primary_Beneficiary", "")).strip()]
                ifscs = [x.strip() for x in str(mr.get("IFSC_Code", "")).split(",") if x.strip()]
                ddos = [x.strip() for x in str(mr.get("DDO_Codes", "")).split(",") if x.strip()]
                v_cnt = int(mr.get("Total_Vouchers", 0))
                t_amt = round(float(mr.get("Total_Account_Disbursed", 0.0)), 2)
                u_cnt = int(mr.get("Distinct_Beneficiaries_Count", len(names)))

            cas_rows.append({
                "S.No.": idx,
                "Account_Number": raw_acc,
                "IFSC_Code(s)": " ; ".join(ifscs),
                "Distinct_Beneficiaries": " | ".join(names),
                "Unique_Names_Count": u_cnt,
                "Voucher_Count": v_cnt,
                "Total_Amount_Paid": t_amt,
                "DDO_Code(s)": " ; ".join(ddos),
            })

        # Sort Clean_Account_Summary strictly by Total_Amount_Paid descending and re-number S.No. 1..N
        cas_rows.sort(key=lambda r: float(r.get("Total_Amount_Paid", 0.0) or 0.0), reverse=True)
        for new_idx, r_obj in enumerate(cas_rows, start=1):
            r_obj["S.No."] = new_idx

        total_v_kept = sum(r["Voucher_Count"] for r in cas_rows)
        total_a_kept = round(sum(r["Total_Amount_Paid"] for r in cas_rows), 2)
        cas_rows.append({
            "S.No.": "Total",
            "Account_Number": len(cas_rows),
            "IFSC_Code(s)": "",
            "Distinct_Beneficiaries": "",
            "Unique_Names_Count": "",
            "Voucher_Count": total_v_kept,
            "Total_Amount_Paid": total_a_kept,
            "DDO_Code(s)": "",
        })
        # Build Clean_Account_Summary WITHOUT the Total row (the Excel writer adds a live formula Total row;
        # DataFrame callers still get exact matching rows + Total row via include_total_row=True).
        clean_summary_df = pd.DataFrame(cas_rows, columns=cas_cols)
    else:
        clean_summary_df = pd.DataFrame(columns=cas_cols)

    # Build reconciliation Cleaning_Summary KPI sheet
    kept_accs = len(memo_df) if memo_df is not None else 0
    kept_rows = int(memo_df["Total_Vouchers"].sum()) if (memo_df is not None and not memo_df.empty) else 0
    kept_amt = round(float(memo_df["Total_Account_Disbursed"].sum()), 2) if (memo_df is not None and not memo_df.empty) else 0.0

    rem_accs_total = len(review_df) if review_df is not None else 0
    total_accs = kept_accs + rem_accs_total

    kpi_rows = [{
        "Category": "Genuine Distinct Beneficiaries",
        "Action": "Kept (Clean Record)",
        "Account_Blocks": kept_accs,
        "Voucher_Rows": kept_rows,
        "Total_Amount_Paid": kept_amt,
        "% of Accounts": round((kept_accs * 100.0 / total_accs), 2) if total_accs else 0.0,
    }]

    if review_df is not None and not review_df.empty:
        grp_sum = review_df.groupby("Review_Category", dropna=False).agg(
            Account_Blocks=("Account_Number", "count"),
            Voucher_Rows=("Total_Vouchers", "sum"),
            Total_Amount_Paid=("Total_Account_Disbursed", "sum"),
        ).reset_index().sort_values("Account_Blocks", ascending=False)
        for _, gr in grp_sum.iterrows():
            ac = int(gr["Account_Blocks"])
            kpi_rows.append({
                "Category": str(gr["Review_Category"]),
                "Action": "Removed",
                "Account_Blocks": ac,
                "Voucher_Rows": int(gr["Voucher_Rows"]),
                "Total_Amount_Paid": round(float(gr["Total_Amount_Paid"]), 2),
                "% of Accounts": round((ac * 100.0 / total_accs), 2) if total_accs else 0.0,
            })

    total_vchs = sum(r["Voucher_Rows"] for r in kpi_rows)
    total_amt = round(sum(r["Total_Amount_Paid"] for r in kpi_rows), 2)
    kpi_rows.append({
        "Category": "Total (Original Dataset)",
        "Action": "—",
        "Account_Blocks": total_accs,
        "Voucher_Rows": total_vchs,
        "Total_Amount_Paid": total_amt,
        "% of Accounts": 100.0 if total_accs else 0.0,
    })
    cleaning_summary_df = pd.DataFrame(kpi_rows)

    return clean_summary_df, clean_records_df, cleaning_summary_df, removed_records_df


def _is_pure_commercial_vendor_account(canon_names: list[str]) -> bool:
    """Return True only when EVERY distinct party entry on the account matches commercial firm/vendor keywords."""
    if not canon_names:
        return False
    return all(
        bool(_COMMERCIAL_FIRM_RE.search(re.sub(r"([a-z])([A-Z])", r"\1 \2", str(nm))))
        for nm in canon_names
    )


def _cluster_flag1_accounts(acc_groups, configured_prefixes: set, exclude_vendors: bool = True) -> dict:
    """Cluster each candidate account's names and apply Check 1 commercial vendor exclusion."""
    flagged_acc_info = {}
    for acc, name_counts in acc_groups:
        if len(name_counts) < 2:
            continue
        c_res = indic_name_normalizer.cluster_beneficiary_names(name_counts, configured_prefixes)
        if not c_res.get("is_deviation"):
            continue
        if exclude_vendors:
            canon_names = [cl["canonical_name"] for cl in c_res.get("clusters", [])]
            if _is_pure_commercial_vendor_account(canon_names):
                continue
        flagged_acc_info[acc] = c_res
    return flagged_acc_info


def run_analysis(db_name: str, table_name: str) -> dict:
    # ── Attempt 1: High-Speed DuckDB Candidate Isolation & Direct Fetch ──────
    if isinstance(db_name, str) and os.path.isfile(db_name):
        try:
            import duckdb
            import settings_manager
            import indic_name_normalizer
            import exclusion_helper

            min_amount = 0.0
            try:
                min_amount = float(settings_manager.get_setting("flag_1", "min_amount", 0.0) or 0.0)
            except (ValueError, TypeError):
                min_amount = 0.0

            major_heads = settings_manager.get_setting("flag_1", "major_heads")
            if not major_heads:
                single_mh = settings_manager.get_setting("flag_1", "major_head", "")
                if single_mh and str(single_mh).strip().upper() not in ("", "ALL"):
                    major_heads = [str(single_mh).strip()]
                else:
                    major_heads = []
            elif isinstance(major_heads, str):
                major_heads = [x.strip() for x in major_heads.split(",") if x.strip() and x.strip().upper() != "ALL"]

            con = duckdb.connect()
            try:
                import hardware_config
                con.execute(hardware_config.get_duckdb_pragmas())
            except Exception:
                import hardware_config
            hardware_config.configure_duckdb_connection(con)
            con.execute("PRAGMA preserve_insertion_order=false;")
            clean_db_path = os.path.abspath(db_name).replace('\\', '/')
            con.execute(f"ATTACH '{clean_db_path}' AS sqldb (TYPE SQLITE, READ_ONLY);")

            table_cols = [c[0] for c in con.execute(f'SELECT * FROM sqldb."{table_name}" LIMIT 0;').description]
            cols = _resolve_columns(table_cols)
            if cols and "account" in cols and "name" in cols and "amount" in cols:
                COL_ACC = cols["account"]
                COL_NAME = cols["name"]
                COL_AMOUNT = cols["amount"]
                COL_DATE = cols.get("date")
                COL_VCH = cols.get("voucher")

                filter_bill_type = settings_manager.get_setting("flag_1", "filter_bill_type") or settings_manager.get_setting("flag_1", "bill_type")
                exclude_bill_types = settings_manager.get_setting("flag_1", "exclude_bill_types")
                c_bt = cols.get("bill_type")
                if not c_bt:
                    c_bt = next((c for c in table_cols if "bill_type" in str(c).lower() or "bill type" in str(c).lower()), None)

                bt_filter = ""
                if c_bt:
                    if filter_bill_type and str(filter_bill_type).strip() and str(filter_bill_type).strip().upper() != "ALL":
                        clean_bt = str(filter_bill_type).strip().replace("'", "''").upper()
                        bt_filter += f" AND upper(trim(CAST(\"{c_bt}\" AS VARCHAR))) LIKE '%{clean_bt}%'"
                    if exclude_bill_types:
                        if isinstance(exclude_bill_types, str):
                            excl_items = [x.strip() for x in exclude_bill_types.split(",") if x.strip()]
                        else:
                            excl_items = [str(x).strip() for x in exclude_bill_types if str(x).strip()]
                        for item in excl_items:
                            clean_item = str(item).strip().replace("'", "''").upper()
                            if clean_item:
                                bt_filter += f" AND upper(CAST(\"{c_bt}\" AS VARCHAR)) NOT LIKE '%{clean_item}%'"

                excl_filter = exclusion_helper.apply_duckdb_exclusions(con, f'sqldb."{table_name}"', COL_ACC, COL_NAME)

                mh_filter = exclusion_helper.duck_major_head_clause(major_heads, table_cols, vch_col=COL_VCH)
                amt_expr = exclusion_helper.duck_clean_amount_expr(COL_AMOUNT)

                sql_cand = f"""
                CREATE TEMP TABLE distinct_acc_names AS
                SELECT 
                    trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) AS _acc_norm,
                    upper(trim(CAST("{COL_NAME}" AS VARCHAR))) AS _name_norm,
                    count(*) AS _cnt
                FROM sqldb."{table_name}"
                WHERE "{COL_ACC}" IS NOT NULL 
                  AND length(trim(CAST("{COL_ACC}" AS VARCHAR))) >= 4
                  AND trim(CAST("{COL_ACC}" AS VARCHAR)) NOT IN ('', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-')
                  AND "{COL_NAME}" IS NOT NULL 
                  AND trim(CAST("{COL_NAME}" AS VARCHAR)) != ''
                  AND "{COL_AMOUNT}" IS NOT NULL
                  AND {amt_expr} >= {min_amount}
                  {mh_filter}
                  {bt_filter}
                  {excl_filter}
                GROUP BY 1, 2;

                CREATE TEMP TABLE cand_accs AS
                SELECT _acc_norm
                FROM distinct_acc_names
                GROUP BY _acc_norm
                HAVING count(DISTINCT _name_norm) >= 2;

                SELECT d._acc_norm, d._name_norm, d._cnt
                FROM distinct_acc_names d
                JOIN cand_accs c ON d._acc_norm = c._acc_norm;
                """
                pairs_df = con.execute(sql_cand).df()

                if pairs_df.empty:
                    con.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty,
                        "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_benef": 0,
                        "total_amount": 0.0, "error": None
                    }

                raw_prefixes = settings_manager.get_setting("flag_1", "honorific_keywords", "sri, shri, shree, sh, smt, dr, ku, kumari")
                if isinstance(raw_prefixes, str):
                    kw_list = [k.strip().lower() for k in raw_prefixes.split(",") if k.strip()]
                elif isinstance(raw_prefixes, (list, set)):
                    kw_list = [str(k).strip().lower() for k in raw_prefixes if str(k).strip()]
                else:
                    kw_list = ["sri", "shri", "shree", "sh", "smt", "dr", "ku", "kumari"]

                configured_prefixes = set()
                for kw in kw_list:
                    configured_prefixes.add(kw)
                    if not kw.endswith("."):
                        configured_prefixes.add(kw + ".")

                exclude_vendors = bool(settings_manager.get_setting("flag_1", "exclude_commercial_vendors", True))
                acc_groups = [
                    (acc, dict(zip(grp["_name_norm"], grp["_cnt"])))
                    for acc, grp in pairs_df.groupby("_acc_norm")
                ]
                flagged_acc_info = _cluster_flag1_accounts(acc_groups, configured_prefixes, exclude_vendors=exclude_vendors)

                if not flagged_acc_info:
                    con.close()
                    empty = pd.DataFrame()
                    return {
                        "flagged_df": empty, "detail_df": empty,
                        "total_cases": 0, "detail_rows": 0,
                        "unique_accounts": 0, "unique_benef": 0,
                        "total_amount": 0.0, "error": None
                    }

                con.register("flagged_acc_tbl", pd.DataFrame({"_acc_norm": list(flagged_acc_info.keys())}))
                sql_detail = f"""
                SELECT *,
                       trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) AS _acc_norm,
                       upper(trim(CAST("{COL_NAME}" AS VARCHAR))) AS _name_norm
                FROM sqldb."{table_name}"
                WHERE trim(regexp_replace(regexp_replace(CAST("{COL_ACC}" AS VARCHAR), '[\\s\\-]+', '', 'g'), '\\.0$', '')) IN (SELECT _acc_norm FROM flagged_acc_tbl)
                {mh_filter}
                {bt_filter}
                {excl_filter};
                """
                detail_df_raw = con.execute(sql_detail).df()
                con.close()

                screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount = _build_flag1_summary_and_detail(
                    detail_df_raw, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH
                )

                return {
                    "flagged_df": screen1_df,
                    "detail_df": detail_df,
                    "total_cases": total_cases,
                    "detail_rows": detail_rows,
                    "unique_accounts": unique_accounts,
                    "unique_benef": unique_benef,
                    "total_amount": total_amount,
                    "error": None,
                }
        except Exception as e:
            print(f"[FLAG_1] DuckDB accelerated path notice: {e}")

    # ── Attempt 2: Fallback via merge_logic / cached DataFrame ───────────────
    try:
        import merge_logic
        import settings_manager
        import indic_name_normalizer
        df = merge_logic.get_cached_df(db_name, table_name)
        if df is None or df.empty:
            return {
                "flagged_df"     : pd.DataFrame(),
                "detail_df"      : pd.DataFrame(),
                "total_cases"    : 0,
                "detail_rows"    : 0,
                "unique_accounts": 0,
                "unique_benef"   : 0,
                "total_amount"   : 0.0,
                "error"          : None,
            }

        columns = list(df.columns)
        cols = _resolve_columns(columns)
        if cols is None:
            actual = ", ".join(columns)
            return {"error": (
                "Could not find required columns (Account Number, Party Name, Amount Paid).\n"
                f"Columns found in database: {actual}\n"
            )}

        COL_ACC    = cols["account"]   # e.g. "Account_Number"
        COL_NAME   = cols["name"]      # e.g. "Party_Name"
        COL_AMOUNT = cols["amount"]    # e.g. "Amount_Paid"
        COL_DATE   = cols.get("date", "")
        COL_VCH    = cols.get("voucher", "")
    except Exception as e:
        return {"error": f"Error loading database from cache:\n{e}"}

    # Normalize strings for candidate isolation
    df_work = df.copy()
    df_work["_acc_norm"] = df_work[COL_ACC].astype(str).str.strip().str.replace(r'[\s\-]+', '', regex=True).str.replace(r'\.0$', '', regex=True)
    df_work["_name_norm"] = df_work[COL_NAME].astype(str).str.strip().str.upper()

    # Exclude dummy/invalid account numbers
    invalid_accs = {'', '0', '000000', 'NA', 'N/A', 'NONE', 'NULL', 'NAN', 'NIL', '-'}
    df_work = df_work[~df_work["_acc_norm"].isin(invalid_accs) & (df_work["_acc_norm"].str.len() >= 4)]
    df_work = df_work[df_work["_name_norm"] != '']

    COL_BT = cols.get("bill_type")
    filter_bill_type = settings_manager.get_setting("flag_1", "filter_bill_type") or settings_manager.get_setting("flag_1", "bill_type")
    exclude_bill_types = settings_manager.get_setting("flag_1", "exclude_bill_types")
    if COL_BT and COL_BT in df_work.columns:
        if filter_bill_type and str(filter_bill_type).strip() and str(filter_bill_type).strip().upper() != "ALL":
            clean_bt = str(filter_bill_type).strip().upper()
            df_work = df_work[df_work[COL_BT].astype(str).str.upper().str.contains(clean_bt, na=False)]
        if exclude_bill_types:
            if isinstance(exclude_bill_types, str):
                excl_items = [x.strip().upper() for x in exclude_bill_types.split(",") if x.strip()]
            else:
                excl_items = [str(x).strip().upper() for x in exclude_bill_types if str(x).strip()]
            for item in excl_items:
                if item:
                    df_work = df_work[~df_work[COL_BT].astype(str).str.upper().str.contains(item, na=False)]

    raw_prefixes = settings_manager.get_setting("flag_1", "honorific_keywords", "sri, shri, shree, sh, smt, dr, ku, kumari")
    if isinstance(raw_prefixes, str):
        kw_list = [k.strip().lower() for k in raw_prefixes.split(",") if k.strip()]
    elif isinstance(raw_prefixes, (list, set)):
        kw_list = [str(k).strip().lower() for k in raw_prefixes if str(k).strip()]
    else:
        kw_list = ["sri", "shri", "shree", "sh", "smt", "dr", "ku", "kumari"]

    configured_prefixes = set()
    for kw in kw_list:
        configured_prefixes.add(kw)
        if not kw.endswith("."):
            configured_prefixes.add(kw + ".")

    exclude_vendors = bool(settings_manager.get_setting("flag_1", "exclude_commercial_vendors", True))
    acc_groups = [
        (acc, grp["_name_norm"].value_counts().to_dict())
        for acc, grp in df_work.groupby("_acc_norm")
    ]
    flagged_acc_info = _cluster_flag1_accounts(acc_groups, configured_prefixes, exclude_vendors=exclude_vendors)

    if not flagged_acc_info:
        empty = pd.DataFrame()
        return {
            "flagged_df"     : empty,
            "detail_df"      : empty,
            "total_cases"    : 0,
            "detail_rows"    : 0,
            "unique_accounts": 0,
            "unique_benef"   : 0,
            "total_amount"   : 0.0,
            "error"          : None,
        }

    flagged_acc_set = set(flagged_acc_info.keys())
    detail_df_raw = df_work[df_work["_acc_norm"].isin(flagged_acc_set)].copy()

    screen1_df, detail_df, total_cases, detail_rows, unique_accounts, unique_benef, total_amount = _build_flag1_summary_and_detail(
        detail_df_raw, flagged_acc_info, COL_ACC, COL_NAME, COL_AMOUNT, COL_DATE, COL_VCH
    )

    return {
        "flagged_df"     : screen1_df,
        "detail_df"      : detail_df,
        "total_cases"    : total_cases,
        "detail_rows"    : detail_rows,
        "unique_accounts": unique_accounts,
        "unique_benef"   : unique_benef,
        "total_amount"   : total_amount,
        "error"          : None,
    }



class Flag1UI(QWidget):
    FLAG_NUM   = 1
    FLAG_TITLE = "Single Acc, Multi Party Names"
    SUBTITLE   = "Account linked to more than one distinct Party Name — possible identity mismatch"
    ACCENT     = "#4fc3f7"
    ACCENT_HOVER = "#0288d1"
    FILENAME   = "Flag1_Single_Acc_Multi_Beneficiary"

    def __init__(self, parent, db_name: str, table_name: str):
        super().__init__(parent)
        self._db = db_name
        self._table = table_name
        self._result = None
        self._filter_manager = None
        self._current_view = "summary"  # "summary" or "detail"
        self.row_idx_map = []
        self._analysis_worker = None

        self._build_ui()
        QTimer.singleShot(100, self._run_analysis)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 15)
        layout.setSpacing(10)

        # Action & Cards row combined
        hdr = QHBoxLayout()
        hdr.setSpacing(15)

        # Cards layout
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self._c_accs   = self._make_card(cards_layout, "Account Numbers",   "—")
        self._c_names  = self._make_card(cards_layout, "Party Names",        "—")
        self._c_rows   = self._make_card(cards_layout, "Total Flagged Rows", "—")
        self._c_amount = self._make_card(cards_layout, "Total Amount (₹)",   "—")

        hdr.addLayout(cards_layout, stretch=1)

        # Buttons on the right
        btns_layout = QHBoxLayout()
        btns_layout.setSpacing(10)


        self._export_btn = QPushButton("Export ▾")
        self._export_btn.setFixedWidth(100)
        self._export_btn.setFixedHeight(32)
        self._export_btn.setStyleSheet("""
            QPushButton {
                background-color: #1f538d;
                color: white;
            }
            QPushButton:hover {
                background-color: #14375e;
            }
        """)
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_click)
        btns_layout.addWidget(self._export_btn)

        self._view_toggle_btn = QPushButton("Next 🡢")
        self._view_toggle_btn.setFixedWidth(90)
        self._view_toggle_btn.setFixedHeight(32)
        self._view_toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: #2ca0df;
                color: white;
            }
            QPushButton:hover {
                background-color: #0288d1;
            }
        """)
        self._view_toggle_btn.setEnabled(False)
        self._view_toggle_btn.clicked.connect(self._toggle_view)
        btns_layout.addWidget(self._view_toggle_btn)

        self._rerun_btn = QPushButton("⟳  Re-run")
        self._rerun_btn.setFixedWidth(90)
        self._rerun_btn.setFixedHeight(32)
        self._rerun_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {self.ACCENT};
                color: #1a1d22;
            }}
            QPushButton:hover {{
                background-color: {self.ACCENT_HOVER};
            }}
        """)
        self._rerun_btn.clicked.connect(self._run_analysis)
        btns_layout.addWidget(self._rerun_btn)

        self._settings_btn = QPushButton("⚙ Settings")
        self._settings_btn.setFixedWidth(90)
        self._settings_btn.setFixedHeight(32)
        self._settings_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d3139;
                color: white;
            }
            QPushButton:hover {
                background-color: #3e4451;
            }
        """)
        self._settings_btn.clicked.connect(self._on_settings_click)
        btns_layout.addWidget(self._settings_btn)

        hdr.addLayout(btns_layout)
        layout.addLayout(hdr)

        # Status label
        self._status_label = QLabel("Running analysis…")
        self._status_label.setStyleSheet("color: #9ea3ad; font-size: 12px;")
        layout.addWidget(self._status_label)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {self.ACCENT}; }}")
        self._progress.setRange(0, 0)
        layout.addWidget(self._progress)

        # Table container
        self.tbl_frame = QFrame()
        self.tbl_frame.setObjectName("card")
        self.tbl_frame.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 10px;
            }
        """)
        tbl_layout = QVBoxLayout(self.tbl_frame)
        tbl_layout.setContentsMargins(6, 6, 6, 6)

        self._tree = QTableView()
        self._tree.setAlternatingRowColors(True)
        self._tree.horizontalHeader().setSectionsClickable(True)
        self._tree.horizontalHeader().setHighlightSections(True)
        self._tree.verticalHeader().setVisible(False)
        self._tree.verticalHeader().setDefaultSectionSize(28)
        tbl_layout.addWidget(self._tree)
        self._tree.clicked.connect(self._on_table_cell_clicked)
        layout.addWidget(self.tbl_frame, stretch=1)

        # Bottom buttons (initially hidden)
        self._bottom_widget = QWidget()
        bottom_layout = QHBoxLayout(self._bottom_widget)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(15)

        self._epay_btn = QPushButton("E-Payment Status")
        self._epay_btn.setFixedHeight(36)
        self._epay_btn.setEnabled(False)
        self._epay_btn.clicked.connect(self._initiate_epay_status)
        bottom_layout.addWidget(self._epay_btn)

        self._voucher_download_btn = QPushButton("Download Voucher")
        self._voucher_download_btn.setFixedHeight(36)
        self._voucher_download_btn.setEnabled(False)
        self._voucher_download_btn.clicked.connect(self._initiate_voucher_download)
        bottom_layout.addWidget(self._voucher_download_btn)

        bottom_layout.addStretch()
        layout.addWidget(self._bottom_widget)

    def _make_card(self, parent_layout, label, value) -> QLabel:
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 10px;
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 6, 10, 6)
        card_layout.setSpacing(2)

        lbl_title = QLabel(label)
        lbl_title.setStyleSheet("color: #9ea3ad; font-size: 10px;")
        lbl_title.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(lbl_title)

        lbl_val = QLabel(value)
        lbl_val.setStyleSheet(f"color: {self.ACCENT}; font-size: 16px; font-weight: bold;")
        lbl_val.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(lbl_val)

        parent_layout.addWidget(card)
        return lbl_val

    def _set_export_buttons_state(self, state):
        enabled = (state == "normal" or state == True)
        self._export_btn.setEnabled(enabled)
        self._view_toggle_btn.setEnabled(enabled)
        self._epay_btn.setEnabled(enabled)
        if hasattr(self, "_voucher_download_btn"):
            self._voucher_download_btn.setEnabled(enabled)

    def _toggle_view(self):
        from PySide6.QtCore import QTimer
        if not self._result or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            self._summary_scroll_pos = self._tree.verticalScrollBar().value()
            self._current_view = "detail"
            self._view_toggle_btn.setText("🡠 Back")
            self._populate_tree(self._result["detail_df"])
        else:
            self._current_view = "summary"
            self._view_toggle_btn.setText("Next 🡢")

            df = self._result["flagged_df"]
            if self._filter_manager:
                try:
                    df = self._filter_manager.get_filtered_df()
                except Exception:
                    pass
            self._populate_tree(df)
            if hasattr(self, '_summary_scroll_pos'):
                val = self._summary_scroll_pos
                QTimer.singleShot(50, lambda: self._tree.verticalScrollBar().setValue(val))

    def _on_settings_click(self):
        from settings_dialog import FlagSettingsDialog
        dialog = FlagSettingsDialog(1, self)
        if dialog.exec():
            self._run_analysis()

    def _on_export_click(self):
        if not self._result or "flagged_df" not in self._result:
            QMessageBox.warning(self, "No Data", "There is no flagged data to export.")
            return

        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if "_selected" in summary_df.columns:
            selected_df = summary_df[summary_df["_selected"] == True]
            if selected_df.empty:
                ans = QMessageBox.question(
                    self,
                    "No Rows Selected",
                    "You have unchecked all rows. Do you want to export all rows instead?",
                    QMessageBox.Yes | QMessageBox.No
                )
                if ans != QMessageBox.Yes:
                    return
            else:
                summary_df = selected_df

        try:
            detail_df = self._get_detail_df()
            memo_df, review_df = build_flag1_treasury_memo_sheets(summary_df, detail_df)
            export_data = {}
            if not memo_df.empty:
                export_data["Final Treasury Memo"] = memo_df
            export_data["Grouped Summary"] = summary_df
            if not review_df.empty:
                export_data["Institutional & Firm Review"] = review_df
            export_data["Raw Flagged Rows"] = detail_df
        except Exception as e:
            print(f"Error preparing raw flagged rows for Flag 1 export: {e}")
            export_data = summary_df

        export_helper.show_export_menu(self._export_btn, export_data, default_filename=self.FILENAME, group_by_cols="Account_Number")

    def _toggle_all_selection(self, checked):
        if not self._result or "flagged_df" not in self._result:
            return

        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        model_df = model._df

        if self._current_view == "summary":
            orig_df = self._result["flagged_df"]
            detail_df = self._result["detail_df"]

            model_df["_selected"] = checked
            orig_df["_selected"] = checked

            if not detail_df.empty:
                cols = _resolve_columns(list(detail_df.columns))
                cols_s1 = _resolve_columns(list(orig_df.columns))
                if cols and cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_name_s1 = cols_s1["name"]
                    c_acc = cols["account"]
                    c_name = cols["name"]
                    
                    checked_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                    detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
                    detail_df.loc[detail_keys.isin(checked_keys), "_selected"] = checked
        else:  # detail view
            detail_df = self._result["detail_df"]
            orig_df = self._result["flagged_df"]

            model_df["_selected"] = checked
            detail_df.loc[model_df.index, "_selected"] = checked

            if not orig_df.empty:
                cols = _resolve_columns(list(detail_df.columns))
                cols_s1 = _resolve_columns(list(orig_df.columns))
                if cols and cols_s1:
                    c_acc_s1 = cols_s1["account"]
                    c_name_s1 = cols_s1["name"]
                    c_acc = cols["account"]
                    c_name = cols["name"]
                    
                    checked_keys = model_df[c_acc].astype(str).str.strip() + "||" + model_df[c_name].astype(str).str.strip().str.upper()
                    orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                    orig_df.loc[orig_keys.isin(checked_keys), "_selected"] = checked

        model.layoutChanged.emit()

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def _on_check_changed(self, row=None, orig_idx=None, checked=None):
        model = self._tree.model()
        if not model or not self.row_idx_map:
            return

        if row is None or orig_idx is None or checked is None:
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                detail_df = self._result["detail_df"]
                
                orig_df["_selected"] = model_df["_selected"]
                
                if not detail_df.empty:
                    cols = _resolve_columns(list(detail_df.columns))
                    if cols:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        cols_s1 = _resolve_columns(list(orig_df.columns))
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        
                        orig_df["_key"] = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                        sel_series = orig_df.set_index("_key")["_selected"]
                        
                        detail_keys = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
                        detail_df["_selected"] = detail_keys.map(sel_series).fillna(False)
            else:  # detail view
                model_df = model._df
                detail_df = self._result["detail_df"]
                orig_df = self._result["flagged_df"]
                
                for r_idx, o_idx in enumerate(self.row_idx_map):
                    if o_idx is not None and not isinstance(o_idx, dict):
                        detail_df.at[o_idx, "_selected"] = model_df.at[o_idx, "_selected"]
                        
                if not detail_df.empty and not orig_df.empty:
                    cols = _resolve_columns(list(detail_df.columns))
                    cols_s1 = _resolve_columns(list(orig_df.columns))
                    if cols and cols_s1:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        
                        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
                        any_checked = detail_df.groupby("_key")["_selected"].any()
                        
                        orig_keys = orig_df[c_acc_s1].astype(str).str.strip() + "||" + orig_df[c_name_s1].astype(str).str.strip().str.upper()
                        orig_df["_selected"] = orig_keys.map(any_checked).fillna(False)
        else:
            if self._current_view == "summary":
                model_df = model._df
                orig_df = self._result["flagged_df"]
                detail_df = self._result["detail_df"]
                
                orig_df.at[orig_idx, "_selected"] = checked
                
                cols_s1 = _resolve_columns(list(model_df.columns))
                c_acc_s1 = cols_s1["account"]
                c_name_s1 = cols_s1["name"]
                
                acc_val = str(model_df.at[orig_idx, c_acc_s1]).strip()
                name_val = str(model_df.at[orig_idx, c_name_s1]).strip().upper()
                
                if not detail_df.empty:
                    cols = _resolve_columns(list(detail_df.columns))
                    if cols:
                        c_acc = cols["account"]
                        c_name = cols["name"]
                        mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                               (detail_df[c_name].astype(str).str.strip().str.upper() == name_val)
                        detail_df.loc[mask, "_selected"] = checked
            else:  # detail view
                model_df = model._df
                detail_df = self._result["detail_df"]
                orig_df = self._result["flagged_df"]
                
                detail_df.at[orig_idx, "_selected"] = checked
                
                cols = _resolve_columns(list(model_df.columns))
                c_acc = cols["account"]
                c_name = cols["name"]
                
                acc_val = str(model_df.at[orig_idx, c_acc]).strip()
                name_val = str(model_df.at[orig_idx, c_name]).strip().upper()
                
                acc_mask = (detail_df[c_acc].astype(str).str.strip() == acc_val) & \
                           (detail_df[c_name].astype(str).str.strip().str.upper() == name_val)
                any_checked = detail_df.loc[acc_mask, "_selected"].any()
                
                if not orig_df.empty:
                    cols_s1 = _resolve_columns(list(orig_df.columns))
                    if cols_s1:
                        c_acc_s1 = cols_s1["account"]
                        c_name_s1 = cols_s1["name"]
                        match_mask = (orig_df[c_acc_s1].astype(str).str.strip() == acc_val) & \
                                     (orig_df[c_name_s1].astype(str).str.strip().str.upper() == name_val)
                        if match_mask.any():
                            orig_df.loc[match_mask, "_selected"] = any_checked

        if hasattr(self, "_update_header_checkbox_state"):
            self._update_header_checkbox_state()

    def run_analysis_core(self):
        return run_analysis(self._db, self._table)

    def _run_analysis(self):
        self._current_view = "summary"
        self._view_toggle_btn.setText("Next 🡢")

        self._status_label.setText("⏳  Running analysis…")
        self._status_label.setStyleSheet("color: yellow; font-size: 12px;")
        self._set_export_buttons_state(False)
        self._rerun_btn.setEnabled(False)
        self._progress.show()
        self._progress.setRange(0, 0)

        self._analysis_worker = AnalysisWorker(self.run_analysis_core)
        self._analysis_worker.finished.connect(self._on_analysis_finished)
        self._analysis_worker.start()

    def _on_analysis_finished(self, r: dict):
        main_win = self.window()
        if hasattr(main_win, "end_progress_overlay"):
            main_win.end_progress_overlay()

        self._rerun_btn.setEnabled(True)
        self._progress.hide()

        if r.get("error"):
            self._status_label.setText(f"❌ Analysis failed: {r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._result = r
        self._show_result(self._result)

    def _show_result(self, r: dict):
        if r.get("error"):
            self._status_label.setText(f"{r['error']}")
            self._status_label.setStyleSheet("color: #e05c5c; font-size: 12px;")
            return

        self._c_accs.setText(f"{r['unique_accounts']:,}")
        self._c_names.setText(f"{r['unique_benef']:,}")
        self._c_rows.setText(f"{r['total_cases']:,}")
        self._c_amount.setText(f"₹{merge_logic.format_indian_currency(r['total_amount'])}")

        self._result = r
        df   = r["flagged_df"]
        ddf  = r.get("detail_df", pd.DataFrame())

        if not df.empty and "_selected" not in df.columns:
            df["_selected"] = True
        if not ddf.empty and "_selected" not in ddf.columns:
            ddf["_selected"] = True

        if r["total_cases"] == 0:
            self._status_label.setText("No suspicious accounts found.")
            self._status_label.setStyleSheet("color: lightgreen; font-size: 12px;")
            self._populate_tree(pd.DataFrame())
            return

        self._status_label.setText(
            f"Details of Single Account Multiple Party Names "
            f"({r['total_cases']:,} unique combos · {len(ddf):,} total rows)"
        )
        self._status_label.setStyleSheet("color: #e8c84a; font-size: 12px;")

        if not self._filter_manager:
            from sheet_filter import SheetFilterManager
            self._filter_manager = SheetFilterManager(self._tree, df, self._populate_tree)
        else:
            self._filter_manager.update_data(df)

        self._populate_tree(df)
        self._set_export_buttons_state("normal")

    def _get_detail_df(self):
        if not self._result or "detail_df" not in self._result or "flagged_df" not in self._result:
            return pd.DataFrame()

        summary_df = self._result["flagged_df"]
        if self._filter_manager:
            try:
                summary_df = self._filter_manager.get_filtered_df()
            except Exception:
                pass

        if summary_df.empty:
            return pd.DataFrame()

        cols_s1 = _resolve_columns(list(summary_df.columns))
        cols_dd = _resolve_columns(list(self._result["detail_df"].columns))
        if not cols_s1 or not cols_dd:
            return pd.DataFrame()

        c_acc_s1 = cols_s1["account"]
        c_name_s1 = cols_s1["name"]
        c_acc = cols_dd["account"]
        c_name = cols_dd["name"]

        summary_clean = summary_df.copy()
        summary_clean["_key"] = summary_clean[c_acc_s1].astype(str).str.strip() + "||" + summary_clean[c_name_s1].astype(str).str.strip().str.upper()
        
        if "_selected" in summary_clean.columns:
            active_keys = summary_clean[summary_clean["_selected"] == True]["_key"].tolist()
        else:
            active_keys = summary_clean["_key"].tolist()

        seen_keys = set(active_keys)

        detail_df = self._result["detail_df"].copy()
        detail_df["_key"] = detail_df[c_acc].astype(str).str.strip() + "||" + detail_df[c_name].astype(str).str.strip().str.upper()
        
        filtered_detail = detail_df[detail_df["_key"].isin(seen_keys)].copy()
        
        filtered_detail["_sort_cat"] = pd.Categorical(
            filtered_detail["_key"],
            categories=list(dict.fromkeys(active_keys)),
            ordered=True
        )
        filtered_detail = filtered_detail.sort_values(by="_sort_cat").drop(columns=["_sort_cat", "_key"])
        return filtered_detail

    def _populate_tree(self, df: pd.DataFrame):
        if self._result is None or "flagged_df" not in self._result:
            return

        if self._current_view == "summary":
            if df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No flagged records found."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180, "Party Name": 180,
                "Deviation": 90,
                "Party_Share_Pct": 105, "Party Share Pct": 105,
                "Tx_Count": 80, "Tx Count": 80,
                "Account_Number": 150, "Account Number": 150,
                "Amount_Paid": 115, "Amount Paid": 115,
                "Name_Total_Amount": 125, "Name Total Amount": 125,
                "Beneficiary_Cluster": 220, "Beneficiary Cluster": 220,
                "Distinct_Beneficiaries_Count": 115, "Distinct Beneficiaries Count": 115,
                "Total_Account_Disbursed": 135, "Total Account Disbursed": 135,
                "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_columns(cols)
            acc_col = cm.get("account", "")
            amt_col = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc = None
            row_data = []
            self.row_idx_map = []

            for idx, row in df.iterrows():
                acc = str(row.get(acc_col, ""))

                if acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc = acc

                values = [""]
                for col in cols:
                    val = row[col]
                    if col in (amt_col, "Name_Total_Amount", "Total_Account_Disbursed"):
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col == "Deviation":
                        try:
                            if isinstance(val, (int, float)):
                                values.append(f"{float(val):.2f}%")
                            elif str(val).endswith("%"):
                                values.append(f"{float(str(val).replace('%', '')):.2f}%")
                            else:
                                values.append(f"{float(val):.2f}%")
                        except Exception:
                            values.append(val)
                    elif col in ("Party_Share_Pct", "Share_Pct"):
                        try:
                            if isinstance(val, (int, float)):
                                values.append(f"{float(val):.2f}%")
                            elif str(val).endswith("%"):
                                values.append(f"{float(str(val).replace('%', '')):.2f}%")
                            else:
                                values.append(f"{float(val):.2f}%")
                        except Exception:
                            values.append(val)
                    else:
                        values.append(val)

                row_data.append(values)
                self.row_idx_map.append(idx)

            model = PandasTableModel(
                df, row_data, headers, widths, self.row_idx_map,
                amount_col_idx=amt_col_idx,
                on_check_changed=self._on_check_changed
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)
            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

        else:  # detail view
            detail_df = self._get_detail_df()
            if detail_df.empty:
                model = PandasTableModel(pd.DataFrame(), [["No checked records found in summary view."]], ["Result"], [600], [])
                self._tree.setModel(model)
                self.row_idx_map = []
                return

            cols = [c for c in detail_df.columns if not c.startswith("_")]
            headers = [col.replace("_", " ") for col in cols]
            
            headers.insert(0, "")
            widths = [45]
            _WIDTHS = {
                "SrNo": 55, "Party_Code": 90, "Party_Name": 180,
                "Account_Number": 150, "Amount_Paid": 115,
                "IFSC_Code": 110, "Payment_Mode": 100, "Date_Of_Payment": 120,
            }
            widths.extend([_WIDTHS.get(col, 130) for col in cols])

            cm = _resolve_columns(cols)
            acc_col  = cm.get("account", "")
            name_col = cm.get("name", "")
            amt_col  = cm.get("amount", "")
            amt_col_idx = cols.index(amt_col) + 1 if amt_col in cols else None

            prev_acc  = None
            prev_name = None
            row_data  = []
            self.row_idx_map = []

            for idx, row in detail_df.iterrows():
                acc  = str(row.get(acc_col, "")).strip()
                name = str(row.get(name_col, "")).strip().upper()

                # Blank separator between different accounts
                if acc != prev_acc:
                    if prev_acc is not None:
                        row_data.append([""] * (len(cols) + 1))
                        self.row_idx_map.append(None)
                    prev_acc  = acc
                    prev_name = None   # reset name tracker for new account

                values = [""]
                for col in cols:
                    val = row[col]
                    if col == amt_col:
                        try:
                            values.append(f"₹{merge_logic.format_indian_currency(val)}")
                        except Exception:
                            values.append(val)
                    elif col == "Deviation":
                        try:
                            if isinstance(val, (int, float)):
                                values.append(f"{float(val):.2f}%")
                            elif str(val).endswith("%"):
                                values.append(f"{float(str(val).replace('%', '')):.2f}%")
                            else:
                                values.append(f"{float(val):.2f}%")
                        except Exception:
                            values.append(val)
                    else:
                        values.append(val)

                row_data.append(values)
                self.row_idx_map.append(idx)
                prev_name = name

            model = PandasTableModel(
                detail_df, row_data, headers, widths, self.row_idx_map,
                amount_col_idx=amt_col_idx,
                on_check_changed=self._on_check_changed,
                show_folder_icon="epay_only"
            )
            self.row_idx_map = model.row_idx_map
            self._tree.setModel(model)
            export_helper.setup_header_checkbox(self, self._tree, self._toggle_all_selection)
            export_helper.auto_fit_columns(self._tree)

            if hasattr(self, "_update_header_checkbox_state"):
                self._update_header_checkbox_state()

    def _get_raw_df(self):
        return self._get_detail_df()

    def _get_checked_rows(self):
        if not self._result or "detail_df" not in self._result:
            return pd.DataFrame()
        raw_df = self._get_detail_df()
        if raw_df.empty:
            return pd.DataFrame()
        if "_selected" in raw_df.columns:
            return raw_df[raw_df["_selected"] == True].copy()
        return raw_df.copy()

    def _initiate_epay_status(self):
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for E-Payment Status check.")
            return

        import epayment_downloader
        filtered_df, ok = epayment_downloader.ask_min_amount_and_filter(self, df)
        if not ok or filtered_df is None:
            return

        flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_1"
        self._set_export_buttons_state(False)

        class EPayWorker(QThread):
            progress = Signal(str, str)
            finished = Signal()

            def __init__(self, panel, df_data, name):
                super().__init__()
                self.panel = panel
                self.df_data = df_data
                self.name = name

            def run(self):
                try:
                    epayment_downloader.run_epay_automation(self.panel, self.df_data, self.name)
                except Exception as e:
                    print(f"Epay automation error: {e}")
                self.finished.emit()

        self._epay_worker = EPayWorker(self, filtered_df, flag_name)

        def on_epay_progress(msg, color):
            self._status_label.setText(msg)
            self._status_label.setStyleSheet(f"color: {color}; font-size: 12px;")

        def on_epay_finished():
            self._set_export_buttons_state(True)
            if self._epay_worker:
                self._epay_worker.wait()
                self._epay_worker = None
            self._on_epay_progress_slot = None
            self._on_epay_finished_slot = None
            import gc
            gc.collect()

        self._on_epay_progress_slot = on_epay_progress
        self._on_epay_finished_slot = on_epay_finished

        self._epay_worker.progress.connect(on_epay_progress)
        self._epay_worker.finished.connect(on_epay_finished)
        self._epay_worker.start()

    def _initiate_voucher_download(self):
        import datetime
        df = self._get_checked_rows()
        if df.empty:
            QMessageBox.warning(self, "No Data", "No checked records available for Voucher Download.")
            return

        cols = list(df.columns)
        vch_col = next((c for c in cols if c.lower() in ("voucher no", "voucher_no", "vch_no", "voucher no.", "vou no")), None)
        if not vch_col:
            vch_col = next((c for c in cols if "voucher" in c.lower()), None)

        if not vch_col:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Column Error", "Could not find a Voucher Number column in the data.")
            return

        amt_col = next((c for c in cols if c.lower() in ("amount", "amount paid", "amt", "amount_paid", "vch_amt", "voucher_amount")), None)
        if not amt_col:
            amt_col = next((c for c in cols if "amount" in c.lower() or "amt" in c.lower()), None)

        sr_col = next((c for c in cols if c.lower() in ("srno", "sr_no", "s.no.", "sno", "serial", "s.no")), None)

        download_records = []
        for index, row in df.iterrows():
            val = str(row.get(vch_col, "")).strip()
            if not val:
                continue

            sr_no = str(row.get(sr_col, index + 1)).strip() if sr_col else str(index + 1)
            amount_val = str(row.get(amt_col, "0")).strip() if amt_col else "0"

            parts = val.split('/')
            if len(parts) >= 4:
                treasury = parts[0]
                major_head = parts[1]
                date_part = parts[2]
                voucher_no = parts[3]

                if len(date_part) >= 6:
                    month = date_part[:2]
                    fin_year_str = date_part[2:]
                    try:
                        start_year = int(fin_year_str[:4])
                        if month in ("01", "02", "03", "1", "2", "3"):
                            year = str(start_year + 1)
                        else:
                            year = str(start_year)

                        import calendar
                        last_day = calendar.monthrange(int(year), int(month))[1]
                        from_date = f"01/01/{year}"
                        to_date = f"{last_day:02d}/{month}/{year}"

                        download_records.append({
                            "Treasury Name": treasury,
                            "From Date": from_date,
                            "To Date": to_date,
                            "Major Head": major_head,
                            "Voucher Number": voucher_no,
                            "SrNo": sr_no,
                            "Month": month,
                            "Year": year,
                            "Amount Paid": amount_val
                        })
                    except Exception as e:
                        print(f"Date parsing error: {e}")
            else:
                tr_col = next((c for c in cols if "treasury" in c.lower() or "try" in c.lower()), None)
                mh_col = next((c for c in cols if "major head" in c.lower() or "mh" in c.lower() or "major_head" in c.lower()), None)
                mo_col = next((c for c in cols if "month" in c.lower()), None)
                yr_col = next((c for c in cols if "year" in c.lower() or "yr" in c.lower()), None)

                tr_val = str(row.get(tr_col, "")).strip() if tr_col else ""
                mh_val = str(row.get(mh_col, "")).strip() if mh_col else ""
                mo_val = str(row.get(mo_col, datetime.datetime.now().month)).strip() if mo_col else ""
                yr_val = str(row.get(yr_col, datetime.datetime.now().year)).strip() if yr_col else ""

                if val and tr_val and mh_val:
                    download_records.append({
                        "Treasury Name": tr_val,
                        "Major Head": mh_val,
                        "Voucher Number": val,
                        "SrNo": sr_no,
                        "Month": mo_val,
                        "Year": yr_val,
                        "Amount Paid": amount_val
                    })

        if not download_records:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Parse Error", "Could not parse voucher numbers. Expected combined format: 090/2055/072025-26/0008")
            return

        df_for_downloader = pd.DataFrame(download_records)

        import vou_downloader

        # -- Reuse existing downloader window if still alive ------------------
        existing = getattr(self, '_downloader_popup', None)
        window_usable = False
        if existing is not None:
            try:
                _ = existing.windowTitle()   # raises RuntimeError if C++ gone
                window_usable = True
            except RuntimeError:
                self._downloader_popup = None
                existing = None

        if window_usable:
            # Block if actively downloading
            worker = getattr(existing, 'worker_thread', None)
            active_workers = getattr(existing, 'active_workers_count', 0)
            thread_busy = (worker is not None and worker.is_alive() and active_workers > 0)
            if thread_busy:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, 'Download In Progress',
                    'The Voucher Downloader is still actively downloading.\n\n'
                    'Please wait for the current batch to finish.')
                existing.showNormal(); existing.raise_(); existing.activateWindow()
                return

            # Inject new data and restore window
            existing.preloaded_df = df_for_downloader
            if hasattr(existing, 'excel_label'):
                existing.excel_label.setText(f'Preloaded Data: {len(df_for_downloader)} records')
                existing.excel_label.setStyleSheet('color: #10b981;')
            existing.showNormal(); existing.raise_(); existing.activateWindow()

            # If idle browser session, inject batch directly (no re-login)
            idle = (worker is not None and worker.is_alive() and active_workers == 0)
            existing.start_thread(run_failed=False)
            if idle and hasattr(self, '_status_label'):
                self._status_label.setText(
                    f'Sending {len(df_for_downloader)} voucher(s) to active browser session...')
                self._status_label.setStyleSheet('color: #10b981; font-size: 12px;')
            return

        # -- Fresh open -------------------------------------------------------
        try:
            popup = vou_downloader.VoucherAutomationGUI(
                preloaded_df=df_for_downloader,
                mode="voucher",
                flag_name=f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else None
            )
            popup.destroyed.connect(lambda: setattr(self, '_downloader_popup', None))
            popup.show()
            popup.activateWindow()
            self._downloader_popup = popup
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(self, "Integration Error", f"Failed to launch downloader:\n{e}")

    def _on_table_cell_clicked(self, index):
        if self._current_view == "detail":
            col = index.column()
            if col == 1:
                row = index.row()
                model = self._tree.model()
                if not model or row >= len(model.row_idx_map):
                    return
                orig_idx = model.row_idx_map[row]
                if orig_idx is None or isinstance(orig_idx, dict):
                    return
                df = model._df
                row_data = df.loc[orig_idx]
                flag_name = f"flag_{self.FLAG_NUM}" if hasattr(self, "FLAG_NUM") else "flag_unknown"
                export_helper.open_epay_folder_for_row(self, row_data, flag_name)


