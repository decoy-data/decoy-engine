"""F31: every public refusal entry of the DP, carrier and transform surface has the boundary.

The inventory is the two tables below, checked both ways against the live modules: a newly exposed
public function with no boundary and no total-operation reason fails, and so does a table row that
no longer matches a live callable (stale), a marker that sits on a callable that does not wrap the
named function, and a family that is not in the adapter table. There is no exemption file: the
tables are the review surface.
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
from types import ModuleType

import pytest

from decoy_engine import reasons
from decoy_engine._capacity.adapter_tables import _CODED
from decoy_engine.reasons import CodedRefusal

_MARKER = "__decoy_refusal_boundary__"

# (module, qualified name) of every entry that must carry the boundary.
BOUNDARY: frozenset[tuple[str, str]] = frozenset(
    {
        ("decoy_engine.quality.carriers", "sanitize_carrier_table"),
        ("decoy_engine.quality.carriers", "released_values"),
        ("decoy_engine.quality.carrier_adapter", "dataframe_to_carrier_table"),
        ("decoy_engine.quality.dp_fit_schema", "freeze_column_schema"),
        ("decoy_engine.quality.dp_fit_schema", "parse_column_schema"),
        ("decoy_engine.quality.dp", "check_dp_fit_request"),
        ("decoy_engine.quality.dp", "fit_dp_snapshot"),
        ("decoy_engine.quality.dp_budget", "check_epsilon_supported"),
        ("decoy_engine.quality.dp_session", "OpenDpReleaseSession.__init__"),
        ("decoy_engine.quality.dp_session", "OpenDpReleaseSession.release_row_count"),
        ("decoy_engine.quality.dp_session", "OpenDpReleaseSession.release_numeric"),
        ("decoy_engine.quality.dp_session", "OpenDpReleaseSession.release_categorical"),
        ("decoy_engine.quality.dp_session", "OpenDpReleaseSession.composed_loss"),
        ("decoy_engine.quality.dp_ledger", "ReleaseLedger.charge"),
        ("decoy_engine.quality.dp_provenance", "installed_distribution_set"),
        ("decoy_engine.quality.dp_provenance", "compute_lock_fingerprint"),
        ("decoy_engine.quality.dp_provenance", "current_platform"),
        ("decoy_engine.quality.dp_provenance", "current_cpython"),
        ("decoy_engine.quality.dp_provenance", "current_provenance"),
        ("decoy_engine.quality.dp_provenance", "check_fit_environment"),
        ("decoy_engine.quality.dp_provenance", "validate_recorded_provenance"),
        ("decoy_engine.quality.dp_provenance", "assert_lock_matches_installed"),
        ("decoy_engine.quality.dp_record._record", "coerce_recorded"),
        ("decoy_engine.execution._transforms", "check_transform_source_schema"),
        ("decoy_engine.execution._transforms", "reject_config_references_stored_index"),
        ("decoy_engine.execution._transforms", "apply_transform"),
        ("decoy_engine.execution._transforms", "apply_transforms"),
        ("decoy_engine.execution._transforms_table", "null_bearing_int_columns"),
        ("decoy_engine.execution._transforms_table", "to_transform_frame"),
        ("decoy_engine.execution._transforms_table", "apply_resident_table"),
        ("decoy_engine.execution._transforms_table", "apply_table_transforms"),
        ("decoy_engine.execution._transforms_table", "transform_resolved_source"),
    }
)

# Public callables that need no boundary, each with the reason read from its definition.
TOTAL: dict[tuple[str, str], str] = {
    ("decoy_engine.quality.carriers", "decode_flag"): "total cell codec, never raises on a cell",
    ("decoy_engine.quality.carriers", "decode_text"): "total cell codec, never raises on a cell",
    ("decoy_engine.quality.carriers", "decode_number"): "checks its bounds with a coded refusal",
    ("decoy_engine.quality.carriers", "decode_number_in_bounds"): "total cell codec",
    ("decoy_engine.quality.carriers", "resource_failure"): "boundary helper, takes an exception",
    ("decoy_engine.quality.carriers", "dp_input_boundary"): "the decorator itself",
    (
        "decoy_engine.quality.dp_session",
        "OpenDpReleaseSession.certificate_count",
    ): "len() of a dict",
    ("decoy_engine.quality.dp_ledger", "ReleaseLedger.total_epsilon"): "sums stored floats",
    ("decoy_engine.quality.dp_ledger", "ReleaseLedger.total_delta"): "sums stored floats",
    ("decoy_engine.quality.dp_ledger", "ReleaseLedger.breakdown"): "reads stored records",
    ("decoy_engine.quality.dp_record._record", "refusal_error"): "builds a ProvenanceError",
    ("decoy_engine.quality.dp_record._record", "malformed_record"): "builds a ProvenanceError",
    ("decoy_engine.execution._transforms", "transform_failed"): "builds the fallback refusal",
    ("decoy_engine.execution._transforms", "transform_boundary"): "the decorator itself",
    ("decoy_engine.execution._guards", "refuse_duplicate_field_names"): (
        "reads names only and raises with raise_bare (behavior test)"
    ),
}

_SCOPE: dict[str, tuple[str, ...]] = {
    "decoy_engine.quality.carriers": (),
    "decoy_engine.quality.carrier_adapter": (),
    "decoy_engine.quality.dp_fit_schema": (),
    "decoy_engine.quality.dp": (),
    "decoy_engine.quality.dp_budget": ("check_epsilon_supported",),
    "decoy_engine.quality.dp_session": (),
    "decoy_engine.quality.dp_provenance": (),
    "decoy_engine.quality.dp_ledger": (),
    "decoy_engine.quality.dp_record._record": (
        "refusal_error",
        "malformed_record",
        "coerce_recorded",
    ),
    "decoy_engine.execution._transforms": (),
    "decoy_engine.execution._transforms_table": (),
    "decoy_engine.execution._guards": ("refuse_duplicate_field_names",),
}


def _resolve(module: str, qualname: str):
    obj = importlib.import_module(module)
    for part in qualname.split("."):
        obj = inspect.getattr_static(obj, part)
    return obj.__func__ if isinstance(obj, (staticmethod, classmethod)) else obj


def _public_callables(mod: ModuleType, only: tuple[str, ...]) -> dict[str, object]:
    found: dict[str, object] = {}
    for name, obj in vars(mod).items():
        if name.startswith("_") or getattr(obj, "__module__", None) != mod.__name__:
            continue
        if only and name not in only:
            continue
        if inspect.isfunction(obj):
            found[name] = obj
        elif inspect.isclass(obj) and not issubclass(obj, BaseException):
            for attr, member in vars(obj).items():
                if inspect.isfunction(member) and (
                    not attr.startswith("_")
                    or (attr == "__init__" and not dataclasses.is_dataclass(obj))
                ):
                    found[f"{name}.{attr}"] = member
    return found


def problems(
    modules: dict[str, ModuleType],
    boundary: frozenset[tuple[str, str]],
    total: dict[tuple[str, str], str],
) -> list[str]:
    """Every way the inventory and the live modules disagree."""
    out: list[str] = []
    seen: set[tuple[str, str]] = set()
    for modname, mod in modules.items():
        for qual, fn in _public_callables(mod, ()).items():
            key = (modname, qual)
            seen.add(key)
            marked = getattr(fn, _MARKER, False) is True
            wrapped = getattr(fn, "__wrapped__", None)
            if key in boundary:
                if not marked:
                    out.append(f"{key}: listed but has no boundary")
                elif wrapped is None or wrapped.__name__ != fn.__name__:
                    out.append(f"{key}: marker is on a callable that does not wrap it")
            elif key in total:
                if marked:
                    out.append(f"{key}: listed as total but wrapped; move it")
            elif marked:
                out.append(f"{key}: has a boundary but is not in the inventory")
            else:
                out.append(f"{key}: public entry with no boundary and no total reason")
    for key in (*boundary, *total):
        if key not in seen:
            out.append(f"{key}: stale inventory row, no live callable")
    return out


def _live_modules() -> dict[str, ModuleType]:
    return {name: importlib.import_module(name) for name in _SCOPE}


def test_the_inventory_matches_the_live_surface():
    live = _live_modules()
    # The scoped modules list only the names the sentry owns; others (the guards module's
    # unrelated ingest helpers) are outside this slice.
    scoped = {}
    for name, mod in live.items():
        only = _SCOPE[name]
        if only:
            ns = {k: v for k, v in vars(mod).items() if k in only}
            fake = ModuleType(name)
            fake.__dict__.update(ns)
            fake.__name__ = name
            scoped[name] = fake
        else:
            scoped[name] = mod
    assert problems(scoped, BOUNDARY, TOTAL) == []


@pytest.mark.parametrize(("module", "qual"), sorted(BOUNDARY))
def test_each_boundary_entry_is_live_and_marked(module, qual):
    fn = _resolve(module, qual)
    assert getattr(fn, _MARKER, False) is True
    assert fn.__wrapped__.__name__ == fn.__name__


def test_the_public_reexports_are_the_wrapped_callables():
    import decoy_engine
    import decoy_engine.quality as quality
    from decoy_engine.execution import _transforms_table

    assert decoy_engine.apply_table_transforms is _transforms_table.apply_table_transforms
    assert quality.check_dp_fit_request is _resolve(
        "decoy_engine.quality.dp", "check_dp_fit_request"
    )


def test_seeded_a_new_public_entry_without_a_boundary_fails():
    fake = ModuleType("decoy_engine.quality.seeded")

    def fresh_entry(x):
        return x

    fresh_entry.__module__ = fake.__name__
    fake.fresh_entry = fresh_entry  # type: ignore[attr-defined]
    assert problems({fake.__name__: fake}, frozenset(), {}) == [
        "('decoy_engine.quality.seeded', 'fresh_entry'): public entry with no boundary and no total reason"
    ]


def test_seeded_a_marker_on_the_wrong_callable_fails():
    fake = ModuleType("decoy_engine.quality.seeded")

    def entry(x):
        return x

    entry.__module__ = fake.__name__
    entry.__decoy_refusal_boundary__ = True  # type: ignore[attr-defined]
    fake.entry = entry  # type: ignore[attr-defined]
    key = (fake.__name__, "entry")
    assert "does not wrap" in problems({fake.__name__: fake}, frozenset({key}), {})[0]


def test_seeded_a_stale_row_fails():
    key = ("decoy_engine.quality.carriers", "gone")
    mods = {"decoy_engine.quality.carriers": ModuleType("decoy_engine.quality.carriers")}
    assert problems(mods, frozenset({key}), {}) == [f"{key}: stale inventory row, no live callable"]


# -- the families ------------------------------------------------------------------------------

_FAMILIES = {
    "decoy_engine.quality.carriers": "CarrierError",
    "decoy_engine.quality.dp": "DpError",
    "decoy_engine.quality.dp_budget": "DpBudgetError",
    "decoy_engine.execution._transforms": "TransformError",
}


@pytest.mark.parametrize(("module", "name"), sorted(_FAMILIES.items()))
def test_each_family_is_sealed_registered_and_hinted_with_registered_codes(module, name):
    cls = getattr(importlib.import_module(module), name)
    assert issubclass(cls, CodedRefusal) and cls.__bases__ == (CodedRefusal,)
    assert (
        module,
        name,
        "quality" if module.startswith("decoy_engine.quality") else "runtime",
    ) in _CODED
    for code, hint in cls.HINTS.items():
        assert reasons.lookup(code), f"{name}: hint for an unregistered code {code!r}"
        assert hint.strip()


def test_every_engine_refusal_family_is_one_of_the_four():
    import pkgutil

    import decoy_engine

    found = set()
    for info in pkgutil.walk_packages(decoy_engine.__path__, "decoy_engine."):
        try:
            mod = importlib.import_module(info.name)
        except Exception:  # an optional dependency is absent
            continue
        for obj in vars(mod).values():
            if (
                inspect.isclass(obj)
                and issubclass(obj, CodedRefusal)
                and obj is not CodedRefusal
                and obj.__module__ == mod.__name__
            ):
                found.add((obj.__module__, obj.__name__))
    assert found == {(m, n) for m, n in _FAMILIES.items()}
