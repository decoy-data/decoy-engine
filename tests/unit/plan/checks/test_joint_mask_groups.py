"""The joint_mask `columns` rule: the list, the table's declarations, and nested children."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.profile import Profile, TableProfile
from decoy_engine.transforms.joint_mask import joint_mask_columns_problem
from tests.native._chunked_entry_support import key_provider
from tests.unit.plan.conftest import _col

_ENTRIES = ("config_only", "compile", "full_frame", "auto")
_COLUMNS = ["zip", "city", "state"]
_ROOT = Path(__file__).resolve().parents[4]


class _Names(list[str]):
    pass


@pytest.mark.parametrize(
    ("columns", "problem"),
    [
        ("city", "not_a_list"),
        (("zip", "city"), "not_a_list"),
        (["zip", 1], "not_names"),
        (["zip", ""], "not_names"),
        (["zip", "city", "zip"], "duplicate"),
        (["city", "state"], "own_unlisted"),
        (["zip", "city"], None),
        (_Names(["zip", "city"]), None),
        (_Names(["zip", "zip"]), "duplicate"),
    ],
)
def test_the_list_rule(columns: Any, problem: str | None) -> None:
    assert joint_mask_columns_problem({"columns": columns}, own="zip") == problem


def _joint(columns: Any = _COLUMNS) -> dict[str, Any]:
    return {"columns": columns, "reference": "us_zip5_city_state", "key_by": "patient_id"}


def _entry(name: str, strategy: str = "passthrough", **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


def _config(
    tmp_path: Path, columns: list[dict[str, Any]], *, without: tuple[str, ...] = ()
) -> tuple[dict[str, Any], pa.Table]:
    nested = columns[0]["strategy"] == "nested"
    zips = ["02139", "10001", "94110"]
    table = pa.table(
        {
            "patient_id": pa.array(["p1", "p2", "p3"]),
            "zip": pa.array([f'{{"a": "{z}"}}' for z in zips] if nested else zips),
            "city": pa.array(["Cambridge", "New York", "San Francisco"]),
            "state": pa.array(["MA", "NY", "CA"]),
        }
    )
    table = table.drop_columns(list(without))
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
        "targets": {"t": {"type": "file", "format": "csv", "path": "/dev/null.t"}},
        "tables": [{"name": "t", "columns": [_entry("patient_id"), *columns]}],
        "relationships": [],
        "namespaces": {},
    }
    return PipelineConfig.model_validate(raw).model_dump(), table


def _enter(entry: str, cfg: dict[str, Any], table: pa.Table) -> Any:
    if entry == "config_only":
        return run_config_only_checks(cfg)
    if entry == "compile":
        names = table.column_names
        profile = Profile(
            schema_version=1,
            tables=(
                TableProfile(
                    name="t",
                    row_count=3,
                    columns=tuple(_col(n, row_count=3, distinct_count=3) for n in names),
                ),
            ),
            relationships=(),
            profiled_at=datetime(2026, 1, 1),
            decoy_engine_version="0.1.0",
        )
        return compile_plan(cfg, profile, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    return run_pipeline(
        cfg,
        {"t": table},
        engine_version="joint-mask-groups",
        execution_mode=entry,  # type: ignore[arg-type]
        key_provider=key_provider(),
    )


def _declaring(columns: Any) -> list[dict[str, Any]]:
    return [
        _entry("zip", "joint_mask", provider_config=_joint(columns)),
        _entry("city"),
        _entry("state"),
    ]


_NESTED = [
    _entry(
        "zip",
        "nested",
        provider_config={
            "target": "$.a",
            "strategy": "joint_mask",
            "strategy_config": _joint(),
        },
    ),
    _entry("city"),
    _entry("state"),
]
_REFUSED = {
    "a string": (_declaring("zip"), "joint_mask_columns_invalid"),
    "an empty name": (_declaring(["zip", ""]), "joint_mask_columns_invalid"),
    "a name twice": (_declaring(["zip", "city", "city"]), "joint_mask_columns_invalid"),
    "own column unlisted": (_declaring(["city", "state"]), "joint_mask_columns_invalid"),
    "an undeclared column": (
        [_entry("zip", "joint_mask", provider_config=_joint()), _entry("city")],
        "joint_mask_columns_invalid",
    ),
    "a nested child": (_NESTED, "joint_mask_unsupported_in_nested"),
}


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize("case", list(_REFUSED))
def test_each_clause_is_refused_on_each_entry(tmp_path: Path, entry: str, case: str) -> None:
    columns, code = _REFUSED[case]
    cfg, table = _config(tmp_path, columns)
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == code


@pytest.mark.parametrize("listed", [5, True, [["zip"]], [{"a": 1}], {"zip": 1}])
def test_a_malformed_second_group_is_refused(tmp_path: Path, listed: Any) -> None:
    """The group on the foreign key child is judged with the other groups of the table."""
    second = _entry("city", "joint_mask", provider_config=_joint(listed))
    cfg, _ = _foreign_key_config(tmp_path, ["zip", "city"], second)
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert exc.value.code == "joint_mask_columns_invalid"


def _member(name: str) -> dict[str, Any]:
    return _entry(name, "joint_mask", provider_config=_joint())


_ACCEPTED = {
    "passthrough siblings": _declaring(_COLUMNS),
    "the list on each member": [_member("zip"), _member("city"), _member("state")],
    "a listed column with hash": [
        _member("zip"),
        _entry("city", "hash", namespace="c"),
        _entry("state"),
    ],
    "a listed column with faker": [
        _member("zip"),
        _entry("city", "faker", provider="person_name", namespace="c"),
        _entry("state"),
    ],
}


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize("case", list(_ACCEPTED))
def test_an_accepted_group_compiles_and_runs(tmp_path: Path, entry: str, case: str) -> None:
    cfg, table = _config(tmp_path, _ACCEPTED[case])
    _enter(entry, cfg, table)


_HANDLER_REFUSED = [
    "a string",
    "an empty name",
    "a name twice",
    "own column unlisted",
    "a nested child",
]


@pytest.fixture
def no_plan_check(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.plan.checks import _required_settings

    monkeypatch.setattr(_required_settings, "check_joint_mask_groups", lambda config: None)


@pytest.mark.parametrize("case", _HANDLER_REFUSED)
def test_the_handler_refuses_without_the_plan_check(
    tmp_path: Path, no_plan_check: None, case: str
) -> None:
    columns, code = _REFUSED[case]
    cfg, table = _config(tmp_path, columns)
    with pytest.raises(PlanCompileError) as exc:
        _enter("full_frame", cfg, table)
    assert exc.value.code == code
    if code == "joint_mask_columns_invalid":
        assert exc.value.path.endswith("joint_masks.columns")


def test_a_listed_column_the_source_lacks_is_created_by_the_group(tmp_path: Path) -> None:
    columns = [
        _entry("zip", "joint_mask", provider_config=_joint(["zip", "city"])),
        _entry("city", "group_key", provider_config={"group_by": "zip"}),
    ]
    cfg, table = _config(tmp_path, columns, without=("city", "state"))
    run_config_only_checks(cfg)
    result = _enter("full_frame", cfg, table)
    assert result.outputs["t"].column_names == ["patient_id", "zip", "city"]


def _foreign_key_config(
    tmp_path: Path, listed: list[str], city: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    keys = ["02139", "10001", "94110"]
    tables = {
        "p": pa.table({"zip": keys}),
        "c": pa.table({"zip": keys, "city": ["Cambridge", "New York", "San Francisco"]}),
    }
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
    child = {
        **_entry("zip", "joint_mask", provider_config={**_joint(listed), "key_by": "zip"}),
        "namespace": "z",
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in tables
        },
        "targets": {n: {"type": "file", "format": "csv", "path": f"/dev/null.{n}"} for n in tables},
        "tables": [
            {"name": "p", "columns": [_entry("zip", "hash", namespace="z")]},
            {"name": "c", "columns": [child, city]},
        ],
        "relationships": [
            {
                "namespace": "z",
                "orphan_policy": "remap",
                "parent": {"table": "p", "columns": ["zip"]},
                "children": [{"table": "c", "columns": ["zip"]}],
            }
        ],
        "namespaces": {},
    }
    return PipelineConfig.model_validate(raw).model_dump(), tables


def _run(cfg: dict[str, Any], tables: dict[str, Any], mode: str) -> Any:
    return run_pipeline(
        cfg,
        tables,
        engine_version="joint-mask-groups",
        execution_mode=mode,  # type: ignore[arg-type]
        key_provider=key_provider(),
    )


@pytest.mark.parametrize("entry", ["config_only", "full_frame", "sequential"])
@pytest.mark.parametrize(
    "city",
    [_entry("city"), _entry("city", "redact", when="city == 'Cambridge'")],
    ids=["passthrough", "a gated strategy"],
)
def test_a_group_on_a_foreign_key_child_needs_its_columns_masked(
    tmp_path: Path, entry: str, city: dict[str, Any]
) -> None:
    cfg, tables = _foreign_key_config(tmp_path, ["zip", "city"], city)
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg) if entry == "config_only" else _run(cfg, tables, entry)
    assert exc.value.code == "joint_mask_columns_invalid"
    assert exc.value.path == "tables.c.columns.zip.provider_config.columns"


_CITY_GROUP = {**_joint(["city"]), "key_by": "zip"}


def _refused_for_the_key(cfg: dict[str, Any], tables: dict[str, Any], entry: str) -> None:
    """The group check has nothing to say, and the group is not the rule of the parent key."""
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg) if entry == "config_only" else _run(cfg, tables, entry)
    assert exc.value.code == "relationship_child_rule_differs"
    assert exc.value.path == "tables.c.columns.zip.strategy"


@pytest.mark.parametrize("entry", ["config_only", "full_frame", "sequential"])
@pytest.mark.parametrize(
    "city",
    [_entry("city", "redact"), _entry("city", "joint_mask", provider_config=_CITY_GROUP)],
    ids=["its own strategy", "a group of its own"],
)
def test_a_group_on_a_foreign_key_child_is_refused_when_its_columns_are_masked(
    tmp_path: Path, entry: str, city: dict[str, Any]
) -> None:
    _refused_for_the_key(*_foreign_key_config(tmp_path, ["zip", "city"], city), entry)


def _two_keys(
    tmp_path: Path, town: dict[str, Any], city: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A group on the child key `zip` that lists `city`, a second child key (parent `p.town`)."""
    cfg, tables = _foreign_key_config(tmp_path, ["zip", "city"], city)
    towns = ["Cambridge", "New York", "San Francisco"]
    tables = {**tables, "p": tables["p"].append_column("town", pa.array(towns))}
    pq.write_table(tables["p"], tmp_path / "p.parquet")
    cfg["tables"][0]["columns"].append(town)
    end = {"table": "p", "columns": ["town"]}
    cfg["relationships"].append(
        {
            "namespace": "t",
            "orphan_policy": "remap",
            "parent": end,
            "children": [{"table": "c", "columns": ["city"]}],
        }
    )
    return PipelineConfig.model_validate(cfg).model_dump(), tables


@pytest.mark.parametrize("entry", ["config_only", "full_frame", "sequential"])
@pytest.mark.parametrize("strategy", ["passthrough", "from_parent"])
@pytest.mark.parametrize(
    "town",
    [_entry("town"), _entry("town", "hash", namespace="t", when="town == 'Cambridge'")],
    ids=["passthrough", "a gated strategy"],
)
def test_a_listed_foreign_key_column_needs_a_masked_parent(
    tmp_path: Path, entry: str, strategy: str, town: dict[str, Any]
) -> None:
    cfg, tables = _two_keys(tmp_path, town, _entry("city", strategy))
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg) if entry == "config_only" else _run(cfg, tables, entry)
    assert exc.value.code == "joint_mask_columns_invalid"


@pytest.mark.parametrize("entry", ["config_only", "full_frame", "sequential"])
def test_a_listed_foreign_key_column_with_a_masked_parent_passes_the_group_check(
    tmp_path: Path, entry: str
) -> None:
    town = _entry("town", "hash", namespace="t")
    _refused_for_the_key(*_two_keys(tmp_path, town, _entry("city", "from_parent")), entry)


@pytest.mark.parametrize("strategy", ["joint_mask", "hash"])
def test_a_config_with_two_faults_gets_the_narrower_refusal(tmp_path: Path, strategy: str) -> None:
    """Validation and a run give the same one of the two codes."""
    cfg, tables = _foreign_key_config(tmp_path, ["zip"], _entry("city"))
    cfg["tables"][0]["columns"][0]["strategy"] = "passthrough"
    child = cfg["tables"][1]["columns"][0]
    child["strategy"] = strategy
    child["provider_config"] = {
        **(child["provider_config"] if strategy == "joint_mask" else {}),
        "no_such_key": 1,
    }
    for call in (lambda: run_config_only_checks(cfg), lambda: _run(cfg, tables, "full_frame")):
        with pytest.raises(PlanCompileError) as exc:
            call()
        assert exc.value.code == "strategy_option_unknown"


def test_a_foreign_key_child_that_lists_only_itself_passes_the_group_check(tmp_path: Path) -> None:
    cfg, tables = _foreign_key_config(tmp_path, ["zip"], _entry("city"))
    _refused_for_the_key(cfg, tables, "config_only")


@pytest.mark.parametrize("columns", [["zip", "MARKER-9137"], ["MARKER-9137", "MARKER-9137"]])
def test_a_refusal_holds_no_listed_name(tmp_path: Path, columns: list[str]) -> None:
    cfg, _ = _config(tmp_path, _declaring(columns))
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert "9137" not in f"{exc.value} {exc.value.message} {exc.value.path}"


def _column_lists(node: Any) -> Iterator[list[dict[str, Any]]]:
    if isinstance(node, dict):
        columns = node.get("columns")
        if isinstance(columns, list) and any(isinstance(c, dict) for c in columns):
            yield columns
        for value in node.values():
            yield from _column_lists(value)
    elif isinstance(node, list):
        for value in node:
            yield from _column_lists(value)


def _shipped_tables() -> Iterator[list[dict[str, Any]]]:
    for path in sorted((_ROOT / "testflight/jobs").glob("*/manifest.yaml")):
        yield from _column_lists(yaml.safe_load(path.read_text("utf-8")))
    for path in sorted((_ROOT / "docs").glob("*.md")):
        for block in re.findall(r"^```yaml\n(.*?)^```", path.read_text("utf-8"), re.M | re.S):
            try:
                yield from _column_lists(yaml.safe_load(block))
            except yaml.YAMLError:
                continue


def test_every_shipped_joint_mask_entry_satisfies_the_rule() -> None:
    seen = 0
    for columns in _shipped_tables():
        declared = {c.get("name") for c in columns}
        for column in columns:
            if column.get("strategy") != "joint_mask":
                continue
            seen += 1
            listed = column["provider_config"]["columns"]
            assert joint_mask_columns_problem(column["provider_config"], own=column["name"]) is None
            assert set(listed) <= declared, column["name"]
    assert seen >= 3
