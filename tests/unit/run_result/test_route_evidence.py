"""Backend evidence on the run result: `compiled_kernel_ran`, `executed_backends`, `backend_mix`.

The three fields travel together from one route summary. Absent evidence and evidence that says
"no backend was recorded" are different facts, so the empty list and the null mix must survive.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import pickle
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from decoy_engine import route_summary, run_pipeline
from decoy_engine.execution.pipeline._route_plan import _BACKEND_WORD
from decoy_engine.run_result import RunResult, RunResultRead, _backend_names, project_tables
from decoy_engine.run_result._model import Unrecorded
from tests.unit.execution._transform_testkit import ENGINE_VERSION, fk_config, fk_tables
from tests.unit.run_result.test_build import build, fake

CORPUS = Path(__file__).parents[2] / "integration" / "compat_corpus" / "run_result"
KEYS = ("compiled_kernel_ran", "executed_backends", "backend_mix")
EVIDENCE = "run-result-v1-backend-evidence.json"
MARKER = "zz_customers"


def _load(name: str) -> dict[str, Any]:
    return json.loads((CORPUS / name).read_text(encoding="utf-8"))


def _chunked(*backends: str) -> dict[str, Any]:
    columns = [
        {"column": f"c{i}", "planned_backend": b, "executed_backend": b}
        for i, b in enumerate(backends)
    ]
    return {"chunked_route": {"table": "t", "native_admitted": True, "columns": columns}}


def _evidence(route: dict[str, Any]) -> dict[str, Any]:
    return {key: route[key] for key in KEYS if key in route}


@pytest.mark.parametrize(
    ("metrics", "ran", "backends", "mix"),
    [
        pytest.param(
            _chunked("rust_companion", "pandas_oracle"),
            True,
            ["pandas_oracle", "rust_companion"],
            "mixed",
            id="mixed",
        ),
        pytest.param(
            _chunked("rust_pool_select"), True, ["rust_pool_select"], "compiled", id="compiled"
        ),
        pytest.param(_chunked("arrow_python"), False, ["arrow_python"], "arrow", id="arrow"),
        pytest.param(_chunked("pandas_oracle"), False, ["pandas_oracle"], "python", id="python"),
        pytest.param(
            {"execution": {"execution_mode": "sequential"}},
            False,
            [],
            "not_observed",
            id="not-observed",
        ),
        pytest.param(
            {"execution": {"execution_mode": "full_frame"}}, False, [], None, id="nothing-recorded"
        ),
    ],
)
def test_the_summary_evidence_reaches_the_document(
    metrics: dict[str, Any], ran: bool, backends: list[str], mix: str | None
) -> None:
    wire = json.loads(json.dumps(build(result=fake(**metrics)).to_payload()))
    assert _evidence(wire["route"]) == dict(zip(KEYS, (ran, backends, mix), strict=True))
    assert wire["route"]["compiled_kernel_ran"] is ran
    assert RunResultRead.model_validate(wire).to_payload() == wire
    assert RunResult.model_validate(wire).to_payload() == wire


def test_a_real_run_reports_what_its_summary_says(tmp_path: Path) -> None:
    parent, child = fk_tables()
    config = fk_config(tmp_path, parent, child)
    run = run_pipeline(
        config, sources={"parent": parent, "child": child}, engine_version=ENGINE_VERSION
    )
    projected = project_tables(
        config=config, execution_result=run, facts=None, delivery=None, run_failed=False
    )
    summary = route_summary(run.quality_metrics)
    route = build(projected=projected, result=run).to_payload()["route"]
    assert _evidence(route) == {
        "compiled_kernel_ran": summary.compiled_kernel_ran,
        "executed_backends": list(summary.executed_backends),
        "backend_mix": summary.backend_mix,
    }


@pytest.mark.parametrize("chunked", [True, False])
def test_a_run_without_a_summary_has_no_evidence(chunked: bool) -> None:
    result = build(route=None, chunked=chunked)
    assert _evidence(result.to_payload()["route"]) == {}
    assert result.route.compiled_kernel_ran is None
    pickled = pickle.loads(pickle.dumps(result))  # noqa: S301  # own bytes
    assert _evidence(pickled.to_payload()["route"]) == {}


@pytest.mark.parametrize("name", ["run-result-v1.json", "run-result-v1-current.json"])
def test_an_older_record_reads_and_keeps_its_form(name: str) -> None:
    document = _load(name)
    assert _evidence(document["route"]) == {}
    read = RunResultRead.model_validate(document)
    assert read.route.compiled_kernel_ran is None
    assert read.route.executed_backends is None
    assert read.route.backend_mix is Unrecorded.UNRECORDED
    for same in (read, copy.deepcopy(read)):
        assert _evidence(same.to_payload()["route"]) == {}
        assert _evidence(json.loads(same.model_dump_json(by_alias=True))["route"]) == {}


def test_the_evidence_sample_round_trips() -> None:
    document = _load(EVIDENCE)
    assert _evidence(document["route"]) == {
        "compiled_kernel_ran": True,
        "executed_backends": ["pandas_oracle", "rust_companion"],
        "backend_mix": "mixed",
    }
    assert RunResult.model_validate(document).to_payload() == document
    assert RunResultRead.model_validate(document).to_payload() == document


@pytest.mark.parametrize("value", [1, 0, "true", "yes", ["x"], None], ids=repr)
def test_the_kernel_flag_is_a_strict_boolean(value: Any) -> None:
    with pytest.raises(ValidationError):
        build(route=dataclasses.replace(route_summary({}), compiled_kernel_ran=value))
    document = _load(EVIDENCE)
    document["route"]["compiled_kernel_ran"] = value
    for model in (RunResult, RunResultRead):
        with pytest.raises(ValidationError):
            model.model_validate(document)


@pytest.mark.parametrize("model", [RunResult, RunResultRead])
def test_a_null_backend_list_is_refused(model: Any) -> None:
    document = _load(EVIDENCE)
    document["route"]["executed_backends"] = None
    with pytest.raises(ValidationError):
        model.model_validate(document)


@pytest.mark.parametrize(
    "over",
    [{"executed_backends": ("rust_companion", MARKER)}, {"backend_mix": MARKER}],
    ids=["backend", "mix"],
)
def test_an_unknown_word_is_refused_and_not_repeated(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        build(route=dataclasses.replace(route_summary({}), **over))
    assert MARKER not in str(caught.value)


def test_the_absent_marker_is_not_a_word_a_document_can_state() -> None:
    document = _load(EVIDENCE)
    for value in (Unrecorded.UNRECORDED, Unrecorded.UNRECORDED.value):
        document["route"]["backend_mix"] = value
        with pytest.raises(ValidationError):
            RunResult.model_validate(document)


def test_a_reader_keeps_a_later_word_and_refuses_free_text() -> None:
    document = _load(EVIDENCE)
    document["route"] |= {"executed_backends": ["future_backend"], "backend_mix": "future_mix"}
    read = RunResultRead.model_validate(document).route
    assert (read.executed_backends, read.backend_mix) == (("future_backend",), "future_mix")
    for key, text in (("executed_backends", ["free text"]), ("backend_mix", "/abs/path")):
        bad = _load(EVIDENCE)
        bad["route"][key] = text
        with pytest.raises(ValidationError):
            RunResultRead.model_validate(bad)


def test_every_word_has_a_constant_or_a_label() -> None:
    """The type check holds each constant inside its set; this holds the sets to no stray word."""
    constants = {
        value
        for name in _backend_names.__all__
        if isinstance(value := getattr(_backend_names, name), str)
    }
    assert set(get_args(_backend_names.BackendName)) == constants - {_backend_names.NOT_OBSERVED}
    assert set(get_args(_backend_names.BackendMix)) == set(_BACKEND_WORD)
