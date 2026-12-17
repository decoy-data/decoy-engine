"""MEMLIMIT-REFUSE M2: the byte-estimate refusal names the figures that made the decision.

A linked job that no bounded route can take and whose byte estimate does not fit is refused with
`fk_full_frame_oom_risk_rejected`. The text now carries the estimate, the banded figure, the
allowance and the host limit, from the one calculation that decided. `run_pipeline` and the
physical-plan compiler raise the same text for the same job. An unpriceable estimate, or a host
limit that cannot be detected, keeps the unpriced text.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution import _mem_estimate
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.execution.pipeline import _resident_fit
from decoy_engine.profile._readers import LazySource
from tests._routing_overrides import override_routing
from tests.unit.execution._transform_testkit import cleared, fk_config

_REJECT = "fk_full_frame_oom_risk_rejected"
_VERSION = "0.1.0"
_BAND = 0.30
_HOST_LIMIT = 7_777_777_777
_UNPRICED_TEXT = "does not confirm a full-frame fit"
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
def host_limit(monkeypatch: pytest.MonkeyPatch) -> Callable[[int | None], None]:
    def set_limit(value: int | None) -> None:
        monkeypatch.setattr(_resident_fit, "kill_ceiling", lambda: value)

    set_limit(_HOST_LIMIT)
    return set_limit


def _run_kwargs(allowance: int) -> dict[str, Any]:
    # A fidelity report keeps every output resident, so no bounded route applies and the byte
    # estimate alone decides between full-frame and the refusal. The probe stays off so it
    # cannot recover the job before the refusal.
    return {
        "out_of_core_budget_bytes": allowance,
        "fidelity_report": True,
        "use_probe_routing": False,
    }


def _measure(cfg: dict[str, Any], sources: dict[str, Any], estimates: list[int]) -> int:
    """The estimate `fits` compares for this job, read from a run that fits."""
    estimates.clear()
    run_pipeline(cfg, sources, engine_version=_VERSION, **_run_kwargs(1 << 33))
    return estimates[-1]


def _refused(cfg: dict[str, Any], sources: dict[str, Any], allowance: int) -> ExecutionError:
    with pytest.raises(ExecutionError) as exc:
        run_pipeline(cfg, sources, engine_version=_VERSION, **_run_kwargs(allowance))
    assert exc.value.code == _REJECT
    return exc.value


def _banded(estimate: int) -> int:
    return math.floor(estimate * (1 + _BAND))


def _figures(estimate: int, banded: int, allowance: int) -> list[str]:
    return [
        f"estimate is {estimate} bytes",
        f"that is {banded} bytes",
        f"budget of {allowance} bytes",
        f"host limit is {_HOST_LIMIT} bytes",
    ]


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
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        allowance = _between(estimate)
        message = _refused(cfg, sources, allowance).message
        for figure in _figures(estimate, _banded(estimate), allowance):
            assert figure in message
        assert _UNPRICED_TEXT not in message

    def test_a_fractional_band_floors_and_a_banded_figure_equal_to_the_budget_is_refused(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        assert estimate * 13 % 10 != 0, "pick a row count whose band is fractional"
        allowance = _banded(estimate)
        message = _refused(cfg, sources, allowance).message
        for figure in _figures(estimate, allowance, allowance):
            assert figure in message

    def test_a_job_whose_band_fits_is_not_refused(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        result = run_pipeline(
            cfg, sources, engine_version=_VERSION, **_run_kwargs(_banded(estimate) + 1)
        )
        assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"

    def test_a_prepared_table_names_the_prepared_estimate(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _wide_job(tmp_path)
        prepared = _measure(cfg, sources, estimates)
        source_only = _measure(cleared(cfg), sources, estimates)
        allowance = _between(prepared)
        assert _banded(source_only) < allowance, "the source columns alone must fit"
        message = _refused(cfg, sources, allowance).message
        for figure in _figures(prepared, _banded(prepared), allowance):
            assert figure in message


class TestUnpricedRefusal:
    def test_an_undetected_host_limit_keeps_the_unpriced_text(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        allowance = _between(_measure(cfg, sources, estimates))
        host_limit(None)
        message = _refused(cfg, sources, allowance).message
        assert _UNPRICED_TEXT in message
        assert "host limit is" not in message

    def test_an_unpriceable_lazy_table_keeps_the_unpriced_text(
        self, tmp_path: Path, host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        lazy = {n: LazySource(path=Path(cfg["sources"][n]["path"])) for n in sources}
        message = _refused(cfg, lazy, 1 << 30).message
        assert _UNPRICED_TEXT in message
        assert "host limit is" not in message


class TestOneRefusalOnBothPaths:
    @staticmethod
    def _capture(cfg: dict[str, Any], sources: dict[str, Any], allowance: int) -> Any:
        return capture_physical_plan_inputs(
            cfg, sources, engine_version=_VERSION, **_run_kwargs(allowance)
        )

    def test_the_physical_plan_and_run_pipeline_raise_the_same_figures(
        self, tmp_path: Path, estimates: list[int], host_limit: Callable[[int | None], None]
    ) -> None:
        cfg, sources = _job(tmp_path)
        estimate = _measure(cfg, sources, estimates)
        allowance = _between(estimate)
        run_message = _refused(cfg, sources, allowance).message
        with pytest.raises(ExecutionError) as exc:
            compile_physical_plan(self._capture(cfg, sources, allowance))
        assert exc.value.code == _REJECT
        assert exc.value.message == run_message
        for figure in _figures(estimate, _banded(estimate), allowance):
            assert figure in exc.value.message

    def test_a_captured_snapshot_keeps_its_host_limit(
        self,
        tmp_path: Path,
        estimates: list[int],
        host_limit: Callable[[int | None], None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg, sources = _job(tmp_path)
        allowance = _between(_measure(cfg, sources, estimates))
        inputs = self._capture(cfg, sources, allowance)

        def forbidden() -> int:
            raise AssertionError("the compiler must not read host state")

        monkeypatch.setattr(_resident_fit, "kill_ceiling", forbidden)
        with pytest.raises(ExecutionError) as exc:
            compile_physical_plan(inputs)
        assert f"host limit is {_HOST_LIMIT} bytes" in exc.value.message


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
