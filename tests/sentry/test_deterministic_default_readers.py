"""KEY-ONE sentry: the default of a column's `deterministic` flag is decided in one place.

`resolve_deterministic` (`contracts/value_keyed.py`) is the one reader that applies a default to a
raw column. Config validation stamps its answer into the dump, so every later reader sees a bool.
A second module that reads the key off a mapping with its own fallback would drift from the
resolver the day the default changes.

The scan walks the syntax tree of every module under `src/decoy_engine` and collects each read of
the string key (`.get`, `.pop`, `.setdefault`, a local alias named `get`, or a subscript). The set
of modules must equal `ALLOWED`: today's readers of the validated dump, each with its reason. The
resolver stays out of `ALLOWED` because it is the one reader, not a debt. The list may shrink; a
new entry needs a reviewed change.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
KEY = "deterministic"
RESOLVER = "contracts/value_keyed.py"

ALLOWED: dict[str, str] = {
    "execution/_chunked.py": "reads the validated dump to admit the chunked faker route",
    "execution/native/_faker_deterministic_admission.py": "reads the validated dump to admit the native value-keyed faker lane",
    "execution/native/_faker_positional_admission.py": "reads the validated dump to admit the native positional faker lane",
    "execution/native/_operator_config_rejections.py": "reads the validated dump for the native determinism gate",
    "execution/pipeline/_sample.py": "reads the validated dump to decide exact sampling",
    "generation/pool/_validate.py": "reads the validated dump to validate pool cardinality",
    "plan/_seed_envelope.py": "reads the validated dump to build the column seed",
    "plan/_serialize.py": "reads a stored plan back, not a config",
    "providers_v2/identifiers/_validate.py": "reads the validated dump for the namespace check",
    "relationships/_namespace.py": "reads the validated dump to build the namespace registry",
    "secret_providers/_requirements.py": "reads a nested child's strategy config, which the resolver does not cover",
}


def _is_key(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value == KEY


def _is_read(node: ast.AST) -> bool:
    if isinstance(node, ast.Subscript):
        return _is_key(node.slice)
    if not isinstance(node, ast.Call) or not node.args or not _is_key(node.args[0]):
        return False
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr in ("get", "pop", "setdefault")
    return isinstance(func, ast.Name) and func.id == "get"


def reads(source: str) -> bool:
    return any(_is_read(node) for node in ast.walk(ast.parse(source)))


def _modules() -> set[str]:
    return {
        path.relative_to(ROOT).as_posix()
        for path in sorted(ROOT.rglob("*.py"))
        if reads(path.read_text(encoding="utf-8"))
    }


def test_no_module_reads_the_flag_outside_the_allowlist() -> None:
    extra = _modules() - ALLOWED.keys() - {RESOLVER}
    assert not extra, f"read the flag through resolve_deterministic: {sorted(extra)}"


def test_every_allowed_module_still_reads_it() -> None:
    stale = (ALLOWED.keys() | {RESOLVER}) - _modules()
    assert not stale, f"drop stale allowlist rows: {sorted(stale)}"


def test_the_raw_secret_walk_uses_the_resolver() -> None:
    for rel in ("secret_providers/_requirements.py",):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        calls = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and (
                (isinstance(n.func, ast.Name) and n.func.id == "resolve_deterministic")
                or (isinstance(n.func, ast.Attribute) and n.func.attr == "resolve_deterministic")
            )
        ]
        assert calls, f"{rel} must call resolve_deterministic"


def test_seeded_spellings_are_found() -> None:
    for src in (
        "def f(c):\n    return c.get('deterministic')\n",
        "def f(c):\n    return c.get('deterministic', False)\n",
        "def f(c):\n    return c['deterministic']\n",
        "def f(c):\n    return c.pop('deterministic')\n",
        "def f(c):\n    get = c.get\n    return get('deterministic', False)\n",
    ):
        assert reads(src), src
    assert not reads("def f(c):\n    return c.get('other')\n")
    assert not reads("def f():\n    return {'deterministic': True}\n")
