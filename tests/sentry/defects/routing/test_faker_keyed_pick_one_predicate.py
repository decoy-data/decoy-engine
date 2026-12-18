"""MASK-VALUE-KEYED S2 sentry: one predicate decides which lane may run the keyed `reuse` pick.

After S2 every non-composite masking faker rule carries `deterministic: true`, so a lane that
admits a faker column on that flag alone would run the keyed `reuse` pick for a `unique` or
`match_source_cardinality` column and deliver collisions. The mode and namespace test lives in
`keyed_reuse_pick_met` (`execution/native/_requirements.py`); the config helper
`is_keyed_reuse_faker_entry` asks it. This walk collects every read of the name `deterministic`
under `src/decoy_engine/execution/` (attribute, `.get`, `getattr`, subscript) and requires the set
of modules to equal `ALLOWED`: a new module that reads the flag fails, and so does a stale row.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / "src" / "decoy_engine" / "execution"
KEY = "deterministic"

PREDICATE = "the one predicate (`keyed_reuse_pick_met`) and its seed form"
CONFIG_HELPER = "the config-side helper, which asks the predicate"
NON_FAKER = "a non-faker reader (categorical, shuffle, composite, nested child or a sample rule)"
ARGS = "passes the flag to the pool identity or the draw seed; admission already ran the predicate"
ADMISSION = "admits through the predicate before it reads the flag"

ALLOWED: dict[str, str] = {
    "native/_requirements.py": PREDICATE,
    "native/_faker_deterministic_admission.py": CONFIG_HELPER,
    "native/_faker_positional_admission.py": "names the position-keyed entry, unreachable since S2",
    "native/_operator_params.py": "the position-keyed seed test, unreachable since S2",
    "_strategies/_faker.py": "the whole-frame handler: pool identity, draw seed and sampler call",
    "_strategies/_categorical.py": NON_FAKER,
    "_strategies/_composite.py": NON_FAKER,
    "_strategies/_shuffle.py": NON_FAKER,
    "_strategies/nested/_handler.py": NON_FAKER,
    "_exact_int_sources.py": "registers exact integers for a deterministic faker",
    "_faker_degenerate_pin.py": "reads the seed flag of a deterministic faker after the entry check",
    "_pipeline_multi_table.py": NON_FAKER,
    "_chunked.py": ARGS,
    "native/_chunk_masking.py": ARGS,
    "out_of_core/_faker_native.py": ARGS,
    "out_of_core/_mask.py": ARGS,
    "_sequential_native.py": ADMISSION,
    "sequential/_faker_admission.py": ADMISSION,
    "sequential/_computed_faker.py": "the computed draw's own keyed or positional mode",
    "native/_categorical_prepared.py": NON_FAKER,
    "native/_operator_config_rejections.py": NON_FAKER,
    "out_of_core/_categorical_native.py": NON_FAKER,
    "out_of_core/_compat.py": NON_FAKER,
    "physical/_shadow_bindings.py": NON_FAKER,
    "physical/_shadow_full_frame.py": NON_FAKER,
    "pipeline/_sample.py": NON_FAKER,
}


def _is_key(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value == KEY


def reads_flag(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr == KEY and isinstance(node.ctx, ast.Load):
            return True
        if isinstance(node, ast.Subscript) and _is_key(node.slice):
            return True
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in ("get", "pop", "setdefault"):
                if node.args and _is_key(node.args[0]):
                    return True
            if isinstance(func, ast.Name) and func.id in ("get", "getattr"):
                args = node.args
                if (func.id == "get" and args and _is_key(args[0])) or (
                    func.id == "getattr" and len(args) >= 2 and _is_key(args[1])
                ):
                    return True
    return False


def _modules() -> set[str]:
    return {
        p.relative_to(ROOT).as_posix()
        for p in sorted(ROOT.rglob("*.py"))
        if reads_flag(p.read_text(encoding="utf-8"))
    }


def test_the_walk_sees_every_spelling_of_the_read():
    assert reads_flag("if seed.deterministic: pass")
    assert reads_flag("entry.get('deterministic')")
    assert reads_flag("getattr(slice_, 'deterministic', False)")
    assert reads_flag("entry['deterministic']")
    assert not reads_flag("deterministic = False")


def test_no_module_reads_the_flag_outside_the_allowlist():
    extra = _modules() - ALLOWED.keys()
    assert not extra, (
        f"decide a faker lane with keyed_reuse_pick_met, not the flag: {sorted(extra)}"
    )


def test_every_allowed_module_still_reads_it():
    stale = ALLOWED.keys() - _modules()
    assert not stale, f"drop stale allowlist rows: {sorted(stale)}"
