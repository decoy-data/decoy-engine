"""A config that keeps rows on purpose passes the post-scan, and the check stays strict.

Rows outside a `when:` condition keep their source value, and so does a child key whose whole key
chain keeps every row. Each such column gets a warning with the number of rows. Any other child
key is judged in full. A row a rule replaces that still holds its source value is judged as in a
column with no such rows, and under a rule that replaces the whole value one detected survivor
blocks. All values are made up.

Mutations: judge the left rows too; treat every row of a gated column as left; keep a child column
whose chain replaces some rows; keep a composite key with null parts; need more than one survivor.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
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
from decoy_engine.execution.pipeline.post_scan._sources import GateSources
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.profile import LazySource
from decoy_engine.profiling.model_pack import DetectorSet
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.verification.postmask import (
    KeptRows,
    PostScanBlockedError,
    _model_findings,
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
    assert (
        "20 matches among 20 kept rows" in finding["message"]
        and finding["sample_match_count"] == 20
    )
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


@pytest.mark.parametrize("strategy", ["hash", "redact"])
@pytest.mark.parametrize("covered", [20, ROWS], ids=["some rows left", "every row covered"])
def test_one_covered_survivor_blocks_a_whole_value_rule(
    tmp_path: Path, strategy: str, covered: int
) -> None:
    config, sources = _gated(tmp_path, EMAILS, WHEN_RULES[strategy][1], covered)

    def output(survivors: int) -> pa.Table:
        masked = ["x"] * (covered - survivors)
        values = [*EMAILS[:survivors], *masked, *EMAILS[covered:]]
        return sources["t"].set_column(0, "v", pa.array(values))

    with pytest.raises(PostScanBlockedError) as caught:
        _gate(config, sources, t=output(1))
    (failed, *_) = [f for f in caught.value.report["residual_pii"] if f["severity"] == "fail"]
    assert failed["sample_match_count"] == 1 and failed["detector_id"] == "email"
    assert EMAILS[0] not in failed["message"]
    assert not _gate(config, sources, t=output(0))["verdict"]["blocking"]


@pytest.mark.parametrize(
    "rule",
    [WHEN_RULES["categorical"][1], WHEN_RULES["shuffle"][1], WHEN_RULES["fpe"][1]],
    ids=["categorical", "shuffle", "fpe"],
)
def test_a_rule_that_may_return_a_value_stays_on_the_threshold(
    tmp_path: Path, rule: dict[str, Any]
) -> None:
    config, sources = _gated(tmp_path, EMAILS, rule, 20)
    output = sources["t"].set_column(0, "v", pa.array([EMAILS[0], *["x"] * 19, *EMAILS[20:]]))
    assert not _gate(config, sources, t=output)["verdict"]["blocking"]


def test_a_left_row_warning_gives_the_number_of_matches(tmp_path: Path) -> None:
    values = [*EMAILS[:10], *EMAILS[:30], *[None] * 20]
    table = pa.table({"v": values, "flag": ["y"] * 10 + ["n"] * 50})
    config, sources = _config(
        tmp_path, {"t": (table, [{"name": "v", "strategy": "redact", "when": "flag == 'y'"}])}
    )
    (finding,) = _findings(_run(config, sources), "residual_pii", "t", "v")
    assert "30 matches among 50 kept rows" in finding["message"]
    assert finding["sample_match_count"] == 30


def test_a_failure_still_states_the_number_of_kept_rows(tmp_path: Path) -> None:
    words = [f"word {i}" for i in range(ROWS)]
    config, sources = _gated(tmp_path, words, {"strategy": "redact"}, 30)
    with pytest.raises(PostScanBlockedError) as caught:
        _gate(config, sources)
    (policy,) = _findings(caught.value.report, "policy_validation", "t", "v")
    assert policy["severity"] == "fail"
    assert "10 other rows are kept on purpose" in policy["message"]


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


def _assert_judged_in_full(report: dict[str, Any], table: str, column: str) -> None:
    (policy,) = _findings(report, "policy_validation", table, column)
    assert policy["severity"] == "info"
    assert "on purpose" not in policy["message"]


def test_a_child_of_a_gated_parent_is_judged_in_full(tmp_path: Path) -> None:
    config, sources = _family(tmp_path, GATED_HASH, FROM_PARENT)
    report = _run(config, sources)
    _assert_left(report, "p", "id", 30)
    _assert_judged_in_full(report, "c", "pid")


def test_a_blocked_child_of_a_gated_parent_is_told_where_to_look(tmp_path: Path) -> None:
    config, sources = _family(tmp_path, GATED_HASH, FROM_PARENT, keys=EMAILS[10:30])
    with pytest.raises(PostScanBlockedError) as caught:
        _run(config, sources)
    report = caught.value.report
    failed = [
        f
        for section in ("residual_pii", "policy_validation")
        for f in _findings(report, section, "c", "pid")
        if f["severity"] == "fail"
    ]
    assert failed
    for finding in failed:
        assert "The parent key p.id has a 'when:' condition" in finding["message"]
        assert not [v for v in VALUES if v in finding["message"]]


def test_orphans_among_masked_keys_are_judged_in_full(tmp_path: Path) -> None:
    keys = [*EMAILS[:2], *[f"gone{i}@realmail.com" for i in range(20)]]
    config, sources = _family(tmp_path, HASH, FROM_PARENT, keys=keys)
    _assert_judged_in_full(_run(config, sources), "c", "pid")


def _masked_parent(sources: dict[str, pa.Table]) -> pa.Table:
    return sources["p"].set_column(0, "id", pa.array([f"masked-{i}-z" for i in range(ROWS)]))


@pytest.mark.parametrize("policy", ["preserve", "warn", "remap"])
def test_a_child_row_of_a_masked_key_that_keeps_its_value_blocks(
    tmp_path: Path, policy: str
) -> None:
    config, sources = _family(tmp_path, HASH, FROM_PARENT, policy)
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources, p=_masked_parent(sources))


def test_unchanged_remap_orphans_block_when_the_parent_condition_selects_no_row(
    tmp_path: Path,
) -> None:
    keys = [f"gone{i}@realmail.com" for i in range(20)]
    none = {"strategy": "hash", "when": "flag == 'z'"}
    config, sources = _family(tmp_path, none, FROM_PARENT, "remap", keys=keys)
    with pytest.raises(PostScanBlockedError):
        _gate(config, sources)


@pytest.mark.parametrize("policy", ["preserve", "warn", "remap"])
def test_a_child_of_a_kept_key_is_kept_whole_under_every_policy(
    tmp_path: Path, policy: str
) -> None:
    config, sources = _family(tmp_path, KEPT, FROM_PARENT, policy)
    _assert_left(_gate(config, sources), "c", "pid", len(CHILD_KEYS))


@pytest.mark.parametrize("first", [KEPT, HASH], ids=["kept first", "masked first"])
def test_a_child_of_two_parents_with_different_answers_is_judged_in_full(
    tmp_path: Path, first: dict[str, Any]
) -> None:
    second = HASH if first is KEPT else KEPT
    config, sources = _family(tmp_path, first, FROM_PARENT)
    config["tables"].insert(
        0, {"name": "q", "columns": [{"name": "id", "namespace": "n", **second}]}
    )
    sources["q"] = pa.table({"id": EMAILS})
    config["relationships"].insert(
        0, {**config["relationships"][0], "parent": {"table": "q", "columns": ["id"]}}
    )
    assert (
        KeptState(config).rows(list(sources), sources, GateSources(sources, {}, {})).keys() == set()
    )


@pytest.mark.parametrize(
    ("second_part", "whole"), [(SSNS[0], True), (None, False)], ids=["complete", "null part"]
)
def test_a_composite_child_is_kept_whole_only_without_null_parts(
    second_part: str | None, whole: bool
) -> None:
    config = {
        "tables": [
            {"name": "p", "columns": [{"name": c, "strategy": "passthrough"} for c in "ab"]},
            {"name": "c", "columns": [{"name": c, "strategy": "from_parent"} for c in "ab"]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["a", "b"]},
                "children": [{"table": "c", "columns": ["a", "b"]}],
                "orphan_policy": "preserve",
            }
        ],
    }
    child = pa.table({"a": [EMAILS[0], EMAILS[1]], "b": [SSNS[0], second_part]})
    sources = {"p": pa.table({"a": EMAILS, "b": SSNS}), "c": child}
    kept = KeptState(config).rows(["p", "c"], sources, GateSources(sources, {}, {}))
    assert (("c", "a") in kept) is whole


def test_a_composite_key_child_of_a_gated_parent_is_judged_in_full(tmp_path: Path) -> None:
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
    _assert_judged_in_full(report, "c", "a")
    _assert_judged_in_full(report, "c", "b")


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
        _kept={("t", "notes"): KeptRows.of(mask, mask)},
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


@pytest.mark.parametrize(("covered", "advised"), [(20, False), (0, True)])
def test_only_a_fully_kept_column_is_told_to_add_a_dismissal(
    tmp_path: Path, covered: int, advised: bool
) -> None:
    """A dismissal names a column, not rows, so it would also cover the replaced ones."""
    config, sources = _gated(tmp_path, EMAILS, WHEN_RULES["hash"][1], covered)
    (finding,) = _findings(_run(config, sources), "residual_pii", "t", "v")
    assert ("add a post_scan.dismissed entry" in finding["message"]) is advised
    assert ("would also cover the rows the rule replaces" in finding["message"]) is not advised


def _one_survivor(tmp: Path, rule: dict[str, Any], values: list[str], survivors: int = 1) -> Any:
    """The gate over 20 covered rows of which `survivors` kept their source value."""
    config, sources = _gated(tmp, values, rule, 20)
    out = [*values[:survivors], *["x"] * (20 - survivors), *values[20:]]
    return _gate(config, sources, t=sources["t"].set_column(0, "v", pa.array(out)))


def _text_redact(*detectors: str) -> dict[str, Any]:
    return {"strategy": "text_redact", "provider_config": {"detectors": list(detectors)}}


@pytest.mark.parametrize(
    ("rule", "values"),
    [
        (_text_redact("email"), EMAILS),
        (_text_redact(), EMAILS),
        (_text_redact("email"), NOTES),
        ({"strategy": "tokenize"}, EMAILS),
    ],
    ids=["listed detector", "every detector", "span inside text", "tokenize"],
)
def test_one_survivor_blocks_where_the_rule_cannot_return_it(
    tmp_path: Path, rule: dict[str, Any], values: list[str]
) -> None:
    with pytest.raises(PostScanBlockedError) as caught:
        _one_survivor(tmp_path, rule, values)
    (failed, *_) = [f for f in caught.value.report["residual_pii"] if f["severity"] == "fail"]
    assert (failed["detector_id"], failed["sample_match_count"]) == ("email", 1)
    assert failed["match_rate"] == pytest.approx(1 / 20)  # one survivor among 20 covered cells
    assert not _one_survivor(tmp_path, rule, values, 0)["verdict"]["blocking"]


@pytest.mark.parametrize(
    ("rule", "values"),
    [
        (_text_redact("ssn"), EMAILS),
        ({"strategy": "bucketize", "provider_config": {"width": 10, "format": "lower"}}, SSNS),
    ],
    ids=["detector the rule does not list", "bucketize boundary value"],
)
def test_one_survivor_the_rule_may_return_stays_on_the_threshold(
    tmp_path: Path, rule: dict[str, Any], values: list[str]
) -> None:
    assert not _one_survivor(tmp_path, rule, values)["verdict"]["blocking"]


def test_no_row_array_is_held_for_a_column(tmp_path: Path) -> None:
    config, sources = _family(tmp_path, GATED_HASH, FROM_PARENT)
    kept = KeptState(config).rows(list(sources), sources, GateSources(sources, {}, {}))
    child = kept[("c", "pid")]
    assert (child.parent, child.masks) == ("p.id", None)
    for entry in kept.values():
        assert not [v for v in vars(entry).values() if isinstance(v, np.ndarray)]


_DAYS = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(ROWS)]
_FLAGS = ["y" if i < 20 else (None if i < 30 else "n") for i in range(ROWS)]


@pytest.mark.parametrize(
    ("column", "when", "kept"),
    [
        (pa.array(_DAYS, pa.date32()), "seen >= '2024-01-21'", 20),
        (pa.array(_DAYS, pa.date32()), "seen >= '2024-01-11' and seen < '2024-01-31'", 20),
        (pa.array(_DAYS, pa.date32()), "seen in ['2024-01-01', '2024-01-02']", 38),
        (pa.array(_DAYS, pa.date32()).cast(pa.timestamp("us")), "seen < '2024-01-11'", 30),
        (pa.array(_FLAGS), "seen == 'y'", 20),
        (pa.array(_FLAGS), "seen != 'y'", 20),
        (pa.array(_FLAGS), "not (seen == 'y')", 20),
        (pa.array(_FLAGS), "seen not in ['y', 'n']", 30),
        (pa.array(_DAYS[:30] + [None] * 10, pa.date32()), "seen < '2024-01-21'", 20),
    ],
    ids=[
        "day",
        "day range",
        "day list",
        "timestamp",
        "equal",
        "differs",
        "not",
        "not in",
        "blank day",
    ],
)
@pytest.mark.parametrize("sink", [False, True], ids=["resident", "staged"])
def test_the_kept_rows_are_those_the_run_left(
    tmp_path: Path, column: pa.Array, when: str, kept: int, sink: bool
) -> None:
    table = pa.table({"v": EMAILS, "seen": column})
    config, sources = _config(
        tmp_path, {"t": (table, [{"name": "v", "strategy": "redact", "when": when}])}
    )
    knobs: dict[str, Any] = {}
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "published")
    _assert_left(_run(config, sources, **knobs), "t", "v", kept)
