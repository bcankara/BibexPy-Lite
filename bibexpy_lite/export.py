"""Write a merged DataFrame for downstream bibliometric tools.

The same code as BibexPy's "wos" and "xlsx" exports (copied into `_bibexpy/`):

* ``write_vosviewer`` — Web of Science tagged .txt for VOSviewer and bibliometrix.
* ``write_excel`` — .xlsx that Biblioshiny imports directly (SR included, DB "ISI").
"""

from __future__ import annotations

import contextlib
import io
import warnings
from pathlib import Path

import pandas as pd

from ._bibexpy import pdcompat
from ._bibexpy.export import (
    EXCEL_CELL_LIMIT, _bibliometrix_table, _normalize_cr_for_table, _strip_af_ids, _write_xlsx,
    ensure_sr,
)
from ._bibexpy.xlsx2vos import convert_excel_to_wos


def write_vosviewer(df: pd.DataFrame, output_txt_path: str) -> None:
    """Write `df` as a WoS-tagged .txt (VOSviewer / bibliometrix)."""
    with contextlib.redirect_stdout(io.StringIO()):
        convert_excel_to_wos(df, str(output_txt_path))


def write_table(df: pd.DataFrame, output_xlsx_path: str) -> int:
    """Write `df` as .xlsx, text starting with "=" kept as text.

    Returns the number of cells that had to be cut at Excel's limit.
    """
    cut = sum(
        isinstance(v, str) and len(v) > EXCEL_CELL_LIMIT
        for col in df.columns if pdcompat.is_text(df[col])
        for v in df[col].tolist()
    )
    with warnings.catch_warnings():
        # pandas 3 warns about the cut; the number returned here says it instead
        warnings.filterwarnings("ignore", message="Cell contents too long")
        _write_xlsx(df, Path(output_xlsx_path))
    return cut


def write_excel(df: pd.DataFrame, output_xlsx_path: str) -> int:
    """Write `df` as .xlsx that Biblioshiny can import directly.

    Returns the number of cells that had to be cut at Excel's limit.
    """
    df = ensure_sr(_normalize_cr_for_table(df))
    # The author ids stay in AF when the table has no other column carrying them
    if "Author(s) ID" in df.columns:
        df = _strip_af_ids(df)
    return write_table(_bibliometrix_table(df), output_xlsx_path)
