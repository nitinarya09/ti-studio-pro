# -*- coding: utf-8 -*-
"""
Indic Devanagari to Latin Name Normalizer and Cross-Script Matcher.

Designed specifically for Indian Government Audit (Treasury/POL/Cyber Treasury).
Resolves false positive identity mismatches caused by bilingual data entry
(Hindi Devanagari vs English Latin) and clerical spelling variations.
"""

import re
from rapidfuzz import fuzz

# ─────────────────────────────────────────────────────────────────────────────
# DEVANAGARI UNICODE TABLES & PHONETIC MAPS
# ─────────────────────────────────────────────────────────────────────────────

DEV_VOWELS = {
    '\u0905': 'a', '\u0906': 'aa', '\u0907': 'i', '\u0908': 'ee',
    '\u0909': 'u', '\u090a': 'oo', '\u090b': 'ri', '\u090f': 'e',
    '\u0910': 'ai', '\u0913': 'o', '\u0914': 'au',
}

DEV_MATRAS = {
    '\u093e': 'a',   # ा
    '\u093f': 'i',   # ि
    '\u0940': 'ee',  # ी
    '\u0941': 'u',   # ु
    '\u0942': 'oo',  # ू
    '\u0943': 'ri',  # ृ
    '\u0947': 'e',   # े
    '\u0948': 'ai',  # ै
    '\u094b': 'o',   # ो
    '\u094c': 'au',  # ौ
    '\u0949': 'o',   # ॉ
    '\u0945': 'e',   # ॅ
}

DEV_CONSONANTS = {
    '\u0915': 'k', '\u0916': 'kh', '\u0917': 'g', '\u0918': 'gh', '\u0919': 'ng',
    '\u091a': 'ch', '\u091b': 'chh', '\u091c': 'j', '\u091d': 'jh', '\u091e': 'ny',
    '\u091f': 't', '\u0920': 'th', '\u0921': 'd', '\u0922': 'dh', '\u0923': 'n',
    '\u0924': 't', '\u0925': 'th', '\u0926': 'd', '\u0927': 'dh', '\u0928': 'n',
    '\u092a': 'p', '\u092b': 'ph', '\u092c': 'b', '\u092d': 'bh', '\u092e': 'm',
    '\u092f': 'y', '\u0930': 'r', '\u0932': 'l', '\u0935': 'v',
    '\u0936': 'sh', '\u0937': 'sh', '\u0938': 's', '\u0939': 'h',
    # Pre-composed nukta consonants
    '\u0958': 'q', '\u0959': 'kh', '\u095a': 'gh', '\u095b': 'z',
    '\u095c': 'r', '\u095d': 'rh', '\u095e': 'f', '\u095f': 'y',
}

HALANT = '\u094d'  # ्

# ─────────────────────────────────────────────────────────────────────────────
# HONORIFICS & BUSINESS ENTITY SUFFIXES
# ─────────────────────────────────────────────────────────────────────────────

HINDI_HONORIFICS = {
    "श्री", "श्रीमती", "श्रीमति", "सुश्री", "कुमारी", "कु", "डॉ", "डॉक्टर",
    "मेसर्स", "श्रीमान", "श्रीयुत", "स्व", "स्वर्गीय", "पं", "पंडित",
    "सरदार", "हाजी", "मौलाना"
}

ENGLISH_HONORIFICS = {
    "shri", "shree", "sri", "smt", "shrimati", "shreemati", "dr", "ku", "kumari",
    "mr", "mrs", "ms", "miss", "mis", "er", "m/s", "messrs", "mesrs", "mesers", "prof",
    "late", "sh", "shriman", "sushri", "susri", "shriyut", "sardar", "haji",
    "pt", "pandit", "maulana", "deceased"
}

BUSINESS_TERMS = {
    "traders", "tredars", "ट्रेडर्स", "enterprises", "enterprise", "enterprizes",
    "interprises", "interprise", "एंटरप्राइजेज", "इंटरप्राइजेज", "associates", "एसोसिएट्स",
    "agency", "agencies", "एजेंसी", "ltd", "limited", "लिमिटेड",
    "pvt", "private", "प्राइवेट", "प्रा", "लि", "pro", "prop", "brothers", "brother", "bros", "sons"
}

DESIGNATION_TERMS = {
    "SWEEPER", "CHOWKIDAR", "CHUKIDAR", "CHOUKIDAR", "PEON", "TEACHER", "TEACHAR", "ASTTEACHAR",
    "ADHYAPAK", "AST", "SDAO", "SIKSHAK", "PRACHARYA", "SACHIV", "EX",
    "CONSTABLE", "DRIVER", "CLERK", "GUARD", "CHAPRASI", "WATCHMAN",
    "MALI", "GARDENER", "HELPER", "SAFAIKARMI", "LINEMAN", "PATWARI",
    "SHIKSHAK", "ATITHI", "ROJGAR", "SAHAYAK", "SAHAYIKA", "KARYAKARTA",
    "ANGANWADI", "ANGWADI", "BHRATYA", "ATTENDANT", "LABOUR", "LABOR",
    "MAZDOOR", "OPERATOR", "CASHIER", "ACCOUNTANT", "STENO",
    "THEKEDAR", "MENEGER", "MANAGER", "Q"
}

# Location / branch / bank tags commonly appended at the end of MP POL payee strings
LOCATION_BRANCH_NOISE = {
    "CWA", "CHW", "CHHINDWARA", "CHHINDWRA", "CHHINDWRARA", "CHHIND",
    "BHOPAL", "JABALPUR", "JBP", "INDORE", "GWALIOR", "SEONI",
    "PANDHURNA", "PANDURNA", "CHOURAI", "HARRAI", "JUNNARDEO", "JUUARDEO",
    "AMARWARA", "DAMUA", "JAMAI", "KHARGON", "KHARGONE", "GHAZIABAD",
    "MOHGOUN", "MOHGAON", "IND", "SBI", "BOM", "BOI", "PNB", "BANK", "BRANCH",
    "NEW", "OLD", "MP"
}

# Middle filler words ignored ONLY when BOTH first name AND surname already match
MIDDLE_FILLER_TOKENS = {
    "KUMAR", "PRASAD", "PRATAP", "PRAKASH", "SINGH", "LAL", "CHAND", "CHANDRA", "DAS", "RAM",
    "NARAYAN", "SHARAN", "KISHORE", "DEV", "BABU", "DAYAL", "NATH", "SAHA", "SHAH",
    "AARA", "ARA"
}

_COMPOUND_DESIGNATIONS = {
    ("AG", "I"), ("AG", "II"), ("AG", "III"),
    ("AG", "ONE"), ("AG", "TWO"), ("AG", "THREE"),
    ("ASSISTANT", "GRADE"), ("ASSTT", "GRADE"),
    ("SAFAI", "KARMI"), ("GUEST", "FACULTY"), ("GUEST", "TEACHER"),
    ("ROJGAR", "SAHAYAK"),
}

PLACEHOLDER_TOKENS = {
    "NA", "BLANK", "NIL", "NONE", "NULL", "NOT", "APPLICABLE", "0", "00", "000", "NAN"
}

FEMALE_SUFFIX_TITLES = {"BEE", "BE", "BI", "BAI", "BEN", "DEVI"}

# Strict orthographic variants of the exact same surname (never cross-caste merging)
ORTHOGRAPHIC_SYNONYM_GROUPS = [
    {"VERMA", "VARMA", "BARMA"},
    {"AHIRWAR", "AHIRVAR"},
    {"KEWAT", "KEVATA", "KEVAT"},
    {"ADIWASI", "ADIVASI", "ADIWASHI"},
    {"KURMI", "KRMI"},
    {"VISHWAKARMA", "VISWAKARMA", "BISHWAKARMA", "BISWAKARMA"},
    {"CHAUDHARY", "CHOUDHARY", "CHOWDHARY", "CHAUDHARI", "CHOUDHARI", "CHAUDHRI"},
    {"CHARMKAR", "CHARMAKAR", "CHARAMKAR"},
    {"OMKAR", "ONKAR"},
    {"MAWASI", "MEVASI", "MEHVASI", "MAVASI"},
    {"BAIJNATH", "BADYANATH", "BAIDYANATH"},
    {"SRIVASTAVA", "SHRIVASTAVA", "SRIVASTAV", "SHRIVASTAV"},
    {"TRIPATHI", "TRIPATHY"},
    {"DWIVEDI", "DUVEDI", "DUBEDI", "DIWEDI"},
    {"DUBEY", "DUBE"},
    {"BANERJEE", "BANERJI"},
    {"MUKHERJEE", "MUKHERJI"},
    {"CHATTERJEE", "CHATTERJI"},
    {"TIWARI", "TEWARI", "TIWARY"},
    {"PANDEY", "PANDE"},
    {"CHAUHAN", "CHOUHAN"},
    {"THAKUR", "THAKOR"},
    {"AGRAWAL", "AGGARWAL", "AGARWAL"},
    {"KASHYAP", "KASHAP"},
    {"PRAJAPATI", "PRAJAPAT"},
    {"KUSHWAHA", "KUSHWAH", "KUSWAHA"},
    {"YADAV", "YADAW", "YADV"},
    {"JAISWAL", "JAYSWAL"},
    {"CHOURASIA", "CHAURASIA", "CHOURASIYA", "CHAURASIYA"},
    {"SAHA", "SHAH"},
    {"RATHOUR", "RATHORE", "RATHOR"},
    {"SIDDIQUE", "SIDDIQI", "SIDDIKI", "SIDDIQUI"},
    {"VAJPAYEE", "BAJPAI", "BAJPAYEE", "VAJPAI"},
    {"BEGUM", "BEGAM"},
    {"NIWAS", "NIVASH", "NIVAS"},
    {"BHAVNA", "BHAWNA", "BHAWANA", "BHAVANA"},
    {"GAUTAM", "GOTAM"},
    {"HARIJAN", "HRIJAN"},
    {"UIKEY", "UKEY", "UIKE"},
    {"IVNATI", "EVNATI", "EVENATI", "INWATI", "IWNATI", "EVANATI", "IEANATI", "YUVNATI"},
    {"DHURVE", "DHURWE", "DHURVEY", "DHURWEY", "DHUEVEY"},
    {"DEHARIYA", "DHERIA", "DAHERIYA"},
    {"KAVDETI", "KAWARETI", "KAVADETI", "KAWADETI"},
    {"URPACHI", "ERPACHE", "IPACHE", "IRPACHI"},
    {"GOLAIT", "GOLIET"},
    {"GIRAHARE", "GIGARE", "JIRARE", "GIRHARE"},
    {"BHALAVI", "BHALAWI", "BHALEVI"},
    {"KUMRE", "KUMARE"},
    {"SINDRAM", "SENDRAM"},
    {"PATIDAR", "PARTDAAR", "PATIDAAR"},
    {"VANANCHAL", "VANACHAL"},
    {"KUNWAL", "KUWAR", "KUNWAR"},
    {"KISAN", "KISHAN", "KISANU"},
    {"SALLAM", "SALAM"},
    {"DEPOT", "DIPO", "DEAPO", "DEPORT"},
    {"PETROLEUM", "PETROLIUM"},
    {"STATIONERS", "STATIONERY", "STASNARY", "STESNARI", "STATIONAERS"},
    {"ELECTRICALS", "ELECTICALS", "ELECTICLS"},
    {"DECORATORS", "DECORATIONS", "DECORETARS", "DEKORESON"},
    {"AUTOMOBILES", "OTOMOBAILS"},
    {"TRAVELS", "TRAVALS", "TRAVLES", "TRAVELLS", "TREVALS", "TREVLS"},
    {"COMMUNICATION", "CAMINUCATION", "COMMUNITION"},
    {"COOPERATION", "CORPORATION"},
    {"KORI", "KAURI"},
    {"BARMAN", "VERMAN", "BURMAN"},
    {"RAI", "ROY"},
    {"HIGHWAY", "HIWAY"},
    {"FUEL", "FUELS", "FUILE", "FUILES"},
    {"SALES", "SALE", "SALESS", "SALEC", "SELES", "SELSE", "SELS"},
    {"SERVICE", "SERVICES", "SARVICE", "SARVICES"},
    {"KRISHI", "KRASHI", "KRUSHI"},
]

_ORTHO_CANONICAL_MAP = {}
for _grp in ORTHOGRAPHIC_SYNONYM_GROUPS:
    _canon = sorted(_grp)[0]
    for _variant in _grp:
        _ORTHO_CANONICAL_MAP[_variant] = _canon

# Known browser/portal Hindi-to-English literal translation equivalents
PORTAL_TRANSLATION_PHRASES = {
    "EARNING LION": "KAMTA SINGH",
    "FLOWER SINGER": "PHOOL SINGH",
    "FLOWER LION": "PHOOL SINGH",
    "HAPPINESS RED": "SUKH LAL",
    "HAPPY RED": "SUKH LAL",
    "SHY RED": "SAUKHI LAL",
    "LOW LINE": "NANHE LAL",
    "CALL SKILL": "KAUSHAL",
    "WILL SEE": "BAGHEL",
    "RAJ SISTER": "RAJBHAN",
    "ROSE TEN": "GULAB DAS",
    "BASHISH STRIPE": "BANSHDHARI",
}

PORTAL_TRANSLATION_TOKENS = {
    "EARNING": "KAMTA",
    "LION": "SINGH",
    "SINGER": "SINGH",
    "FLOWER": "PHOOL",
    "ROSE": "GULAB",
    "HAPPINESS": "SUKH",
    "VICTORY": "VIJAY",
    "BORDER": "SEEMA",
    "PEACE": "SHANTI",
    "HOPE": "ASHA",
    "JOY": "ANAND",
    "LOTUS": "KAMAL",
    "PRIZE": "PRASAD",
    "SKILL": "KAUSHAL",
    "PAINTBRUSH": "TULIKA",
    "LINE": "REKHA",
    "RED": "LAL",
    "TEN": "DAS",
    "MILLET": "BAGRI",
    "PRINCE": "RAJKUMAR",
    "CORPORATION": "NIGAM",
    "SISTER": "BHAN",
    "STRIPE": "DHARI",
    "SENSE": "BHAWNA",
    "BUS": "BASANT",
    "DURATIONS": "AWADHIYA",
    "SUN": "SURYA",
    "MOON": "CHANDRA",
    "KING": "RAJ",
    "GOLD": "SONA",
    "HUMANITY": "MANVATI",
    "CALL": "KOL",
    "CALLS": "KOL",
    "CYCLONE": "CHAKRAWARTY",
    "RECLUSE": "BAIRAGI",
    "BANKRUPTCY": "KANGALI",
    "TEEN": "KISHOR",
}

COMMON_ABBREVIATIONS = {
    "MOHD": "MOHAMMAD",
    "MD": "MOHAMMAD",
    "MO": "MOHAMMAD",
    "MOHD.": "MOHAMMAD",
    "MD.": "MOHAMMAD",
    "MO.": "MOHAMMAD",
    "MOHAMAD": "MOHAMMAD",
    "MOHAMMED": "MOHAMMAD",
    "SYED": "SAIYED",
    "SAYYED": "SAIYED",
    "SAYED": "SAIYED",
    "SAIYAD": "SAIYED",
    "SYD": "SAIYED",
    "KU": "KUMARI",
    "KM": "KUMARI",
    "KUM": "KUMARI",
    "PNT": "PANDIT",
    "CH": "CHOUDHARY",
    "CO": "COMPANY",
    "COMP": "COMPANY",
    "CORP": "CORPORATION",
    "PVT": "PRIVATE",
    "LTD": "LIMITED",
    "GOVT": "GOVERNMENT",
    "DEPT": "DEPARTMENT",
}

_RELATION_ENGLISH_RE = re.compile(
    r"(?:^|\s)(?:S\s*[/.\-]\s*O\.?|W\s*[/.\-]\s*O\.?|W\s*O\s*F\.?|D\s*[/.\-]\s*O\.?|C\s*[/.\-]\s*O\.?|H\s*[/.\-]\s*O\.?|F\s*[/.\-]\s*O\.?|WD\s*/\s*O\.?|SON\s+OF|WIFE\s+OF|DAUGHTER\s+OF|CARE\s+OF|HUSBAND\s+OF|FATHER\s+OF|FATHER\s+IS|WIDOW\s+OF|PITA|PATI|TANAY|BEVA|BEWA|URF|ALIAS)(?=\s|$|[.,:])",
    re.IGNORECASE,
)
_RELATION_SPACED_SHORT_RE = re.compile(
    r"^((?:[A-Za-z0-9.]+\s+)*[A-Za-z]{2,})\s+(?:SO|WO|DO)\s+(.+)$",
    re.IGNORECASE,
)
_RELATION_HINDI_RE = re.compile(
    r"(?:^|\s)(?:पुत्र|पत्नी|पुत्री|बेवा|पिता|पति|आत्मज|तनुज|बल्द|वल्द|के\s*पास)(?=\s|$|[.,:])"
)
_JOINT_ENTITY_SUFFIXES = {"SONS", "BROTHERS", "BROS", "CO", "COMPANY", "ASSOCIATES"}
_JOINT_WORD_RE = re.compile(r"\s+(?:AND|EVAM|TATHA|एवं|तथा|और)\s+|\s*&\s*", re.IGNORECASE)



def is_devanagari(text: str) -> bool:
    """Returns True if the text contains any Devanagari character."""
    if not text:
        return False
    return any('\u0900' <= ch <= '\u097f' for ch in str(text))


def transliterate_devanagari_word(word: str) -> str:
    """
    Deterministically transliterates a single Devanagari word into Roman Latin.
    Applies standard Indic phonetic rules, anusvara context, and schwa deletion.
    """
    if not word:
        return ""

    # Common Indian names/surnames with special romanization
    word = word.replace('सिंह', 'singh')

    # Normalize nukta combinations
    word = word.replace('क़', 'q').replace('ख़', 'kh').replace('ग़', 'gh')
    word = word.replace('ज़', 'z').replace('फ़', 'f').replace('ड़', 'r').replace('ढ़', 'rh')

    # Common conjuncts
    word = word.replace('क्ष', 'ksh').replace('ज्ञ', 'gy').replace('त्र', 'tr').replace('श्र', 'shr')
    word = word.replace('द्य', 'dy').replace('द्व', 'dw').replace('प्र', 'pr')

    res = []
    n = len(word)
    i = 0
    while i < n:
        ch = word[i]

        # Already ascii?
        if 'a' <= ch.lower() <= 'z' or '0' <= ch <= '9':
            res.append(ch.lower())
            i += 1
            continue

        if ch in DEV_VOWELS:
            res.append(DEV_VOWELS[ch])
            i += 1
            continue

        if ch in ['\u0902', '\u0901']:  # Anusvara, Chandrabindu
            if i + 1 < n and word[i+1] in ['\u092a', '\u092b', '\u092c', '\u092d', '\u092e']:
                res.append('m')
            elif i + 1 < n and word[i+1] == '\u0939':
                res.append('ng')
            else:
                res.append('n')
            i += 1
            continue

        if ch == '\u0903':  # Visarga
            res.append('h')
            i += 1
            continue

        if ch in DEV_CONSONANTS:
            cons = DEV_CONSONANTS[ch]
            if i + 1 < n:
                next_ch = word[i + 1]
                if next_ch == HALANT:
                    res.append(cons)
                    i += 2
                    continue
                elif next_ch in DEV_MATRAS:
                    res.append(cons + DEV_MATRAS[next_ch])
                    i += 2
                    continue
                elif next_ch in ['\u0902', '\u0901']:
                    res.append(cons + 'a')
                    i += 1
                    continue

            # Word-final consonant: drops inherent 'a' in Hindi (schwa deletion)
            if i == n - 1:
                res.append(cons)
            else:
                # Inter-consonantal schwa deletion:
                # If current consonant is preceded by a vowel/matra and followed by a consonant with a matra
                # (e.g. नामदेव -> namdev, not namadev; राजकुमार -> rajkumar)
                has_preceding_vowel = (i > 0 and (word[i-1] in DEV_MATRAS or word[i-1] in DEV_VOWELS))
                next_has_matra = (i + 2 < n and word[i+2] in DEV_MATRAS)

                if has_preceding_vowel and next_has_matra:
                    res.append(cons)
                else:
                    res.append(cons + 'a')
            i += 1
            continue

        i += 1

    return "".join(res)


def transliterate_indic_text(text: str) -> str:
    """Transliterates text containing Devanagari tokens to Roman Latin."""
    if not text:
        return ""
    tokens = str(text).split()
    return " ".join(transliterate_devanagari_word(t) if is_devanagari(t) else t for t in tokens)


def clean_tokens(tokens: list, extra_prefixes: set = None) -> list:
    """
    Strips leading bilingual honorifics and trailing business suffixes.
    """
    all_english_prefixes = ENGLISH_HONORIFICS.union(extra_prefixes or set())

    # 1. Strip leading honorifics (English + Hindi)
    while tokens:
        first = tokens[0].lower().rstrip(".:")
        if first in all_english_prefixes or tokens[0] in HINDI_HONORIFICS or tokens[0].rstrip(".:") in HINDI_HONORIFICS:
            tokens = tokens[1:]
        else:
            break

    # 2. Strip trailing business terms if multiple tokens remain
    while len(tokens) > 1:
        last = tokens[-1].lower().rstrip(".:")
        if last in BUSINESS_TERMS or tokens[-1] in BUSINESS_TERMS or tokens[-1].rstrip(".:") in BUSINESS_TERMS:
            tokens = tokens[:-1]
        else:
            break

    return tokens


def normalize_phonetic(s: str) -> str:
    """
    Enhanced Indian phonetic normalizer:
    - w/v, ee/i, oo/u, c/k, sh/s, z/j
    - ph/f, x/ksh
    - chand/chandra truncation
    - singh/sing/shih/sinh standardization
    - ai/ay/ey/ie -> i
    - aspirated consonants (dh->d, th->t, bh->b, kh->k, gh->g, jh->j, chh->ch)
    - unstressed inter-consonantal schwa deletion
    """
    s = str(s).lower().strip()
    s = s.replace('w', 'v')
    s = s.replace('ph', 'f')
    s = s.replace('qu', 'k').replace('q', 'k')
    s = s.replace('x', 'ksh')
    s = s.replace('ee', 'i').replace('oo', 'u')
    s = s.replace('aa', 'a')
    s = s.replace('sh', 's')
    # Standardize vowel/glide digraphs
    s = re.sub(r'(ai|ay|ey|ie)$', 'i', s)
    s = s.replace('iy', 'i').replace('ay', 'ai').replace('ey', 'e')
    s = s.replace('y', 'i')
    # Normalize ch/chh/cch/chchh BEFORE 'c(?!h) -> k' (so 'ACCHE' and 'ACHCHHE' both collapse to 'ache')
    s = s.replace('chchh', 'ch').replace('chch', 'ch').replace('chh', 'ch').replace('cch', 'ch')
    # Replace 'c' not followed by 'h' with 'k'
    s = re.sub(r'c(?!h)', 'k', s)
    s = s.replace('z', 'j')
    # Standardize chandra -> chand
    s = re.sub(r'chandra?$', 'chand', s)
    # Standardize singh variations (sing, shih, sinh -> singh)
    s = re.sub(r'(singh?|sih|sinh|sing)$', 'singh', s)
    # Normalize aspirated consonants (e.g. avdhesh -> avdes, avadesh -> avdes)
    for asp in ['bh', 'dh', 'th', 'gh', 'kh', 'jh', 'chh']:
        s = s.replace(asp, asp[0])
    # Inter-consonantal schwa deletion (lookahead so overlapping schwas like p-a-h-a-d all collapse cleanly)
    s = re.sub(r'([bcdfghjklmnpqrstvwxyz])a(?=[bcdfghjklmnpqrstvwxyz])', r'\1', s)
    # Collapse double letters (e.g. mittal -> mital, shubhamm -> shubham)
    s = re.sub(r'([a-z])\1+', r'\1', s)
    # Remove terminal 'a' if word length > 3
    if len(s) > 3 and s.endswith('a'):
        s = s[:-1]
    return s



def get_bilingual_name_key(val: str, extra_prefixes: set = None) -> str:
    """
    Computes a canonical phonetic string key for a beneficiary name.
    Identical across English and Hindi representations of the same name.
    """
    if val is None:
        return ""
    val_str = str(val).strip()
    if not val_str:
        return ""

    tokens = [t.strip() for t in val_str.split() if t.strip()]
    tokens = clean_tokens(tokens, extra_prefixes)
    if not tokens:
        return val_str.upper()

    t_words = [transliterate_devanagari_word(w) if is_devanagari(w) else w.lower() for w in tokens]
    clean_str = "".join(c for c in "".join(t_words) if c.isalnum())
    if not clean_str:
        return val_str.upper()

    return normalize_phonetic(clean_str)


def calculate_bilingual_similarity(name1: str, name2: str, extra_prefixes: set = None) -> float:
    """
    Calculates comprehensive similarity (0.0 to 100.0) between two names,
    supporting English-English, Hindi-Hindi, and cross-script Hindi-English matching.
    """
    if name1 is None or name2 is None:
        return 0.0

    s_name1 = str(name1).strip()
    s_name2 = str(name2).strip()
    if not s_name1 or not s_name2:
        return 0.0

    tok1 = clean_tokens([t for t in s_name1.split() if t.strip()], extra_prefixes)
    tok2 = clean_tokens([t for t in s_name2.split() if t.strip()], extra_prefixes)

    if not tok1 or not tok2:
        return 0.0

    t_words1 = [transliterate_devanagari_word(w) if is_devanagari(w) else w.lower() for w in tok1]
    t_words2 = [transliterate_devanagari_word(w) if is_devanagari(w) else w.lower() for w in tok2]

    s1 = "".join(c for c in "".join(t_words1) if c.isalnum())
    s2 = "".join(c for c in "".join(t_words2) if c.isalnum())

    if not s1 or not s2:
        return 0.0

    # 1. Exact string match
    if s1 == s2:
        return 100.0

    # 2. Exact phonetic match
    p1 = normalize_phonetic(s1)
    p2 = normalize_phonetic(s2)
    if p1 == p2:
        return 100.0

    # 3. Part-by-part token similarity
    max_parts = max(len(t_words1), len(t_words2))
    total_sim = 0.0
    for i in range(max_parts):
        if i < len(t_words1) and i < len(t_words2):
            w1 = normalize_phonetic(t_words1[i])
            w2 = normalize_phonetic(t_words2[i])
            total_sim += fuzz.ratio(w1, w2)
    part_sim = total_sim / max_parts

    # 4. Global string and token ratios
    ratio_raw = fuzz.ratio(s1, s2)
    ratio_phonetic = fuzz.ratio(p1, p2)
    token_sort = fuzz.token_sort_ratio(" ".join(t_words1), " ".join(t_words2))
    token_set = fuzz.token_set_ratio(" ".join(t_words1), " ".join(t_words2))

    p_words1 = [normalize_phonetic(w) for w in t_words1]
    p_words2 = [normalize_phonetic(w) for w in t_words2]
    p_token_sort = fuzz.token_sort_ratio(" ".join(p_words1), " ".join(p_words2))

    return float(max(part_sim, ratio_raw, ratio_phonetic, token_sort, token_set, p_token_sort))


# ─────────────────────────────────────────────────────────────────────────────
# 4-TIER INTELLIGENT COMPARATOR & GRAPH CLUSTERING ENGINE
# ─────────────────────────────────────────────────────────────────────────────

def _strip_designation_tokens(tokens: list[str]) -> list[str]:
    """Strip occupational designations when core beneficiary tokens remain."""
    if not tokens:
        return tokens
    skip_idx = set()
    for i in range(len(tokens) - 1):
        if (tokens[i], tokens[i + 1]) in _COMPOUND_DESIGNATIONS:
            skip_idx.add(i)
            skip_idx.add(i + 1)
    remaining = [
        t for idx, t in enumerate(tokens)
        if idx not in skip_idx and t not in DESIGNATION_TERMS
    ]
    return remaining if remaining else tokens


def split_joint_names(name: str) -> list[str]:
    """
    Split combined / joint payee entries (e.g. 'RAMESH & SURESH', 'RAM AND SHYAM', 'RAM / SHYAM')
    while preserving honorifics ('M/S'), relation markers ('S/O', 'W/O'), and business '& SONS'.
    """
    if name is None:
        return []
    s = str(name).strip()
    if not s:
        return []

    # Protect relation/honorific slashes and numeric dates before checking '/' as joint divider
    protected = re.sub(r"\b(M|S|W|D|C|H|F)\s*/\s*(S|O)\b", r"\1__SLASH__\2", s, flags=re.IGNORECASE)
    protected = re.sub(r"\bWD\s*/\s*O\b", "WD__SLASH__O", protected, flags=re.IGNORECASE)
    protected = re.sub(r"(\d)\s*/\s*(\d)", r"\1__SLASH__\2", protected)

    raw_parts = _JOINT_WORD_RE.split(protected)
    parts = []
    for chunk in raw_parts:
        if "/" in chunk:
            parts.extend(chunk.split("/"))
        else:
            parts.append(chunk)

    parts = [p.replace("__SLASH__", "/").strip(" ,.-") for p in parts if p and p.replace("__SLASH__", "/").strip(" ,.-")]
    if len(parts) <= 1:
        return [s]

    # Do not split firm styles like 'SHARMA & SONS' or 'GUPTA & BROTHERS'
    if len(parts) == 2:
        rhs_words = {w.upper() for w in re.findall(r"[A-Za-z]+", parts[1])}
        if rhs_words and rhs_words.issubset(_JOINT_ENTITY_SUFFIXES):
            return [s]

    return parts


def parse_name_and_guardian(name: str) -> tuple[str, str]:
    """
    Split guardian / relation tails ('S/O', 'W/O', 'D/O', 'C/O', 'PITA', 'BEVA', Hindi equivalents)
    into (beneficiary_core, guardian_core).
    """
    if name is None:
        return "", ""
    s = str(name).strip()
    if not s:
        return "", ""

    match = _RELATION_ENGLISH_RE.search(s) or _RELATION_HINDI_RE.search(s)
    if match:
        core = s[:match.start()].strip(" ,.-:/")
        guardian = s[match.end():].strip(" ,.-:/")
        if core:
            return core, guardian

    # Spaced 2-letter relation form (e.g. 'RAMGOPAL SO PALTU CHAMAR'), requiring a >=2-char prefix word
    s_norm_ws = re.sub(r"\s+", " ", s)
    spaced_m = _RELATION_SPACED_SHORT_RE.match(s_norm_ws)
    if spaced_m:
        core = spaced_m.group(1).strip(" ,.-:/")
        guardian = spaced_m.group(2).strip(" ,.-:/")
        if core and guardian:
            return core, guardian

    return s, ""


def apply_portal_translation_map(name: str) -> str:
    """
    Convert known Chrome/portal Hindi-to-English literal translation artifacts
    back into their Hindi transliterated stems (e.g. 'EARNING LION' -> 'KAMTA SINGH').
    """
    if not name:
        return ""
    s = re.sub(r"\s+", " ", str(name).upper()).strip()
    for phrase, replacement in PORTAL_TRANSLATION_PHRASES.items():
        s = re.sub(rf"\b{re.escape(phrase)}\b", replacement, s)
    words = s.split()
    mapped = [PORTAL_TRANSLATION_TOKENS.get(w, w) for w in words]
    return " ".join(mapped)


def tokenize_indic_name(name: str, extra_prefixes: set = None, strip_relations: bool = True) -> list[str]:
    """
    Tokenizes a name string:
    1. Optionally extracts core beneficiary name prior to S/O, W/O, D/O, C/O, Pita relations.
    2. Strips leading Hindi honorifics prior to transliteration & bilingual honorifics after.
    3. Transliterates Devanagari words to phonetic Latin.
    4. Filters out clerical form placeholders (NA, blank, 0, nil, etc.) and designation suffixes.
    5. Deduplicates consecutive identical tokens (form repetition).
    6. Normalizes standard abbreviations (MOHD/MD/MO -> MOHAMMAD, etc.).
    7. Expands compound initial acronyms (e.g. 'NK' -> ['N', 'K']).
    """
    if name is None:
        return []
    s = str(name).strip()
    if not s:
        return []

    if strip_relations:
        core_s, _ = parse_name_and_guardian(s)
        if core_s:
            s = core_s

    # Pre-strip raw Hindi honorifics so multi-syllable Devanagari titles (e.g. श्रीमती) always drop cleanly
    pre_tokens = clean_tokens([t.strip() for t in s.split() if t.strip()], extra_prefixes)
    if pre_tokens:
        s = " ".join(pre_tokens)

    # Transliterate Devanagari tokens and split CamelCase/Acronym boundaries
    # e.g. KrishnaTraders -> Krishna Traders, NLBatri -> NL Batri
    s_latin = transliterate_indic_text(s)
    s_latin = re.sub(r"([a-z])([A-Z])", r"\1 \2", s_latin)
    s_latin = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", s_latin)

    # Split into raw alphanumeric words
    raw_tokens = [t.upper() for t in re.split(r'[^A-Za-z0-9]+', s_latin) if t.strip()]
    if not raw_tokens:
        return []

    # Strip glued honorific / Treasury 'X' marker prefixes (e.g. 'SMTASHA' -> 'ASHA', 'XUMA' -> 'UMA')
    un_glued = []
    for t in raw_tokens:
        tg = re.sub(r"^(?:SHRIMATI|SHREEMATI|SUSHRI|SMT|MRS)(?=[A-Z]{3,})", "", t)
        if tg == t and len(t) >= 4 and t.startswith("X") and t[1] in "AEIOU":
            tg = t[1:]
        un_glued.append(tg or t)
    raw_tokens = un_glued

    # Strip placeholder tokens (NA, blank, 0, nil, etc.) if other tokens exist
    valid_tokens = [t for t in raw_tokens if t not in PLACEHOLDER_TOKENS and not t.isdigit()]
    if valid_tokens:
        raw_tokens = valid_tokens

    # Strip designation/occupation noise suffixes if core tokens remain
    raw_tokens = _strip_designation_tokens(raw_tokens)

    # Strip regional city/branch/bank noise suffixes if core tokens remain
    non_loc = [t for t in raw_tokens if t not in LOCATION_BRANCH_NOISE]
    if non_loc:
        raw_tokens = non_loc

    # Deduplicate consecutive identical tokens (e.g. Lakhanlal Lakhanlal -> Lakhanlal)
    deduped = []
    for t in raw_tokens:
        if not deduped or t != deduped[-1]:
            deduped.append(t)
    raw_tokens = deduped

    # Clean honorifics and business suffixes
    cleaned = clean_tokens(raw_tokens, extra_prefixes)
    if not cleaned:
        cleaned = raw_tokens

    # Canonicalize known abbreviations (MOHD -> MOHAMMAD, CO -> COMPANY, etc.)
    canonical_tokens = []
    for t in cleaned:
        canonical_tokens.append(COMMON_ABBREVIATIONS.get(t, t))

    # Expand multi-letter initial acronyms (e.g. 'NK' -> ['N', 'K'] when no vowels)
    expanded = []
    for t in canonical_tokens:
        if len(t) in (2, 3) and not any(v in t for v in "AEIOU") and not t.isdigit():
            for ch in t:
                expanded.append(ch)
        else:
            expanded.append(t)
    return expanded


def tokens_match(t1: str, t2: str) -> tuple[bool, str]:
    """
    Compares two individual tokens.
    Returns (is_match, match_type): 'exact', 'phonetic', 'typo', 'initial', or (False, 'conflict').
    """
    if not t1 or not t2:
        return False, "conflict"
    if t1 == t2:
        return True, "exact"

    # Strict same-surname orthographic spelling variants (e.g. VERMA <-> VARMA, AHIRWAR <-> AHIRVAR)
    c1 = _ORTHO_CANONICAL_MAP.get(t1)
    c2 = _ORTHO_CANONICAL_MAP.get(t2)
    if c1 and c1 == c2:
        return True, "phonetic"

    # Initial match: single letter matches first letter of other token
    if len(t1) == 1 and len(t2) >= 1 and t1[0] == t2[0]:
        return True, "initial"
    if len(t2) == 1 and len(t1) >= 1 and t2[0] == t1[0]:
        return True, "initial"

    # Phonetic match
    p1 = normalize_phonetic(t1)
    p2 = normalize_phonetic(t2)
    if p1 == p2:
        return True, "phonetic"

    # Female suffix titles (BEE, BE, BI, BAI, DEVI)
    if t1 in FEMALE_SUFFIX_TITLES and t2 in FEMALE_SUFFIX_TITLES:
        return True, "phonetic"

    # Arabic honorific suffix root match (e.g. SHABBIR vs SHABBIRUDDIN)
    if (t1.startswith(t2) or t2.startswith(t1)) and any(suf in (t1 + t2) for suf in ("UDDIN", "ULLAH", "URREHMAN")):
        return True, "phonetic"

    # Typo match: check BOTH raw string distance and phonetic distance with strict length validation
    try:
        from rapidfuzz.distance import DamerauLevenshtein
        dist_raw = DamerauLevenshtein.distance(t1.lower(), t2.lower())
        dist_p = DamerauLevenshtein.distance(p1, p2)
    except Exception:
        dist_raw = 0 if t1.lower() == t2.lower() else (1 if fuzz.ratio(t1.lower(), t2.lower()) >= 80 else 2)
        dist_p = 0 if p1 == p2 else (1 if fuzz.ratio(p1, p2) >= 80 else 2)

    len_raw = max(len(t1), len(t2))
    min_len_raw = min(len(t1), len(t2))

    len_p = max(len(p1), len(p2))
    min_len_p = min(len(p1), len(p2))

    # Raw string typo: allow 1 edit if min_len >= 4 (require same/phonetically-equiv initial for short <=5 char tokens to stop 'ritu'~'seetu');
    # allow 2 edits if len >= 7 and ratio >= 0.75
    _init_ok = (
        t1[:1] == t2[:1]
        or p1[:1] == p2[:1]
        or {t1[:1], t2[:1]} <= {"B", "V", "W"}
        or {t1[:1], t2[:1]} <= {"C", "K", "Q"}
        or {t1[:1], t2[:1]} <= {"G", "J"}
        or {t1[:1], t2[:1]} <= {"S", "Z"}
    )
    cons1 = re.sub(r"[aeiou]", "", p1)
    cons2 = re.sub(r"[aeiou]", "", p2)
    # Raw string typo:
    # - For short <=4 char tokens, require matching consonant skeleton (prevents 'MAHA'~'MAYA', 'RAMA'~'RAJA').
    # - For 5-char tokens, require same/phonetically-equiv initial (prevents 'ritu'~'seetu').
    # - Allow 2 edits if len >= 7 and ratio >= 0.75.
    if ((dist_raw <= 1 and min_len_raw >= 4 and (
            (min_len_raw <= 4 and (p1 == p2 or (cons1 and cons1 == cons2)))
            or (min_len_raw == 5 and _init_ok)
            or (min_len_raw >= 6)
        ))
            or (dist_raw <= 2 and len_raw >= 7 and (len_raw - dist_raw) / len_raw >= 0.75)):
        return True, "typo"

    # Phonetic typo:
    # - For short phonetic stems (<=4 chars), require raw distance <=1 OR matching consonant skeleton
    #   (keeps 'AASIYA'~'AYSHIA' and 'KRSHN'~'KRISHAN' while blocking 'BUDHH'~'BUDDY').
    # - Allow 2 edits if len >= 7 and ratio >= 0.75.
    _same_cons = bool(cons1) and (cons1 == cons2)
    if ((dist_p <= 1 and (
            (min_len_p >= 4 and (min_len_raw >= 6 or _init_ok) and (min_len_p > 4 or min_len_raw >= 6 or dist_raw <= 1 or _same_cons))
            or (min_len_p == 3 and min_len_raw >= 5 and p1[:1] == p2[:1] and (dist_raw <= 1 or _same_cons))
        ))
            or (dist_p <= 2 and len_p >= 7 and (len_p - dist_p) / len_p >= 0.75)):
        return True, "typo"

    # Identical consonant skeleton on same-initial 6+ letter tokens (e.g. DAMODAR vs DEMODER -> dmdr)
    if min_len_raw >= 6 and p1[:1] == p2[:1] and fuzz.ratio(t1.lower(), t2.lower()) >= 70:
        cons1 = re.sub(r"[aeiou]", "", p1)
        cons2 = re.sub(r"[aeiou]", "", p2)
        if len(cons1) >= 4 and cons1 == cons2:
            return True, "phonetic"

    return False, "conflict"


_SAME_PERSON_CACHE: dict = {}

def clear_name_cache():
    """Clear internal name matching cache to reclaim memory."""
    global _SAME_PERSON_CACHE
    _SAME_PERSON_CACHE.clear()


def are_names_same_person(name1: str, name2: str, extra_prefixes: set = None) -> tuple[bool, float, str]:
    """
    Semantic 4-tier name equality comparator with compound word and stream support.
    Returns:
        is_same_person (bool): True if names represent the same individual (aliases, initials, typos, order).
        similarity_score (float): 0.0 to 100.0.
        reason (str): Diagnostic explanation of the match or conflict.
    """
    if not name1 or not name2:
        return False, 0.0, "Empty tokens"
    if name1 == name2:
        return True, 100.0, "Exact string identity"

    pfx_key = tuple(sorted(str(p).lower() for p in extra_prefixes)) if extra_prefixes else ()
    k = (name1, name2, pfx_key) if name1 < name2 else (name2, name1, pfx_key)
    res = _SAME_PERSON_CACHE.get(k)
    if res is not None:
        return res

    res = _are_names_same_person_core(name1, name2, extra_prefixes)
    if len(_SAME_PERSON_CACHE) < 100000:
        _SAME_PERSON_CACHE[k] = res
    return res


def _match_token_lists(toks1: list[str], toks2: list[str]) -> tuple[bool, float, str]:
    """Compare two already-cleaned token lists for single-person identity."""
    if not toks1 or not toks2:
        return False, 0.0, "Empty tokens"

    # Canonicalize orthographic variants in flat stream checks too (e.g. VERMA == VARMA)
    norm1 = [_ORTHO_CANONICAL_MAP.get(t, t) for t in toks1]
    norm2 = [_ORTHO_CANONICAL_MAP.get(t, t) for t in toks2]

    # Permutation invariance: exact token set match
    if sorted(norm1) == sorted(norm2):
        return True, 100.0, "Exact token match (permutation invariant)"

    # Check unspaced compressed stream similarity (e.g. continuous typing)
    s1_flat = "".join(norm1)
    s2_flat = "".join(norm2)
    if s1_flat == s2_flat:
        return True, 100.0, "Exact unspaced match"

    p1_flat = normalize_phonetic(s1_flat)
    p2_flat = normalize_phonetic(s2_flat)
    if p1_flat == p2_flat:
        return True, 100.0, "Phonetic unspaced match"

    # If one of them has a single long token (len >= 10) or any glued compound token (len >= 12):
    if (
        (len(toks1) == 1 and len(s1_flat) >= 10)
        or (len(toks2) == 1 and len(s2_flat) >= 10)
        or (any(len(t) >= 12 for t in toks1) or any(len(t) >= 12 for t in toks2))
    ):
        flat_ratio = fuzz.ratio(p1_flat, p2_flat)
        min_r = 80 if (len(toks1) == 1 or len(toks2) == 1) else 85
        if flat_ratio >= min_r:
            return True, float(flat_ratio), f"Vendor/compound stream typo match ({flat_ratio}%)"

    # Expand glued prefix initials onto surname (e.g. 'RPSONI' <-> ['RAJENDRA','PRASAD','SONI'], 'RBUIKEY' <-> ['RAMDAS','UIKEY'], 'NLBATRI' <-> ['NANDLAL','WATRI'])
    # Also handle glued 'SHRI'/'SHREE' onto an exact matching word (e.g. 'SHRIRAM' <-> 'RAM')
    def _expand_glued_initials_and_shri(src_toks, other_toks):
        expanded = []
        changed = False
        for t in src_toks:
            split_done = False
            # Expand 2-letter initial pairs even when first letter is a vowel (e.g. 'AK' <-> ['ANJANI','KUMAR'], 'AP', 'AS')
            if len(t) == 2 and t.isalpha() and len(other_toks) >= 2:
                # Match against two distinct leading tokens in other_toks whose initials match t[0], t[1]
                has_c0 = any(len(ot) >= 3 and ot[0] == t[0] for ot in other_toks)
                has_c1 = any(len(ot) >= 3 and ot[0] == t[1] for ot in other_toks)
                distinct_two = len({ot for ot in other_toks if len(ot) >= 3 and ot[0] in (t[0], t[1])}) >= 2
                if has_c0 and has_c1 and distinct_two and any(tokens_match(ot, st)[0] for ot in other_toks for st in src_toks if ot != t and st != t and len(ot) >= 3):
                    expanded.extend([t[0], t[1]])
                    split_done = True
                    changed = True
                elif any(len(ot) >= 7 and ot[0] == t[0] and t[1] in ot[2:] for ot in other_toks):
                    # Compound given name like 'BK' <-> 'BALKRISHNA'
                    expanded.extend([t[0], t[1]])
                    split_done = True
                    changed = True
            if not split_done and len(t) >= 6:
                other_flat = "".join(other_toks)
                if len(other_flat) >= 3 and (t == ("SHRI" + other_flat) or t == ("SHREE" + other_flat)):
                    expanded.extend(other_toks)
                    split_done = True
                    changed = True
                if not split_done and t.startswith(("SHRI", "SHREE")) and len(other_toks) >= 1:
                    rest_t = t[5:] if t.startswith("SHREE") else t[4:]
                    if len(rest_t) >= 4 and (
                        tokens_match(rest_t, other_flat)[0]
                        or any(tokens_match(rest_t, ot)[0] for ot in other_toks if len(ot) >= 4)
                        or (len(other_toks) >= 2 and any(rest_t.startswith(ot) for ot in other_toks if len(ot) >= 4))
                    ):
                        expanded.append(rest_t)
                        split_done = True
                        changed = True
                if split_done:
                    continue
                for ot in other_toks:
                    if len(ot) >= 3 and (t == ("SHRI" + ot) or t == ("SHREE" + ot)):
                        expanded.append(ot)
                        split_done = True
                        changed = True
                        break
                    if len(ot) >= 4:
                        for idx_cut in range(1, min(4, len(t) - 3)):
                            pref = t[:idx_cut]
                            suf = t[idx_cut:]
                            if len(suf) >= 4:
                                ok_s, s_typ = tokens_match(suf, ot)
                                if ok_s and s_typ in ("exact", "phonetic"):
                                    other_rest = [x for x in other_toks if x != ot]
                                    if other_rest and any(x.startswith(pref[0]) for x in other_rest):
                                        if len(pref) == 1 or all(any(x.startswith(ch) for x in other_rest) for ch in pref) or (not any(v in pref for v in "AEIOU") and len(pref) <= 2):
                                            for ch in pref:
                                                expanded.append(ch)
                                            expanded.append(suf)
                                            split_done = True
                                            changed = True
                                            break
                        if split_done:
                            break
                    # Split glued two-word compounds (e.g. 'MAHENDRASAHU' <-> ['MAHENDRA','KUMAR','SAHU'], 'DINESHKUMAR' <-> 'DINESH')
                    if len(t) >= 8 and not split_done:
                        for cut in range(4, len(t) - 2):
                            pref, suf = t[:cut], t[cut:]
                            ok_p, p_typ = tokens_match(pref, ot)
                            if ok_p and p_typ in ("exact", "phonetic"):
                                suf_matches_other = any(tokens_match(suf, x)[0] for x in other_toks if x != ot and len(x) >= 3)
                                suf_is_filler = suf in ("KUMAR", "PRASAD", "LAL", "CHAND", "SHANKAR", "KISHORE", "NARAYAN", "CHANDRA")
                                if suf_matches_other or suf_is_filler:
                                    expanded.extend([pref, suf])
                                    split_done = True
                                    changed = True
                                    break
                        if split_done:
                            break
            if not split_done:
                expanded.append(t)
        return expanded, changed

    exp1, ch1 = _expand_glued_initials_and_shri(toks1, toks2)
    exp2, ch2 = _expand_glued_initials_and_shri(toks2, toks1)
    if ch1 or ch2:
        toks1, toks2 = exp1, exp2

    matched_1 = set()
    matched_2 = set()
    match_details = []

    # Pass 0a: Lock exact token matches FIRST so compound merging can never steal an exact token
    # (e.g. 'LAL' in 'PURUSHOTTAM LAL BANSAL' vs 'PURUSHOTTAM LAL', or 'LAL' in 'ACCHE LAL MISHRA' vs 'ACHCHHE LAL MISHRA').
    for i, t1 in enumerate(toks1):
        if i in matched_1:
            continue
        for j, t2 in enumerate(toks2):
            if j in matched_2:
                continue
            if t1 == t2:
                matched_1.add(i)
                matched_2.add(j)
                match_details.append((t1, t2, "exact"))
                break

    # Pass 0: Compound word matches on remaining unmatched adjacent pairs (e.g. ['DHARAM', 'SINGH'] <-> ['DHARAMSINGH'])
    try:
        from rapidfuzz.distance import DamerauLevenshtein
        d_func = DamerauLevenshtein.distance
    except Exception:
        d_func = lambda a, b: 0 if a == b else (1 if fuzz.ratio(a, b) >= 80 else 2)

    for i in range(len(toks1) - 1):
        if i in matched_1 or (i + 1) in matched_1:
            continue
        compound_raw = toks1[i] + toks1[i+1]
        compound_p = normalize_phonetic(compound_raw)
        for j in range(len(toks2)):
            if j in matched_2:
                continue
            t2_p = normalize_phonetic(toks2[j])
            c_comp = _ORTHO_CANONICAL_MAP.get(compound_raw)
            c_t2 = _ORTHO_CANONICAL_MAP.get(toks2[j])
            if compound_raw == toks2[j] or (c_comp and c_comp == c_t2) or compound_p == t2_p or (len(compound_p) >= 5 and d_func(compound_p, t2_p) <= 1):
                matched_1.add(i)
                matched_1.add(i+1)
                matched_2.add(j)
                match_details.append((f"{toks1[i]}+{toks1[i+1]}", toks2[j], "compound"))
                break

    for j in range(len(toks2) - 1):
        if j in matched_2 or (j + 1) in matched_2:
            continue
        compound_raw = toks2[j] + toks2[j+1]
        compound_p = normalize_phonetic(compound_raw)
        for i in range(len(toks1)):
            if i in matched_1:
                continue
            t1_p = normalize_phonetic(toks1[i])
            c_comp = _ORTHO_CANONICAL_MAP.get(compound_raw)
            c_t1 = _ORTHO_CANONICAL_MAP.get(toks1[i])
            if compound_raw == toks1[i] or (c_comp and c_comp == c_t1) or compound_p == t1_p or (len(compound_p) >= 5 and d_func(compound_p, t1_p) <= 1):
                matched_2.add(j)
                matched_2.add(j+1)
                matched_1.add(i)
                match_details.append((toks1[i], f"{toks2[j]}+{toks2[j+1]}", "compound"))
                break

    # Pass 1: remaining exact and phonetic matches
    for i, t1 in enumerate(toks1):
        if i in matched_1:
            continue
        for j, t2 in enumerate(toks2):
            if j in matched_2:
                continue
            is_m, m_type = tokens_match(t1, t2)
            if is_m and m_type in ("exact", "phonetic"):
                matched_1.add(i)
                matched_2.add(j)
                match_details.append((t1, t2, m_type))
                break

    # Pass 2: typo matches
    for i, t1 in enumerate(toks1):
        if i in matched_1:
            continue
        for j, t2 in enumerate(toks2):
            if j in matched_2:
                continue
            is_m, m_type = tokens_match(t1, t2)
            if is_m and m_type == "typo":
                matched_1.add(i)
                matched_2.add(j)
                match_details.append((t1, t2, m_type))
                break

    # Pass 3: initial matches
    for i, t1 in enumerate(toks1):
        if i in matched_1:
            continue
        for j, t2 in enumerate(toks2):
            if j in matched_2:
                continue
            is_m, m_type = tokens_match(t1, t2)
            if is_m and m_type == "initial":
                matched_1.add(i)
                matched_2.add(j)
                match_details.append((t1, t2, m_type))
                break

    unmatched_1 = [toks1[i] for i in range(len(toks1)) if i not in matched_1]
    unmatched_2 = [toks2[j] for j in range(len(toks2)) if j not in matched_2]

    # Ignore female suffix titles (BEE, BAI, DEVI) ONLY when they are NOT the sole distinguishing
    # given name against a conflicting first name (e.g. keep 'DEVI KEWAT' != 'FULKUMARI KEWAT').
    if matched_1 and matched_2:
        cand_u1 = [t for t in unmatched_1 if t not in FEMALE_SUFFIX_TITLES]
        cand_u2 = [t for t in unmatched_2 if t not in FEMALE_SUFFIX_TITLES]
        only_female_1 = (len(unmatched_1) > 0 and len(cand_u1) == 0 and len(cand_u2) > 0 and len(matched_1) == 1)
        only_female_2 = (len(unmatched_2) > 0 and len(cand_u2) == 0 and len(cand_u1) > 0 and len(matched_2) == 1)
        if not only_female_1 and not only_female_2:
            unmatched_1 = cand_u1
            unmatched_2 = cand_u2

    # Check for conflicting distinct full tokens (len >= 3)
    conflicting_full_1 = [t for t in unmatched_1 if len(t) >= 3]
    conflicting_full_2 = [t for t in unmatched_2 if len(t) >= 3]

    # Ignore differing common Indian middle filler words (PRASAD vs SINGH, SAHA vs SHAH, ARA, etc.)
    # ONLY when at least 2 outer/core tokens matched AND unmatched tokens are purely middle fillers.
    if len(matched_1) >= 2 and len(matched_2) >= 2:
        last_m1, last_m2 = max(matched_1), max(matched_2)
        if all(t in MIDDLE_FILLER_TOKENS and i < last_m1 for i, t in enumerate(toks1) if i not in matched_1 and len(t) >= 3) and \
           all(t in MIDDLE_FILLER_TOKENS and j < last_m2 for j, t in enumerate(toks2) if j not in matched_2 and len(t) >= 3):
            return True, 92.0, f"Middle-filler equivalent match: {match_details}"

    if conflicting_full_1 and conflicting_full_2:
        if len(matched_1) >= 1 and len(matched_2) >= 1 and len(conflicting_full_1) == 1 and len(conflicting_full_2) == 1:
            a, b = conflicting_full_1[0], conflicting_full_2[0]
            # 1) Compound glued middle filler (e.g. 'NARAYANPRASAD' vs 'NARAYAN', 'KHUNNULAL' vs 'KHANNU')
            long_w, short_w = (a, b) if len(a) >= len(b) else (b, a)
            for mf in ("PRASAD", "KUMAR", "LAL", "SHANKAR", "KISHORE", "NARAYAN", "CHANDRA"):
                if long_w.endswith(mf) and len(long_w) - len(mf) >= 4:
                    stem = long_w[:-len(mf)]
                    ok_stem, _ = tokens_match(stem, short_w)
                    if ok_stem:
                        return True, 92.0, f"Glued middle-stem match ({long_w} ~ {short_w})"
            # 2) Same-surname/contextual clerical vowel/B-W glide (e.g. UMA~UAMA, AALIA~ALAIYA, BATRI~WATRI)
            # Only fires when at least one other token (e.g. surname or first name) ALREADY matched strictly.
            pa, pb = normalize_phonetic(a), normalize_phonetic(b)
            if (a[0] == b[0] and (d_func(a.lower(), b.lower()) <= 1 or fuzz.ratio(a.lower(), b.lower()) >= 72)) or (
                {a[0], b[0]} <= {"B", "V", "W"} and len(pa) >= 3 and len(pb) >= 3 and d_func(pa[1:], pb[1:]) == 0
            ):
                return True, 88.0, f"Contextual spelling/glide match ({a} ~ {b})"
        return False, 20.0, f"Conflicting distinct tokens: {conflicting_full_1} vs {conflicting_full_2}"

    # Shorter name tokens are completely covered (omitted middle name, initials, or female suffix)
    # Guard: a single-token entry matching ONLY a non-leading token (e.g. 'Bhadur' vs 'Gyan Bahadur Singh')
    # drops a distinct first name and must NOT auto-merge as an omission.
    # Exception: common religious/title prefixes like 'MOHAMMAD'/'SHAIKH'/'SYED' (e.g. 'Aseer' <-> 'MOHD ASEER').
    _prefix_non_given = {"MOHAMMAD", "MD", "MOHD", "MO", "SHAIKH", "SHEIKH", "SYED", "SAIYED", "MIRZA", "HAJI", "KAZI", "SHRI", "SMT", "KUMARI", "MISS"}
    bare_non_first_1 = (len(toks1) == 1 and len(toks2) >= 2 and (0 not in matched_2) and len(toks2[0]) >= 3 and toks2[0] not in _prefix_non_given)
    bare_non_first_2 = (len(toks2) == 1 and len(toks1) >= 2 and (0 not in matched_1) and len(toks1[0]) >= 3 and toks1[0] not in _prefix_non_given)
    if bare_non_first_1 or bare_non_first_2:
        return False, 25.0, f"Single token matches non-leading token only: {match_details}"
    if ((len(unmatched_1) == 0 and len(matched_1) > 0)
            or (len(unmatched_2) == 0 and len(matched_2) > 0)):
        return True, 95.0, f"Subset/Omission match: {match_details}"

    # Conflicting single-letter initials on both sides (e.g. 'N' vs 'R')
    initials_1 = [t for t in unmatched_1 if len(t) <= 2]
    initials_2 = [t for t in unmatched_2 if len(t) <= 2]
    if initials_1 and initials_2:
        return False, 30.0, f"Conflicting initials: {initials_1} vs {initials_2}"

    total_tokens = max(len(toks1), len(toks2))
    matched_count = len(match_details)
    sim = (matched_count / total_tokens) * 100.0 if total_tokens > 0 else 0.0
    if matched_count >= min(len(toks1), len(toks2)):
        return True, max(sim, 85.0), f"Covered match: {match_details}"

    return False, sim, f"Insufficient match: {match_details}"


def _match_single_person_str(name1: str, name2: str, extra_prefixes: set = None) -> tuple[bool, float, str]:
    """Compare two single-party strings with guardian-conflict guard and portal auto-translation fallback."""
    core1, guard1 = parse_name_and_guardian(name1)
    core2, guard2 = parse_name_and_guardian(name2)

    toks1 = tokenize_indic_name(core1 or name1, extra_prefixes, strip_relations=False)
    toks2 = tokenize_indic_name(core2 or name2, extra_prefixes, strip_relations=False)

    is_same, score, reason = _match_token_lists(toks1, toks2)
    if not is_same:
        # Bidirectional Google/Portal literal translation fallback (e.g. EARNING LION <-> KAMTA SINGH)
        tr1 = apply_portal_translation_map(core1 or name1)
        tr2 = apply_portal_translation_map(core2 or name2)
        if tr1 != (core1 or name1).upper() or tr2 != (core2 or name2).upper():
            t_toks1 = tokenize_indic_name(tr1, extra_prefixes, strip_relations=False)
            t_toks2 = tokenize_indic_name(tr2, extra_prefixes, strip_relations=False)
            tr_same, tr_score, tr_reason = _match_token_lists(t_toks1, t_toks2)
            if tr_same:
                is_same, score, reason = True, min(95.0, tr_score), f"Portal auto-translation match ({tr_reason})"

    if not is_same:
        return is_same, score, reason

    # If BOTH sides specify a father/husband/guardian, enforce guardian compatibility
    if guard1 and guard2:
        g_toks1 = tokenize_indic_name(guard1, extra_prefixes, strip_relations=False)
        g_toks2 = tokenize_indic_name(guard2, extra_prefixes, strip_relations=False)
        if g_toks1 and g_toks2:
            g_same, _, _ = _match_token_lists(g_toks1, g_toks2)
            if not g_same:
                return False, 25.0, f"Conflicting guardian/relation: {guard1} vs {guard2}"

    return True, score, reason


def _are_names_same_person_core(name1: str, name2: str, extra_prefixes: set = None) -> tuple[bool, float, str]:
    parts1 = split_joint_names(name1)
    parts2 = split_joint_names(name2)

    if len(parts1) > 1 or len(parts2) > 1:
        if len(parts1) != len(parts2):
            return False, 25.0, f"Joint beneficiary mismatch ({len(parts1)} vs {len(parts2)} parties)"
        # Order-invariant 1-to-1 match across joint parties (e.g. RAM & SHYAM vs SHYAM AND RAM)
        used = set()
        min_score = 100.0
        for p1 in parts1:
            matched_idx = None
            best_s = 0.0
            for j, p2 in enumerate(parts2):
                if j in used:
                    continue
                ok, sc, _ = _match_single_person_str(p1, p2, extra_prefixes)
                if ok and sc >= best_s:
                    matched_idx = j
                    best_s = sc
            if matched_idx is None:
                return False, 25.0, f"Joint beneficiary conflict: {parts1} vs {parts2}"
            used.add(matched_idx)
            min_score = min(min_score, best_s)
        return True, min_score, f"Joint entity match ({len(parts1)} parties)"

    return _match_single_person_str(name1, name2, extra_prefixes)



def cluster_beneficiary_names(names_with_counts: dict | list, extra_prefixes: set = None) -> dict:
    """
    Groups raw names associated with a single account into distinct beneficiary clusters
    using connected components graph analysis.

    Args:
        names_with_counts: Either a dict {raw_name: tx_count} or list [raw_names].
        extra_prefixes: Optional set of custom honorific keywords.

    Returns:
        dict: {
            "clusters": list of dicts, each representing a distinct individual:
                {
                    "canonical_name": str,
                    "cluster_id": int,
                    "tx_count": int,
                    "raw_names": list[str],
                    "aliases_str": str, # e.g. "N K Arya (4), NK ARYA (1), Nitin Arya (1)"
                },
            "is_deviation": bool (True if len(clusters) >= 2),
            "distinct_count": int (number of distinct persons),
            "max_deviation": float (0.0 to 100.0, maximum difference score between clusters),
            "name_to_cluster": dict mapping each raw_name -> cluster_id
        }
    """
    if isinstance(names_with_counts, (list, set, tuple)):
        name_counts = {str(n).strip(): 1 for n in names_with_counts if str(n).strip()}
    elif isinstance(names_with_counts, dict):
        name_counts = {str(k).strip(): int(v) for k, v in names_with_counts.items() if str(k).strip()}
    else:
        name_counts = {}

    raw_names = list(name_counts.keys())
    if not raw_names:
        return {
            "clusters": [],
            "is_deviation": False,
            "distinct_count": 0,
            "max_deviation": 0.0,
            "name_to_cluster": {}
        }

    # Build adjacency graph
    n = len(raw_names)
    adj = {name: [] for name in raw_names}
    pairwise_sims = {}

    for i in range(n):
        for j in range(i + 1, n):
            n1, n2 = raw_names[i], raw_names[j]
            is_same, score, _ = are_names_same_person(n1, n2, extra_prefixes)
            pairwise_sims[(n1, n2)] = score
            pairwise_sims[(n2, n1)] = score
            if is_same:
                adj[n1].append(n2)
                adj[n2].append(n1)

    # Connected components
    visited = set()
    components = []
    for name in raw_names:
        if name not in visited:
            comp = []
            queue = [name]
            visited.add(name)
            while queue:
                curr = queue.pop()
                comp.append(curr)
                for neighbor in adj[curr]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append(neighbor)
            components.append(comp)

    # Process clusters
    clusters = []
    name_to_cluster = {}

    for c_idx, comp in enumerate(components, 1):
        # Determine canonical name for the cluster:
        # Highest priority: full words (not initials), then highest tx_count, then length
        def _canonical_score(n_str):
            toks = tokenize_indic_name(n_str, extra_prefixes)
            full_words_cnt = sum(1 for t in toks if len(t) >= 3)
            cnt = name_counts.get(n_str, 1)
            return (full_words_cnt * 1000) + (cnt * 10) + len(n_str)

        canonical = max(comp, key=_canonical_score)
        total_tx = sum(name_counts.get(m, 1) for m in comp)

        # Aliases string (all other members in the cluster)
        aliases = []
        for m in sorted(comp, key=lambda x: name_counts.get(x, 1), reverse=True):
            if m != canonical:
                cnt = name_counts.get(m, 1)
                aliases.append(f"{m} ({cnt})" if cnt > 1 else m)
        aliases_str = ", ".join(aliases) if aliases else ""

        cluster_obj = {
            "canonical_name": canonical,
            "cluster_id": c_idx,
            "tx_count": total_tx,
            "raw_names": comp,
            "aliases_str": aliases_str,
        }
        clusters.append(cluster_obj)
        for m in comp:
            name_to_cluster[m] = c_idx

    is_deviation = len(clusters) >= 2

    # Calculate max deviation across different clusters
    max_dev = 0.0
    if is_deviation:
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                c1_names = clusters[i]["raw_names"]
                c2_names = clusters[j]["raw_names"]
                min_sim = 100.0
                for n1 in c1_names:
                    for n2 in c2_names:
                        s = pairwise_sims.get((n1, n2), 20.0)
                        if s < min_sim:
                            min_sim = s
                dev = 100.0 - min_sim
                if dev > max_dev:
                    max_dev = dev

    # Enrich each cluster with conflicting parties info
    if is_deviation:
        for cl in clusters:
            others = [f"{o['canonical_name']} ({o['tx_count']} tx)" for o in clusters if o['cluster_id'] != cl['cluster_id']]
            cl["conflicting_parties"] = ", ".join(others)
    else:
        for cl in clusters:
            cl["conflicting_parties"] = ""

    return {
        "clusters": clusters,
        "is_deviation": is_deviation,
        "distinct_count": len(clusters),
        "max_deviation": round(max_dev, 2) if is_deviation else 0.0,
        "name_to_cluster": name_to_cluster
    }


def calculate_name_deviation(name: str, baseline_primary_name: str, extra_prefixes: set = None) -> float:
    """
    Calculates semantic deviation (0.0% to 100.0%) of a specific name relative to the primary baseline name.
    - If the name is the same person (alias, initial, typo, permutation): returns 0.0% (Legitimate baseline).
    - If zero tokens overlap (completely disjoint identity, e.g. Pawan Sharma vs Nitin Kumar Arya): returns 100.0%.
    - If partial token overlap (e.g. Pawan Kumar Arya vs Nitin Kumar Arya): returns 60.0% to 80.0%.
    """
    if not name or not baseline_primary_name:
        return 0.0

    is_same, score, _ = are_names_same_person(name, baseline_primary_name, extra_prefixes)
    if is_same:
        return 0.0

    toks1 = tokenize_indic_name(name, extra_prefixes)
    toks2 = tokenize_indic_name(baseline_primary_name, extra_prefixes)

    matched_1 = set()
    matched_2 = set()
    for i, t1 in enumerate(toks1):
        for j, t2 in enumerate(toks2):
            if j in matched_2:
                continue
            is_m, _ = tokens_match(t1, t2)
            if is_m:
                matched_1.add(i)
                matched_2.add(j)
                break

    m_count = len(matched_1)
    total_tokens = max(len(toks1), len(toks2))

    if m_count == 0:
        return 100.0

    match_ratio = m_count / total_tokens if total_tokens > 0 else 0.0
    fn_mismatch = 0.0
    if toks1 and toks2:
        is_fn_m, _ = tokens_match(toks1[0], toks2[0])
        if not is_fn_m:
            fn_mismatch = 30.0

    base_dev = (1.0 - match_ratio) * 100.0
    final_dev = min(100.0, max(50.0, base_dev + fn_mismatch))
    return round(final_dev, 2)
