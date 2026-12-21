"""E6b: a column whose every cell failed to mask keeps the type a populated column of its strategy
has, on the whole-frame and the sequential assembly. An unrelated all-null column stays as it is."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests.integration.row_errors._jobs import BIG, gated_job, int_corpus
from tests.unit.execution import _c8_iii_c_support as sup
from tests.unit.execution import _multi_table_support as mt

_NS = NamespaceRegistry(bindings=())
_Route = Callable[[Path, dict[str, Any], dict[str, pa.Table]], pa.Table]


def _kw(cfg: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    plan, graph, _ns, registry = sup.compile_job(cfg)
    return plan, {"registry": registry, "relationship_graph": graph, "namespace_registry": _NS}


def _whole_frame(tmp_path: Path, cfg: dict[str, Any], sources: dict[str, pa.Table]) -> pa.Table:
    plan, kw = _kw(cfg)
    return PandasExecutionAdapter().run(plan, sources, **kw).outputs["t"]


def _sequential(tmp_path: Path, cfg: dict[str, Any], sources: dict[str, pa.Table]) -> pa.Table:
    plan, kw = _kw(cfg)
    published: dict[str, pa.Table] = {}
    PandasExecutionAdapter().run_sequential(
        plan,
        lambda name: sources[name],
        config={},
        sink=lambda name, table: published.__setitem__(name, table),
        quarantine_config={
            "enabled": True,
            "output_path": str(tmp_path / "seq-q.jsonl"),
            "triggers": ["mask_error", "format_error"],
        },
        **kw,
    )
    return published["t"]


ROUTES = pytest.mark.parametrize("route", [_whole_frame, _sequential], ids=["whole", "sequential"])


def _code_set(tmp_path: Path, name: str = "code") -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "code_set",
        "provider_config": {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{int_corpus(tmp_path)}",
            "mode": "mask",
        },
    }


@ROUTES
def test_code_set_string_column_where_every_cell_fails_stays_text(
    tmp_path: Path, route: _Route
) -> None:
    table = pa.table({"code": pa.array(["zzz", "yyy"], pa.string())})
    cfg, sources = mt.build_job(tmp_path, {"t": ([_code_set(tmp_path)], table)})
    out = route(tmp_path, cfg, sources)
    assert out.schema.field("code").type == pa.string()


@ROUTES
def test_code_set_over_an_integer_source_where_every_cell_fails_stays_text(
    tmp_path: Path, route: _Route
) -> None:
    table = pa.table({"code": pa.array([998, 999], pa.int64())})
    cfg, sources = mt.build_job(tmp_path, {"t": ([_code_set(tmp_path)], table)})
    assert route(tmp_path, cfg, sources).schema.field("code").type == pa.string()


@ROUTES
def test_string_label_bucketize_over_an_integer_source_where_every_cell_fails_stays_text(
    tmp_path: Path, route: _Route
) -> None:
    column = {
        "name": "n",
        "strategy": "bucketize",
        "provider_config": {"width": 10, "format": "range"},
    }
    table = pa.table({"n": pa.array([2**62, 2**62 + 1], pa.int64())})
    cfg, sources = mt.build_job(tmp_path, {"t": ([column], table)})
    assert route(tmp_path, cfg, sources).schema.field("n").type == pa.string()


@ROUTES
def test_a_gate_that_selects_only_failing_cells_keeps_the_column_text(
    tmp_path: Path, route: _Route
) -> None:
    cfg, sources = gated_job(tmp_path, [BIG, None, None], [1, 0, 0])
    assert route(tmp_path, cfg, sources).schema.field("code").type == pa.string()


@ROUTES
def test_an_unrelated_all_null_column_keeps_its_type(tmp_path: Path, route: _Route) -> None:
    table = pa.table(
        {
            "code": pa.array([998, 999], pa.int64()),
            "quiet": pa.array([None, None], pa.string()),
        }
    )
    cfg, sources = mt.build_job(
        tmp_path, {"t": ([_code_set(tmp_path), _code_set(tmp_path, "quiet")], table)}
    )
    out = route(tmp_path, cfg, sources)
    assert out.schema.field("code").type == pa.string()
    assert pa.types.is_null(out.schema.field("quiet").type)
