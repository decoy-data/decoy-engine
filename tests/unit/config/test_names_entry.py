"""A name that is a URL with a password is refused at every way a name enters the engine, with the
position and never the name. A new way in joins `WAYS`; a new name field joins `NAME_PLACES`."""

from __future__ import annotations

import re
import time
import typing
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import BaseModel

from decoy_engine import reasons
from decoy_engine._config_text import refuse_names
from decoy_engine._safe_text import SafeText
from decoy_engine._safe_text._locator import scan_locator
from decoy_engine.config import PipelineConfig, parse_pipeline_config
from decoy_engine.config._entry_names import (
    EACH,
    KEYS,
    NAME_PLACES,
    OPTIONS,
    refuse_config_names,
)
from decoy_engine.config._fixed_width import FixedWidthLayout
from decoy_engine.config._parse import parse_relationship_config
from decoy_engine.contracts import option_row as option_row_module
from decoy_engine.data_discovery import run_discovery_sql
from decoy_engine.errors import PipelineValidationError
from decoy_engine.plan import run_config_only_checks
from decoy_engine.profile import profile_source
from decoy_engine.profile._declared_columns import DeclarationRequest, prepare_declared_sources
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.profiling.profiler import profile_columns
from decoy_engine.profiling.scan_set import scan_sources
from decoy_engine.subset._inputs import as_input
from decoy_engine.validation.finding_review import finding_edits
from decoy_engine.validation.starter_review import apply_review

PASSWORD = "made-up-pw-93"
NAME = f"postgres://admin:{PASSWORD}@db.internal:5432/app"

REFUSED = [
    NAME,
    f"https://:{PASSWORD}@host",
    f"sftp://deploy:{PASSWORD}@host/path",
    f"see s3://key:{PASSWORD}@bucket/x here",
    f"jdbc:postgresql://admin:{PASSWORD}@db/app",
    f"//admin:{PASSWORD}@host/share",
    f"postgres://admin:{PASSWORD}/x@db/app",
    # a user that holds an "@", with a password that was not encoded
    f"postgres://us@corp.com:{PASSWORD}@host/db",
    f"postgres://us@corp.com:{PASSWORD}/x@host",
    f"postgres://us@corp.com:{PASSWORD}?x@host",
    f"postgres://us@corp.com:{PASSWORD}#x@host",
    # a second URL inside a query or a fragment
    f"https://h/x?next=postgres://u:{PASSWORD}@db/a",
    f"https://h/x#postgres://u:{PASSWORD}@db",
    f"https://h/x?a=1&b=https://h2/y&c=https://u:{PASSWORD}@h3",
    # a first host that does not parse, then a second URL
    f"https://ho st/a https://u:{PASSWORD}@h",
    f"https://ho st/a?n=https://u:{PASSWORD}@h",
    f"https://ho st/a#https://u:{PASSWORD}@h",
    # a drive-like form whose first segment reads as a user and a password
    f"C:/u:{PASSWORD}@host",
]
ACCEPTED = [
    "customer_id",
    "amount (USD/kg)",
    "Date of birth (DD/MM/YYYY)",
    "owner@example.com",
    "mailto:jane@example.com",
    "user:password@host",
    "a@b:c/d",
    "\\\\server\\share\\col",
    "//fileserver/share",
    "C:\\data\\col",
    "/var/data/col",
    "http://example.com/path",
    "https://example.com/?id=5",
    "see https://x.io/a#frag",
    "https://host:8080/a@b",
    "https://token@host",
    "sftp://deploy@host/path",
    "abfss://container@account.dfs.core.windows.net/x",
    "https://h/x?user=a&password=b",
    "postgres://admin:@db/app",
    # a host with a port, then an "@" later: the same text as a user with a numeric password
    "localhost:8080/a@b",
    "http://localhost:8080/a@b",
    "https://host:8080/u/jane@example.com",
    "https://host:443?mail=a@b.com",
    "https://h/x?next=https://h2/y",
    "https://h/x?next=sftp://deploy@h2",
    "C:/u@host",
]


@pytest.mark.parametrize("name", REFUSED)
def test_the_locator_says_a_url_holds_a_password(name: str) -> None:
    assert scan_locator(name).holds_password


@pytest.mark.parametrize("name", ACCEPTED)
def test_a_legal_name_is_accepted(name: str) -> None:
    assert not scan_locator(name).holds_password
    refuse_names([name], "columns")


def _refused(call: Callable[[], object]) -> PipelineValidationError:
    with pytest.raises(PipelineValidationError) as raised:
        call()
    error = raised.value
    assert error.code == reasons.config.NAME_HOLDS_PASSWORD
    assert PASSWORD not in f"{error} {error.args} {error.path} {error.__dict__}"
    assert error.__context__ is None and error.__cause__ is None
    return error


def _holding(place: tuple[str, ...]) -> Any:
    """A raw config with `NAME` at `place` and nothing else."""
    if not place:
        return NAME
    head, rest = place[0], place[1:]
    if head == OPTIONS:
        return {"group_by": NAME}
    if head == KEYS:
        return {NAME: {}}
    if head == EACH:
        return [_holding(rest)]
    return {head: _holding(rest)}


@pytest.mark.parametrize("place", NAME_PLACES, ids=".".join)
def test_every_config_place(place: tuple[str, ...]) -> None:
    raw = _holding(place)
    _refused(lambda: PipelineConfig.model_validate(raw))
    _refused(lambda: parse_pipeline_config(raw))


def _config(**more: Any) -> dict[str, Any]:
    columns = [{"name": "id", "strategy": "passthrough"}]
    return {"tables": [{"name": "t", "columns": columns}], **more}


def _source(path: Path, **more: Any) -> dict[str, Any]:
    return {"type": "file", "format": "csv", "has_header": True, "path": str(path), **more}


def _csv(tmp_path: Path) -> Path:
    path = tmp_path / "a.csv"
    path.write_text(f"id,{NAME}\n1,2\n")
    return path


def _parquet(tmp_path: Path) -> Path:
    path = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1], NAME: [2]}), path)
    return path


def _prepare(config: dict[str, Any]) -> object:
    return prepare_declared_sources(DeclarationRequest.for_descriptors(config))


def _chunk(_: Path) -> object:
    prepared = _prepare(_config())
    return prepared.check_names("t", ["id", NAME])  # type: ignore[attr-defined]


def _supplied(_: Path) -> object:
    schema = pa.schema([("id", pa.int64()), (NAME, pa.int64())])
    return prepare_declared_sources(DeclarationRequest.for_supplied(_config(), {"t": schema}))


def _supplied_table(_: Path) -> object:
    schema = pa.schema([("id", pa.int64())])
    return prepare_declared_sources(DeclarationRequest.for_supplied(_config(), {NAME: schema}))


def _headerless(tmp_path: Path) -> object:
    names = tmp_path / "names.csv"
    names.write_text(f"id,{NAME}\n")
    data = tmp_path / "b.csv"
    data.write_text("1,2\n")
    source = _source(data, has_header=False, column_names_file=str(names))
    return _prepare(_config(sources={"t": source}))


def _profile(tmp_path: Path) -> object:
    return profile_source(_config(sources={"t": _source(_csv(tmp_path))}))


def _query(tmp_path: Path) -> object:
    path = tmp_path / "q.parquet"
    pq.write_table(pa.table({"id": [1]}), path)
    return run_discovery_sql(f'SELECT id AS "{NAME}" FROM t', {"t": str(path)})


class _Decision:
    def __init__(self, table: str, column: str) -> None:
        self.table, self.column = table, column


FRAME = pd.DataFrame({"id": [1], NAME: [2]})

# Every way a name enters that is not a place of a config.
WAYS: dict[str, Callable[[Path], object]] = {
    "relationship, parent table": lambda _: parse_relationship_config(
        {"parent": {"table": NAME, "columns": ["id"]}, "children": []}, prefix="r"
    ),
    "relationship, child column": lambda _: parse_relationship_config(
        {"children": [{"table": "t", "columns": [NAME]}]}, prefix="r"
    ),
    "raw config": lambda _: run_config_only_checks(
        {"tables": [{"name": "t", "columns": [{"name": NAME, "strategy": "passthrough"}]}]}
    ),
    "fixed-width layout": lambda _: FixedWidthLayout.model_validate(
        {"columns": [{"name": NAME, "start": 0, "width": 1, "type": "str"}]}
    ),
    "raw sources": lambda tmp: _prepare(_config(sources={NAME: _source(tmp / "a.csv")})),
    "csv header": lambda tmp: _prepare(_config(sources={"t": _source(_csv(tmp))})),
    "parquet footer": lambda tmp: _prepare(
        _config(sources={"t": {"type": "file", "format": "parquet", "path": str(_parquet(tmp))}})
    ),
    "names file": _headerless,
    "profile_source": _profile,
    "supplied table's columns": _supplied,
    "supplied table's name": _supplied_table,
    "chunk": _chunk,
    "frame, profile_columns": lambda _: profile_columns(FRAME, "t"),
    "frame, walk_dataframe": lambda _: walk_dataframe(
        FRAME, table_name="t", declared_pk_cols=(), fk_specs={}, sample_rows=None, rng=None
    ),
    "scan descriptors": lambda tmp: scan_sources({NAME: _source(tmp / "a.csv")}),
    "subset sources": lambda _: as_input(NAME, pa.table({"id": [1]})),
    "query result": _query,
    "review decision": lambda _: apply_review(None, [_Decision("t", NAME)]),  # type: ignore[arg-type,list-item]
    "finding decision": lambda _: finding_edits({}, {}, [_Decision(NAME, "id")]),  # type: ignore[list-item]
}


@pytest.mark.parametrize("way", sorted(WAYS))
def test_every_other_way_in(tmp_path: Path, way: str) -> None:
    _refused(lambda: WAYS[way](tmp_path))


def test_the_position_of_a_header_and_of_a_column(tmp_path: Path) -> None:
    header = _refused(lambda: _prepare(_config(sources={"t": _source(_csv(tmp_path))})))
    assert header.path == "tables[0].source.columns[1]"
    config = _refused(
        lambda: PipelineConfig.model_validate(_holding(("tables", EACH, "columns", EACH, "name")))
    )
    assert config.path == "tables[0].columns[0].name"
    key = _refused(lambda: PipelineConfig.model_validate({"sources": {"a": {}, NAME: {}}}))
    assert key.path == "sources[1]"


# Fields of a config model whose word suggests a name, and are none.
_NOT_A_NAME = {
    ("PipelineConfig", "name"),  # the pipeline's own label
    ("ValidatorEntry", "name"),  # a validator of the engine
    ("S3Source", "key"),  # an object key, a locator
    ("S3Target", "key"),
    ("Dismissal", "source"),  # which detector layer
}
_NAME_WORD = re.compile(r"(name|names|table|column|columns|namespace|declared_by|^by)$")


def _leaves(
    model: type[BaseModel], at: tuple[str, ...], above: frozenset[type[BaseModel]]
) -> Iterator[tuple[str, str, tuple[str, ...]]]:
    """`(model, field, path)` of every field below `model` that holds no model."""
    for name, field in model.model_fields.items():
        inner: list[tuple[type[BaseModel], tuple[str, ...]]] = []
        stack: list[tuple[Any, tuple[str, ...]]] = [(field.annotation, (*at, name))]
        while stack:
            kind, path = stack.pop()
            if isinstance(kind, type) and issubclass(kind, BaseModel):
                inner.append((kind, path))
            many = typing.get_origin(kind) in (list, tuple, dict)
            stack.extend((a, (*path, EACH) if many else path) for a in typing.get_args(kind))
        if not inner:
            yield model.__name__, name, (*at, name)
        for kind, path in inner:
            if kind not in above:
                yield from _leaves(kind, path, above | {kind})


def test_every_name_field_of_a_config_model_has_a_place() -> None:
    missing = sorted(
        {
            (model, field, ".".join(path))
            for model, field, path in _leaves(PipelineConfig, (), frozenset({PipelineConfig}))
            if _NAME_WORD.search(field) and (model, field) not in _NOT_A_NAME
            if not any(place[: len(path)] == path for place in NAME_PLACES)
        }
    )
    assert missing == []


@pytest.mark.serial
def test_ten_thousand_names_cost_little() -> None:
    names = [f"column_{i}" for i in range(10_000)] + [f"m{i}@example.com" for i in range(10_000)]
    start = time.process_time()
    refuse_names(names, "columns")
    assert time.process_time() - start < 0.5


_OPTION_PLACES = {
    "order_by": "a_series",
    "group_by": "a_series",
    "columns": ["id"],
    "key_by": "id",
    "column": "id",
    "anchor": "id",
    "namespace": "n",
}


@pytest.mark.parametrize("option", sorted(_OPTION_PLACES))
@pytest.mark.parametrize("depth", ["column", "nested child"])
def test_a_mask_option_that_holds_a_name(option: str, depth: str) -> None:
    held: Any = [NAME] if isinstance(_OPTION_PLACES[option], list) else NAME
    provider_config: Any = {option: held}
    if depth == "nested child":
        provider_config = {"rules": [{"target": "a", "strategy_config": provider_config}]}
    column = {"name": "c", "strategy": "x", "provider_config": provider_config}
    _refused(lambda: PipelineConfig.model_validate({"tables": [{"columns": [column]}]}))


@pytest.mark.parametrize(
    "option", ["source_column", "from_table", "value_column", "via", "group_by"]
)
def test_a_generate_option_that_holds_a_name(option: str) -> None:
    column = {"name": "c", option: NAME}
    _refused(lambda: PipelineConfig.model_validate({"tables": [{"generate_columns": [column]}]}))


def test_a_new_option_that_names_a_column_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    config = {"tables": [{"columns": [{"name": "c", "provider_config": {"made_up": NAME}}]}]}
    refuse_config_names(config)  # nothing lists it yet
    monkeypatch.setattr(option_row_module, "_NAME_OPTIONS", set(option_row_module._NAME_OPTIONS))

    option_row_module.option_row(
        SafeText.const("a_new_strategy"),
        option_row_module.OptionSpec(SafeText.const("made_up"), names_column=True),
    )

    _refused(lambda: refuse_config_names(config))


@pytest.mark.parametrize(
    "param",
    [
        "parent_table",
        "parent_column",
        "child_table",
        "child_column",
        "window_start_column",
        "window_end_column",
    ],
)
def test_a_validator_parameter_that_holds_a_name(param: str) -> None:
    entry = {"name": "reconciliation_holds", "params": {param: NAME}}
    _refused(lambda: PipelineConfig.model_validate({"validators": [entry]}))


@pytest.mark.parametrize("exempt", [{NAME: ["c"]}, {"t": [NAME]}], ids=["table", "column"])
def test_an_exempt_entry_that_holds_a_name(exempt: dict[str, list[str]]) -> None:
    entry = {"name": "leak_check", "params": {"exempt": exempt}}
    _refused(lambda: PipelineConfig.model_validate({"validators": [entry]}))


def test_every_name_parameter_a_validator_reads_has_a_place() -> None:
    validators = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "validators"
    read = {
        name
        for path in validators.glob("*.py")
        for name in re.findall(r'"([a-z_]+_(?:table|column))"', path.read_text(encoding="utf-8"))
    }
    placed = {place[-1] for place in NAME_PLACES if place[:3] == ("validators", EACH, "params")}
    assert "parent_table" in read
    assert read - placed == set()


@pytest.mark.parametrize("call", ["profile_columns", "walk_dataframe"])
def test_a_label_of_a_frame_is_refused_before_it_is_logged(
    call: str, caplog: pytest.LogCaptureFixture
) -> None:
    frame = pd.DataFrame({"id": [1]})
    caplog.set_level("DEBUG")
    if call == "profile_columns":
        _refused(lambda: profile_columns(frame, NAME))
    else:
        _refused(
            lambda: walk_dataframe(
                frame,
                table_name=NAME,
                declared_pk_cols=(),
                fk_specs={},
                sample_rows=None,
                rng=None,
            )
        )
    assert PASSWORD not in caplog.text
