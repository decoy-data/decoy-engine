"""Unmask reads the config as written with the default names the mask run filled in."""

from __future__ import annotations

import copy
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import unmask_pipeline
from decoy_engine.config import (
    ColumnConfig,
    PipelineConfig,
    PipelineConfigError,
    with_stamped_mask_tables,
)
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import PlanCompileError
from decoy_engine.vault import VaultWriter
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import build_config
from tests.unit.unmask._cases import A, B, other
from tests.unit.unmask._run import texts

SOURCE = pa.table({"x": [A, B, A]})
ADDRESS = pa.table({"city": ["Austin", "Boston"], "state": ["TX", "MA"], "zip": ["1", "2"]})
LABELS = {"categories": [f"label {i}" for i in range(500)]}
FAKER = other("x", "faker", provider="person_email", vault=True)
DEFAULTED = {
    "faker": FAKER,
    "faker_unique": {**FAKER, "cardinality_mode": "unique"},
    "faker_collisions": {**FAKER, "allow_collisions": True},
    "categorical": other("x", "categorical", vault=True, provider_config=LABELS),
    "formula": other(
        "x", "formula", vault=True, provider_config={"formula": "randint(1, 1000000)"}
    ),
}


def _mask(raw: dict[str, Any], source: pa.Table, vault: Path) -> dict[str, pa.Table]:
    writer = VaultWriter(THROWAWAY_KEY_PROVIDER.mask_key())
    result = run_pipeline(
        PipelineConfig.model_validate(copy.deepcopy(raw)).model_dump(),
        sources={"t": source},
        engine_version="unmask-names",
        key_provider=THROWAWAY_KEY_PROVIDER,
        vault_writer=writer,
    )
    writer.write(vault)
    return dict(result.outputs)


@pytest.mark.parametrize("bound", [False, True], ids=["default", "namespaces_block"])
@pytest.mark.parametrize("name", DEFAULTED)
def test_a_vaulted_column_with_a_default_namespace_round_trips(
    name: str, bound: bool, tmp_path: Path
) -> None:
    raw = build_config(tmp_path, {"t": (SOURCE, [DEFAULTED[name]])})
    if bound:
        raw["namespaces"] = {"people": {"declared_by": ["t.x"]}}
    masked = _mask(raw, SOURCE, tmp_path / "v.bin")
    assert texts(masked["t"], "x") != texts(SOURCE, "x")
    before = copy.deepcopy(raw)
    result = unmask_pipeline(
        raw,
        masked,
        vault_path=str(tmp_path / "v.bin"),
        key_provider=THROWAWAY_KEY_PROVIDER,
        vault_origin="proven",
    )
    assert raw == before
    assert texts(result.outputs["t"], "x") == texts(SOURCE, "x")
    assert [r.status for r in result.columns] == ["vault_reversed"]


COMPOSITE = [
    other(n, "faker", provider="composite_city_state_zip", coherent_with=[m for m in peers])
    for n, peers in {
        "city": ["state", "zip"],
        "state": ["city", "zip"],
        "zip": ["city", "state"],
    }.items()
]


@pytest.mark.parametrize(
    ("source", "columns", "code"),
    [
        (SOURCE, [other("x", "fpe")], "fpe_requires_namespace"),
        (SOURCE, [other("x", "hash", vault=True)], "hash_requires_namespace"),
        (SOURCE, [other("x", "shuffle", vault=True)], "vault_requires_namespace"),
        (ADDRESS, [{**COMPOSITE[0], "vault": True}, *COMPOSITE[1:]], "vault_requires_namespace"),
    ],
    ids=["fpe", "hash", "shuffle", "composite_head"],
)
def test_a_column_with_no_default_namespace_is_refused_by_the_mask_run(
    source: pa.Table, columns: list[dict[str, Any]], code: str, tmp_path: Path
) -> None:
    """The run fills no namespace here, so there is no output whose name unmask would have to know."""
    raw = build_config(tmp_path, {"t": (source, columns)})
    with pytest.raises(PlanCompileError) as refused:
        _mask(raw, source, tmp_path / "v.bin")
    assert refused.value.code == code
    assert all(
        c["namespace"] is None for c in with_stamped_mask_tables(raw)["tables"][0]["columns"]
    )


def test_the_stamped_tables_are_the_tables_of_the_validated_dump(tmp_path: Path) -> None:
    raw = build_config(tmp_path, {"t": (ADDRESS, COMPOSITE)})
    for index, column in enumerate(DEFAULTED.values()):
        raw["tables"].append({"name": f"t{index}", "columns": [column]})
    dump = PipelineConfig.model_validate(copy.deepcopy(raw)).model_dump()
    assert with_stamped_mask_tables(raw)["tables"] == dump["tables"]
    assert with_stamped_mask_tables(dump) == dump


def test_a_table_no_run_accepts_is_refused_without_its_text() -> None:
    column = {"name": "x", "strategy": "fpe", "extra": "hunter2"}
    config = {"tables": [{"name": "t", "columns": [column]}]}
    with pytest.raises(PipelineConfigError) as refused:
        unmask_pipeline(config, {"t": SOURCE}, key_provider=THROWAWAY_KEY_PROVIDER)
    assert "hunter2" not in str(refused.value)
    assert refused.value.__context__ is None


def test_an_option_the_default_name_cannot_read_is_a_config_error() -> None:
    column = {**FAKER, "provider_config": {"pool_size": "hunter2"}}
    with pytest.raises(PipelineConfigError) as refused:
        with_stamped_mask_tables({"tables": [{"name": "t", "columns": [column]}]})
    assert "hunter2" not in str(refused.value)
    assert refused.value.__context__ is None


def test_a_column_model_the_caller_holds_is_not_stamped() -> None:
    column = ColumnConfig(**DEFAULTED["categorical"])
    stamped = with_stamped_mask_tables({"tables": [{"name": "t", "columns": [column]}]})
    assert stamped["tables"][0]["columns"][0]["namespace"]
    assert (column.namespace, column.deterministic) == (None, False)


def test_validating_the_tables_does_not_write_into_a_column_the_caller_holds() -> None:
    column = ColumnConfig(name="x", strategy="passthrough")
    column.logical_type = "integer"
    column.parse_format = {"id": "integer/ascii/v1", "signed": True, "bit_width": 64}
    stamped = with_stamped_mask_tables({"tables": [{"name": "t", "columns": [column]}]})
    assert stamped["tables"][0]["columns"][0]["error_policy"] == "fail"
    assert column.error_policy is None


def test_a_table_with_read_only_mappings_is_stamped_and_left_as_it_was() -> None:
    column = ColumnConfig(**DEFAULTED["categorical"])
    raw = MappingProxyType({**other("y", "passthrough"), "provider_config": MappingProxyType({})})
    table = MappingProxyType({"name": "t", "columns": [column, raw]})
    stamped = with_stamped_mask_tables({"tables": [table]})["tables"][0]["columns"]
    assert stamped[0]["namespace"]
    assert stamped[1]["provider_config"] == {}
    assert (column.namespace, column.deterministic) == (None, False)
    assert table["columns"] == [column, raw]
    assert isinstance(raw["provider_config"], MappingProxyType)


def test_a_table_that_holds_itself_is_refused_as_invalid() -> None:
    table: dict[str, Any] = {"name": "t", "columns": [other("y", "passthrough")]}
    table["unknown"] = table
    with pytest.raises(PipelineConfigError):
        with_stamped_mask_tables({"tables": [table]})


@pytest.mark.parametrize(
    ("labels", "status"),
    [([7], "vault_miss"), (list(range(10, 13)), "vault_reversed")],
    ids=["all_missed", "some_missed"],
)
def test_a_numeric_value_the_vault_does_not_hold_stays(
    labels: list[int], status: str, tmp_path: Path
) -> None:
    """Two sources under one label are ambiguous, so the vault drops the label."""
    source = pa.table({"x": [f"person {i}" for i in range(len(labels) + 1)]})
    column = other("x", "categorical", vault=True, provider_config={"categories": labels})
    raw = build_config(tmp_path, {"t": (source, [column])})
    masked = _mask(raw, source, tmp_path / "v.bin")
    drawn = texts(masked["t"], "x")
    assert len(set(drawn)) < len(drawn)
    assert (status == "vault_miss") == all(drawn.count(v) > 1 for v in drawn)
    result = unmask_pipeline(
        raw,
        masked,
        vault_path=str(tmp_path / "v.bin"),
        key_provider=THROWAWAY_KEY_PROVIDER,
        vault_origin="proven",
    )
    assert [r.status for r in result.columns] == [status]
    if status == "vault_miss":
        assert result.outputs["t"].schema == masked["t"].schema
    want = [s if drawn.count(v) == 1 else v for s, v in zip(texts(source, "x"), drawn, strict=True)]
    assert texts(result.outputs["t"], "x") == want
