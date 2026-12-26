"""PP-E1: the optional `params` and `params_fingerprint` fields of `decoy-run-result/v1`.

A run result holds a location parameter only in the form a default export leaves it (a file name
or the placeholder) and a secret-reference parameter as a kind alone. The fingerprint is computed
once, in `bind_params`, and is opaque to the record.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from decoy_engine import reasons, records
from decoy_engine.records._export_rules import export_name
from decoy_engine.run_result import (
    ParamBinding,
    RawParam,
    RunResult,
    RunResultRead,
    bind_params,
    recorded_location,
)
from tests.unit.run_result.test_build import build

CORPUS = Path(__file__).resolve().parents[2] / "integration" / "compat_corpus" / "run_result"
MARKER = "ZQXMARK7731"
DIGEST = "sha256:" + "0" * 64

PARAM_ERROR_CODES = (
    "param.undeclared",
    "param.missing",
    "param.unused",
    "param.duplicate",
    "param.invalid_value",
    "param.position_unsupported",
    "param.secret_ref_default",
    "param.file_unreadable",
    "param.file_malformed",
    "param.command_unsupported",
)

# Forms a bound location must never record, with the marker that a refusal must not echo.
UNRECORDABLE = [
    f"vault://payroll{MARKER}",
    f"file://payroll-key{MARKER}",
    f"env:K{MARKER}",
    f"svc:{MARKER}@host:/d",
    f"//server/share/{MARKER}.csv",
    f"a/{MARKER}.csv",
    f"C:\\{MARKER}",
    f"https%3A%2F%2Fhost%2Ffile%3Ftoken%3D{MARKER}",
]


def _old() -> dict[str, Any]:
    return json.loads((CORPUS / "run-result-v1-current.json").read_text(encoding="utf-8"))


def _loc(name: str = "orders_path", raw: str = "data/orders.csv", **over: Any) -> RawParam:
    return RawParam(name=name, source=over.pop("source", "cli"), role="location", raw=raw)


def _secret(name: str = "client_key", source: str = "cli") -> RawParam:
    return RawParam(name=name, source=source, role="secret_ref")  # type: ignore[arg-type]


def _doc(*raw: RawParam) -> dict[str, Any]:
    bound = bind_params(raw)
    doc = _old()
    doc["params"] = [b.model_dump(mode="json", exclude_none=True) for b in bound.params]
    doc["params_fingerprint"] = bound.fingerprint
    return doc


def _mixed() -> list[RawParam]:
    return [
        _loc("orders_path", "/srv/clients/a/orders.csv", source="file"),
        _secret(),
        _loc("qa_path", "s3://bucket.example:9000/key", source="default"),
    ]


# --- the reasons -----------------------------------------------------------------------------


@pytest.mark.parametrize("code", PARAM_ERROR_CODES)
def test_each_param_error_is_a_registered_config_reason(code: str) -> None:
    assert reasons.catalog_summary("config", code) is not None, code
    assert reasons.get("config", code).since == reasons.UNRELEASED
    assert reasons.is_registered(code)


def test_the_undeclared_file_name_is_a_registered_warning() -> None:
    assert reasons.catalog_summary("warning", "param.file_undeclared") is not None
    assert reasons.get("warning", "param.file_undeclared").kind == reasons.Kind.WARNING


def test_param_summaries_are_fixed_text_that_names_no_value() -> None:
    for code in PARAM_ERROR_CODES:
        summary = reasons.catalog_summary("config", code)
        assert summary is not None
        assert "{" not in summary and "%" not in summary and "://" not in summary


# --- the model -------------------------------------------------------------------------------


@pytest.mark.parametrize("model", [RunResult, RunResultRead])
def test_a_document_with_params_round_trips(model: Any) -> None:
    doc = _doc(*_mixed())
    assert model.model_validate(doc).to_payload() == doc


@pytest.mark.parametrize("model", [RunResult, RunResultRead])
def test_a_run_without_params_keeps_its_wire_form(model: Any) -> None:
    doc = _old()
    read = model.model_validate(doc)
    assert read.params is None and read.params_fingerprint is None
    payload = read.to_payload()
    assert payload == doc
    assert "params" not in payload and "params_fingerprint" not in payload


@pytest.mark.parametrize("model", [RunResult, RunResultRead])
def test_both_serialization_schemas_keep_the_fields_optional(model: Any) -> None:
    ser = model.model_json_schema(mode="serialization", by_alias=True)
    assert "params" in ser["properties"] and "params_fingerprint" in ser["properties"]
    assert "params" not in ser.get("required", [])
    assert "params_fingerprint" not in ser.get("required", [])


@pytest.mark.parametrize("value", UNRECORDABLE)
def test_both_models_refuse_an_unrecordable_value_without_echoing_it(value: str) -> None:
    doc = _doc(_loc())
    doc["params"][0]["value"] = value
    for model in (RunResult, RunResultRead):
        with pytest.raises(ValidationError) as caught:
            model.model_validate(doc)
        assert MARKER not in str(caught.value)


@pytest.mark.parametrize("value", UNRECORDABLE)
def test_records_build_refuses_an_unrecordable_value(value: str) -> None:
    from tests.unit.records._helpers import make

    doc = _doc(_loc())
    doc["params"][0]["value"] = value
    with pytest.raises(records.RecordError):
        make("run-result", doc)


@given(st.text(max_size=300))
def test_the_location_type_accepts_exactly_what_recorded_location_leaves(raw: str) -> None:
    from decoy_engine.run_result._location import is_recordable_location

    assert is_recordable_location(raw) == (recorded_location(raw) == raw)
    doc = {"name": "p", "source": "cli", "value": raw}
    accepted = True
    try:
        ParamBinding.model_validate(doc)
    except ValidationError:
        accepted = False
    assert accepted == is_recordable_location(raw)


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b.update(source="env"),
        lambda b: b.update(value=""),
        lambda b: b.update(value="x" * 256),
        lambda b: b.update(value="a\nb"),
        lambda b: b.update(value=".."),
        lambda b: b.update(name="a/b"),
        lambda b: b.update(extra=1),
        lambda b: b.update(kind="secret_ref"),
        lambda b: b.pop("value"),
        lambda b: b.update(value=7),
    ],
)
def test_the_write_model_refuses_a_malformed_binding(edit: Any) -> None:
    doc = _doc(_loc())
    edit(doc["params"][0])
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)


@pytest.mark.parametrize(
    "extra", [{"scheme": "vault"}, {"locator": f"secret/{MARKER}"}, {"value": "payroll"}]
)
def test_a_secret_reference_binding_carries_no_scheme_locator_or_value(
    extra: dict[str, Any],
) -> None:
    doc = _doc(_secret())
    doc["params"][0].update(extra)
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)


@pytest.mark.parametrize(
    "binding",
    [
        {"name": "a", "source": "cli", "value": "a.csv", "kind": "secret_ref"},
        {"name": "a", "source": "cli"},
    ],
)
def test_a_binding_holds_a_value_or_a_kind_never_both_or_neither(binding: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ParamBinding.model_validate(binding)


def test_records_build_refuses_an_empty_list_a_lone_key_and_a_repeated_name() -> None:
    from tests.unit.records._helpers import make

    good = _doc(_loc(), _secret())
    make("run-result", json.loads(json.dumps(good)))
    empty = {**good, "params": []}
    lone_params = {k: v for k, v in good.items() if k != "params_fingerprint"}
    lone_digest = {k: v for k, v in good.items() if k != "params"}
    repeated = {**good, "params": [good["params"][0], good["params"][0]]}
    for bad in (empty, lone_params, lone_digest, repeated):
        with pytest.raises(records.RecordError):
            make("run-result", bad)


def test_the_reader_tolerates_a_later_source_but_not_free_text() -> None:
    doc = _doc(_loc())
    doc["params"][0]["source"] = "environment"
    assert RunResultRead.model_validate(doc).params[0].source == "environment"
    doc["params"][0]["source"] = "from the env: " + MARKER
    with pytest.raises(ValidationError):
        RunResultRead.model_validate(doc)


def test_no_validation_context_relaxes_a_rule() -> None:
    doc = _doc(_loc())
    doc["params"] = [doc["params"][0], doc["params"][0]]
    for context in ({"reduced_export": True}, {"export": True}, {"anything": 1}):
        with pytest.raises(ValidationError):
            RunResult.model_validate(doc, context=context)
    model_source = inspect.getsource(inspect.getmodule(RunResult))
    assert "ValidationInfo" not in model_source and ".context" not in model_source


# --- the recorded form -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw", [*UNRECORDABLE, "data/orders.csv", "/srv/x/y.csv", "", "..", "a/.."]
)
def test_a_recorded_location_always_passes_the_location_type(raw: str) -> None:
    binding = ParamBinding(name="p", source="cli", value=recorded_location(raw))
    assert binding.value is not None


@given(st.text(max_size=300))
def test_a_recorded_location_is_total_and_always_recordable(raw: str) -> None:
    recorded = recorded_location(raw)
    ParamBinding(name="p", source="cli", value=recorded)
    assert export_name(recorded) == recorded


@pytest.mark.parametrize("raw", [*UNRECORDABLE, "data/orders.csv", "C:/data/o.csv"])
def test_export_name_is_idempotent_on_a_recorded_location(raw: str) -> None:
    once = recorded_location(raw)
    assert export_name(once) == once
    assert export_name(raw) == once


def test_a_file_name_is_kept_and_everything_else_is_the_placeholder() -> None:
    assert recorded_location("/srv/clients/a/orders.csv") == "orders.csv"
    assert recorded_location("C:\\data\\orders.csv") == "orders.csv"
    for raw in UNRECORDABLE[:5]:
        assert recorded_location(raw) == reasons.REMOTE_LOCATION


# --- binding and the fingerprint -------------------------------------------------------------


def test_a_network_share_records_the_placeholder_and_still_tells_shares_apart() -> None:
    a = bind_params([_loc(raw="//server/share/a.csv")])
    b = bind_params([_loc(raw="//server/share/b.csv")])
    assert a.params[0].value == reasons.REMOTE_LOCATION == b.params[0].value
    assert a.fingerprint != b.fingerprint
    s3a = bind_params([_loc(raw="s3://bucket.example/key-a")])
    s3b = bind_params([_loc(raw="s3://bucket.example/key-b")])
    assert s3a.fingerprint != s3b.fingerprint


def test_a_credential_or_query_never_appears_in_the_record() -> None:
    raws = [
        f"https://user:{MARKER}@host.example/o.csv",
        f"https://host.example/o.csv?token={MARKER}",
        f"sftp://u:{MARKER}@h:22/o.csv#{MARKER}",
    ]
    for raw in raws:
        bound = bind_params([_loc(raw=raw)])
        text = json.dumps([p.model_dump(mode="json") for p in bound.params]) + bound.fingerprint
        assert MARKER not in text
        assert bound.params[0].value == reasons.REMOTE_LOCATION


def test_a_secret_reference_role_records_its_kind_only() -> None:
    bound = bind_params([_secret()])
    assert bound.params[0].kind == "secret_ref" and bound.params[0].value is None
    with pytest.raises(ValueError, match="takes no value"):
        bind_params([RawParam(name="k", source="cli", role="secret_ref", raw="env:K")])
    with pytest.raises(ValidationError):
        bind_params([RawParam(name="k", source="cli", role="location", raw=None)])
    with pytest.raises(ValueError):
        bind_params([])


@pytest.mark.parametrize(
    "reference",
    [f"env:K{MARKER}", f"file:/etc/{MARKER}", f"vault://kv/{MARKER}#key", f"payroll-{MARKER}"],
)
def test_no_part_of_a_secret_reference_reaches_any_surface(reference: str) -> None:
    from tests.unit.records._export_kinds import DEV_VERSION, export
    from tests.unit.records._helpers import PRODUCER, make, raw_of

    scheme = reference.split(":")[0]
    given = RawParam(name="client_key", source="cli", role="secret_ref", raw=reference)
    with pytest.raises(ValueError) as caught:
        bind_params([given])
    error = caught.value
    assert error.__context__ is None and error.__cause__ is None
    surfaces = [repr(given), str(given), str(error), repr(error), repr(error.args)]

    bound = bind_params([_secret()])
    result = build(params=bound)
    assert result.to_payload()["params"] == [
        {"name": "client_key", "source": "cli", "kind": "secret_ref"}
    ]
    doc = result.to_payload()
    doc["producer"]["cli_version"] = DEV_VERSION
    rec = raw_of(make("run-result", doc, producer={**PRODUCER, "version": DEV_VERSION}))
    surfaces += [repr(bound), repr(result), json.dumps(doc), repr(export([rec]))]
    for extra in ({"value": reference}, {"scheme": scheme}, {"locator": reference}):
        bad = json.loads(json.dumps(doc))
        bad["params"][0].update(extra)
        for call in (RunResult.model_validate, lambda d: make("run-result", d)):
            with pytest.raises((ValidationError, records.RecordError)) as refused:
                call(bad)
            surfaces += [str(refused.value), repr(refused.value)]
    for text in surfaces:
        assert MARKER not in text and reference not in text


def test_a_location_value_is_left_out_of_the_raw_parameter_repr() -> None:
    given = _loc(raw=f"https://user:{MARKER}@host.example/o.csv")
    assert MARKER not in repr(given)


def test_a_run_without_params_builds_the_same_document_as_one_that_never_passed_them() -> None:
    assert json.dumps(build().to_payload()) == json.dumps(build(params=None).to_payload())


def test_the_fingerprint_ignores_order_and_the_supplying_layer() -> None:
    a = bind_params([_loc("a", source="cli"), _loc("b", source="cli"), _secret("k", "cli")])
    b = bind_params([_secret("k", "file"), _loc("b", source="file"), _loc("a", source="default")])
    assert a.fingerprint == b.fingerprint
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", a.fingerprint)


def test_the_fingerprint_moves_with_a_value_a_name_or_a_kind() -> None:
    base = bind_params([_loc()]).fingerprint
    assert bind_params([_loc(raw="data/other.csv")]).fingerprint != base
    assert bind_params([_loc(raw="other/orders.csv")]).fingerprint != base
    assert bind_params([_loc(name="other_path")]).fingerprint != base
    assert bind_params([_secret("orders_path")]).fingerprint != base


def test_the_builder_copies_both_fields_and_the_default_leaves_both_out() -> None:
    bound = bind_params(_mixed())
    payload = build(params=bound).to_payload()
    assert payload["params_fingerprint"] == bound.fingerprint
    assert [p["name"] for p in payload["params"]] == [p.name for p in bound.params]
    plain = build().to_payload()
    assert "params" not in plain and "params_fingerprint" not in plain


# --- export ----------------------------------------------------------------------------------


def _exported_payload() -> tuple[dict[str, Any], dict[str, Any]]:
    from tests.unit.records._export_kinds import DEV_VERSION, export
    from tests.unit.records._helpers import PRODUCER, make, raw_of

    spec = records.kind_spec("run-result")
    assert spec is not None and "/payload/params/*/value" in spec.path_fields
    doc = _doc(*_mixed())
    doc["producer"]["cli_version"] = DEV_VERSION
    rec = raw_of(make("run-result", doc, producer={**PRODUCER, "version": DEV_VERSION}))
    _header, item = records.read_export(export([rec]))
    return doc, item.record.raw["payload"]


def test_export_leaves_params_byte_identical() -> None:
    doc, out = _exported_payload()
    assert json.dumps(out["params"], sort_keys=True) == json.dumps(doc["params"], sort_keys=True)


def test_the_exported_record_has_no_fingerprint_but_the_local_record_keeps_it() -> None:
    doc, out = _exported_payload()
    assert "params_fingerprint" not in out
    assert doc["params_fingerprint"] in json.dumps(doc)


def test_a_reduced_export_still_validates_through_the_read_model() -> None:
    _doc_, out = _exported_payload()
    read = RunResultRead.model_validate(out)
    assert read.params is not None and read.params_fingerprint is None
    assert [p.name for p in read.params] == ["orders_path", "client_key", "qa_path"]
    with pytest.raises(ValidationError):
        RunResult.model_validate(out)


def test_a_second_default_export_keeps_the_record() -> None:
    from tests.unit.records._export_kinds import DEV_VERSION, export
    from tests.unit.records._helpers import PRODUCER, make, raw_of

    doc = _doc(*_mixed())
    doc["producer"]["cli_version"] = DEV_VERSION
    rec = raw_of(make("run-result", doc, producer={**PRODUCER, "version": DEV_VERSION}))
    first_header, first = records.read_export(export([rec]))
    again = export([first.record.raw])
    second_header, second = records.read_export(again)
    assert first_header.withheld_records == () and second_header.withheld_records == ()
    assert second.record.raw["id"] == first.record.raw["id"]
    assert second.record.raw["payload"] == first.record.raw["payload"]


def test_a_default_export_leaves_reasons_byte_identical() -> None:
    from decoy_engine.reasons import ReasonRecord, decoy
    from tests.unit.records._export_kinds import DEV_VERSION, export
    from tests.unit.records._helpers import PRODUCER, make, raw_of
    from tests.unit.run_result.test_model import failed_doc, live_reason

    for reason in (
        live_reason(),
        ReasonRecord.for_reason(decoy.REASON_RECORD_INVALID).to_payload(),
    ):
        doc = failed_doc(reason)
        doc["producer"]["cli_version"] = DEV_VERSION
        rec = raw_of(make("run-result", doc, producer={**PRODUCER, "version": DEV_VERSION}))
        _header, item = records.read_export(export([rec]))
        assert item.record.raw["payload"]["failure"] == doc["failure"]
