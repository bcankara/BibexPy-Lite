# Copied from BibexPy 2.4.4: packages/bibex_core/xlsx2vos.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
import re

import pandas as pd

from .cr_normalize import count_refs, normalize_cr, split_refs
from .c1_utils import _split_keep
from .wos2xlsx import clean_keywords


# ── Field values shared by every export writer ──────────────────────────
# Datasets converted by different versions name some Scopus columns differently
# (ISSN / SN, PubMed ID / PM, Page start / BP, Page end / EP, Art. No. / AR);
# the helpers below read both, the WoS tag first.

# Fields holding whole numbers (or page labels), where a trailing ".0" is damage.
_NUMBER_FIELDS = frozenset((
    "PY", "VL", "IS", "PG", "NR", "TC", "Z9", "U1", "U2", "PM", "PubMed ID",
    "BP", "EP", "Page start", "Page end", "AR", "Art. No.",
))
_AUTHOR_ID = re.compile(r"\s*\(\d+\)\s*$")


def format_value(value, numeric=False):
    """A cell as one line of text: missing values (and the legacy text "nan") are "",
    whole-number floats have no ".0". ``numeric`` also repairs the text "11.0"."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value)
    if "\n" in text or "\r" in text:
        text = " ".join(part for part in re.split(r"[\r\n]+", text) if part)
    if text.strip().lower() == "nan":
        return ""
    if numeric and re.fullmatch(r"\s*\d+\.0\s*", text):
        return text.strip()[:-2]
    return text


def record_value(row, *names):
    """The first non-blank value among the columns ``names``, stripped."""
    for name in names:
        text = format_value(row.get(name), numeric=name in _NUMBER_FIELDS).strip()
        if text:
            return text
    return ""


def strip_author_ids(af):
    """AF without the "(57190000000)" Scopus author id behind each name."""
    text = format_value(af)
    if "(" not in text:
        return text
    return ";".join(_AUTHOR_ID.sub("", part) for part in text.split(";"))


def format_issn(value):
    """Every 8-character ISSN in ``value`` as NNNN-NNNN, several joined with "; ".
    Anything else is kept as it is."""
    if isinstance(value, (int, float)) and not pd.isna(value):
        value = format_value(value).zfill(8)    # a number has lost its leading zeros
    out = []
    for part in format_value(value).split(";"):
        part = part.strip()
        compact = part.replace("-", "").upper()
        if re.fullmatch(r"\d{7}[\dX]", compact):
            part = f"{compact[:4]}-{compact[4:]}"
        if part:
            out.append(part)
    return "; ".join(out)


def record_issn(row):
    """The (print) ISSN of a record: SN, else the Scopus ISSN column. A Scopus ISSN
    may be the electronic one, so a value equal to the record's EI is not the SN."""
    sn = format_issn(row.get("SN"))
    if sn:
        return sn
    ei = set(format_issn(row.get("EI")).split("; "))
    return "; ".join(v for v in format_issn(row.get("ISSN")).split("; ") if v not in ei)


def record_pages(row):
    """(begin page, end page). The page count (PG) is never a page number."""
    begin, end = record_value(row, "BP"), record_value(row, "EP")
    other = record_value(row, "Page start")
    if not end and (not begin or other in ("", begin)):
        end = record_value(row, "Page end")    # never the end of a different range
    return begin or other, end


def split_addresses(c1):
    """The addresses of a C1 cell: split on ';' outside "[authors]" brackets."""
    return [a.strip() for a in _split_keep(format_value(c1)) if a.strip()]


# A leading "[authors]" of an address, then the address itself.
_ADDRESS = re.compile(r"(\[[^\]]*\]\s*)?(.*)", re.S)


def wos_address(address):
    """An address as Web of Science writes it: no dots inside and one closing dot
    (bibliometrix looks for "COUNTRY."). A leading "[authors]" stays as it is."""
    authors, text = _ADDRESS.match(address.strip()).groups()
    text = " ".join(text.replace(".", " ").split()).replace(" ,", ",").rstrip(" ,;")
    return f"{authors or ''}{text}." if text else address.strip()


# The tags of a WoS record between PT and ER, in the order they are written.
_WOS_TAGS = ("AU AF TI SO LA DT DE ID AB C1 C3 RP EM RI OI FU FX CR NR TC Z9 U1 U2 PU PI PA "
             "SN EI J9 JI PD PY VL IS BP EP AR DI EA PG WC WE SC GA OA PM UT DA").split()


def convert_excel_to_wos(source, output_txt_path):
    """Write ``source`` (a DataFrame, or the path of an Excel workbook) as a WoS
    plain-text file. A DataFrame is not limited to Excel's 32,767 characters per
    cell and is not modified."""
    df = source if isinstance(source, pd.DataFrame) else pd.read_excel(source)

    # Map the column names according to the headers
    desired_columns = {
        "PT": "PT",           # Publication Type
        "AU": "AU",           # Authors
        "AF": "AF",           # Author Full Names
        "TI": "TI",           # Title
        "SO": "SO",           # Source
        "LA": "LA",           # Language
        "DT": "DT",           # Document Type
        "DE": "DE",           # Keywords
        "ID": "ID",           # Keywords Plus
        "AB": "AB",           # Abstract
        "C1": "C1",        # Author Address
        "C3": "C3",           # Additional Address
        "RP": "RP",           # Reprint Address
        "EM": "EM",           # Email
        "FU": "FU",           # Funding
        "FX": "FX",           # Funding Text
        "CR": "CR",       # Cited References
        "NR": "NR",           # Number of References
        "TC": "TC",           # Times Cited
        "Z9": "Z9",           # Total Times Cited
        "U1": "U1",           # Usage Count (Last 180 Days)
        "U2": "U2",           # Usage Count (Since 2013)
        "PU": "PU",           # Publisher
        "PI": "PI",           # Publisher City
        "PA": "PA",           # Publisher Address
        "SN": "SN",           # ISSN
        "EI": "EI",           # Electronic ISSN
        "J9": "J9",           # 29-Character Source Abbreviation
        "JI": "JI",           # ISO Source Abbreviation
        "PD": "PD",           # Publication Date
        "PY": "PY",           # Year Published
        "VL": "VL",           # Volume
        "IS": "IS",           # Issue
        "BP": "BP",           # Begin Page
        "EP": "EP",           # End Page
        "AR": "AR",           # Article Number
        "DI": "DI",           # DOI
        "EA": "EA",           # Early Access Date
        "PG": "PG",           # Page Count
        "WC": "WC",           # Web of Science Categories
        "WE": "WE",           # Web of Science Index
        "SC": "SC",           # Research Areas
        "GA": "GA",           # Document Delivery Number
        "OI": "OI",           # ORCID Identifiers
        "RI": "RI",           # ResearcherID Numbers
        "OA": "OA",           # Open Access
        "PM": "PM",           # PubMed ID
        "UT": "UT",           # Accession Number
        "DA": "DA"            # Date of Export
    }

    # Create empty lists to hold the values
    values_dict = {column: [] for column in desired_columns}

    # Fetch the data according to the headers
    for idx, row in df.iterrows():
        for key, header_name in desired_columns.items():
            values_dict[key].append(
                format_value(row.get(header_name), numeric=header_name in _NUMBER_FIELDS))
        # Fields that have a second source column
        values_dict["SN"][-1] = record_issn(row)
        values_dict["EI"][-1] = format_issn(row.get("EI"))
        values_dict["BP"][-1], values_dict["EP"][-1] = record_pages(row)
        values_dict["AR"][-1] = record_value(row, "AR", "Art. No.")
        values_dict["PM"][-1] = record_value(row, "PM", "PubMed ID")
        values_dict["AF"][-1] = strip_author_ids(row.get("AF"))

    with open(output_txt_path, 'w', encoding='utf-8') as file:
        # File header (written once)
        file.write("FN Clarivate Analytics Web of Science\n")
        file.write("VR 1.0\n\n")

        # Write the information for each record to the file. Like Web of Science,
        # a tag is written only when it has a value: an empty "CR " or "J9 " line
        # is read as a value by bibliometrix. The other way round, without an AU, DE
        # or ID line it counts an author or a keyword named "NA", and it cannot open
        # a file in which no record at all has a C1 or a PY.
        always = {"AU", "DE", "ID"}
        always.update(t for t in ("C1", "PY") if not any(v.strip() for v in values_dict[t]))
        for idx in range(len(df)):
            record = {tag: values[idx] for tag, values in values_dict.items()}
            # Every record starts with PT
            file.write(f"PT {record['PT'] or 'J'}\n")

            # Scopus-format references are rewritten into WoS reference grammar
            # first; without that, VOSviewer and every other WoS-file consumer
            # fails to key on author/year/volume/page. Already-WoS cells are
            # returned untouched and the call is idempotent.
            cr = normalize_cr(record['CR'])
            # If NR is empty or 0 while CR is filled, count from CR: WoS readers use NR
            # as the reference count. NR=0 + filled CR is the wrong value seen in the
            # scopus_fallback rows of old merges.
            if record['NR'].strip() in ("", "None", "0") and cr:
                record['NR'] = str(count_refs(cr))

            # Fields with one value per line. C1 lists the addresses of the record,
            # not one per author, so no "[author]" prefix is made up.
            record['AU'] = [a.strip() for a in record['AU'].split(';') if a.strip()]
            record['AF'] = [a.strip() for a in record['AF'].split(';') if a.strip()]
            record['C1'] = [wos_address(a) for a in split_addresses(record['C1'])]
            record['CR'] = split_refs(cr) if cr else []
            for tag in ('DE', 'ID'):
                record[tag] = clean_keywords(record[tag])

            for tag in _WOS_TAGS:
                value = record[tag]
                lines = value if isinstance(value, list) else [value] if value.strip() else []
                if not lines and tag in always:
                    lines = [""]
                for n, line in enumerate(lines):
                    file.write(f"{'   ' if n else tag + ' '}{line}\n")

            # Every record ends with ER
            file.write("ER\n\n")

        # End of file
        file.write("EF\n")

    print(f"Successfully converted file to WoS format: '{output_txt_path}'")
