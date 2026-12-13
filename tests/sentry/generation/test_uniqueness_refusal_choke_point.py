"""AT-10 (GEN-UNIQUE): `uniqueness_impossible` is raised only by `raise_uniqueness_impossible`.

NO-OWN-VALUE S0b extends the same rule: `own_value_no_alternative`, `own_value_forced_swap` and
`own_value_comparison_unproven` are raised only by `raise_own_value_refusal`.

The refusal builder takes names and counts and nothing else, so no caller can format a generated
or parent value into the message. Two checks keep that true:

1. ``GenerationError(code=<uniqueness_impossible>)`` is constructed only inside the builder, in
   `generation/pool/_errors.py`. The code is recognised as the registry constant
   (``UNIQUENESS_IMPOSSIBLE``) or its literal text, through any attribute path or alias.
2. Every caller that raises the refusal calls the builder: the masking sampler today; the
   generation draw module joins `CALLERS` when it lands.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
BUILDER = "raise_uniqueness_impossible"
BUILDER_FILE = "generation/pool/_errors.py"
CALLERS = ("generation/pool/_sampler.py", "generation/_unique.py")
OWN_VALUE_BUILDER = "raise_own_value_refusal"
# Code symbol (upper case) -> the one function allowed to build the error with it.
FAMILIES = {
    "UNIQUENESS_IMPOSSIBLE": BUILDER,
    "OWN_VALUE_NO_ALTERNATIVE": OWN_VALUE_BUILDER,
    "OWN_VALUE_FORCED_SWAP": OWN_VALUE_BUILDER,
    "OWN_VALUE_COMPARISON_UNPROVEN": OWN_VALUE_BUILDER,
}


def _mentions_code(node: ast.AST) -> str | None:
    """The watched code symbol the node names (registry constant or literal text), if any."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr.upper() in FAMILIES:
            return sub.attr.upper()
        if isinstance(sub, ast.Name) and sub.id.upper() in FAMILIES:
            return sub.id.upper()
        if isinstance(sub, ast.Constant) and str(sub.value).upper() in FAMILIES:
            return str(sub.value).upper()
    return None


def _callee(call: ast.Call) -> str:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _error_names(tree: ast.AST) -> frozenset[str]:
    """`GenerationError` plus every local alias from `from ... import GenerationError as GE`."""
    names = {"GenerationError"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(a.asname for a in node.names if a.name == "GenerationError" and a.asname)
    return frozenset(names)


def refusal_constructions(source: str) -> list[tuple[int, str, str]]:
    """(line, enclosing function, code symbol) of each GenerationError built with a watched code."""
    tree = ast.parse(source)
    error_names = _error_names(tree)
    owner: dict[int, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.walk(fn):
                owner[id(child)] = fn.name
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee(node) in error_names:
            code_args = [kw.value for kw in node.keywords if kw.arg == "code"] + list(node.args[:1])
            for arg in code_args:
                symbol = _mentions_code(arg)
                if symbol:
                    out.append((node.lineno, owner.get(id(node), ""), symbol))
                    break
    return out


def calls_builder(source: str) -> bool:
    return any(
        isinstance(n, ast.Call) and _callee(n) == BUILDER for n in ast.walk(ast.parse(source))
    )


def test_only_the_builder_constructs_the_refusal():
    bad = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for line, fn, symbol in refusal_constructions(path.read_text(encoding="utf-8")):
            if (rel, fn) != (BUILDER_FILE, FAMILIES[symbol]):
                bad.append(f"{rel}:{line} builds {symbol.lower()} in {fn or '<module>'}")
    assert bad == []


def test_the_builder_is_found_so_the_scan_cannot_go_empty():
    text = (SRC / BUILDER_FILE).read_text(encoding="utf-8")
    found = {(fn, symbol) for _, fn, symbol in refusal_constructions(text)}
    assert {fn for fn, _ in found} == {BUILDER, OWN_VALUE_BUILDER}
    # All four watched codes have a producer, so a rename of one cannot hide it from the scan.
    assert {symbol for _, symbol in found} == set(FAMILIES)


@pytest.mark.parametrize("rel", CALLERS)
def test_each_caller_calls_the_builder(rel):
    assert calls_builder((SRC / rel).read_text(encoding="utf-8"))


def test_builder_is_exported_from_the_pool_package():
    text = (SRC / "generation/pool/__init__.py").read_text(encoding="utf-8")
    assert f'"{BUILDER}"' in text


@pytest.mark.parametrize(
    "snippet",
    [
        "raise GenerationError(code=reasons.runtime.UNIQUENESS_IMPOSSIBLE, message='x')",
        "raise GenerationError(code='uniqueness_impossible', message=m)",
        "raise GenerationError(code=UNIQUENESS_IMPOSSIBLE)",
        "raise GenerationError(code=str(reasons.runtime.UNIQUENESS_IMPOSSIBLE))",
        "raise errors.GenerationError(reasons.runtime.UNIQUENESS_IMPOSSIBLE, 'x')",
    ],
)
def test_scanner_catches_each_spelling(snippet):
    # M1: a bypass of the builder must be seen.
    assert refusal_constructions(snippet)


def test_scanner_catches_an_aliased_constructor():
    # M2: `from ... import GenerationError as GE` must not hide a bypass.
    snippet = (
        "from decoy_engine.errors import GenerationError as GE\n"
        "def f():\n    raise GE(code='uniqueness_impossible', message='x')"
    )
    assert refusal_constructions(snippet)


def test_scanner_ignores_other_codes():
    assert not refusal_constructions("raise GenerationError(code=reasons.runtime.DTYPE_UNSAFE)")


@pytest.mark.parametrize(
    "snippet",
    [
        "raise GenerationError(code=reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, message='x')",
        "raise GenerationError(code='own_value_forced_swap', message=m)",
        "raise GenerationError(code=OWN_VALUE_COMPARISON_UNPROVEN)",
        "raise errors.GenerationError(reasons.runtime.OWN_VALUE_FORCED_SWAP, 'x')",
    ],
)
def test_scanner_catches_a_direct_own_value_refusal(snippet):
    # NO-OWN-VALUE S0b: a bypass of `raise_own_value_refusal` must be seen.
    assert refusal_constructions(snippet)
