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
    ("AT-1", "U"): "S2",
    ("AT-1", "CAT-uniform-omitted"): "S2",
    ("AT-1", "CAT-uniform-false"): "S2",
    ("AT-1", "CP"): "S3",
    ("AT-1", "CG"): "S4",
    ("AT-1", "CG-preserve"): "S4",
    ("AT-1", "FD"): "S5",
    ("AT-1", "NC-faker"): "S6",
    ("AT-1", "NC-categorical"): "S6",
    ("AT-1", "NC-code_set"): "S6",
    ("AT-1", "NC-formula"): "S6",
    ("AT-11", "S+"): "S2",
    ("AT-13", "U"): "S2",
    ("AT-13", "M"): "S2",
    ("AT-13", "S-"): "S2",
    ("AT-13", "S+"): "S2",
    ("AT-13", "CAT-uniform-omitted"): "S2",
    ("AT-13", "CAT-uniform-false"): "S2",
    ("AT-13", "CP"): "S3",
    ("AT-13", "NC-faker"): "S2 faker and categorical children, S4 code_set, S5 formula, S6 wiring",
    (
        "AT-13",
        "NC-categorical",
    ): "S2 faker and categorical children, S4 code_set, S5 formula, S6 wiring",
    ("AT-14", "R"): "S2",
    ("AT-14", "U"): "S2",
    ("AT-14", "M"): "S2",
    ("AT-14", "S-"): "S2",
    ("AT-14", "S+"): "S2",
    ("AT-14", "CP"): "S3",
    ("AT-14-profile", "CAT-uniform-omitted"): "S2",
    ("AT-14-profile", "CAT-weighted-true"): "S2",
    ("AT-14-profile", "CAT-uniform-false"): "S2",
    ("AT-16a", "R"): "S1b",
    ("AT-18-chunked", "U"): "S2",
    ("AT-18-chunked", "M"): "S2",
    ("AT-18-sequential", "U"): "S2",
    ("AT-18-sequential", "M"): "S2",
    ("AT-19a", "U"): "S2",
    ("AT-19a", "M"): "S2",
    ("AT-19c", "U"): "S2",
    ("AT-19c", "M"): "S2",
    ("AT-19f", "U"): "S2",
    ("AT-19f", "M"): "S2",
    ("AT-2", "U"): "S2",
    ("AT-2", "CAT-uniform-omitted"): "S2",
    ("AT-2", "CAT-uniform-false"): "S2",
    ("AT-2", "CP"): "S3",
    ("AT-2", "CG"): "S4",
    ("AT-2", "CG-preserve"): "S4",
    ("AT-2", "FD"): "S5",
    ("AT-2", "NC-faker"): "S6",
    ("AT-2", "NC-categorical"): "S6",
    ("AT-2", "NC-code_set"): "S6",
    ("AT-2", "NC-formula"): "S6",
    ("AT-3", "U"): "S2",
    ("AT-3", "CAT-uniform-omitted"): "S2",
    ("AT-3", "CAT-uniform-false"): "S2",
    ("AT-3", "CP"): "S3",
    ("AT-3", "CG"): "S4",
    ("AT-3", "CG-preserve"): "S4",
    ("AT-3", "FD"): "S5",
    ("AT-3", "NC-faker"): "S6",
    ("AT-3", "NC-categorical"): "S6",
    ("AT-3", "NC-code_set"): "S6",
    ("AT-3", "NC-formula"): "S6",
    ("AT-3-neighbor", "FD-len"): "S5",
    ("AT-3-neighbor", "CG-int"): "S4",
    ("AT-3-typed", "U-integer"): "S2",
    ("AT-3-typed", "U-integral_float"): "S2",
    ("AT-3-typed", "U-fractional_float"): "S2",
    ("AT-3-typed", "U-naive_timestamp"): "S2",
    ("AT-3-typed", "U-aware_timestamp"): "S2",
    ("AT-3-typed", "U-date"): "S2",
    ("AT-3-typed", "U-decimal"): "S2",
    ("AT-3-typed", "U-bool"): "S2",
    ("AT-3-typed", "CAT-uniform-omitted-bool"): "S2",
    ("AT-3-typed", "CAT-uniform-false-bool"): "S2",
    ("AT-3-typed", "FD-integer"): "S5",
    ("AT-5-chunked", "CAT-uniform-omitted"): "S2",
    ("AT-5-chunked", "CAT-uniform-false"): "S2",
    ("AT-5-sequential", "CAT-uniform-omitted"): "S2",
    ("AT-5-sequential", "CAT-uniform-false"): "S2",
    ("AT-6", "U"): "S2",
    ("AT-6", "CAT-uniform-omitted"): "S2",
    ("AT-6", "CAT-uniform-false"): "S2",
    ("AT-6", "CP"): "S3",
    ("AT-6", "CG"): "S4",
    ("AT-6", "CG-preserve"): "S4",
    ("AT-6", "FD"): "S5",
    ("AT-6", "NC-faker"): "S6",
    ("AT-6", "NC-categorical"): "S6",
    ("AT-6", "NC-code_set"): "S6",
    ("AT-6", "NC-formula"): "S6",
    ("AT-7-key", "U"): "S2",
    ("AT-7-key", "M"): "S2",
    ("AT-7-key", "S-"): "S2",
    ("AT-7-key", "S+"): "S2",
    ("AT-7-key", "CP"): "S3",
    (
        "AT-7-key",
        "NC-faker",
    ): "S2 faker and categorical children, S4 code_set, S5 formula, S6 wiring",
    ("AT-7-seed-chunked", "R"): "S1b",
    ("AT-7-seed-out_of_core", "R"): "S1b",
    ("AT-7-seed-sequential", "R"): "S1b",
    ("AT-7-seed-whole", "R"): "S1b",
    ("AT-8", "U"): "S2",
    ("AT-9", "U"): "S2",
    ("AT-9", "M"): "S2",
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


# Typed sources on which the base cardinality scan crashes with post-validation on (case id, source
# kind) -> the encoder's reason code. S1 records the crash; S2 changes the encoder and removes the row.
BASE_POST_VALIDATION_REFUSALS: dict[tuple[str, str], str] = {
    ("R", "integral_float"): "float_canonicalization_unsupported",
    ("R", "fractional_float"): "float_canonicalization_unsupported",
    ("R", "naive_timestamp"): "timezone_naive_datetime",
}
# Typed sources a categorical rule that writes `deterministic: true` refuses on the base.
BASE_DELIVERY_REFUSALS: dict[tuple[str, str], str] = {
    ("CAT-weighted-true", "integral_float"): "float_canonicalization_unsupported",
    ("CAT-weighted-true", "fractional_float"): "float_canonicalization_unsupported",
    ("CAT-weighted-true", "naive_timestamp"): "timezone_naive_datetime",
}
# Cases whose null-bearing delivery the base refuses with a row-error failure: case id -> the row
# error trigger. A masked integer next to a null is widened to float and the mask cannot take it.
# S4 fixes the widening and removes the row.
BASE_NEIGHBOR_REFUSALS: dict[str, str] = {"CG-int": "mask_error"}
