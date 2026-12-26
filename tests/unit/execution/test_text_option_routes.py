"""The `text_redact` and `text_mask` option rule on every route cell.

An admitted config is applied on each cell. With the compile check switched off, a refused config
raises `runtime.text_option_invalid` from the resolver on each cell: a top-level column, a
`nested` child in both forms, and a `group_key` column grouped by a `text_redact` column.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.detection import ner
from decoy_engine.detection.detectors import Span
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies import _text_redact
from decoy_engine.execution.native import _operator_config_rejections, _operator_params
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.out_of_core import _mask_group_b, _text_redact_native
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.plan import _compile
from decoy_engine.plan.checks import _required_settings
from tests.native._chunked_entry_support import key_provider
from tests.unit.execution import _auto_chunk_support as support

SINGLE = ("full", "lane", "entry")
LINKED = ("sequential", "out_of_core", "auto", "full_frame")
TEXT = ["mail a@b.com now", "ssn 123-45-6789 ok", "clean", None] * 10


def _single(columns: list[dict], table: pa.Table, route: str, tmp: Path) -> list[Any]:
    """The first column of a one-table job."""
    name = columns[0]["name"]
    cfg = support.make_cfg(columns, path=support.write_source(table, tmp / "t.parquet"))
    if route == "entry":
        chunks = [table.slice(i, support.CHUNK) for i in range(0, table.num_rows, support.CHUNK)]
        out = run_mask_chunked(
            cfg,
            chunks,
            table=support.TABLE,
            engine_version=support.ENGINE_VERSION,
            key_provider=key_provider(),
        )
        return [v for chunk in out for v in chunk.column(name).to_pylist()]
    runner = support.run_full_frame if route == "full" else support.run_default
    run = runner(cfg, table, key_provider=key_provider(), tuning=RunTuning(probe_routing=False))
    assert ("chunked_route" in (run.quality_metrics or {})) is (route == "lane")
    return run.outputs[support.TABLE].column(name).to_pylist()


def _linked(column: dict, values: pa.Array, mode: str, tmp: Path) -> list[Any]:
    """The same column on the parent of a parent-and-child job."""
    keys = [f"k{i}" for i in range(len(values))]
    tables = {"P": pa.table({"c": values, "k": keys}), "C": pa.table({"k": ["k0", "k1", "k999"]})}
    for name, data in tables.items():
        pq.write_table(data, tmp / f"{name}.parquet")
    hashed = {"name": "k", "strategy": "hash", "namespace": "ns_k"}
    files = {
        kind: {
            t: {"type": "file", "format": "parquet", "path": str(tmp / f"{t}{kind}.parquet")}
            for t in tables
        }
        for kind in ("", ".out")
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": files[""],
        "targets": files[".out"],
        "tables": [
            {"name": "P", "columns": [{"name": "c", **column}, hashed]},
            {"name": "C", "columns": [hashed]},
        ],
        "relationships": [
            {
                "parent": {"table": "P", "columns": ["k"]},
                "children": [{"table": "C", "columns": ["k"]}],
                "orphan_policy": "preserve",
                "namespace": "ns_k",
            }
        ],
    }
    kwargs: dict[str, Any] = {} if mode == "auto" else {"execution_mode": mode}
    run = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        tables,
        engine_version="0.1.0",
        out_of_core_budget_bytes=1 << 30,
        key_provider=key_provider(),
        **kwargs,
    )
    return run.outputs["P"].column("c").to_pylist()


def _on_route(column: dict, values: list[Any], route: str, tmp: Path) -> list[Any]:
    cells = pa.array(values, pa.string())
    if route in SINGLE:
        table = pa.table({"c": cells, "o": list(range(len(values)))})
        return _single([{"name": "c", **column}, support.pass_col("o")], table, route, tmp)
    return _linked(column, cells, route, tmp)


@pytest.mark.parametrize(
    ("options", "email", "ssn"),
    [
        ({"token": "<X>", "detectors": ["email"]}, "mail <X> now", "ssn 123-45-6789 ok"),
        (
            {"label_token": True, "detectors": []},
            "mail [REDACTED:email] now",
            "ssn [REDACTED:ssn] ok",
        ),
    ],
    ids=["token-and-selection", "label-and-every-detector"],
)
@pytest.mark.parametrize("route", SINGLE + LINKED)
def test_admitted_options_are_applied_on_every_route(
    route: str, options: dict[str, Any], email: str, ssn: str, tmp_path: Path
) -> None:
    column = {"strategy": "text_redact", "provider_config": options}
    assert _on_route(column, TEXT, route, tmp_path) == [email, ssn, "clean", None] * 10


@pytest.mark.parametrize("route", SINGLE + LINKED)
def test_the_given_ner_model_and_entities_are_applied_on_every_route(
    route: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[tuple[str | None, list[str] | None]] = []

    def spans(texts: Any, *, model: str | None = None, entities: Any = None) -> list[list[Span]]:
        asked.append((model, entities))
        found = (Span("person_name", 0, 5, "Alice"), Span("location", 9, 14, "Paris"))
        return [[s for s in found if entities is None or s.detector_id in entities] for _ in texts]

    monkeypatch.setattr(ner, "ensure_ner_available", lambda model=None, surface=None: None)
    monkeypatch.setattr(ner, "iter_ner_spans_batch", spans)
    options = {"token": "<X>", "ner": {"model": "stub_model", "entities": ["location"]}}
    column = {"strategy": "text_redact", "provider_config": options}
    assert _on_route(column, ["Alice in Paris"] * 10, route, tmp_path) == ["Alice in <X>"] * 10
    assert asked
    assert all(call == ("stub_model", ["location"]) for call in asked)


@pytest.fixture
def check_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """No option check at compile, and NER reads as installed so a compile reaches the run."""
    monkeypatch.setattr(_required_settings, "check_text_options", lambda config: None)
    monkeypatch.setattr(_compile, "check_strategy_options", lambda config, bindings, registry: None)
    monkeypatch.setattr(ner, "ensure_ner_available", lambda model=None, surface=None: None)


def _raises_the_resolver_code(run: Any) -> None:
    with pytest.raises(StrategyError) as info:
        run()
    assert info.value.code == "text_option_invalid"


@pytest.mark.parametrize(
    ("strategy", "options"),
    [
        ("text_redact", {"token": 5}),
        ("text_redact", {"detectors": "email"}),
        ("text_redact", {"detectors": ["emial"]}),
        ("text_redact", {"tokn": "X"}),
        ("text_mask", {"ner_model": "m"}),
        ("text_mask", {"ner": {}}),
        ("text_mask", {"ner": "yes"}),
    ],
    ids=repr,
)
@pytest.mark.parametrize("route", SINGLE + LINKED)
def test_a_refused_column_raises_on_every_route_with_the_check_off(
    route: str, strategy: str, options: dict[str, Any], tmp_path: Path, check_off: None
) -> None:
    column = {"strategy": strategy, "namespace": "ns", "provider_config": options}
    _raises_the_resolver_code(lambda: _on_route(column, TEXT, route, tmp_path))


@pytest.mark.parametrize("form", ["single", "rules"])
@pytest.mark.parametrize(
    ("strategy", "options"),
    [
        ("text_redact", {"token": 5}),
        ("text_redact", {"detectors": ["emial"]}),
        ("text_redact", {"ner_model": "m"}),
        ("text_mask", {"ner": {}}),
        ("text_mask", {"ner_model": "m"}),
    ],
    ids=repr,
)
# `nested` is not chunk-safe, so the chunked entry is not one of its route cells.
@pytest.mark.parametrize("route", ["full", "lane", "sequential"])
def test_a_refused_nested_child_raises_with_the_check_off(
    route: str,
    strategy: str,
    options: dict[str, Any],
    form: str,
    tmp_path: Path,
    check_off: None,
) -> None:
    child = {"target": "$.note", "strategy": strategy, "strategy_config": options}
    column = {
        "strategy": "nested",
        "namespace": "ns",
        "provider_config": child if form == "single" else {"rules": [child]},
    }
    cells = [json.dumps({"note": "mail a@b.com now"})] * 20
    _raises_the_resolver_code(lambda: _on_route(column, cells, route, tmp_path))


@pytest.mark.parametrize(
    "options", [{"token": 5}, {"detectors": 123}, {"detectors": ["emial"]}], ids=repr
)
@pytest.mark.parametrize("route", SINGLE)
def test_a_group_key_over_a_refused_text_column_raises_with_the_check_off(
    route: str, options: dict[str, Any], tmp_path: Path, check_off: None
) -> None:
    columns = [
        {"name": "c", "strategy": "text_redact", "provider_config": options},
        {"name": "g", "strategy": "group_key", "provider_config": {"group_by": "c"}},
    ]
    table = pa.table({"c": pa.array(TEXT, pa.string()), "g": ["x"] * len(TEXT)})
    _raises_the_resolver_code(lambda: _single(columns, table, route, tmp_path))


# The full-frame cell does not ask for the sibling's type, so it is not one of these.
@pytest.mark.parametrize("route", ["lane", "entry"])
def test_the_group_key_sibling_type_raises_for_a_refused_text_column(
    route: str, tmp_path: Path, check_off: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every other resolver binding admits the config, so the sibling type is what raises."""
    for module in (
        _text_redact,
        _operator_config_rejections,
        _operator_params,
        _text_redact_native,
        _mask_group_b,
    ):
        monkeypatch.setattr(module, "checked_options", lambda cfg: ("[REDACTED]", False, None))
    columns = [
        {"name": "c", "strategy": "text_redact", "provider_config": {"token": 5}},
        {"name": "g", "strategy": "group_key", "provider_config": {"group_by": "c"}},
    ]
    table = pa.table({"c": pa.array(TEXT, pa.string()), "g": ["x"] * len(TEXT)})
    _raises_the_resolver_code(lambda: _single(columns, table, route, tmp_path))


def _redact_seed() -> ColumnSeed:
    return ColumnSeed(
        namespace=None,
        strategy="text_redact",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="bijective",
        deterministic=False,
    )


def test_the_out_of_core_output_type_of_a_text_redact_column() -> None:
    seed = _redact_seed()
    assert _mask_group_b.group_b_output_type(seed, {"token": "<X>"}, pa.int64()) == pa.string()
    _raises_the_resolver_code(
        lambda: _mask_group_b.group_b_output_type(seed, {"token": 5}, pa.string())
    )
