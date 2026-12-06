"""TRS S2b, AT-6 (both skews, section 10a): the core and the wheel come from different builds.

Direction 1: the core as it was before S0 (`OLD_CORE_SHA`) runs against a production wheel built
from this head. It must still load both legacy text_mask splice symbols and get the old list
shapes, bytes, decline sentinels and passthrough warnings.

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
    build_wheel_dir,
    export_old_core_src,
    run_snippet,
)

_NEEDS_BUILD = pytest.mark.skipif(
    build_tooling_missing() is not None,
    reason=f"cannot build the wheel: {build_tooling_missing()}",
)

SRC = Path(__file__).resolve().parents[3] / "src"


@pytest.fixture(scope="module")
def release_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_wheel_dir(tmp_path_factory.mktemp("release-wheel"), features=None)


@pytest.fixture(scope="module")
def old_core_src(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = export_old_core_src(tmp_path_factory.mktemp("old-core"))
    if src is None:
        pytest.skip("the pre-S0 commit is not in this checkout's history")
    return src


_OLD_CORE_LEGACY = """
import logging
import pyarrow as pa
from decoy_engine.execution.native import _text_mask_native_splice as spl
from decoy_engine.execution.native._text_redact_kernel import (
    load_text_redact_kernel, requested_rust_ids,
)
from decoy_engine.transforms.text_mask import mask_cell, mask_cell_with_spans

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

kernel = load_text_redact_kernel()
assert kernel is not None, "the old core did not load the new wheel"
splice = spl.load_splice_kernel()
assert splice is not None, "the old core lost the legacy splice symbols"
calls = {"detect_splice": 0, "splice_spans": 0}

def counted(name, fn):
    def run(*a, **k):
        calls[name] += 1
        return fn(*a, **k)
    return run

splice = spl.SpliceKernel(
    counted("splice_spans", splice.splice_spans), counted("detect_splice", splice.detect_splice)
)
plan = spl.plan_native_splice(["email"], {"email": "redact"}, "passthrough", "<X>")
assert plan is not None and plan.rust_ids is not None
Count.n = 0
got = spl.splice_batch(
    values, plan=plan, splice=splice, kernel=kernel, detector_ids=["email"],
    rust_ids=requested_rust_ids(["email"]),
    fallback=lambda text, spans: mask_cell_with_spans(text, spans, key, **kw),
)
got_warnings = Count.n
batch_calls = dict(calls)
spans = splice.splice_spans(["a@b.com", None], [[(0, 7, False)], []], "<X>", True)
print(json.dumps({
    "got": got, "want": want, "got_warnings": got_warnings, "want_warnings": want_warnings,
    "calls": batch_calls, "spans": spans,
}))
"""


@_NEEDS_BUILD
def test_an_old_core_keeps_the_legacy_text_mask_splice_on_the_new_wheel(
    release_wheel: Path, old_core_src: Path
) -> None:
    got = run_snippet(_OLD_CORE_LEGACY, wheel_dir=release_wheel, core_src=old_core_src)
    assert got["got"] == got["want"]
    assert got["got_warnings"] == got["want_warnings"]
    assert got["want_warnings"] != 0
    assert got["calls"] == {"detect_splice": 1, "splice_spans": 0}  # the real legacy call ran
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
red, red_ran = ks.splice_text_redact(
    array, detectors=["email"], token="<X>", label_token=False
)
mask, _notices, mask_ran = ks.native_text_mask(
    array, mask_key=bytes(32), column="s", detectors=("email",),
    per_detector_strategy={"email": "redact"}, unmatched_span_policy="passthrough",
    token="<X>", date_shift_bounds=(), sub_floor_span_policy=None,
)
used = dict(counts)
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
    "used": used,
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
    used = got["used"]
    assert isinstance(used, dict)
    assert used["candidates"] >= 1 and used["detect_splice"] >= 1
