"""Expected failures of the base branch, one row per (test, case), each naming the slice that removes it.

Plan section 7.2: an F cell fails on the base, so S1 records a strict `xfail` for it and the named
slice deletes the row. A G cell passes on the base and has no row here. `expect` applies the mark
after `run_case` has delivered, so an expected failure never hides a delivery defect.
"""

from __future__ import annotations

import os

import pytest

# (test name, case id) -> the slice that removes the mark
XFAIL: dict[tuple[str, str], str] = {
    ("AT-1", "CP"): "S3",
    ("AT-1", "CG"): "S4",
    ("AT-1", "CG-preserve"): "S4",
    ("AT-1", "FD"): "S5",
    ("AT-1", "NC-code_set"): "S6",
    ("AT-1", "NC-formula"): "S6",
    ("AT-13", "CP"): "S3",
    ("AT-14", "CP"): "S3",
    ("AT-2", "CP"): "S3",
    ("AT-2", "CG"): "S4",
    ("AT-2", "CG-preserve"): "S4",
    ("AT-2", "FD"): "S5",
    ("AT-2", "NC-code_set"): "S6",
    ("AT-2", "NC-formula"): "S6",
    ("AT-3", "CP"): "S3",
    ("AT-3", "CG"): "S4",
    ("AT-3", "CG-preserve"): "S4",
    ("AT-3", "FD"): "S5",
    ("AT-3", "NC-code_set"): "S6",
    ("AT-3", "NC-formula"): "S6",
    ("AT-3-neighbor", "FD-len"): "S5",
    ("AT-3-neighbor", "CG-int"): "S4",
    ("AT-3-typed", "FD-integer"): "S5",
    ("AT-6", "CP"): "S3",
    ("AT-6", "CG"): "S4",
    ("AT-6", "CG-preserve"): "S4",
    ("AT-6", "FD"): "S5",
    ("AT-6", "NC-code_set"): "S6",
    ("AT-6", "NC-formula"): "S6",
    ("AT-7-key", "CP"): "S3",
}


def expect(request: pytest.FixtureRequest, test: str, case_id: str) -> None:
    slice_name = XFAIL.get((test, case_id))
    if os.environ.get("MVK_RECORD"):
        # Recording run: every cell is a non-strict xfail named by its key, so the report lists
        # which cells fail after delivery (F) and which pass (G).
        request.applymarker(pytest.mark.xfail(strict=False, reason=f"MVK|{test}|{case_id}"))
    elif slice_name is not None:
        # `raises` keeps a crash, a refusal or a harness error from counting as the expected
        # failure: only a failed assertion on the delivered values is a recorded base failure.
        request.applymarker(
            pytest.mark.xfail(
                raises=AssertionError,
                strict=True,
                reason=f"MASK-VALUE-KEYED: {slice_name} fixes {test}",
            )
        )


# Cases whose null-bearing delivery the base refuses with a row-error failure: case id -> the row
# error trigger. A masked integer next to a null is widened to float and the mask cannot take it.
# S4 fixes the widening and removes the row.
BASE_NEIGHBOR_REFUSALS: dict[str, str] = {"CG-int": "mask_error"}
