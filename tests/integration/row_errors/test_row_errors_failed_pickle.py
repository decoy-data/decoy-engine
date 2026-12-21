"""E6b: the uncovered failure survives pickle with metadata only."""

from __future__ import annotations

import pickle
from pathlib import Path

import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from tests._routing_overrides import override_routing
from tests.integration.row_errors._jobs import BIG_DIGITS, int_fk_config, int_job
from tests.integration.test_fk_sequential_row_error_leak import _sources


def _round_trip(exc: RowErrorsFailedError) -> BaseException:
    return pickle.loads(pickle.dumps(exc))  # noqa: S301 - the test builds the exception


def _same_failure(exc: RowErrorsFailedError) -> None:
    back = _round_trip(exc)
    assert type(back) is RowErrorsFailedError
    assert back.records == exc.records and back.records
    assert back.summary == exc.summary
    assert back.summaries_by_table == exc.summaries_by_table
    assert str(back) == str(exc)
    assert BIG_DIGITS not in pickle.dumps(exc).decode("latin-1")


class TestRowErrorsFailedErrorPickles:
    def test_a_full_frame_failure_round_trips(self, tmp_path: Path) -> None:
        cfg, sources, _q = int_job(tmp_path, quarantine=False)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert exc.value.summaries_by_table is not None
        _same_failure(exc.value)

    @override_routing(byte_estimate=False)
    def test_a_sequential_failure_round_trips(self, tmp_path: Path) -> None:
        config = int_fk_config(tmp_path, quarantine=None)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(
                config,
                _sources(config),
                engine_version="0.1.0",
                sink=ParquetTransactionalSink(tmp_path / "out3"),
            )
        _same_failure(exc.value)
