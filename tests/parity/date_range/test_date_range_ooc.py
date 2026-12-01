"""AT-R3 and AT-R12 on the out-of-core route, Python path and native path.

The native path runs on a reference index kernel, so no companion is needed.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.transforms.date_preserve import DateRangeError
from tests.parity._d1a_hash_data import run_chain
from tests.parity._d1b1_bucket_data import bucket_seed, install_index_companion
from tests.parity._kernel_witness import force_companion_unavailable
from tests.parity.test_phase_d_d1a_hash_baseline import mode_kwargs
from tests.parity.test_phase_d_d1b1_bucket_witness import hide_hash_companion

PATHS = ["python", "native"]


def _prepare(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if path == "python":
        force_companion_unavailable(monkeypatch)
    else:
        install_index_companion(monkeypatch)
        hide_hash_companion(monkeypatch)


def _payload(*cells: str | None) -> pa.Table:
    return pa.table({"a": pa.array(list(cells), pa.string())})


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("far", ["9999-12-31", "0001-01-01", "1677-10-23", "2262-03-10"])
def test_an_undeclared_far_or_edge_date_is_refused(
    path: str, far: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(path, monkeypatch)
    payload = _payload("2024-03-05", "2023-07-19", far, "2022-11-30")
    with pytest.raises(DateRangeError) as caught:
        run_chain(
            payload,
            (("a", bucket_seed("month")),),
            batch_rows=2,
            **mode_kwargs("resident", tmp_path),
        )
    assert far not in str(caught.value)


@pytest.mark.parametrize("path", PATHS)
def test_a_declared_far_sentinel_passes_unchanged(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(path, monkeypatch)
    payload = _payload("2024-03-05", "9999-12-31", None, "2022-11-30")
    seed = bucket_seed("month", extra=(("preserve_values", ["9999-12-31"]),))
    run = run_chain(payload, (("a", seed),), batch_rows=2, **mode_kwargs("resident", tmp_path))
    out = run.tables["t"].column("a").to_pylist()
    assert out[1] == "9999-12-31" and out[2] is None
    assert out[0] != "2024-03-05" or out[3] != "2022-11-30"


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("edge", ["1677-10-24", "2262-03-09"])
def test_the_first_accepted_day_at_each_edge_masks(
    path: str, edge: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare(path, monkeypatch)
    payload = _payload("2024-03-05", edge)
    run = run_chain(
        payload, (("a", bucket_seed("month")),), batch_rows=2, **mode_kwargs("resident", tmp_path)
    )
    assert len(run.tables["t"].column("a").to_pylist()) == 2
