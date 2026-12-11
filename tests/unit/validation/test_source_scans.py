"""engine-v2 S10 slice 4a: source-comparison scans (null_audit, leakage, sampled_values)."""

from __future__ import annotations

import dataclasses
import datetime
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest

from decoy_engine.errors import ValidatorStateError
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


class TestLeakageRowLevel:
    """faker and date_shift compare row by row; a value shared with another row is no leak."""

    def test_faker_reusing_another_rows_source_value_passes(self) -> None:
        ctx = _ctx(
            (("a", _seed("faker")),),
            output=pa.table({"a": ["Bo", "Cy", "Al"]}),  # every value is in the source column
            source=pa.table({"a": ["Al", "Bo", "Cy"]}),
        )
        outcome = run_leakage(ctx)
        assert outcome.failed is False
        assert outcome.warnings == ()

    @staticmethod
    def _faker_ctx(matches: int) -> ScanContext:
        src = [f"s{i}" for i in range(100)]
        out = [src[i] if i < matches else f"o{i}" for i in range(100)]
        return _ctx(
            (("a", _seed("faker")),), output=pa.table({"a": out}), source=pa.table({"a": src})
        )

    def test_faker_one_percent_own_row_matches_passes(self) -> None:
        assert run_leakage(self._faker_ctx(1)).failed is False

    def test_faker_five_percent_own_row_matches_fails_count_only(self) -> None:
        outcome = run_leakage(self._faker_ctx(5))
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 5
        assert "s0" not in str(outcome.warnings[0])

    def test_date_shift_with_some_zero_shifts_passes(self) -> None:
        ctx = _ctx(
            (("d", _seed("date_shift")),),
            output=pa.table({"d": ["2020-01-01", "2020-02-05", "2020-03-01", "2020-04-09"]}),
            source=pa.table({"d": ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"]}),
        )
        assert run_leakage(ctx).failed is False

    def test_date_shift_that_moved_nothing_fails(self) -> None:
        dates = ["2020-01-01", "2020-02-01", "2020-03-01"]
        ctx = _ctx(
            (("d", _seed("date_shift")),),
            output=pa.table({"d": dates}),
            source=pa.table({"d": dates}),
        )
        outcome = run_leakage(ctx)
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 3

    def test_value_set_strategy_still_fails_on_shared_value(self) -> None:
        ctx = _ctx(
            (("a", _seed("fpe")),),
            output=pa.table({"a": ["y", "MZ"]}),  # "y" is row 1's source value, now on row 0
            source=pa.table({"a": ["x", "y"]}),
        )
        assert run_leakage(ctx).failed is True


def _seed_cfg(strategy: str, **extra: object) -> ColumnSeed:
    return dataclasses.replace(_seed(strategy), **extra)  # type: ignore[type-var]


class TestLeakageEligibleAndAligned:
    def test_retained_copies_after_middle_row_quarantine_give_a_finding(self) -> None:
        full = pa.table({"a": ["n0", "n1", "n2", "n3"]})
        aligned = full.take([0, 2, 3])  # row 1 quarantined
        ctx = dataclasses.replace(
            _ctx((("a", _seed("faker")),), output=aligned, source=full),
            aligned_sources={"t": aligned},
        )
        outcome = run_leakage(ctx)  # output equals its aligned source on every kept row
        assert outcome.failed is True
        assert outcome.warnings[0].detail["leaked_count"] == 3

    def test_unexplained_length_mismatch_fails_the_scan(self) -> None:
        ctx = _ctx(
            (("a", _seed("faker")),),
            output=pa.table({"a": ["x", "y"]}),
            source=pa.table({"a": ["p", "q", "r"]}),
        )
        with pytest.raises(ValidatorStateError):
            run_leakage(ctx)

    @staticmethod
    def _f06_ctx(tmp_path: Path, src_dates: list[datetime.date], out: list[str]) -> ScanContext:
        """A date column the engine really renders: typed source, F06 output_format %m/%d/%Y."""
        from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
        from tests.acceptance._f06_support import column, config, validate, write_csv

        fmt = {"id": "date/strftime/v1", "format": "%m/%d/%Y"}
        cols = [
            column(
                "d",
                logical_type="date",
                parse_format={"id": "date/strptime/v1", "format": "%m/%d/%Y"},
                output_format=fmt,
            )
        ]
        path = write_csv(tmp_path / "t.csv", ["d"], [["01/02/2020"]])
        plan = compile_declared_casting_contract(
            validate(config(cols, source_path=path, table="t"))
        )
        seed = _seed("date_shift")
        ctx = _ctx(
            (("d", seed),),
            output=pa.table({"d": out}),
            source=pa.table({"d": pa.array(src_dates, pa.date32())}),
        )
        return dataclasses.replace(
            ctx, plan=SimpleNamespace(seed_envelope=ctx.plan.seed_envelope, declared_casting=plan)
        )  # type: ignore[arg-type]

    def test_f06_date_that_moved_nothing_fails(self, tmp_path: Path) -> None:
        days = [datetime.date(2020, 1, 2 + i) for i in range(3)]
        ctx = self._f06_ctx(tmp_path, days, [d.strftime("%m/%d/%Y") for d in days])
        outcome = run_leakage(ctx)
        assert outcome.failed is True
        assert "2020" not in str(outcome.warnings)

    def test_f06_zero_shift_row_is_stripped_from_sampled_values(self, tmp_path: Path) -> None:
        from decoy_engine.execution._pipeline_finalize import (
            _filter_sampled_values_source_equality,
        )

        days = [datetime.date(2020, 1, 2), datetime.date(2020, 1, 3)]
        ctx = self._f06_ctx(tmp_path, days, ["01/02/2020", "02/09/2020"])  # row 0 shifted by 0
        summary: dict[str, object] = {"sampled_values": {"t.d": ["01/02/2020", "02/09/2020"]}}
        _filter_sampled_values_source_equality(
            summary, ctx.sources, outputs=ctx.outputs, plan=ctx.plan
        )
        assert summary["sampled_values"] == {"t.d": ["02/09/2020"]}

    def test_typed_date_with_ignored_date_format_that_moved_nothing_fails(self) -> None:
        # plain date_shift writes a typed date back and ignores date_format
        seed = _seed_cfg("date_shift", provider_config=(("date_format", "%d/%m/%Y"),))
        days = pa.array([datetime.date(2020, 1, 2 + i) for i in range(3)], pa.date32())
        ctx = _ctx((("d", seed),), output=pa.table({"d": days}), source=pa.table({"d": days}))
        assert run_leakage(ctx).failed is True

    def test_masked_column_absent_from_source_is_skipped(self) -> None:
        ctx = _ctx(
            (("a", _seed("faker")),),
            output=pa.table({"a": ["x", "y"]}),
            source=pa.table({"z": ["p", "q"]}),
        )
        assert run_leakage(ctx).failed is False

    def test_only_predicate_false_rows_unchanged_is_clean(self) -> None:
        seed = _seed_cfg("faker", when="g == 'go'")
        src = pa.table({"a": [f"s{i}" for i in range(10)], "g": ["skip"] * 3 + ["go"] * 7})
        out = pa.table({"a": ["s0", "s1", "s2"] + [f"o{i}" for i in range(3, 10)]})
        assert run_leakage(_ctx((("a", seed),), output=out, source=src)).failed is False
        # control: the same unchanged rows fail without the gate
        again = pa.table({"a": ["s0", "s1", "s2"] + [f"o{i}" for i in range(3, 10)]})
        assert run_leakage(_ctx((("a", _seed("faker")),), output=again, source=src)).failed is True

    def test_only_sentinels_unchanged_is_clean(self) -> None:
        seed = _seed_cfg(
            "date_shift",
            provider_config=(("date_format", "%Y-%m-%d"), ("preserve_values", ["9999-12-31"])),
        )
        src = pa.table({"d": ["9999-12-31"] * 3 + ["2020-01-01"]})
        out = pa.table({"d": ["9999-12-31"] * 3 + ["2020-01-09"]})
        assert run_leakage(_ctx((("d", seed),), output=out, source=src)).failed is False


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
