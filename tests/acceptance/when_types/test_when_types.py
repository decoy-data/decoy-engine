"""A `when:` that compares text with a number is refused before the run, on every entry and route.

Such a condition matches no row, so the values it should mask would stay as they are.
"""

from __future__ import annotations

import datetime as dt
import pickle
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import (
    ExecutionError,
    PlanCompileError,
    run_config_only_checks,
    run_mask_chunked,
    run_mask_pipeline_chunked,
)
from decoy_engine.contracts.column_shape import NO_SOURCES, SourceFacts
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests.acceptance.when_types._job import (
    IDS,
    ROUTES,
    SECRETS,
    STRICT_MODES,
    Sink,
    facts,
    job,
    masked_rows,
    number_ids,
    run,
    table_of,
    text_ids,
)
from tests.native._chunked_entry_support import ENGINE_VERSION, TABLE, key_provider, make_config

CODE = "when_literal_type_mismatch"
ALL_ROUTES = [*ROUTES, *STRICT_MODES]
# (source format, the table the file holds, a condition of two types)
TEXT_WITH_NUMBER = [
    "k == 7",
    "7 == k",
    "k != 7",
    "k < 7",
    "k <= 7",
    "k > 7",
    "k >= 7",
    "k == 7.5",
    "k in [7, 14]",
    "k in ['7', 14]",
    "k not in [7]",
    "not k == 7",
    "not (k in [7])",
    "z == 's0' and k == 7",
    "z == 's0' or k == 7",
    "source.k == 7",
    "`k` == 7",
    "source.`k` in [7]",
]
NUMBER_WITH_TEXT = [
    "k == '7'",
    "'7' == k",
    "k != '7'",
    "k < '7'",
    "k >= ''",
    "k in ['7', '14']",
    "k in [7, '14']",
    "k not in ['7']",
    "not k == '7'",
    "z == 's0' and k == '7'",
    "z == 's0' or k == '7'",
    "source.k == '7'",
    "`k` == '7'",
]


def _refused(
    call: Any, *, edit: str, when: str = "", reference: str | None = "k"
) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as caught:
        call()
    error = caught.value
    assert error.code == CODE
    assert error.path == "tables.t.columns.z.when"
    assert error.reference == reference  # type: ignore[attr-defined]
    assert edit in str(error)
    assert error.__cause__ is None and error.__context__ is None
    for part in ("7", "14", when):
        assert not part or part not in str(error)
    return error


PRICES = pa.array([Decimal(i) for i in IDS], pa.decimal128(12, 2))
QUOTE, UNQUOTE = "Put the number in quotes", "Remove the quotes"


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
@pytest.mark.parametrize("when", TEXT_WITH_NUMBER)
def test_validation_refuses_a_text_column_with_a_number(
    when: str, fmt: str, tmp_path: Path
) -> None:
    config = job(tmp_path, fmt, text_ids(), when)
    _refused(lambda: run_config_only_checks(config, sources=facts(config)), edit=QUOTE, when=when)


@pytest.mark.parametrize("when", NUMBER_WITH_TEXT)
def test_validation_refuses_a_number_column_with_quoted_text(when: str, tmp_path: Path) -> None:
    config = job(tmp_path, "parquet", number_ids(), when)
    _refused(lambda: run_config_only_checks(config, sources=facts(config)), edit=UNQUOTE, when=when)


def test_validation_needs_no_schema_for_a_csv_file(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", number_ids(), "k == 7")
    _refused(lambda: run_config_only_checks(config), edit=QUOTE)


def test_a_compile_with_a_profile_alone_refuses(tmp_path: Path) -> None:
    config = job(tmp_path, "parquet", number_ids(), "k == '7'")
    profile = profile_source(config, seed=7)
    _refused(
        lambda: compile_plan(config, profile, decoy_engine_version="x", sources=NO_SOURCES),
        edit=UNQUOTE,
    )


@pytest.mark.parametrize("route", ALL_ROUTES)
@pytest.mark.parametrize(
    ("fmt", "table", "when", "edit"),
    [
        ("csv", number_ids(), "k == 7", QUOTE),
        ("csv", number_ids(), "k in [7, 14]", QUOTE),
        ("csv", number_ids(), "not k != 7", QUOTE),
        ("parquet", text_ids(), "k == 7", QUOTE),
        ("parquet", number_ids(), "k == '7'", UNQUOTE),
        ("parquet", number_ids(), "k in ['7', '14']", UNQUOTE),
        ("parquet", number_ids(pa.float64()), "k == '7'", UNQUOTE),
        ("parquet", table_of(PRICES), "k == '7'", UNQUOTE),
    ],
)
def test_the_run_stops_before_any_output(
    route: str, fmt: str, table: pa.Table, when: str, edit: str, tmp_path: Path
) -> None:
    config = job(tmp_path, fmt, table, when, edge=route in ("sequential", "out_of_core"))
    _refused(lambda: run(config, route), edit=edit, when=when)
    sink = Sink()
    _refused(lambda: run(config, route, sink=sink), edit=edit, when=when)
    assert sink.written == [] and sink.commits == 0


@pytest.mark.parametrize("entry", [run_mask_pipeline_chunked, run_mask_chunked])
def test_the_chunk_entries_refuse_the_first_chunk(entry: Any) -> None:
    _refuse_chunks(entry, [number_ids()], delivered=0)


@pytest.mark.parametrize("entry", [run_mask_pipeline_chunked, run_mask_chunked])
def test_the_chunk_entries_judge_a_type_that_only_the_values_show(entry: Any) -> None:
    """No schema fact says what a dictionary column holds, so the values do."""
    encoded = table_of(pa.array(IDS, pa.int64()).dictionary_encode())
    _refuse_chunks(entry, [encoded], delivered=0)


def test_the_stream_is_refused_at_the_chunk_where_the_type_changes() -> None:
    """The entry yields each chunk as it is masked. `run_mask_chunked` refuses such a chunk
    already, because its schema changed."""
    _refuse_chunks(run_mask_pipeline_chunked, [text_ids(), number_ids()], delivered=1)


@pytest.mark.parametrize("cells", [[], [None, None]], ids=["no chunk", "all null"])
@pytest.mark.parametrize("entry", [run_mask_pipeline_chunked, run_mask_chunked])
def test_a_known_schema_decides_with_no_value_to_read(entry: Any, cells: list[None]) -> None:
    kind = pa.dictionary(pa.int32(), pa.int64())
    schema = pa.schema([("k", kind), ("z", pa.string())])
    chunk = pa.table({"k": pa.array(cells, kind), "z": pa.array(cells, pa.string())})
    if not cells and entry is run_mask_chunked:
        chunks = [chunk]  # this entry takes no schema, so an empty chunk carries it
    else:
        chunks = [chunk] if cells else []
    _refuse_chunks(entry, chunks, delivered=0, schema=schema)


@pytest.mark.parametrize("resident", [True, False])
def test_validation_reads_the_value_type_of_a_dictionary(tmp_path: Path, resident: bool) -> None:
    encoded = table_of(pa.array(IDS, pa.int64()).dictionary_encode())
    config = job(tmp_path, "parquet", encoded, "k == '7'")
    schemas = facts(config).schemas
    sources = SourceFacts(schemas, frozenset(schemas) if resident else frozenset())
    _refused(lambda: run_config_only_checks(config, sources=sources), edit=UNQUOTE)


def _refuse_chunks(
    entry: Any, chunks: list[pa.Table], *, delivered: int, schema: pa.Schema | None = None
) -> None:
    config = make_config(
        [
            {"name": "k", "strategy": "passthrough"},
            {"name": "z", "strategy": "redact", "when": "k == '7'"},
        ]
    )
    extra = (
        {"source_schema": schema or chunks[0].schema} if entry is run_mask_pipeline_chunked else {}
    )
    masked: list[list[str]] = []

    def consume() -> None:
        for out in entry(
            config,
            iter(chunks),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            **extra,
        ):
            masked.append(out["z"].to_pylist())

    _refused(consume, edit=UNQUOTE)
    assert masked == [["REDACTED", "s1", "s2", "s3"]] * delivered


# ---------------------------------------------------------------------------
# What stays allowed, with the rows it selects.
# ---------------------------------------------------------------------------

DAYS = pa.array([dt.datetime(2024, 1, d) for d in (1, 2, 3, 4)], pa.timestamp("us"))
FLAGS = pa.array([True, False, True, False])
TEXT_ALLOWED = [
    ("k == '7'", [0]),
    ("k in ['7', '14']", [0, 1]),
    ("k not in ['7']", [1, 2, 3]),
    ("k > '7'", [2, 3]),
    ("k > 'M'", []),
    ("k >= ''", [0, 1, 2, 3]),
    ("not k == '7'", [1, 2, 3]),
    ("k == '7' or z == 's3'", [0, 3]),
]
NUMBER_ALLOWED = [
    ("k == 7", [0]),
    ("k == 7.0", [0]),
    ("k in [7, 14]", [0, 1]),
    ("k >= 14", [1, 2]),
    ("k < 0 or k >= 0", [0, 1, 2, 3]),
    ("k == 7 or z == 's3'", [0, 3]),
]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("fmt", "table", "when", "rows"),
    [
        *(("csv", number_ids(), when, rows) for when, rows in TEXT_ALLOWED),
        *(("parquet", text_ids(), when, rows) for when, rows in TEXT_ALLOWED),
        *(("parquet", number_ids(), when, rows) for when, rows in NUMBER_ALLOWED),
        ("parquet", table_of(DAYS), "k == '2024-01-02'", [1]),
        ("parquet", table_of(DAYS), "k >= '2024-01-03'", [2, 3]),
        ("parquet", table_of(FLAGS), "k == True", [0, 2]),
        ("csv", table_of(DAYS), "k >= '2024-01-03'", [2, 3]),
    ],
)
def test_a_condition_of_one_kind_selects_its_rows(
    route: str, fmt: str, table: pa.Table, when: str, rows: list[int], tmp_path: Path
) -> None:
    config = job(tmp_path, fmt, table, when, edge=route == "sequential")
    run_config_only_checks(config, sources=facts(config))
    assert masked_rows(config, route) == rows


DATES = pa.array([dt.date(2024, 1, d) for d in (1, 2, 3, 4)], pa.date32())


@pytest.mark.parametrize(
    ("table", "when"),
    [
        (table_of(DATES), "k == '2024-01-02'"),
        (table_of(FLAGS), "k == 1"),
        (text_ids(), "k == True"),
        (number_ids(), "k == True"),
    ],
    ids=["date", "boolean column", "text with a boolean", "number with a boolean"],
)
def test_the_rule_judges_only_text_against_numbers(
    table: pa.Table, when: str, tmp_path: Path
) -> None:
    config = job(tmp_path, "parquet", table, when)
    run_config_only_checks(config, sources=facts(config))
    run(config, "full_frame")


# ---------------------------------------------------------------------------
# The type is that of the column the condition reads: after the declared cast and the transforms.
# ---------------------------------------------------------------------------

DECLARED = {
    "k": {
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
    }
}
DERIVE = [{"op": "derive", "column": "d", "expression": "abs(k)"}]


def test_a_declared_csv_number_is_a_number(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", number_ids(), "k >= 14", declared=DECLARED)
    run_config_only_checks(config)
    assert masked_rows(config, "full_frame") == [1, 2]
    config = job(tmp_path, "csv", number_ids(), "k == '7'", declared=DECLARED)
    _refused(lambda: run_config_only_checks(config), edit=UNQUOTE)
    _refused(lambda: run(config, "full_frame"), edit=UNQUOTE)


@pytest.mark.parametrize("route", ["default", "full_frame", "sequential"])
def test_a_derived_column_is_judged_when_its_values_are_there(route: str, tmp_path: Path) -> None:
    edge = route == "sequential"
    fine = job(tmp_path, "parquet", number_ids(), "d > 9", transforms=DERIVE, edge=edge)
    run_config_only_checks(fine, sources=facts(fine))
    assert masked_rows(fine, route) == [1, 2]
    wrong = job(tmp_path, "parquet", number_ids(), "d == '7'", transforms=DERIVE, edge=edge)
    run_config_only_checks(wrong, sources=facts(wrong))  # not known yet, and not guessed
    sink = Sink()
    _refused(lambda: run(wrong, route), edit=UNQUOTE, reference="d")
    _refused(lambda: run(wrong, route, sink=sink), edit=UNQUOTE, reference="d")
    assert "t" not in sink.written and sink.commits == 0


@pytest.mark.parametrize("route", ROUTES)
def test_a_file_without_a_value_is_judged_by_its_type(route: str, tmp_path: Path) -> None:
    empty = table_of(pa.array([None] * len(IDS), pa.int64()))
    edge = route == "sequential"
    config = job(tmp_path, "parquet", empty, "k == '7'", edge=edge)
    _refused(lambda: run(config, route), edit=UNQUOTE)
    assert masked_rows(job(tmp_path, "parquet", empty, "k == 7", edge=edge), route) == []


def test_the_caller_table_decides_over_the_file_format(tmp_path: Path) -> None:
    """A caller may pass numbers for a table that the config reads as CSV."""
    from decoy_engine.execution import run_pipeline

    config = job(tmp_path, "csv", number_ids(), "k == 7")
    out = run_pipeline(
        config, {"t": number_ids()}, engine_version="when-types", key_provider=key_provider()
    )
    assert out.outputs["t"]["z"].to_pylist() == ["REDACTED", "s1", "s2", "s3"]


def test_the_refusal_keeps_its_fields_through_pickle(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", number_ids(), "k == 7")
    error = _refused(lambda: run_config_only_checks(config), edit=QUOTE)
    copy = pickle.loads(pickle.dumps(error))  # noqa: S301
    assert (type(copy), copy.code, copy.path, copy.reference, str(copy)) == (
        type(error),
        CODE,
        error.path,
        "k",
        str(error),
    )


# ---------------------------------------------------------------------------
# What the check leaves to an older refusal, or to the call that knows the table.
# ---------------------------------------------------------------------------


def test_a_per_table_call_judges_only_the_table_it_masks() -> None:
    """The config calls `b` a CSV file, but its caller streams numbers."""
    b_columns = [
        {"name": "k", "strategy": "passthrough"},
        {"name": "z", "strategy": "redact"},
    ]
    config = make_config(
        [{"name": "z", "strategy": "redact"}], extra_tables=[{"name": "b", "columns": b_columns}]
    )
    config["tables"][1]["columns"][1]["when"] = "k == 7"

    def masked(table: str, data: pa.Table) -> list[Any]:
        chunks = run_mask_pipeline_chunked(
            config,
            iter([data]),
            table=table,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            source_schema=data.schema,
        )
        return [value for chunk in chunks for value in chunk["z"].to_pylist()]

    assert masked(TABLE, pa.table({"z": ["s0"]})) == ["REDACTED"]
    assert masked("b", number_ids()) == ["REDACTED", "s1", "s2", "s3"]


def test_a_column_that_a_rule_creates_keeps_its_older_refusal(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", pa.table({"g": ["a", "b"]}), "")
    config["tables"][0]["columns"] = [
        {"name": "g", "strategy": "redact", "when": "source.tgt == 7"},
        {"name": "tgt", "strategy": "derived", "provider_config": {"expression": "g"}},
    ]
    run_config_only_checks(config)
    with pytest.raises(ExecutionError) as caught:
        run(config, "full_frame")
    assert caught.value.code == "when_expression_error"


def test_an_older_refusal_of_the_same_column_comes_first(tmp_path: Path) -> None:
    config = job(tmp_path, "parquet", number_ids(), "")
    config["tables"][0]["columns"][0].update(strategy="redact", when="k == '7'")
    with pytest.raises(PlanCompileError) as caught:
        run(config, "full_frame")
    assert caught.value.code == "when_string_output_on_numeric_unsupported"


def test_a_name_that_is_not_safe_to_print_is_left_out(tmp_path: Path) -> None:
    table = text_ids().rename_columns(["unit/price", "z"])
    config = job(tmp_path, "csv", table, "`unit/price` == 7")
    error = _refused(lambda: run_config_only_checks(config), edit=QUOTE, reference=None)
    assert "price" not in str(error)


@pytest.mark.parametrize(
    ("when", "edit"), [("k == 7", None), ("k == '7'", UNQUOTE), ("z == 7", QUOTE)]
)
def test_a_fixed_width_column_has_the_type_of_its_layout(
    when: str, edit: str | None, tmp_path: Path
) -> None:
    config = job(tmp_path, "csv", number_ids(), when)
    path = tmp_path / "t.txt"
    path.write_text("".join(f"{k:>3}{z}\n" for k, z in zip(IDS, SECRETS, strict=True)))
    config["sources"]["t"] = {
        "type": "file",
        "format": "fixed_width",
        "path": str(path),
        "layout": {
            "columns": [
                {"name": "k", "start": 0, "width": 3, "type": "int", "align": "right"},
                {"name": "z", "start": 3, "width": 2},
            ]
        },
    }
    if edit is None:
        run_config_only_checks(config)
        assert masked_rows(config, "full_frame") == [0]
        return
    reference = when[0]
    _refused(lambda: run_config_only_checks(config), edit=edit, reference=reference)
    _refused(lambda: run(config, "full_frame"), edit=edit, reference=reference)


def test_a_casting_conflict_is_reported_first_by_a_direct_compile(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", number_ids(), "k == '7'", declared=DECLARED)
    config["tables"][0]["columns"][0]["dtype"] = "string"
    profile = profile_source(job(tmp_path, "csv", number_ids(), "k == '7'"), seed=7)
    for call in (
        lambda: run_config_only_checks(config),
        lambda: compile_plan(config, profile, decoy_engine_version="x", sources=NO_SOURCES),
    ):
        with pytest.raises(Exception) as caught:
            call()
        assert getattr(caught.value, "code", None) == "declared_type_strategy_incompatible"
