# Copied from BibexPy 2.4.4: apps/api/services/converter.py, apps/api/services/exporter.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pandas as pd

from . import pdcompat


# ── from apps/api/services/converter.py

# Labels made of digits: read as text, so that "063021" keeps its zero. Includes
# the Scopus column names that older datasets still carry.
TEXT_COLUMNS = dict.fromkeys(
    ("AR", "BP", "EP", "IS", "VL", "PG", "SN", "EI", "PM", "Art. No.", "Page start",
     "Page end", "Issue", "Volume", "ISSN", "PubMed ID"), str)


def label_text(df: pd.DataFrame) -> pd.DataFrame:
    """Drop the ".0" that a source file itself may carry on a number in a label column."""
    for col in df.columns:
        if col in TEXT_COLUMNS:
            df[col] = df[col].map(
                lambda v: re.sub(r"^(\d+)\.0$", r"\1", v) if isinstance(v, str) else v)
    return df


# Excel keeps at most this many characters in one cell.
EXCEL_CELL_LIMIT = 32_767


def cells_lost_in_excel(df: pd.DataFrame) -> list[list]:
    """[row position, column, text] of the cells a workbook would change: text over
    Excel's per-cell limit is cut, text starting with "=" is stored as a formula."""
    return [
        [i, str(col), v]
        for col in df.columns if pdcompat.is_text(df[col])
        for i, v in enumerate(df[col].tolist())
        if isinstance(v, str) and (len(v) > EXCEL_CELL_LIMIT or v.startswith("="))
    ]


def restore_cells(df: pd.DataFrame, cells: list[list]) -> pd.DataFrame:
    """Put the cells of ``cells_lost_in_excel`` back into the frame read from the workbook."""
    for i, col, text in cells:
        if col in df.columns and 0 <= i < len(df):
            pdcompat.widen(df, [col])
            df.iat[i, df.columns.get_loc(col)] = text
    return df


def excel_types(df: pd.DataFrame) -> pd.DataFrame:
    """``df`` as it comes back from a workbook (numbers inferred, blanks missing), text intact."""
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    buf.seek(0)
    return restore_cells(label_text(pd.read_excel(buf, dtype=TEXT_COLUMNS)), cells_lost_in_excel(df))


def read_wos_lines(path: Path) -> list[str]:
    """The lines of a WoS plain-text export (UTF-8, or UTF-16 with a byte order mark)."""
    data = path.read_bytes()
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    # StringIO with newline=None: the line splitting of a text file read
    return io.StringIO(data.decode(encoding, errors="replace"), newline=None).readlines()


# ── from apps/api/services/exporter.py

def _blank(v: Any) -> bool:
    s = str(v).strip()
    return s == "" or s.upper() in ("NAN", "NONE", "NA")


def _fmt_year(v: Any) -> str:
    """Write the PY cell the way R's paste() would: 2020.0 → "2020"."""
    if _blank(v):
        return "NA"
    try:
        f = float(v)
        if f.is_integer():
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _first_author(au: Any) -> str:
    """The first ';' part of AU, with commas converted to spaces (bibliometrix SR())."""
    if _blank(au):
        return "NA"
    first = str(au).split(";")[0].strip().replace(",", " ")
    first = re.sub(r"\s+", " ", first).strip()
    return first or "NA"


def _sr_source(row: pd.Series, has_j9: bool, has_ji: bool, has_so: bool) -> str:
    """Source abbreviation: J9 → (SO if J9 and JI are blank) → (JI for the remaining
    blank J9, with dots turned into spaces). If there is no J9 column at all, JI
    (SO if blank) is used — the same precedence chain as bibliometrix SR()."""
    j9 = row.get("J9") if has_j9 else None
    ji = row.get("JI") if has_ji else None
    so = row.get("SO") if has_so else None
    if has_j9:
        if not _blank(j9):
            return str(j9).strip()
        if _blank(ji):
            return "" if _blank(so) else str(so).strip()
        return re.sub(r"\s+", " ", str(ji).replace(".", " ")).strip()
    val = ji if not _blank(ji) else so
    if _blank(val):
        return ""
    return re.sub(r"\s+", " ", str(val).replace(".", " ")).strip()


def ensure_sr(df: pd.DataFrame) -> pd.DataFrame:
    """Generate the SR / SR_FULL columns if they are missing (faithful to the
    bibliometrix `metaTagExtraction` Field="SR" algorithm).

    On xlsx/csv import, biblioshiny does NOT call convert2df: it reads the file raw and
    assumes SR already exists (an unguarded `rep(M$SR, lengths(WC))` inside
    `wcTable` — if SR is missing, loading crashes with "differing number of rows: 0, N").
    Format: "SURNAME NAME, YEAR, SOURCE-ABBREVIATION"; duplicates are
    disambiguated with bibliometrix's ITERATIVE rule (3 copies → X, X-a, X-a-b).
    """
    if "SR" in df.columns and df["SR"].astype(str).str.strip().ne("").any():
        return df
    if "AU" not in df.columns:
        return df  # SR cannot be generated; raw data would not have been enough for biblioshiny anyway

    has_j9 = "J9" in df.columns
    has_ji = "JI" in df.columns
    has_so = "SO" in df.columns

    parts = []
    for _, row in df.iterrows():
        fa = _first_author(row.get("AU"))
        py = _fmt_year(row.get("PY")) if "PY" in df.columns else "NA"
        src = _sr_source(row, has_j9, has_ji, has_so)
        sr = f"{fa}, {py}, {src}" if src else f"{fa}, {py}"
        parts.append(re.sub(r"\s+", " ", sr).strip())

    sr_full = list(parts)
    # Bibliometrix's compounding suffix loop: in each round, after duplicated(),
    # -a is appended to the remaining duplicates, then -b, and so on.
    letters = "abcdefghijklmnopqrstuvwxyz"
    sr = list(parts)
    for i in range(len(letters)):
        seen: set = set()
        dup_idx = []
        for idx, v in enumerate(sr):
            if v in seen:
                dup_idx.append(idx)
            else:
                seen.add(v)
        if not dup_idx:
            break
        for idx in dup_idx:
            sr[idx] = f"{sr[idx]}-{letters[i]}"

    out = df.copy(deep=False)
    out["SR"] = sr
    if "SR_FULL" not in out.columns:
        out["SR_FULL"] = sr_full
    return out


def _normalize_cr_for_table(df: pd.DataFrame) -> pd.DataFrame:
    """Table exports get the same CR grammar as the WoS writer.

    The WoS writer normalizes CR internally, but xlsx/csv/tsv would otherwise
    carry Scopus-format references verbatim (raw source files converted in
    Tools, or datasets merged before CR normalization existed). NR is recounted
    where CR was rewritten or NR is blank/0 next to a non-empty CR — the same
    rule as the merge path. Returns a new frame when anything changes; the
    input is never mutated (it may be filter_engine's cached frame).
    """
    if "CR" not in df.columns:
        return df
    from .cr_normalize import count_refs, normalize_cr

    before = pdcompat.text(df["CR"])
    after = before.map(normalize_cr)
    filled = before.str.strip() != ""
    changed = filled & (after != before)
    if "NR" in df.columns:
        nr = df["NR"]
        blank = nr.isna() | pdcompat.text(nr).str.strip().isin(("", "nan", "NaN", "None", "0", "0.0"))
    else:
        blank = pd.Series(True, index=df.index)
    fill = (blank | changed) & filled
    if not changed.any() and not fill.any():
        return df

    out = df.copy(deep=False)
    if changed.any():
        out["CR"] = out["CR"].astype(object)
        out.loc[changed, "CR"] = after[changed]
    if fill.any():
        # whole numbers now: later the column holds texts, and 157.0 would stay as it is
        base_nr = _whole_numbers(out[["NR"]])["NR"] if "NR" in out.columns else pd.Series("", index=out.index)
        out["NR"] = base_nr.astype(object)
        out.loc[fill, "NR"] = after[fill].map(count_refs)
    return out


def _write_xlsx(df: pd.DataFrame, output: Path) -> None:
    """Write a workbook in which text starting with "=" stays text (not a formula)."""
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
        sheet = next(iter(writer.sheets.values()))
        for c, col in enumerate(df.columns, start=1):
            if not pdcompat.is_text(df[col]):
                continue
            for r, v in enumerate(df[col].tolist(), start=2):
                if isinstance(v, str) and v.startswith("="):
                    sheet.cell(row=r, column=c).data_type = "s"


def _strip_af_ids(df: pd.DataFrame) -> pd.DataFrame:
    """AF without the Scopus author ids that older conversions left behind the names."""
    from .xlsx2vos import strip_author_ids

    if "AF" not in df.columns:
        return df
    before = pdcompat.text(df["AF"])
    after = before.map(strip_author_ids)
    if (after == before).all():
        return df
    out = df.copy(deep=False)
    out["AF"] = after
    return out


def _whole_numbers(df: pd.DataFrame) -> pd.DataFrame:
    """Float columns that hold whole numbers only (blanks make pandas store them as
    floats) as integers, so that text files get "11" and not "11.0"."""
    cols = [c for c in df.columns
            if pd.api.types.is_float_dtype(df[c].dtype) and (df[c].dropna() % 1 == 0).all()]
    if not cols:
        return df
    out = df.copy(deep=False)
    for c in cols:
        out[c] = out[c].astype("Int64")
    return out


_DOI_TWICE = re.compile(r"\bDOI\s+(\[?)\s*DOI\s+")


# "SURNAME, INITIALS, YEAR" at the start of a reference.
_CR_NAME_COMMA = re.compile(r"(^|;)([^,;]+),\s*([^,;]{1,12}),\s*((?:19|20)\d{2})(?=\s*(?:[,;]|$))")


def _bibliometrix_table(df: pd.DataFrame) -> pd.DataFrame:
    """The xlsx as Biblioshiny loads it. bibliometrix picks its parser from DB, and
    every record here is in WoS form: DB is "ISI" (the source stays in DB_Original)
    and C1 is written the WoS way. In a reference "DOI DOI 10.1/X" loses one DOI and
    "DOE, J, 2018" its first comma, which bibliometrix itself does for a text file only."""
    from .wos2xlsx import clean_keywords
    from .xlsx2vos import split_addresses, wos_address

    out = df.copy(deep=False)
    if "DB" in df.columns:
        source = pdcompat.text(df["DB"])
        if "DB_Original" in df.columns:
            kept = pdcompat.text(df["DB_Original"])
            source = kept.where(kept.str.strip() != "", source)
        out["DB_Original"] = source
    out["DB"] = "ISI"
    if "C1" in df.columns:
        out["C1"] = pd.Series(
            ["; ".join(map(wos_address, split_addresses(v))) or None for v in df["C1"]],
            index=df.index, dtype=object)
    if "CR" in df.columns:
        out["CR"] = pd.Series(
            [_DOI_TWICE.sub(r"DOI \1", _CR_NAME_COMMA.sub(r"\1\2 \3, \4", v))
             if isinstance(v, str) else v for v in df["CR"]],
            index=df.index, dtype=object)
    for tag in ("DE", "ID"):
        if tag in df.columns:
            out[tag] = pd.Series([clean_keywords(v) or None if isinstance(v, str) else v for v in df[tag]],
                                 index=df.index, dtype=object)
        elif "AU" in df.columns:      # without the column some analyses stop with an error
            out[tag] = pd.Series([None] * len(df), index=df.index, dtype=object)
    return out
