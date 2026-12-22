"""
services/treasury_helper.py - Centralized MP Treasury Normalization & Isolation Helper
Ensures strict multi-treasury isolation and accurate folder directory resolution across
TI Studio Pro services and POL Analyser.
"""

import os
import re
from typing import Dict, List, Optional, Set, Tuple, Any

# Complete Madhya Pradesh IFMIS Treasury Code to Abbreviation Mapping
TREASURY_MAP: Dict[str, str] = {
    "BAL": "010", "BAD": "020", "BET": "030", "BHI": "040", "BPL": "050",
    "VIN": "051", "VAL": "052", "CTB": "054", "CHA": "060", "CHI": "070",
    "DAM": "080", "DAT": "090", "DEW": "100", "DHA": "110", "DIN": "120",
    "GUN": "130", "GWL": "140", "MML": "141", "HAR": "150", "HOS": "160",
    "IND": "170", "INC": "171", "JBP": "180", "JBC": "181", "JHA": "190",
    "KAT": "200", "KHA": "210", "KAR": "220", "MAN": "230", "MND": "240",
    "MOR": "250", "NAR": "260", "NEE": "270", "PAN": "280", "RIS": "290",
    "RAJ": "300", "RAT": "310", "REW": "320", "SAG": "330", "SAT": "340",
    "SEH": "350", "SEO": "360", "SHA": "370", "SAJ": "380", "SHI": "390",
    "SHE": "400", "SID": "410", "TIK": "420", "UJJ": "430", "UMA": "440",
    "VID": "450", "ANU": "460", "ASH": "470", "BUR": "480", "ALI": "490",
    "SNG": "500", "AGR": "510", "NIW": "520", "ACD": "050", "MOE": "250",
}

# Detailed Treasury Name Mapping (Code -> Full Name / Common Spellings)
TREASURY_NAMES: Dict[str, List[str]] = {
    "010": ["Balaghat", "BAL"],
    "020": ["Barwani", "BAD"],
    "030": ["Betul", "BET"],
    "040": ["Bhind", "BHI"],
    "050": ["Bhopal", "BPL", "ACD", "District Treasury Office Bhopal", "Accounts Compilation Division"],
    "051": ["Vindhyachal", "VIN", "Vindhyachal Treasury"],
    "052": ["Vallabh Bhawan", "VAL", "Vallabh Bhawan Treasury Bhopal"],
    "054": ["Centre Treasury Bhopal", "CTB"],
    "060": ["Chhatarpur", "Chattarpur", "Chatarpur", "CHA"],
    "070": ["Chhindwara", "CHI"],
    "080": ["Damoh", "DAM"],
    "090": ["Datia", "DAT"],
    "100": ["Dewas", "DEW"],
    "110": ["Dhar", "DHA"],
    "120": ["Dindori", "DIN"],
    "130": ["Guna", "GUN"],
    "140": ["Gwalior", "GWL", "Gwalior Gorkhi Treasury"],
    "141": ["Motimahal", "MML", "Motimahal Gwalior"],
    "150": ["Harda", "HAR"],
    "160": ["Hoshangabad", "HOS", "Narmadapuram"],
    "170": ["Indore", "IND", "Indore District Treasury"],
    "171": ["Indore City", "INC"],
    "180": ["Jabalpur", "JBP", "Jabalpur District Treasury"],
    "181": ["Jabalpur City", "JBC"],
    "190": ["Jhabua", "JHA"],
    "200": ["Katni", "KAT"],
    "210": ["Khandwa", "Khandva", "KHA", "East Nimar"],
    "220": ["Khargone", "Khargaun", "KAR", "West Nimar"],
    "230": ["Mandla", "MAN"],
    "240": ["Mandsaur", "MND"],
    "250": ["Morena", "MOR", "MOE"],
    "260": ["Narsinghpur", "NAR"],
    "270": ["Neemuch", "NEE"],
    "280": ["Panna", "PAN"],
    "290": ["Raisen", "RIS"],
    "300": ["Rajgarh", "RAJ"],
    "310": ["Ratlam", "RAT"],
    "320": ["Rewa", "REW"],
    "330": ["Sagar", "SAG"],
    "340": ["Satna", "SAT"],
    "350": ["Sehore", "SEH"],
    "360": ["Seoni", "SEO"],
    "370": ["Shahdol", "SHA"],
    "380": ["Shajapur", "SAJ"],
    "390": ["Shivpuri", "SHI"],
    "400": ["Sheopur", "SHE"],
    "410": ["Sidhi", "SID"],
    "420": ["Tikamgarh", "TIK"],
    "430": ["Ujjain", "UJJ"],
    "440": ["Umaria", "UMA"],
    "450": ["Vidisha", "VID"],
    "460": ["Anuppur", "ANU"],
    "470": ["Ashoknagar", "ASH"],
    "480": ["Burhanpur", "BUR"],
    "490": ["Alirajpur", "ALI"],
    "500": ["Singrauli", "SNG"],
    "510": ["Agar Malwa", "AGR", "Agar"],
    "520": ["Niwari", "NIW"],
}


class TreasuryResolver:
    """
    Centralized resolver for MP IFMIS Treasury identification, alias normalization,
    and cross-district directory isolation.
    """

    _ALIAS_TO_CODE: Dict[str, str] = {}
    _CODE_TO_ALIASES: Dict[str, Set[str]] = {}

    @classmethod
    def _initialize(cls):
        if cls._ALIAS_TO_CODE:
            return

        # Build reverse lookup for abbreviations
        for abbr, code in TREASURY_MAP.items():
            code_3 = f"{int(code):03d}" if code.isdigit() else code
            cls._ALIAS_TO_CODE[abbr.lower()] = code_3
            cls._ALIAS_TO_CODE[code.lower()] = code_3
            cls._ALIAS_TO_CODE[str(int(code))] = code_3

        # Build reverse lookup for all full names and common variations
        for code, names in TREASURY_NAMES.items():
            code_3 = f"{int(code):03d}" if code.isdigit() else code
            aliases = {code_3, str(int(code_3))}
            for name in names:
                clean = re.sub(r'[^a-zA-Z0-9]', '', name).lower()
                clean_space = re.sub(r'\s+', ' ', name).strip().lower()
                aliases.add(clean)
                aliases.add(clean_space)
                cls._ALIAS_TO_CODE[clean] = code_3
                cls._ALIAS_TO_CODE[clean_space] = code_3
            cls._CODE_TO_ALIASES[code_3] = aliases

        # Add common alternative forms (e.g. Chatarpur, Chattarpur, Chhatarpur for 060)
        chatarpur_aliases = ["chatarpur", "chattarpur", "chhatarpur", "cha", "060", "60"]
        for ca in chatarpur_aliases:
            cls._ALIAS_TO_CODE[ca] = "060"
            if "060" in cls._CODE_TO_ALIASES:
                cls._CODE_TO_ALIASES["060"].add(ca)

    @classmethod
    def normalize_code(cls, value: Any) -> str:
        """
        Normalizes any treasury code, abbreviation, or name to a 3-digit canonical code
        (e.g. 'CHA' -> '060', 'Chattarpur' -> '060', '140' -> '140', 140 -> '140').
        """
        cls._initialize()
        if not value:
            return ""

        val_str = str(value).strip().lower()
        if val_str.endswith(".0"):
            val_str = val_str[:-2]

        clean_val = re.sub(r'[^a-zA-Z0-9]', '', val_str)

        # 1. Direct match in alias map
        if clean_val in cls._ALIAS_TO_CODE:
            return cls._ALIAS_TO_CODE[clean_val]
        if val_str in cls._ALIAS_TO_CODE:
            return cls._ALIAS_TO_CODE[val_str]

        # 2. If integer code (e.g. 60 -> '060', 140 -> '140')
        if clean_val.isdigit():
            c_int = int(clean_val)
            c_3 = f"{c_int:03d}"
            if c_3 in cls._CODE_TO_ALIASES:
                return c_3
            # Check 2-digit fallback
            c_short = str(c_int)
            if c_short in cls._ALIAS_TO_CODE:
                return cls._ALIAS_TO_CODE[c_short]
            return c_3

        # 3. Partial / prefix match across names (requires at least 4 characters for both)
        if len(clean_val) >= 4:
            for code, aliases in cls._CODE_TO_ALIASES.items():
                for alias in aliases:
                    if len(alias) >= 4 and (alias in clean_val or clean_val in alias):
                        return code

        return clean_val.upper()

    @classmethod
    def get_aliases(cls, value: Any) -> Set[str]:
        """
        Returns all known lowercase string aliases for the given treasury
        (e.g. for 'CHA' or 'Chatarpur' -> {'060', '60', 'cha', 'chhatarpur', 'chattarpur', 'chatarpur'}).
        """
        cls._initialize()
        code = cls.normalize_code(value)
        aliases = set()
        if code in cls._CODE_TO_ALIASES:
            aliases.update(cls._CODE_TO_ALIASES[code])
        
        raw_clean = re.sub(r'[^a-zA-Z0-9]', '', str(value or "")).lower()
        if raw_clean:
            aliases.add(raw_clean)
        if code:
            aliases.add(code.lower())
            if code.isdigit():
                aliases.add(str(int(code)))
        return aliases

    @classmethod
    def get_canonical_name(cls, value: Any) -> str:
        """
        Returns the primary display name (e.g. '060' -> 'Chhatarpur', '140' -> 'Gwalior').
        """
        cls._initialize()
        code = cls.normalize_code(value)
        if code in TREASURY_NAMES and TREASURY_NAMES[code]:
            return TREASURY_NAMES[code][0]
        return str(value or "Unknown")

    @classmethod
    def extract_treasury_from_row(cls, row_data: Any) -> Tuple[str, Set[str]]:
        """
        Extracts the canonical treasury code and aliases from row data.
        Inspects:
        1. Voucher_Number / Voucher_No (e.g. '060/2013/012025-26/0001' or 'CHA/2210/...')
        2. Treasury_Code / Treasury_Name / Treasury columns
        3. DDO_Code (first 3 digits)
        """
        cls._initialize()
        if not isinstance(row_data, dict):
            if hasattr(row_data, "to_dict"):
                try:
                    row_data = row_data.to_dict()
                except Exception:
                    row_data = {}
            else:
                row_data = {}

        cols = list(row_data.keys())
        norm_map = {str(c).lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in cols}

        # 1. Direct Treasury Columns
        for cand in ["treasurycode", "trycd", "treasurycd", "trycode", "treasury"]:
            if cand in norm_map:
                v = str(row_data.get(norm_map[cand], "")).strip()
                if v and v.lower() not in ("nan", "none", "0", ""):
                    code = cls.normalize_code(v)
                    if code:
                        return code, cls.get_aliases(code)

        for cand in ["treasuryname", "tryname", "district", "dist"]:
            if cand in norm_map:
                v = str(row_data.get(norm_map[cand], "")).strip()
                if v and v.lower() not in ("nan", "none", ""):
                    code = cls.normalize_code(v)
                    if code:
                        return code, cls.get_aliases(code)

        # 2. Extract from Voucher Number (e.g. '060/2013/012025-26/0001' or 'CHA/2210/05_2023/1234')
        # Prioritize structured voucher columns ahead of bare VOUCHER_NO so Detail View rows with both columns resolve treasury code accurately.
        vch_cols = []
        seen_vch_cols = set()
        for cand in ["vouchernumber", "vchnumber", "vouchernumbers", "vchnumbers", "voucherno", "vchno"]:
            if cand in norm_map and norm_map[cand] not in seen_vch_cols:
                vch_cols.append(norm_map[cand])
                seen_vch_cols.add(norm_map[cand])
        for c in cols:
            if c in seen_vch_cols:
                continue
            c_low = str(c).lower()
            c_norm = c_low.replace(" ", "").replace("_", "").replace(".", "").replace("-", "")
            if ("voucher" in c_low or "vch" in c_low) and not any(
                bad in c_norm for bad in ("count", "date", "status", "type", "amount", "amt", "path", "folder", "flag", "mode", "desc", "remark", "head", "month", "year")
            ):
                vch_cols.append(c)
                seen_vch_cols.add(c)

        for vch_col in vch_cols:
            vch_raw = str(row_data.get(vch_col, "")).strip()
            if not vch_raw or vch_raw.lower() in ("none", "nan", "nat"):
                continue
            if "/" in vch_raw:
                parts = vch_raw.split("/")
                if len(parts) >= 2 and parts[0].strip():
                    try_token = parts[0].strip()
                    code = cls.normalize_code(try_token)
                    if code:
                        return code, cls.get_aliases(code)
            elif "_" in vch_raw:
                parts = vch_raw.split("_")
                # Could be format: <sr>_<try_cd>_<mh>_<dt>_<vch>
                if len(parts) >= 5 and parts[1].strip():
                    code = cls.normalize_code(parts[1].strip())
                    if code:
                        return code, cls.get_aliases(code)
                elif len(parts) >= 4 and parts[0].strip():
                    code = cls.normalize_code(parts[0].strip())
                    if code:
                        return code, cls.get_aliases(code)

        # 3. DDO Code (first 3 digits in MP IFMIS typically represent the treasury code)
        ddo_col = next((norm_map[cand] for cand in ["ddocode", "ddo_code", "vlcddocd"] if cand in norm_map), None)
        if ddo_col:
            ddo_val = str(row_data.get(ddo_col, "")).strip()
            if len(ddo_val) >= 3 and ddo_val[:3].isdigit():
                code = cls.normalize_code(ddo_val[:3])
                if code in cls._CODE_TO_ALIASES:
                    return code, cls.get_aliases(code)

        return "", set()

    @classmethod
    def extract_treasury_from_folder_name(cls, folder_name: str) -> Tuple[str, Set[str]]:
        """
        Extracts treasury code from a folder name.
        Standard IFMIS downloaded folder patterns:
        - '<SrNo>_<TryCode>_<MajorHead>_<Date>_<VouNo>' (e.g. '1201284_140_2245_012025-26_0018')
        - '<SrNo>_<TryCode>_<MajorHead>_<Date>_<VouNo>_<Amount>' (e.g. '10288_060_8443_012025-26_0013')
        - '<TryCode>_<MajorHead>_<Date>_<VouNo>'
        """
        cls._initialize()
        if not folder_name:
            return "", set()

        base = os.path.basename(folder_name.rstrip("/\\"))
        parts = base.split("_")

        # Check candidate tokens in the folder name
        # If parts has >= 4 tokens:
        # Pattern 1: parts[1] is treasury code (e.g. '1201284_140_2245_...')
        if len(parts) >= 4:
            cand1 = parts[1]
            if cand1.isdigit() and len(cand1) in (2, 3):
                code = cls.normalize_code(cand1)
                if code in cls._CODE_TO_ALIASES:
                    return code, cls.get_aliases(code)
            elif cand1.upper() in TREASURY_MAP:
                code = cls.normalize_code(cand1)
                return code, cls.get_aliases(code)

            # Pattern 2: parts[0] is treasury code (e.g. '060_2245_012025-26_0018')
            cand0 = parts[0]
            if cand0.isdigit() and len(cand0) in (2, 3):
                code = cls.normalize_code(cand0)
                if code in cls._CODE_TO_ALIASES:
                    return code, cls.get_aliases(code)
            elif cand0.upper() in TREASURY_MAP:
                code = cls.normalize_code(cand0)
                return code, cls.get_aliases(code)

        # Check parent folder name (e.g. 'D:\TI STUDIO DATA\nitin\CHA\1201284_0018')
        parent_name = os.path.basename(os.path.dirname(folder_name.rstrip("/\\")))
        if parent_name:
            code = cls.normalize_code(parent_name)
            if code in cls._CODE_TO_ALIASES:
                return code, cls.get_aliases(code)

        return "", set()

    @classmethod
    def verify_folder_treasury(cls, folder_name: str, expected_code: Any) -> bool:
        """
        Verifies that a folder belongs to the expected treasury.
        Returns False if the folder belongs to a conflicting/different treasury.
        (e.g. If expected is '060' (Chatarpur), a folder with '140' (Gwalior) returns False).
        Supports a single code/name (str) or a collection of allowed codes/names (set, list, tuple).
        """
        if not expected_code:
            return True

        if isinstance(expected_code, (list, set, tuple)):
            clean_codes = {cls.normalize_code(c) for c in expected_code if c}
            clean_codes.discard("")
            if not clean_codes:
                return True
            return any(cls.verify_folder_treasury(folder_name, c) for c in clean_codes)

        canonical_expected = cls.normalize_code(expected_code)
        if not canonical_expected:
            return True

        folder_code, _ = cls.extract_treasury_from_folder_name(folder_name)
        if folder_code:
            # If the folder has an embedded treasury code, it MUST match the expected code
            return folder_code == canonical_expected

        # If the folder has no embedded code, verify parent directory path
        norm_path = folder_name.replace("\\", "/").lower()
        path_segments = [s.strip() for s in norm_path.split("/") if s.strip()]

        expected_aliases = cls.get_aliases(canonical_expected)
        has_matching_segment = any(seg in expected_aliases for seg in path_segments)

        # Check if any segment matches a DIFFERENT known treasury code
        for seg in path_segments:
            seg_code = cls.normalize_code(seg)
            if seg_code and seg_code in cls._CODE_TO_ALIASES and seg_code != canonical_expected:
                # Path belongs to a different district! (e.g. 'gwalior' when expected is '060')
                return False

        if has_matching_segment:
            return True

        return True

    @classmethod
    def is_directory_for_treasury(cls, dir_path: str, expected_code: Any) -> bool:
        """
        Checks whether a directory belongs to the expected treasury.
        Returns False if it clearly belongs to another district.
        Supports a single code/name (str) or a collection of allowed codes/names (set, list, tuple).
        """
        if not expected_code or not dir_path:
            return True

        if isinstance(expected_code, (list, set, tuple)):
            clean_codes = {cls.normalize_code(c) for c in expected_code if c}
            clean_codes.discard("")
            if not clean_codes:
                return True
            return any(cls.is_directory_for_treasury(dir_path, c) for c in clean_codes)

        canonical_expected = cls.normalize_code(expected_code)
        if not canonical_expected:
            return True

        norm_path = dir_path.replace("\\", "/").lower()
        segments = [s.strip() for s in norm_path.split("/") if s.strip()]

        # Reject if path explicitly contains another treasury's name
        ignore_segments = {"c:", "d:", "e:", "f:", "g:", "h:", "users", "desktop", "ti studio", "ti studio data", "user", "temp", "pawan_data"}
        for seg in segments:
            if seg in ignore_segments or seg.endswith(":"):
                continue
            seg_code = cls.normalize_code(seg)
            if seg_code and seg_code in cls._CODE_TO_ALIASES and seg_code != canonical_expected:
                return False

        return True
