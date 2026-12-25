"""BibexPy-Lite — terminal / Colab tool that merges Web of Science + Scopus
exports with the BibexPy Smart Merge algorithm (DOI-determinative dedup).
The shared code is copied from BibexPy into `_bibexpy/` by tools/sync_from_bibexpy.py.

Public API:
    from bibexpy_lite import smart_merge, read_wos, read_scopus, write_excel, write_vosviewer
"""

from .smart_merge import SmartMergeResult, smart_merge
from .parsers import read_scopus, read_wos
from .export import write_excel, write_vosviewer

__all__ = ["smart_merge", "SmartMergeResult", "read_wos", "read_scopus", "write_excel", "write_vosviewer"]
__version__ = "1.5.0"
