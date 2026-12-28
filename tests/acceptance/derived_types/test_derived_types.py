"""A `derived` expression that compares text with a number is refused before anything is published.

Such a comparison is never equal, so the column would take the same branch on every row.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, run_config_only_checks
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.when_types._job import ROUTES, Sink, facts, job, number_ids, run, table_of
from tests.unit.generation.stream._held_support import run as run_streamed

QUOTE, UNQUOTE = "Put the number in double quotes", "Remove the quotes"
NUMBERS, TEXT = number_ids(), pa.table({"k": ["7", "14", "700", "9"], "z": list("abcd")})
# A masked driver: only the run knows its type. A hashed number is text.
REDACTED = {"k": {"strategy": "redact"}}
HASHED = {"k": {"strategy": "hash", "namespace": "ids"}}


def derived(
    folder: Path,
    table: pa.Table,
    expression: str,
    *,
    fmt: str = "parquet",
    rules: dict[str, dict[str, Any]] | None = None,
    edge: bool = False,
    **options: Any,
) -> dict[str, Any]:
    """Table `t`: `z` is derived from `expression`; `rules` change the other columns."""
    config = job(folder, fmt, table, "", declared=rules, edge=edge)
    entry = next(t for t in config["tables"] if t["name"] == "t")
    z = next(c for c in entry["columns"] if c["name"] == "z")
    z.pop("when", None)
    z.update(strategy="derived", provider_config={"expression": expression, **options})
    return PipelineConfig.model_validate(config).model_dump()


def generated(expression: str, driver: dict[str, Any]) -> dict[str, Any]:
    columns = [{"name": "k", **driver}, {"name": "z", "type": "derived", "expression": expression}]
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "tables": [{"name": "g", "row_count": 4, "generate_columns": columns}],
    }


def generate(config: dict[str, Any], **kwargs: Any) -> list[Any]:
    out = run_pipeline(
        config, {}, engine_version="d", key_provider=THROWAWAY_KEY_PROVIDER, **kwargs
    )
    return out.outputs["g"]["z"].to_pylist()


def refused(call: Any, edit: str, table: str = "t") -> None:
    with pytest.raises(PlanCompileError) as caught:
        call()
    error = caught.value
    place = "columns.z.provider_config" if table == "t" else "generate_columns.z"
    assert error.code == "expression_literal_type_mismatch"
    assert error.path == f"tables.{table}.{place}.expression"
    assert error.reference == "k"  # type: ignore[attr-defined]
    assert edit in str(error) and "7" not in str(error) and "14" not in str(error)
    assert error.__cause__ is None and error.__context__ is None


@pytest.mark.parametrize(
    "expression",
    [
        *(f"k {op} 7" for op in ("==", "!=", "<", "<=", ">", ">=")),
        "7 == k",
        "k == -7",
        "(k) in [(7.5), 14]",
        'k in ["7", 14]',
        "not (k == 7)",
        "False or k == 7",
        '"a" if k == 7 else "b"',
        'if(k == 7, "a", "b")',
        "case_when(False, 1, k == 7, 2, 3)",
        'concat(k == 7, "x")',
        "k == k == 7",
    ],
)
def test_the_run_refuses_text_with_a_number(expression: str, tmp_path: Path) -> None:
    config = derived(tmp_path, NUMBERS, expression, rules=REDACTED)
    run_config_only_checks(config, sources=facts(config))  # a masked driver: not known yet
    refused(lambda: run(config, "full_frame"), QUOTE)


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_stops_before_any_output(route: str, tmp_path: Path) -> None:
    """The chunk entries take no `derived` column, and out-of-core falls back to these."""
    config = derived(tmp_path, NUMBERS, "k == 7", rules=REDACTED, edge=route == "sequential")
    sink = Sink()
    refused(lambda: run(config, route, sink=sink), QUOTE)
    assert "t" not in sink.written and sink.commits == 0


def test_the_type_is_that_of_the_masked_value(tmp_path: Path) -> None:
    refused(lambda: run(derived(tmp_path, NUMBERS, "k == 7", rules=HASHED), "full_frame"), QUOTE)
    fine = derived(tmp_path, NUMBERS, 'k != "7"', rules=HASHED)
    assert run(fine, "full_frame").outputs["t"]["z"].to_pylist() == [True] * 4
    empty = pa.table({"k": pa.array([None] * 2, pa.string()), "z": ["a", "b"]})
    config = derived(tmp_path, empty, 'k == "x"', rules=HASHED)  # only nulls decide nothing
    assert run(config, "full_frame").outputs["t"]["z"].to_pylist() == [None, None]


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
@pytest.mark.parametrize(
    "expression",
    ["k == 7", "k in [7, 14]"],
)
def test_validation_refuses_an_unmasked_text_driver(
    fmt: str, expression: str, tmp_path: Path
) -> None:
    config = derived(tmp_path, TEXT, expression, fmt=fmt)
    refused(lambda: run_config_only_checks(config, sources=facts(config)), QUOTE)


@pytest.mark.parametrize(
    "expression",
    ['k == "7"', '"7" == k', 'k != "7"', 'k < "7"', 'k in [7, "14"]', 'k == ""'],
)
def test_a_number_with_quoted_text_is_refused(expression: str, tmp_path: Path) -> None:
    decimals = table_of(pa.array([Decimal(7)] * 4, pa.decimal128(12, 2)))
    for table in (decimals, NUMBERS):
        config = derived(tmp_path, table, expression)
        schemas = facts(config)
        refused(partial(run_config_only_checks, config, sources=schemas), UNQUOTE)
    profile = profile_source(config, seed=7)
    refused(
        lambda: compile_plan(config, profile, decoy_engine_version="x", sources=NO_SOURCES), UNQUOTE
    )


DAYS = table_of(pa.array([dt.date(2024, 1, d) for d in (1, 2, 3, 4)], pa.date32()))


@pytest.mark.parametrize(
    ("table", "expression", "options"),
    [
        (TEXT, 'k in ["7", "14"]', {}),
        (NUMBERS, "k >= 14", {}),
        (NUMBERS, "k + 1 == 8", {}),
        (NUMBERS, "k == True", {}),
        (table_of(pa.array([True] * 4)), "k == 1", {}),
        (NUMBERS, 'k == ""', {"null_propagation": "sentinel"}),
        (NUMBERS, 'k in [""]', {"null_propagation": "sentinel"}),
        (TEXT, "k != 0", {"null_propagation": "default"}),
    ],
)
def test_what_still_runs(
    table: pa.Table, expression: str, options: dict[str, str], tmp_path: Path
) -> None:
    config = derived(tmp_path, table, expression, **options)
    run_config_only_checks(config, sources=facts(config))
    run(config, "full_frame")


@pytest.mark.parametrize(
    ("table", "expression", "edit"),
    [
        (TEXT, "k == True", "Write the word in double quotes"),
        (TEXT, "k == None", "matches no value"),
        (table_of(pa.array([True] * 4)), 'k == "7"', "Write True or False"),
        (DAYS, 'k == "2024-01-02"', "which it cannot do"),
    ],
)
def test_the_other_types_are_judged_as_when_does(
    table: pa.Table, expression: str, edit: str, tmp_path: Path
) -> None:
    config = derived(tmp_path, table, expression)
    refused(lambda: run_config_only_checks(config, sources=facts(config)), edit)
    masked = derived(tmp_path, table, expression, rules={"k": {"strategy": "passthrough"}})
    refused(lambda: run(masked, "full_frame"), edit)


@pytest.mark.parametrize(
    ("table", "expression", "mode", "edit"),
    [
        (NUMBERS, 'k == "7"', "default", UNQUOTE),
        (NUMBERS, 'k > ""', "sentinel", UNQUOTE),
        (TEXT, "k == 0", "sentinel", QUOTE),
    ],
)
def test_only_the_blank_test_of_a_null_mode_is_exempt(
    table: pa.Table, expression: str, mode: str, edit: str, tmp_path: Path
) -> None:
    config = derived(tmp_path, table, expression, null_propagation=mode)
    refused(lambda: run(config, "full_frame"), edit)


def test_validation_leaves_a_masked_driver_to_the_run(tmp_path: Path) -> None:
    for rules in (REDACTED, {"k": {**REDACTED["k"], "when": 'z == "none"'}}):
        config = derived(tmp_path, NUMBERS, "k == 7", rules=rules)
        run_config_only_checks(config, sources=facts(config))


@pytest.mark.parametrize(
    ("driver", "expression", "edit"),
    [
        ({"type": "categorical", "categories": ["a", "b"]}, "k == 7", QUOTE),
        ({"type": "categorical", "categories": [1, 2]}, 'k == "1"', UNQUOTE),
        ({"type": "constant", "value": 7}, 'k == "7"', UNQUOTE),
    ],
)
def test_validation_refuses_a_declared_generated_driver(
    driver: dict[str, Any], expression: str, edit: str
) -> None:
    refused(lambda: run_config_only_checks(generated(expression, driver)), edit, "g")


@pytest.mark.parametrize(
    ("driver", "expression", "edit"),
    [
        ({"type": "sequence", "prefix": "A"}, "k == 7", QUOTE),
        ({"type": "faker", "faker_type": "word"}, "k in [7]", QUOTE),
        ({"type": "derived", "expression": "3 + 4"}, 'k == "7"', UNQUOTE),
    ],
)
def test_a_generate_run_refuses(driver: dict[str, Any], expression: str, edit: str) -> None:
    config = generated(expression, driver)
    run_config_only_checks(config)  # none of these declares its type
    sink = Sink()
    refused(lambda: generate(config, sink=sink), edit, "g")
    assert sink.written == [] and sink.commits == 0


def test_the_streamed_generate_route_publishes_nothing(tmp_path: Path) -> None:
    """The column runs by its whole-table function after its siblings have streamed."""
    config = generated("k == 7", {"type": "sequence", "prefix": "A"})
    refused(lambda: run_streamed(config, sink_dir=tmp_path), QUOTE, "g")
    assert not list(tmp_path.glob("*.parquet"))


@pytest.mark.parametrize("expression", ["k == 2", 'k == "2"'])
def test_a_plain_sequence_keeps_what_works(expression: str) -> None:
    """Numeric typing makes it a number or text to suit the expression."""
    config = generated(expression, {"type": "sequence"})
    run_config_only_checks(config)
    assert generate(config) == [False, True, False, False]
