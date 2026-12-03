"""Data-only digest beside the combined fingerprint (ORACLE-SPEC FP-DATA-DIGEST, AT-8).

The combined digest hashes schema and data together, so a type-only change moves
it and hides behind a re-record. The data-only digest hashes `to_pydict()` alone:
a type-only change leaves it fixed, a value change moves both.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from testflight._fingerprint import (
    data_only_digest,
    fingerprint_outputs,
    load_golden,
    load_golden_data,
)
from testflight._runner import discover_jobs, run_job

pytestmark = pytest.mark.testflight


def _outputs(col: pa.Array) -> dict[str, pa.Table]:
    return {"t": pa.table({"id": pa.array([1, 2, 3]), "c": col})}


def test_type_only_change_moves_combined_not_data() -> None:
    """Cast an all-null column from null to string: combined moves, data does not."""
    before = _outputs(pa.array([None, None, None], type=pa.null()))
    after = _outputs(pa.array([None, None, None], type=pa.string()))
    assert fingerprint_outputs(before) != fingerprint_outputs(after)
    assert data_only_digest(before) == data_only_digest(after)


def test_one_cell_change_moves_both() -> None:
    before = _outputs(pa.array(["a", "b", "c"]))
    after = _outputs(pa.array(["a", "b", "x"]))
    assert fingerprint_outputs(before) != fingerprint_outputs(after)
    assert data_only_digest(before) != data_only_digest(after)


def test_all_six_jobs_match_stored_combined_and_data_goldens() -> None:
    """On the unchanged product the combined digest still equals the golden and the
    recorded data-only digest matches, for every job."""
    golden = load_golden()
    golden_data = load_golden_data()
    manifests = discover_jobs()
    assert len(manifests) == 6
    for m in manifests:
        r = run_job(m)
        assert r.passed, f"{r.job_name} did not pass"
        assert r.fingerprint == golden[r.job_name], f"{r.job_name}: combined digest drift"
        assert r.data_digest == golden_data[r.job_name], f"{r.job_name}: data digest drift"
