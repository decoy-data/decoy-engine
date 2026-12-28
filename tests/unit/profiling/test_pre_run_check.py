"""The pre-run check of unmasked sensitive columns (PRE-RUN-CHECK), from a file to the verdict.

Each test scans real files and judges the result with the one entry point a caller uses,
`check_unmasked_columns`. The expectations come from the check's promise: it names the table, the
column, the kinds and the strategy of each sensitive column that stays unmasked, holds no value,
and never stops anything unless `pre_scan.on_findings: fail` asks for it.
"""

from __future__ import annotations

import copy
import csv
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons, run_pipeline, scan_set_to_dict, scan_sources
from decoy_engine.config import PipelineConfig
from decoy_engine.plan._compile import _hash_config
from decoy_engine.profiling import PreScanVerdict, evaluate_pre_scan
from decoy_engine.verification import check_unmasked_columns, run_post_mask

_N = 40
_SSNS = [f"{501 + i % 90}-22-{3000 + i}" for i in range(_N)]
_EMAILS = [f"user{i}@realmail.com" for i in range(_N)]
_CARDS = ["4111111111111111", "4012888888881881", "5555555555554444", "5105105105105100"]
_DATES = [f"19{50 + i % 40}-0{1 + i % 9}-1{i % 9}" for i in range(_N)]
_FRAME = pd.DataFrame(
    {
        "ssn": _SSNS,
        "email": _EMAILS,
        "card": [_CARDS[i % 4] for i in range(_N)],
        "country": ["US" if i % 2 else "DE" for i in range(_N)],
    }
)
_VALUES = [*_SSNS, *_EMAILS, *_CARDS]


def _scan(frame: pd.DataFrame, tmp_path: Path, fmt: str = "csv") -> dict[str, Any]:
    path = tmp_path / f"people.{fmt}"
    source: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        frame.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)
        source["has_header"] = True
    elif fmt == "parquet":
        frame.to_parquet(path, index=False)
    else:
        widths = [int(frame[c].str.len().max()) for c in frame.columns]
        lines = [
            "".join(str(v).ljust(w) for v, w in zip(row, widths, strict=True))
            for row in frame.itertuples(index=False)
        ]
        path.write_text("\n".join(lines) + "\n")
        source["layout"] = {
            "columns": [
                {"name": c, "start": sum(widths[:i]), "width": w}
                for i, (c, w) in enumerate(zip(frame.columns, widths, strict=True))
            ]
        }
    return scan_set_to_dict(scan_sources({"people": source}), detail=False)


def _rule(name: str, strategy: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **more}


def _kept(*names: str) -> list[dict[str, Any]]:
    return [_rule(n, "passthrough") for n in names]


def _config(*columns: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"version": 2, "tables": [{"name": "people", "columns": list(columns)}], **extra}


def _all_kept(**extra: Any) -> dict[str, Any]:
    return _config(*_kept("ssn", "email", "card", "country"), **extra)


def _named(verdict: PreScanVerdict) -> dict[str, tuple[list[str], str | None, bool]]:
    return {
        f.column: ([k.detector_id for k in f.kinds], f.strategy, f.partial)
        for f in verdict.findings
    }


def _entry(finding: Any, kind: Any) -> dict[str, Any]:
    """The `post_scan.dismissed` entry a caller prints for one finding and kind."""
    entry = {
        "table": finding.table,
        "column": finding.column,
        "detector_id": kind.detector_id,
        "source": kind.source,
        "strategy": finding.confirm_strategy,
    }
    if kind.model_id is not None:
        entry |= {"model_id": kind.model_id, "model_version": kind.model_version}
    return entry


def _entries(verdict: PreScanVerdict, column: str) -> list[dict[str, Any]]:
    return [_entry(f, k) for f in verdict.findings if f.column == column for k in f.kinds]


def test_kept_columns_are_named_with_kinds_and_strategy(tmp_path: Path) -> None:
    config = _all_kept()
    before = copy.deepcopy(config)
    verdict = check_unmasked_columns(config, _scan(_FRAME, tmp_path))
    named = _named(verdict)
    assert sorted(named) == ["card", "email", "ssn"]
    assert "ssn" in named["ssn"][0] and "email" in named["email"][0] and "pan" in named["card"][0]
    assert {(s, p) for _, s, p in named.values()} == {("passthrough", False)}
    assert (verdict.status, verdict.blocking) == ("warned", False)
    assert config == before


def test_a_column_without_a_rule_has_no_strategy(tmp_path: Path) -> None:
    verdict = check_unmasked_columns(_config(), _scan(_FRAME, tmp_path))
    assert {f.strategy for f in verdict.findings} == {None}
    assert sorted(_named(verdict)) == ["card", "email", "ssn"]


def test_masked_columns_give_no_finding(tmp_path: Path) -> None:
    config = _config(_rule("ssn", "redact"), _rule("email", "hash"), _rule("card", "redact"))
    verdict = check_unmasked_columns(config, _scan(_FRAME, tmp_path))
    assert (verdict.status, verdict.findings) == ("passed", ())


def test_a_rule_with_when_is_named_as_partial(tmp_path: Path) -> None:
    config = _config(
        _rule("ssn", "redact"),
        _rule("card", "redact"),
        _rule("email", "redact", when="country == 'US'"),
    )
    named = _named(check_unmasked_columns(config, _scan(_FRAME, tmp_path)))
    assert list(named) == ["email"]
    assert named["email"][1:] == ("redact", True)


@pytest.mark.parametrize("fmt", ["parquet", "fixed_width"])
def test_every_file_format_gives_the_findings_of_the_csv(tmp_path: Path, fmt: str) -> None:
    expected = _named(check_unmasked_columns(_all_kept(), _scan(_FRAME, tmp_path)))
    got = _named(check_unmasked_columns(_all_kept(), _scan(_FRAME, tmp_path, fmt)))
    assert got == expected


@pytest.mark.parametrize("on_findings", [None, "fail"])
def test_a_confirmed_column_passes_and_the_others_stay_named(
    tmp_path: Path, on_findings: str | None
) -> None:
    core = _scan(_FRAME, tmp_path)
    extra = {} if on_findings is None else {"pre_scan": {"on_findings": on_findings}}
    config = _all_kept(**extra)
    entries = _entries(check_unmasked_columns(config, core), "ssn")
    assert entries
    config["post_scan"] = {"dismissed": entries}
    verdict = check_unmasked_columns(config, core)
    assert sorted(_named(verdict)) == ["card", "email"]
    assert verdict.covered == 1
    assert verdict.to_check().counts.passed == 1
    assert verdict.status == ("failed" if on_findings == "fail" else "warned")


def test_confirming_every_column_passes_under_on_findings_fail(tmp_path: Path) -> None:
    core = _scan(_FRAME, tmp_path)
    config = _all_kept(pre_scan={"on_findings": "fail"})
    first = check_unmasked_columns(config, core)
    assert first.blocking
    config["post_scan"] = {
        "dismissed": [e for c in ("ssn", "email", "card") for e in _entries(first, c)]
    }
    verdict = check_unmasked_columns(config, core)
    assert (verdict.status, verdict.blocking, verdict.findings) == ("passed", False, ())


def test_the_confirmation_is_accepted_by_the_check_after_the_run(tmp_path: Path) -> None:
    core = _scan(_FRAME, tmp_path)
    entries = _entries(check_unmasked_columns(_all_kept(), core), "ssn")
    config = _all_kept(post_scan={"integrity": True, "dismissed": entries})
    report = run_post_mask({"people": _FRAME.copy()}, {"people": _FRAME.copy()}, config=config)
    rows = {r["column"]: r for r in report["residual_pii"]}
    assert (rows["ssn"]["severity"], rows["ssn"]["dismissed"]) == ("info", True)
    assert rows["email"]["severity"] == "warning"


def test_a_confirmation_of_another_kind_leaves_the_column_named(tmp_path: Path) -> None:
    core = _scan(_FRAME, tmp_path)
    config = _all_kept()
    entries = _entries(check_unmasked_columns(config, core), "ssn")
    config["post_scan"] = {"dismissed": [{**e, "detector_id": "us_phone"} for e in entries]}
    assert "ssn" in _named(check_unmasked_columns(config, core))


def test_a_removed_rule_brings_the_notice_back(tmp_path: Path) -> None:
    core = _scan(_FRAME, tmp_path)
    config = _all_kept()
    config["post_scan"] = {"dismissed": _entries(check_unmasked_columns(config, core), "ssn")}
    del config["tables"][0]["columns"][0]
    assert "ssn" in _named(check_unmasked_columns(config, core))


@pytest.mark.parametrize("on_findings", [None, "fail"])
def test_only_a_passthrough_entry_confirms_a_column_with_when(
    tmp_path: Path, on_findings: str | None
) -> None:
    """An entry for the masking rule speaks about masked cells, not the rows `when:` leaves."""
    core = _scan(_FRAME, tmp_path)
    extra = {} if on_findings is None else {"pre_scan": {"on_findings": on_findings}}
    config = _config(_rule("ssn", "redact"), _rule("email", "redact"), _rule("card", "redact"))
    config |= extra
    redact_entry = {
        "table": "people",
        "column": "ssn",
        "detector_id": "ssn",
        "source": "regex",
        "strategy": "redact",
    }
    config["post_scan"] = {"dismissed": [redact_entry]}
    config["tables"][0]["columns"][0] = _rule("ssn", "redact", when="country == 'US'")
    verdict = check_unmasked_columns(config, core)
    (finding,) = verdict.findings
    assert (finding.column, finding.strategy, finding.partial) == ("ssn", "redact", True)
    assert finding.confirm_strategy == "passthrough"

    config["post_scan"] = {"dismissed": [redact_entry, *_entries(verdict, "ssn")]}
    assert {e["strategy"] for e in _entries(verdict, "ssn")} == {"passthrough"}
    assert check_unmasked_columns(config, core).findings == ()


def test_a_partial_finding_without_a_rule_needs_a_passthrough_entry() -> None:
    config = _config()
    field = {"name": "ssn", "pii_candidate": True, "detector_hits": ["ssn"], "model_hits": []}
    core = {"tables": [{"name": "people", "fields": [field]}]}
    entry = {
        "table": "people",
        "column": "ssn",
        "detector_id": "ssn",
        "source": "regex",
        "strategy": None,
    }

    def partly(*_: Any) -> str:
        return "some"

    (finding,) = evaluate_pre_scan(config, core, masked_rows=partly).findings
    assert (finding.partial, finding.strategy, finding.confirm_strategy) == (
        True,
        None,
        "passthrough",
    )
    config["post_scan"] = {"dismissed": [entry]}
    assert evaluate_pre_scan(config, core, masked_rows=partly).findings
    config["post_scan"] = {"dismissed": [{**entry, "strategy": "passthrough"}]}
    assert not evaluate_pre_scan(config, core, masked_rows=partly).findings


def test_one_kind_masked_in_some_rows_needs_a_passthrough_entry_for_every_kind() -> None:
    config = _config()
    field = {
        "name": "ssn",
        "pii_candidate": True,
        "detector_hits": ["ssn", "us_phone"],
        "model_hits": [],
    }
    core = {"tables": [{"name": "people", "fields": [field]}]}

    def mixed(_table: str, _column: str, kind: Any) -> str:
        return "some" if kind.detector_id == "ssn" else "none"

    (finding,) = evaluate_pre_scan(config, core, masked_rows=mixed).findings
    assert (finding.partial, finding.confirm_strategy) == (True, "passthrough")
    entries = [_entry(finding, kind) for kind in finding.kinds]
    config["post_scan"] = {"dismissed": [{**e, "strategy": None} for e in entries]}
    assert evaluate_pre_scan(config, core, masked_rows=mixed).findings
    config["post_scan"] = {"dismissed": entries}
    assert not evaluate_pre_scan(config, core, masked_rows=mixed).findings


def test_the_entry_of_an_ungated_column_names_its_own_strategy(tmp_path: Path) -> None:
    verdict = check_unmasked_columns(_config(_rule("ssn", "passthrough")), _scan(_FRAME, tmp_path))
    assert {f.column: f.confirm_strategy for f in verdict.findings} == {
        "card": None,
        "email": None,
        "ssn": "passthrough",
    }


def test_a_confirmation_changes_no_masked_value_and_only_a_written_one_the_hash(
    tmp_path: Path,
) -> None:
    source = {"type": "file", "format": "csv", "has_header": True, "path": str(tmp_path / "in.csv")}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"people": source},
        "tables": [
            {
                "name": "people",
                "columns": [*_kept("ssn", "card", "country"), _rule("email", "redact")],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    entry = {
        "table": "people",
        "column": "ssn",
        "detector_id": "ssn",
        "source": "regex",
        "strategy": "passthrough",
    }

    def parsed(extra: dict[str, Any]) -> dict[str, Any]:
        return PipelineConfig.model_validate({**raw, **extra}).model_dump()

    plain = _hash_config(parsed({}))
    assert _hash_config(parsed({"post_scan": {}})) == plain
    assert _hash_config(parsed({"post_scan": {"dismissed": []}})) == plain
    confirmed = {"post_scan": {"dismissed": [entry]}}
    assert _hash_config(parsed(confirmed)) != plain

    _FRAME.to_csv(tmp_path / "in.csv", index=False)
    table = pa.Table.from_pandas(_FRAME, preserve_index=False)
    outputs = [
        run_pipeline(parsed(extra), sources={"people": table}, engine_version="test").outputs
        for extra in ({}, confirmed)
    ]
    assert outputs[0]["people"].equals(outputs[1]["people"])


def test_report_only_never_gives_failed(tmp_path: Path) -> None:
    core = _scan(_FRAME, tmp_path)
    config = _all_kept(pre_scan={"on_findings": "fail"})
    assert check_unmasked_columns(config, core).status == "failed"
    verdict = check_unmasked_columns(config, core, report_only=True)
    assert (verdict.status, verdict.blocking) == ("warned", False)
    assert verdict.code == str(reasons.pre_scan.UNCOVERED_PII)
    assert len(verdict.findings) == 3


def test_dates_are_listed_last(tmp_path: Path) -> None:
    frame = pd.DataFrame({"admit_date": _DATES, "ssn": _SSNS})
    verdict = check_unmasked_columns(_config(), _scan(frame, tmp_path))
    assert [f.column for f in verdict.findings] == ["ssn", "admit_date"]


def test_a_check_that_did_not_run_says_so() -> None:
    verdict = PreScanVerdict.not_run()
    assert (verdict.status, verdict.blocking, verdict.findings) == ("not_run", False, ())
    check = verdict.to_check()
    assert (check.status, check.blocking) == ("not_run", False)
    assert check.codes == (str(reasons.pre_scan.PROFILE_FAILED),)
    assert check.counts.passed == check.counts.warning == check.counts.fail == 0


def test_a_failure_of_a_report_only_check_is_not_run(caplog: pytest.LogCaptureFixture) -> None:
    broken = {"tables": [{"name": "people", "columns": [{"name": _SSNS[0]}]}], "pre_scan": "bad"}
    with caplog.at_level(logging.DEBUG):
        verdict = check_unmasked_columns(broken, {"tables": []}, report_only=True)
    assert verdict.status == "not_run"
    assert _SSNS[0] not in caplog.text + repr(verdict)
    assert "TypeError" in caplog.text
    with pytest.raises(TypeError):
        check_unmasked_columns(broken, {"tables": []})


def test_a_table_that_was_not_read_is_named_alone(tmp_path: Path) -> None:
    config = _all_kept()
    config["tables"].append({"name": "orders", "columns": []})
    verdict = check_unmasked_columns(config, _scan(_FRAME, tmp_path), report_only=True)
    (missing,) = [f for f in verdict.findings if f.table == "orders"]
    assert (missing.column, missing.sources, missing.kinds) == ("", ("not_scanned",), ())


def test_a_headerless_file_declared_with_a_header_gives_no_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "people.csv"
    _FRAME.to_csv(path, index=False, header=False)
    source = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    with caplog.at_level(logging.DEBUG):
        core = scan_set_to_dict(scan_sources({"people": source}), detail=False)
        verdict = check_unmasked_columns(_all_kept(), core, report_only=True)
    shown = repr(verdict) + repr(verdict.to_check()) + caplog.text
    assert not [v for v in [_SSNS[0], _EMAILS[0], _CARDS[0]] if v in shown]


def test_no_value_reaches_the_verdict_or_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        verdict = check_unmasked_columns(_all_kept(), _scan(_FRAME, tmp_path))
    shown = repr(verdict) + repr(verdict.to_check()) + caplog.text
    assert not [v for v in _VALUES if v in shown]
