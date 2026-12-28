"""The pre-run check against what a real run writes, per detected kind (PRE-RUN-CHECK).

One property over pipelines with one mask table (and, for one case, a generated parent): an
output column the check does not name holds no source value of a detected kind. A value counts
when it appears anywhere in a cell, so free text and nested documents are read too.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.verification import check_unmasked_columns

_SSNS = [f"{501 + i}-22-{3000 + i}" for i in range(30)]
_PLAIN = [f"row {i}" for i in range(30)]
# A derived copy reads a number: pandas eval does no arithmetic on text.
# None sits on a bucket bound, where a bucket label would equal the number.
_NUMBERS = [501_223_001 + i for i in range(30)]


def _rule(name: str, strategy: str = "passthrough", /, **options: Any) -> dict[str, Any]:
    rule: dict[str, Any] = {"name": name, "strategy": strategy}
    if strategy in ("hash", "shuffle", "faker", "fpe", "nested"):
        rule["namespace"] = "ids"
    if options:
        rule["provider_config"] = options
    return rule


def _text(strategy: str, **options: Any) -> tuple[dict[str, list[str]], dict[str, Any]]:
    data = {"ssn": [f"id {v} seen" for v in _SSNS]}
    return data, {"columns": [_rule("ssn", strategy, **options)]}


def _column(strategy: str, **options: Any) -> tuple[dict[str, list[str]], dict[str, Any]]:
    return {"ssn": _SSNS}, {"columns": [_rule("ssn", strategy, **options)]}


def _numbers(strategy: str, **options: Any) -> tuple[dict[str, list[Any]], dict[str, Any]]:
    return {"ssn": _NUMBERS}, {"columns": [_rule("ssn", strategy, **options)]}


def _nested(**options: Any) -> tuple[dict[str, list[str]], dict[str, Any]]:
    data = {"doc": [f'{{"a": "{v}", "b": "{v}"}}' for v in _SSNS]}
    return data, {"columns": [_rule("doc", "nested", **options)]}


def _derived(*then: dict[str, Any], copy: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    transforms = [{"op": "derive", "column": "copy", "expression": "ssn + 0"}, *then]
    drops = any(op["op"] == "drop_column" for op in then)
    columns = [copy, _rule("note"), *([] if drops else [_rule("ssn", "redact")])]
    return {"ssn": _NUMBERS, "note": _PLAIN}, {"columns": columns, "transforms": transforms}


_DROP = {"op": "drop_column", "columns": ["ssn"]}

_CASES: dict[str, tuple[dict[str, list[str]], dict[str, Any]]] = {
    "text_redact of another kind": _text("text_redact", detectors=["email"]),
    "text_redact of the kind": _text("text_redact", detectors=["ssn"]),
    "text_redact of every kind": _text("text_redact"),
    "text_mask, unmatched kept, another kind": _text(
        "text_mask", detectors=["email"], unmatched_span_policy="passthrough"
    ),
    "text_mask, unmatched kept, the kind": _text(
        "text_mask", detectors=["ssn"], unmatched_span_policy="passthrough"
    ),
    "text_mask, the kind passed through": _text(
        "text_mask", per_detector_strategy={"ssn": "passthrough"}
    ),
    "text_mask, unmatched redacted": _text("text_mask", detectors=["email"]),
    "nested with a second path": _nested(target="$.a", strategy="hash"),
    "shuffle": _column("shuffle"),
    "fpe over letters only": _text("fpe", charset="alpha"),
    "fpe over digits": _column("fpe", charset="digits"),
    "hash": _column("hash"),
    "redact": _column("redact"),
    "truncate": _column("truncate", length=3),
    "truncate longer than the value": _column("truncate", length=20),
    "truncate from the end, longer than the value": _column("truncate", length=20, from_end=True),
    "bucketize of width 1": _numbers("bucketize", width=1),
    "bucketize of a wide bucket": _numbers("bucketize", width=1000),
    "derived copy, original dropped": _derived(_DROP, copy=_rule("copy")),
    "derived copy, original masked": _derived(copy=_rule("copy")),
    "derived copy, masked itself": _derived(_DROP, copy=_rule("copy", "redact")),
}


def _run_and_check(data: dict[str, list[str]], table: dict[str, Any], **extra: Any) -> None:
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 7, "unconfigured_column_policy": "warn"},
            # Never read or written: the run takes resident tables and returns them.
            "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "in"}},
            "targets": {"t": {"type": "file", "format": "csv", "path": "out"}},
            "tables": [{"name": "t", **table}, *extra.pop("tables", [])],
            **extra,
        }
    ).model_dump()
    del config["sources"]
    outputs = run_pipeline(config, sources={"t": pa.table(data)}, engine_version="test").outputs
    secrets = [str(v) for v in [*_SSNS, *_NUMBERS]]

    def holds(values: list[Any]) -> bool:
        return any(s in str(v) for s in secrets for v in values)

    core = {
        "tables": [
            {
                "name": "t",
                "fields": [
                    {
                        "name": name,
                        "pii_candidate": holds(values),
                        "detector_hits": ["ssn"],
                        "model_hits": [],
                    }
                    for name, values in data.items()
                ],
            }
        ]
    }
    named = {f.column for f in check_unmasked_columns(config, core).findings if f.table == "t"}
    for column in outputs["t"].column_names:
        if column in named:
            continue
        assert not holds(outputs["t"].column(column).to_pylist()), f"{column} is not named"


@pytest.mark.parametrize("case", list(_CASES))
def test_a_column_that_is_not_named_holds_no_detected_value(case: str) -> None:
    _run_and_check(*_CASES[case])


def test_a_key_of_a_generated_parent_keeps_its_own_value() -> None:
    parent = {
        "name": "people",
        "row_count": len(_SSNS),
        "generate_columns": [
            {"name": "id", "type": "categorical", "categories": _SSNS, "unique": True}
        ],
    }
    edge = {
        "parent": {"table": "people", "columns": ["id"]},
        "children": [{"table": "t", "columns": ["owner"]}],
        "orphan_policy": "fail",
        "namespace": "ids",
    }
    _run_and_check(
        {"owner": _SSNS},
        {"columns": [_rule("owner")]},
        tables=[parent],
        relationships=[edge],
    )
