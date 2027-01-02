"""Every column a run must change ends compared, blocked or named in the report. All values are
made up."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import (
    PostScanBlockedError,
    TypedRun,
    _lineup,
    run_post_mask,
)
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _config, _failed, _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES


def _run(config: dict[str, Any], folder: Path) -> Any:
    sources = {"t": build_lazy_source("t", profile_descriptors(config)["t"])}
    sink = ParquetTransactionalSink(folder / "out")
    with without_companion():  # the checked mask is a stubbed Python handler
        return run_pipeline(
            config, sources, engine_version="baseline", sink=sink, **ROUTES["chunked"]
        )


@pytest.mark.parametrize(
    "kind", [pa.large_string(), pa.dictionary(pa.int32(), pa.string())], ids=["large", "dictionary"]
)
def test_text_of_any_arrow_kind_staged_is_compared_with_the_source_text(
    kind: pa.DataType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = HashStrategyHandler.run

    def run(self: Any, df: Any, name: str, plan: Any, ctx: Any) -> Any:
        if name != "n":
            return real(self, df, name, plan, ctx)
        text = [f"{int(v):06d}" for v in df[name]]
        held = pd.Series(text, index=df.index, dtype=pd.ArrowDtype(kind))
        return df.assign(**{name: held}), []

    monkeypatch.setattr(HashStrategyHandler, "run", run)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(_config(tmp_path, _texts()), tmp_path)

    assert _failed(blocked.value.report) == {"n"}


@pytest.mark.parametrize("strategy", ["date_shift", "bucket_perturb"])
def test_a_declared_column_takes_no_preserved_dates(strategy: str, tmp_path: Path) -> None:
    """So no run has both sentinel rows and a source text to compare."""
    masks = {
        "d": {
            "strategy": strategy,
            "namespace": "d",
            "provider_config": {"preserve_values": ["2020-01-01"], "date_format": "%Y-%m-%d"},
            "logical_type": "date",
            "parse_format": {"id": "date/strptime/v1", "format": "%m/%d/%Y"},
        }
    }

    with pytest.raises(PlanCompileError):
        _run(_config(tmp_path, {"d": _texts()["d"]}, masks=masks), tmp_path)


def _report(
    source: dict[str, list[Any]], out: dict[str, list[Any]], typed: TypedRun, **column: Any
) -> dict[str, Any]:
    frames = [{"t": pd.DataFrame(side, dtype=object)} for side in (source, out)]
    columns = [{"name": "n", "strategy": "hash", **column}]
    return run_post_mask(
        *frames, config={"tables": [{"name": "t", "columns": columns}]}, _typed=typed
    )


def _answered(report: dict[str, Any]) -> bool:
    """Blocked as a whole, or a finding that is not a clean pass."""
    finding = [f for f in report["policy_validation"] if f["column"] == "n"]
    return report.get("pass_failed_with") is not None or any(
        f["severity"] != "info" for f in finding
    )


TEXT = TypedRun(texts={"t": pa.table({"n": ["0007"]})}, spelled={"t": ["n"]})
SENTINELS = {"provider_config": {"preserve_values": ["2020-01-01"]}, "strategy": "date_shift"}


@pytest.mark.parametrize(
    ("source", "out", "typed", "column"),
    [
        ({"n": [7]}, {"other": ["x"]}, TEXT, {}),
        ({"other": [7]}, {"n": ["x"]}, TEXT, {}),
        ({"n": [7]}, {"n": ["x", "y"]}, TEXT, {}),
        ({"n": [7]}, {"n": ["x"]}, TypedRun(spelled={"t": ["n"]}), {}),
        ({"n": [7]}, {"n": ["0007"]}, TEXT, SENTINELS),
        ({"n": [7, 8]}, {"n": [7, "0008"]}, TypedRun(spelled={"t": ["n"]}), {}),
    ],
    ids=["no-output", "no-source", "rows", "no-text", "sentinels", "text-after-a-number"],
)
def test_a_column_that_cannot_be_compared_is_never_clean(
    source: dict[str, list[Any]],
    out: dict[str, list[Any]],
    typed: TypedRun,
    column: dict[str, Any],
) -> None:
    assert _answered(_report(source, out, typed, **column))


def test_the_baseline_leaves_no_column_without_an_answer() -> None:
    """A `continue` is how a column gets skipped without a word."""
    tree = ast.parse(Path(_lineup.__file__).read_text(encoding="utf-8"))

    assert not [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Continue)]
