"""The scratch arena's names and creation choke points (F25 S1b, plan 4.1 and 4.2).

The arena prefix, its pending prefix and its marker name are spelled only in
`fileaccess/_scratch.py`, and `open` names a root the sweep's exact pattern matches.
`[create_choke_point]`, on `tests.sentry.fa.scan` and its resolver (aliases, `getattr`,
re-exports): the arena modules and `_rooted_dir.py` create nothing themselves, `_output.py` creates only
inside its named raw functions, each named raw function still creates, and its two private entry points
each pass their one fixed restorer.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest

from tests.sentry.fa import sinks
from tests.sentry.fa.resolve import ProjectIndex, Scope, resolve
from tests.sentry.fa.rules import indexed_modules, scoped_nodes, source_modules
from tests.sentry.fa.scan import scan_tree

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
ARENA = "decoy_engine/fileaccess/_scratch.py"
LEAF = "decoy_engine/fileaccess/_fdtree.py"  # F26 E3a-1: the arena name facts moved here
ARENA_MODULES = frozenset({ARENA, "decoy_engine/fileaccess/_scratch_sweep.py"})
OUTPUT = "decoy_engine/fileaccess/_output.py"
# Split from `_output.py`: it opens and begins stages through the creators and creates nothing.
ROOTED_DIR = "decoy_engine/fileaccess/_rooted_dir.py"
NO_CREATE_MODULES = ARENA_MODULES | {ROOTED_DIR}
OWNED_NAMES = frozenset({"ARENA_PREFIX", "_PENDING_PREFIX", "_MARKER", "_MAGIC"})
# The sweep's step 1 test (plan 4.4), used with `re.fullmatch`.
SWEEP_NAME = re.compile(r"decoy-arena-v1-[0-9a-f]{16}")
ARENA_BANNED = frozenset({"os.mkdir", "os.makedirs", "Path.mkdir", "os.chmod", "os.fchmod"}) | (
    sinks.TEMP_CREATORS
)
CREATE_FLAGS = frozenset(
    {
        "os.O_CREAT",
        "decoy_engine.fileaccess._osflags.CREAT",
        "decoy_engine.fileaccess._output._FILE_CREATE",
    }
)
# Plan 4.2: every raw creation in `_output.py` sits in one of these, plus the one flag definition.
OUTPUT_RAW = frozenset(
    {
        "_make_dir_core",
        "_create_private_core",
        "create_output_file_at",
    }
)
PRIVATE_ENTRIES = {
    "create_private_at": ["_restore_always"],
    "create_private_child_at": ["_restore_missing_owner_bits"],
}


def prefix_findings(src: Path) -> list[str]:
    """Spellings of the arena's names outside `_scratch.py`: a `decoy-arena` literal (any
    `prefix=` value included), `ARENA_PREFIX` read or looked up, or a name constant imported
    from the arena module (`_MARKER` and `_MAGIC` are common private names elsewhere)."""
    out: list[str] = []
    for rel in source_modules(src, "decoy_engine").values():
        if rel in (ARENA, LEAF):
            continue
        for node in ast.walk(ast.parse((src / rel).read_text(encoding="utf-8"))):
            text = node.value if isinstance(node, ast.Constant) else None
            if (
                (isinstance(text, str) and ("decoy-arena" in text or text == "ARENA_PREFIX"))
                or (isinstance(text, bytes) and b"decoy-arena" in text)
                or (isinstance(node, ast.Name) and node.id == "ARENA_PREFIX")
                or (isinstance(node, ast.Attribute) and node.attr == "ARENA_PREFIX")
                or (
                    isinstance(node, ast.ImportFrom)
                    and (node.module or "").endswith(("fileaccess._scratch", "fileaccess"))
                    and any(a.name in OWNED_NAMES for a in node.names)
                )
            ):
                out.append(f"{rel}:{getattr(node, 'lineno', 0)}: an arena name outside {ARENA}")
    return out


def choke_point_findings(src: Path) -> list[str]:
    """Creations outside the two choke points, and a private entry point's restorer changed."""
    sinks, index = scan_tree(src)
    out = [
        f"{s.module}:{s.line} {s.function}: {s.sink}"
        for s in sinks
        if (s.module in NO_CREATE_MODULES and s.sink in ARENA_BANNED)
        or (s.module == OUTPUT and s.sink == "os.mkdir" and s.function not in OUTPUT_RAW)
    ]
    # A name stays in `OUTPUT_RAW` only while its own body holds a raw creation.
    holders = {s.function for s in sinks if s.module == OUTPUT and s.sink in ARENA_BANNED}
    core_calls: dict[str, list[str]] = {}
    for rel, name, tree, pkg in indexed_modules(index):
        definition = _flag_definition(tree) if rel == OUTPUT else set()
        for qual, node, scope in scoped_nodes(tree, name, pkg):
            where = f"{rel}:{getattr(node, 'lineno', 0)} {qual}"
            if _is_create_flag(rel, node, scope, index) and id(node) not in definition:
                if rel == OUTPUT:
                    holders.add(qual)
                if rel in NO_CREATE_MODULES or (rel == OUTPUT and qual not in OUTPUT_RAW):
                    out.append(f"{where}: a creation flag outside the named creators")
            if isinstance(node, ast.Call) and _names_core(node.func):
                restorer = node.args[2] if len(node.args) == 3 else None
                core_calls.setdefault(f"{rel}::{qual}", []).append(getattr(restorer, "id", "?"))
            elif _names_core(node) and not _is_call_target(node, tree):
                out.append(f"{where}: _create_private_core used as a value")
    expected = {f"{OUTPUT}::{entry}": restorers for entry, restorers in PRIVATE_ENTRIES.items()}
    if core_calls != expected:
        out.append(f"_create_private_core callers {core_calls}, expected {expected}")
    out.extend(f"{OUTPUT} {name}: listed raw but creates nothing" for name in OUTPUT_RAW - holders)
    return out


# S-G6b (F25 G6-2): engine code outside `fileaccess` gets stage scratch only from `stage_scratch()`.
# A module here still makes its own arena or plain scratch directory until the named 4c slice moves
# it; an entry leaves with that slice and none is added.
STAGE_PENDING: dict[str, str] = {}
# The call sites that may pass `stage_scratch(win32_stand_in=True)`: each hands the stage only to
# `stage_child`, or hands a `ScratchDir` child (`create_dir`) to a producer that takes one, so the
# work that needs no arena (frame-only checks, an all-resident subset, scan integrity) still runs
# where there is none; an arena operation a producer reaches there refuses typed.
STAGE_STAND_IN_SITES = frozenset(
    {
        "decoy_engine/verification/postmask/runner.py",
        "decoy_engine/verification/postmask/fk_preservation.py",
        "decoy_engine/execution/pipeline/post_scan/_gate.py",
        "decoy_engine/execution/pipeline/_subset_stage.py",
        "decoy_engine/profiling/_scan_integrity.py",
    }
)
STAGE_OWN_ARENA = (".ScratchArena.fresh",)
STAGE_PLAIN_DIR = (".protected_scratch_dir",)
STAGE_UNDER_ROOT = (".open_protected_dir", ".mkdir", ".makedirs")


def _mentions_scratch_root(nodes: list[ast.AST], scope: Scope, index: ProjectIndex) -> bool:
    for top in nodes:
        for node in ast.walk(top):
            if isinstance(node, (ast.Name, ast.Attribute)) and (
                (resolve(node, scope, index) or "").endswith("scratch_root")
                or getattr(node, "id", getattr(node, "attr", "")) == "scratch_root"
            ):
                return True
    return False


def stage_scratch_findings(src: Path) -> list[str]:
    """Calls that make scratch without `stage_scratch()`: an arena of its own, a plain scratch
    directory, or `open_protected_dir(create=True)` / `Path.mkdir` under `scratch_root()`."""
    _, index = scan_tree(src)
    out: list[str] = []
    for rel, name, tree, pkg in indexed_modules(index):
        if rel.startswith("decoy_engine/fileaccess/"):
            continue
        for qual, node, scope in scoped_nodes(tree, name, pkg):
            if not isinstance(node, ast.Call):
                continue
            called = resolve(node.func, scope, index) or ""
            operands: list[ast.AST] = [*node.args, *(k.value for k in node.keywords)]
            if isinstance(node.func, ast.Attribute):
                operands.append(node.func.value)
            if called.endswith(".stage_scratch") and rel not in STAGE_STAND_IN_SITES:
                if any(k.arg == "win32_stand_in" for k in node.keywords):
                    out.append(f"{rel}:{getattr(node, 'lineno', 0)} {qual}: win32 stand-in opt-in")
            own = called.endswith(STAGE_OWN_ARENA + STAGE_PLAIN_DIR)
            if own and STAGE_PENDING.get(rel) and called.endswith(STAGE_PENDING[rel]):
                continue
            under_root = (
                called.endswith(STAGE_UNDER_ROOT) or getattr(node.func, "attr", "") == "mkdir"
            ) and _mentions_scratch_root(operands, scope, index)
            if not (own or under_root):
                continue
            out.append(f"{rel}:{getattr(node, 'lineno', 0)} {qual}: {called}")
    return out


def _is_create_flag(rel: str, node: ast.AST, scope: Scope, index: ProjectIndex) -> bool:
    if rel == OUTPUT and isinstance(node, ast.Name) and node.id == "_FILE_CREATE":
        return True
    if not isinstance(node, (ast.Name, ast.Attribute, ast.Call)):
        return False
    return resolve(node, scope, index) in CREATE_FLAGS


def _names_core(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == "_create_private_core") or (
        isinstance(node, ast.Attribute) and node.attr == "_create_private_core"
    )


def _is_call_target(node: ast.AST, tree: ast.Module) -> bool:
    return any(isinstance(n, ast.Call) and n.func is node for n in ast.walk(tree))


def _flag_definition(tree: ast.Module) -> set[int]:
    """The ids of the nodes in the one module-level `_FILE_CREATE = ...` assignment."""
    defs = [
        n
        for n in tree.body
        if isinstance(n, ast.Assign)
        and [getattr(t, "id", None) for t in n.targets] == ["_FILE_CREATE"]
    ]
    assert len(defs) == 1, "exactly one `_FILE_CREATE` definition"
    return {id(n) for n in ast.walk(defs[0])}


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("cell", ["names", "open_name", "create_choke_point", "stage_entry"])
def test_arena_prefix_used_only_by_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cell: str
) -> None:
    if cell == "names":
        assert prefix_findings(SRC) == []
    elif cell == "open_name":
        from decoy_engine.fileaccess._scratch import ARENA_PREFIX, ScratchArena

        assert ARENA_PREFIX == "decoy-arena-v1-"
        monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
        with ScratchArena.fresh() as arena:
            name = os.path.basename(arena.local_path())
            assert SWEEP_NAME.fullmatch(name), name
            assert os.listdir(tmp_path) == [name]
    elif cell == "stage_entry":
        assert stage_scratch_findings(SRC) == []
    else:
        assert choke_point_findings(SRC) == []


# -- seeded bypasses: each must be seen --------------------------------------------------------

_OUTPUT = """import os

_FILE_CREATE = os.O_WRONLY | os.O_CREAT | os.O_EXCL


def _restore_always(fd):
    pass


def _restore_missing_owner_bits(fd):
    pass


def _make_dir_core(parent_fd, name, mode):
    os.mkdir(name, mode, dir_fd=parent_fd)


def _create_private_core(dir_fd, name, restore):
    return os.open(name, _FILE_CREATE, 0o600, dir_fd=dir_fd)


def create_private_at(dir_fd, name):
    return _create_private_core(dir_fd, name, {always})


def create_private_child_at(dir_fd, name):
    return _create_private_core(dir_fd, name, {child})


def create_output_file_at(dir_fd, name, mode):
    {output_file}


def probe(fd):
    {probe}
"""
_ROOTED_DIR = """import os


class RootedOutputDir:
    def begin(self, fd):
        {begin}
"""
_CLEAN = {
    "always": "_restore_always",
    "child": "_restore_missing_owner_bits",
    "probe": "pass",
    "output_file": "return os.open(name, _FILE_CREATE, mode, dir_fd=dir_fd)",
}
_SEEDS = {
    "arena_mkdir": "import os\n\n\ndef create_dir(fd, n):\n    os.mkdir(n, 0o700, dir_fd=fd)\n",
    "arena_mkdtemp_alias": "from tempfile import mkdtemp as fresh\n\n\ndef root():\n    fresh()\n",
    "arena_chmod_getattr": "import os\n\n\ndef fix(p):\n    getattr(os, 'chmod')(p, 0o700)\n",
    "arena_fchmod": "import os\n\n\ndef fix(fd):\n    os.fchmod(fd, 0o700)\n",
    "arena_osflags_marker": (
        "import os\nfrom decoy_engine.fileaccess import _osflags\n\n\ndef marker(fd):\n"
        "    return os.open('.m', _osflags.WRONLY | _osflags.CREAT, 0o600, dir_fd=fd)\n"
    ),
    "arena_raw_marker": (
        "import os\nfrom os import O_CREAT as C\n\n\ndef marker(fd):\n"
        "    return os.open('.m', os.O_WRONLY | C, 0o600, dir_fd=fd)\n"
    ),
}
_OUTPUT_SEEDS = {
    "output_bare_mkdir": {"probe": "os.mkdir('x', 0o700, dir_fd=fd)"},
    "output_second_create": {"probe": "return os.open('x', _FILE_CREATE, 0o600, dir_fd=fd)"},
    "output_swapped_restorers": {
        "always": "_restore_missing_owner_bits",
        "child": "_restore_always",
    },
    "output_core_as_value": {"probe": "return _create_private_core"},
    "output_stale_raw_name": {"output_file": "return _make_dir_core(dir_fd, name, mode)"},
}
# The class `RootedOutputDir` moved to `_rooted_dir.py`: its mkdir and creation seeds moved too.
_ROOTED_SEEDS = {
    "rooted_bare_mkdir": "os.mkdir('x', 0o700, dir_fd=fd)",
    "rooted_second_create": "return os.open('x', os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=fd)",
}


def _seed(root: Path, files: dict[str, str]) -> Path:
    pkg = root / "decoy_engine" / "fileaccess"
    pkg.mkdir(parents=True)
    (pkg.parent / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    for rel, body in files.items():
        (pkg.parent / rel).write_text(body)
    return root


@pytest.mark.parametrize(
    "cell", sorted([*_SEEDS, *_OUTPUT_SEEDS, *_ROOTED_SEEDS, "prefix_literal"])
)
def test_a_seeded_bypass_is_seen(tmp_path: Path, cell: str) -> None:
    clean = {
        "fileaccess/_output.py": _OUTPUT.format(**_CLEAN),
        "fileaccess/_rooted_dir.py": _ROOTED_DIR.format(begin="pass"),
    }
    assert choke_point_findings(_seed(tmp_path / "clean", clean)) == []  # non-vacuity
    files = dict(clean)
    if cell == "prefix_literal":
        files["isolated.py"] = (
            "import tempfile\n\n\ndef run():\n    tempfile.mkdtemp(prefix='decoy-arena-v1-x')\n"
        )
        assert prefix_findings(_seed(tmp_path / "seeded", files)), "the literal went unseen"
        return
    if cell in _SEEDS:
        files["fileaccess/_scratch.py"] = _SEEDS[cell]
    elif cell in _ROOTED_SEEDS:
        files["fileaccess/_rooted_dir.py"] = _ROOTED_DIR.format(begin=_ROOTED_SEEDS[cell])
    else:
        files["fileaccess/_output.py"] = _OUTPUT.format(**{**_CLEAN, **_OUTPUT_SEEDS[cell]})
    assert choke_point_findings(_seed(tmp_path / "seeded", files)), f"{cell} went unseen"


_STAGE_SEEDS = {
    "aliased_fresh": (
        "from decoy_engine.fileaccess import ScratchArena as A\n\n\n"
        "def stage():\n    return A.fresh()\n"
    ),
    "plain_scratch_dir": (
        "from decoy_engine import fileaccess\n\n\ndef stage():\n"
        "    return fileaccess.protected_scratch_dir(prefix='x-')\n"
    ),
    "open_protected_under_root": (
        "from decoy_engine.fileaccess import open_protected_dir, scratch_root\n\n\n"
        "def stage():\n    return open_protected_dir(scratch_root() / 'x', create=True)\n"
    ),
    "stand_in_opt_in": (
        "from decoy_engine.fileaccess import stage_scratch\n\n\n"
        "def stage():\n    return stage_scratch(win32_stand_in=True)\n"
    ),
    "makedirs_under_root": (
        "import os\nfrom decoy_engine.fileaccess import scratch_root\n\n\n"
        "def stage():\n    os.makedirs(scratch_root() / 'x')\n"
    ),
    "mkdir_under_root": (
        "from decoy_engine.fileaccess import scratch_root\n\n\n"
        "def stage():\n    (scratch_root() / 'x').mkdir()\n"
    ),
}


@pytest.mark.parametrize("cell", sorted(_STAGE_SEEDS))
def test_a_stage_scratch_bypass_is_seen(tmp_path: Path, cell: str) -> None:
    clean = "from decoy_engine.fileaccess import stage_scratch\n\n\ndef stage():\n    return stage_scratch()\n"
    assert stage_scratch_findings(_seed(tmp_path / "clean", {"execution.py": clean})) == []
    seeded = _seed(tmp_path / "seeded", {"execution.py": _STAGE_SEEDS[cell]})
    assert stage_scratch_findings(seeded), f"{cell} went unseen"
