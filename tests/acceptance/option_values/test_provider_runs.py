"""Validation and a mask run agree about every provider, wherever a config can name one."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.errors import DecoyError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS
from decoy_engine.providers_v2 import get_default_registry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

SOURCE = pa.table(
    {
        "c": ["a1", "b2", "a1"],
        "d": ["x", "y", "x"],
        "j": ['{"v": "a1"}', '{"v": "b2"}', '{"v": "a1"}'],
    }
)
CITY = {"column": "d", "provider": "address_city"}
NAME = {"column": "c", "provider": "person_name"}
MARKER = "ZzMarker7731"


def _alone(provider: str) -> list[dict[str, Any]]:
    return [{"name": "c", "strategy": "faker", "provider": provider}]


def _nested(provider: str | None) -> list[dict[str, Any]]:
    child = {"target": "$.v", "strategy": "faker", "strategy_config": {}}
    entry = {"name": "j", "strategy": "nested", "namespace": "n", "provider_config": child}
    return [entry if provider is None else {**entry, "provider": provider}]


def _rule(provider: str) -> list[dict[str, Any]]:
    child = {"target": "$.v", "strategy": "faker", "strategy_config": {"provider": provider}}
    options = {"rules": [child]}
    return [{"name": "j", "strategy": "nested", "namespace": "n", "provider_config": options}]


def _group(first: dict[str, Any], second: dict[str, Any], **entry: Any) -> list[dict[str, Any]]:
    shared = {"strategy": "faker", "provider": "composite_custom", "namespace": "n", **entry}
    return [
        {"name": name, **shared, "coherent_with": [other], "provider_config": options}
        for name, other, options in (("c", "d", first), ("d", "c", second))
    ]


def _items(*items: Any) -> list[dict[str, Any]]:
    return _group({"bundle": list(items)}, {"bundle": list(items)})


def _bundle(provider: str) -> list[dict[str, Any]]:
    return _items({"column": "c", "provider": provider}, CITY)


def _job(folder: Path, columns: list[dict[str, Any]], source: pa.Table = SOURCE) -> dict[str, Any]:
    pq.write_table(source, folder / "t.parquet")
    masked = {column["name"] for column in columns}
    kept = [{"name": n, "strategy": "passthrough"} for n in source.column_names if n not in masked]
    file = {"type": "file", "format": "parquet"}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {**file, "path": str(folder / "t.parquet")}},
        "targets": {"t": {**file, "path": str(folder / "out.parquet")}},
        "tables": [{"name": "t", "columns": [*columns, *kept]}],
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _judged(config: dict[str, Any]) -> str | None:
    try:
        run_config_only_checks(config)
    except PlanCompileError as exc:
        assert MARKER not in f"{exc}{exc!r}"
        return str(exc.code)
    return None


def _run(config: dict[str, Any], source: pa.Table = SOURCE) -> pa.Table:
    return run_pipeline(
        config, {"t": source}, engine_version="0.0.0-test", key_provider=THROWAWAY_KEY_PROVIDER
    ).outputs["t"]


def _ran(config: dict[str, Any]) -> str | None:
    try:
        _run(config)
    except DecoyError as exc:
        return str(getattr(exc, "code", type(exc).__name__))
    return None


@pytest.mark.parametrize("place", [_alone, _nested, _rule, _bundle])
@pytest.mark.parametrize("provider", sorted(get_default_registry().known_providers()))
def test_validation_and_a_mask_run_agree(tmp_path: Path, provider: str, place: Any) -> None:
    config = _job(tmp_path, place(provider))
    assert _judged(config) == _ran(config)


@pytest.mark.parametrize(
    ("items", "code"),
    [
        ([{"column": "c", "provider": MARKER}, CITY], "unknown_provider"),
        ([{"column": "c"}, CITY], "composite_custom_bundle_item_missing_keys"),
        ([{"column": "c", "provider": 5}, CITY], "composite_custom_bundle_item_shape"),
        ([MARKER, CITY], "composite_output_column_missing"),
        ([NAME, {**NAME, "column": "c"}, CITY], "composite_custom_duplicate_columns"),
        (
            [{"column": n, "provider": "address_city"} for n in ("c", "d", "e", "f", "g")],
            "composite_custom_bundle_size",
        ),
        ([{**NAME, "provider": "composite_person"}, CITY], "composite_custom_no_nesting"),
        ([{**NAME, "provider": "uuid"}, CITY], "non_poolable_provider_with_pool_backend"),
    ],
    ids=str,
)
def test_a_wrong_bundle_item_is_refused_before_a_run(
    tmp_path: Path, items: list[Any], code: str
) -> None:
    config = _job(tmp_path, _items(*items))
    assert (_judged(config), _ran(config)) == (code, code)


@pytest.mark.parametrize("strategy", sorted(SCALAR_HANDLERS))
def test_a_bundle_is_judged_whatever_strategy_its_columns_name(
    tmp_path: Path, strategy: str
) -> None:
    """A composite runs from its provider. A strategy whose own rules refuse the column gives its
    own reason first, so the reasons are compared only for a strategy that can carry one."""

    def job(provider: str) -> dict[str, Any]:
        return _job(tmp_path, [{**c, "strategy": strategy} for c in _bundle(provider)])

    carries = _ran(job("address_city")) is None
    assert carries or strategy not in ("faker", "passthrough", "hash", "redact")
    assert not carries or _judged(job("address_city")) is None
    for provider in ("uuid", "composite_person", MARKER):
        judged, ran = _judged(job(provider)), _ran(job(provider))
        assert judged is not None and ran is not None
        assert not carries or judged == ran


def test_a_nested_faker_without_a_provider_is_refused_before_a_run(tmp_path: Path) -> None:
    config = _job(tmp_path, _nested(None))
    code = "nested_rule_faker_provider_missing"
    assert (_judged(config), _ran(config)) == (code, code)


@pytest.mark.parametrize("place", [_nested, _rule])
def test_a_nested_date_is_written_as_a_date_column_writes_it_in_a_csv(
    tmp_path: Path, place: Any
) -> None:
    cells = _run(_job(tmp_path, place("person_dob"))).column("j").to_pylist()
    texts = [json.loads(cell)["v"] for cell in cells]
    drawn = pa.table({"dob": [date.fromisoformat(text) for text in texts]})
    options = pa_csv.WriteOptions(include_header=False, quoting_style="none")
    pa_csv.write_csv(drawn, tmp_path / "dates.csv", options)
    assert (tmp_path / "dates.csv").read_text().split() == texts
    assert texts[0] == texts[2] != texts[1]


def test_a_bundle_draws_with_the_registry_of_the_run(tmp_path: Path) -> None:
    default = get_default_registry()
    caps = default.get_capabilities("address_city")
    registry = default.override("synthetic_mrn", default.get_adapter("address_city"), caps)
    config = _job(tmp_path, _bundle("synthetic_mrn"))
    run_config_only_checks(config, registry=registry)
    with pytest.raises(PlanCompileError):
        run_config_only_checks(config)


_SETTING = re.compile(r"(provider|charset|checksum|code_set): (\w+)")


def _advised(text: str) -> dict[str, Any]:
    """The column entry that a `use ...` sentence of the scan describes."""
    advice = re.search(r"\buse (faker|fpe|code_set)\b([^.]*)", text)
    assert advice is not None, "the advice names no strategy"
    settings = dict(_SETTING.findall(advice[2]))
    entry: dict[str, Any] = {"name": "c", "strategy": advice[1]}
    if "namespace" in advice[2]:
        entry["namespace"] = "n"
    if "provider" in settings:
        entry["provider"] = settings.pop("provider")
    return {**entry, "provider_config": settings}


ADVICE = {
    name: found.starter.review
    for name, found in DETECTOR_DESCRIPTORS.items()
    if found.starter is not None and re.search(r"\b[Uu]se ", found.starter.review)
}


def test_the_scan_gives_advice() -> None:
    assert {"ssn", "mrn", "npi", "iban", "ndc", "icd10"} <= set(ADVICE)


@pytest.mark.parametrize("detector", sorted(ADVICE))
def test_the_advice_of_a_scan_is_a_rule_that_validation_accepts(
    tmp_path: Path, detector: str
) -> None:
    assert _judged(_job(tmp_path, [_advised(ADVICE[detector])])) is None
