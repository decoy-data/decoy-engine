"""TEXT-REDACT-RUST-SPLICE S0: the Rust detector offset guard.

`is_eligible` (the one predicate behind `text_redact_candidates` and `text_mask_detect_splice`)
declines a cell whose byte length exceeds `DETECTOR_OFFSET_LIMIT`, so no end offset is narrowed to
a wrapped u32. A wheel built with the test-only crate feature `test-detector-offset-limit` lowers
the limit to 64 bytes, which lets a 65-byte email stand in for a 4 GiB cell.

AT-3 (detector offsets, S0 part) calls both legacy exports of that wheel directly.
AT-11 runs the core as it was before S0 (`OLD_CORE_SHA`) against the same wheel and against a
production wheel. Its detector catalog is older than theirs, so it refuses both, and its Python
path gives what it gives without a wheel.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.native._c6c_ii_support import NEEDS_TR_KERNEL
from tests.native.text_splice._detector_offset_support import (
    CRATE,
    LIMIT,
    LIMIT_EMAIL,
    OVERSIZED_EMAIL,
    SHORT_EMAIL,
    build_tooling_missing,
    build_wheel_dir,
    export_old_core_src,
    run_old_suites,
    run_snippet,
)

_NEEDS_BUILD = pytest.mark.skipif(
    build_tooling_missing() is not None,
    reason=f"cannot build the test-limit wheel: {build_tooling_missing()}",
)

SRC = Path(__file__).resolve().parents[3] / "src"


@pytest.fixture(scope="module")
def limit_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_wheel_dir(
        tmp_path_factory.mktemp("limit-wheel"), features="test-detector-offset-limit"
    )


@pytest.fixture(scope="module")
def old_core_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("old-core-tests")
    if export_old_core_src(root, include_tests=True) is None:
        pytest.skip("the pre-S0 commit is not in this checkout's history")
    return root


_DIRECT_EXPORTS = f"""
from decoy_engine_native import _kernel as k
ids = k.text_redact_supported_ids()
version = k.text_redact_catalog_version()
cands = k.text_redact_candidates([{OVERSIZED_EMAIL!r}, {SHORT_EMAIL!r}, {LIMIT_EMAIL!r}], ids, version)
splice = k.text_mask_detect_splice(
    [{OVERSIZED_EMAIL!r}, {SHORT_EMAIL!r}, {LIMIT_EMAIL!r}], ids, [False] * len(ids), "<X>", False, version
)
print(json.dumps({{"cands": cands, "splice": splice, "email": ids.index("email")}}))
"""


@_NEEDS_BUILD
def test_at3_both_legacy_exports_decline_an_oversized_cell(limit_wheel: Path) -> None:
    got = run_snippet(_DIRECT_EXPORTS, wheel_dir=limit_wheel, core_src=SRC)
    email = got["email"]
    assert got["cands"] == [None, [[email, 0, len(SHORT_EMAIL)]], [[email, 0, LIMIT]]]
    assert got["splice"] == [None, "<X>", "<X>"]


_OLD_CORE_CALLS = f"""
from unittest import mock
import pyarrow as pa
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native._text_redact_kernel import (
    load_text_redact_kernel, requested_rust_ids,
)

values = [{OVERSIZED_EMAIL!r}, None, {SHORT_EMAIL!r}]
assert load_text_redact_kernel() is None, "the old core did not refuse the new wheel"
declined = _k.text_redact_candidates(
    values, requested_rust_ids(["email"]), _k.text_redact_catalog_version()
)[0] is None

def job():
    with mock.patch.object(ks, "iter_spans", wraps=ks.iter_spans) as spy:
        redact = ks.native_text_redact(
            pa.array(values, type=pa.string()), detectors=("email",), token="<X>",
            label_token=False,
        ).to_pylist()
    with mock.patch.object(ks, "mask_cell", wraps=ks.mask_cell) as cell:
        mask, _notices = ks.native_text_mask(
            pa.array(values, type=pa.string()), mask_key=bytes(32), column="s",
            detectors=("email",), per_detector_strategy={{"email": "redact"}},
            unmatched_span_policy="passthrough", token="<X>", date_shift_bounds=(),
            sub_floor_span_policy=None,
        )
    return {{
        "redact": redact, "redact_oracle_calls": spy.call_count,
        "mask": mask.to_pylist(), "mask_oracle_calls": cell.call_count,
    }}

got = job()
sys.modules["decoy_engine_native"] = None  # the same core without a wheel
print(json.dumps({{"declined": declined, "got": got, "bare": job()}}))
"""


@_NEEDS_BUILD
def test_at11_old_core_with_new_wheel_keeps_oversized_email_redacted(
    limit_wheel: Path, old_core_src: Path
) -> None:
    got = run_snippet(_OLD_CORE_CALLS, wheel_dir=limit_wheel, core_src=old_core_src)
    assert got["declined"] is True
    assert got["got"] == got["bare"]
    assert got["got"] == {
        "redact": ["<X>", None, "<X>"],
        "redact_oracle_calls": 2,  # the refused wheel does neither cell
        "mask": ["<X>", None, "<X>"],
        "mask_oracle_calls": 2,
    }


def _old_suite_outputs(old_root: Path) -> str:
    """The old core's text_redact and text_mask outputs over its own suites' cells, with the wheel
    present and without it, and its oracle's outputs for the same cells."""
    return f"""
sys.path.insert(0, {str(old_root)!r})
import pyarrow as pa
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native._text_redact_kernel import load_text_redact_kernel
from tests.native import _c6c_ii_support as redact_suite
from tests.native import test_c6b_ii_b_text_mask_splice as mask_suite
assert mask_suite.__file__.startswith({str(old_root)!r}), mask_suite.__file__
assert load_text_redact_kernel() is None, "the old core did not refuse the new wheel"

cases = [
    (cells, detectors, label)
    for cells in redact_suite.SHAPES.values()
    for detectors in redact_suite.DETECTOR_SELECTIONS.values()
    for label in (False, True)
]

def job():
    redact = [
        ks.native_text_redact(
            pa.array(cells, pa.string()), detectors=d, token="[R]", label_token=label
        ).to_pylist()
        for cells, d, label in cases
    ]
    mask = [mask_suite._native(mask_suite.CORPUS, **cfg) for cfg in mask_suite.CONFIGS.values()]
    return {{"redact": redact, "mask": mask}}

got = job()
oracle = {{
    "redact": [
        redact_suite.oracle_text_redact(cells, detectors=d, token="[R]", label_token=label)
        for cells, d, label in cases
    ],
    "mask": [mask_suite._oracle(mask_suite.CORPUS, **c) for c in mask_suite.CONFIGS.values()],
}}
sys.modules["decoy_engine_native"] = None
print(json.dumps({{"got": got, "bare": job(), "oracle": oracle}}))
"""


@_NEEDS_BUILD
def test_at11_old_core_suites_pass_on_a_production_limit_wheel(
    tmp_path: Path, old_core_root: Path
) -> None:
    """The production half of AT-11: ordinary cells under the featureless wheel come out as they do
    without a wheel, and the old span kernel suite passes beside it."""
    wheel = build_wheel_dir(tmp_path, features=None)
    got = run_snippet(
        _old_suite_outputs(old_core_root), wheel_dir=wheel, core_src=old_core_root / "src"
    )
    assert got["got"] == got["bare"] == got["oracle"]
    suite = "tests/native/test_c6c_ii_text_redact_rust.py"
    done = run_old_suites(
        old_core_root,
        wheel_dir=wheel,
        # The preflight says the old core loads the wheel, which it now refuses (asserted above).
        tests=[
            suite,
            f"--deselect={suite}::test_preflight_companion_present_kernel_loads_with_expected_catalog",
        ],
    )
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    assert "passed" in done.stdout and "skipped" in done.stdout.splitlines()[-1]


@_NEEDS_BUILD
def test_parity_smoke_refuses_a_wheel_built_with_the_test_feature(limit_wheel: Path) -> None:
    smoke = CRATE / "scripts" / "parity_smoke.py"
    env = {**os.environ, "PYTHONPATH": str(limit_wheel)}
    done = subprocess.run(  # noqa: S603 - fixed argument lists, no untrusted input
        [sys.executable, str(smoke)], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode != 0
    assert "test-detector-offset-limit" in (done.stdout + done.stderr)


@NEEDS_TR_KERNEL
def test_a_release_wheel_passes_parity_smoke_and_keeps_a_65_byte_email() -> None:
    smoke = CRATE / "scripts" / "parity_smoke.py"
    done = subprocess.run([sys.executable, str(smoke)], capture_output=True, text=True, timeout=120)  # noqa: S603 - fixed argument lists, no untrusted input
    assert done.returncode == 0, done.stdout + done.stderr
    from decoy_engine_native import _kernel

    ids = _kernel.text_redact_supported_ids()
    got = _kernel.text_redact_candidates(
        [OVERSIZED_EMAIL], ids, _kernel.text_redact_catalog_version()
    )
    assert got == [[(ids.index("email"), 0, len(OVERSIZED_EMAIL))]]
