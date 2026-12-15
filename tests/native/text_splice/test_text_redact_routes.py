"""The four text_redact routes call the Arrow splice helper and label what ran (S1c).

Needs the companion with the additive `text_span_splice` entry (skipped on a box without it).
AT-5 runs the same cases on unified, chunked, sequential and out-of-core: the emitted mark of a
real splice with `rust_companion`, an admitted all-idle column with `arrow_python`, both batch
orders, and the `when:` predicate branch. AT-6 and AT-7 inject a failure after the probe and read
the route outcome. All text is synthetic.
"""

from __future__ import annotations

import importlib
import itertools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._sequential_native_ops import SEQ_TEXT_REDACT_DISPOSITION_KEY
from decoy_engine.execution._unified_slice import DECLINE_KEY, QUALITY_METRICS_KEY
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native._chunked_entry import aggregate_chunked_route_evidence
from decoy_engine.keyprovider import SecretKeyProvider
from tests.native._b8_support import run_one
from tests.native._c6c_i_support import tr_col
from tests.native._chunked_entry_support import force_whole_oracle, make_config, passthrough
from tests.parity._d1a_hash_data import run_chain
from tests.parity._d2b_shapes import run_seq
from tests.parity._d2c_cat_data import payload_shape
from tests.parity._ooc_text_redact_data import KEY as OOC_KEY
from tests.parity._ooc_text_redact_data import tr_seed as ooc_seed
from tests.parity._text_redact_seq_data import tr_seed as seq_seed
from tests.physical._shadow_helpers import build_config, write_read_only_fixture

try:
    _REAL: Any = importlib.import_module("decoy_engine_native._kernel")
except Exception:  # companion absent
    _REAL = None

pytestmark = pytest.mark.skipif(
    _REAL is None or not hasattr(_REAL, "text_span_splice"),
    reason="companion without text_span_splice",
)

TOKEN = "<X>"
MARK = "~M"
SENTINEL = "SENTINEL-4f9a"
ROUTES = ["unified", "chunked", "sequential", "out_of_core"]
# Only these lanes read a backend from their kernel steps; the others report none (not observed).
OBSERVING = frozenset({"unified", "chunked"})


def seen(route: str, backend: str) -> str | None:
    return backend if route in OBSERVING else None


SPLICED = ["mail a@b.com now", None, "plain"]
IDLE_NULL = [None, None]
IDLE_DECLINED = ["café a@b.com", "naïve"]  # non-ASCII: Rust declines, Python repairs
_COUNTER = itertools.count()


@dataclass(frozen=True)
class Outcome:
    values: list[Any]
    backend: str | None
    planned: str | None = None
    branch_calls: dict[str, int] | None = None


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    force_whole_oracle(monkeypatch)


# One driver per route: the same inputs in, an Outcome back.


def _unified_run(tmp_path: Path, values: list[Any], cfg: dict[str, Any]) -> Any:
    sub = tmp_path / f"u{next(_COUNTER)}"
    sub.mkdir()
    table = pa.table({"s": pa.array(values, pa.string()), "p": pa.array(range(len(values)))})
    path = write_read_only_fixture(sub, table, "fixture")
    columns = [tr_col("s", **cfg), {"name": "p", "strategy": "passthrough"}]
    return run_pipeline(
        build_config(sub, "t", path, columns),
        {"t": pq.read_table(path)},
        engine_version="text-redact-routes",
        key_provider=SecretKeyProvider(secret=bytes(range(32)), key_version="v1"),
        unified_slice_enabled=True,
    )


def run_unified(tmp_path: Path, batches: list[list[Any]], cfg: dict[str, Any]) -> Outcome:
    result = _unified_run(tmp_path, [v for b in batches for v in b], cfg)
    nodes = result.quality_metrics[QUALITY_METRICS_KEY]["nodes"]
    [node] = [n for n in nodes.values() if n["operator"] == "native_text_redact"]
    return Outcome(
        result.outputs["t"].column("s").to_pylist(),
        node.get("executed_backend"),
        node["planned_backend"],
    )


def run_chunked(batches: list[list[Any]], cfg: dict[str, Any], when: str | None = None) -> Outcome:
    offsets = itertools.accumulate([0, *(len(b) for b in batches)])
    chunks = [
        pa.table(
            {
                "s": pa.array(b, pa.string()),
                "p": pa.array(range(o, o + len(b)), pa.int64()),
            }
        )
        for b, o in zip(batches, offsets, strict=False)
    ]
    col = tr_col("s", **cfg)
    if when is not None:
        col["when"] = when
    run = run_one(make_config([col, passthrough("p")]), chunks)
    evidence = aggregate_chunked_route_evidence(run.sink)
    [column] = [c for c in evidence["columns"] if c["column"] == "s"]
    return Outcome(
        [v for c in run.out for v in c.column("s").to_pylist()],
        column.get("executed_backend"),
        column["planned_backend"],
        dict(evidence["strategy_branch_calls"]),
    )


def run_sequential(_tmp: Path, batches: list[list[Any]], cfg: dict[str, Any]) -> Outcome:
    values = [v for b in batches for v in b]
    shape = payload_shape({"t": (pa.array(values, pa.string()), seq_seed(**cfg))})
    result = run_seq(shape)
    [entry] = [
        e
        for e in result.quality_metrics[SEQ_TEXT_REDACT_DISPOSITION_KEY]
        if e["column"] == "t" and e["path"] == "scalar"
    ]
    return Outcome(result.outputs["P"].column("t").to_pylist(), entry.get("executed_backend"))


def run_ooc(_tmp: Path, batches: list[list[Any]], cfg: dict[str, Any]) -> Outcome:
    values = [v for b in batches for v in b]
    run = run_chain(
        pa.table({"a": pa.array(values, pa.string())}),
        (("a", ooc_seed(**cfg)),),
        batch_rows=max(len(b) for b in batches),
    )
    [entry] = [e for e in run.result.quality_metrics[OOC_KEY] if e["column"] == "a"]
    return Outcome(run.tables["t"].column("a").to_pylist(), entry.get("executed_backend"))


DRIVERS: dict[str, Callable[..., Outcome]] = {
    "unified": run_unified,
    "chunked": lambda _t, b, c: run_chunked(b, c),
    "sequential": run_sequential,
    "out_of_core": run_ooc,
}


def mark_the_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wrap the checked additive entry so each Rust replacement carries `MARK` (after the probe)."""
    real = ks.load_text_span_splice()
    assert real is not None

    def marked(
        chunk: Any,
        *,
        detector_ids: Any,
        outs: Any,
        gap_out: Any,
        native_threads: Any,
        keep_partial_tails: Any = False,
    ) -> Any:
        return real(
            chunk,
            detector_ids=detector_ids,
            outs=[o + MARK for o in outs],
            gap_out=gap_out,
            native_threads=native_threads,
            keep_partial_tails=keep_partial_tails,
        )

    monkeypatch.setattr(ks, "load_text_span_splice", lambda: marked)


def fail_the_entry(
    monkeypatch: pytest.MonkeyPatch, exc_cls: type[Exception] = RuntimeError
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise exc_cls(f"boundary down {SENTINEL}")

    monkeypatch.setattr(ks, "load_text_span_splice", lambda: boom)


# AT-5: the emitted mark and the label together.


@pytest.mark.parametrize("route", ROUTES)
def test_a_real_splice_emits_the_rust_mark_and_labels_rust_companion(
    route: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Public `detectors: []` normalizes to every detector; a known email must be masked.
    cfg = {"detectors": [], "token": TOKEN}
    plain = DRIVERS[route](tmp_path, [SPLICED], cfg)
    assert plain.values == ["mail <X> now", None, "plain"]
    assert plain.backend == seen(route, "rust_companion")
    mark_the_entry(monkeypatch)
    marked = DRIVERS[route](tmp_path, [SPLICED], cfg)
    assert marked.values == [f"mail <X>{MARK} now", None, "plain"]  # the Rust output is emitted
    assert marked.backend == seen(route, "rust_companion")


@pytest.mark.parametrize("route", ["unified", "chunked"])
def test_the_planned_backend_is_the_companion(route: str, tmp_path: Path) -> None:
    out = DRIVERS[route](tmp_path, [SPLICED], {"token": TOKEN})
    assert out.planned == "rust_companion"


@pytest.mark.parametrize("batch", [IDLE_NULL, IDLE_DECLINED], ids=["all-null", "all-declined"])
@pytest.mark.parametrize("route", ROUTES)
def test_an_admitted_all_idle_column_reports_arrow_python(
    route: str, batch: list[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark_the_entry(monkeypatch)
    out = DRIVERS[route](tmp_path, [batch], {"token": TOKEN})
    assert out.backend == seen(route, "arrow_python")
    assert not any(MARK in v for v in out.values if v is not None)  # no Rust splice happened


@pytest.mark.parametrize("order", ["idle_then_spliced", "spliced_then_idle"])
@pytest.mark.parametrize("route", ["chunked", "out_of_core"])
def test_one_spliced_batch_makes_the_column_rust_companion_in_either_order(
    route: str, order: str, tmp_path: Path
) -> None:
    idle, spliced = ["naïve a@b.com", "café"], ["mail a@b.com now", "x@y.org"]
    batches = [idle, spliced] if order == "idle_then_spliced" else [spliced, idle]
    out = DRIVERS[route](tmp_path, batches, {"token": TOKEN})
    assert out.backend == seen(route, "rust_companion")
    expected = {
        "naïve a@b.com": "naïve <X>",
        "café": "café",
        "mail a@b.com now": "mail <X> now",
        "x@y.org": "<X>",
    }
    assert out.values == [expected[v] for b in batches for v in b]


# AT-5 (predicate): the when: branch is counted apart from the splice.


def test_a_selected_python_row_activates_the_branch_without_a_splice() -> None:
    out = run_chunked([["plain", "naïve a@b.com"]], {"token": TOKEN}, when="p == 1")
    assert out.values == ["plain", "naïve <X>"]
    assert out.backend == "arrow_python"
    assert (out.branch_calls or {}).get("text_redact") == 1


def test_a_predicate_that_selects_no_row_leaves_bytes_and_records_no_branch() -> None:
    source = ["plain", "naïve a@b.com"]
    out = run_chunked([source], {"token": TOKEN}, when="p > 99")
    assert out.values == source
    assert out.backend is None  # no row selected: the kernel was never asked
    assert "text_redact" not in (out.branch_calls or {})


def test_equal_bytes_still_differ_in_backend_and_branch_counts() -> None:
    # A selected no-match Python row and an empty selection give identical output; only the
    # selected one ran anything.
    selected = run_chunked([["plain", "naïve"]], {"token": TOKEN}, when="p == 1")
    empty = run_chunked([["plain", "naïve"]], {"token": TOKEN}, when="p > 99")
    assert selected.values == empty.values == ["plain", "naïve"]
    assert selected.backend == "arrow_python"
    assert empty.backend is None
    assert (selected.branch_calls or {}).get("text_redact") == 1
    assert "text_redact" not in (empty.branch_calls or {})


# AT-6, AT-7: a failure after the probe (any class but MemoryError), as each route sees it.


@pytest.mark.parametrize("route", ROUTES)
def test_a_boundary_failure_surfaces_as_the_fixed_engine_error(
    route: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_the_entry(monkeypatch)
    with pytest.raises(ExecutionError) as info:
        DRIVERS[route](tmp_path, [SPLICED], {"token": TOKEN})
    exc = info.value
    assert exc.code == reasons.runtime.TEXT_SPLICE_OUTPUT_INVALID
    assert SENTINEL not in str(exc)
    assert exc.__cause__ is None and exc.__context__ is None


# A MemoryError crosses the splice boundary untranslated: unified reroutes it to the oracle, and
# the other routes raise it as they did before the splice.


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
def test_a_memory_error_after_the_probe_is_not_translated(
    route: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_the_entry(monkeypatch, MemoryError)
    with pytest.raises(MemoryError):
        DRIVERS[route](tmp_path, [SPLICED], {"token": TOKEN})


def test_a_memory_error_after_the_probe_reroutes_unified_to_the_oracle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_the_entry(monkeypatch, MemoryError)
    result = _unified_run(tmp_path, SPLICED, {"token": TOKEN})
    assert result.outputs["t"].column("s").to_pylist() == ["mail <X> now", None, "plain"]
    assert QUALITY_METRICS_KEY not in result.quality_metrics
    assert result.quality_metrics[DECLINE_KEY]["code"] == "slice_runtime_reroute"
    assert SENTINEL not in repr((result.warnings, result.quality_metrics, result.row_errors))
