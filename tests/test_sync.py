"""The sync script on a small made-up tree."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "sync_from_bibexpy.py"


@pytest.fixture
def sync():
    spec = importlib.util.spec_from_file_location("sync_from_bibexpy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.VERBATIM = {"whole.py": "pkg/whole.py", "other.py": "pkg/other.py"}
    module.FLOWS = [("api/server.py", "route", "lite.py")]
    module.EXTRACTED = {"part.py": (["import re"], [("api/server.py", "PATTERN clean")])}
    return module


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "source"
    (root / "python_pkg").mkdir(parents=True)
    (root / "pkg").mkdir()
    (root / "api").mkdir()
    (root / "python_pkg" / "pyproject.toml").write_text('version = "9.9.9"\n', encoding="utf-8")
    (root / "pkg" / "whole.py").write_text("from bibex_core.other import thing\n", encoding="utf-8")
    (root / "pkg" / "other.py").write_text("thing = 1\n", encoding="utf-8")
    (root / "api" / "server.py").write_text(
        "from fastapi import HTTPException\n"
        "import re\n\n"
        "# Two blanks or more\n"
        'PATTERN = re.compile(r"  +")\n\n\n'
        "def clean(s):\n"
        '    return PATTERN.sub(" ", s)\n\n\n'
        "def route():\n"
        "    raise HTTPException(404)\n",
        encoding="utf-8")
    return root


def run(sync, tree, *extra):
    return sync.main([str(tree), "--out", str(tree.parent / "out"), *extra])


def test_write_then_check(sync, tree):
    out = tree.parent / "out"
    assert run(sync, tree, "--check") == 1
    assert not out.exists()
    assert run(sync, tree) == 0
    assert run(sync, tree, "--check") == 0
    part = (out / "part.py").read_text(encoding="utf-8")
    assert "# Two blanks or more\nPATTERN" in part and "def clean" in part
    assert "route" not in part and "fastapi" not in part
    assert "from .other import thing" in (out / "whole.py").read_text(encoding="utf-8")
    assert 'BIBEXPY_VERSION = "9.9.9"' in (out / "__init__.py").read_text(encoding="utf-8")


def test_check_ignores_line_ends_and_sees_changes(sync, tree):
    out = tree.parent / "out"
    run(sync, tree)
    part = out / "part.py"
    part.write_bytes(part.read_bytes().replace(b"\n", b"\r\n"))
    assert run(sync, tree, "--check") == 0
    part.write_bytes(part.read_bytes() + b"# edited by hand\r\n")
    assert run(sync, tree, "--check") == 1
    run(sync, tree)
    (out / "old.py").write_text("", encoding="utf-8")
    assert run(sync, tree, "--check") == 1
    run(sync, tree)
    assert not (out / "old.py").exists()


@pytest.mark.parametrize("names, message", [
    ("PATTERN clean gone", "no longer defines: gone"),
    ("clean", "not defined: PATTERN"),
])
def test_stops_on_a_missing_name(sync, tree, capsys, names, message):
    sync.EXTRACTED = {"part.py": (["import re"], [("api/server.py", names)])}
    assert run(sync, tree) == 2
    assert message in capsys.readouterr().err
    assert not (tree.parent / "out").exists()


@pytest.mark.parametrize("line, message", [
    ("from bibex_core.modules.gone import thing", "imports gone, which is not copied"),
    ("from bibex_core.other import renamed", "imports renamed, which other.py does not define"),
])
def test_stops_on_a_broken_import(sync, tree, capsys, line, message):
    (tree / "pkg" / "whole.py").write_text(line + "\n", encoding="utf-8")
    assert run(sync, tree) == 2
    assert message in capsys.readouterr().err


def test_a_changed_flow_is_reported(sync, tree, capsys):
    run(sync, tree)
    server = tree / "api" / "server.py"
    server.write_text(server.read_text(encoding="utf-8").replace("def route():\n", "def route():\n    # note\n"),
                      encoding="utf-8")
    assert run(sync, tree, "--check") == 0
    server.write_text(server.read_text(encoding="utf-8").replace("404", "405"), encoding="utf-8")
    capsys.readouterr()
    assert run(sync, tree, "--check") == 1
    assert "Flow changed: route, compare with lite.py" in capsys.readouterr().out
