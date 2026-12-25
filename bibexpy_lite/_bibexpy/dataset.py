# Copied from BibexPy 2.4.4: apps/api/services/dataset_io.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
from __future__ import annotations

from typing import Any

import pandas as pd


# ── from apps/api/services/dataset_io.py

def _normalize_object_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Replace NA in object columns with "" so blanks look identical per format.

    Parquet round-trips a missing object value as ``None`` while Excel yields
    ``NaN``. Blank checks downstream are string based (``astype(str)`` compared
    against ``""`` / ``"NAN"``), so an un-normalized ``None`` would read back as
    the literal ``"None"`` and count as a real value — e.g. records without a
    DOI would be treated as having one. Normalizing here covers both formats
    with one rule.
    """
    for col in df.columns:
        s = df[col]
        # In pandas 3 text columns arrive with the `str` dtype; a check on
        # `dtype == "object"` alone would skip them and the blank normalization
        # would never be applied — the blank tests below would also treat NaN
        # as "filled".
        if s.dtype == "object" or pd.api.types.is_string_dtype(s):
            df[col] = s.fillna("").astype(object)
    return df


def _clean_cell(v: Any) -> str:
    """Stringify one cell the way the Excel round-trip used to render it.

    A bare ``str()`` would produce ``"nan"`` for NA and ``"2021.0"`` for an
    integral float — the latter then survives forever in Parquet where the old
    xlsx round-trip re-inferred it back to a number.
    """
    if pd.isna(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _coerce_for_parquet(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy in which exactly the Arrow-rejected columns are fixed.

    Only columns that pyarrow itself refuses are touched (probed per column
    with ``pa.array``): a numeric-capable object column elsewhere in the frame
    must not be collaterally stringified. A rejected column is first tried as
    numeric (restoring what ``read_excel`` used to re-infer — blanks become
    NaN); only if that fails is it rendered to strings via :func:`_clean_cell`.

    The input frame is never mutated: it may be the frame filter_engine handed
    out of its cache, and corrupting that would poison every later read.
    """
    import pyarrow as pa

    out = df.copy(deep=False)
    if out.columns.duplicated().any():
        # pyarrow refuses duplicate labels outright (to_excel tolerated them).
        # Mangle exactly like read_excel would on the next round-trip: A, A.1.
        seen: dict[str, int] = {}
        cols = []
        for c in map(str, out.columns):
            n = seen.get(c, 0)
            seen[c] = n + 1
            cols.append(c if n == 0 else f"{c}.{n}")
        out.columns = cols

    for i, col in enumerate(out.columns):
        s = out.iloc[:, i]
        if s.dtype != "object":
            continue
        try:
            pa.array(s, from_pandas=True)
            continue  # Arrow accepts this column as-is
        except Exception:
            pass
        # Numeric first: blanks count as NA, not as a conversion failure. The
        # result is probed with Arrow before it is accepted — pandas 2 turns
        # out-of-int64-range integers into float64 (silent precision loss) and
        # pandas 3 leaves them as exact Python ints that Arrow then refuses,
        # which used to crash the write. Anything Arrow will not take is
        # rendered to text instead, which always round-trips.
        try:
            candidate = pd.to_numeric(s.where(s != "", other=None))
            pa.array(candidate, from_pandas=True)
        except Exception:
            candidate = None
        out[col] = candidate if candidate is not None else s.map(_clean_cell)
    return out


UID_COL = "UID"
