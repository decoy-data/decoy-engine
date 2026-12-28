"""The post-scan names a kept identifier that is stored as decimal numbers. Values are made up."""

from __future__ import annotations

import pandas as pd
import pytest

from decoy_engine.verification.postmask.runner import run_post_mask

SSNS = [123450000 + 1111 * i for i in range(1, 9)] * 25


@pytest.mark.parametrize("empty", [False, True])
def test_a_kept_ssn_column_is_one_warning_with_or_without_an_empty_cell(empty: bool) -> None:
    cells: list[int | None] = list(SSNS)
    if empty:
        cells[7] = None
    frame = pd.DataFrame({"ssn": cells})
    config = {
        "version": 2,
        "tables": [{"name": "t", "columns": [{"name": "ssn", "strategy": "passthrough"}]}],
    }
    report = run_post_mask({"t": frame}, {"t": frame.copy()}, config=config)
    found = [(f["column"], f["detector_id"], f["severity"]) for f in report["residual_pii"]]
    assert found == [("ssn", "ssn", "warning")]
    assert not [v for v in set(SSNS) if str(v) in str(report["residual_pii"])]
