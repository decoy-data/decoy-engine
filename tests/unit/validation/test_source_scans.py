"""engine-v2 S10 slice 4a: source-comparison scans (null_audit, leakage, sampled_values)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest

from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from decoy_engine.validation.post._checks._leakage import run_leakage
from decoy_engine.validation.post._checks._null_audit import run_null_audit
from decoy_engine.validation.post._checks._sampled_values import run_sampled_values
from decoy_engine.validation.post._scan import ScanContext

_REG = get_default_registry()
_GRAPH = RelationshipGraph(edges=(), ordering=())
_NS = NamespaceRegistry(bindings=())


def _seed(strategy: str) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy=strategy,
        provider="person_email",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
    )


def _ctx(
    plan_cols: tuple[tuple[str, ColumnSeed], ...],
    output: pa.Table,
    source: pa.Table,
    *,
    sample_size: int = 100,
) -> ScanContext:
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=b"\x00" * 8,
            per_table=(("t", TableSeed(per_column=plan_cols, per_group=())),),
        )
    )
    return ScanContext(
        plan=plan,  # type: ignore[arg-type]
        outputs={"t": output},
        sources={"t": source},
        profile=SimpleNamespace(tables=()),  # type: ignore[arg-type]
        registry=_REG,
        relationship_graph=_GRAPH,
        namespace_registry=_NS,
        sample_size=sample_size,
    )


class TestNullAudit:
    def test_matching_null_positions_pass(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")),),
            output=pa.table({"a": ["MX", None, "MY"]}),
            source=pa.table({"a": ["x", None, "y"]}),
        )
        outcome = run_null_audit(ctx)
        assert outcome.failed is False
        assert outcome.null_counts["t.a"].source_nulls == 1
        assert outcome.null_counts["t.a"].output_nulls == 1

    def test_moved_null_fails(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")),),
            output=pa.table({"a": ["MX", "MY", "MZ"]}),  # no null where source had one
            source=pa.table({"a": ["x", None, "y"]}),
        )
        assert run_null_audit(ctx).failed is True


class TestLeakage:
    def test_no_overlap_passes(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")),),
            output=pa.table({"a": ["MX", "MY"]}),
            source=pa.table({"a": ["x", "y"]}),
        )
        assert run_leakage(ctx).failed is False

    def test_leaked_source_value_hard_fails_count_only(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")),),
            output=pa.table({"a": ["x", "MY"]}),  # "x" survived from source
            source=pa.table({"a": ["x", "y"]}),
        )
        outcome = run_leakage(ctx)
        assert outcome.failed is True
        assert outcome.warnings[0].code == "source_value_leak"
        assert outcome.warnings[0].detail["leaked_count"] == 1
        assert "x" not in str(outcome.warnings[0].detail)  # never echo the leaked value

    def test_passthrough_excluded(self) -> None:
        ctx = _ctx(
            (("a", _seed("passthrough")),),
            output=pa.table({"a": ["x", "y"]}),  # equals source, but passthrough
            source=pa.table({"a": ["x", "y"]}),
        )
        assert run_leakage(ctx).failed is False


def _counted(strategy: str, counts: dict[tuple[str, str], tuple[int, int]] | None) -> ScanContext:
    """A leakage context for column "a" whose rows give `(compared, identical)` as the counts.

    `None` builds a column the scan cannot check: its output has fewer rows than its source.
    """
    if counts is None:
        src = pa.table({"a": ["x"] * 3})
        return _ctx((("a", _seed(strategy)),), output=src.slice(0, 2), source=src)
    compared, identical = counts[("t", "a")]
    src = [f"s{i}" for i in range(compared)]
    out = src[:identical] + [f"m{i}" for i in range(identical, compared)]
    return _ctx((("a", _seed(strategy)),), output=pa.table({"a": out}), source=pa.table({"a": src}))


class TestLeakageRowLevel:
    """faker and date_shift are judged row by row against their own source cells."""

    def test_faker_with_no_own_row_matches_passes(self) -> None:
        assert run_leakage(_counted("faker", {("t", "a"): (100, 0)})).failed is False

    def test_faker_one_percent_own_row_matches_passes(self) -> None:
        assert run_leakage(_counted("faker", {("t", "a"): (100, 1)})).failed is False

    def test_faker_five_percent_own_row_matches_fails_count_only(self) -> None:
        outcome = run_leakage(_counted("faker", {("t", "a"): (100, 5)}))
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 5

    @pytest.mark.parametrize("strategy", ["faker", "date_shift"])
    def test_a_column_that_cannot_be_compared_row_by_row_takes_the_value_set_path(
        self, strategy: str
    ) -> None:
        # The output has fewer rows than its source, so no row pairing exists. The source value
        # "x" is copied into the output, which main's value-set check fails.
        outcome = run_leakage(_counted(strategy, None))
        assert outcome.failed is True
        assert outcome.warnings[0].code == "source_value_leak"
        assert outcome.warnings[0].detail["leaked_count"] == 1

    def test_date_shift_with_some_zero_shifts_passes(self) -> None:
        assert run_leakage(_counted("date_shift", {("t", "a"): (4, 1)})).failed is False

    def test_date_shift_that_moved_nothing_fails(self) -> None:
        outcome = run_leakage(_counted("date_shift", {("t", "a"): (3, 3)}))
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 3

    def test_date_shift_with_fewer_than_three_eligible_rows_passes(self) -> None:
        assert run_leakage(_counted("date_shift", {("t", "a"): (2, 2)})).failed is False

    def test_value_set_strategy_still_fails_on_shared_value(self) -> None:
        ctx = _ctx(
            (("a", _seed("fpe")),),
            output=pa.table({"a": ["y", "MZ"]}),  # "y" is row 1's source value, now on row 0
            source=pa.table({"a": ["x", "y"]}),
        )
        assert run_leakage(ctx).failed is True


class TestLeakageFkChild:
    """An FK child is not row-judged: it takes the value-set path, exactly as on main."""

    @staticmethod
    def _ctx(src: list[str], out: list[str]) -> ScanContext:
        ctx = _ctx(
            (("a", _seed("faker")),), output=pa.table({"a": out}), source=pa.table({"a": src})
        )
        edge = SimpleNamespace(child_table="t", child_columns=("a",))
        return dataclasses.replace(ctx, relationship_graph=SimpleNamespace(edges=(edge,)))  # type: ignore[arg-type]

    def test_orphans_kept_above_the_ratio_report_a_leak_count_only(self) -> None:
        src = [f"k{i}" for i in range(10)]
        out = src[:3] + [f"m{i}" for i in range(3, 10)]  # 3 of 10 kept by the PRESERVE policy
        outcome = run_leakage(self._ctx(src, out))
        assert outcome.failed is True
        assert outcome.warnings[0].code == "source_value_leak"
        assert outcome.warnings[0].detail["leaked_count"] == 3

    def test_every_child_on_one_unchanged_parent_key_is_one_leaked_value(self) -> None:
        # The value-set count is distinct values. A row-level path would count 10 rows.
        src = ["k0"] * 10
        outcome = run_leakage(self._ctx(src, list(src)))
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 1

    def test_clean_child_passes(self) -> None:
        src = [f"k{i}" for i in range(10)]
        assert run_leakage(self._ctx(src, [f"m{i}" for i in range(10)])).failed is False

    def test_a_child_whose_type_changed_passes_as_on_main(self) -> None:
        # An integer parent key masked to a textual faker value (person_email).
        ctx = self._ctx(["1", "2"], ["x@a.test", "y@a.test"])
        ctx = dataclasses.replace(ctx, sources={"t": pa.table({"a": pa.array([1, 2], pa.int64())})})
        outcome = run_leakage(ctx)
        assert outcome.failed is False
        assert not outcome.warnings

    def test_a_quarantined_row_does_not_make_the_child_uncomparable(self) -> None:
        full = [f"k{i}" for i in range(4)]
        aligned = full[:1] + full[2:]  # row 1 quarantined
        ctx = self._ctx(full, list(aligned))  # every kept child still holds its own value
        ctx = dataclasses.replace(ctx, aligned_sources={"t": pa.table({"a": aligned})})
        outcome = run_leakage(ctx)
        assert outcome.failed is True
        assert outcome.warnings[0].code == "source_value_leak"
        assert outcome.warnings[0].detail["leaked_count"] == 3


class TestLeakageRowLevelRegistry:
    """`ROW_LEVEL` is the one mapping: every key gets a row-level verdict from the scan."""

    def test_every_registered_strategy_is_judged_row_by_row(self) -> None:
        from decoy_engine.internal.row_level_leak import ROW_LEVEL

        for strategy in ROW_LEVEL:
            ctx = _counted(strategy, {("t", "a"): (4, 4)})  # every compared row kept its source
            outcome = run_leakage(ctx)
            assert outcome.failed is True, strategy
            assert outcome.warnings[0].code == "source_value_leak", strategy
            assert outcome.warnings[0].detail["leaked_count"] == 4, strategy

    def test_a_copied_faker_cell_is_counted_on_the_delivered_padded_text(
        self, tmp_path: Path
    ) -> None:
        from tests.unit.validation.test_sample_filter import _padded_plan

        src = ["Al", "Bo", "Cy", "Di"]
        out = pa.table({"a": [f"{v:<4}" for v in src]})  # F06 published every cell padded
        ctx = _ctx((("a", _seed("faker")),), output=out, source=pa.table({"a": src}))
        plan = SimpleNamespace(
            seed_envelope=ctx.plan.seed_envelope, declared_casting=_padded_plan(tmp_path, "a")
        )
        outcome = run_leakage(dataclasses.replace(ctx, plan=plan))  # type: ignore[arg-type]
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 4


class TestLeakageEmptySelections:
    def test_date_shift_that_ran_on_no_row_passes_without_a_warning(self) -> None:
        outcome = run_leakage(_counted("date_shift", {("t", "a"): (0, 0)}))
        assert outcome.failed is False
        assert outcome.warnings == ()

    def test_faker_that_ran_on_no_row_passes(self) -> None:
        assert run_leakage(_counted("faker", {("t", "a"): (0, 0)})).failed is False


class TestLeakageValueReuse:
    """B1: value-reuse strategies (shuffle/categorical) re-emit source values by
    design; set-membership must NOT hard-fail them. A positional fixed-point is a
    warning, never a hard fail."""

    def test_shuffle_permutation_does_not_hard_fail(self) -> None:
        # Full derangement: every output value is a source value, but no fixed point.
        ctx = _ctx(
            (("a", _seed("shuffle")),),
            output=pa.table({"a": ["b", "c", "a"]}),
            source=pa.table({"a": ["a", "b", "c"]}),
        )
        outcome = run_leakage(ctx)
        assert outcome.failed is False  # set-membership would have flagged all 3
        assert outcome.warnings == ()  # no fixed points

    def test_shuffle_fixed_point_warns_not_fails(self) -> None:
        ctx = _ctx(
            (("a", _seed("shuffle")),),
            output=pa.table({"a": ["a", "c", "b"]}),  # index 0 stayed in place
            source=pa.table({"a": ["a", "b", "c"]}),
        )
        outcome = run_leakage(ctx)
        assert outcome.failed is False
        assert outcome.warnings[0].code == "value_reuse_fixed_point"
        assert outcome.warnings[0].detail["fixed_point_count"] == 1

    def test_categorical_reuse_does_not_hard_fail(self) -> None:
        ctx = _ctx(
            (("g", _seed("categorical")),),
            output=pa.table({"g": ["F", "M", "F"]}),  # categories overlap the source
            source=pa.table({"g": ["M", "F", "M"]}),
        )
        assert run_leakage(ctx).failed is False


class TestSampledValues:
    def test_samples_synthetic_output_excludes_passthrough(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")), ("p", _seed("passthrough"))),
            output=pa.table({"a": ["MX", "MY"], "p": ["x", "y"]}),
            source=pa.table({"a": ["x", "y"], "p": ["x", "y"]}),
        )
        outcome = run_sampled_values(ctx)
        assert outcome.failed is False
        assert outcome.sampled_values["t.a"] == ["MX", "MY"]
        assert "t.p" not in outcome.sampled_values  # passthrough excluded

    def test_sample_size_caps_rows(self) -> None:
        ctx = _ctx(
            (("a", _seed("hash")),),
            output=pa.table({"a": [f"m{i}" for i in range(10)]}),
            source=pa.table({"a": [f"s{i}" for i in range(10)]}),
            sample_size=3,
        )
        assert len(run_sampled_values(ctx).sampled_values["t.a"]) == 3


class TestCardinalityTypedSources:
    """The keyed pick hashes `faker_key_bytes`, so float and timestamp sources are counted by it."""

    @staticmethod
    def _run(mode: str, source: pa.Array, output: list[str]) -> object:
        from decoy_engine.validation.post._checks._cardinality import run_cardinality

        seed = dataclasses.replace(_seed("faker"), cardinality_mode=mode)
        ctx = _ctx(
            (("a", seed),),
            output=pa.table({"a": pa.array(output, pa.string())}),
            source=pa.table({"a": source}),
        )
        return run_cardinality(ctx)

    def test_match_on_repeated_fractional_floats_passes_with_the_expected_counts(self) -> None:
        outcome = self._run("match_source_cardinality", pa.array([1.5, 1.5, 2.25]), ["X", "X", "Y"])
        assert outcome.failed is False  # type: ignore[attr-defined]
        assert outcome.warnings == ()  # type: ignore[attr-defined]
        counts = outcome.distinct_counts["t.a"]  # type: ignore[attr-defined]
        assert (counts.source_distinct, counts.output_distinct) == (2, 2)

    def test_reuse_on_repeated_naive_timestamps_passes_with_the_expected_counts(self) -> None:
        import datetime as dt

        day = dt.datetime(2020, 1, 1, 3, 4, 5)
        other = dt.datetime(2021, 6, 7, 8, 9, 10)
        outcome = self._run(
            "reuse", pa.array([day, day, other], pa.timestamp("us")), ["X", "X", "Y"]
        )
        assert outcome.failed is False  # type: ignore[attr-defined]
        assert outcome.warnings == ()  # type: ignore[attr-defined]
        counts = outcome.distinct_counts["t.a"]  # type: ignore[attr-defined]
        assert (counts.source_distinct, counts.output_distinct) == (2, 2)
