"""ENV-FREEZE E1: every `DECOY_*` environment name the engine reads is listed, with a tier.

`docs/frozen-surfaces.md` has one "Environment variables" row. Its second cell lists each name as a
code span `` `NAME: public` `` or `` `NAME: internal` ``. A public name keeps its spelling and meaning
for the life of 1.x; an internal name may change in any release.

"Read by the code" means a read site, not any string that spells the name, so a diagnostic string
cannot keep a removed read alive. Python (AST): the first argument of `os.environ.get`, `os.getenv`,
`os.environ.setdefault`, `os.environ.pop` and `env_flag`, the key of `os.environ[...]` in a load
context, and the left side of `<x> in os.environ`. The argument is a string literal, or a name bound
at module level to a string literal in any engine module. Rust (regex): `env::var(_os)` with a
literal or a `const NAME: &str = "DECOY_...";` of the same crate. The `FLAGS` registry is not a
source of live names. Known limit: a name built at run time (an f-string) is not seen; none exists.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from scripts.release.frozen_map import rows

from decoy_engine.internal.env_flags import FLAGS
from tests.sentry.layout import section

ROOT = Path(__file__).resolve().parents[3]
MAP = ROOT / "docs" / "frozen-surfaces.md"
OTHER_HEADING = "## Other frozen surfaces"
ROW = "Environment variables"
TIERS = ("public", "internal")
RETIRED = ("DECOY_PK_LENIENT", "DECOY_FK_STRICT_DETERMINISM")
SELF = "tests/sentry/release/test_env_names.py"

_NAME = re.compile(r"DECOY_[A-Z0-9_]+")
_SPAN = re.compile(r"`([^`]+)`")
_TIER_SPAN = re.compile(r"(DECOY_[A-Z0-9_]+): ([A-Za-z0-9_-]+)")
_RS_LITERAL = re.compile(r'env::var(?:_os)?\(\s*"(DECOY_[A-Z0-9_]+)"')
_RS_IDENT = re.compile(r"env::var(?:_os)?\(\s*([A-Z_][A-Z0-9_]*)\s*\)")
_RS_CONST = re.compile(
    r'const\s+([A-Z_][A-Z0-9_]*)\s*:\s*&(?:\'static\s+)?str\s*=\s*"(DECOY_[A-Z0-9_]+)"'
)

# A call whose first argument is an environment name.
_READ_CALLS = {"get", "getenv", "setdefault", "pop"}


def _is_environ(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "environ"


def _ident(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def python_constants(sources: dict[str, str]) -> dict[str, str]:
    """Module-level `NAME = "DECOY_..."` constants from every module, one global map.

    Two different values for one identifier fail the test: a guess here would hide a name.
    """
    found: dict[str, str] = {}
    for path, text in sources.items():
        for node in ast.parse(text).body:
            if not isinstance(node, ast.Assign | ast.AnnAssign) or node.value is None:
                continue
            value = node.value
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                continue
            if not _NAME.fullmatch(value.value):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    assert found.setdefault(target.id, value.value) == value.value, (
                        f"{path}: constant {target.id} has two different DECOY_ values"
                    )
    return found


def _read_keys(tree: ast.AST) -> list[ast.expr]:
    """The expression naming the variable at each read site in one module."""
    keys: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in _READ_CALLS:
                owner = func.value
                if _is_environ(owner) or (isinstance(owner, ast.Name) and owner.id == "os"):
                    keys.append(node.args[0])
            elif _ident(func) == "env_flag":
                keys.append(node.args[0])
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            if _is_environ(node.value):
                keys.append(node.slice)
        elif isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators, strict=False):
                if isinstance(op, ast.In) and _is_environ(right):
                    keys.append(node.left)
    return keys


def python_names(sources: dict[str, str]) -> set[str]:
    """DECOY_ names at Python read sites."""
    consts = python_constants(sources)
    found: set[str] = set()
    for text in sources.values():
        for key in _read_keys(ast.parse(text)):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                found.add(key.value)
            elif (ident := _ident(key)) in consts:
                found.add(consts[ident])
    return {name for name in found if _NAME.fullmatch(name)}


def rust_names(sources: dict[str, str]) -> set[str]:
    """DECOY_ names at Rust `env::var` read sites; a const resolves within the crate."""
    consts = {name: value for text in sources.values() for name, value in _RS_CONST.findall(text)}
    found: set[str] = set()
    for text in sources.values():
        found.update(_RS_LITERAL.findall(text))
        found.update(consts[i] for i in _RS_IDENT.findall(text) if i in consts)
    return found


def source_names(root: Path = ROOT) -> set[str]:
    py = {
        str(p): p.read_text(encoding="utf-8") for p in (root / "src" / "decoy_engine").rglob("*.py")
    }
    rs = {
        str(p): p.read_text(encoding="utf-8")
        for p in (root / "decoy-engine-native" / "src").rglob("*.rs")
    }
    return python_names(py) | rust_names(rs)


def mapped(text: str) -> list[tuple[str, str]]:
    """Every code span of the one "Environment variables" row's second cell, as (name, tier)."""
    found = [r for r in rows(section(text, OTHER_HEADING)) if r[0] == ROW]
    assert len(found) == 1, f"expected one {ROW!r} row, found {len(found)}"
    out: list[tuple[str, str]] = []
    for span in _SPAN.findall(found[0][1]):
        match = _TIER_SPAN.fullmatch(span)
        out.append((match.group(1), match.group(2)) if match else (span, "<unparsed>"))
    return out


def findings(
    text: str, live: set[str], registered: frozenset[str] | set[str] = frozenset()
) -> list[str]:
    tiers: dict[str, set[str]] = {}
    problems: list[str] = []
    for name, tier in mapped(text):
        if tier == "<unparsed>":
            problems.append(f"unparsed span: {name}")
            continue
        if tier not in TIERS:
            problems.append(f"unknown tier for {name}: {tier}")
        tiers.setdefault(name, set()).add(tier)
    problems += [f"env name with no tier span: {n}" for n in sorted(live - set(tiers))]
    problems += [f"tier span for a name no code reads: {n}" for n in sorted(set(tiers) - live)]
    problems += [
        f"contradictory tiers for {n}: {sorted(t)}" for n, t in sorted(tiers.items()) if len(t) > 1
    ]
    problems += [f"registered but never read: {n}" for n in sorted(registered - live)]
    return problems


def _map() -> str:
    return MAP.read_text(encoding="utf-8")


def _flag_names() -> set[str]:
    return {name for name in FLAGS if _NAME.fullmatch(name)}


def test_the_real_map_is_clean() -> None:
    assert findings(_map(), source_names(), _flag_names()) == []


def test_the_scan_finds_the_known_names() -> None:
    assert {
        "DECOY_SFTP_KNOWN_HOSTS",
        "DECOY_PACK_SIGNING_KEY",
        "DECOY_NATIVE_MASK_THREAD_KNEE",
        "DECOY_ENGINE_NATIVE_FORCE_PANIC_IN_WORKER",
    } <= source_names()


def test_retired_names_are_gone() -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not available here, so the tracked files cannot be listed")
    listing = subprocess.run(  # noqa: S603 -- fixed argument list, no untrusted input
        [git, "ls-files", "-z", "src", "tests"], cwd=ROOT, capture_output=True, check=False
    )
    if listing.returncode != 0:
        pytest.skip("git ls-files is not available here, so the tracked files cannot be listed")
    hits = []
    for rel in listing.stdout.decode().split("\0"):
        path = ROOT / rel
        if not rel or rel == SELF or not path.is_file():
            continue
        data = path.read_bytes()
        hits += [f"{rel}: {name}" for name in RETIRED if name.encode() in data]
    assert hits == []


# Seeded sources prove each case the sentry relies on.

_HEAD = "| S | C | Code | Test |\n|---|---|---|---|\n"


def _doc(cell: str) -> str:
    row = f"| {ROW} | {cell} | `src/decoy_engine/x.py` | `tests/x.py` |\n"
    return f"{OTHER_HEADING}\n\n{_HEAD}{row}\n## Next\n"


def test_a_missing_span_is_found() -> None:
    assert findings(_doc("`DECOY_A: public`"), {"DECOY_A", "DECOY_B"}) == [
        "env name with no tier span: DECOY_B"
    ]


def test_a_stale_span_is_found() -> None:
    assert findings(_doc("`DECOY_A: public`; `DECOY_GONE: public`"), {"DECOY_A"}) == [
        "tier span for a name no code reads: DECOY_GONE"
    ]


def test_two_tiers_for_one_name_are_found() -> None:
    cell = "`DECOY_ML_DISABLED: public`; `DECOY_ML_DISABLED: internal`"
    assert findings(_doc(cell), {"DECOY_ML_DISABLED"}) == [
        "contradictory tiers for DECOY_ML_DISABLED: ['internal', 'public']"
    ]


def test_a_lowercase_or_unknown_tier_is_found() -> None:
    assert findings(_doc("`DECOY_A: frozen`"), {"DECOY_A"}) == ["unknown tier for DECOY_A: frozen"]
    assert findings(_doc("`DECOY_HOME: V2`"), {"DECOY_HOME"}) == ["unknown tier for DECOY_HOME: V2"]


def test_an_unparsed_span_is_found() -> None:
    result = findings(_doc("`DECOY_A: public`; `DECOY_HOME public`"), {"DECOY_A"})
    assert result == ["unparsed span: DECOY_HOME public"]


def test_a_registered_flag_nobody_reads_is_found() -> None:
    result = findings(_doc("`DECOY_ML_DISABLED: public`"), set(), {"DECOY_ML_DISABLED"})
    assert result == [
        "tier span for a name no code reads: DECOY_ML_DISABLED",
        "registered but never read: DECOY_ML_DISABLED",
    ]


def test_the_row_must_exist_once() -> None:
    with pytest.raises(AssertionError):
        mapped(f"{OTHER_HEADING}\n\n{_HEAD}| Other | `DECOY_A: public` | `c` | `t` |\n")


def test_a_constant_read_through_environ_get_is_found() -> None:
    src = 'import os\nSEEDED_ENV = "DECOY_SEEDED"\nx = os.environ.get(SEEDED_ENV)\n'
    assert python_names({"a.py": src}) == {"DECOY_SEEDED"}


def test_a_constant_from_another_module_is_found() -> None:
    mods = {
        "a.py": 'KEY_ENV = "DECOY_SEEDED"\n',
        "b.py": "import os\nfrom a import KEY_ENV\nos.getenv(KEY_ENV)\n",
    }
    assert python_names(mods) == {"DECOY_SEEDED"}


def test_each_python_read_form_is_found() -> None:
    src = (
        "import os\n"
        'os.getenv("DECOY_A")\n'
        'os.environ.setdefault("DECOY_B", "1")\n'
        'os.environ.pop("DECOY_C", None)\n'
        'os.environ["DECOY_D"]\n'
        'if "DECOY_E" in os.environ: pass\n'
        'env_flag("DECOY_F", None)\n'
    )
    assert python_names({"a.py": src}) == {f"DECOY_{c}" for c in "ABCDEF"}


def test_a_write_is_not_a_read() -> None:
    src = 'import os\nos.environ["DECOY_W"] = "1"\nenv = {"DECOY_X": "1"}\n'
    assert python_names({"a.py": src}) == set()


def test_a_diagnostic_constant_never_read_is_not_a_name() -> None:
    src = 'HEADERS_SETTING = "DECOY_SEEDED"\nmsg = f"set {HEADERS_SETTING}"\n'
    assert python_names({"a.py": src}) == set()


def test_a_name_inside_a_longer_string_is_not_a_name() -> None:
    src = 'import os\nos.environ.get("see DECOY_SEEDED for details")\nx = "set DECOY_SEEDED=1"\n'
    assert python_names({"a.py": src}) == set()


def test_two_values_for_one_constant_fail() -> None:
    with pytest.raises(AssertionError):
        python_constants({"a.py": 'K = "DECOY_A"\n', "b.py": 'K = "DECOY_B"\n'})


def test_a_rust_const_read_is_found() -> None:
    src = 'const KNEE_ENV: &str = "DECOY_SEEDED_RS";\nlet v = std::env::var(KNEE_ENV);\n'
    assert rust_names({"a.rs": src}) == {"DECOY_SEEDED_RS"}
    assert rust_names({"a.rs": 'std::env::var_os("DECOY_LIT").is_some()'}) == {"DECOY_LIT"}
    assert rust_names({"a.rs": 'const OTHER: &str = "DECOY_NOT_READ";'}) == set()
