"""Number text with an exponent of ten or more digits gives a result in every number reader.

Each case runs in a new process: without the check pandas ends the process (signal 11 on Linux),
and that must fail one test, not the run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

_SETUP = """
import json, sys
from types import SimpleNamespace
import pandas as pd
from tests._column_shapes import CTX_SHAPE_ATTRS
from tests.unit.execution.test_hash_bucketize import _SEED, _col
from decoy_engine.execution._strategies import SCALAR_HANDLERS
UP = ["1e2147483648", "-1.5E+2147483700", "1e4294966896", "1e4294967298", "8849e16348876223060ed1"]
DOWN = ["1e-4294967290", "1e-2147483649"]
CELLS = ["12", *UP, *DOWN, "word", None, "3.25"]
def mask(strategy, cells=CELLS, **config):
    ctx = SimpleNamespace(job_seed=_SEED, mask_key=_SEED, row_errors=[], **CTX_SHAPE_ATTRS)
    frame = pd.DataFrame({"c": pd.Series(cells, dtype=object)})
    seed = _col(strategy, provider_config=tuple(config.items()))
    out, _ = SCALAR_HANDLERS[strategy].run(frame, "c", seed, ctx)
    return [out["c"].tolist(), [e.row_index for e in ctx.row_errors]]
def plain(values):
    return [None if pd.isna(v) else v for v in values]
"""


def _run(body: str, *args: str) -> object:
    done = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", _SETUP + body, *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=120,
    )
    assert done.returncode == 0, (done.returncode, done.stderr[-2000:])
    return json.loads(done.stdout)


NUMBERS = [12.0, None, None, None, None, None, 0.0, 0.0, None, None, 3.25]


@pytest.mark.parametrize("dtype", ["object", "string", "string[pyarrow]", "category", "bytes"])
def test_the_number_reader_gives_no_number_or_zero(dtype: str) -> None:
    body = """
from decoy_engine.internal.pandas_compat import parse_source_numbers
cells = pd.Series(CELLS, dtype=object)
cells = cells.map(lambda c: c.encode(), na_action="ignore") if sys.argv[1] == "bytes" else cells.astype(sys.argv[1])
before = cells.copy()
out = plain(parse_source_numbers(cells))
assert cells.equals(before)
print(json.dumps(out))
"""
    assert _run(body, dtype) == NUMBERS


def test_bucketize_reports_the_cell_as_no_number() -> None:
    masked, errors = _run("print(json.dumps(mask('bucketize', width=10)))")  # type: ignore[misc]
    assert errors == [1, 2, 3, 4, 5, 8]
    assert [masked[0], masked[6], masked[10]] == ["10", "0", "0"]


def test_top_code_labels_a_number_past_the_cap_and_reports_text() -> None:
    body = """
cells = ["12", "1e2147483648", "1e999999999", "8849e16348876223060ed1", "-1e2147483648"]
print(json.dumps([mask("top_code", cells, cap=89, over_label="90+"),
                  mask("top_code", cells, cap=89, over_label="90+", floor=1, under_label="low")]))
"""
    no_floor, floor = _run(body)  # type: ignore[misc]
    assert no_floor == [["12", "90+", "90+", "8849e16348876223060ed1", "-1e2147483648"], [3, 4]]
    assert floor == [["12", "90+", "90+", "8849e16348876223060ed1", "low"], [3]]


def test_many_such_cells_in_an_arrow_column_are_quick() -> None:
    body = """
import time
from decoy_engine.internal.pandas_compat import parse_source_numbers
cells = pd.Series(["1e2147483648"] * 100_000 + ["5"], dtype="string[pyarrow]", index=range(7, 100_008), name="n")
start = time.perf_counter()
out = parse_source_numbers(cells)
plain_type = pd.to_numeric(pd.Series(["5", None], dtype="string[pyarrow]"), errors="coerce").dtype
print(json.dumps([time.perf_counter() - start < 20, int(out.notna().sum()), out.index[0], out.name,
                  out.dtype.kind == plain_type.kind]))
"""
    assert _run(body) == [True, 1, 7, "n", True]


@pytest.mark.parametrize("limit", ["4300", "6000"])
def test_top_code_compares_first_and_writes_out_what_stays(limit: str) -> None:
    body = """
sys.set_int_max_str_digits(int(sys.argv[1]))
cells = ["0e5000", "-0e2147483648", "1e4300", "-1e4299", "-1e4300", "-1e2147483648", "1e1"]
(out, errors) = mask("top_code", cells, cap=10, over_label="90+")
print(json.dumps([[c if len(c) < 20 else [c[:3], len(c)] for c in out], errors]))
"""
    stays = [["-10", 4301]]
    long = [["-10", 4302]] if limit == "6000" else ["-1e4300"]
    errors = [5] if limit == "6000" else [4, 5]
    assert _run(body, limit) == [["0", "0", "90+", *stays, *long, "-1e2147483648", "10"], errors]


def test_top_code_compares_with_float_bounds_under_any_decimal_context() -> None:
    body = """
from decimal import FloatOperation, localcontext
with localcontext() as context:
    context.traps[FloatOperation] = True
    print(json.dumps(mask("top_code", ["11", "10", "5", "4"], cap=10.5, over_label="high", floor=4.5, under_label="low")))
"""
    assert _run(body) == [["high", "10", "5", "low"], []]


def test_top_code_reads_a_string_column(tmp_path: Path) -> None:
    body = """
seed = _col("top_code", provider_config=(("cap", 89), ("over_label", "90+")))
ctx = SimpleNamespace(job_seed=_SEED, mask_key=_SEED, row_errors=[], **CTX_SHAPE_ATTRS)
frame = pd.DataFrame({"c": pd.Series(["12", "1e2147483648", "95"], dtype="string")})
out, _ = SCALAR_HANDLERS["top_code"].run(frame, "c", seed, ctx)
print(json.dumps([out["c"].tolist(), [e.row_index for e in ctx.row_errors]]))
"""
    assert _run(body) == [["12", "1e2147483648", "90+"], [1]]


_SURFACES = {
    "scan": """
from decoy_engine.profiling import scan_sources, starter_config
frame.to_csv(sys.argv[1], index=False)
source = {"type": "file", "format": "csv", "path": sys.argv[1], "has_header": True}
starter_config(scan_sources({"t": source}))
""",
    "fit": """
from decoy_engine.profiling import distribution_snapshot_document
distribution_snapshot_document(frame, include_values=True)
""",
    "post-scan": """
from decoy_engine.verification.postmask.runner import run_post_mask
columns = [{"name": c, "strategy": "passthrough"} for c in frame]
run_post_mask({"t": frame}, {"t": frame.copy()}, config={"tables": [{"name": "t", "columns": columns}]})
""",
    "privacy distance": """
from decoy_engine.quality._dcr import _build_gower_normalizer, _gower_min_distances
source = pd.DataFrame({"n": [1.0, 2.0]})
_gower_min_distances(frame[["n"]], source, ["n"], _build_gower_normalizer(source, ["n"]))
""",
}


@pytest.mark.parametrize("body", _SURFACES.values(), ids=_SURFACES)
def test_a_report_over_such_a_column_ends(tmp_path: Path, body: str) -> None:
    make = 'frame = pd.DataFrame({"n": (["5"] * 9 + UP + DOWN) * 20, "k": range(320)})\n'
    assert _run(make + body + "print(1)", str(tmp_path / "t.csv")) == 1
