"""A name that is a URL with a password is refused at every way a name enters the engine, with the
position and never the name. A new way in joins `WAYS`; a new name field joins `NAME_PLACES`."""

from __future__ import annotations

import re
import time
import typing
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import BaseModel

from decoy_engine import reasons
from decoy_engine._config_text import refuse_names
from decoy_engine._safe_text import SafeText
from decoy_engine._safe_text._locator import holds_url_password
from decoy_engine.config import PipelineConfig, parse_pipeline_config
from decoy_engine.config._entry_names import (
    EACH,
    KEYS,
    NAME_PLACES,
    OPTIONS,
    refuse_config_names,
)
from decoy_engine.config._errors import PipelineConfigError
from decoy_engine.config._fixed_width import FixedWidthLayout
from decoy_engine.config._override import override_sources
from decoy_engine.config._parse import parse_relationship_config
from decoy_engine.contracts import option_row as option_row_module
from decoy_engine.errors import PipelineValidationError
from decoy_engine.plan import run_config_only_checks
from decoy_engine.plan._types import PlanRelationship, PlanRelationshipEnd
from decoy_engine.profile import profile_source
from decoy_engine.profile._declared_columns import DeclarationRequest, prepare_declared_sources
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.profiling.profiler import profile_columns
from decoy_engine.profiling.scan_set import scan_sources
from decoy_engine.quality.dp import fit_dp_snapshot
from decoy_engine.quality.snapshot import compute_distribution_snapshot
from decoy_engine.subset import SeedSpec, SubsetSource, run_subset_preflight
from decoy_engine.subset._inputs import as_input
from decoy_engine.validation.finding_review import finding_edits
from decoy_engine.validation.starter_review import apply_review

PASSWORD = "made-up-pw-93"
NAME = f"postgres://admin:{PASSWORD}@db.internal:5432/app"

# The rule: the name holds `scheme://user:password@`, at its start or inside it.
REFUSED = [
    NAME,
    f"https://:{PASSWORD}@host",
    f"sftp://deploy:{PASSWORD}@host/path",
    f"postgres://us@corp.com:{PASSWORD}@host/db",
    f"x://u:{PASSWORD}@h",
    f"x://label:{PASSWORD}@:80/a",
    f"postgresql://u:{PASSWORD}@/db",
    f"postgresql://u:{PASSWORD}@/db?host=/cloudsql/x",
    # Inside a name.
    f"source {NAME}",
    f"  {NAME}",
    f"jdbc:{NAME}",
    f"see s3://key:{PASSWORD}@bucket/a",
    f"({NAME})",
    f"total_1{NAME}",
    f"https://h/x?next={NAME}",
    f"https://h/x#{NAME}",
    f"https://h/{NAME}",
    f"https://ho st/a https://u:{PASSWORD}@h",
    f"see https://x.io/a then ftp://u:{PASSWORD}@h",
    f"x://label:{PASSWORD} with a space@h",
    f"https://first last:{PASSWORD}@h",
    # Inside a name the URL ends at white space or a quote, so what follows does not hide it.
    f"source https://u:{PASSWORD}@h then ops@example.org",
    f"the url 'https://u:{PASSWORD}@h' here",
    f"'jdbc:postgresql://u:{PASSWORD}@h'",
    # A quote ends the URL only when the same quote opened it.
    f"source https://u:{PASSWORD}'more@h",
    f'source https://u:{PASSWORD}"more@h',
    f"""'x' https://u:{PASSWORD}'more@h""",
    f"""source "https://u:{PASSWORD}'more@h" here""",
    # White space only, or `jdbc:`, before the URL: it stands at the start.
    f"  https://u:{PASSWORD} more@h",
    f"jdbc:postgresql://u:{PASSWORD} more@h",
    f"JDBC:postgresql://u:{PASSWORD}'more@h",
    f"JDBC:postgresql://u:{PASSWORD} more@h",
    # An "@" at the very end does not hide the one before it.
    f"https://u:{PASSWORD}@host@",
    f"source https://u:{PASSWORD}@host@",
    f"jdbc:postgresql://u:{PASSWORD}@host:5432@",
]
ACCEPTED = [
    "customer_id",
    "x://label:unit@",
    "amount (USD/kg)",
    "Date of birth (DD/MM/YYYY)",
    "owner@example.com",
    "mailto:jane@example.com",
    "user:password@host",
    "a@b:c/d",
    "\\\\server\\share\\col",
    "//fileserver/share",
    "//admin:x@host/share",
    "C:\\data\\col",
    "C:/u:x@host",
    "/var/data/col",
    "http://example.com/path",
    "https://example.com/?id=5",
    "see https://x.io/a#frag",
    "https://host:8080/a@b",
    "https://b\u00fccher.example:443/contact/a@b",
    "localhost:8080/a@b",
    "https://token@host",
    "sftp://deploy@host/path",
    "abfss://container@account.dfs.core.windows.net/x",
    "https://h/x?user=a&password=b",
    "postgres://admin:x/y@db/app",
    "postgres://admin:@db/app",
    "see https://host/path",
    "homepage https://host:8080/x",
    "https://a.example or mail jane@example.com",
    "see https://a.example, at 10:30 by bob@x",
    "see https://user@host",
    "ratio 3:2://x",
    "://u:x@h",
    "123://u:x@h",
    "note: https://x.io/ratio a:b@c",
    "label x://a:b@",
    "Docs https://docs.example:8443 (owner ops@example.org)",
    "SELECT 'https://h.example:443', 'ops@example.org'",
    '{"url":"https://h.example:443","mail":"ops@example.org"}',
    "see `https://h.example:1` or ops@example.org",
    '{"url":"jdbc:postgresql://db:5432","mail":"ops@example.org"}',
    # Given up: a password with a raw space is no valid URL, inside a longer name.
    f"source https://u:{PASSWORD} more@h",
    f"source https://first last:{PASSWORD}@h",
]


@pytest.mark.parametrize("name", REFUSED)
def test_a_name_that_holds_a_password_url(name: str) -> None:
    assert holds_url_password(name)
    _refused(lambda: refuse_names([name], "columns"))


@pytest.mark.parametrize("name", ACCEPTED)
def test_a_legal_name_is_accepted(name: str) -> None:
    assert not holds_url_password(name)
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


def _parse_refused(call: Callable[[], object]) -> str:
    """The public parsers keep their own error class; the code and the position come through."""
    with pytest.raises(PipelineConfigError) as raised:
        call()
    error = raised.value
    (problem,) = error.problems
    assert problem.code == reasons.config.NAME_HOLDS_PASSWORD
    assert PASSWORD not in f"{error} {error.args} {error.problems}"
    assert error.__context__ is None and error.__cause__ is None
    return problem.location


@pytest.mark.parametrize("place", NAME_PLACES, ids=".".join)
def test_every_config_place(place: tuple[str, ...]) -> None:
    raw = _holding(place)
    inner = _refused(lambda: PipelineConfig.model_validate(raw))
    assert _parse_refused(lambda: parse_pipeline_config(raw)) == inner.path


@pytest.mark.parametrize("option", ["fpe_join_group", "columns", "namespace"])
def test_an_option_a_strategy_row_marks(option: str) -> None:
    column = {"name": "c", "provider_config": {option: NAME}}
    _refused(lambda: PipelineConfig.model_validate({"tables": [{"columns": [column]}]}))


def test_override_sources_refuses_the_same_way() -> None:
    config = _config(targets={"t": {"type": "file", "format": "csv", "path": "o.csv"}})
    sources = {NAME: {"type": "file", "format": "csv", "has_header": True, "path": "a.csv"}}
    with pytest.raises(PipelineConfigError) as raised:
        override_sources(config, sources=sources)
    assert PASSWORD not in str(raised.value)


def test_a_source_is_checked_once_however_many_chunks_follow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.profile import _declared_columns

    calls: list[object] = []
    real = _declared_columns.refuse_names

    def counting(names: Any, *segments: Any, **kwargs: Any) -> None:
        calls.append(segments)
        real(names, *segments, **kwargs)

    monkeypatch.setattr(_declared_columns, "refuse_names", counting)
    schema = pa.schema([("id", pa.int64())])
    prepared = prepare_declared_sources(DeclarationRequest.for_supplied(_config(), {"t": schema}))
    for _ in range(3):
        prepared.check_names("t", ["id"])

    assert len(calls) == 1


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


def _chunk_schema(_: Path) -> object:
    schema = pa.schema([("id", pa.int64()), (NAME, pa.int64())])
    return prepare_declared_sources(DeclarationRequest.for_chunks(_config(), "t", schema))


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
    "chunked run, the source schema": _chunk_schema,
    "frame, profile_columns": lambda _: profile_columns(FRAME, "t"),
    "frame, walk_dataframe": lambda _: walk_dataframe(
        FRAME, table_name="t", declared_pk_cols=(), fk_specs={}, sample_rows=None, rng=None
    ),
    "scan descriptors": lambda tmp: scan_sources({NAME: _source(tmp / "a.csv")}),
    "subset sources": lambda _: as_input(NAME, pa.table({"id": [1]})),
    "exact fit": lambda _: compute_distribution_snapshot(FRAME),
    "dp fit": lambda _: fit_dp_snapshot(
        FRAME, {NAME: {"carrier": "number", "bounds": [0, 1]}}, epsilon=1.0, delta=1e-6
    ),
    "standalone subset, a payload column": lambda tmp: run_subset_preflight(
        sources={"t": pa.table({"id": [1], NAME: [2]})},
        relationships=(),
        seeds=(SeedSpec(table="t", mode="head", count=1),),
    ),
    "review decision": lambda _: apply_review(None, [_Decision("t", NAME)]),  # type: ignore[arg-type,list-item]
    "finding decision": lambda _: finding_edits({}, {}, [_Decision(NAME, "id")]),  # type: ignore[list-item]
}


@pytest.mark.parametrize("way", sorted(WAYS))
def test_every_other_way_in(tmp_path: Path, way: str) -> None:
    if way.startswith("relationship"):
        _parse_refused(lambda: WAYS[way](tmp_path))
    else:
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
    ("QuarantineConfig", "triggers (texts)"),  # fixed trigger words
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
            if _holds_texts(field.annotation):
                yield model.__name__, f"{name} (texts)", (*at, name)
        for kind, path in inner:
            if kind not in above:
                yield from _leaves(kind, path, above | {kind})


def _holds_texts(annotation: Any) -> bool:
    """A list, set, tuple or mapping that holds text, at any depth of the annotation."""
    stack = [annotation]
    while stack:
        kind = stack.pop()
        if typing.get_origin(kind) is Annotated:
            kind = typing.get_args(kind)[0]
        args = tuple(
            typing.get_args(a)[0] if typing.get_origin(a) is Annotated else a
            for a in typing.get_args(kind)
        )
        if typing.get_origin(kind) in (list, set, frozenset, tuple, dict) and str in args:
            return True
        stack.extend(args)
    return False


def _unplaced(places: tuple[tuple[str, ...], ...]) -> list[tuple[str, str, str]]:
    return sorted(
        {
            (model, field, ".".join(path))
            for model, field, path in _leaves(PipelineConfig, (), frozenset({PipelineConfig}))
            if _NAME_WORD.search(field) or field.endswith("(texts)")
            if (model, field) not in _NOT_A_NAME
            if not any(place[: len(path)] == path for place in places)
        }
    )


def test_every_name_field_of_a_config_model_has_a_place() -> None:
    assert _unplaced(NAME_PLACES) == []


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


def _column(column: dict[str, Any], kind: str = "columns") -> dict[str, Any]:
    return {"tables": [{kind: [{"name": "c", **column}]}]}


@pytest.mark.parametrize(
    "config",
    [
        _column({"type": "provider", "provider": "p", "group": NAME}, "generate_columns"),
        _column({"provider_config": {"bundle": [{"column": NAME}]}}),
        _column({"provider_config": {"bundle": [{"config": {"namespace": NAME}}]}}),
    ],
    ids=["a provider's group", "a bundle item", "a bundle item's config"],
)
def test_a_name_in_a_declared_option_structure(config: dict[str, Any]) -> None:
    _refused(lambda: refuse_config_names(config))


@pytest.mark.parametrize(
    "column",
    [
        {"provider_config": {"faker_kwargs": {"elements": [{"namespace": NAME}]}}},
        {"provider_config": {"mapping": {"column": NAME}}},
        {"faker_kwargs": {"elements": [{"column": NAME}]}},
    ],
    ids=["elements", "a literal mapping", "generate literal"],
)
def test_a_literal_value_is_not_walked_as_options(column: dict[str, Any]) -> None:
    kind = "columns" if "provider_config" in column else "generate_columns"
    refuse_config_names(_column(column, kind))


def _subset(**more: Any) -> Any:
    given: dict[str, Any] = {
        "sources": {"a": pa.table({"id": [1]})},
        "relationships": (),
        "seeds": (SeedSpec(table="a", mode="head", count=1),),
    }
    return run_subset_preflight(**{**given, **more})


_EDGE = PlanRelationship(
    parent=PlanRelationshipEnd(table="a", columns=("id",)),
    children=(PlanRelationshipEnd(table="a", columns=(NAME,)),),
    orphan_policy="preserve",
    namespace=None,
)


_NAMED_EDGE = PlanRelationship(
    parent=PlanRelationshipEnd(table="a", columns=("id",)),
    children=(PlanRelationshipEnd(table="a", columns=("id",)),),
    orphan_policy="preserve",
    namespace=NAME,
)


@pytest.mark.parametrize(
    "more",
    [
        {"sources": {"a": pa.table({"id": [1]}), "b": pa.table({NAME: [1]})}},
        {"seeds": (SeedSpec(table=NAME, mode="head", count=1),)},
        {"seeds": (SeedSpec(table="a", mode="keys", key_columns=(NAME,), keys=((1,),)),)},
        {"relationships": (_EDGE,)},
        {"relationships": (_NAMED_EDGE,)},
    ],
    ids=[
        "a table no relation reaches",
        "a missing seed table",
        "a seed key",
        "a relationship",
        "a relationship's namespace",
    ],
)
def test_every_name_standalone_subset_takes_in(more: dict[str, Any]) -> None:
    _refused(lambda: _subset(**more))


def test_the_dp_fit_still_says_that_a_schema_is_no_dictionary() -> None:
    with pytest.raises(Exception) as raised:
        fit_dp_snapshot(FRAME, None, epsilon=1.0, delta=1e-6)  # type: ignore[arg-type]
    assert raised.value.code == reasons.quality.DP_SCHEMA_TYPE


def test_the_guard_reports_a_place_that_is_taken_out() -> None:
    without = tuple(p for p in NAME_PLACES if p[-1] != "read_as_text")
    assert ("FileSource", "read_as_text (texts)", "sources.*.read_as_text") in _unplaced(without)


def test_an_unknown_seed_table_is_reported_before_any_schema_is_read(tmp_path: Path) -> None:
    missing = SubsetSource(path=str(tmp_path / "gone.parquet"), format="parquet")
    report = _subset(
        sources={"a": pa.table({"id": [1]}), "b": missing},
        seeds=(SeedSpec(table="nope", mode="head", count=1),),
    )

    assert [f.code for f in report.failures] == [reasons.subset.SUBSET_UNKNOWN_TABLE]


@pytest.mark.serial
@pytest.mark.parametrize(
    "name",
    ["a://" * 100_000, "a" * 400_000 + "://x", "x://u:p w@" * 40_000, "://" * 100_000],
    ids=["many_marks", "long_scheme", "many_urls", "bare_marks"],
)
def test_a_long_name_is_judged_in_linear_time(name: str) -> None:
    start = time.perf_counter()
    holds_url_password(name)
    assert time.perf_counter() - start < 2.0
