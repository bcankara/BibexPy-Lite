# Copied from BibexPy 2.4.4: packages/bibex_core/modules/c1_utils.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
"""Helpers for parsing C1 address fields and standardizing countries and parent institutions.

Key functions:
  - canonical_country: maps a country-name variant to its canonical English form (e.g. USA -> United States)
  - parse_c1_address: extracts the parent institution and country from a single address component
  - split_c1_addresses: splits a multi-author C1 field on ';' and strips the "[author]" prefix
  - extract_country_from_c1 / rollup_c1_to_parent: record-level batch helpers
"""

from __future__ import annotations

import re
import unicodedata

# ── Country variant -> canonical (keys are lowercase). Covers WoS variants
#    (USA, PEOPLES R CHINA, ENGLAND...) + Scopus variants (United States, China...). ──
COUNTRY_VARIANTS: dict[str, str] = {
    "usa": "United States", "u.s.a.": "United States", "u.s.a": "United States",
    "us": "United States", "u.s.": "United States", "u s a": "United States",
    "united states of america": "United States", "america": "United States",
    "united states": "United States",
    "uk": "United Kingdom", "u.k.": "United Kingdom", "great britain": "United Kingdom",
    "england": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
    "northern ireland": "United Kingdom", "north ireland": "United Kingdom",
    "united kingdom": "United Kingdom",
    "peoples r china": "China", "p r china": "China", "prc": "China",
    "peoples republic of china": "China", "china": "China", "mainland china": "China",
    "south korea": "South Korea", "korea": "South Korea", "republic of korea": "South Korea",
    "korea rep": "South Korea", "korea (south)": "South Korea",
    "north korea": "North Korea", "dprk": "North Korea",
    "russia": "Russia", "russian federation": "Russia", "ussr": "Russia",
    "turkiye": "Turkey", "türkiye": "Turkey", "turkey": "Turkey",
    "iran": "Iran", "islamic republic of iran": "Iran",
    "czechia": "Czech Republic", "czech republic": "Czech Republic",
    "netherlands": "Netherlands", "the netherlands": "Netherlands", "holland": "Netherlands",
    "uae": "United Arab Emirates", "u arab emirates": "United Arab Emirates",
    "united arab emirates": "United Arab Emirates",
    "germany": "Germany", "deutschland": "Germany", "fed rep ger": "Germany",
    "viet nam": "Vietnam", "vietnam": "Vietnam",
    "taiwan": "Taiwan", "rep of china": "Taiwan",
    "hong kong": "Hong Kong", "macau": "Macau", "macao": "Macau",
    "saudi arabia": "Saudi Arabia", "ksa": "Saudi Arabia",
    "brasil": "Brazil", "brazil": "Brazil",
    "espana": "Spain", "españa": "Spain", "spain": "Spain",
    "cote d'ivoire": "Ivory Coast", "ivory coast": "Ivory Coast",
}

# Country names already considered canonical (no change needed) — variant
# values + common single-form countries.
CANONICAL_COUNTRIES: set[str] = set(COUNTRY_VARIANTS.values()) | {
    "France", "Italy", "Japan", "Canada", "Australia", "India", "Mexico",
    "Poland", "Sweden", "Norway", "Denmark", "Finland", "Belgium", "Austria",
    "Switzerland", "Portugal", "Greece", "Ireland", "Israel", "Egypt", "Pakistan",
    "Indonesia", "Malaysia", "Thailand", "Singapore", "Philippines", "Argentina",
    "Chile", "Colombia", "Peru", "South Africa", "Nigeria", "Kenya", "Morocco",
    "Romania", "Hungary", "Ukraine", "Bulgaria", "Croatia", "Serbia", "Slovenia",
    "Slovakia", "Lithuania", "Latvia", "Estonia", "Qatar", "Kuwait", "Jordan",
    "Lebanon", "Iraq", "New Zealand", "Bangladesh", "Sri Lanka", "Nepal",
}
_CANON_LOWER = {c.lower(): c for c in CANONICAL_COUNTRIES}

# Parent-institution keywords (their presence marks an "institution")
# Parent-institution keywords — including WoS abbreviations (Inst, Hosp, Ctr, Coll...)
_ORG_KW = (
    "univ", "institut", "inst", "college", "coll", "school", "hospital", "hosp",
    "clinic", "center", "centre", "ctr", "laborator", " lab", "academy", "acad",
    "polytechnic", "polytech", "hochschule", "universidad", "universita",
    "université", "ministry", "council", "foundation", "fdn", "national", "natl",
    "research", "tech", "sch", "klinik", "spital",
)
# Sub-unit markers (NOT an institution — not preferred)
_SUBUNIT_KW = (
    "depart", "dept", "division", " div ", "faculty", " fac ", "school of",
    "section", "chair", "unit", "program", "laboratory of",
)
_POSTAL_RE = re.compile(r"\d{4,6}")
_US_STATES = {
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN","IA",
    "KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ",
    "NM","NY","NC","ND","OH","OK","OR","PA","RI","SC","SD","TN","TX","UT","VT",
    "VA","WA","WV","WI","WY","DC",
}


def _norm_country_token(token: str) -> str:
    t = str(token or "").strip().lower().rstrip(".")
    t = re.sub(r"\s+", " ", t)
    return t


def canonical_country(token: str) -> str | None:
    """Map a country variant to its canonical English name. Returns None if unknown (Tier 2)."""
    t = _norm_country_token(token)
    if not t:
        return None
    if t in COUNTRY_VARIANTS:
        return COUNTRY_VARIANTS[t]
    if t in _CANON_LOWER:
        return _CANON_LOWER[t]
    return None


# ── ISO 3166-1 alpha-2 CODE -> canonical English name. OpenAlex `country_code`
#    (US, GB, CN, IN...) -> same names as canonical_country (for consistency). ──
COUNTRY_CODE_TO_NAME: dict[str, str] = {
    "US": "United States", "GB": "United Kingdom", "CN": "China", "KR": "South Korea",
    "KP": "North Korea", "RU": "Russia", "TR": "Turkey", "IR": "Iran",
    "CZ": "Czech Republic", "NL": "Netherlands", "AE": "United Arab Emirates",
    "DE": "Germany", "VN": "Vietnam", "TW": "Taiwan", "HK": "Hong Kong", "MO": "Macau",
    "SA": "Saudi Arabia", "BR": "Brazil", "ES": "Spain", "CI": "Ivory Coast",
    "FR": "France", "IT": "Italy", "JP": "Japan", "CA": "Canada", "AU": "Australia",
    "IN": "India", "MX": "Mexico", "PL": "Poland", "SE": "Sweden", "NO": "Norway",
    "DK": "Denmark", "FI": "Finland", "BE": "Belgium", "AT": "Austria",
    "CH": "Switzerland", "PT": "Portugal", "GR": "Greece", "IE": "Ireland",
    "IL": "Israel", "EG": "Egypt", "PK": "Pakistan", "ID": "Indonesia",
    "MY": "Malaysia", "TH": "Thailand", "SG": "Singapore", "PH": "Philippines",
    "AR": "Argentina", "CL": "Chile", "CO": "Colombia", "PE": "Peru",
    "ZA": "South Africa", "NG": "Nigeria", "KE": "Kenya", "MA": "Morocco",
    "RO": "Romania", "HU": "Hungary", "UA": "Ukraine", "BG": "Bulgaria",
    "HR": "Croatia", "RS": "Serbia", "SI": "Slovenia", "SK": "Slovakia",
    "LT": "Lithuania", "LV": "Latvia", "EE": "Estonia", "QA": "Qatar",
    "KW": "Kuwait", "JO": "Jordan", "LB": "Lebanon", "IQ": "Iraq",
    "NZ": "New Zealand", "BD": "Bangladesh", "LK": "Sri Lanka", "NP": "Nepal",
    "LU": "Luxembourg", "IS": "Iceland", "CY": "Cyprus", "MT": "Malta",
    "EC": "Ecuador", "UY": "Uruguay", "VE": "Venezuela", "CU": "Cuba",
    "CR": "Costa Rica", "PA": "Panama", "BO": "Bolivia", "PY": "Paraguay",
    "TN": "Tunisia", "DZ": "Algeria", "ET": "Ethiopia", "GH": "Ghana",
    "TZ": "Tanzania", "UG": "Uganda", "CM": "Cameroon", "SN": "Senegal",
    "OM": "Oman", "BH": "Bahrain", "YE": "Yemen", "SY": "Syria",
    "AF": "Afghanistan", "KZ": "Kazakhstan", "UZ": "Uzbekistan", "AZ": "Azerbaijan",
    "GE": "Georgia", "AM": "Armenia", "BY": "Belarus", "MD": "Moldova",
    "MK": "North Macedonia", "AL": "Albania", "BA": "Bosnia and Herzegovina",
    "MM": "Myanmar", "KH": "Cambodia", "LA": "Laos", "MN": "Mongolia",
    "BN": "Brunei", "FJ": "Fiji", "PG": "Papua New Guinea", "ZW": "Zimbabwe",
    "ZM": "Zambia", "BW": "Botswana",
}


def country_from_code(cc: str) -> str | None:
    """Map an ISO 3166-1 alpha-2 country code (US, GB, CN...) to its canonical English name."""
    return COUNTRY_CODE_TO_NAME.get(str(cc or "").strip().upper())


# Country names that need no canonical form but must be recognised as countries, so that
# no second country is appended behind them (WoS abbreviations included). Kept apart from
# CANONICAL_COUNTRIES: that set drives the country tool's proposals.
_MORE_COUNTRY_NAMES = """
andorra|angola|antigua & barbuda|antigua and barbuda|bahamas|barbados|belize|benin|bhutan|
bosnia & herceg|bosnia & herzegovina|brunei darussalam|burkina faso|burundi|byelarus|cabo verde|
cape verde|cayman islands|cent afr republ|central african republic|chad|comoros|congo|
cote ivoire|dem rep congo|democratic republic of the congo|djibouti|dominica|dominican rep|
dominican republic|dr congo|east timor|el salvador|equat guinea|equatorial guinea|eritrea|
eswatini|faroe islands|fr polynesia|french guiana|gabon|gambia|greenland|grenada|guadeloupe|guam|
guatemala|guinea|guinea-bissau|guyana|haiti|honduras|jamaica|kiribati|kosovo|kyrgyzstan|lesotho|
liberia|libya|liechtenstein|macedonia|madagascar|malawi|maldives|mali|marshall islands|
martinique|mauritania|mauritius|micronesia|monaco|montenegro|mozambique|namibia|nauru|
new caledonia|nicaragua|niger|northern cyprus|palau|palestine|state of palestine|papua n guinea|
puerto rico|rep congo|republic of the congo|reunion|rwanda|saint lucia|st lucia|samoa|
san marino|sao tome and principe|seychelles|sierra leone|solomon islands|somalia|south sudan|
sudan|suriname|swaziland|syrian arab republic|tajikistan|timor-leste|togo|tonga|trinid & tobago|
trinidad & tobago|trinidad and tobago|trnc|turkmenistan|tuvalu|vanuatu|vatican|vatican city|
bermuda|
"""


def names_country(token: str) -> bool:
    """Does the last part of an address already name a country?

    Wider than canonical_country: every name COUNTRY_CODE_TO_NAME and the list above know,
    and WoS US endings such as 'NY 10016 USA.'.
    """
    t = _norm_country_token(token)
    if not t:
        return False
    if canonical_country(t) or t in _KNOWN_COUNTRY_NAMES:
        return True
    # _norm_country_token drops the final '.', so 'U.K.' arrives as 'u.k'
    return t.split()[-1] in ("usa", "u.s.a") or t in ("u.k", "u.s")


_KNOWN_COUNTRY_NAMES = frozenset(
    n.strip() for n in _MORE_COUNTRY_NAMES.split("|") if n.strip()
) | frozenset(n.lower() for n in COUNTRY_CODE_TO_NAME.values())


# Short and long forms of one country that the tools write under one name. canonical_country
# does not use them.
_COUNTRY_ALIASES = {
    name: canonical
    for canonical, names in (
        ("Bosnia and Herzegovina", "bosnia & herceg|bosnia & herzegovina|bosnia and herzegovina"),
        ("Dominican Republic", "dominican rep|dominican republic"),
        ("Democratic Republic of the Congo",
         "dem rep congo|dr congo|democratic republic of the congo"),
        ("Central African Republic", "cent afr republ|central african republic"),
        ("Papua New Guinea", "papua n guinea|papua new guinea"),
        ("Trinidad and Tobago", "trinid & tobago|trinidad & tobago|trinidad and tobago"),
        ("Syria", "syrian arab republic|syria"),
        ("Brunei", "brunei darussalam|brunei"),
    ) for name in names.split("|")
}


def country_alias(token: str) -> str | None:
    """The one name of a country that is written short and long ('Dominican Rep.'), else None."""
    return _COUNTRY_ALIASES.get(_norm_country_token(token))


def _looks_geographic(part: str) -> bool:
    p = part.strip()
    if not p:
        return True
    if _POSTAL_RE.search(p) or us_region(p):
        return True
    # a state code counts as the whole part only: 'UNIV DE CHILE' is not Delaware
    m = _STATE_PART_RE.match(p)
    return bool(m) and m.group(1).upper() in _US_STATES


_STATE_PART_RE = re.compile(r"^(?:\d{5}(?:-\d{4})?\s+)?([A-Z]{2})(?:\s+\d{4,5}(?:-\d{4})?)?\.?$", re.I)


def _fold(text: str) -> str:
    """Lowercase words without accents and punctuation, '&' as 'and', no leading 'the'."""
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().replace("&", " and ")
    s = " ".join(re.findall(r"[^\W_]+", s))
    return s[4:] if s.startswith("the ") else s


# Unambiguous institution words: if a token STARTS WITH one of these, count it as an
# institution (universit*, institut*, hospital*, college*, ...). Prefix matching is
# safe because they are long and distinctive.
_ORG_KW_PREFIX = (
    "univ", "institut", "college", "hospital", "clinic", "center", "centre",
    "laborator", "academ", "polytech", "hochschule", "universidad", "universita",
    "ministr", "council", "foundation", "klinik", "uniwers",
)
# Abbreviations / short risky words: only a FULL token may match (so that place names
# are not mistaken for institutions: 'tech'≠'Techny', 'research'≠'Research Triangle').
# NOTE: 'research'/'national'/'tech' alone are NOT institution markers (they may be
# place names: 'Research Triangle Park', 'National City'); they were not added to the
# list. 'Research Inst' is still caught via 'inst', 'Natl Univ' via 'univ'.
_ORG_KW_EXACT = (
    "inst", "coll", "hosp", "ctr", "lab", "acad", "natl", "fdn", "sch", "dept",
    "polytechnic", "school", "laboratory", "spital",
    "politecnico", "politecnica", "tecnologico", "ecole", "escuela", "vidyapeeth",
    "vidyapeetham", "vishwavidyalaya", "vishwa",
)


def _is_org(part: str) -> bool:
    """Is the component a parent institution? Unambiguous words match by prefix, while
    short/risky words match only as a FULL token. This way addresses such as
    'Research Triangle Park' (a city) or 'Techny' (a place) are not mistaken for
    institutions."""
    toks = re.findall(r"[^\W\d_]+", _fold(part))
    if not toks:
        return False
    tokset = set(toks)
    if tokset & set(_ORG_KW_EXACT):
        return True
    return any(tok.startswith(pfx) for tok in toks for pfx in _ORG_KW_PREFIX)


def _is_subunit(part: str) -> bool:
    low = part.lower()
    # 'unit' as a word only: 'UNITED ARAB EMIRATES UNIV' is not a sub-unit
    return any(re.search(r"\bunits?\b", low) if kw == "unit" else kw in low for kw in _SUBUNIT_KW)


# Parts that carry an institution word but name no institution: a bare 'University', a
# campus town ('University Park', 'Univ Pk') or a street ('University Road', '8888 Univ Dr',
# 'Avenida da Universidade'). WoS abbreviations included.
_PLACE_RE = re.compile(
    r"^(?:university|(?:(?:.*\s)?univ(?:ersity)?\s+(?:pk|park|city|station|stn|town)"
    r"|coll(?:ege)?\s+(?:pk|park|station|stn))(?:\s+[a-z]{2})?"
    # 'VIA University College' and 'AV Coll Arts' are institutions
    r"|(?:rue|calle|avenida|avda|piazza|pra[c\xe7]a|viale|rua|via(?!\s+univ(?:ersity)?\b))\s.*"
    r"|(?:av|plaza)\b(?!.*\bcoll(?:ege)?\b).*\s.*"
    r"|.*\b(?:road|rd|street|st|avenue|ave|circle|drive|dr|boulevard|blvd|way|place|pl|lane|ln"
    r"|pkwy|sq)(?:\.?\s+(?:n|s|e|w|ne|nw|se|sw|north|south|east|west|campus))?"
    r"|.*(?:strasse|straße|str\b)\.?(?:\s*\d+\s*[a-z]?)?)\.?$", re.I)
# A trailing house number marks a street, unless an institution word stands on its own
# ('Univ Paris 8').
_HOUSE_NUMBER_RE = re.compile(r"[^\W\d]\.?\s+\d{1,4}\s?[a-z]?$", re.I)
# Starts with a house number or ends in one ('1910 Univ ...', '... Univ 1'), numbered
# universities aside ('Univ Paris 8').
_NUMBERED_RE = re.compile(r"^\d+[a-z]?\s|\s\d{1,4}\s?[a-z]?\.?$", re.I)
_NUMBERED_UNIV_RE = re.compile(r"^(?:univ|university|universite|université)\s+[^\W\d].*\s\d{1,2}\.?$", re.I)
_ORG_WORD_RE = re.compile(
    r"\b(?:univ|university|universit[éàä]t?|universite|universidad|universita|inst|institut\w*"
    r"|hosp|hospital|coll|college|ctr|center|centre|lab|laborato\w*|clinic|sch|school"
    r"|acad|academy)\b", re.I)


# A university campus or a street named after the university, on folded text.
_CAMPUS_RE = re.compile(r"\b(?:ciudad|cidade|cd|unidad|campus|conjunto|recinto|zona) universitari[ao]s?\b")
_CAMPUS_PART_RE = re.compile(r"univ(?:ersity)? campus|(?:ciudad|cidade|cd|campus) univ(?: .*)?|universitari[ao]s?")
# 'Itaqui University Campus': a campus only next to a part that names a university
_NAMED_CAMPUS_RE = re.compile(r"\w+ univ(?:ersity)? campus")
_UNIV_STREET_RE = re.compile(
    r"\b(?:univerzitn[aiy]|universitatss?tr\w*|universitetsvej\w*) .*\d"
    r"|\buniversitetsk\w+(?: \w+)?? (?:emb|embankment|nab|av|pr|st|ul)\b"
    r"|\b(?:universiteto g|universite (?:bulvari|caddesi)|universiteler mah(?:allesi)?)\b")
_NAMED_UNIV_RE = re.compile(
    r"\b(?:univ|university|universidad|universidade|universite|universiteit|universita|universitat"
    r"|universitatea)\b")
_NO_NUMBER_RE = re.compile(r"\bs/n\b", re.I)


def _is_campus(part: str) -> bool:
    low = _fold(part)
    if _CAMPUS_PART_RE.fullmatch(low) or _UNIV_STREET_RE.search(low):
        return True
    # 'Campus Universitario, Universidad de X' without the comma still names the university
    return bool(_CAMPUS_RE.search(low)) and not _NAMED_UNIV_RE.search(_CAMPUS_RE.sub("", low))


def _is_place(part: str) -> bool:
    return bool(_PLACE_RE.match(part) or _is_campus(part)
                or ((_HOUSE_NUMBER_RE.search(part) or _NO_NUMBER_RE.search(part))
                    and not _ORG_WORD_RE.search(part)))


# Universities and research organisations whose name has no university word. Matched on a
# whole comma part (folded, a trailing '(...)' aside).
_KNOWN_RE = re.compile(
    r"eth z(?:u|ue)rich|epfl|tu(?: [a-z]+){1,2}|rwth(?: aachen)?|kth|ku ?leuven|ucl|mit"
    r"|virginia tech|georgia tech|insa(?: [a-z]+){0,4}|tecnologico de monterrey|dlr"
    r"|german aerospace cent(?:er|re)|deutsches zentrum fur luft und raumfahrt"
    r"|forschungszentrum julich|fraunhofer chile research|csiro")
_DLR_RE = re.compile(r"^DLR\s*[-\u2013]\s|\(DLR\)$", re.I)


def _known(part: str) -> str | None:
    """The university-level name a comma part stands for, else None. 'DLR - Institute of X',
    'Institute of X (DLR)' and 'German Aerospace Center (DLR)' stand for DLR."""
    found = _DLR_RE.search(part.strip())
    if found:
        return part.strip()[found.start():found.end()].strip("() -\u2013")
    low = _fold(re.sub(r"\s*\([^)]*\)$", "", part.strip()))
    if _KNOWN_RE.fullmatch(low):
        rest = low.partition(" ")[2]
        # the check of the rest is for heads such as TU, INSA and KTH
        if low.startswith("german ") or not (rest and (_is_org(rest) or _is_subunit(rest))):
            return part
    return None


def _has_univ_word(part: str) -> bool:
    """A university or polytechnic, in any of the usual languages."""
    return _UNIV_WORD_RE.search(_fold(part)) is not None


_UNIV_WORD_RE = re.compile(r"\b(?:univ|uniwers|politecn|polytech|vidyapeeth|vishwavidyalaya)")
_UNIVERSITY_RE = re.compile(r"\b(?:univ|uniwers|vidyapeeth|vishwavidyalaya)")
# Words that name a field or a generic purpose, never a particular institution or place.
_SUBJECTS = frozenset("""
accounting adm administration administrative advanced affairs agr agricultural agriculture and
anesthesiology appl applied architecture art artificial arts behavioral biochemistry biol biological
biology biomedical biostatistics bus business cardiology chem chemical chemistry civil clin clinical
commerce commun communication communications comp computer computing continuing data dent dental
dentistry dermatology design dev development econ economic economics educ digital education educational elect
electrical electronic electronics eng engineering engn english environm environmental epidemiology
finance financial foreign forest forestry genetics geography government grad graduate health history hlth horticulture hospitality human
humanities immunology ind industrial informat informatics information intelligence international
journalism language languages law letters liberal life linguistics logistics management marketing materials
math mathematics mech mechanical med media medical medicine mgmt microbiology music natural neurology
neuroscience nursing obstetrics oncology ophthalmology pathology pediatrics pharmaceutical pharmacy
philosophy physical physics physiology policy political professional psychiatry psychol psychological
psychology publ public radiology rehabilitation res research retailing sci science sciences soc social
sociology software sport sports statistics studies surgery syst systems tech technol technology
theology tourism transportation veterinary work
""".split())
# A part that starts with one of these is a part of an institution ...
_UNIT_HEADS = frozenset(
    "school sch faculty fac facultad department dept departamento dipartimento division div "
    "section chair unit program programme laboratory lab".split())
# ... with these only when a subject follows ('College of Charleston' is an institution)
_UNIT_HEADS_WITH_SUBJECT = frozenset("college coll centre center ctr".split())
_UNIT_TAILS = frozenset("department dept faculty division div section unit group program programme".split())


def _is_unit(part: str) -> bool:
    """Is the part only a unit (a school, department, ministry, key laboratory...)? Its name
    does not say which institution it belongs to."""
    low = _fold(part)
    if low in ("university hospital", "univ hosp"):
        return True
    if _has_univ_word(low):
        return False
    if re.search(r"\b(?:ministry|minist|ministerio|ministere|policlinic)\b|\bkey (?:\w+ )?lab", low):
        return True
    words = low.split()
    while len(words) > 1 and words[0] in ("graduate", "grad", "postgraduate"):
        words = words[1:]
    if not words:
        return False
    head, rest = words[0], words[1:]
    if head in _UNIT_HEADS or (len(words) > 1 and words[-1] in _UNIT_TAILS):
        return True
    if head in _UNIT_HEADS_WITH_SUBJECT:
        # 'Center for Forest Ecology RAS' is an institute of the academy
        if re.search(r"\b(?:academy of sciences|ras)\b", low):
            return False
        rest = rest[1:] if rest[:1] in (["of"], ["for"]) else rest
        return bool(rest) and rest[0] in _SUBJECTS
    # 'Business School', 'Medical Center'
    return (words[-1] in ("school", "sch", "college", "coll", "centre", "center", "ctr")
            and bool(words[:-1]) and all(w in _SUBJECTS for w in words[:-1]))


# Names shared by several separate institutions: only the campus tells which one is meant.
# (spellings, known campuses)
_UNIVERSITY_SYSTEMS = (
    ("university of california|univ calif|univ california",
     "berkeley|davis|irvine|los angeles|merced|riverside|san diego|san francisco|santa barbara|santa cruz"),
    ("university of texas|univ texas",
     "arlington|austin|dallas|el paso|houston|san antonio|rio grande valley|tyler"),
    ("university of illinois|univ illinois",
     "chicago|springfield|urbana|champaign|urbana champaign"),
    ("university of wisconsin|univ wisconsin",
     "madison|milwaukee|eau claire|green bay|la crosse|oshkosh|parkside|platteville|river falls|"
     "stevens point|stout|superior|whitewater"),
    ("university of north carolina|univ north carolina|univ n carolina",
     "asheville|chapel hill|charlotte|greensboro|pembroke|wilmington"),
    ("university of massachusetts|univ massachusetts", "amherst|boston|dartmouth|lowell|worcester"),
    ("university of missouri|univ missouri", "columbia|kansas city|rolla|st louis|saint louis"),
    ("university of maryland|univ maryland", "baltimore county|baltimore|college park|eastern shore"),
    ("university of michigan|univ michigan", "ann arbor|dearborn|flint"),
    ("university of minnesota|univ minnesota", "crookston|duluth|morris|rochester|twin cities|minneapolis"),
    ("university of colorado|univ colorado", "boulder|colorado springs|denver|aurora"),
    ("university of nebraska|univ nebraska", "kearney|lincoln|omaha"),
    ("university of tennessee|univ tennessee", "chattanooga|knoxville|martin|memphis"),
    ("university of alabama|univ alabama", "birmingham|huntsville|tuscaloosa"),
    ("university of arkansas|univ arkansas", "fayetteville|little rock|fort smith|pine bluff"),
    ("university of hawaii|univ hawaii", "manoa|hilo|west oahu"),
    ("university of alaska|univ alaska", "anchorage|fairbanks|juneau|southeast"),
    ("university of nevada|univ nevada", "las vegas|reno"),
    ("university of louisiana|univ louisiana", "lafayette|monroe"),
    ("university of south carolina|univ south carolina|univ s carolina",
     "aiken|beaufort|columbia|upstate"),
    ("university of washington|univ washington", "seattle|bothell|tacoma"),
    ("california state university|calif state univ|california state univ",
     "bakersfield|chico|dominguez hills|east bay|fresno|fullerton|long beach|los angeles|"
     "monterey bay|northridge|sacramento|san bernardino|san marcos|stanislaus|turlock"),
    ("state university of new york|state univ new york|suny",
     "albany|binghamton|buffalo|stony brook|oneonta|oswego|geneseo|new paltz|cortland|plattsburgh"),
    ("city university of new york|city univ new york|cuny", "brooklyn|queens|staten island|bronx"),
    ("indian institute of technology|indian inst technology|indian inst technol",
     "bombay|delhi|madras|kanpur|kharagpur|roorkee|guwahati|hyderabad|indore|bhubaneswar|dhanbad"),
    ("indian institute of management|indian inst management",
     "ahmedabad|bangalore|bengaluru|calcutta|kolkata|lucknow|indore|kozhikode|shillong|ranchi|"
     "raipur|rohtak|kashipur|trichy|tiruchirappalli|udaipur|nagpur|sambalpur|bodh gaya|amritsar"),
    ("indian institute of science education and research|indian inst science education and research|"
     "indian inst sci educ and res", "pune|kolkata|mohali|bhopal|thiruvananthapuram|tirupati|berhampur"),
    ("indian institute of information technology|indian inst information technology|"
     "indian inst informat technol", "allahabad|gwalior|jabalpur|hyderabad|sri city"),
    ("national institute of technology|national inst technology|natl inst technol",
     "tiruchirappalli|warangal|surathkal|rourkela|calicut|patna|durgapur|kurukshetra|silchar|raipur"),
    ("all india institute of medical sciences|all india inst medical sciences|all india inst med sci",
     "new delhi|bhopal|bhubaneswar|deoghar|jodhpur|patna|raipur|rishikesh|nagpur"),
    ("university of technology|univ technology|univ technol", "sydney"),
    ("universiti malaysia", "sabah|sarawak|terengganu|pahang|perlis|kelantan"),
)
_SYSTEMS = {
    name: (names.split("|")[0], frozenset(campuses.split("|")))
    for names, campuses in _UNIVERSITY_SYSTEMS for name in names.split("|")
}
_CAMPUS_ALIASES = {"la jolla": ("university of california", "san diego"),
                   "coll pk": ("university of maryland", "college park"),
                   "ultimo": ("university of technology", "sydney")}
# parts that are no campus: states, buildings
_NOT_A_CAMPUS = frozenset("""
alabama alaska arkansas california colorado hawaii illinois louisiana maryland massachusetts
michigan minnesota missouri nebraska nevada tennessee texas washington wisconsin
""".split()) | {"north carolina", "south carolina", "new york", "main campus"}
_CITY_STATES = {"washington": "DC", "new york": "NY"}
_BUILDING_RE = re.compile(r"\b(?:hall|building|bldg|floor|room|box|campus box|mail stop)\b")


def university_system(name: str) -> tuple[str, str] | None:
    """(system, campus) of a name such as 'UNIV CALIF, BERKELEY' written without the comma;
    campus is '' for the bare system name. None for every other institution."""
    words = _fold(name).split()
    for start in range(len(words)):
        for cut in range(len(words), start, -1):
            system = _system(words[start:cut], words[:start])
            if system:
                rest = words[cut:]
                return system[0], " ".join(rest[1:] if rest[:1] == ["at"] else rest)
    return None


def _system(words: list[str], before: list[str]) -> tuple[str, frozenset] | None:
    """The university system these words name. Words before them must be a unit of it:
    'Medical University of South Carolina' is a university of its own."""
    system = _SYSTEMS.get(" ".join(words))
    if before and not (system and system[0] != "university of technology"
                       and set(before) & (_UNIT_HEADS | _UNIT_HEADS_WITH_SUBJECT | {"foundation"})):
        return None
    return system


def _with_campus(institution: str, following: list[str]) -> str:
    """The name of a university system completed by the campus named behind it."""
    # the name may carry a unit in front: 'SCHOOL OF LAW UNIVERSITY OF CALIFORNIA'
    words = _fold(institution.split(",")[0]).split()
    system = next((found for i in range(len(words)) if (found := _system(words[i:], words[:i]))), None)
    if not system:
        return institution
    name, known = system
    for part in following:
        campus = re.sub(r"^at\s+|\s*\([^)]*\)$", "", part.strip(), flags=re.I)
        low = _fold(campus)
        alias = _CAMPUS_ALIASES.get(low)
        if alias and alias[0] == name:
            return f"{institution} {alias[1].upper() if institution.isupper() else alias[1].title()}"
        if low in known:
            return f"{institution} {campus}"
    first = _following_city(following)
    return f"{institution} {first}" if first else institution


def _following_city(following: list[str]) -> str | None:
    """The first of the parts behind an institution that can be its town or campus."""
    for i, part in enumerate(following):
        campus = re.sub(r"^at\s+|\s*\([^)]*\)$", "", part.strip(), flags=re.I)
        low = _fold(campus)
        # a state name is the city when its own state code follows
        state_only = low in _NOT_A_CAMPUS and not (
            low in _CITY_STATES and i + 1 < len(following)
            and following[i + 1].upper().startswith(_CITY_STATES[low]))
        if not (not low or state_only or any(c.isdigit() for c in low)
                or _is_org(campus) or _is_subunit(campus) or _is_unit(campus) or _is_place(campus)
                or _STATE_PART_RE.match(campus) or us_region(campus) or names_country(campus)
                or _BUILDING_RE.search(low) or set(low.split()) & _SUBJECTS):
            return campus
    return None


# Names that many separate institutions carry: without the town behind it, no institution.
# ('University Hospital' is a unit already.)
_GENERIC_NAMES = frozenset("""
veterans affairs medical center|veterans affairs med ctr|va medical center|va med ctr|
vet affairs med ctr|university medical center|univ med ctr|university of applied sciences|
univ appl sci|univ applied sciences|planning institute|planning inst|
instituto federal de educacao|instituto federal de educacao ciencia e tecnologia|insa|
federal institute of education|federal institute of education science and technology
""".replace("\n", "").split("|"))


# WoS writes these words abbreviated (without a dot) and starts an address with the institution
_WOS_RE = re.compile(r"\b(?:univ|inst|sch|dept|hosp|ctr|coll|technol)\b(?!\.)", re.I)


def _leads(first: str, institution: str | None) -> bool:
    """Does the first part of a WoS address name it rather than the part picked by keyword?
    A university named later stays, unless that part is a centre, institute, school or
    library of the first one."""
    if institution is None or not (_has_univ_word(institution) or _known(institution)):
        return True
    words, head = _fold(institution).split(), _fold(first)
    if _known(first) and not _has_univ_word(institution):
        return True
    return _has_univ_word(first) and (
        words[0] in ("ctr", "inst", "sch") or words[-1] == "lib" or " ".join(words).startswith(head + " "))


def split_c1_addresses(value: str) -> list[str]:
    """Split a multi-author C1 into address components; strip the '[authors]' bracket.

    Splits on ';' BUT a ';' inside square brackets [ ... ] is preserved (the author list
    "[Smith, J; Doe, A]" must not be split).
    """
    raw = str(value or "")
    if not raw.strip() or raw.strip().upper() == "NAN":
        return []
    chunks: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in raw:
        if ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == ";" and depth == 0:
            chunks.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        chunks.append("".join(buf))
    out: list[str] = []
    for chunk in chunks:
        c = re.sub(r"^\s*\[[^\]]*\]\s*", "", chunk).strip()  # remove [Author; Author]
        if c:
            out.append(c)
    return out


_QUOTED_RE = re.compile('[\u201c\u00ab"][^\u201c\u201d\u00ab\u00bb"]*[\u201d\u00bb"]')
_QUOTES = '\u201c\u201d\u00ab\u00bb"'
# Names with a comma inside: (how the name before the comma ends, how the part behind it
# starts), folded. Only pairs listed here are one name; every other comma cuts, so that a
# department is never glued to its university.
_NAME_GOES_ON = (
    ("academy for science", "technology and maritime transport"),
    ("center for study of science", "technology and policy"),
    ("center for integrated management", "water resources and water environment"),
    ("center of agroecology", "complex melioration and"),
    ("center of agroecology", "complex meliorations and"),
    ("centre for energy", "environmental and technological research"),
    ("centre for soil", "agriculture and rural ecology"),
    ("centre for weather research", "climate monitoring and diagnostics"),
    ("college of engineering", "research and technology"),
    ("federal institute of education", "science"),
    ("federal institute of education science", "and technology"),
    ("institute for casting", "composite and processing technology"),
    ("institute for forest", "snow and landscape research"),
    ("institute for informatics", "data science and biostatistics"),
    ("institute for marine", "environmental and energy research"),
    ("institute for studies in innovation", "research and education"),
    ("institute of information technology", "design and manufacturing"),
    ("institute of national", "forestry and grassland administration"),
    ("institute of tourism", "hotels and computer"),
    ("instituto de educacao", "agricultura e ambiente"),
    ("instituto federal de educacao", "ciencia e tecnologia"),
    ("instituto federal de educacao ciencia", "e tecnologia"),
    ("investigaciones forestales", "agricolas y pecuarias"),
    ("national academies of sciences", "engineering and medicine"),
    ("networking center in bioengineering", "biomaterials and nanomedicine"),
    ("research centre for energy", "climate and marine"),
    ("university of applied", "sciences and arts"),
    ("university of engineering", "science and technology"),
    ("university of information technology", "engineering and management sciences"),
)


def _continues(name: str, part: str) -> bool:
    """Is `part` the rest of the organisation name that stopped at a comma?"""
    before, after = f" {_fold(name)}", f"{_fold(part)} "
    return not _is_subunit(part) and any(
        before.endswith(f" {end}") and after.startswith(f"{start} ")
        for end, start in _NAME_GOES_ON)


def _comma_parts(raw: str) -> list[str]:
    """The comma parts of an address. Commas inside quotation marks and commas of a list
    that belongs to a name ('Institute for Science, Technology and Policy') do not cut."""
    text = _QUOTED_RE.sub(lambda m: m.group().replace(",", "\x00"), raw.replace("\u3000", ","))
    out: list[str] = []
    for part in (p.replace("\x00", ",").strip() for p in text.split(",")):
        if not part:
            continue
        if out and _continues(out[-1], part):
            out[-1] = f"{out[-1]}, {part}"
        else:
            out.append(part)
    return out


def parse_c1_address(addr: str) -> dict:
    """Extract the parent institution + country from a single address component.

    Returns: {raw, institution, country, stripped}. institution/country may be None.
    """
    raw = str(addr or "").strip()
    parts = _comma_parts(raw)
    country = None
    if parts:
        c = canonical_country(parts[-1])
        if c:
            country = c
            parts = parts[:-1]
    named = list(parts)
    # strip trailing city/state/postal components, never an institution
    while parts and _looks_geographic(parts[-1]) and not (
            _is_org(parts[-1]) and not _is_place(parts[-1])
            and not re.search(r"\d{5}|\d{4}-\d", parts[-1])):
        parts.pop()

    # rightmost first; a bare unit names no institution
    orgs = [p for p in reversed(parts) if _is_org(p) and not _is_place(p) and not _is_unit(p)]
    # next to a university, a numbered part is a street address
    numbered = [p for p in orgs if _NUMBERED_RE.search(p) and not _NUMBERED_UNIV_RE.match(p)]
    if any(_has_univ_word(p) and not _is_place(p) for p in parts if p not in numbered):
        orgs = [p for p in orgs if p not in numbered]
    campuses = [p for p in orgs if _NAMED_CAMPUS_RE.fullmatch(_fold(p))]
    if any(_has_univ_word(p) and not _is_place(p) and p not in campuses for p in parts):
        orgs = [p for p in orgs if p not in campuses]
    main = [p for p in orgs if not _is_subunit(p)]
    # 1) the rightmost part that has an institution keyword and is not a sub-unit,
    # 2) any part that has an institution keyword
    institution = (main or orgs or [None])[0]
    # a university in the same address outranks a hospital, centre, foundation...
    # (a university outranks a polytechnic school inside it too)
    for named_as in (_UNIVERSITY_RE, _UNIV_WORD_RE):
        if institution is not None and not named_as.search(_fold(institution)):
            institution = next((p for p in main if named_as.search(_fold(p))), institution)
    # a university known by a name without the word outranks an institute, centre or laboratory
    if institution is None or not _has_univ_word(institution):
        institution = next((p for p in reversed(parts) if _known(p) and not _is_place(p)),
                           institution)
    # 3) If there is no institution keyword at all, do NOT GUESS (risk of picking the
    #    city) — leave None; this address is left to Tier 2 (LLM) / manual correction,
    #    so no wrong parent institution is written.
    if (len(parts) > 1 and _WOS_RE.search(raw) and not _is_unit(parts[0])
            and not _is_place(parts[0]) and not _NUMBERED_RE.search(parts[0])
            and _leads(parts[0], institution)):
        institution = parts[0]
    if institution is not None:
        following = named[named.index(institution) + 1:]
        if not _has_univ_word(institution):
            institution = _known(institution) or institution
        institution = _with_campus(institution, following)
        if _fold(institution) in _GENERIC_NAMES:
            city = _following_city(following)
            institution = f"{institution} {city}" if city else None
    if institution and any(institution.count(a) != institution.count(b)
                           for a, b in (("\u201c", "\u201d"), ("\u00ab", "\u00bb"))) \
            or institution and institution.count('"') % 2:
        institution = institution.strip(_QUOTES + " ").translate(str.maketrans("", "", _QUOTES))

    return {"raw": raw, "institution": institution, "country": country, "stripped": parts}


def extract_country_from_c1(value: str) -> list[str]:
    """Return all raw country tokens in a C1 cell (without canonicalizing)."""
    out: list[str] = []
    for addr in split_c1_addresses(value):
        parts = [p.strip() for p in addr.split(",") if p.strip()]
        if parts:
            out.append(parts[-1])
    return out


def rollup_c1_to_parent(value: str) -> str:
    """Roll every address component of C1 up to its parent institution; keep the multi-author structure."""
    rolled: list[str] = []
    for addr in split_c1_addresses(value):
        info = parse_c1_address(addr)
        inst = info["institution"]
        country = info["country"]
        if inst and country:
            rolled.append(f"{inst}, {country}")
        elif inst:
            rolled.append(inst)
        else:
            rolled.append(addr)
    # deduplicate (preserve order)
    seen: set[str] = set()
    uniq = [x for x in rolled if not (x in seen or seen.add(x))]
    return "; ".join(uniq)


def _split_keep(value: str) -> list[str]:
    """Split on ';' (bracket-aware) BUT KEEP the '[author]' bracket.

    For the replace_* functions: the original structure (including the author bracket) must stay intact.
    Lossless: ";".join(_split_keep(value)) == value (a trailing ';' yields a final empty chunk).
    """
    chunks: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in str(value or ""):
        if ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == ";" and depth == 0:
            chunks.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    # always emit the last chunk, even when empty (trailing ';'), so ";".join(chunks) == value
    chunks.append("".join(buf))
    return chunks


def _match_case(address: str, canonical: str) -> str:
    """The canonical name in the letter case of the address it is written into: an
    all-uppercase address (converted WoS / Scopus data) gets an uppercase name, so that it
    does not end up with two spellings of the same thing. Mixed case is left alone."""
    text = re.sub(r"\[[^\]]*\]", "", address)  # the author list does not count
    if any(c.isalpha() for c in text) and not any(c.islower() for c in text):
        return str(canonical).upper()
    return canonical


_US_ENDING_RE = re.compile(r"^([A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?)\s+U\.?S\.?A\.?$", re.I)


def us_region(part: str) -> str | None:
    """State and postcode of a last part such as 'NY 10016 USA.' or 'CA USA', else None."""
    m = _US_ENDING_RE.match(str(part or "").strip())
    # territories count here only: as state codes 'VI' or 'PR' would hide other address parts
    return m.group(1) if m and m.group(1)[:2].upper() in _US_STATES | {"PR", "GU", "VI"} else None


def replace_country_in_c1(value: str, mapping: dict) -> str:
    """Replace the COUNTRY component (the rightmost comma part) of every address in C1 with the canonical one.

    mapping: {lowercase-variant: canonical}. The author bracket and other components are preserved.
    In 'NY 10016 USA.' only the country is replaced; state and postcode stay as their own part.
    """
    if not str(value or "").strip():
        return value
    out: list[str] = []
    changed = False
    for chunk in _split_keep(value):
        parts = chunk.split(",")
        if parts:
            last = parts[-1].strip()
            canon = mapping.get(last.lower())
            if canon and last and last.lower() != canon.lower():
                region = us_region(last)
                new = _match_case(chunk, canon)
                parts[-1] = f" {region}, {new}" if region else f" {new}"
                changed = True
        out.append(",".join(parts))
    return ";".join(out) if changed else value


def append_country_to_c1(value: str, append_map: dict) -> str:
    """APPEND the country to the end of addresses in C1 that do NOT name a country (not a replace).

    append_map: {key: canonical-country}; the key is the whole address (lowercase, single
    spaces, without the '[author]' bracket) or its last comma component (lowercase). An
    address whose last component already names a country (names_country) is left alone.
    ", <country>" is appended in the letter case of the address; institution and city are
    preserved.

    Usage: when a source knows the country of an institution that the address does not
    name. This way the institution name is not destroyed; the missing country is filled in.
    """
    if not str(value or "").strip():
        return value
    out: list[str] = []
    changed = False
    for chunk in _split_keep(value):
        # Temporarily strip the '[author]' bracket for matching (it is kept in the output);
        # extract_country_from_c1 also strips the bracket, so the keys match this way.
        m = re.match(r"^(\s*\[[^\]]*\]\s*)?(.*)$", chunk, re.S)
        addr = (m.group(2) or "").strip()
        last = addr.split(",")[-1].strip()
        country = append_map.get(_address_key(addr)) or append_map.get(last.lower())
        if country and last and not names_country(last):
            chunk = chunk.rstrip() + ", " + _match_case(addr, country)
            changed = True
        out.append(chunk)
    return ";".join(out) if changed else value


def _address_key(address: str) -> str:
    return re.sub(r"\s+", " ", str(address).strip()).lower()


def replace_affiliation_in_c1(value: str, variant_to_canonical: dict) -> str:
    """Reduce the affiliation components in C1 to their canonical form (affiliation apply).

    variant_to_canonical: {variant_affiliation: canonical}. Performs a component-EXACT
    match (not substring); it does not clash with the '[author]' bracket or with other
    ';'/',' components. The match is tried first on the full ';'-component, then on the
    ','-sub-component; both comparisons are whitespace/case insensitive.
    """
    if not str(value or "").strip():
        return value
    # Normalized variant -> canonical (whitespace-collapse + lower)
    norm_map = {re.sub(r"\s+", " ", str(k).strip()).lower(): v for k, v in variant_to_canonical.items()}

    def _canon(token: str):
        return norm_map.get(re.sub(r"\s+", " ", str(token).strip()).lower())

    out: list[str] = []
    changed = False
    for chunk in _split_keep(value):
        m = re.match(r"^(\s*\[[^\]]*\]\s*)?(.*)$", chunk, re.S)
        prefix = m.group(1) or ""
        addr = (m.group(2) or "").strip()
        # 1) Does the whole address match exactly?
        canon = _canon(addr)
        if canon:
            out.append(prefix + _match_case(addr, canon))
            changed = True
            continue
        # 2) Does one of the address's comma-separated components match exactly?
        parts = addr.split(",")
        replaced = False
        for i, part in enumerate(parts):
            c = _canon(part)
            if c:
                parts[i] = (" " if i > 0 and part.startswith(" ") else "") + _match_case(addr, c)
                replaced = True
        if replaced:
            changed = True
        out.append(prefix + ",".join(parts) if replaced else chunk)
    # nothing replaced: hand back the original cell byte for byte
    return ";".join(out) if changed else value


def org_rollup_address(addr: str, canonical: str) -> str:
    """The address rolled up to `canonical`, keeping its own last part (the country, or
    whatever stands in that place): 'DEPT X, UNIV Y, CITY, CHINA' -> 'UNIV Y, CHINA'.
    A last part ending in USA becomes 'USA' and a country loses its final '.'.
    A last part that is an institution, or a campus that the canonical name already ends with,
    is not repeated; a country always stays. An address already in that form comes back
    unchanged."""
    name = _match_case(addr, canonical)
    parts = [p.strip() for p in addr.split(",")]
    last = parts[-1]
    if re.search(r"\bU\.?S\.?A\.?$", last, re.I):
        last = "USA"
    elif last.endswith(".") and "." not in last[:-1] and names_country(last):
        last = last[:-1]
    if (len(parts) > 1 and last and not _is_org(last)
            and _norm_country_token(last) != _norm_country_token(name.split(",")[-1])
            and (names_country(last) or not _fold(name).endswith(" " + _fold(last)))):
        return f"{name}, {last}"
    return name


def replace_org_in_c1(value: str, variant_to_canonical: dict) -> str:
    """org_replacer for a single cell."""
    return org_replacer(variant_to_canonical)(value)


def org_replacer(variant_to_canonical: dict):
    """A function of a C1 cell that replaces its addresses with the parent institution (org
    rollup apply). The mapping is normalized once, not per cell.

    variant_to_canonical: {full_address_variant: canonical_parent_institution} (with the '[author]' bracket stripped).
    The matching address component is replaced with org_rollup_address; the '[author]'
    bracket and the blank after ';' are preserved.
    """
    # Whitespace/case-tolerant matching: the LLM may slightly alter the address text
    # (extra whitespace, letter case). Same normalization pattern as
    # replace_affiliation_in_c1.
    norm_map = {_address_key(k): v for k, v in variant_to_canonical.items()}

    def replace(value: str) -> str:
        if not str(value or "").strip():
            return value
        out: list[str] = []
        changed = False
        for chunk in _split_keep(value):
            m = re.match(r"^(\s*\[[^\]]*\]\s*|\s*)(.*)$", chunk, re.S)
            prefix, addr = m.group(1), m.group(2).strip()
            canon = norm_map.get(_address_key(addr))
            new = org_rollup_address(addr, canon) if canon else addr
            if new != addr:
                changed = True
                chunk = prefix + new
            out.append(chunk)
        return ";".join(out) if changed else value

    return replace
