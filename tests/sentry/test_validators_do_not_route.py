"""A `validators:` block never changes the route (EXPECT-OFF-ROUTE, plan section 5 and V9).

Walks the syntax tree of every module under `src/decoy_engine/execution/` and fails on a read of
the validator list: a `validators` subscript or `.get`, a name, parameter, attribute or keyword
spelled like the list, a truthiness test of it, or an import of a private `decoy_engine.validators`
module. Lifecycle code goes through the public session helpers, which this guard does not see.

No read is allowed: a `validators:` block takes the route the same job takes without it, and the
two cases that cannot stream (quarantine on `validation_fail`, a plain callable sink) are answered
by the public `resident_route_reason` helper, which this guard does not see.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

EXECUTION = Path(__file__).resolve().parents[2] / "src" / "decoy_engine" / "execution"

_NAMES = frozenset({"validators", "validators_requested", "config_validators", "validators_config"})
_PREFIXES = ("validators_ooc_",)
_KEY = "validators"
_PRIVATE_PREFIX = "decoy_engine." + "validators" + "._"

# What a plan carries to judge its result, and the sites allowed to touch it. Carriage and
# judgement only: a read of the carried config in a route decision is a route off validators, so a
# new site anywhere fails, exactly as for the validator list itself. The context fields are the caller's own
# config; the plan field and its compile site carry it; `enforce_validators` judges with it.
_JUDGEMENT_NAMES = frozenset({"validation_config", "plan_config", "judging_config"})
JUDGEMENT_SITES: dict[tuple[str, str, str], int] = {
    ("physical/_compiler.py", "keyword validation_config", "compile_physical_plan"): 1,
    ("physical/_compiler.py", "name judging_config", "compile_physical_plan"): 1,
    ("physical/_plan.py", "name validation_config", "PhysicalPlan"): 1,
    ("physical/_shadow_context.py", "keyword validation_config", "from_key_provider"): 1,
    ("physical/_shadow_context.py", "name validation_config", "ShadowContext"): 1,
    ("physical/_shadow_context.py", "name validation_config", "from_key_provider"): 1,
    ("physical/_shadow_context.py", "parameter validation_config", "from_key_provider"): 1,
    ("physical/_shadow_coordinator.py", "attribute validation_config", "_validated"): 1,
    ("physical/_shadow_coordinator.py", "keyword plan_config", "_validated"): 1,
    ("physical/_shadow_generation.py", "attribute validation_config", "enforce_validators"): 2,
    ("physical/_shadow_generation.py", "name judging_config", "enforce_validators"): 1,
    ("physical/_shadow_generation.py", "name plan_config", "enforce_validators"): 2,
    ("physical/_shadow_generation.py", "parameter plan_config", "enforce_validators"): 1,
}


def _is_validator_name(name: str) -> bool:
    return name in _NAMES or name.startswith(_PREFIXES)


def _string_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "text"`` bindings, so a key held in a constant is still the key."""
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.target, ast.Name)
        ):
            targets = [node.target.id]
        else:
            continue
        if isinstance(node.value.value, str):
            found.update(dict.fromkeys(targets, node.value.value))
    return found


def violations(source: str) -> list[str]:
    """Every validator-list read in `source`, as `line: kind`."""
    found: list[str] = []
    tree = ast.parse(source)
    consts = _string_constants(tree)
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Name) and _is_validator_name(node.id):
            found.append(f"{line}: name {node.id}")
        elif isinstance(node, ast.arg) and _is_validator_name(node.arg):
            found.append(f"{line}: parameter {node.arg}")
        elif isinstance(node, ast.Attribute) and _is_validator_name(node.attr):
            found.append(f"{line}: attribute {node.attr}")
        elif isinstance(node, ast.keyword) and node.arg and _is_validator_name(node.arg):
            found.append(f"{line}: keyword {node.arg}")
        elif isinstance(node, ast.Subscript) and _constant(node.slice, consts) == _KEY:
            found.append(f"{line}: subscript")
        elif isinstance(node, ast.Call) and _call_reads_key(node, consts):
            found.append(f"{line}: get")
        elif (
            isinstance(node, ast.ImportFrom | ast.Import) and _private_validators_import(node)
        ) or (isinstance(node, ast.Constant) and _names_private_module(node.value)):
            found.append(f"{line}: private import")
    return found


def _constant(node: ast.AST, consts: dict[str, str]) -> object:
    """A literal's value, or a module-level string constant's value when the node names one."""
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return node.value if isinstance(node, ast.Constant) else None


def _call_reads_key(node: ast.Call, consts: dict[str, str]) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "get" and node.args:
        return _constant(node.args[0], consts) == _KEY
    if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2:
        value = _constant(node.args[1], consts)
        return isinstance(value, str) and _is_validator_name(value)
    return False


def _names_private_module(text: object) -> bool:
    """A dotted path into a private `decoy_engine.validators` module, however it is spelled."""
    return isinstance(text, str) and (text + ".").startswith(_PRIVATE_PREFIX)


def _private_validators_import(node: ast.ImportFrom | ast.Import) -> bool:
    """An import that binds a private validators module, in any of its spellings.

    `from decoy_engine.validators._registry import x`, `from decoy_engine.validators import
    _registry` (aliased or not), `import decoy_engine.validators._registry as r`, and the
    relative forms, which resolve to the same module.
    """
    if isinstance(node, ast.Import):
        return any(_names_private_module(alias.name) for alias in node.names)
    module = node.module or ""
    if node.level and module.split(".")[0] == "validators":
        module = "decoy_engine." + module  # relative spelling of the same package
    if _names_private_module(module):
        return True
    if module == "decoy_engine.validators":
        return any(alias.name.startswith("_") for alias in node.names)
    return False


def _located(
    source: str, finder: Callable[[str], list[tuple[int, str]]]
) -> Counter[tuple[str, str]]:
    """The one scope scanner: each `(line, kind)` the finder reports in `source`, counted by
    (kind, innermost enclosing function or class); `<module>` at top level."""
    tree = ast.parse(source)
    scopes = [
        (node.lineno, node.end_lineno or node.lineno, node.name)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    found: Counter[tuple[str, str]] = Counter()
    for line, kind in finder(source):
        enclosing = [s for s in scopes if s[0] <= line <= s[1]]
        name = min(enclosing, key=lambda s: s[1] - s[0])[2] if enclosing else "<module>"
        found[(kind, name)] += 1
    return found


def _scan_execution(
    count: Callable[[str], Counter[tuple[str, str]]],
) -> Counter[tuple[str, str, str]]:
    """`count` applied to every module under `execution/`, keyed by (module, kind, scope)."""
    hits: Counter[tuple[str, str, str]] = Counter()
    for path in sorted(EXECUTION.rglob("*.py")):
        rel = str(path.relative_to(EXECUTION))
        for (kind, name), n in count(path.read_text()).items():
            hits[(rel, kind, name)] += n
    return hits


def _validator_reads(source: str) -> list[tuple[int, str]]:
    found = []
    for entry in violations(source):
        line_text, kind = entry.split(": ", 1)
        found.append((int(line_text), kind))
    return found


def sites(source: str) -> Counter[tuple[str, str]]:
    """Each read in `source` as (kind, enclosing function), counted; `<module>` at top level."""
    return _located(source, _validator_reads)


def _scan() -> Counter[tuple[str, str, str]]:
    return _scan_execution(sites)


def test_no_module_under_execution_reads_the_validator_list() -> None:
    assert dict(_scan()) == {}


def test_a_new_site_in_a_listed_function_fails() -> None:
    seeded = (
        'def _execute_admitted(config):\n    if config.get("validators"):\n        return None\n'
    )
    assert sites(seeded) == Counter({("get", "_execute_admitted"): 1})


@pytest.mark.parametrize(
    "snippet",
    [
        'x = config.get("validators")',
        'x = config["validators"]',
        'x = ctx.config.get("validators")',
        'x = cfg.get("validators", [])',
        "def f(validators): pass",
        "if validators:\n    pass",
        "x = bool(validators)",
        "x = not validators",
        "x = len(validators)",
        'x = getattr(ctx, "validators_requested")',
        "x = ctx.validators_requested",
        "f(validators_ooc_safe=True)",
        "from decoy_engine." + "validators._registry import validate",
        "from decoy_engine.validators import _registry",
        "from decoy_engine.validators import _registry as registry",
        "import decoy_engine." + "validators._registry as registry",
        "import decoy_engine." + "validators._registry",
        "from .validators import _registry",
        "from ..validators import _registry",
        'importlib.import_module("decoy_engine.' + 'validators._registry")',
        'VALIDATORS_KEY = "validators"\nx = cfg.get(VALIDATORS_KEY)',
        'KEY: str = "validators"\nx = cfg[KEY]',
        'KEY = "validators"\nx = getattr(ctx, KEY)',
    ],
)
def test_the_scan_sees_each_seeded_spelling(snippet: str) -> None:
    assert violations(snippet), snippet


def test_the_scan_passes_the_public_import() -> None:
    assert violations("from decoy_engine.validators import ValidationSession") == []


# --- the carried judgement config is never a route input -----------------------------------------


def _judgement_reads(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id in _JUDGEMENT_NAMES:
            found.append((node.lineno, f"name {node.id}"))
        elif isinstance(node, ast.arg) and node.arg in _JUDGEMENT_NAMES:
            found.append((node.lineno, f"parameter {node.arg}"))
        elif isinstance(node, ast.Attribute) and node.attr in _JUDGEMENT_NAMES:
            found.append((node.lineno, f"attribute {node.attr}"))
        elif isinstance(node, ast.keyword) and node.arg in _JUDGEMENT_NAMES:
            found.append((node.lineno, f"keyword {node.arg}"))
    return found


def judgement_sites(source: str) -> Counter[tuple[str, str]]:
    """Each use of a judgement-config name in `source` as (kind, enclosing function)."""
    return _located(source, _judgement_reads)


def _judgement_scan() -> Counter[tuple[str, str, str]]:
    return _scan_execution(judgement_sites)


def test_the_carried_judgement_config_is_read_only_at_the_pinned_sites() -> None:
    assert dict(_judgement_scan() - Counter(JUDGEMENT_SITES)) == {}
    assert dict(Counter(JUDGEMENT_SITES) - _judgement_scan()) == {}


@pytest.mark.parametrize(
    "snippet",
    [
        "if plan.validation_config:\n    return 'sequential'",
        "route = pick(plan_config=plan.validation_config)",
        "def decide(plan_config): pass",
        "x = judging_config(inputs.config)\nif x:\n    pass",
    ],
)
def test_a_seeded_route_branch_on_the_carried_config_is_seen(snippet: str) -> None:
    assert judgement_sites(snippet), snippet
