# Copied from BibexPy 2.4.4: packages/bibex_core/modules/api_utils.py, apps/api/services/disambiguation/similarity.py, apps/api/services/smart_merger.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter
from typing import Any, Optional

import pandas as pd

from .c1_utils import names_country
from .dataset import UID_COL


# ── from packages/bibex_core/modules/api_utils.py

# ── Text normalization ──────────────────────────────────────────────────────────
_INLINE_TAG_RE = re.compile(
    r"</?(?:i|b|u|em|strong|sub|sup|sc|tt|span|italic|bold|underline|small|big|math|inline-formula|"
    r"mml:[\w-]+|jats:(?:italic|bold|sub|sup|underline|sc|monospace))(?:\s[^<>]*)?/?>", re.I)


_ANY_TAG_RE = re.compile(r"</?[A-Za-z][^<>]{0,200}>")


_FOLD_TABLE = str.maketrans({
    "ß": "ss", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
    "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ı": "i", "þ": "th", "Þ": "Th", "ð": "d", "Ð": "D",
})


# Apostrophes are dropped (not turned into spaces); U+FFFD is what a broken apostrophe
# looks like in mis-decoded WoS/Scopus exports.
_APOSTROPHES = dict.fromkeys(map(ord, "'\u2019\u2018\u02bc`\u00b4\ufffd"), None)


_ROMAN = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8",
    "ix": "9", "x": "10", "xi": "11", "xii": "12", "xiii": "13", "xiv": "14", "xv": "15",
    "xvi": "16", "xvii": "17", "xviii": "18", "xix": "19", "xx": "20",
}


_MARKER_WORDS = {
    "erratum": "erratum", "errata": "erratum", "corrigendum": "corrigendum",
    "corrigenda": "corrigendum", "correction": "correction", "corrections": "correction",
    "comment": "comment", "comments": "comment", "commentary": "commentary",
    "reply": "reply", "replies": "reply", "response": "response", "responses": "response",
    "retraction": "retraction", "retracted": "retracted", "withdrawn": "withdrawn",
    "editorial": "editorial", "addendum": "addendum", "letter": "letter", "letters": "letter",
    "rebuttal": "rebuttal", "rejoinder": "rejoinder", "erratas": "erratum",
    "berichtigung": "erratum", "rectificatif": "erratum", "rectificativo": "erratum",
    "duzeltme": "erratum", "duzeltmesi": "erratum",
}


_MARKER_PHRASES = (
    ("book review", "book review"), ("review of", "review of"),
    ("expression of concern", "expression of concern"),
    ("author correction", "author correction"), ("publisher correction", "publisher correction"),
    ("duplicate publication", "duplicate publication"), ("fe de erratas", "erratum"),
    ("supporting information", "supporting information"),
)


def _strip_markup(raw) -> str:
    """HTML entities, HTML/MathML tags and LaTeX commands out of a title."""
    s = html.unescape(str(raw or ""))
    s = _INLINE_TAG_RE.sub("", s)
    s = _ANY_TAG_RE.sub(" ", s)
    if "\\" in s:
        s = re.sub(r"\\[A-Za-z]+\*?", " ", s)
        s = re.sub(r"[{}$^]", "", s)
    return s


def _fold(s: str) -> str:
    """Accent/ligature fold to ASCII where one exists; letters of other scripts are KEPT."""
    s = s.translate(_FOLD_TABLE)
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _norm_text(raw) -> str:
    """Markup-free, accent-folded, lowercase text where every non-word run is one space."""
    s = _fold(_strip_markup(raw)).casefold().translate(_APOSTROPHES)
    s = s.replace("&", " and ")
    return re.sub(r"[\W_]+", " ", s).strip()


def _tokens(raw) -> list:
    """Normalized tokens with standalone roman numerals I-XX turned into arabic."""
    return [_ROMAN.get(t, t) for t in _norm_text(raw).split()]


def _markers(tokens) -> frozenset:
    found = {_MARKER_WORDS[t] for t in tokens if t in _MARKER_WORDS}
    text = " " + " ".join(tokens) + " "
    for phrase, canon in _MARKER_PHRASES:
        if f" {phrase} " in text:
            found.add(canon)
    return frozenset(found)


# ── from apps/api/services/disambiguation/similarity.py

def normalize_name(s: str) -> str:
    """ASCII transliteration + lowercase + single spaces.

    Letters without a decomposition take their usual spelling (SØRENSEN, SÆTRA, ŁUKASZ) and
    an apostrophe separates nothing: O'DEA is ODEA.
    """
    if not s:
        return ""
    s = str(s).translate(_FOLD_TABLE).translate(_APOSTROPHES)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def jaro(s1: str, s2: str) -> float:
    if s1 == s2:
        return 1.0
    if not s1 or not s2:
        return 0.0
    match_dist = max(len(s1), len(s2)) // 2 - 1
    if match_dist < 0:
        match_dist = 0
    s1_matches = [False] * len(s1)
    s2_matches = [False] * len(s2)
    matches = 0
    for i, c in enumerate(s1):
        start = max(0, i - match_dist)
        end = min(i + match_dist + 1, len(s2))
        for j in range(start, end):
            if s2_matches[j] or s2[j] != c:
                continue
            s1_matches[i] = s2_matches[j] = True
            matches += 1
            break
    if matches == 0:
        return 0.0
    t = 0
    k = 0
    for i in range(len(s1)):
        if not s1_matches[i]:
            continue
        while not s2_matches[k]:
            k += 1
        if s1[i] != s2[k]:
            t += 1
        k += 1
    t /= 2
    return (matches / len(s1) + matches / len(s2) + (matches - t) / matches) / 3


def jaro_winkler(s1: str, s2: str, p: float = 0.1) -> float:
    """Jaro-Winkler similarity [0, 1]. Gives a bonus for prefix matches."""
    j = jaro(s1, s2)
    prefix = 0
    for c1, c2 in zip(s1[:4], s2[:4]):
        if c1 == c2:
            prefix += 1
        else:
            break
    return j + prefix * p * (1 - j)


def name_initials(full: str) -> tuple[str, str]:
    """From a bibliometric author name (surname FIRST), return surname + initials.

        'Smith, John A'   -> ('smith', 'ja')
        'Smith J A'       -> ('smith', 'ja')
        'van der Berg, J' -> ('van der berg', 'j')

    NOTE: The WoS/Scopus AU field writes the surname first. The old 'longest
    token = surname' heuristic picked the wrong surname for names like
    'Jones, Robert' (given name longer than the surname) and spread the same
    person across different blocks — fixed.
    """
    raw = str(full or "")
    if "," in raw:
        # "Surname, Given ..." — the part before the comma is the surname, the part after it is the source of the initials
        surname_part, _, given_part = raw.partition(",")
        surname = normalize_name(surname_part)
        initials = "".join(t[0] for t in normalize_name(given_part).split() if t)
        if surname:
            return surname, initials
    # No comma: "Surname Initials" — the first token is the surname, the rest are initials
    parts = normalize_name(raw).split()
    if not parts:
        return "", ""
    return parts[0], "".join(p[0] for p in parts[1:] if p)


# ── from apps/api/services/smart_merger.py

# References (verified against Crossref):
# - Caputo, A., & Kargina, M. (2022). A user-friendly method to merge Scopus and
#   Web of Science data during bibliometric analysis. Journal of Marketing
#   Analytics, 10(1), 82–88. https://doi.org/10.1057/s41270-021-00142-7
# - Kasaraneni, H., & Rosaline, S. (2024). Automatic merging of Scopus and Web of
#   Science data for simplified and effective bibliometric analysis. Annals of
#   Data Science, 11(3), 785–802. https://doi.org/10.1007/s40745-022-00438-0
#
# These rules are FIXED — they cannot be changed from the UI, for academic
# reproducibility. Smart Merge v1.0 must produce the same result on each dataset.
FIELD_PREFERENCES: dict[str, str] = {
    # WoS-preferred (citation metrics and reference lists are cleaner in WoS)
    "TC": "wos",          # times cited
    "CR": "wos",          # cited references
    "NR": "wos",          # number of references
    # Row identity: while matching, every source row carries a TEMPORARY id ("w3" / "s7",
    # never persisted); a matched pair keeps the WoS row's id (merge_pair_with_preferences
    # handles it without logging a conflict). The final sequential keys 1..N are assigned
    # when the final frame is assembled (_assign_final_keys).
    "UID": "wos",
    # Scopus-preferred (abstracts and author lists are more complete in Scopus)
    "AB": "scopus",       # abstract
    "AU": "scopus",       # author short
    "AF": "scopus",       # author full
    "C1": "scopus",       # affiliations
    # Union (union of both, joined with ; and deduplicated)
    "DE": "union",        # author keywords
    "ID": "union",        # keywords plus
    # Cross-fill (if one is empty, fill it from the other)
    "WC": "cross_fill_wos_first",
    "SC": "cross_fill_wos_first",
}


DEFAULT_PREFERENCE = "wos_first"  # for all other fields


# Threshold constants
TITLE_EXACT_THRESHOLD = 0.92          # Stage 3


TITLE_BORDERLINE_LOW = 0.80           # Stage 5 lower bound


YEAR_TOLERANCE = 1                    # ±1 year


JOURNAL_SIMILARITY = 0.90             # Stage 4


COMMON_TITLE = 5                      # more often on a side: look only at the same journal or surname


OTHER_AUTHOR_LIMIT = 3                # review pairs under another first author, per record


# Stopwords for title normalization
STOPWORDS: set[str] = {
    "the", "a", "an", "of", "in", "on", "and", "or", "for", "to", "with",
    "by", "from", "as", "at", "is", "are", "was", "were", "be", "been",
}


_DOI_PREFIX_RE = re.compile(r"^https?://(dx\.)?doi\.org/", re.IGNORECASE)


# Underscore + the Unicode dash family (hyphen, non-breaking hyphen,
# figure/en/em/horizontal dash) are folded into a single canonical '-'
# character.
_DOI_SEP_RE = re.compile(r"[_\u2010-\u2015]")


_PUNCT_RE = re.compile(r"[^a-z0-9 ]+")


_WS_RE = re.compile(r"\s+")


_ISSN_RE = re.compile(r"[^0-9Xx]")


# Scopus appends the title in the original language: 'TITLE; [TITULO]'
_ORIGINAL_TITLE_RE = re.compile(r"\s*;\s*\[[^\[\]].*\]\s*$", re.DOTALL)


def _to_str(v: Any) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _present(v: Any) -> bool:
    """Is an IDENTIFIER value actually filled in? (None / NaN / "" / "nan" → False)

    "Empty" turns into three different things depending on the pandas version:
    None (object dtype), NaN (pandas 3's `str` dtype — and NaN is TRUTHY) and
    "" / "nan" (xlsx round-trip). A bare `if v` check treats NaN as filled and
    considers empty identifiers equal to each other; this causes records
    without a DOI to be collected under a single key and deleted, and genuine
    DOI-less ↔ DOI-bearing pairs to be vetoed.
    Identifier comparisons (DOI/PMID/UT/ISSN) use ONLY this helper.
    """
    if v is None:
        return False
    try:
        if pd.isna(v):
            return False
    except (TypeError, ValueError):
        pass
    s = str(v).strip()
    return s != "" and s.lower() not in ("nan", "none", "null")


def _clean_num(v: Any) -> str:
    """Comparison form of a numeric field (VL/BP/PG): '100.0' → '100'."""
    s = _to_str(v)
    if re.fullmatch(r"\d+\.0+", s):
        return s.split(".", 1)[0]
    return s


def normalize_doi(raw: Any) -> Optional[str]:
    """Reduce a DOI to its canonical form.

    Examples:
      'https://doi.org/10.1234/ABC'  → '10.1234/abc'
      'http://dx.doi.org/10.x'        → '10.x'
      '10.1234/abc/'                  → '10.1234/abc'
      '10.4103/jgid.jgid_12_19'       → '10.4103/jgid.jgid-12-19'
    """
    s = _to_str(raw)
    if not s:
        return None
    s = s.lower()
    # In dirty data, prefixes can be stacked ('doi:', a doubled
    # 'https://doi.org/'); strip them until the string stops changing. 4 rounds
    # practically cover every combination.
    for _ in range(4):
        prev = s
        s = _DOI_PREFIX_RE.sub("", s)
        s = re.sub(r"^doi\s*:\s*", "", s)
        s = re.sub(r"^doi\.org/", "", s)
        if s == prev:
            break
    s = s.rstrip("/. \t")
    # Separator folding: DOIs are compared in CANONICAL form, because the
    # indexers write the separator differently — WoS gives the same article as
    # '10.4103/jgid.jgid_12_19', Scopus as '10.4103/jgid.jgid-12-19'.
    # It is practically unheard of for a registrant to issue two DOIs that
    # differ ONLY by '_' vs '-' for DIFFERENT works; by contrast, the existing
    # behavior effectively bans genuine pairs: the moment doi_conflict()
    # returns True, the pair is vetoed without even being able to enter the
    # borderline queue (the decisive DOI rule operates on the canonical form).
    s = _DOI_SEP_RE.sub("-", s)
    if not s.startswith("10."):
        return None
    return s


def normalize_title(raw: Any) -> str:
    """Reduce a title to its canonical form.

    Original-language title out → markup out → Unicode NFKD → ASCII → lower → punct strip
    → stopwords. This is a comparison key only: the record keeps its title.
    """
    s = _to_str(raw)
    s = _ORIGINAL_TITLE_RE.sub("", s) or s
    if not s:
        return ""
    # HTML / MathML / LaTeX markup ('<i>', 'CO<sub>2</sub>'), and the multiplication sign
    s = _strip_markup(s).replace("\u00d7", "x")
    # Unicode normalize; letters without a decomposition (ø, ß, ł) by their usual spelling
    s = s.translate(_FOLD_TABLE).translate(_APOSTROPHES)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = _PUNCT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip()
    # Stopword removal
    tokens = [t for t in s.split() if t not in STOPWORDS]
    return " ".join(tokens)


def normalize_year(raw: Any) -> Optional[int]:
    """'2023.0' / '2023' / 2023 → 2023; invalid values → None."""
    s = _to_str(raw)
    if not s:
        return None
    try:
        n = int(float(s))
        if 1900 <= n <= 2100:
            return n
        return None
    except (ValueError, TypeError):
        return None


def normalize_author_surname(raw: Any) -> str:
    """Normalize the first author's surname to uppercase ASCII.

    WoS 'Smith J;Lee K' and Scopus 'Smith, John A.;Lee, Kim' both give 'SMITH'.
    Returns '' if empty.
    """
    s = _to_str(raw)
    if not s:
        return ""
    # First author
    first = re.split(r"[;|]", s, maxsplit=1)[0]
    # Scopus format: 'Smith, John A.' → 'Smith John A'
    first = first.replace(",", " ")
    surname, _initials = name_initials(first)
    return surname.upper()


def normalize_journal(raw: Any) -> str:
    """Comparison form of a journal name, without the country Scopus adds to tell namesakes
    apart: 'Electronics (Switzerland)'."""
    name = _to_str(raw)
    m = re.search(r"\s*\(([^()]+)\)$", name)
    if m and m.start() and names_country(m.group(1).split(",")[-1]):
        name = name[:m.start()]
    return normalize_title(name)


def normalize_issn(raw: Any) -> Optional[str]:
    """Reduce an ISSN to the 8-character (digits + X) form; invalid → None."""
    s = _to_str(raw)
    if not s:
        return None
    s = _ISSN_RE.sub("", s.upper())
    if len(s) == 8:
        return s
    return None


def _issn_set(*values: Any) -> Optional[frozenset]:
    """All valid ISSNs of the given cells (each may be a "; " list or a set); none → None."""
    found: set[str] = set()
    for value in values:
        if isinstance(value, (set, frozenset)):
            found |= value
            continue
        for part in _to_str(value).split(";"):
            issn = normalize_issn(part)
            if issn:
                found.add(issn)
    return frozenset(found) or None


def normalize_id_token(raw: Any) -> Optional[str]:
    """Normalize a generic token such as PMID / UT: lowercase, whitespace strip.
    A number column read back from xlsx ('123.0') equals its text form ('123').
    """
    s = _clean_num(raw)
    if not s:
        return None
    s = s.lower().strip()
    return s or None


def build_blocks(df: pd.DataFrame) -> dict[tuple[Optional[int], str], list[int]]:
    """key = (year, surname[0]) → list of row indices.

    If year is None, the row falls into the (None, surname[0]) block.
    If surname is empty, it falls into the (year, '') block.
    """
    blocks: dict[tuple[Optional[int], str], list[int]] = {}
    for idx, row in df.iterrows():
        year = row.get("_norm_year")
        surname = row.get("_norm_surname", "")
        first_letter = surname[0] if surname else ""
        key = (year, first_letter)
        blocks.setdefault(key, []).append(int(idx))
    return blocks


def dedup_within_source(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Eliminate identifier duplicates WITHIN the same source (UT/EID and DOI).

    Overlapping export files can bring in the same record twice (the same WoS
    UT), or two rows with the same DOI may exist. Cross-source matching only
    looks at WoS↔Scopus, so these were not being caught; moreover, with an
    in-source copy present, the greedy 1-1 matching left the second copy
    unmatched. In each identifier group the FULLEST row (the one with the
    highest number of non-empty cells) is kept.

    Returns: (deduplicated df — original index preserved, number of rows removed)
    """
    if df.empty:
        return df, 0
    # The completeness score is computed COLUMN BY COLUMN: df.astype(str)
    # materializes a string copy of the whole frame in one go (hundreds of MB
    # on a 100k-row object frame, and the single most intense numpy/SIMD burst
    # in the pipeline). Accumulating per column gives the same result with a
    # much lower peak memory.
    richness = pd.Series(0, index=df.index, dtype="int64")
    for col in df.columns:
        s = df[col]
        richness += s.notna().astype("int64") + (s.astype(str) != "").astype("int64")
    drop: set = set()
    for key_col in ("_norm_ut", "_norm_doi"):
        if key_col not in df.columns:
            continue
        best_for: dict[str, Any] = {}
        for idx in df.index:
            if idx in drop:
                continue
            v = df.at[idx, key_col]
            if not _present(v):
                continue
            prev = best_for.get(v)
            if prev is None:
                best_for[v] = idx
            elif richness[idx] > richness[prev]:
                drop.add(prev)
                best_for[v] = idx
            else:
                drop.add(idx)
    if not drop:
        return df, 0
    return df.loc[~df.index.isin(drop)], len(drop)


_DOI_SEP_CHARS = frozenset("-._")


def _doi_sep_profile(suffix: str) -> tuple[str, dict[int, str]]:
    """Split a DOI suffix into a (separator-free core, position→separator) pair."""
    core: list[str] = []
    gaps: dict[int, str] = {}
    for ch in suffix:
        if ch in _DOI_SEP_CHARS:
            gaps[len(core)] = gaps.get(len(core), "") + ch
        else:
            core.append(ch)
    return "".join(core), gaps


def doi_separator_variants(canon_a: Optional[str], canon_b: Optional[str]) -> bool:
    """Do two CANONICAL DOIs differ only in separator spelling?

    The decisive-DOI rule stays in place: records whose normalized DOIs differ
    are different publications. The only exception is an indexer spelling the
    same DOI differently — '10.7189/jogh.12-05057' and '10.7189/JOGH.12.05057'
    are the same article. For such a pair the veto is lifted; but the DOI IS NOT
    COUNTED AS EVIDENCE, and the pair must get its evidence from the
    title+year+author stages (it never yields Stage 1).

    The rule is DELIBERATELY narrow. Deleting all separators and comparing
    (the skeleton approach) collides genuine and DIFFERENT publications: in a
    measurement, 34 verified pairs were found in Physical Review where the
    volume|page boundary shifts — '…/physrevc.5.350' (Michaud 1972, volume 5,
    p.350) and '…/physrevc.53.50' (Awasthi 1996, volume 53, p.50) are both
    registered, entirely separate articles. Therefore:
      • the registrant prefix (before the first '/') must be identical,
      • the core without separators must be identical,
      • every differing separator position must be either a one-to-one
        substitution (- ↔ . ↔ _), or an insertion/deletion at an internal
        boundary where at least one neighbor is NOT a digit.
    Separator insertion/deletion between two digits, insertion/deletion at an
    edge, and '--' ↔ '-' are REJECTED. Measurement: 34 of 34 different-publication
    pairs are rejected, 10 of 10 genuine spelling-difference pairs are accepted,
    0 false positives across 32,454 candidates.
    """
    if not canon_a or not canon_b or canon_a == canon_b:
        return False
    pa, _, sa = canon_a.partition("/")
    pb, _, sb = canon_b.partition("/")
    if pa != pb or not sa or not sb:
        return False
    ca, ga = _doi_sep_profile(sa)
    cb, gb = _doi_sep_profile(sb)
    if ca != cb:
        return False
    for i in set(ga) | set(gb):
        x, y = ga.get(i, ""), gb.get(i, "")
        if x == y:
            continue
        if len(x) == 1 and len(y) == 1:
            continue                      # one-to-one substitution: safe
        if len(x) > 1 or len(y) > 1:
            return False                  # '--' ↔ '-'
        if i == 0 or i == len(ca):
            return False                  # insertion/deletion at an edge
        if ca[i - 1].isdigit() and ca[i].isdigit():
            return False                  # digit|digit: partitioning shift
    return True


def _informative(title: str) -> bool:
    """Titles such as "Editorial" or "Preface" belong to many publications."""
    return len(title.split()) >= 3 or len(title) >= 15


def _numbered_apart(a: str, b: str) -> bool:
    """Do two normalized titles differ only in numbers or single letters ("Part I" /
    "Part II", yearly reports)?"""
    if a.replace(" ", "") == b.replace(" ", ""):
        return False
    x, y = (Counter(_ROMAN.get(t, t) for t in title.split()) for title in (a, b))
    diff = (x - y) + (y - x)
    return bool(diff) and all(t.isdigit() or len(t) == 1 for t in diff)


# WoS names the corrected article this way: "Title (vol 12, pg 45, 2017)"
_VOLUME_NOTE_RE = re.compile(r"\(\s*vol\.?\s*\d+\s*,.*\)\s*\.?\s*$", re.IGNORECASE | re.DOTALL)


# Document types of a notice. Letter, Note and Editorial Material are used differently by
# the two databases and say nothing.
_NOTICE_TYPES = frozenset({"correction", "erratum", "corrigendum", "retraction"})


# One notice is an "erratum" in one database and a "correction" in the other
_CORRECTION_WORDS = frozenset({"correction", "erratum", "corrigendum"})


def _notice_apart(w: dict, s: dict) -> bool:
    """Is one record a correction, a reply or the like, and the other one not (or another
    kind of it)?"""
    def signs(rec: dict) -> tuple[bool, frozenset, bool]:
        title = _to_str(rec.get("TI")) or _to_str(rec.get("_norm_title"))
        return (
            bool(_NOTICE_TYPES.intersection(_tokens(_to_str(rec.get("DT"))))),
            _markers(_tokens(title)),
            bool(_VOLUME_NOTE_RE.search(title)),
        )

    (w_type, w_words, w_note), (s_type, s_words, s_note) = signs(w), signs(s)
    if w_type and s_type:
        return w_words - _CORRECTION_WORDS != s_words - _CORRECTION_WORDS
    return w_type != s_type or w_words != s_words or w_note != s_note


def _number_form(v: Any) -> str:
    """Comparison form of a volume or issue: '05' = '5', '1/2' = '1-2'."""
    s = re.sub(r"\s*[-/\u2010-\u2015]+\s*", "-", _clean_num(v).lower())
    return re.sub(r"\d+", lambda m: str(int(m.group())), s)


_DATE_VOLUME_RE = re.compile(r"(?:19|20)\d\d-[a-z]{3}")


def _same_number(a: Any, b: Any) -> Optional[bool]:
    """Do two volumes or issues agree? None when a side is empty or one of them only says
    more or something else: '8691' / '8691 LNCS', '5' / '5 SUPPL.', '3' / '3-4', '12' /
    'ahead-of-print', '30' / '2017-December' (the date Scopus gives as a volume)."""
    a, b = _number_form(a), _number_form(b)
    if not a or not b:
        return None
    if a == b:
        return True
    (x, x_word), (y, y_word) = ((re.findall(r"\d+", v), re.sub(r"[^a-z]", "", v)) for v in (a, b))
    if bool(x) != bool(y) or bool(_DATE_VOLUME_RE.match(a)) != bool(_DATE_VOLUME_RE.match(b)):
        return None
    if not x_word and not y_word:
        return None if set(x) <= set(y) or set(y) <= set(x) else False
    # 'S1' may be 'SUPPL. 1', but '12A' and '12B' are two volumes
    same_word = x_word.startswith(y_word) or y_word.startswith(x_word)
    return None if same_word and (x[:len(y)] == y or y[:len(x)] == x) else False


def _same_page(w: dict, s: dict) -> Optional[bool]:
    """Do start page or article number agree? Article numbers come first: Scopus may add
    'page start 1' to them. They are written differently ('P030' / '30'), so their digits
    are compared. A page and an article number may be equal, but a difference says nothing."""
    def digits(v: str) -> str:
        return re.sub(r"\D", "", v).lstrip("0") or v

    w_bp, s_bp, w_ar, s_ar = (_clean_num(r.get(c, "")).lower() for c in ("BP", "AR") for r in (w, s))
    if w_ar and s_ar:
        if digits(w_ar) == digits(s_ar):
            return True
        return bool(w_bp) and w_bp == s_bp and w_bp != "1"
    if w_bp and s_bp:
        # One database numbers the pages of each article on its own, from 1: that says nothing
        if w_bp != s_bp and "1" in (w_bp, s_bp):
            return None
        return w_bp == s_bp
    a, b = w_bp or w_ar, s_bp or s_ar
    return True if a and b and digits(a) == digits(b) else None


def _year_as_volume(rec: dict) -> bool:
    """Is the volume just the record's publication year? Scopus writes that for some journals."""
    volume = _clean_num(rec.get("VL", ""))
    return bool(re.fullmatch(r"(?:19|20)\d\d", volume)) and volume == _clean_num(rec.get("PY", ""))


def _first_page(w: dict, s: dict) -> bool:
    """Do both records start at page or article number 1?"""
    return all((_clean_num(r.get("BP", "")) or _clean_num(r.get("AR", ""))) == "1" for r in (w, s))


def _place_agreement(w: dict, s: dict, same_journal: bool = True) -> dict[str, Optional[bool]]:
    """Volume, issue and page (BP): equal, different, or None when that is not known.

    Page 1 against another page, and the year given as the volume, say nothing within one
    journal only: in two journals they tell a conference paper from its journal version.
    """
    place = {
        "VL": _same_number(w.get("VL", ""), s.get("VL", "")),
        "IS": _same_number(w.get("IS", ""), s.get("IS", "")),
        "BP": _same_page(w, s),
    }
    if not same_journal:
        pages = {_clean_num(r.get("BP", "")) for r in (w, s)}
        if place["BP"] is None and "1" in pages and len(pages - {""}) == 2:
            place["BP"] = False
        return place
    # A year given as the volume against a real volume number is no disagreement
    w_dated, s_dated = _year_as_volume(w), _year_as_volume(s)
    if place["VL"] is False and w_dated != s_dated:
        place["VL"] = None
        # The real volume may then stand in the issue field of the dated record
        dated, other = (w, s) if w_dated else (s, w)
        if _same_number(dated.get("IS", ""), other.get("VL", "")):
            place["IS"] = None
    return place


def _same_article_elsewhere(w: dict, s: dict) -> bool:
    """One article under a renamed journal: the same year, a (nearly) equal title, the same
    volume and start page, and no other issue. Page 1 is no such evidence: it may come from
    numbering each article on its own."""
    title, other = w.get("_norm_title") or "", s.get("_norm_title") or ""
    year = w.get("_norm_year")
    if year is None or year != s.get("_norm_year") or not (_informative(title) and _informative(other)):
        return False
    place = _place_agreement(w, s)
    return bool(place["VL"] and place["BP"] and place["IS"] is not False and not _first_page(w, s)
                and jaro_winkler(title, other) >= TITLE_EXACT_THRESHOLD)


def _first_author_words(rec: dict) -> set[str]:
    first = re.split(r"[;|]", _to_str(rec.get("AU")), maxsplit=1)[0]
    return {word for word in normalize_title(first).split() if len(word) >= 3}


def compute_match(w: dict, s: dict) -> Optional[dict]:
    """5-stage matching decision.

    Returns: None (no match) or {stage, stage_label, confidence, reason, doi, doi_variant,
    jw_title, year_diff, surname_match}; the title stages add `place` (how many of volume,
    issue and start page agree, minus those that differ), which orders equal candidates.
    """
    # ── Identifier HIERARCHY: DOI > PMID > ISSN ───────────────────────────
    # A DEFINITE equality at a higher level overrides a contradiction at a lower
    # level. E.g. WoS gives the print-ISSN, Scopus the e-ISSN — an ISSN
    # contradiction cannot veto a pair with the same DOI (old behavior:
    # negative_rule_check applied all levels at once and silently left the
    # same-DOI pair as a duplicate). A lower-level contradiction rejects only
    # when there is NO equality at a higher level.

    # DOI: conflict → never the same publication; equality → definite merge
    w_doi = w.get("_norm_doi")
    s_doi = s.get("_norm_doi")
    doi_note = ""
    doi_variant = False
    if _present(w_doi) and _present(s_doi) and w_doi != s_doi:
        if not doi_separator_variants(w_doi, s_doi):
            return None
        # Separator/spelling difference: the veto is lifted, the DOI is not counted
        # as evidence. The pair must go through the title/year/author stages
        # below — Stage 1 is not produced.
        doi_variant = True
        doi_note = f" | DOI spelling variant: {w_doi} <-> {s_doi}"
    elif _present(w_doi) and _present(s_doi):
        return {
            "stage": "1_doi_exact",
            "stage_label": "DOI exact",
            "confidence": 1.00,
            "reason": f"DOI exact: {w_doi}",
            "doi": w_doi,
            "doi_variant": False,
            "jw_title": None,
            "year_diff": None,
            "surname_match": None,
        }

    # PMID (if the DOI could not be compared): conflict → reject; equality → merge
    # (UT is not the same across databases, only PMID)
    w_pmid = w.get("_norm_pmid")
    s_pmid = s.get("_norm_pmid")
    if _present(w_pmid) and _present(s_pmid):
        if w_pmid != s_pmid:
            return None
        return {
            "stage": "2_pmid_exact",
            "stage_label": "PMID exact",
            "confidence": 0.99,
            "reason": f"PMID exact: {w_pmid}",
            "doi": "",
            "doi_variant": doi_variant,
            "jw_title": None,
            "year_diff": None,
            "surname_match": None,
        }

    # ISSN (journal-level safeguard): vetoes only the title stages, and only when the two
    # records share none and the journal names differ too. WoS has the print and the
    # electronic ISSN (SN, EI) or just one of them, Scopus one: possibly the other one.
    # A renamed journal has another ISSN and name, so the article's own data can lift the veto.
    w_journal = w.get("_norm_journal", "")
    s_journal = s.get("_norm_journal", "")
    jw_journal = jaro_winkler(w_journal, s_journal) if w_journal and s_journal else 0.0
    w_issn = _issn_set(w.get("_norm_issn"))
    s_issn = _issn_set(s.get("_norm_issn"))
    if (w_issn and s_issn and not (w_issn & s_issn) and jw_journal < JOURNAL_SIMILARITY
            and not _same_article_elsewhere(w, s)):
        return None
    # A shared ISSN, the electronic one included, also names one journal
    same_journal = jw_journal >= JOURNAL_SIMILARITY or bool(
        (_issn_set(w.get("SN"), w.get("EI")) or frozenset())
        & (_issn_set(s.get("SN"), s.get("EI")) or frozenset()))

    # Stage 3 — Title JW ≥ 0.92 + Year ±1 + Surname match
    w_title = w.get("_norm_title", "")
    s_title = s.get("_norm_title", "")
    if w_title and s_title:
        jw_title = jaro_winkler(w_title, s_title)
        w_year = w.get("_norm_year")
        s_year = s.get("_norm_year")
        year_diff = abs((w_year or 0) - (s_year or 0)) if (w_year is not None and s_year is not None) else None
        w_surname = w.get("_norm_surname", "")
        s_surname = s.get("_norm_surname", "")
        surname_match = bool(w_surname and s_surname and w_surname == s_surname)

        # Generic/short title safeguard: titles such as "Editorial", "Erratum",
        # "Preface" can belong to MORE THAN ONE different publication by the same
        # author in the same year (a journal's editor writes an editorial for
        # every issue). Such titles cannot automatically enter Stage 3; they are
        # merged only via an identifier (DOI/PMID) or Stage 4
        # (journal+volume+page).
        informative_title = _informative(w_title)

        place = _place_agreement(w, s, same_journal)
        place_score = sum(1 if v else -1 for v in place.values() if v is not None)
        # Signs of two publications leave the pair to the user: another volume or issue,
        # another page when the title is only similar or the journal differs too (a conference
        # paper and its journal version), or a correction / reply notice.
        # A differing number or letter counts unless volume and page show one place.
        same_volume_page = bool(place["VL"] and place["BP"] and place["IS"] is not False)
        numbered = not same_volume_page and _numbered_apart(w_title, s_title)
        notice = _notice_apart(w, s)
        other_paper = (
            place["VL"] is False or place["IS"] is False
            or (place["BP"] is False and (w_title != s_title or not same_journal))
            or numbered or notice
        )

        title_year_surname = (
            informative_title
            and jw_title >= TITLE_EXACT_THRESHOLD
            and year_diff is not None
            and year_diff <= YEAR_TOLERANCE
            and surname_match
        )
        if title_year_surname and not other_paper:
            return {
                "stage": "3_title_year_surname",
                "stage_label": "Title+Year+Surname",
                "confidence": 0.95,
                "reason": f"JW(title)={jw_title:.3f} >= {TITLE_EXACT_THRESHOLD}, year_diff={year_diff}, surname '{w_surname}' matched" + doi_note,
                "doi": "",
                "doi_variant": doi_variant,
                "jw_title": round(jw_title, 4),
                "year_diff": year_diff,
                "surname_match": surname_match,
                "place": place_score,
            }

        # Stage 4 — Journal + Volume + start page — for old publications without a DOI.
        # Many journals start every issue on page 1 or repeat page numbers from issue to
        # issue: another issue is another paper. Short notes share a page: the first author
        # or a nearly equal title must agree as well.
        same_place = same_journal and same_volume_page
        first_page = _first_page(w, s)
        title_agrees = jw_title >= (TITLE_EXACT_THRESHOLD if first_page else TITLE_BORDERLINE_LOW)
        if (
            same_place and title_agrees and not other_paper
            and (informative_title or place["IS"])
            and (surname_match or jw_title >= TITLE_EXACT_THRESHOLD)
        ):
            return {
                "stage": "4_journal_vol_page",
                "stage_label": "Journal+Vol+Pages",
                "confidence": 0.90,
                "reason": f"JW(journal)={jw_journal:.3f}, vol={_clean_num(w.get('VL', ''))}, page_match=True" + doi_note,
                "doi": "",
                "doi_variant": doi_variant,
                "jw_title": round(jw_title, 4),
                "year_diff": year_diff,
                "surname_match": surname_match,
                "place": place_score,
            }
        # The same place in the journal with another title (a translated one, say), or a
        # title such as "Editorial" without an issue number: left to the user
        place_only = same_place and surname_match and (title_agrees or not first_page)
        # A (nearly) equal title in the same journal under another first author: often one
        # name taken apart in two ways ("Garcia Lopez A" / "Lopez AG"). An equal title
        # also needs the same year; where the two first authors share a name, one article
        # may carry two article numbers.
        other_author = (
            informative_title and jw_title >= TITLE_EXACT_THRESHOLD and not surname_match
            and same_journal
            and place["VL"] is not False and place["IS"] is not False
            and (place["BP"] is not False
                 or (w_title == s_title and bool(_first_author_words(w) & _first_author_words(s))))
            and (w_title != s_title or (year_diff is not None and year_diff <= YEAR_TOLERANCE))
        )

        # Stage 5 — Borderline (manual queue)
        if (
            place_only or title_year_surname or other_author
            or TITLE_BORDERLINE_LOW <= jw_title < TITLE_EXACT_THRESHOLD
        ):
            # Confidence linear scale 0.70-0.85
            conf = 0.70 + (jw_title - TITLE_BORDERLINE_LOW) * (0.85 - 0.70) / (TITLE_EXACT_THRESHOLD - TITLE_BORDERLINE_LOW)
            conf = min(max(conf, 0.70), 0.85)
            place_note = " | same journal, volume and start page" if place_only else ""
            if place["BP"] is False:
                place_note += " | different start page"
            if place["VL"] is False or place["IS"] is False:
                place_note += " | different volume or issue"
            if numbered:
                place_note += " | titles differ only in a number or a word such as erratum"
            if notice:
                place_note += " | one record is a correction, reply or similar notice"
            return {
                "stage": "5_borderline",
                "stage_label": "Borderline (manual review)",
                "confidence": round(conf, 3),
                "reason": f"JW(title)={jw_title:.3f}, year_diff={year_diff}, surname_match={surname_match}" + place_note + doi_note,
                "doi": "",
                "doi_variant": doi_variant,
                "jw_title": round(jw_title, 4),
                "year_diff": year_diff,
                "surname_match": surname_match,
                "place": place_score,
                "other_author": other_author and not (place_only or title_year_surname),
            }

    return None


def generate_candidates(
    wos_df: pd.DataFrame, scp_df: pd.DataFrame,
) -> list[tuple[float, int, int, dict]]:
    """Generate candidate (WoS, Scopus) pairs — IDENTIFIER-FIRST + blocking.

    Critical rule: every pair sharing the same normalized DOI (or PMID) is
    evaluated REGARDLESS of blocking. In the old behavior, candidates came
    only from (year, first letter of surname) blocks; when WoS and Scopus
    parsed the surname differently (e.g. 'RAHIM ZA' vs 'ABDUL RAHIM NR') or
    the year differed (early-access 2024 vs print 2025), the pair with the
    same DOI was NEVER compared and the DOI-exact stage never got its turn →
    duplicate records stayed in the dataset. Blocking now limits candidates
    only for the title-similarity stages.

    Returns: [(confidence, w_idx, s_idx, match), ...], best pair first: confidence, then title
    similarity, agreement of volume/issue/start page and year difference. A record can be
    merged once, so the order of the rows in a file must not decide between two candidates.
    """
    candidates: list[tuple[float, int, int, dict]] = []
    seen_pairs: set[tuple[int, int]] = set()

    def consider(w_idx: int, s_idx: int) -> None:
        pair = (int(w_idx), int(s_idx))
        if pair in seen_pairs:
            return
        seen_pairs.add(pair)
        m = compute_match(wos_df.loc[w_idx].to_dict(), scp_df.loc[s_idx].to_dict())
        if m is not None:
            candidates.append((m["confidence"], pair[0], pair[1], m))

    # 1) Identifier indexes — DOI- and PMID-sharing pairs are block-independent, and so are
    # equal titles: the two sources may take the first author's surname apart differently
    for key_col in ("_norm_doi", "_norm_pmid", "_norm_title"):
        if key_col not in wos_df.columns or key_col not in scp_df.columns:
            continue
        w_index: dict[str, list[int]] = {}
        for idx in wos_df.index:
            v = wos_df.at[idx, key_col]
            if _present(v) and (key_col != "_norm_title" or _informative(v)):
                w_index.setdefault(v, []).append(int(idx))
        # A title such as "Introduction to the special issue" can occur hundreds of times:
        # then only records of the same journal or first author are compared in full
        by_field: dict[tuple, list[int]] = {}
        s_count: Counter = Counter()
        near = ("_norm_journal", "_norm_surname")
        if key_col == "_norm_title":
            s_count.update(v for v in scp_df[key_col] if _present(v))
            for v, w_idxs in w_index.items():
                if max(len(w_idxs), s_count[v]) > COMMON_TITLE:
                    for w_idx in w_idxs:
                        for col in near:
                            if col in wos_df.columns:
                                by_field.setdefault((v, col, wos_df.at[w_idx, col]), []).append(w_idx)
        for idx in scp_df.index:
            v = scp_df.at[idx, key_col]
            if not _present(v):
                continue
            w_idxs = w_index.get(v, ())
            if key_col == "_norm_title" and max(len(w_idxs), s_count[v]) > COMMON_TITLE:
                w_idxs = [
                    w_idx for col in near if col in scp_df.columns and scp_df.at[idx, col]
                    for w_idx in by_field.get((v, col, scp_df.at[idx, col]), ())
                ]
            for w_idx in w_idxs:
                consider(w_idx, int(idx))

    # 2) Blocking — candidate space for the title-similarity stages
    # Because the block key (year, first letter of surname) demands an EXACT
    # year, Stage 3's ±1 year tolerance practically never kicked in: genuine
    # pairs with an early-access/print year difference were not even
    # candidates. A WoS row is now also compared against the Scopus blocks of
    # the neighboring years (ONE-sided: the candidate count grows ~3×, not 9×).
    # Records with an unknown year keep the old behavior — opening None to
    # every year would blow up the candidate space.
    wos_blocks = build_blocks(wos_df)
    scp_blocks = build_blocks(scp_df)
    for (year, letter), w_idxs in wos_blocks.items():
        years = (year,) if year is None else (year - 1, year, year + 1)
        for y in years:
            s_idxs = scp_blocks.get((y, letter))
            if not s_idxs:
                continue
            for w_idx in w_idxs:
                for s_idx in s_idxs:
                    consider(w_idx, s_idx)

    candidates.sort(key=lambda x: (
        -x[0], -(x[3]["jw_title"] or 0), -x[3].get("place", 0), x[3]["year_diff"] or 0,
    ))
    return candidates


def _is_empty(v: Any) -> bool:
    if v is None:
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    s = str(v).strip()
    return s == "" or s.lower() == "nan"


def _union_values(w_val: Any, s_val: Any, sep: str = "; ") -> str:
    """Join two values with ; and dedup them (case-insensitive)."""
    parts: list[str] = []
    seen: set[str] = set()
    for v in (w_val, s_val):
        if _is_empty(v):
            continue
        for token in re.split(r"\s*[;|]\s*", _to_str(v)):
            token = token.strip()
            if not token:
                continue
            key = token.lower()
            if key in seen:
                continue
            seen.add(key)
            parts.append(token)
    return sep.join(parts)


def _apply_preference(field: str, w_val: Any, s_val: Any) -> tuple[Any, str]:
    """Apply the fixed default preference for a field (see FIELD_PREFERENCES).

    Returns: (chosen_value, chosen_source) — source in {"wos","scopus","union","cross_fill","empty"}
    """
    pref = FIELD_PREFERENCES.get(field, DEFAULT_PREFERENCE)
    w_empty = _is_empty(w_val)
    s_empty = _is_empty(s_val)

    if w_empty and s_empty:
        return "", "empty"

    if pref == "wos":
        return (w_val, "wos") if not w_empty else (s_val, "scopus_fallback")
    if pref == "scopus":
        return (s_val, "scopus") if not s_empty else (w_val, "wos_fallback")
    if pref == "union":
        return _union_values(w_val, s_val), "union"
    if pref == "cross_fill_wos_first":
        if not w_empty:
            return w_val, "wos"
        return s_val, "scopus"
    if pref == "wos_first":
        if not w_empty:
            return w_val, "wos"
        return s_val, "scopus"
    # Unknown pref — default wos_first
    if not w_empty:
        return w_val, "wos"
    return s_val, "scopus"


_INT_LIKE_RE = re.compile(r"\d+(\.0+)?")


def _same_for_conflict(w_val: Any, s_val: Any) -> bool:
    """Conflict-log equality: case/space-insensitive text, or the same whole number.

    A WoS volume that went through an xlsx round trip is '154.0' while Scopus has '154';
    those are the same value, not a conflict. Only which rows are LOGGED depends on this;
    the chosen/merged value never does.
    """
    a = _to_str(w_val).lower().strip()
    b = _to_str(s_val).lower().strip()
    if a == b:
        return True
    if _INT_LIKE_RE.fullmatch(a) and _INT_LIKE_RE.fullmatch(b):
        return _clean_num(a) == _clean_num(b)
    return False


def merge_pair_with_preferences(
    pair_id: str,
    w: dict,
    s: dict,
    all_columns: list[str],
) -> tuple[dict, list[dict]]:
    """Merge two records and log the conflicts.

    Returns: (merged_row, conflicts_list)
    """
    merged: dict[str, Any] = {}
    conflicts: list[dict] = []

    for col in all_columns:
        if col.startswith("_norm_"):
            continue  # internal columns
        if col == UID_COL:
            # A matched pair keeps the WoS row's identity; the Scopus row's is retired.
            # The two always differ, so this is identity bookkeeping and never a
            # field conflict (conflict_log.xlsx and the source distribution stay unchanged).
            w_uid, s_uid = w.get(col), s.get(col)
            merged[col] = s_uid if _is_empty(w_uid) else w_uid
            continue
        w_val = w.get(col)
        s_val = s.get(col)
        if col == "SN" and _is_empty(w_val) and not _is_empty(s_val):
            # A Scopus ISSN that is this journal's electronic ISSN belongs in EI, not in SN
            electronic = _issn_set(w.get("EI")) or frozenset()
            s_val = "; ".join(p for p in _to_str(s_val).split("; ")
                              if normalize_issn(p) not in electronic)
        chosen, source = _apply_preference(col, w_val, s_val)
        merged[col] = chosen

        # Conflict log: both sides are filled AND the values differ
        if not _is_empty(w_val) and not _is_empty(s_val):
            # An ISSN the WoS record also has (as SN or EI) is no disagreement
            issns = _issn_set(s_val) if col == "SN" else None
            known = bool(issns) and issns <= (_issn_set(w_val, w.get("EI")) or frozenset())
            if not known and not _same_for_conflict(w_val, s_val):
                conflicts.append({
                    "pair_id": pair_id,
                    "field": col,
                    "wos_value": _to_str(w_val)[:200],
                    "scopus_value": _to_str(s_val)[:200],
                    "chosen_source": source,
                    "chosen_value": _to_str(chosen)[:200],
                    "preference_rule": FIELD_PREFERENCES.get(col, DEFAULT_PREFERENCE),
                })

    # DB labeling — merged record
    merged["DB"] = "BIBEXPY_SMART"
    merged["DB_Original"] = "ISI; SCOPUS"

    return merged, conflicts


def _assign_source_ids(wos_df: pd.DataFrame, scp_df: pd.DataFrame) -> None:
    """Give every WoS and Scopus source row a TEMPORARY id, IN PLACE, before dedup and matching.

    The id lives in the UID column only while the merge runs ("w0", "w1", ... and "s0", "s1", ...,
    by row position, so the two sources can never collide). Any UID a re-imported export already
    carried is overwritten: BibexPy's own sequential keys 1..N are assigned once, when the final
    frame is assembled (see :func:`_assign_final_keys`), and are the only keys that are persisted.
    """
    wos_df[UID_COL] = [f"w{i}" for i in range(len(wos_df))]
    scp_df[UID_COL] = [f"s{i}" for i in range(len(scp_df))]


def _assign_final_keys(
    final_df: pd.DataFrame,
    matches: list[dict],
    borderline: list[dict],
    wos_not_matched: pd.DataFrame,
    scp_not_matched: pd.DataFrame,
) -> int:
    """Assign the permanent sequential keys 1..N to the final frame and translate every reference.

    ``final_df`` is, in this order, the merged pairs (one row per entry of ``matches``), the
    unmatched WoS rows and the unmatched Scopus rows, each carrying the temporary id of its
    source row. All of it is rewritten IN PLACE:
      * final_df[UID] = 1..N in that order (int64);
      * every match gets ``uid`` = the key of its merged row (no temporary ids are persisted);
      * every borderline item's wos_uid/scp_uid = the final keys of its two rows (both rows are in
        the final dataset: a pending pair is two separate rows, or rows that were matched elsewhere);
      * the unmatched frames (Lost_*_Records.xlsx) carry the final key of their row in UID.
    Returns N (the new uid_max of the analysis).
    """
    import numpy as np

    expected = ([m["wos_tmp"] for m in matches]
                + list(wos_not_matched[UID_COL]) + list(scp_not_matched[UID_COL]))
    if len(expected) != len(final_df) or list(final_df[UID_COL]) != expected:
        raise RuntimeError(
            "merge_uid_mismatch: the final frame is not (pairs, unmatched WoS, unmatched Scopus) in order"
        )
    temp_to_key: dict[str, int] = {}
    for i, m in enumerate(matches):
        key = i + 1
        temp_to_key[m["wos_tmp"]] = key
        temp_to_key[m["scp_tmp"]] = key
        m["uid"] = key
    pos = len(matches)
    for frame in (wos_not_matched, scp_not_matched):
        keys = []
        for temp in frame[UID_COL]:
            pos += 1
            temp_to_key[temp] = pos
            keys.append(pos)
        frame[UID_COL] = np.asarray(keys, dtype="int64")
    for b in borderline:
        b["wos_uid"] = temp_to_key[b["wos_uid"]]
        b["scp_uid"] = temp_to_key[b["scp_uid"]]
    final_df[UID_COL] = np.arange(1, len(final_df) + 1, dtype="int64")
    return int(len(final_df))


def _cell_str(v: Any) -> str:
    """Cell -> str; blank cells read back from xlsx as NaN become "" (never "nan").

    Whole-number floats (a numeric VL/IS column, or Excel's number cells) are written
    without the ".0" ("15", not "15.0").
    """
    try:
        if v is None or pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    text = str(v)
    # Queues written by older runs stored numeric volumes as "15.0".
    return text[:-2] if text.endswith(".0") and text[:-2].isdigit() else text
