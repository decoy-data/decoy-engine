"""A linked job that the memory rule lets run is still judged by the output check: a planted
leak or a broken link blocks it before anything is published, with a sink and without.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import ExecutionError
from decoy_engine.execution.pipeline.post_scan import _gate
from decoy_engine.profile import build_lazy_source
from decoy_engine.vault import vault_writer_for_config
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution.test_memory_notice import (
    GIB,
    _ceiling,
    _linked,
    _relaxed,
    _secret,  # noqa: F401 - the autouse mask secret of the linked jobs
)

# Each class of job the memory rule lets through, and what its run is given.
_CLASSES: dict[str, dict[str, Any]] = {
    "vault": {"cycle": True, "vault": True},
    "vault_out_of_core": {"vault": True},
    "cycle": {"cycle": True},
    "cycle_lazy_unpriceable": {"cycle": True, "lazy": True},
    "cycle_lazy_filter": {"cycle": True, "lazy": True, "filter": True},
    "checked_lazy_filter": {"lazy": True, "filter": True, "run": {"fidelity_report": True}},
    "validated_lazy_filter": {"lazy": True, "filter": True, "run": {"post_validation": True}},
    "vault_lazy_filter": {"cycle": True, "vault": True, "lazy": True, "filter": True},
}


def _plant(monkeypatch: pytest.MonkeyPatch, fault: str, source: pa.Table) -> list[str]:
    """Replace one output column before the output check reads it: the child's masked key by an
    unknown one (a broken link), or the child's masked non-key column `note` by its source values
    (a handler that left it unchanged, with every link still valid). A route that judges its
    tables as it holds them is given the fault before the judge; the others before the check."""
    planted: list[str] = []

    def plant(outputs: Mapping[str, pa.Table]) -> dict[str, pa.Table]:
        child = outputs["c"]
        name = "pid" if fault == "broken_link" else "note"
        at = child.schema.get_field_index(name)
        values = (
            ["no-parent"] * child.num_rows
            if fault == "broken_link"
            else source.column(name).to_pylist()[: child.num_rows]
        )
        planted.append(fault)
        column = pa.array(values, child.schema.field(name).type)
        return {**outputs, "c": child.set_column(at, name, column)}

    def patch(entry: str) -> None:
        real = getattr(_gate.PostScanGate, entry)

        def planted_call(self: Any, outputs: Mapping[str, pa.Table], *args: Any, **kw: Any) -> None:
            real(self, plant(outputs), *args, **kw)

        monkeypatch.setattr(_gate.PostScanGate, entry, planted_call)

    patch("run_resident")
    if fault == "unchanged":
        patch("judge_resident")
    return planted


# A run with a vault takes no sink, so that pair is not a job.
_RUNS = [
    (name, with_sink)
    for name, case in _CLASSES.items()
    for with_sink in (False, True)
    if not (with_sink and case.get("vault"))
]
# An integrity run with such a sink is refused before it starts.
_REFUSED_BEFORE_WORK = (
    "post_scan_integrity_sink_unreadable",
    "post_scan_integrity_transforms_unsupported",
)


@pytest.mark.parametrize("fault", ["broken_link", "unchanged"])
@pytest.mark.parametrize(
    ("name", "with_sink"), _RUNS, ids=[f"{n}-{'sink' if s else 'no_sink'}" for n, s in _RUNS]
)
def test_a_planted_fault_blocks_before_anything_is_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, fault: str, with_sink: bool
) -> None:
    case = _CLASSES[name]
    config, tables = _linked(tmp_path, cycle=case.get("cycle", False))
    # A masked column that is in no key, for the unchanged case to leave as it was.
    tables["c"] = tables["c"].append_column(
        "note", pa.array([f"note{i}" for i in range(tables["c"].num_rows)])
    )
    pq.write_table(tables["c"], tmp_path / "c.parquet")
    config["tables"][1]["columns"].append({"name": "note", "strategy": "hash", "namespace": "note"})
    config = PipelineConfig.model_validate(config).model_dump()
    if case.get("vault"):
        config["tables"][0]["columns"][0]["vault"] = True
    if case.get("filter"):
        config["tables"][1]["transforms"] = [{"op": "limit", "n": tables["c"].num_rows}]
    if fault == "unchanged":
        config["post_scan"] = {"enabled": True, "integrity": True}
    _ceiling(monkeypatch, 64 * GIB)
    extra = dict(case.get("run", {}))
    sources: Any = tables
    if case.get("lazy"):
        sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
    if case.get("vault"):
        extra["vault_writer"] = vault_writer_for_config(config)
    sink, target = b6a.real_sink(tmp_path, "out")
    if with_sink:
        extra["sink"] = sink
    planted = _plant(monkeypatch, fault, tables["c"])

    with pytest.raises(Exception) as blocked:
        _relaxed(config, sources, **extra)

    code = str(getattr(blocked.value, "code", ""))
    if isinstance(blocked.value, PostScanBlockedError):
        assert set(planted) == {fault}
        if fault == "unchanged":  # the finding is the column's own, and the link stays valid
            report = blocked.value.report
            failed = {f["column"] for f in report["policy_validation"] if f["severity"] == "fail"}
            assert failed == {"note"}
            assert not [f for f in report["fk_preservation"] if f["severity"] == "fail"]
    else:
        assert code in _REFUSED_BEFORE_WORK, blocked.value
        assert with_sink and fault == "unchanged"
    assert not list(target.rglob("*.parquet"))


# The rule that lets a held job run leaves a loader job where it was. Each expectation is what
# the engine without the rule (27ca38408) answers for the same job.
_LOADER_REFUSED: dict[str, dict[str, Any]] = {
    "cycle": {"cycle": True},
    "fidelity": {"run": {"fidelity_report": True}},
    "post_validation": {"run": {"post_validation": True}},
    "vault_cycle": {"cycle": True, "vault": True},
    "vault": {"vault": True},
    "vault_child_loader": {"vault": True, "supplied": ("p",)},
}


def _loader_run(tmp_path: Path, case: Mapping[str, Any], *, filtered: bool) -> Any:
    config, tables = _linked(tmp_path, cycle=case.get("cycle", False))
    config["post_scan"] = {"enabled": True, "integrity": True}
    if case.get("vault"):
        config["tables"][0]["columns"][0]["vault"] = True
    if filtered:
        config["tables"][1]["transforms"] = [{"op": "limit", "n": tables["c"].num_rows}]
    extra = dict(case.get("run", {}))
    extra["source_loader"] = tables.__getitem__
    extra["source_loader_schemas"] = {n: t.schema for n, t in tables.items()}
    if case.get("vault"):
        extra["vault_writer"] = vault_writer_for_config(config)
    return _relaxed(config, {n: tables[n] for n in case.get("supplied", ())}, **extra)


@pytest.mark.parametrize("filtered", [False, True], ids=["whole", "filtered"])
@pytest.mark.parametrize("name", list(_LOADER_REFUSED))
def test_a_loader_job_refused_before_the_rule_is_still_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, filtered: bool
) -> None:
    _ceiling(monkeypatch, 64 * GIB)
    with pytest.raises(ExecutionError) as refused:
        _loader_run(tmp_path, _LOADER_REFUSED[name], filtered=filtered)
    assert refused.value.code == "fk_full_frame_oom_risk_rejected"
    assert str(refused.value) == "FK full frame OOM risk rejected."


@pytest.mark.parametrize("filtered", [False, True], ids=["whole", "filtered"])
def test_a_loader_job_that_ran_before_the_rule_is_checked_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filtered: bool
) -> None:
    _ceiling(monkeypatch, 64 * GIB)
    result, events = _loader_run(tmp_path, {}, filtered=filtered)
    # The whole read takes out-of-core, which leaves the check deferred and says so. With a
    # filter it takes the sequential route, which reads the tables back and checks them.
    assert ("post_scan_gate_deferred" in result.quality_metrics) is not filtered
    assert not events.notices()


@pytest.mark.parametrize("fault", ["broken_link", "unchanged"])
def test_a_planted_fault_blocks_a_held_self_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    ids = [f"C{i:08d}" for i in range(2048)]
    table = pa.table({"id": ids, "pid": ids[1:] + ids[:1], "note": [f"note{i}" for i in ids]})
    pq.write_table(table, tmp_path / "c.parquet")
    end = {"table": "c", "columns": ["id"]}
    link = {"table": "c", "columns": ["pid"]}
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1, "mask_secret_ref": "env:NOTICE_SECRET"},
            "sources": {
                "c": {"type": "file", "format": "parquet", "path": str(tmp_path / "c.parquet")}
            },
            "tables": [
                {
                    "name": "c",
                    "columns": [
                        {"name": n, "strategy": "hash", "namespace": "n", "vault": n == "id"}
                        for n in ("id", "pid")
                    ]
                    + [{"name": "note", "strategy": "hash", "namespace": "note"}],
                }
            ],
            "targets": {
                "c": {"type": "file", "format": "parquet", "path": str(tmp_path / "oc.parquet")}
            },
            "relationships": [
                {"parent": end, "children": [link], "orphan_policy": "preserve", "namespace": "n"}
            ],
        }
    ).model_dump()
    if fault == "unchanged":
        config["post_scan"] = {"enabled": True, "integrity": True}
    _ceiling(monkeypatch, 64 * GIB)
    planted = _plant(monkeypatch, fault, table)
    with pytest.raises(PostScanBlockedError):
        _relaxed(config, {"c": table}, vault_writer=vault_writer_for_config(config))
    assert set(planted) == {fault}
