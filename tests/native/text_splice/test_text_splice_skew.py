"""TRS S2b, AT-6 (both skews, section 10a): the core and the wheel come from different builds.

Direction 1: the core as it was before S0 (`OLD_CORE_SHA`) runs against a production wheel built
from this head. Its detector catalog is older than the wheel's, so it refuses the span kernel, and
text_mask takes its Python path: the bytes and passthrough warnings the same core gives without a
wheel. The legacy splice exports keep their list shapes and decline sentinel.

Direction 2: this core runs against a companion that has the candidates and both legacy symbols but
neither additive symbol. The pre-S0 crate reports ABI 3, which this core refuses outright, so the
older wheel is stood in for by the same compiled kernel with `text_span_splice` and its contract
getter removed from the module the core sees. The additive entry must not be selected, text_mask
must use the legacy splice and text_redact the candidates with the Python splice, all with oracle
bytes.

All text is synthetic. The cases skip where cargo or maturin is missing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.native.text_splice._detector_offset_support import (
    build_tooling_missing,
    run_snippet,
)

_NEEDS_BUILD = pytest.mark.skipif(
    build_tooling_missing() is not None,
    reason=f"cannot build the wheel: {build_tooling_missing()}",
)

SRC = Path(__file__).resolve().parents[3] / "src"


_OLD_CORE_LEGACY = """
import logging
import pyarrow as pa
from decoy_engine.execution.native import _kernels_scalar as ks, _text_mask_native_splice as spl
from decoy_engine.execution.native._text_redact_kernel import load_text_redact_kernel
from decoy_engine.transforms.text_mask import mask_cell

class Count(logging.Handler):
    n = 0
    def emit(self, record):
        Count.n += 1

log = logging.getLogger("decoy_engine.transforms.text_mask")
log.addHandler(Count())
log.setLevel(logging.WARNING)

values = ["before a@b.com after", "mail a@b.com now", "plain", "", None, "caf\\u00e9 a@b.com"]
kw = dict(strategy_map={"email": "redact"}, unmatched_span_policy="passthrough", token="<X>")
key = bytes(32)

def oracle(text):
    return None if text is None else mask_cell(text, key, detector_ids=["email"], **kw)

Count.n = 0
want = [oracle(v) for v in values]
want_warnings = Count.n

assert load_text_redact_kernel() is None, "the old core did not refuse the new wheel"
splice = spl.load_splice_kernel()
assert splice is not None, "the old core lost the legacy splice symbols"
calls = {"detect_splice": 0, "splice_spans": 0}

def counted(name, fn):
    def run(*a, **k):
        calls[name] += 1
        return fn(*a, **k)
    return run

loaded = spl.SpliceKernel(
    counted("splice_spans", splice.splice_spans), counted("detect_splice", splice.detect_splice)
)
ks.load_splice_kernel = lambda: loaded

def job():
    Count.n = 0
    out, _notices = ks.native_text_mask(
        pa.array(values, pa.string()), mask_key=key, column="s", detectors=("email",),
        per_detector_strategy={"email": "redact"}, unmatched_span_policy="passthrough",
        token="<X>", date_shift_bounds=(), sub_floor_span_policy=None,
    )
    return out.to_pylist(), Count.n

got, got_warnings = job()
job_calls = dict(calls)
spans = splice.splice_spans(["a@b.com", None], [[(0, 7, False)], []], "<X>", True)
sys.modules["decoy_engine_native"] = None  # the same core without a wheel
ks.load_splice_kernel = spl.load_splice_kernel
assert spl.load_splice_kernel() is None
bare, bare_warnings = job()
print(json.dumps({
    "got": got, "bare": bare, "want": want, "got_warnings": got_warnings,
    "bare_warnings": bare_warnings, "want_warnings": want_warnings,
    "calls": job_calls, "spans": spans,
}))
"""


@_NEEDS_BUILD
def test_an_old_core_refuses_the_new_wheel_and_masks_as_without_one(
    release_wheel: Path, old_core_src: Path
) -> None:
    got = run_snippet(_OLD_CORE_LEGACY, wheel_dir=release_wheel, core_src=old_core_src)
    assert got["got"] == got["bare"] == got["want"]
    assert got["got_warnings"] == got["bare_warnings"] == got["want_warnings"]
    assert got["want_warnings"] != 0
    assert got["calls"] == {"detect_splice": 0, "splice_spans": 0}  # the refused wheel does no work
    assert got["spans"] == ["<X>", None]  # the old list shape and decline sentinel


_NEW_CORE_NO_ADDITIVE = """
import sys, types
import pyarrow as pa
import decoy_engine_native
from decoy_engine_native import _kernel as real

counts = {"candidates": 0, "detect_splice": 0}
proxy = types.ModuleType("decoy_engine_native._kernel")
proxy.__dict__.update({k: v for k, v in vars(real).items() if not k.startswith("__")})
del proxy.text_span_splice
del proxy.text_span_splice_contract_version

def counting(name, fn):
    def run(*a, **k):
        counts[name] += 1
        return fn(*a, **k)
    return run

proxy.text_redact_candidates = counting("candidates", real.text_redact_candidates)
proxy.text_mask_detect_splice = counting("detect_splice", real.text_mask_detect_splice)
sys.modules["decoy_engine_native._kernel"] = proxy
decoy_engine_native._kernel = proxy

from decoy_engine.execution.native import _kernels_scalar as ks

assert ks.load_text_span_splice() is None, "the additive entry was selected without its symbols"
assert ks.load_text_redact_kernel() is not None, "the candidates were not selected"
assert ks.load_splice_kernel() is not None, "the legacy splice was not selected"

cells = ["mail a@b.com now", "plain", None, "caf\\u00e9 a@b.com", ""]
array = pa.array(cells, pa.string())
before = dict(counts)  # the probes above are not job calls
red, red_ran = ks.splice_text_redact(
    array, detectors=["email"], token="<X>", label_token=False
)
red_calls = {k: counts[k] - before[k] for k in counts}
before = dict(counts)
mask, _notices, mask_ran = ks.native_text_mask(
    array, mask_key=bytes(32), column="s", detectors=("email",),
    per_detector_strategy={"email": "redact"}, unmatched_span_policy="passthrough",
    token="<X>", date_shift_bounds=(), sub_floor_span_policy=None,
)
mask_calls = {k: counts[k] - before[k] for k in counts}
ks.load_text_redact_kernel = lambda: None
ks.load_splice_kernel = lambda: None
red_oracle, _ = ks.splice_text_redact(
    array, detectors=["email"], token="<X>", label_token=False
)
mask_oracle, _n, _r = ks.native_text_mask(
    array, mask_key=bytes(32), column="s", detectors=("email",),
    per_detector_strategy={"email": "redact"}, unmatched_span_policy="passthrough",
    token="<X>", date_shift_bounds=(), sub_floor_span_policy=None,
)
print(json.dumps({
    "red": red.to_pylist(), "red_oracle": red_oracle.to_pylist(), "red_ran": red_ran,
    "mask": mask.to_pylist(), "mask_oracle": mask_oracle.to_pylist(), "mask_ran": mask_ran,
    "red_calls": red_calls, "mask_calls": mask_calls,
}))
"""


@_NEEDS_BUILD
def test_a_new_core_on_a_companion_without_the_additive_entry_keeps_oracle_bytes(
    release_wheel: Path,
) -> None:
    got = run_snippet(_NEW_CORE_NO_ADDITIVE, wheel_dir=release_wheel, core_src=SRC)
    assert got["red"] == got["red_oracle"]
    assert got["mask"] == got["mask_oracle"]
    assert got["red_ran"] is False  # candidates plus the Python splice earn no splice credit
    assert got["mask_ran"] is True  # the checked legacy splice produced a cell
    red_calls, mask_calls = got["red_calls"], got["mask_calls"]
    assert isinstance(red_calls, dict) and isinstance(mask_calls, dict)
    assert red_calls["candidates"] >= 1  # a silent all-Python route would make no job call
    assert mask_calls["detect_splice"] >= 1
