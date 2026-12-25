"""Raw WoS / Scopus exports -> DataFrame with the standard 2-letter tags.

The parsers are BibexPy's own code (copied into `_bibexpy/`). The frames are returned
the way BibexPy's merge sees them: after the round trip through a workbook (numbers
inferred, blanks missing).
"""

from __future__ import annotations

import contextlib
import io
import warnings
from pathlib import Path
from typing import List, Union

import pandas as pd

from ._bibexpy.export import excel_types, read_wos_lines
from ._bibexpy.scp2xlsx import csvScopus2df
from ._bibexpy.wos2xlsx import has_records, isi2df


def _failed(problems: list) -> ValueError:
    return ValueError("; ".join(f"{Path(name).name} ({reason})" for name, reason in problems))


def _as_workbook(df: pd.DataFrame) -> pd.DataFrame:
    with warnings.catch_warnings():
        # pandas 3 warns that a long cell is cut; excel_types puts the full text back
        warnings.filterwarnings("ignore", message="Cell contents too long")
        return excel_types(df)


def read_wos(paths: Union[str, List[str]]) -> pd.DataFrame:
    """Read one or more WoS .txt exports. Every file has to hold records."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    merged: list[str] = []
    problems: list = []
    for path in paths:
        lines = read_wos_lines(Path(path))
        if not any(line.strip() for line in lines):
            problems.append((path, "empty file: no records"))
        elif not has_records(lines):
            problems.append((path, "no records found: not a Web of Science plain-text export"))
        else:
            if not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            merged.extend(lines)
    if problems:
        raise _failed(problems)
    if not merged:
        raise ValueError("No Web of Science records could be read.")
    with contextlib.redirect_stdout(io.StringIO()):
        df = isi2df(merged)
    return _as_workbook(df)


def read_scopus(paths: Union[str, List[str]]) -> pd.DataFrame:
    """Read one or more Scopus .csv exports. Every file has to hold records."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    problems: list = []
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            df = csvScopus2df([str(p) for p in paths], problems)
    except ValueError:
        if problems:
            raise _failed(problems) from None
        raise
    if problems:
        raise _failed(problems)
    return _as_workbook(df)
