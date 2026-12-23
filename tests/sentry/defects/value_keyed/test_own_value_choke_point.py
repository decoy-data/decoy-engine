"""NO-OWN-VALUE S2 sentry: every keyed masking faker pick goes through `keyed_slots`.

G1. The rule "a row never receives its own value" lives in one function, `keyed_slots`. A site that
asks the key kernel for an index outside it gets no such rule. So in each masking faker site, every
keyed index call (`derive_pool_indices`, `derive_index_batch`, and a call of the `derive_slots`
parameter) must sit inside a nested function that the same site passes as `draw=` to `keyed_slots`.
There is no exemption list: a site that draws any other way fails.

The site list is read from the draw-site catalogue (`mask.faker` and `mask.faker_computed_value`:
the primary call site and every mirror), plus the two funnels the pooled draws end in, so a new
mirror is checked as soon as it is catalogued. Each native caller mirror must forward to the one
native body, `sample_faker_array`.

G2. Every site G1 selects has a live acceptance cell: a named test that exists in the acceptance
package and is not skipped. A site whose cell is deleted fails.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from decoy_engine.execution.native import DRAW_SITES
from tests.sentry._call_resolution import resolved_calls
from tests.sentry.defects.value_keyed._call_site import parse_call_site
from tests.sentry.defects.value_keyed._modules import ROOT

TESTS = Path(__file__).resolve().parents[3]

SITE_IDS = ("mask.faker", "mask.faker_computed_value")
FUNNELS = (
    "generation/pool/_modes/_value_keyed_modes.py::sample_keyed",
    "execution/native/draw/_faker_array.py::sample_faker_array",
)
# The native caller mirrors: each forwards to the one native body.
NATIVE_MIRRORS = (
    "execution/native/_operator_step.py::run_kernel_step",
    "execution/native/draw/_computed_batch.py::deterministic_computed_array",
)
NATIVE_BODY = "sample_faker_array"
KEYED_INDEX_CALLS = ("derive_pool_indices", "derive_index_batch", "derive_slots")
CHOKE_POINT = "keyed_slots"

Function = ast.FunctionDef | ast.AsyncFunctionDef


def _functions(tree: ast.AST) -> dict[str, Function]:
    """Each function of a module by its qualified name (`Class.method` or `function`)."""
    found: dict[str, Function] = {}

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, (*scope, child.name))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.setdefault(".".join((*scope, child.name)), child)

    walk(tree, ())
    return found


def _enclosing(root: Function) -> dict[int, Function]:
    """`id(call)` -> the innermost function of `root` (itself included) that holds the call."""
    owner: dict[int, Function] = {}

    def walk(node: ast.AST, inner: Function) -> None:
        for child in ast.iter_child_nodes(node):
            here = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else inner
            if isinstance(child, ast.Call):
                owner[id(child)] = inner
            walk(child, here)

    walk(root, root)
    return owner


def _draw_names(root: Function) -> set[str]:
    """Names passed as `draw=<name>` to a call of the choke point inside `root`."""
    names: set[str] = set()
    for call in resolved_calls(root, CHOKE_POINT):
        names |= {
            kw.value.id
            for kw in call.keywords
            if kw.arg == "draw" and isinstance(kw.value, ast.Name)
        }
    return names


def findings(source: str, qualified: str) -> list[str]:
    """What is wrong with the keyed index calls of one site function, as `line: call` lines.

    Names are resolved from the whole module (so a module-level import alias or re-binding of a
    keyed call is still that call), and only calls inside the selected function are judged."""
    tree = ast.parse(source)
    site = _functions(tree).get(qualified)
    if site is None:
        return [f"{qualified}: no such function"]
    owner = _enclosing(site)
    draws = _draw_names(site)
    problems: list[str] = []
    for name in KEYED_INDEX_CALLS:
        for call in resolved_calls(tree, name):
            if id(call) not in owner:
                continue
            inside = owner[id(call)]
            if inside is site or inside.name not in draws:
                problems.append(f"line {call.lineno}: {name} outside a `draw=` function")
    # The draw callback is the choke point's to call: a direct call returns unchecked picks.
    for node in ast.walk(site):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in draws:
            problems.append(
                f"line {node.lineno}: the draw function {node.func.id} is called directly"
            )
    return sorted(problems)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def site_references() -> list[str]:
    """Every `path::function` of the catalogue entries and the funnels, once each."""
    by_id = {site.draw_site_id: site for site in DRAW_SITES}
    refs: dict[str, None] = {}
    for site_id in SITE_IDS:
        site = by_id[site_id]
        for reference in (site.call_site, *site.mirror_call_sites):
            refs[parse_call_site(reference).base] = None
    for funnel in FUNNELS:
        refs[funnel] = None
    return list(refs)


# --- G1 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("reference", site_references())
def test_every_keyed_index_call_of_a_masking_faker_site_is_a_draw_function(reference: str):
    path, qualified = reference.split("::")
    assert findings(_read(path), qualified) == [], reference


def test_the_site_list_holds_the_catalogue_sites_and_both_funnels():
    refs = set(site_references())
    assert set(FUNNELS) <= refs
    assert set(NATIVE_MIRRORS) <= refs
    assert "execution/_strategies/_faker_positional.py::computed_mask_draw" in refs
    assert "generation/pool/_sampler.py::PoolSampler.sample" in refs


@pytest.mark.parametrize("mirror", NATIVE_MIRRORS)
def test_each_native_caller_mirror_resolves_and_forwards_to_the_one_native_body(mirror: str):
    path, qualified = mirror.split("::")
    site = _functions(ast.parse(_read(path))).get(qualified)
    assert site is not None, mirror
    assert resolved_calls(site, NATIVE_BODY), f"{mirror} does not call {NATIVE_BODY}"


@pytest.mark.parametrize("funnel", FUNNELS)
def test_each_funnel_calls_the_choke_point_with_a_draw_function(funnel: str):
    path, qualified = funnel.split("::")
    site = _functions(ast.parse(_read(path)))[qualified]
    assert _draw_names(site), f"{funnel} has no `draw=` function"


@pytest.mark.parametrize(
    "call",
    [
        "derive_slots(src.iloc[pos], seed=k, namespace=ns + suffix, pool_size=size)",
        "kernel.derive_index_batch(src.take(pos), mask_key=k, namespace=ns, pool_size=size)",
        "derive_pool_indices(src.iloc[pos], seed=k, namespace=ns, pool_size=size)",
    ],
)
def test_the_scan_accepts_a_keyed_call_inside_the_draw_function(call: str):
    source = (
        "def site(src, derive_slots, kernel):\n"
        "    def _draw(pos, suffix, size):\n"
        f"        return {call}\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert findings(source, "site") == []


@pytest.mark.parametrize(
    "call",
    [
        "derive_slots(src, seed=k, namespace=ns, pool_size=size)",
        "kernel.derive_index_batch(src, mask_key=k, namespace=ns, pool_size=size)",
        "derive_pool_indices(src, seed=k, namespace=ns, pool_size=size)",
        "pick(src, seed=k, namespace=ns, pool_size=size)",  # an alias of a keyed call
    ],
)
def test_the_scan_refuses_a_keyed_call_outside_the_draw_function(call: str):
    source = (
        "def site(src, derive_slots, kernel):\n"
        "    pick = derive_pool_indices\n"
        f"    slots = {call}\n"
        "    def _draw(pos, suffix, size):\n"
        "        return slots\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert findings(source, "site") != []


def test_the_scan_sees_a_module_level_import_alias_of_a_keyed_call():
    source = (
        "from m import derive_pool_indices as pick\n"
        "def site(src):\n"
        "    slots = pick(src)\n"
        "    def _draw(pos, suffix, size):\n"
        "        return slots\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert len(findings(source, "site")) == 1


def test_the_scan_judges_only_the_selected_function():
    source = (
        "from m import derive_pool_indices as pick\n"
        "def other(src):\n"
        "    return pick(src)\n"
        "def site(src):\n"
        "    def _draw(pos, suffix, size):\n"
        "        return pick(src)\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert findings(source, "site") == []


def test_the_scan_refuses_a_direct_call_of_the_draw_function():
    source = (
        "def site(src, derive_slots, reuse):\n"
        "    def _draw(pos, suffix, size):\n"
        "        return derive_slots(src, seed=k)\n"
        "    if reuse:\n"
        "        return _draw(0, '', 3)\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert len(findings(source, "site")) == 1


def test_the_scan_refuses_a_nested_function_that_is_not_passed_to_the_choke_point():
    source = (
        "def site(src, derive_slots):\n"
        "    def _other(pos, suffix, size):\n"
        "        return derive_slots(src, seed=k)\n"
        "    def _draw(pos, suffix, size):\n"
        "        return 0\n"
        "    return keyed_slots(src, values, draw=_draw)\n"
    )
    assert len(findings(source, "site")) == 1


# --- G2 ----------------------------------------------------------------------------------------

# Site id -> (test file under tests/, test function) that delivers a row through the site.
LIVE_CELLS: dict[str, tuple[str, str]] = {
    "mask.faker": (
        "acceptance/no_own_value/test_nested.py",
        "test_at_n14_a_nested_pool_leaf_never_keeps_its_source",
    ),
    "mask.faker_computed_value": (
        "acceptance/no_own_value/test_nested.py",
        "test_at_n14_each_nested_choice_leaf_is_its_own_list_and_not_its_source",
    ),
}


def _skip_marker_names(tree: ast.Module) -> set[str]:
    """Module-level names bound to a `pytest.mark.skip*` marker, here or in a `tests.` module the
    file imports them from (`NEEDS_COMPANION` is imported, not defined, in most test modules)."""

    def bound_here(module: ast.Module) -> dict[str, bool]:
        return {
            target.id: "mark.skip" in ast.unparse(node.value)
            for node in module.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }

    names = {n for n, skipping in bound_here(tree).items() if skipping}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("tests."):
            path = TESTS.parent / (node.module.replace(".", "/") + ".py")
            if not path.exists():
                continue
            defined = bound_here(ast.parse(path.read_text(encoding="utf-8")))
            names |= {a.asname or a.name for a in node.names if defined.get(a.name)}
    return names


def _is_skipped(function: Function, markers: set[str]) -> bool:
    for decorator in function.decorator_list:
        text = ast.unparse(decorator)
        if "mark.skip" in text or "mark.xfail" in text:
            return True
        root = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(root, ast.Name) and root.id in markers:
            return True
    return False


def live_cell_problems(cells: dict[str, tuple[str, str]], wanted: tuple[str, ...]) -> list[str]:
    problems: list[str] = []
    for site_id in wanted:
        if site_id not in cells:
            problems.append(f"{site_id}: no acceptance cell")
            continue
        rel, name = cells[site_id]
        tree = ast.parse((TESTS / rel).read_text(encoding="utf-8"))
        functions = _functions(tree)
        if name not in functions or _is_skipped(functions[name], _skip_marker_names(tree)):
            problems.append(f"{site_id}: {rel}::{name} is missing or skipped")
    return problems


def test_every_in_scope_site_has_a_live_acceptance_cell():
    assert live_cell_problems(LIVE_CELLS, SITE_IDS) == []


def test_a_site_without_a_cell_is_reported():
    without = {k: v for k, v in LIVE_CELLS.items() if k != "mask.faker_computed_value"}
    assert live_cell_problems(without, SITE_IDS) == [
        "mask.faker_computed_value: no acceptance cell"
    ]
    gone = {**LIVE_CELLS, "mask.faker": (LIVE_CELLS["mask.faker"][0], "test_no_such_cell")}
    assert len(live_cell_problems(gone, SITE_IDS)) == 1


def test_a_decorator_bound_to_a_skip_marker_makes_a_cell_not_live():
    tree = ast.parse(
        "import pytest\n"
        "GATED = pytest.mark.skipif(True, reason='x')\n"
        "@GATED\n"
        "def test_a(): pass\n"
        "@pytest.mark.skip\n"
        "def test_b(): pass\n"
        "def test_c(): pass\n"
    )
    markers = _skip_marker_names(tree)
    found = _functions(tree)
    assert markers == {"GATED"}
    assert [_is_skipped(found[n], markers) for n in ("test_a", "test_b", "test_c")] == [
        True,
        True,
        False,
    ]


def test_an_imported_companion_marker_is_a_skip_marker():
    tree = ast.parse("from tests.native._chunked_entry_support import NEEDS_COMPANION\n")
    assert _skip_marker_names(tree) == {"NEEDS_COMPANION"}
