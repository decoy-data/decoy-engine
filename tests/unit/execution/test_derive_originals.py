"""A `derive` needs its own entry when it reads a column that Decoy changes or removes.

The rule is one function over the config. It is called where a job is compiled, where a config is
checked without data, by the public transform helper and by the direct sequential runner.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import (
    apply_table_transforms,
    derived_target_notices,
    reasons,
    run_config_only_checks,
    run_pipeline,
)
from decoy_engine.config._tables import ColumnConfig
from decoy_engine.execution._pandas_adapter import PandasExecutionAdapter
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan._derived_targets import (
    NOT_PLAIN_ENTRY_KEYS,
    PLAIN_ENTRY_KEYS,
    check_derived_targets,
)
from tests.unit.execution._transform_testkit import ENGINE_VERSION, single_table_config
from tests.unit.execution.when import _write_support as ws

CODE = reasons.plan.DERIVED_COLUMN_NEEDS_ENTRY
NOTICE = reasons.warning.DERIVED_PASSTHROUGH_OF_HIDDEN
SENTINEL = "Sentinel7f3a"


def _derive(column: str, expression: str) -> dict[str, Any]:
    return {"op": "derive", "column": column, "expression": expression}


def _drop(*columns: str) -> dict[str, Any]:
    return {"op": "drop_column", "columns": list(columns)}


def _col(name: str, strategy: str = "redact", **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


def _config(ops: list[dict[str, Any]], *columns: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"tables": [{"name": "t", "columns": list(columns), "transforms": ops}], **extra}


def _refused(config: dict[str, Any], **kwargs: Any) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as caught:
        check_derived_targets(config, **kwargs)
    assert caught.value.code == CODE
    return caught.value


_TWO_TABLES = [
    {
        "name": "p",
        "columns": [_col("id", "passthrough")],
        "transforms": [_derive("copy", "id")],
    },
    {"name": "c", "columns": [_col("pid", "passthrough")]},
]
_REL = [
    {"parent": {"table": "p", "columns": ["id"]}, "children": [{"table": "c", "columns": ["pid"]}]}
]
_COMPOSITE_KEY = {
    "tables": [
        {"name": "p", "columns": []},
        {"name": "c", "columns": [], "transforms": [_derive("copy", "id")]},
    ],
    "relationships": [
        {
            "parent": {"table": "p", "columns": ["region", "id"]},
            "children": [{"table": "c", "columns": ["region", "id"]}],
        }
    ],
}

UNSAFE: dict[str, dict[str, Any]] = {
    "direct": _config([_derive("copy", "email")], _col("email")),
    "chain": _config([_derive("b", "email"), _derive("copy", "b"), _drop("b")], _col("email")),
    "dropped-source": _config([_derive("full", "first + ' ' + last"), _drop("first", "last")]),
    "when": _config([_derive("copy", "email")], _col("email", when="flag == 1")),
    "passthrough-with-when": _config(
        [_derive("copy", "email")], _col("email", "passthrough", when="flag == 1")
    ),
    "truncate": _config(
        [_derive("copy", "email")], _col("email", "truncate", provider_config={"length": 3})
    ),
    "text-redact": _config([_derive("copy", "note")], _col("note", "text_redact")),
    "parent-key-kept": {"tables": _TWO_TABLES, "relationships": _REL},
    "composite-child-key": _COMPOSITE_KEY,
    "joint-mask-sibling": _config(
        [_derive("copy", "city")],
        _col("anchor", "joint_mask", provider_config={"columns": ["city"]}),
    ),
    "composite-member": _config(
        [_derive("copy", "last_name")],
        _col(
            "first_name",
            "faker",
            provider="composite_name_email",
            coherent_with=["last_name", "email"],
        ),
    ),
    "composite-passthrough-head": _config(
        [_derive("original_first", "first_name")],
        _col(
            "first_name",
            "passthrough",
            provider="composite_name_email",
            deterministic=True,
            namespace="ns",
        ),
    ),
    "unreadable": _config([_derive("copy", "[x for x in email]")]),
    "rename": _config([_derive("copy", "email"), _drop("email")]),
    "derived-with-a-rule": _config([_derive("mid", "plain"), _derive("copy", "mid")], _col("mid")),
    "output-format": _config(
        [_derive("copy", "n")],
        _col("n", "passthrough", output_format={"id": "integer/ascii/v1"}),
    ),
}


@pytest.mark.parametrize("case", list(UNSAFE))
def test_a_derive_of_a_column_that_is_not_plain_needs_an_entry(case: str) -> None:
    _refused(UNSAFE[case])


def _typed(**extra: Any) -> dict[str, Any]:
    fields = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}, **extra}
    return _col("age", "passthrough", **fields)


SAFE: dict[str, dict[str, Any]] = {
    "plain-columns": _config([_derive("full", "first + last")], _col("first", "passthrough")),
    "constant": _config([_derive("one", "1 + 1")], _col("email")),
    "typed-kept": _config([_derive("is_adult", "age >= 18")], _typed()),
    "typed-kept-sentinels": _config(
        [_derive("is_adult", "age >= 18")],
        _typed(sentinel_to_null={"id": "sentinel/exact/v1", "values": ["NA"]}),
    ),
    "typed-kept-policy": _config([_derive("is_adult", "age >= 18")], _typed(error_policy="null")),
    "dropped-target": _config([_derive("copy", "email"), _drop("copy")], _col("email")),
    "target-with-a-rule": _config([_derive("copy", "email")], _col("email"), _col("copy")),
    "target-with-a-conditional-rule": _config(
        [_derive("copy", "email")], _col("email"), _col("copy", when="flag == 1")
    ),
    "group-by-read": _config(
        [_derive("copy", "g")],
        _col("d", "date_shift", provider_config={"group_by": "g"}),
    ),
}


@pytest.mark.parametrize("case", list(SAFE))
def test_a_safe_derive_runs_without_an_entry(case: str) -> None:
    check_derived_targets(SAFE[case])
    assert derived_target_notices(SAFE[case]) == ()


def test_a_dumped_config_still_counts_as_plain(tmp_path: Path) -> None:
    table = pa.table({"id": [1, 2], "s": ["a", "b"]})
    cfg = single_table_config(tmp_path, table, transforms=[_derive("d", "abs(id)")])
    check_derived_targets(cfg)


def test_the_refusal_names_the_table_and_new_column_only() -> None:
    config = _config([_derive("contact_copy", f"email + '{SENTINEL}'")], _col("email"))
    refused = _refused(config)
    assert (refused.path, refused.reference) == ("tables.t.columns.contact_copy", "contact_copy")
    said = str(refused)
    assert SENTINEL not in said + refused.path + refused.reference
    assert "email" not in said and "contact_copy" not in said


def test_only_the_asked_table_is_judged() -> None:
    config = {"tables": [*UNSAFE["direct"]["tables"], {"name": "u", "columns": []}]}
    check_derived_targets(config, table="u")
    _refused(config, table="t")


def test_each_passthrough_of_a_hidden_column_is_told_once() -> None:
    config = _config(
        [_derive("a", "email"), _derive("b", "email")],
        _col("email"),
        _col("a", "passthrough"),
        _col("b", "passthrough"),
    )
    check_derived_targets(config)
    notices = derived_target_notices(config)
    assert [(n.code, n.column, n.detail["table"]) for n in notices] == [
        (NOTICE, "a", "t"),
        (NOTICE, "b", "t"),
    ]


def test_every_column_key_of_the_model_is_sorted() -> None:
    """A new key of a column entry is judged before it can ship: does it leave the value alone?"""
    assert set() == PLAIN_ENTRY_KEYS & NOT_PLAIN_ENTRY_KEYS
    assert set(ColumnConfig.model_fields) == PLAIN_ENTRY_KEYS | NOT_PLAIN_ENTRY_KEYS


# -- the four doors: each has its own test, so switching one call off turns that test red -------


def _direct(tmp_path: Path) -> tuple[dict[str, Any], pa.Table]:
    table = pa.table({"email": [f"{SENTINEL}@x.org", "b@x.org"]})
    cfg = single_table_config(
        tmp_path, table, columns=[_col("email")], transforms=[_derive("copy", "email")]
    )
    return cfg, table


def test_a_run_is_refused_when_it_compiles(tmp_path: Path) -> None:
    cfg, table = _direct(tmp_path)
    with pytest.raises(PlanCompileError) as refused:
        run_pipeline(cfg, {"t": table}, engine_version=ENGINE_VERSION)
    assert refused.value.code == CODE
    assert SENTINEL not in str(refused.value)


def test_a_config_check_without_data_refuses(tmp_path: Path) -> None:
    cfg, _table = _direct(tmp_path)
    with pytest.raises(PlanCompileError) as refused:
        run_config_only_checks(cfg)
    assert refused.value.code == CODE


def test_the_public_transform_helper_returns_nothing(tmp_path: Path) -> None:
    cfg, table = _direct(tmp_path)
    with pytest.raises(PlanCompileError) as refused:
        apply_table_transforms(cfg, "t", table)
    assert refused.value.code == CODE


def test_the_sequential_runner_loads_and_delivers_nothing() -> None:
    calls: list[str] = []
    config = {
        "tables": [
            {"name": "first", "columns": [_col("s")]},
            *UNSAFE["direct"]["tables"],  # the unsafe table last
        ]
    }

    def load(table: str) -> pa.Table:
        calls.append(f"load {table}")
        return pa.table({"s": ["a"]})

    with pytest.raises(PlanCompileError) as refused:
        PandasExecutionAdapter().run_sequential(
            ws.plan([("s", ws.seed("redact"))]),
            load,
            config=config,
            registry=None,
            relationship_graph=None,
            namespace_registry=None,
            sink=lambda table, _out: calls.append(f"sink {table}"),
        )
    assert refused.value.code == CODE
    assert calls == []


def test_a_run_that_keeps_the_copy_says_so(tmp_path: Path) -> None:
    table = pa.table({"email": ["a@x.org"]})
    columns = [_col("email"), _col("copy", "passthrough")]
    cfg = single_table_config(
        tmp_path, table, columns=columns, transforms=[_derive("copy", "email")]
    )
    result = run_pipeline(cfg, {"t": table}, engine_version=ENGINE_VERSION)
    told = [w for w in result.warnings if w.code == NOTICE]
    assert [(w.column, w.detail["table"]) for w in told] == [("copy", "t")]
    assert result.outputs["t"].column("copy").to_pylist() == ["a@x.org"]


# -- look-alike names: exact for "has its own entry", folded for "might read a changed column" ----

FULLWIDTH_C = "\uff43opy"  # NFKC form: `copy`
FULLWIDTH_E = "\uff45mail"
FULLWIDTH_M = "\uff4did"


def test_an_entry_of_a_look_alike_name_is_not_the_entry_of_the_new_column() -> None:
    config = _config([_derive("copy", "email")], _col("email"), _col(FULLWIDTH_C))
    assert _refused(config).reference == "copy"
    assert (
        derived_target_notices(
            _config([_derive("copy", "email")], _col("email"), _col(FULLWIDTH_C, "passthrough"))
        )
        == ()
    )


def test_a_look_alike_entry_does_not_hide_a_masked_column() -> None:
    config = _config([_derive("copy", "email")], _col("email"), _col(FULLWIDTH_E, "passthrough"))
    assert _refused(config).reference == "copy"


def test_a_plain_derived_column_does_not_hide_a_look_alike_that_is_not() -> None:
    ops = [_derive(FULLWIDTH_M, "email"), _derive("mid", "plain"), _derive("copy", "mid")]
    config = _config(ops, _col("email"), _col(FULLWIDTH_M, "passthrough"))
    assert _refused(config).reference == "copy"
