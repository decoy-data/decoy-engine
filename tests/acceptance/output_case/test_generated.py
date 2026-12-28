"""`letter_case` on a generated `faker` column: the same draw, cased, on every generation route."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.letter_case import LETTER_CASES, apply_letter_case
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import ParquetTransactionalSink, run_pipeline
from decoy_engine.generation._bounds import faker_payload_bound
from decoy_engine.generation._plan_entry import generate_tables_streamed
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.synthesize import generate_tables
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan.checks._letter_case import check_letter_case
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit._dps_helpers import empty_profile
from tests.unit.generation.kinds._support import cfg, table

_ROWS = 60


def _faker(name: str, faker_type: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": "faker", "faker_type": faker_type, **extra}


def _job(columns: list[dict[str, Any]], rows: int = _ROWS) -> dict[str, Any]:
    return cfg([table("t", rows, columns)])


def _plan(config: dict[str, Any]) -> Any:
    return compile_plan(config, empty_profile(), decoy_engine_version="test", sources=NO_SOURCES)


def _generate(config: dict[str, Any], **kwargs: Any) -> dict[str, list[Any]]:
    return generate_tables(_plan(config), **kwargs)["t"].to_pydict()


def _streamed(config: dict[str, Any], folder: Path, batch_rows: int) -> dict[str, list[Any]]:
    sink = ParquetTransactionalSink(folder)
    result = generate_tables_streamed(_plan(config), sink=sink, batch_rows=batch_rows)
    assert result.mode == "streamed"
    return pq.read_table(folder / "t.parquet").to_pydict()


# Pooled, per row, and per row because `unique` opts out of the pool.
_SHAPES: dict[str, dict[str, Any]] = {
    "pooled": {},
    "per_row": {"pooled": False},
    "unique": {"unique": True},
}


def _columns(word: str | None) -> list[dict[str, Any]]:
    extra = {} if word is None else {"letter_case": word}
    return [
        _faker(f"{shape}_{kind}", kind, **options, **extra)
        for shape, options in _SHAPES.items()
        for kind in ("city", "street_address")
    ]


@pytest.mark.parametrize("word", LETTER_CASES)
def test_the_generated_text_is_the_cased_plain_text(word: str, tmp_path: Path) -> None:
    plain = _generate(_job(_columns(None)))
    expected = {n: [apply_letter_case(v, word) for v in values] for n, values in plain.items()}
    assert expected != plain or word == "title"
    assert _generate(_job(_columns(word))) == expected
    for batch in (7, 25):
        assert _streamed(_job(_columns(word)), tmp_path / str(batch), batch) == expected


def test_the_route_that_draws_whole_columns_cases_them_too() -> None:
    # A `formula` column keeps the table off the batched route.
    formula = {"name": "f", "type": "formula", "formula": "1"}
    plain = _generate(_job([*_columns(None), formula]))
    cased = _generate(_job([*_columns("upper"), formula]))
    plain.pop("f"), cased.pop("f")
    assert cased == {n: [v.upper() for v in values] for n, values in plain.items()}


def _merging(_: Any) -> dict[str, Any]:
    return {"first_name": lambda fake: fake.random_element(("Ali", "ALI", "ali", "Bo"))}


def test_unique_counts_the_cased_text() -> None:
    column = _faker("x", "first_name", unique=True, letter_case="upper")
    drawn = _generate(_job([column], 2), provider_snapshot=_merging(None))
    assert sorted(drawn["x"]) == ["ALI", "BO"]
    with pytest.raises(GenerationError) as caught:
        _generate(_job([column], 3), provider_snapshot=_merging(None))
    assert caught.value.code == "uniqueness_impossible"


def test_a_reference_child_holds_the_cased_keys() -> None:
    parent = table("p", 20, [_faker("k", "last_name", unique=True, letter_case="upper")])
    child = table(
        "c",
        40,
        [{"name": "k", "type": "reference", "reference_table": "p", "reference_column": "k"}],
    )
    out = generate_tables(_plan(cfg([parent, child])))
    keys = out["p"]["k"].to_pylist()
    assert keys == [k.upper() for k in keys]
    assert set(out["c"]["k"].to_pylist()) <= set(keys)


@pytest.mark.parametrize("options", [{}, {"pooled": False}, {"unique": True}])
def test_a_value_that_is_not_text_is_refused(options: dict[str, Any]) -> None:
    number = {"city": lambda fake: fake.random_int(10**6, 10**7)}
    column = _faker("x", "city", letter_case="lower", **options)
    with pytest.raises(GenerationError) as caught:
        _generate(_job([column], 4), provider_snapshot=number)
    assert caught.value.code == reasons.runtime.LETTER_CASE_REQUIRES_TEXT
    assert not any(c.isdigit() for c in str(caught.value))


_UNSUPPORTED = reasons.plan.LETTER_CASE_UNSUPPORTED
_INVALID = reasons.plan.LETTER_CASE_INVALID
_REFUSED = [
    (_faker("x", "ssn", letter_case="upper"), _UNSUPPORTED),
    (_faker("x", "uuid4", letter_case="upper"), _UNSUPPORTED),
    (_faker("x", "no_such_type", letter_case="upper"), _UNSUPPORTED),
    (_faker("x", "city", letter_case="Upper-secret"), _INVALID),
    (_faker("x", "city", letter_case=["upper"]), _INVALID),
]


@pytest.mark.parametrize(("column", "code"), _REFUSED)
def test_a_setting_without_a_meaning_is_refused_before_a_run(
    column: dict[str, Any], code: str
) -> None:
    config = PipelineConfig.model_validate(_job([column])).model_dump()
    for entry in (
        lambda: run_config_only_checks(config),
        lambda: _plan(config),
        lambda: run_pipeline(config, {}, engine_version="x", key_provider=THROWAWAY_KEY_PROVIDER),
    ):
        with pytest.raises(PlanCompileError) as caught:
            entry()
        assert caught.value.code == code
        assert caught.value.path == "tables.t.generate_columns.x.letter_case"
        assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "column",
    [
        {"name": "x", "type": "categorical", "categories": ["a"], "letter_case": "upper"},
        {"name": "x", "type": "sequence", "start": 1, "letter_case": "upper"},
        {"name": "x", "type": "provider", "provider": "person_name", "letter_case": "upper"},
        _faker("x", "city", letter_case=None),
    ],
)
def test_other_generators_and_null_are_refused_at_config(column: dict[str, Any]) -> None:
    with pytest.raises((ValidationError, PipelineValidationError)):
        PipelineConfig.model_validate(_job([column]))


def test_the_plan_refuses_the_key_on_another_generator_of_an_unparsed_config() -> None:
    column = {"name": "x", "type": "categorical", "categories": ["a"], "letter_case": "upper"}
    with pytest.raises(PlanCompileError) as caught:
        _plan(_job([column]))
    assert caught.value.code == _UNSUPPORTED


# Captured at 50cc7be4.
_PLAIN_DIGESTS = {"p": "4d564191492c113987e6", "c": "adbfbda782a21d89dadd"}


@pytest.mark.parametrize("extra", [[], [{"name": "f", "type": "formula", "formula": "1"}]])
def test_without_the_option_generated_values_are_unchanged(extra: list[dict[str, Any]]) -> None:
    columns = [
        _faker("pooled", "city"),
        _faker("per_row", "street_address", pooled=False),
        _faker("unique", "last_name", unique=True),
        _faker("job", "job", null_probability=0.3),
    ]
    reference = {"name": "k", "type": "reference", "reference_table": "p"}
    child = table("c", 40, [{**reference, "reference_column": "unique"}])
    out = generate_tables(_plan(cfg([table("p", 60, [*columns, *extra]), child])))
    for name, digest in _PLAIN_DIGESTS.items():
        values = out[name].to_pydict()
        values.pop("f", None)
        assert hashlib.sha256(json.dumps(values).encode()).hexdigest()[:20] == digest


def test_the_byte_cap_covers_the_growth_of_a_cased_value() -> None:
    column = _faker("x", "city")
    plain = faker_payload_bound(column)
    assert plain is not None
    assert faker_payload_bound({**column, "letter_case": "upper"}) == 3 * plain
    worst = "\u03b0" * 100
    assert len(apply_letter_case(worst, "upper").encode()) == 3 * len(worst.encode())


@pytest.mark.parametrize(("word", "accepted"), [("upper", True), ("lower", False)])
def test_a_masked_child_of_a_generated_key_names_that_keys_word(word: str, accepted: bool) -> None:
    parent = table("p", 5, [_faker("k", "last_name", letter_case="upper")])
    child = {"name": "k", "strategy": "faker", "provider": "person_last_name"}
    child["provider_config"] = {"letter_case": word}
    link = {"table": "c", "columns": ["k"]}
    relationship = {"parent": {"table": "p", "columns": ["k"]}, "children": [link]}
    config = {
        "tables": [parent, {"name": "c", "columns": [child]}],
        "relationships": [{**relationship, "orphan_policy": "fail"}],
    }
    if accepted:
        check_letter_case(config)
        return
    with pytest.raises(PlanCompileError) as caught:
        check_letter_case(config)
    assert caught.value.code == reasons.plan.LETTER_CASE_RELATIONSHIP_DIFFERS
