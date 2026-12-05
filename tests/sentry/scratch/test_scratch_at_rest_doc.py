"""Sentry S-G6c: the scratch-at-rest table names every scratch producer.

`docs/security/file-access-policy.md` records, per producer, where its scratch goes and how it is
protected at rest (criterion d: shown per path, or recorded as not covered). The table is only
honest while it is complete, so this walks the engine's real call graph, with the resolver the
other scratch sentries use (aliases, re-exports, `getattr`), and fails on a module that makes
scratch and has no row. A row that names no module under `src/decoy_engine` fails too.

A producer is a module that calls `stage_scratch`, `lazy_stage_scratch`, `ScratchArena.fresh`,
`protected_scratch_dir` or `allocate_protected_dir`. `fileaccess/_scratch.py` and
`fileaccess/_protected_dir.py` define them and are not producers.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests.sentry.fa.resolve import resolve
from tests.sentry.fa.rules import indexed_modules, scoped_nodes
from tests.sentry.fa.scan import scan_tree

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
DOC = ROOT / "docs" / "security" / "file-access-policy.md"
PACKAGE = "decoy_engine"
HEADING = "## Scratch at rest"
DEFINERS = frozenset(
    {"decoy_engine/fileaccess/_scratch.py", "decoy_engine/fileaccess/_protected_dir.py"}
)
MAKERS = (
    ".stage_scratch",
    ".lazy_stage_scratch",
    ".ScratchArena.fresh",
    ".protected_scratch_dir",
    ".allocate_protected_dir",
)
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|")


def producers(src: Path) -> dict[str, str]:
    """Each producer module (path under `src`) with the first call that makes it one."""
    _, index = scan_tree(src)
    found: dict[str, str] = {}
    for rel, name, tree, pkg in indexed_modules(index):
        if rel in DEFINERS:
            continue
        for qual, node, scope in scoped_nodes(tree, name, pkg):
            if not isinstance(node, ast.Call):
                continue
            called = resolve(node.func, scope, index) or ""
            if called.endswith(MAKERS):
                found.setdefault(rel, f"{rel}:{getattr(node, 'lineno', 0)} {qual}: {called}")
    return found


def table_modules(text: str) -> set[str]:
    """The module paths in the first column of the tables under the scratch-at-rest heading,
    as `decoy_engine/...` paths."""
    lines = text.splitlines()
    if HEADING not in lines:
        return set()
    rows: set[str] = set()
    for line in lines[lines.index(HEADING) + 1 :]:
        if line.startswith("## "):
            break
        if (found := ROW.match(line)) is not None:
            rows.add(f"{PACKAGE}/{found.group(1)}")
    return rows


def unlisted(src: Path, text: str) -> list[str]:
    """Producers with no row."""
    listed = table_modules(text)
    return sorted(site for rel, site in producers(src).items() if rel not in listed)


def stale(src: Path, text: str) -> list[str]:
    """Rows that name no module."""
    return sorted(row for row in table_modules(text) if not (src / row).is_file())


def test_every_scratch_producer_listed() -> None:
    assert producers(SRC), "the walk saw no scratch producer"  # non-vacuity: the engine has several
    assert unlisted(SRC, DOC.read_text(encoding="utf-8")) == []


def test_every_row_names_a_module() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert table_modules(text), "the scratch-at-rest table is missing or empty"
    assert stale(SRC, text) == []


# -- seeded bypasses: each must be seen --------------------------------------------------------

_SEEDS = {
    "stage_scratch": (
        "from decoy_engine.fileaccess import stage_scratch\n\n\n"
        "def run():\n    with stage_scratch():\n        pass\n"
    ),
    "module_attr": (
        "from decoy_engine import fileaccess\n\n\n"
        "def run():\n    with fileaccess.stage_scratch():\n        pass\n"
    ),
    "alias": (
        "from decoy_engine.fileaccess import stage_scratch as open_stage\n\n\n"
        "def run():\n    with open_stage():\n        pass\n"
    ),
    "lazy": (
        "from decoy_engine.fileaccess import lazy_stage_scratch\n\n\n"
        "def run(scope):\n    return lazy_stage_scratch(scope)\n"
    ),
    "arena_fresh": (
        "from decoy_engine.fileaccess import ScratchArena\n\n\n"
        "def run():\n    with ScratchArena.fresh():\n        pass\n"
    ),
    "plain_dir": (
        "from decoy_engine import fileaccess\n\n\n"
        "def run():\n    with fileaccess.protected_scratch_dir():\n        pass\n"
    ),
    "allocated_dir": (
        "from decoy_engine import fileaccess\n\n\n"
        "def run(ledger):\n    return fileaccess.allocate_protected_dir(ledger, prefix='x-')\n"
    ),
}
_MODULE = "decoy_engine/seed.py"
_TABLE = f"{HEADING}\n\n| Module | Where |\n|---|---|\n| `seed.py` | the stage |\n"


def _seed(root: Path, body: str) -> Path:
    pkg = root / PACKAGE
    (pkg / "fileaccess").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "fileaccess" / "__init__.py").write_text("")
    (pkg / "seed.py").write_text(body)
    return root


@pytest.mark.parametrize("cell", sorted(_SEEDS))
def test_a_seeded_producer_without_a_row_is_seen(tmp_path: Path, cell: str) -> None:
    src = _seed(tmp_path, _SEEDS[cell])
    assert [s.split(":")[0] for s in unlisted(src, "")] == [_MODULE], f"{cell} went unseen"
    assert unlisted(src, _TABLE) == [], f"{cell}: a row did not clear it"


def test_a_module_that_makes_no_scratch_needs_no_row(tmp_path: Path) -> None:
    src = _seed(tmp_path, "def run():\n    return 1\n")
    assert unlisted(src, "") == []


def test_a_row_for_a_missing_module_is_seen(tmp_path: Path) -> None:
    src = _seed(tmp_path, "def run():\n    return 1\n")
    assert stale(src, _TABLE) == []
    assert stale(src, _TABLE.replace("seed.py", "gone.py")) == [f"{PACKAGE}/gone.py"]


def test_rows_outside_the_section_do_not_count() -> None:
    other = "| `seed.py` | x |\n\n## Scratch at rest\n\n## Next\n\n| `seed.py` | y |\n"
    assert table_modules(other) == set()
