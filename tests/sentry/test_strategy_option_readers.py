"""Sentry: every option key the engine reads is in the one option list, and every listed key is read.

`transforms.option_lists` lists the options of each mask strategy and `providers_v2.option_lists`
those of each built-in provider, and plan compile refuses any other key. A handler that starts to read a new key would refuse the configs that use it, so this
scan fails first. It looks at reads of a string key (`get`, `pop`, `setdefault`, a subscript, `in`)
on a name that holds an option mapping: the usual ones (`_RECEIVERS`), and any name bound to a
`provider_config` or `strategy_config`.

- A module that belongs to some strategies or providers (`_OWNERS`) reads only their options, and
  each of their options is read in one of their modules. Every strategy handler and transform that
  reads an option has an owner row.
- Any other module reads only keys that some strategy or provider lists.
- A key the scan cannot resolve to a string is a failure, unless `_COMPUTED` names it.
- `OptionRow.written(...)` gives the options of a row that a config sets. A literal read of that
  mapping is held to the lists as every other read is. A read by a description is not a new name:
  its key is the name of the `OptionSpec`, or a sibling that `option_row` has looked up in the row.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from decoy_engine._safe_text import SafeText
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.option_row import OptionSpec, Sibling, option_row
from decoy_engine.providers_v2.option_lists import BUNDLE_ITEM_KEYS, PROVIDER_OPTION_KEYS
from decoy_engine.transforms.option_lists import (
    DERIVED_BOUNDS_KEYS,
    NER_OPTION_KEYS,
    STRATEGY_OPTION_KEYS,
)
from tests.sentry._keyed_reads import keyed_reads

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
_SCOPE = (
    "_nested_json",
    "contracts",
    "execution",
    "generation/composite",
    "generation/pool",
    "kernel",
    "plan",
    "providers_v2",
    "transforms",
    "unmask.py",
    "validation/starter_review.py",
    "verification/postmask",
)
_RECEIVERS = frozenset(
    {
        "_provider_config()",
        "bounds_raw",
        "cfg",
        "provider_config_to_dict()",
        "config",
        "extra",
        "mapping",
        "nested_cfg",
        "options",
        "pc",
        "provider_config",
        "rng_config",
        "strategy_config",
        "written()",
    }
)
_OPTION_FIELDS = ("provider_config", "strategy_config")
_HANDLERS = "execution/_strategies/"
_OWNED_FOLDERS = (_HANDLERS, "transforms/", "providers_v2/identifiers/", "generation/composite/")
_OWNERS: Mapping[str, tuple[str, ...]] = {
    "_nested_json/_rules.py": ("nested", "faker"),
    "contracts/bucketize_width.py": ("bucketize",),
    "contracts/keep_part/email_keep.py": ("email_mask",),
    "contracts/keep_part/ip_keep.py": ("ip_prefix",),
    "contracts/letter_case.py": ("faker",),
    "contracts/output_width.py": ("hash", "redact"),
    "contracts/value_keyed.py": ("faker", "composite_custom"),
    f"{_HANDLERS}_bucket_perturb.py": ("bucket_perturb",),
    f"{_HANDLERS}_bucketize.py": ("bucketize",),
    f"{_HANDLERS}_categorical.py": ("categorical",),
    f"{_HANDLERS}_code_set.py": ("code_set",),
    f"{_HANDLERS}_composite.py": ("composite_custom",),
    f"{_HANDLERS}_date_shift.py": ("date_shift",),
    f"{_HANDLERS}_formula.py": ("formula",),
    f"{_HANDLERS}_fpe.py": ("fpe",),
    f"{_HANDLERS}_hash.py": ("hash",),
    f"{_HANDLERS}_joint_mask.py": ("joint_mask",),
    f"{_HANDLERS}_ner_config.py": ("text_redact", "text_mask"),
    f"{_HANDLERS}_redact.py": ("redact",),
    f"{_HANDLERS}_text_mask.py": ("text_mask",),
    f"{_HANDLERS}_text_redact.py": ("text_redact",),
    f"{_HANDLERS}_top_code.py": ("top_code",),
    f"{_HANDLERS}_truncate.py": ("truncate",),
    f"{_HANDLERS}nested/_handler.py": ("text_redact", "text_mask"),
    "generation/composite/_factory.py": ("composite_custom",),
    "generation/composite/_name_email.py": ("composite_name_email",),
    "generation/composite/_person.py": ("composite_person",),
    "providers_v2/identifiers/_mrn.py": ("synthetic_mrn",),
    "providers_v2/identifiers/_ndc.py": ("synthetic_ndc",),
    "transforms/_codeset_config.py": ("code_set",),
    "transforms/_codeset_config_checks.py": ("code_set",),
    "transforms/_fpe_checksum.py": ("fpe",),
    "transforms/_windowed_sentinels.py": ("windowed_date",),
    "transforms/bucket_perturb.py": ("bucket_perturb",),
    "transforms/date_preserve.py": ("date_shift", "bucket_perturb", "windowed_date"),
    "transforms/date_shift.py": ("date_shift", "windowed_date"),
    "transforms/derived.py": ("derived",),
    "transforms/derived_aggregate.py": ("derived_aggregate",),
    "transforms/geo_generalize.py": ("geo_generalize",),
    "transforms/geo_options/_options.py": ("geo_generalize",),
    "transforms/group_key.py": ("group_key",),
    "transforms/grouped_series.py": ("grouped_series",),
    "transforms/joint_mask.py": ("joint_mask",),
    "transforms/fpe_options/_settings.py": ("fpe",),
    "transforms/option_lists/_bounds.py": ("derived",),
    "transforms/option_lists/_computed_rows.py": (
        "bucketize",
        "derived",
        "group_key",
        "grouped_series",
    ),
    "transforms/text_mask.py": ("text_mask",),
    "transforms/text_options/_rule.py": ("text_redact", "text_mask"),
    "transforms/windowed_date.py": ("windowed_date",),
    "transforms/zip_codes/_own_cell.py": ("geo_generalize",),
}
# Listed options that a module without an owner row reads.
_READ_ELSEWHERE = {
    # The categorical fit reads it at plan compile and in the native admission.
    ("categorical", "from_profile"),
    # `generation.composite._locality` compares each key with `KEEP_KEY`.
    ("composite_address", "keep"),
    ("composite_city_state_zip", "keep"),
    # `plan/_pool_size.py` stamps it on the column, and a `faker` child draws with it.
    ("nested", "pool_size"),
}
# Faker passes these to its own provider method, so no engine code names them.
# `tests/unit/plan/checks/test_option_keys.py` compares them with the method signatures.
_FAKER_BACKED = {
    name
    for name in PROVIDER_OPTION_KEYS
    if not name.startswith("composite_") and name not in ("synthetic_mrn", "synthetic_ndc")
}
# Keys that are not options, and what they are.
_NOT_OPTIONS = {
    "optional_fields": "set by generation as a frozenset; a config value of that name is ignored",
    "provider": "routes a nested rule's provider; the site walker removes it from the options",
    "provider_config": "the key of the option mapping itself in a column entry",
    "reference_column": "a sibling reference that no strategy takes",
}
# Modules where a receiver name holds something other than strategy options.
_OTHER_MAPPINGS = {
    "execution/_isolated_commit.py": "commit details",
    "execution/out_of_core/_duckdb.py": "DuckDB connection settings",
}
# Keys the scan cannot resolve, and what holds them to the list.
_COMPUTED = {
    (
        "contracts/keep_part/ip_keep.py",
        "key",
    ): "the two keys of `_MAXIMA`, both listed for `ip_prefix`; "
    "tests/unit/ip_prefix/test_keep_option.py",
    ("validation/starter_review.py", "option.name"): "a wizard option, held to the list by "
    "tests/unit/plan/checks/test_option_keys.py",
}


def _receiver(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return f"{_receiver(node.func)}()"
    if isinstance(node, ast.BoolOp):
        return _receiver(node.values[0])
    return ""


def _strings(node: ast.expr | None, names: Mapping[str, tuple[str, ...]]) -> tuple[str, ...] | None:
    """The strings a key expression stands for, or None when the scan cannot tell."""
    if isinstance(node, ast.Constant):
        return (node.value,) if isinstance(node.value, str) else ()
    if isinstance(node, (ast.Tuple, ast.List)):
        parts = [_strings(item, names) for item in node.elts]
        return None if None in parts else tuple(s for part in parts for s in part or ())
    if isinstance(node, ast.IfExp):
        return _strings(ast.Tuple([node.body, node.orelse], ast.Load()), names)
    if isinstance(node, ast.Name):
        return names.get(node.id)
    return None


def _uses_descriptions(tree: ast.AST) -> bool:
    """Whether a module defines or imports `OptionSpec`."""
    return any(
        (isinstance(node, ast.ClassDef) and node.name == "OptionSpec")
        or (isinstance(node, ast.ImportFrom) and any(a.name == "OptionSpec" for a in node.names))
        for node in ast.walk(tree)
    )


def _is_described(key: ast.expr) -> bool:
    """`str(spec.name)` or `when.option`: a name that an `OptionSpec` holds."""
    if isinstance(key, ast.Call) and _receiver(key) == "str()" and len(key.args) == 1:
        return isinstance(key.args[0], ast.Attribute) and key.args[0].attr == "name"
    return isinstance(key, ast.Attribute) and key.attr == "option"


def _bindings(node: ast.AST) -> Iterator[tuple[ast.expr, ast.expr | None]]:
    """`(target, value)` of an assignment or a loop, with a tuple loop target taken apart."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        yield node.targets[0], node.value
    elif isinstance(node, ast.AnnAssign):
        yield node.target, node.value
    elif isinstance(node, (ast.For, ast.comprehension)):
        if not isinstance(node.target, ast.Tuple):
            yield node.target, node.iter
        elif isinstance(node.iter, ast.Call) and _receiver(node.iter) == "zip()":
            yield from zip(node.target.elts, node.iter.args, strict=False)
        elif isinstance(node.iter, ast.Tuple):
            rows = [row.elts for row in node.iter.elts if isinstance(row, ast.Tuple)]
            for place, target in enumerate(node.target.elts):
                yield target, ast.Tuple([row[place] for row in rows], ast.Load())


def _bound_names(tree: ast.AST, names: Mapping[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """`names` plus the string constants and loop variables that `tree` binds."""
    out = dict(names)
    for node in ast.walk(tree):
        for target, value in _bindings(node):
            found = _strings(value, out)
            if isinstance(target, ast.Name) and found:
                out[target.id] = (*out.get(target.id, ()), *found)
    return out


def _reads(tree: ast.AST) -> Iterator[tuple[ast.expr, ast.expr]]:
    """`(receiver, key)` of every keyed read and every membership test."""
    yield from keyed_reads(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            yield node.comparators[0], node.left


def _option_names(tree: ast.AST) -> set[str]:
    """The names a module gives to a copy or a default of an option mapping it was handed."""
    out: set[str] = set()
    for node in ast.walk(tree):
        for target, value in _bindings(node):
            if isinstance(target, ast.Name) and value is not None and _is_option_mapping(value):
                out.add(target.id)
    return out


def _is_option_mapping(value: ast.expr) -> bool:
    if isinstance(value, ast.BoolOp):
        return _is_option_mapping(value.values[0])
    if isinstance(value, ast.IfExp):
        return _is_option_mapping(value.body)
    if isinstance(value, ast.Attribute):
        return value.attr in _OPTION_FIELDS
    if isinstance(value, ast.Subscript):
        return isinstance(value.slice, ast.Constant) and value.slice.value in _OPTION_FIELDS
    if isinstance(value, ast.Call):
        name = _receiver(value.func)
        if name in {"provider_config_to_dict", "_provider_config", "written"}:
            return True
        first = value.args[0] if value.args else None
        if name == "get":
            return isinstance(first, ast.Constant) and first.value in _OPTION_FIELDS
        return name == "dict" and first is not None and _is_option_mapping(first)
    return False


def _constants(root: Path) -> dict[str, tuple[str, ...]]:
    """Upper-case module constants of every module that hold strings, by name."""
    out: dict[str, tuple[str, ...]] = {}
    for path in sorted(root.rglob("*.py")):
        module = ast.parse(path.read_text(encoding="utf-8"))
        for name, value in _bound_names(ast.Module(module.body, []), {}).items():
            if name.isupper():
                out[name] = (*out.get(name, ()), *value)
    return out


def option_reads(root: Path = SRC) -> tuple[dict[str, set[str]], set[tuple[str, str]]]:
    """The option keys each module reads, and the `(module, key expression)` it cannot resolve."""
    imported = {name: value for name, value in _constants(root).items() if len(set(value)) < 9}
    found: dict[str, set[str]] = {}
    unresolved: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        module = path.relative_to(root).as_posix()
        if not module.startswith(_SCOPE) or module in _OTHER_MAPPINGS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = _bound_names(tree, imported)
        receivers = _RECEIVERS | _option_names(tree)
        described = _uses_descriptions(tree)
        if described:
            receivers |= {"written"}
        for receiver, key in _reads(tree):
            if _receiver(receiver) not in receivers or (described and _is_described(key)):
                continue
            keys = _strings(key, names)
            if keys is None:
                unresolved.add((module, ast.unparse(key)))
            elif keys := tuple(k for k in keys if not _is_pipeline_key(receiver, k)):
                found.setdefault(module, set()).update(keys)
    return found, unresolved


def _is_pipeline_key(receiver: ast.expr, key: str) -> bool:
    """`config` also names the whole pipeline config, whose top-level keys are its schema's."""
    return _receiver(receiver) == "config" and key in PipelineConfig.model_fields


def _options(name: str) -> set[str]:
    row = STRATEGY_OPTION_KEYS.get(name) or PROVIDER_OPTION_KEYS[name]
    extra = {
        "derived": DERIVED_BOUNDS_KEYS,
        "composite_custom": BUNDLE_ITEM_KEYS,
        "text_redact": NER_OPTION_KEYS,
        "text_mask": NER_OPTION_KEYS,
    }.get(name)
    return {*row.keys, *(extra.keys if extra is not None else ())}


def test_an_owned_module_reads_only_the_options_of_its_owners() -> None:
    reads, _ = option_reads()
    extra = {
        module: sorted(
            reads.get(module, set()) - set().union(*map(_options, owners)) - set(_NOT_OPTIONS)
        )
        for module, owners in _OWNERS.items()
    }
    assert {module: keys for module, keys in extra.items() if keys} == {}


def test_every_handler_and_transform_that_reads_an_option_has_an_owner() -> None:
    reads, _ = option_reads()
    assert {m for m in reads if m.startswith(_OWNED_FOLDERS)} <= set(_OWNERS)


def test_every_other_module_reads_listed_options_only() -> None:
    reads, _ = option_reads()
    listed = set().union(*map(_options, (*STRATEGY_OPTION_KEYS, *PROVIDER_OPTION_KEYS)))
    extra = {
        m: sorted(k - listed - set(_NOT_OPTIONS)) for m, k in reads.items() if m not in _OWNERS
    }
    assert {module: keys for module, keys in extra.items() if keys} == {}


def test_every_listed_option_is_read_by_a_module_of_its_owner() -> None:
    reads, _ = option_reads()
    unread = {
        (name, key)
        for name, row in (*STRATEGY_OPTION_KEYS.items(), *PROVIDER_OPTION_KEYS.items())
        if name not in _FAKER_BACKED
        for key in row.keys
        if not any(key in reads.get(m, ()) for m, owners in _OWNERS.items() if name in owners)
    }
    assert unread == _READ_ELSEWHERE


def test_every_option_key_resolves_to_a_string() -> None:
    _, unresolved = option_reads()
    assert unresolved == set(_COMPUTED)


def test_the_scan_sees_each_form_of_a_read(tmp_path: Path) -> None:
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "m.py").write_text(
        "_KEY = 'e'\n"
        "def run(cfg, node):\n"
        "    cfg.get('a'), cfg['b'], 'c' in cfg, node.provider_config.pop('d'), cfg[_KEY]\n"
        "    (cfg or {}).get('f')\n"
        "    [cfg[k] for k in ('g', 'h')]\n"
        "    for k, d in (('i', 1), ('j', 2)):\n"
        "        cfg.get(k, d)\n"
        "    cfg.get(node.name)\n"
        "    own = provider_config_to_dict(node.options)\n"
        "    own.get('k'), provider_config_to_dict(node).get('l')\n"
        "    raw = node.get('provider_config') or {}\n"
        "    raw['m']\n",
        encoding="utf-8",
    )
    reads, unresolved = option_reads(tmp_path)
    assert reads == {"plan/m.py": set("abcdefghijklm")}
    assert unresolved == {("plan/m.py", "node.name")}


def test_the_scan_follows_the_options_that_a_row_selects(tmp_path: Path) -> None:
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "m.py").write_text(
        "from decoy_engine.contracts.option_row import OptionSpec\n"
        "def run(row, spec, when, node, config):\n"
        "    written = row.written(config)\n"
        "    written.get(str(spec.name)), written[when.option], written.get('no_such_option')\n"
        "    chosen = row.written(config)\n"
        "    chosen.get('b'), row.written(config).get('c'), written.get(node.name)\n",
        encoding="utf-8",
    )
    (tmp_path / "plan" / "n.py").write_text(
        "def run(row, node, cfg):\n    row.written(cfg).get(str(node.name))\n", encoding="utf-8"
    )
    reads, unresolved = option_reads(tmp_path)
    assert reads == {"plan/m.py": {"no_such_option", "b", "c"}}
    assert unresolved == {("plan/m.py", "node.name"), ("plan/n.py", "str(node.name)")}


@pytest.mark.parametrize(
    "spec",
    [
        OptionSpec(SafeText.const("a"), any_text_when=Sibling("modee", "x")),
        OptionSpec(SafeText.const("a"), any_text_when=Sibling("mode", "xx")),
        OptionSpec(SafeText.const("a"), excludes=("modee",)),
        OptionSpec(SafeText.const("a"), null_refused_beside=("modee",)),
    ],
    ids=["sibling", "value", "excludes", "null"],
)
def test_a_row_refuses_a_sibling_it_does_not_have(spec: OptionSpec) -> None:
    mode = OptionSpec(SafeText.const("mode"), choices=("x", "y"))
    row = option_row(
        SafeText.const("s"),
        mode,
        replace(
            spec,
            any_text_when=Sibling("mode", "x"),
            excludes=("mode",),
            null_refused_beside=("mode",),
        ),
    )
    assert row.keys == ("mode", "a")
    with pytest.raises(ValueError, match="description of an option"):
        option_row(SafeText.const("s"), mode, spec)
