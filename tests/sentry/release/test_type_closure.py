"""24zj W0c1: the type-closure walker finds every engine type a root object can hand out.

It resolves names, not whole annotations, so a stub generic such as `pa.Array[Any]` cannot crash
it. The fixtures under `_closure_fixture*.py` each pin one failure mode; the engine cases pin the
edges the exclusion registry depends on.
"""

from __future__ import annotations

import importlib
import sys
import textwrap
from pathlib import Path

import pytest

import decoy_engine
from decoy_engine.contracts import stability as st
from tests.sentry.release import _closure_fixture as fx
from tests.sentry.release import _root_surface as rs
from tests.sentry.release._type_closure import (
    Closure,
    ClosureError,
    closure,
    direct_edges,
    exception_index,
    raised_names,
)

PREFIX = "tests.sentry.release._closure_fixture"


def _walk(**starts: object) -> Closure:
    return closure(starts, PREFIX)


def _short(qualified: str) -> str:
    return qualified.rsplit(".", 1)[-1]


def _names(result: Closure) -> set[str]:
    return {_short(q) for q in result.reached}


def _has(result: Closure, source: str, target: str, label: str | None = None) -> bool:
    return any(
        _short(s) == source
        and _short(t) == target
        and (label is None or lab.split(":")[0] == label)
        for s, t, lab in result.edges
    )


def test_a_union_member_is_reached() -> None:
    """AT-c1a: `Event = A | B` is expanded, so both members are reached."""
    assert {"EventA", "EventB"} <= _names(_walk(Sink=fx.Sink))


def test_raised_exceptions_become_edges() -> None:
    """AT-c1b: a `Raises:` entry and a prose "raise `X`" are edges; "raise the limit" is not."""
    built = _walk(build=fx.build)
    assert _has(built, "build", "FixtureError", "raises")
    writer = _walk(Writer=fx.Writer)
    assert _has(writer, "Writer", "ClosedFixtureError", "raises")
    assert {t for s, t, lab in writer.edges if lab == "raises"} == {
        f"{PREFIX}_base.ClosedFixtureError"
    }
    assert "limit" not in _names(writer)


def test_inherited_fields_resolve_in_their_own_module() -> None:
    """AT-c1c: `Child` inherits `np` and `pa` fields its own module cannot resolve."""
    result = _walk(Child=fx.Child)
    assert "Base" in _names(result)
    assert _has(result, "Child", "Base", "base")
    assert _has(result, "Child", "Stamp", "field")


def test_a_type_checking_name_resolves() -> None:
    """AT-c1d: `Late` is imported only under `TYPE_CHECKING`."""
    assert "Late" in _names(_walk(uses_late=fx.uses_late))


def test_an_unresolved_annotation_fails() -> None:
    """AT-c1e: a misspelled name is an error naming the owner and the name."""
    with pytest.raises(ClosureError, match=r"misspelled.*Payloadd|Payloadd.*misspelled"):
        _walk(misspelled=fx.misspelled)


def test_literal_and_annotated_metadata_are_not_names() -> None:
    """AT-c1f: `Literal["Ghost"]` and `Annotated[..., 'meta']` do not raise."""
    assert {"Payload", "Inner", "Outer"} <= _names(_walk(build=fx.build))


def test_third_party_members_are_not_walked() -> None:
    """AT-c1g: pydantic and a non-engine base add nothing; own fields still count."""
    cfg = _walk(Cfg=fx.Cfg)
    assert _has(cfg, "Cfg", "Engine", "field")
    assert all(q.startswith(PREFIX) for q in cfg.reached)
    wrapped = _walk(Wrapped=fx.Wrapped)
    assert _has(wrapped, "Wrapped", "Engine", "field")
    assert "Unreachable" not in _names(wrapped)


def _edge(result: Closure, source: str, target: str, label: str | None = None) -> bool:
    return _has(result, source, target, label)


def test_the_engine_edges_the_exclusion_registry_depends_on() -> None:
    """AT-c1h: real edges in the engine, and the whole kept set walks clean."""
    starts = {
        n: getattr(decoy_engine, n)
        for n in (
            "ProgressSink",
            "PipelineConfigError",
            "compile_plan",
            "VaultWriter",
            "read_fixed_width",
        )
    }
    pool = importlib.import_module("decoy_engine.generation.composite._bundle_pool").BundlePool
    starts["BundlePool"] = pool  # not a root name; the walk must still finish
    result = closure(starts)
    for event in (
        "PhaseEvent",
        "RateSample",
        "RouteEvent",
        "WarningEvent",
        "TerminalEvent",
        "RetryEvent",
        "CheckpointEvent",
    ):
        assert _edge(result, "ProgressSink", event), event
    assert _edge(result, "PipelineConfigError", "ConfigProblem")
    for name in ("PipelineValidationError", "PlanCompileError", "PoolCapacityError"):
        assert _edge(result, "compile_plan", name, "raises"), name
    assert _edge(result, "VaultWriter", "SecretClosedError", "raises")
    assert _edge(result, "read_fixed_width", "FileAccessDenied", "raises")
    assert not any(
        s.endswith("read_fixed_width") and t == "builtins.TypeError" for s, t, _ in result.edges
    )
    closure(rs.kept_starts())


def _optional_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, wanted: str
) -> None:
    pkg = tmp_path / name
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        textwrap.dedent(
            f"""
            try:
                import {wanted}  # noqa: F401
            except ModuleNotFoundError as exc:
                raise ImportError("needs the extra") from exc
            class {name.title()}Error(Exception): ...
            """
        )
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, name, raising=False)


def test_exception_index_tolerates_a_missing_extra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-c1i: a registered missing dependency is skipped; any other import failure is raised."""
    _optional_package(tmp_path, monkeypatch, "fx_optional", "fx_missing_dependency")
    monkeypatch.setitem(st.OPTIONAL_EXTRAS, "fx_optional", "fx_missing_dependency")
    index = exception_index("fx_optional", ["fx_optional"])
    assert "Fx_OptionalError" not in index
    _optional_package(tmp_path, monkeypatch, "fx_unregistered", "fx_missing_dependency")
    with pytest.raises(ImportError):
        exception_index("fx_unregistered", ["fx_unregistered"])
    # The engine index builds in this install and holds the engine's own exceptions.
    assert "SecretClosedError" in exception_index()


def _raised(obj: object) -> set[str]:
    return {
        qn.rsplit(".", 1)[-1]
        for qn in (
            f"{t.__module__}.{t.__qualname__}"
            for t, label in direct_edges(obj)
            if label == "raises"
        )
    }


def _engine(module: str, name: str) -> object:
    return getattr(importlib.import_module(f"decoy_engine.{module}"), name)


@pytest.mark.parametrize(
    ("layout", "doc", "expected"),
    [
        ("colon", "Raises:\n    ValueError: bad.\n    KeyError: gone.", ["ValueError", "KeyError"]),
        ("list", "Raises:\n    OSError, ValueError: bad.", ["OSError", "ValueError"]),
        ("or", "Raises:\n    OSError or ValueError: bad.", ["OSError", "ValueError"]),
        ("pipe", "Raises:\n    OSError | ValueError: bad.", ["OSError", "ValueError"]),
        ("dotted", "Raises:\n    pa.lib.ArrowInvalid: bad.", ["pa.lib.ArrowInvalid"]),
        ("single backtick", "Raises:\n    `ValueError`: bad.", ["ValueError"]),
        ("double backtick", "Raises:\n    ``ValueError``: bad.", ["ValueError"]),
        ("call", "Raises:\n    PlanCompileError(code='x') when bad.", ["PlanCompileError"]),
        (
            "call wrapped",
            "Raises:\n    PoolCapacityError(code='x') if a\n    b is large.",
            ["PoolCapacityError"],
        ),
        (
            "call bare",
            "Raises:\n    PlanCompileError(code='x')\n    KeyError",
            ["PlanCompileError"],
        ),
        ("keyword", "Raises:\n    DeterminismError on bad input.", ["DeterminismError"]),
        (
            "bullet",
            "Raises:\n\n- `PlanCompileError(code='x')`: bad.\n  more.\n- `KeyError`: y.",
            ["PlanCompileError", "KeyError"],
        ),
        ("indented bullet", "Raises:\n    - ``KeyError``: y.", ["KeyError"]),
        (
            "prose double backtick",
            "Raises ``DiscoverySqlError`` on failure.",
            ["DiscoverySqlError"],
        ),
        ("prose single backtick", "It raises `DiscoverySqlError` now.", ["DiscoverySqlError"]),
        ("prose article", "It raises an `OSError` now.", ["OSError"]),
        (
            "prose two names",
            "Raises `BaselineBindingError` or `PipelineConfigError`.",
            ["BaselineBindingError", "PipelineConfigError"],
        ),
        (
            "section ends at the next heading",
            "    Raises:\n        KeyError: y.\n    Returns:\n        ValueError: not raised.",
            ["KeyError"],
        ),
        (
            "continuation is not an entry",
            "Raises:\n    ValueError: bad\n    alone is large.",
            ["ValueError"],
        ),
        (
            "prose after the section",
            "Raises:\n\n- `KeyError`: y.\n\nPure function: same.",
            ["KeyError"],
        ),
    ],
)
def test_every_raises_layout_the_engine_uses_is_read(
    layout: str, doc: str, expected: list[str]
) -> None:
    """A `Raises:` entry is read in every spelling the engine docstrings use."""
    assert [name for name, _ in raised_names(doc)] == expected, layout


def test_real_raises_layouts_become_edges() -> None:
    """Direct edges for the engine functions where each layout was once missed."""
    graph = _engine("relationships._graph", "build_relationship_graph")
    assert {"NamespaceConfigError", "PlanCompileError"} <= _raised(graph)
    check = _engine("relationships._graph", "check_orphan_fk_policy_completeness")
    assert "PlanCompileError" in _raised(check)
    assert "PoolCapacityError" in _raised(_engine("generation.pool._cache", "PoolCache"))
    assert "DiscoverySqlError" in _raised(_engine("data_discovery", "run_discovery_sql"))
    bind = _engine("profiling.bound_baseline", "bind_baseline")
    assert {"BaselineBindingError", "PipelineConfigError"}.issubset(_raised(bind))
