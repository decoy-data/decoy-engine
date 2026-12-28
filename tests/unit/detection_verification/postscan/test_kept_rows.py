"""A config that keeps rows on purpose passes the post-scan, and the check stays strict.

Rows outside a `when:` condition and child rows whose parent key was not replaced keep their
source value. Each such column gets a warning with the number of rows. A row the config replaces
that still holds its source value blocks, as in a column with no such rows. All values are made up.

Mutations: judge the left rows too; treat every row of a gated column as left; drop the warning;
count an orphan as replaced under `preserve`; count it as left under `remap`; report no detector
hit on left rows.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.detection.types import ModelRef
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.execution.pipeline.post_scan._kept import KeptState
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.profile import LazySource
from decoy_engine.profiling.model_pack import DetectorSet
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.verification.postmask import (
    KeptRows,
    PostScanBlockedError,
    _model_findings,
    from_table,
    run_post_mask,
)

ROWS = 40
EMAILS = [f"user{i}@realmail.com" for i in range(ROWS)]
SSNS = [f"{501 + i}-22-{3000 + i}" for i in range(ROWS)]
DATES = [f"19{50 + i}-0{1 + i % 9}-1{i % 10}" for i in range(ROWS)]
NOTES = [f"mail user{i}@realmail.com today" for i in range(ROWS)]
CODES = [f"E{10 + i % 20}.9" for i in range(ROWS)]
ORPHAN = "orphan@realmail.com"
VALUES = {*EMAILS, *SSNS, *DATES, *NOTES, ORPHAN}

WHEN_RULES: dict[str, tuple[list[str], dict[str, Any]]] = {
    "hash": (EMAILS, {"strategy": "hash", "namespace": "n"}),
    "redact": (EMAILS, {"strategy": "redact"}),
    "truncate": (EMAILS, {"strategy": "truncate", "provider_config": {"length": 2}}),
    "faker": (
        EMAILS,
        {
            "strategy": "faker",
            "provider": "person_email",
            "deterministic": True,
            "namespace": "f",
            "pool_size": 500,
        },
    ),
    "fpe": (SSNS, {"strategy": "fpe", "namespace": "p"}),
    "date_shift": (
        DATES,
        {
            "strategy": "date_shift",
            "deterministic": True,
            "namespace": "d",
            "provider_config": {"min_days": 10, "max_days": 30, "date_format": "%Y-%m-%d"},
        },
    ),
    "shuffle": (EMAILS, {"strategy": "shuffle", "deterministic": True, "namespace": "s"}),
    "categorical": (
        EMAILS,
        {
            "strategy": "categorical",
            "deterministic": True,
            "namespace": "c",
            "provider_config": {"categories": ["a", "b"]},
        },
    ),
    "formula": (EMAILS, {"strategy": "formula", "provider_config": {"formula": "'x'"}}),
    "text_redact": (NOTES, {"strategy": "text_redact"}),
    "text_mask": (NOTES, {"strategy": "text_mask", "namespace": "t"}),
    "code_set": (
        CODES,
        {
            "strategy": "code_set",
            "deterministic": True,
            "namespace": "k",
            "provider_config": {"code_set": "icd10"},
        },
    ),
}


def _config(
    tmp: Path,
    tables: dict[str, tuple[pa.Table, list[dict[str, Any]]]],
    **extra: Any,
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {},
        "targets": {},
        "tables": [],
        "post_scan": {"integrity": True},
        **extra,
    }
    for name, (table, columns) in tables.items():
        path = tmp / f"{name}.parquet"
        pq.write_table(table, path)
        config["sources"][name] = {"type": "file", "format": "parquet", "path": str(path)}
        config["targets"][name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / f"{name}.out.parquet"),
        }
        listed = {c["name"] for c in columns}
        rest = [
            {"name": n, "strategy": "passthrough"} for n in table.column_names if n not in listed
        ]
        config["tables"].append({"name": name, "columns": [*columns, *rest]})
    return config, {name: table for name, (table, _) in tables.items()}


def _run(config: dict[str, Any], sources: dict[str, Any], **knobs: Any) -> dict[str, Any]:
    result = run_pipeline(config, sources=sources, engine_version="kept-rows", **knobs)
    return result.quality_metrics["post_scan_integrity"]


def _findings(report: dict[str, Any], section: str, table: str, column: str) -> list[Any]:
    return [f for f in report[section] if (f["table"], f["column"]) == (table, column)]


def _assert_left(report: dict[str, Any], table: str, column: str, rows: int) -> None:
    (policy,) = _findings(report, "policy_validation", table, column)
    assert policy["severity"] == "warning"
    assert policy["message"].startswith(f"{rows} rows keep their source value on purpose")
    assert not report["verdict"]["blocking"]
    messages = " ".join(
        f["message"] for k in ("residual_pii", "policy_validation") for f in report[k]
    )
    assert not [v for v in VALUES if v in messages]


def _gated(tmp: Path, values: Sequence[str], rule: dict[str, Any], covered: int) -> Any:
    table = pa.table({"v": values, "flag": ["y" if i < covered else "n" for i in range(ROWS)]})
    return _config(tmp, {"t": (table, [{"name": "v", **rule, "when": "flag == 'y'"}])})


@pytest.mark.parametrize("covered", [20, 4, 0])
@pytest.mark.parametrize("strategy", list(WHEN_RULES))
def test_a_when_rule_passes_and_warns_with_the_number_of_left_rows(
    tmp_path: Path, strategy: str, covered: int
) -> None:
    values, rule = WHEN_RULES[strategy]
    if strategy == "categorical" and covered == 0:
        values = EMAILS
    config, sources = _gated(tmp_path, values, rule, covered)
    _assert_left(_run(config, sources), "t", "v", ROWS - covered)


def test_a_detector_hit_on_left_rows_is_a_warning_that_can_be_dismissed(tmp_path: Path) -> None:
    config, sources = _gated(tmp_path, EMAILS, WHEN_RULES["hash"][1], 20)
    (finding,) = _findings(_run(config, sources), "residual_pii", "t", "v")
    assert (finding["severity"], finding["detector_id"]) == ("warning", "email")
    assert "20 rows" in finding["message"] and finding["sample_match_count"] == 20
    config["post_scan"]["dismissed"] = [
        {
            "table": "t",
            "column": "v",
            "detector_id": "email",
            "source": "regex",
            "model_id": None,
            "model_version": None,
            "strategy": "hash",
        }
    ]
    (after,) = _findings(_run(config, sources), "residual_pii", "t", "v")
    assert (after["severity"], after["dismissed"]) == ("info", True)


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
def test_a_when_rule_passes_with_a_sink(tmp_path: Path, mode: str) -> None:
    config, sources = _gated(tmp_path, EMAILS, WHEN_RULES["hash"][1], 20)
    sink = ParquetTransactionalSink(tmp_path / "published")
    _assert_left(_run(config, sources, sink=sink, execution_mode=mode), "t", "v", 20)


def test_a_when_rule_passes_on_the_chunked_route(tmp_path: Path) -> None:
    config, _ = _gated(tmp_path, EMAILS, WHEN_RULES["hash"][1], 20)
    result = run_pipeline(
        config,
        sources={"t": LazySource(tmp_path / "t.parquet")},
        sink=ParquetTransactionalSink(tmp_path / "published"),
        engine_version="kept-rows",
        auto_chunk_threshold_rows=1,
        chunk_size_rows=7,
    )
    assert result.quality_metrics["auto_chunk"]["mode"] == "chunked"
    _assert_left(result.quality_metrics["post_scan_integrity"], "t", "v", 20)


def _gate(config: dict[str, Any], sources: dict[str, pa.Table], **outputs: pa.Table) -> Any:
    gate = PostScanGate(config)
    gate.run_resident({**sources, **outputs}, sources, dict.fromkeys(sources, "mask"))
    return gate.report


@pytest.mark.parametrize("strategy", ["hash", "redact", "faker", "fpe", "shuffle", "formula"])
def test_covered_rows_that_keep_their_source_value_block(tmp_path: Path, strategy: str) -> None:
    values, rule = WHEN_RULES[strategy]
    config, sources = _gated(tmp_path, values, rule, 20)
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources)


def test_covered_rows_that_keep_a_detected_value_block_a_redact(tmp_path: Path) -> None:
    config, sources = _gated(tmp_path, EMAILS, {"strategy": "redact"}, 20)

    def output(kept_covered: int) -> pa.Table:
        values = [*EMAILS[:kept_covered], *["x"] * (20 - kept_covered), *EMAILS[20:]]
        return sources["t"].set_column(0, "v", pa.array(values))

    with pytest.raises(PostScanBlockedError):
        _gate(config, sources, t=output(12))
    _assert_left(_gate(config, sources, t=output(0)), "t", "v", 20)


KEYS = EMAILS[:30]
CHILD_KEYS = [*KEYS, None, ORPHAN]


def _family(
    tmp: Path,
    parent_rule: dict[str, Any],
    child_rule: dict[str, Any],
    policy: str = "preserve",
    keys: Sequence[str | None] = CHILD_KEYS,
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    parent = pa.table({"id": EMAILS, "flag": ["y" if i < 10 else "n" for i in range(ROWS)]})
    child = pa.table({"pid": pa.array(list(keys), pa.string())})
    relationship = {
        "parent": {"table": "p", "columns": ["id"]},
        "children": [{"table": "c", "columns": ["pid"]}],
        "orphan_policy": policy,
        "namespace": "n",
    }
    return _config(
        tmp,
        {
            "p": (parent, [{"name": "id", "namespace": "n", **parent_rule}]),
            "c": (child, [{"name": "pid", "namespace": "n", **child_rule}]),
        },
        relationships=[relationship],
    )


KEPT = {"strategy": "passthrough"}
HASH = {"strategy": "hash"}
GATED_HASH = {"strategy": "hash", "when": "flag == 'y'"}
FROM_PARENT = {"strategy": "from_parent"}


@pytest.mark.parametrize(
    ("child_rule", "mode"),
    [
        pytest.param(rule, mode, id=f"{rule['strategy']}-{mode}")
        for rule in (FROM_PARENT, KEPT)
        for mode in ("full_frame", "sequential", "out_of_core")
        # from_parent is not an out-of-core strategy.
        if (rule is KEPT) or mode != "out_of_core"
    ],
)
def test_a_child_of_a_kept_key_passes(
    tmp_path: Path, child_rule: dict[str, Any], mode: str
) -> None:
    config, sources = _family(tmp_path, KEPT, child_rule)
    knobs: dict[str, Any] = {"execution_mode": mode}
    if mode != "full_frame":
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "published")
    _assert_left(_run(config, sources, **knobs), "c", "pid", len(CHILD_KEYS))


@pytest.mark.parametrize("child_rule", [FROM_PARENT, KEPT], ids=["from_parent", "passthrough"])
def test_a_child_of_a_dismissed_key_passes(tmp_path: Path, child_rule: dict[str, Any]) -> None:
    config, sources = _family(tmp_path, KEPT, child_rule)
    config["post_scan"]["dismissed"] = [
        {
            "table": table,
            "column": column,
            "detector_id": "email",
            "source": "regex",
            "model_id": None,
            "model_version": None,
            "strategy": strategy,
        }
        for table, column, strategy in (
            ("p", "id", "passthrough"),
            ("c", "pid", child_rule["strategy"]),
        )
    ]
    report = _run(config, sources)
    assert [f["severity"] for f in report["residual_pii"] if f["detector_id"]] == ["info", "info"]
    _assert_left(report, "c", "pid", len(CHILD_KEYS))


def test_a_child_of_a_gated_parent_passes_and_counts_the_rows_it_keeps(tmp_path: Path) -> None:
    config, sources = _family(tmp_path, GATED_HASH, FROM_PARENT)
    report = _run(config, sources)
    _assert_left(report, "p", "id", 30)
    _assert_left(report, "c", "pid", 21)  # 20 keys of left parent rows and the orphan


def test_orphans_kept_by_the_policy_pass(tmp_path: Path) -> None:
    keys = [*EMAILS[:2], *[f"gone{i}@realmail.com" for i in range(20)]]
    config, sources = _family(tmp_path, HASH, FROM_PARENT, keys=keys)
    _assert_left(_run(config, sources), "c", "pid", 20)


@pytest.mark.parametrize("policy", ["preserve", "remap"])
def test_a_child_row_of_a_masked_key_that_keeps_its_value_blocks(
    tmp_path: Path, policy: str
) -> None:
    config, sources = _family(tmp_path, HASH, FROM_PARENT, policy)
    masked = sources["p"].set_column(0, "id", pa.array([f"masked-{i}-z" for i in range(ROWS)]))
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources, p=masked)


@pytest.mark.parametrize(("policy", "blocks"), [("remap", True), ("preserve", False)])
def test_an_unchanged_orphan_blocks_only_where_the_policy_masks_it(
    tmp_path: Path, policy: str, blocks: bool
) -> None:
    keys = [f"gone{i}@realmail.com" for i in range(20)]
    config, sources = _family(tmp_path, HASH, FROM_PARENT, policy, keys=keys)
    masked = sources["p"].set_column(0, "id", pa.array([f"masked-{i}-z" for i in range(ROWS)]))
    if blocks:
        with pytest.raises(PostScanBlockedError):
            _gate(config, sources, p=masked)
    else:
        _assert_left(_gate(config, sources, p=masked), "c", "pid", 20)


def test_a_composite_key_child_of_a_gated_parent_passes(tmp_path: Path) -> None:
    flags = ["y" if i < 10 else "n" for i in range(ROWS)]
    parent = pa.table({"a": EMAILS, "b": SSNS, "flag": flags})
    child = pa.table({"a": [*EMAILS[:30], None], "b": [*SSNS[:30], SSNS[0]]})
    gated = {"strategy": "hash", "when": "flag == 'y'"}
    columns = [{"name": "a", "namespace": "k", **gated}, {"name": "b", "namespace": "k", **gated}]
    config, sources = _config(
        tmp_path,
        {
            "p": (parent, columns),
            "c": (
                child,
                [
                    {"name": "a", "namespace": "k", **FROM_PARENT},
                    {"name": "b", "namespace": "k", **FROM_PARENT},
                ],
            ),
        },
        relationships=[
            {
                "parent": {"table": "p", "columns": ["a", "b"]},
                "children": [{"table": "c", "columns": ["a", "b"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ],
    )
    report = _run(config, sources)
    _assert_left(report, "c", "a", 20)
    _assert_left(report, "c", "b", 20)


def test_a_column_another_rule_writes_is_judged_in_full() -> None:
    config = {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "a", "strategy": "redact", "when": "flag == 'y'"},
                    {
                        "name": "g",
                        "strategy": "joint_mask",
                        "provider_config": {"columns": ["g", "a"]},
                    },
                    {"name": "b", "strategy": "redact", "when": "flag == 'y'"},
                ],
            }
        ]
    }
    origins = ValueOrigins(config, {}, get_default_registry())
    assert origins.row_rule("t", "a") is None
    rule = origins.row_rule("t", "b")
    assert rule is not None and rule.when == "flag == 'y'"


def test_rows_the_run_removed_are_taken_out_of_the_output_mask(tmp_path: Path) -> None:
    config, sources = _gated(tmp_path, EMAILS, {"strategy": "redact"}, 20)
    gate = PostScanGate(config)
    gate.note_quarantined("t", sources["t"], [25])
    output = pa.table({"v": ["x"] * 20 + EMAILS[20:25] + EMAILS[26:], "flag": ["n"] * (ROWS - 1)})
    gate.run_resident({"t": output}, sources, {"t": "mask"})
    (finding,) = _findings(gate.report, "residual_pii", "t", "v")
    assert (finding["severity"], finding["sample_match_count"]) == ("warning", 19)


@pytest.mark.parametrize(("left", "severity"), [(3, "warning"), (0, "fail")])
def test_an_ner_hit_on_left_rows_is_not_promoted(
    monkeypatch: pytest.MonkeyPatch, left: int, severity: str
) -> None:
    """The NER score is stubbed, so the grade is checked without a spaCy model."""
    score = SimpleNamespace(hit_cells=3, rate=1.0, bucket="all", hit=True)
    monkeypatch.setattr(
        _model_findings,
        "ner_rates",
        lambda series, model: {"person_name": score} if "Ada" in set(series.dropna()) else {},
    )
    monkeypatch.setattr(_model_findings, "pipeline_version", lambda model: "3.8.0")
    detectors = DetectorSet(("regex", "ner"), None, ModelRef("en_core_web_sm", "3.8.0"))
    config = {
        "tables": [{"name": "t", "columns": [{"name": "notes", "strategy": "hash"}]}],
        "post_scan": {"integrity": True, "ner_findings": "fail"},
    }
    frame = pd.DataFrame({"notes": ["Ada"] * 3})
    mask = np.arange(3) < left
    report = run_post_mask(
        {"t": frame.copy()},
        {"t": frame},
        config=config,
        detectors=detectors,
        _kept={("t", "notes"): KeptRows(mask, mask)},
    )
    (finding,) = [f for f in report["residual_pii"] if f["source"] == "ner"]
    assert (finding["severity"], finding["promoted"]) == (severity, severity == "fail")


def test_covered_rows_left_unchanged_block_where_no_detector_reads_them(tmp_path: Path) -> None:
    words = [f"word {i}" for i in range(ROWS)]
    config, sources = _gated(tmp_path, words, {"strategy": "redact"}, 20)
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources)


def test_a_child_of_a_parent_with_transforms_is_judged_in_full(tmp_path: Path) -> None:
    """The run masks a transformed parent's rows, which are not the rows the gate reads, so a
    key that looks like an orphan of the source cannot be shown to be one."""
    keys = [f"derived-{i}-z" for i in range(20)]
    config, sources = _family(tmp_path, HASH, FROM_PARENT, keys=keys)
    parent = next(t for t in config["tables"] if t["name"] == "p")
    parent["transforms"] = [{"op": "derive", "column": "id", "expression": "flag"}]
    masked = sources["p"].set_column(0, "id", pa.array([f"masked-{i}-z" for i in range(ROWS)]))
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources, p=masked)


_DAY = dt.datetime(2020, 1, 1)


_NOON = dt.datetime(2020, 1, 1, 12, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize(
    ("parent", "child", "orphan"),
    [
        # Text, integers and dates: the run's equality is exact, so an orphan is one.
        (pa.array(["a"]), pa.array(["a"]).dictionary_encode(), False),
        (pa.array(["a"]), pa.array(["b"], pa.large_string()), True),
        (pa.array([7], pa.int32()), pa.array([7], pa.int64()), False),
        (pa.array([7]), pa.array(["7"]), True),
        (pa.array([_DAY.date()]), pa.array([_DAY.date()], pa.date64()), False),
        (pa.array([_DAY.date()]), pa.array([dt.date(2021, 1, 1)]), True),
        # Any other type is judged in full: nothing is left on the strength of a key.
        (pa.array([Decimal("7.00")], pa.decimal128(5, 2)), pa.array([8]), False),
        (pa.array([7.0]), pa.array([8]), False),
        (pa.array([True]), pa.array([0]), False),
        (pa.array([b"a"]), pa.array([b"b"]), False),
        (pa.array([_DAY], pa.timestamp("us")), pa.array(["2020-01-01"]), False),
        (
            pa.array([_NOON], pa.timestamp("ns", tz="UTC")),
            pa.array([_NOON], pa.timestamp("us", tz="Europe/Paris")),
            False,
        ),
        (
            pa.array([_NOON], pa.timestamp("s", tz="+05:00")),
            pa.array([_NOON], pa.timestamp("ms", tz="UTC")),
            False,
        ),
    ],
    ids=[
        "text",
        "text-orphan",
        "int",
        "int-text",
        "date",
        "date-orphan",
        "decimal",
        "float",
        "bool",
        "binary",
        "timestamp",
        "zone-name",
        "zone-offset",
    ],
)
def test_child_keys_match_as_the_run_matches_them(
    parent: pa.Array, child: pa.Array, orphan: bool
) -> None:
    config = {
        "tables": [
            {"name": "p", "columns": [{"name": "id", "strategy": "redact"}]},
            {"name": "c", "columns": [{"name": "pid", "strategy": "from_parent"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "preserve",
            }
        ],
    }
    sources = {"p": pa.table({"id": parent}), "c": pa.table({"pid": child})}
    kept = KeptState(config).rows(
        ["p", "c"], sources, lambda name, table, raw: from_table(name, table), False
    )
    assert (("c", "pid") in kept) is orphan


@pytest.mark.parametrize(("covered", "advised"), [(20, False), (0, True)])
def test_only_a_fully_kept_column_is_told_to_add_a_dismissal(
    tmp_path: Path, covered: int, advised: bool
) -> None:
    """A dismissal names a column, not rows, so it would also cover the replaced ones."""
    config, sources = _gated(tmp_path, EMAILS, WHEN_RULES["hash"][1], covered)
    (finding,) = _findings(_run(config, sources), "residual_pii", "t", "v")
    assert ("add a post_scan.dismissed entry" in finding["message"]) is advised
    assert ("would also cover the rows the rule replaces" in finding["message"]) is not advised
