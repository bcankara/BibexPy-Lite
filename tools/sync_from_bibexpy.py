#!/usr/bin/env python3
"""Copy the code BibexPy-Lite shares with BibexPy into bibexpy_lite/_bibexpy/.

    python tools/sync_from_bibexpy.py <BibexPy repository>          # write
    python tools/sync_from_bibexpy.py <BibexPy repository> --check  # compare only

Never edit the files in bibexpy_lite/_bibexpy/: change BibexPy and run this script.
Whole files are copied with only their import lines rewritten. From the modules that
also hold server code, the functions and constants named below are taken with `ast`,
source text unchanged, in the order of the original.

Some BibexPy functions are followed by hand in Lite (FLOWS). Only their fingerprint is
kept, so that a change in one of them is reported.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import hashlib
import re
import symtable
import sys
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "bibexpy_lite" / "_bibexpy"
VERSION_FILE = "python_pkg/pyproject.toml"

CORE = "packages/bibex_core/"
API = "apps/api/services/"

# Output file -> source file, copied whole.
VERBATIM = {
    "wos2xlsx.py": CORE + "wos2xlsx.py",
    "scp2xlsx.py": CORE + "scp2xlsx.py",
    "xlsx2vos.py": CORE + "xlsx2vos.py",
    "cr_normalize.py": CORE + "cr_normalize.py",
    "c1_utils.py": CORE + "modules/c1_utils.py",
    "pdcompat.py": API + "pdcompat.py",
}

# Output file -> (import lines, [(source file, names to take)]).
EXTRACTED = {
    "dataset.py": (
        ["from typing import Any", "", "import pandas as pd"],
        [(API + "dataset_io.py", """
            UID_COL _normalize_object_columns _clean_cell _coerce_for_parquet
        """)],
    ),
    "matching.py": (
        [
            "import html", "import re", "import unicodedata", "from collections import Counter",
            "from typing import Any, Optional", "", "import pandas as pd", "",
            "from .c1_utils import names_country", "from .dataset import UID_COL",
        ],
        [
            (CORE + "modules/api_utils.py", """
                _INLINE_TAG_RE _ANY_TAG_RE _FOLD_TABLE _APOSTROPHES _ROMAN _MARKER_WORDS
                _MARKER_PHRASES _strip_markup _fold _norm_text _tokens _markers
            """),
            (API + "disambiguation/similarity.py", """
                normalize_name jaro jaro_winkler name_initials
            """),
            (API + "smart_merger.py", """
                FIELD_PREFERENCES DEFAULT_PREFERENCE TITLE_EXACT_THRESHOLD TITLE_BORDERLINE_LOW
                YEAR_TOLERANCE JOURNAL_SIMILARITY COMMON_TITLE OTHER_AUTHOR_LIMIT STOPWORDS
                _DOI_PREFIX_RE _DOI_SEP_RE _PUNCT_RE _WS_RE _ISSN_RE _ORIGINAL_TITLE_RE
                _to_str _present _clean_num normalize_doi normalize_title normalize_year
                normalize_author_surname normalize_journal normalize_issn _issn_set
                normalize_id_token build_blocks dedup_within_source _DOI_SEP_CHARS
                _doi_sep_profile doi_separator_variants _informative _numbered_apart
                _VOLUME_NOTE_RE _NOTICE_TYPES _CORRECTION_WORDS _notice_apart _number_form
                _DATE_VOLUME_RE _same_number _same_page _year_as_volume _first_page _place_agreement
                _same_article_elsewhere _first_author_words compute_match generate_candidates
                _is_empty _union_values _apply_preference _INT_LIKE_RE _same_for_conflict
                merge_pair_with_preferences _assign_source_ids _assign_final_keys _cell_str
            """),
        ],
    ),
    "export.py": (
        [
            "import io", "import re", "from pathlib import Path", "from typing import Any", "",
            "import pandas as pd", "", "from . import pdcompat",
        ],
        [
            (API + "converter.py", """
                TEXT_COLUMNS label_text EXCEL_CELL_LIMIT cells_lost_in_excel restore_cells
                excel_types read_wos_lines
            """),
            (API + "exporter.py", """
                _blank _fmt_year _first_author _sr_source ensure_sr _normalize_cr_for_table
                _write_xlsx _strip_af_ids _whole_numbers _DOI_TWICE _CR_NAME_COMMA _bibliometrix_table
            """),
        ],
    ),
}


# (source file, function, Lite file that follows it by hand)
FLOWS = [
    (API + "smart_merger.py", "_run_smart_merge", "bibexpy_lite/smart_merge.py"),
    (API + "converter.py", "wos_to_xlsx", "bibexpy_lite/parsers.py"),
    (API + "converter.py", "csv_to_xlsx", "bibexpy_lite/parsers.py"),
    (API + "exporter.py", "write_dataset", "bibexpy_lite/export.py"),
]


class SyncError(Exception):
    pass


def _read(root: Path, rel: str) -> str:
    path = root / rel
    if not path.is_file():
        raise SyncError(f"source file not found: {path}")
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _version(root: Path) -> str:
    found = re.search(r'^version\s*=\s*"([^"]+)"', _read(root, VERSION_FILE), re.M)
    if not found:
        raise SyncError(f"no version in {VERSION_FILE}")
    return found[1]


def _header(version: str, sources: str) -> str:
    return (f"# Copied from BibexPy {version}: {sources}\n"
            "# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.\n")


def _rewrite_imports(text: str) -> str:
    """BibexPy imports -> imports inside _bibexpy."""
    text = re.sub(r"\bfrom bibex_core(?:\.modules)?\.(\w+) import", r"from .\1 import", text)
    text = re.sub(r"\bfrom services import pdcompat\b", "from . import pdcompat", text)
    if "tqdm(" not in text:
        text = re.sub(r"^from tqdm import tqdm.*\n", "", text, flags=re.M)
    return text


def _names_of(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _extract(text: str, names: list[str], rel: str) -> str:
    """The top-level statements that define `names`, with the comment lines above them."""
    lines = text.split("\n")
    wanted, parts = set(names), []
    for node in ast.parse(text).body:
        found = wanted.intersection(_names_of(node))
        if not found:
            continue
        wanted -= found
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
        while start and lines[start - 1].startswith("#"):
            start -= 1
        parts.append("\n".join(lines[start:node.end_lineno]).rstrip())
    if wanted:
        raise SyncError(f"{rel} no longer defines: {', '.join(sorted(wanted))}")
    return "\n\n\n".join(parts)


def _flows(root: Path) -> dict[str, str]:
    """Function name -> fingerprint of its code (blank and comment lines ignored)."""
    prints = {}
    for rel, name, _ in FLOWS:
        code = _extract(_read(root, rel), [name], rel).split("\n")
        kept = "\n".join(x.rstrip() for x in code if x.strip() and not x.lstrip().startswith("#"))
        prints[name] = hashlib.sha256(kept.encode("utf-8")).hexdigest()[:16]
    return prints


def _old_flows(out: Path) -> dict[str, str]:
    path = out / "__init__.py"
    if not path.is_file():
        return {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if _names_of(node) == ["FLOWS"]:
            return ast.literal_eval(node.value)
    return {}


def _defined(text: str, out_name: str) -> set[str]:
    """The names a module has at its top level."""
    top = symtable.symtable(text, out_name, "exec")
    return {s.get_name() for s in top.get_symbols()
            if s.is_assigned() or s.is_imported() or s.is_namespace()}


def _check_imports(files: dict[str, str]) -> None:
    """Stop when a copied module imports a module or a name that is not copied."""
    for out_name, text in files.items():
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.ImportFrom) or node.level != 1:
                continue
            for alias in node.names:
                module = node.module or alias.name
                if module + ".py" not in files:
                    raise SyncError(f"{out_name} imports {module}, which is not copied")
                if node.module and alias.name not in _defined(files[module + ".py"], module):
                    raise SyncError(f"{out_name} imports {alias.name}, which {module}.py does not define")


def _check_names(text: str, out_name: str) -> None:
    """Stop when a copied module uses a name it neither defines nor imports."""
    top = symtable.symtable(text, out_name, "exec")
    defined = _defined(text, out_name)
    defined |= set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    missing: set[str] = set()

    def walk(table: symtable.SymbolTable) -> None:
        for s in table.get_symbols():
            if s.is_referenced() and (table is top or s.is_global()) and s.get_name() not in defined:
                missing.add(s.get_name())
        for child in table.get_children():
            walk(child)

    walk(top)
    if missing:
        raise SyncError(f"{out_name} uses names that are not defined: {', '.join(sorted(missing))}")
    for node in ast.walk(ast.parse(text)):
        module = node.module if isinstance(node, ast.ImportFrom) and not node.level else None
        modules = [module] if module else [a.name for a in getattr(node, "names", [])
                                           if isinstance(node, ast.Import)]
        for name in modules:
            if name.split(".")[0] in ("bibex_core", "services", "config", "jobs", "fastapi"):
                raise SyncError(f"{out_name} still imports {name}")


def build(root: Path) -> dict[str, str]:
    """Output file name -> content."""
    version = _version(root)
    flows = "".join(f'    "{name}": "{mark}",\n' for name, mark in _flows(root).items())
    files = {"__init__.py": _header(version, VERSION_FILE) + f'\nBIBEXPY_VERSION = "{version}"\n'
             + "\n# Fingerprints of the BibexPy functions that Lite follows by hand\n"
             + "FLOWS = {\n" + flows + "}\n"}
    for out_name, rel in VERBATIM.items():
        files[out_name] = _header(version, rel) + _rewrite_imports(_read(root, rel)).rstrip() + "\n"
    for out_name, (imports, sources) in EXTRACTED.items():
        blocks = [_header(version, ", ".join(rel for rel, _ in sources))
                  + "from __future__ import annotations\n\n" + "\n".join(imports)]
        for rel, names in sources:
            blocks.append(f"# ── from {rel}\n\n" + _extract(_read(root, rel), names.split(), rel))
        files[out_name] = _rewrite_imports("\n\n\n".join(blocks)) + "\n"
    for out_name, text in files.items():
        _check_names(text, out_name)
    _check_imports(files)
    return files


def differences(files: dict[str, str], out: Path) -> list[str]:
    """Files of `out` that are missing, changed or left over (line ends ignored)."""
    changed = [
        name for name, text in files.items()
        if not (out / name).is_file()
        or (out / name).read_bytes().replace(b"\r\n", b"\n") != text.encode("utf-8")
    ]
    extra = [p.name for p in out.glob("*.py") if p.name not in files]
    return sorted(changed + extra)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("bibexpy", type=Path, help="path of the BibexPy repository")
    parser.add_argument("--check", action="store_true", help="compare only; exit 1 on a difference")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        files = build(args.bibexpy)
    except SyncError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    changed = differences(files, args.out)
    new, old = _flows(args.bibexpy), _old_flows(args.out)
    for _, name, lite in FLOWS:
        if name in old and old[name] != new[name]:
            print(f"Flow changed: {name}, compare with {lite}")
    if args.check:
        print("Differs: " + ", ".join(changed) if changed else "Up to date.")
        return 1 if changed else 0
    args.out.mkdir(parents=True, exist_ok=True)
    for name in changed:
        if name in files:
            (args.out / name).write_bytes(files[name].encode("utf-8"))
        else:
            (args.out / name).unlink()
    print("Written: " + ", ".join(changed) if changed else "Nothing to change.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
