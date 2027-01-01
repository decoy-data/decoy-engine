"""MEMLIMIT-REFUSE M2: the byte-estimate refusal is decided from one calculation.

A linked job that no bounded route can take and whose byte estimate does not fit is refused with
`fk_full_frame_oom_risk_rejected`. The refusal text is the catalog summary of that code: the
estimate, the banded figure, the allowance and the host limit are not public text, so the tests
pin the decision (which jobs are refused, with which code) and the one text. `run_pipeline` and
the physical-plan compiler raise the same refusal for the same job. An unpriceable estimate, or a
host limit that cannot be detected, is refused with the same code and text.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning, reasons, run_pipeline
from decoy_engine.execution import _mem_estimate, _pipeline_routing
from decoy_engine.execution._errors import ExecutionError, PricedCapacity, UnpricedCapacity
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.execution.pipeline import _resident_fit
from decoy_engine.profile._readers import LazySource
from decoy_engine.vault import vault_writer_for_config
from tests._routing_overrides import override_routing
from tests.unit.execution._transform_testkit import cleared, fk_config

_REJECT = "fk_full_frame_oom_risk_rejected"
_VERSION = "0.1.0"
_BAND = 0.30
_HOST_LIMIT = 7_777_777_777
_SUMMARY = reasons.get("runtime", _REJECT).summary
_ROWS = 400


def _job(tmp_path: Path, rows: int = _ROWS) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A resident linked mask job (hash keys, one string payload)."""
    parent = pa.table(
        {
            "id": pa.array([f"p{i}" for i in range(rows)]),
            "note": pa.array([f"secret-{i}" for i in range(rows)]),
            "n": pa.array(list(range(rows)), pa.int64()),
        }
    )
    child = pa.table(
        {
            "cid": pa.array([f"c{i}" for i in range(rows * 2)]),
            "parent_id": pa.array([f"p{i % rows}" for i in range(rows * 2)]),
        }
    )
    return fk_config(tmp_path, parent, child), {"parent": parent, "child": child}


def _wide_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """Its source columns are small; twenty derived float columns widen the prepared table."""
    rows = 100_000
    parent = pa.table(
        {
            "id": pa.array([f"p{i}" for i in range(rows)]),
            "note": pa.array([f"s{i % 97}" for i in range(rows)]),
            "n": pa.array(list(range(rows)), pa.int64()),
        }
    )
    child = pa.table(
        {
            "cid": pa.array([f"c{i}" for i in range(1000)]),
            "parent_id": pa.array([f"p{i}" for i in range(1000)]),
        }
    )
    ops = [{"op": "derive", "column": f"d{k}", "expression": f"n * 1.5 + {k}"} for k in range(20)]
    cfg = fk_config(tmp_path, parent, child, parent_transforms=ops)
    return cfg, {"parent": parent, "child": child}


@pytest.fixture
def estimates(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Every priced full-frame estimate the router computes, in call order."""
    seen: list[int] = []
    real = _mem_estimate.estimate_peak_bytes

    def spy(tables: Any, path: Any, **kw: Any) -> Any:
        result = real(tables, path, **kw)
        if path == "full_frame" and result.estimated_bytes is not None:
            seen.append(result.estimated_bytes)
        return result

    monkeypatch.setattr(_mem_estimate, "estimate_peak_bytes", spy)
    return seen


@pytest.fixture
def capacity_cases(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The case handed to the real refusal factory on every refusal, in call order."""
    seen: list[Any] = []
    real = _pipeline_routing.fk_capacity_refusal

    def spy(case: Any, **kw: Any) -> Any:
        seen.append(case)
        return real(case, **kw)

    monkeypatch.setattr(_pipeline_routing, "fk_capacity_refusal", spy)
    return seen


def _assert_priced(case: Any, estimate: int, allowance: int) -> None:
    """The figures behind the one public text: estimate, banded estimate, allowance, host limit."""
    assert case == PricedCapacity(estimate, _banded(estimate), allowance, _HOST_LIMIT, "full_frame")


@pytest.fixture
def host_limit(monkeypatch: pytest.MonkeyPatch) -> Callable[[int | None], None]:
    def set_limit(value: int | None) -> None:
        monkeypatch.setattr(_resident_fit, "kill_ceiling", lambda: value)

    set_limit(_HOST_LIMIT)
    return set_limit


def _run_kwargs(allowance: int, cfg: dict[str, Any]) -> dict[str, Any]:
    # A fidelity report keeps every output resident, so no bounded route applies and the byte
    # estimate decides between full-frame and the refusal. The token vault keeps the refusal:
    # without it a priced job runs with the memory notice. The probe stays off so it cannot
    # recover the job before the refusal.
    return {
        "vault_writer": vault_writer_for_config(cfg),
        "out_of_core_budget_bytes": allowance,
        "fidelity_report": True,
        "tuning": RunTuning(probe_routing=False),
    }


def _loaded(sources: dict[str, Any]) -> dict[str, Any]:
    """A `source_loader` beside the same tables: a job the memory rule leaves to its refusal."""
    return {
        "source_loader": sources.__getitem__,
        "source_loader_schemas": {name: table.schema for name, table in sources.items()},
    }


def _measure(cfg: dict[str, Any], sources: dict[str, Any], estimates: list[int]) -> int:
    """The estimate `fits` compares for this job, read from a run that fits."""
    estimates.clear()
    kwargs = _run_kwargs(1 << 33, cfg) | _loaded(sources)
    run_pipeline(cfg, sources, engine_version=_VERSION, **kwargs)
    return estimates[0]  # routing prices first; the memory notice may price again


def _refused(cfg: dict[str, Any], sources: dict[str, Any], allowance: int) -> ExecutionError:
    kwargs = _run_kwargs(allowance, cfg) | _loaded(sources)
    with pytest.raises(ExecutionError) as exc:
        run_pipeline(cfg, sources, engine_version=_VERSION, **kwargs)
    assert exc.value.code == _REJECT
    assert str(exc.value) == exc.value.message == _SUMMARY
    return exc.value


def _banded(estimate: int) -> int:
    return math.floor(estimate * (1 + _BAND))


def _between(estimate: int) -> int:
    """An allowance with `estimate < allowance < banded`, so only the error band refuses the job."""
    allowance = estimate + (_banded(estimate) - estimate) // 2
    assert estimate < allowance < _banded(estimate)
    assert _HOST_LIMIT not in (estimate, allowance)
    return allowance


def test_the_band_in_the_message_is_the_band_in_use() -> None:
    # The refusal text says "30%" as a literal; a band change must turn a test red.
    assert _mem_estimate.K_CALIBRATION_ERROR_BAND == _BAND


class TestPricedRefusal:
    def test_run_pipeline_names_the_four_figures(
        self,
        tmp_path: Path,
        estimates: list[int],
        capacity_cases: list[Any],
        host_limit: Callable[[int | None], None],
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        allowance = _between(estimate)
        _refused(cfg, sources, allowance)
        assert len(capacity_cases) == 1
        _assert_priced(capacity_cases[0], estimate, allowance)

    def test_a_fractional_band_floors_and_a_banded_figure_equal_to_the_budget_is_refused(
        self,
        tmp_path: Path,
        estimates: list[int],
        capacity_cases: list[Any],
        host_limit: Callable[[int | None], None],
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        assert estimate * 13 % 10 != 0, "pick a row count whose band is fractional"
        allowance = _banded(estimate)
        _refused(cfg, sources, allowance)
        assert len(capacity_cases) == 1
        _assert_priced(capacity_cases[0], estimate, allowance)

    def test_a_job_whose_band_fits_is_not_refused(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        kwargs = _run_kwargs(_banded(estimate) + 1, cfg) | _loaded(sources)
        result = run_pipeline(cfg, sources, engine_version=_VERSION, **kwargs)
        assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"

    def test_a_prepared_table_names_the_prepared_estimate(
        self,
        tmp_path: Path,
        estimates: list[int],
        capacity_cases: list[Any],
        host_limit: Callable[[int | None], None],
    ) -> None:
        cfg, sources = _wide_job(tmp_path)
        prepared = _measure(cfg, sources, estimates)
        source_only = _measure(cleared(cfg), sources, estimates)
        allowance = _between(prepared)
        assert _banded(source_only) < allowance, "the source columns alone must fit"
        _refused(cfg, sources, allowance)
        assert len(capacity_cases) == 1
        _assert_priced(capacity_cases[0], prepared, allowance)


class TestUnpricedRefusal:
    def test_an_undetected_host_limit_keeps_the_unpriced_text(
        self,
        tmp_path: Path,
        estimates: list[int],
        capacity_cases: list[Any],
        host_limit: Callable[[int | None], None],
    ) -> None:
        cfg, sources = _job(tmp_path)
        allowance = _between(_measure(cfg, sources, estimates))
        host_limit(None)
        with pytest.raises(ExecutionError) as exc:
            run_pipeline(cfg, sources, engine_version=_VERSION, **_run_kwargs(allowance, cfg))
        assert exc.value.code == _REJECT and str(exc.value) == _SUMMARY
        assert capacity_cases == [
            UnpricedCapacity(reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED, "byte_estimate")
        ]

    @pytest.mark.parametrize("missing", ["priced", "unpriced"])
    def test_no_known_limit_refuses_without_a_vault(
        self,
        tmp_path: Path,
        estimates: list[int],
        host_limit: Callable[[int | None], None],
        missing: str,
    ) -> None:
        cfg, sources = _job(tmp_path)
        allowance = _between(_measure(cfg, sources, estimates))
        host_limit(None)
        if missing == "unpriced":
            sources = {n: LazySource(path=Path(cfg["sources"][n]["path"])) for n in sources}
        kwargs = _run_kwargs(allowance, cfg)
        del kwargs["vault_writer"]
        with pytest.raises(ExecutionError) as exc:
            run_pipeline(cfg, sources, engine_version=_VERSION, **kwargs)
        assert exc.value.code == _REJECT


class TestOneRefusalOnBothPaths:
    @staticmethod
    def _capture(cfg: dict[str, Any], sources: dict[str, Any], allowance: int) -> Any:
        kwargs = _run_kwargs(allowance, cfg) | _loaded(sources)
        # The captured plan inputs still take the probe switch under its own route-input name.
        probe_routing = kwargs.pop("tuning").probe_routing
        return capture_physical_plan_inputs(
            cfg, sources, engine_version=_VERSION, use_probe_routing=probe_routing, **kwargs
        )

    def test_the_physical_plan_and_run_pipeline_raise_the_same_figures(
        self,
        tmp_path: Path,
        estimates: list[int],
        capacity_cases: list[Any],
        host_limit: Callable[[int | None], None],
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        allowance = _between(estimate)
        run_message = _refused(cfg, sources, allowance).message
        inputs = self._capture(cfg, sources, allowance)
        capacity_cases.clear()
        with pytest.raises(ExecutionError) as exc:
            compile_physical_plan(inputs)
        assert exc.value.code == _REJECT
        assert exc.value.message == run_message
        # The compiler priced the refusal from the captured fit, not as an unpriced one.
        assert len(capacity_cases) == 1
        _assert_priced(capacity_cases[0], estimate, allowance)

    def test_a_captured_snapshot_keeps_its_host_limit(
        self,
        tmp_path: Path,
        estimates: list[int],
        host_limit: Callable[[int | None], None],
        capacity_cases: list[Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        allowance = _between(estimate)
        inputs = self._capture(cfg, sources, allowance)
        capacity_cases.clear()

        def forbidden() -> int:
            raise AssertionError("the compiler must not read host state")

        monkeypatch.setattr(_resident_fit, "kill_ceiling", forbidden)
        with pytest.raises(ExecutionError) as exc:
            compile_physical_plan(inputs)
        assert exc.value.code == _REJECT
        assert str(exc.value) == _SUMMARY
        # The host limit is not public text: it shows in the priced case, and it is the limit
        # captured with the snapshot, not one read from the host at compile time.
        assert len(capacity_cases) == 1
        _assert_priced(capacity_cases[0], estimate, allowance)


class TestNoProbeForAFit:
    """A job whose estimate fits never starts a probe: the probe decision reads the boolean."""

    @pytest.fixture
    def probes(self, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
        from decoy_engine.execution import _probe

        seen: list[Any] = []

        def spy(*a: Any, **kw: Any) -> Any:
            seen.append((a, kw))
            return _probe.ProbeResult(conclusive=False, reason="inconclusive")

        monkeypatch.setattr(_probe, "probe_peak_bytes", spy)
        return seen

    def test_an_ordinary_fitting_job_starts_no_probe(
        self, tmp_path: Path, probes: list[Any]
    ) -> None:
        cfg, sources = _job(tmp_path)
        with override_routing(probe=True):
            run_pipeline(
                cfg,
                sources,
                engine_version=_VERSION,
                out_of_core_budget_bytes=1 << 30,
                fidelity_report=True,
            )
        assert probes == []

    def test_a_prepared_fitting_job_starts_no_probe(
        self, tmp_path: Path, probes: list[Any]
    ) -> None:
        cfg, sources = _wide_job(tmp_path)
        with override_routing(probe=True):
            run_pipeline(
                cfg,
                sources,
                engine_version=_VERSION,
                out_of_core_budget_bytes=1 << 33,
                fidelity_report=True,
            )
        assert probes == []
