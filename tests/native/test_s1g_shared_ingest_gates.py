"""BUCKET-TOPCODE-NATIVE S1g: the shared F06 projection and the shared top_code column selection.

The compiled plan and the validated config must read one definition of both, so a route that
has only the config (unified admission) cannot drift from the route that has the plan.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.declared_casting import declared_provider_config_items
from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution._runner import top_code_exact_columns
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests.physical._shadow_helpers import build_config, write_read_only_fixture

ROOT = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"


@pytest.mark.parametrize(
    ("strategy", "entry", "want"),
    [
        ("bucketize", {"logical_type": "integer"}, (("declared_integer_output", True),)),
        (
            "bucketize",
            {"logical_type": "integer", "provider_config": {"width": 10}},
            (("declared_integer_output", True), ("width", 10)),
        ),
        (
            "bucketize",
            {"logical_type": "decimal", "provider_config": {"width": 10}},
            (("width", 10),),
        ),
        ("bucketize", {"provider_config": {"width": 10}}, (("width", 10),)),
        ("top_code", {"logical_type": "integer", "provider_config": {"cap": 5}}, (("cap", 5),)),
        (
            "bucketize",
            {"logical_type": "integer", "provider_config": "bad"},
            (("declared_integer_output", True),),
        ),
        ("bucketize", {"provider_config": None}, ()),
    ],
)
def test_the_f06_projection_is_the_sorted_provider_items_plus_the_declared_flag(
    strategy: str, entry: dict[str, Any], want: tuple[tuple[str, Any], ...]
) -> None:
    assert declared_provider_config_items(strategy, entry) == want


def _compiled_provider_config(tmp_path: Path, entry: dict[str, Any]) -> tuple[Any, ...]:
    source = pa.table({"n": pa.array([1, 22, 7], pa.int64())})
    path = write_read_only_fixture(tmp_path, source, "f06")
    config = build_config(tmp_path, "t", path, [{"name": "n", "strategy": "bucketize", **entry}])
    profile = profile_source(config, seed=1)
    plan = compile_plan(config, profile, decoy_engine_version="s1g", sources=NO_SOURCES)
    ((_, table_seed),) = plan.seed_envelope.per_table
    seed = dict(table_seed.per_column)["n"]
    return seed.provider_config


def test_the_plan_stamps_exactly_what_the_shared_projection_returns(
    tmp_path: Path,
) -> None:
    entry = {"provider_config": {"width": 10}}
    got = _compiled_provider_config(tmp_path, entry)
    assert got == declared_provider_config_items("bucketize", entry)


def test_the_flag_literal_has_one_writer() -> None:
    """The seed envelope no longer spells the flag: the contract helper is its one writer."""
    text = (ROOT / "plan" / "_seed_envelope.py").read_text(encoding="utf-8")
    assert "declared_integer_output" not in text


@pytest.mark.parametrize(
    ("records", "want"),
    [
        ([("t", "top_code", ("v",))], {"t": {"v"}}),
        ([("t", "top_code", ("a", "b")), ("u", "top_code", ("c",))], {"t": {"a", "b"}, "u": {"c"}}),
        ([("t", "bucketize", ("v",)), ("t", "redact", ("w",))], {}),
        ([], {}),
    ],
)
def test_top_code_selection_reads_only_top_code_records(
    records: list[tuple[str, str, tuple[str, ...]]], want: dict[str, set[str]]
) -> None:
    assert top_code_exact_columns(records) == want


def test_unified_ingest_receives_the_top_code_column_as_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A null-bearing integer `top_code` column must reach the real unified conversion as an
    exact column, or its values past 2**53 round through float64 before the mask runs."""
    source = pa.table({"v": pa.array([2**53 + 1, None, 5], pa.int64())})
    path = write_read_only_fixture(tmp_path, source, "tc")
    provider_config = {"cap": 10, "over_label": "OVER"}
    config = build_config(
        tmp_path,
        "t",
        path,
        [{"name": "v", "strategy": "top_code", "provider_config": provider_config}],
    )
    profile = profile_source(config, seed=1)
    seen: list[frozenset[str]] = []
    real = admission.to_pandas_fk_safe

    def spy(table: pa.Table, exact: Any, **kw: Any) -> Any:
        seen.append(frozenset(exact))
        return real(table, exact, **kw)

    monkeypatch.setattr(admission, "to_pandas_fk_safe", spy)
    admission.cheap_admission(
        route="full_frame",
        route_chunked=False,
        resolved_substrate="pandas",
        sink=None,
        source_loader=None,
        fidelity_report=False,
        vault_writer=None,
        config=config,
        profile=profile,
        table_kinds={"t": "mask"},
        caller_sources={"t": source},
    )
    assert seen == [frozenset({"v"})]
