"""PP-E1: the optional `params` and `params_fingerprint` fields of `decoy-run-result/v1`.

The fields are additive: a run with no parameter keeps the corpus wire form byte for byte, a
document that carries them reads on the tolerant read model, and nothing that reaches the document
can be a credential, a store scheme or a secret locator.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine import reasons, records
from decoy_engine.run_result import RunResult, RunResultRead
from tests.unit.run_result.test_build import build

CORPUS = Path(__file__).resolve().parents[2] / "integration" / "compat_corpus" / "run_result"
MARKER = "ZQXMARK7731"
ZERO = "sha256:" + "0" * 64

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


def _old() -> dict[str, Any]:
    return json.loads((CORPUS / "run-result-v1.json").read_text(encoding="utf-8"))


def _binding(name: str = "orders_path", **over: Any) -> dict[str, Any]:
    return {"name": name, "source": "cli", "value": "data/orders.csv", **over}


def _secret(name: str = "client_key", **over: Any) -> dict[str, Any]:
    return {"name": name, "source": "cli", "kind": "secret_ref", **over}


def _fingerprint(bindings: list[dict[str, Any]]) -> str:
    from decoy_engine.run_result import ParamBinding, params_fingerprint

    return params_fingerprint([ParamBinding.model_validate(b) for b in bindings])


def _with(bindings: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    doc = _old()
    doc["params"] = bindings
    doc["params_fingerprint"] = _fingerprint(bindings)
    doc.update(over)
    return doc


def _mixed() -> list[dict[str, Any]]:
    return [
        _binding("orders_path", source="file"),
        _secret(),
        _binding("qa_path", source="default", value="s3://bucket.example:9000"),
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
    doc = _with(_mixed())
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


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b.update(source="env"),
        lambda b: b.update(value=""),
        lambda b: b.update(value="x" * 1025),
        lambda b: b.update(value="a\nb"),
        lambda b: b.update(value="https://user:hunter2@host.example/x"),
        lambda b: b.update(value="https://host.example/x?token=abc"),
        lambda b: b.update(value="https://host.example/x#frag"),
        lambda b: b.update(name="a/b"),
        lambda b: b.update(extra=1),
        lambda b: b.update(kind="secret_ref"),
        lambda b: b.pop("value"),
        lambda b: b.update(value=7),
    ],
)
def test_the_write_model_refuses_a_malformed_binding(edit: Any) -> None:
    binding = _binding()
    edit(binding)
    doc = _old()
    doc["params"] = [binding]
    doc["params_fingerprint"] = ZERO
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)


@pytest.mark.parametrize(
    "extra", [{"scheme": "vault"}, {"locator": f"secret/{MARKER}"}, {"value": "vault://x"}]
)
def test_a_secret_reference_binding_carries_no_scheme_or_locator(extra: dict[str, Any]) -> None:
    doc = _old()
    doc["params"] = [_secret(**extra)]
    doc["params_fingerprint"] = ZERO
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)


def test_the_two_fields_come_together() -> None:
    only_params = _old()
    only_params["params"] = [_binding()]
    only_fingerprint = _old()
    only_fingerprint["params_fingerprint"] = _fingerprint([_binding()])
    for doc in (only_params, only_fingerprint):
        with pytest.raises(ValidationError):
            RunResult.model_validate(doc)


def test_the_fingerprint_must_be_the_computed_one() -> None:
    doc = _with([_binding()], params_fingerprint=ZERO)
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)
    # A reader keeps what a later minor wrote with another algorithm.
    assert RunResultRead.model_validate(doc).params_fingerprint == ZERO


def test_a_parameter_is_recorded_once() -> None:
    doc = _with([_binding(), _binding(value="data/other.csv")])
    with pytest.raises(ValidationError):
        RunResult.model_validate(doc)


def test_the_reader_tolerates_a_later_source_but_not_free_text() -> None:
    doc = _with([_binding()])
    doc["params"][0]["source"] = "environment"
    assert RunResultRead.model_validate(doc).params[0].source == "environment"
    doc["params"][0]["source"] = "from the env: " + MARKER
    with pytest.raises(ValidationError):
        RunResultRead.model_validate(doc)


def test_the_reader_still_refuses_a_credential_in_a_location() -> None:
    doc = _with([_binding()])
    doc["params"][0]["value"] = "https://user:hunter2@host.example/x"
    with pytest.raises(ValidationError):
        RunResultRead.model_validate(doc)


# --- the fingerprint -------------------------------------------------------------------------


def test_the_fingerprint_ignores_order_and_the_supplying_layer() -> None:
    a = _fingerprint([_binding("a", source="cli"), _binding("b", source="cli")])
    b = _fingerprint([_binding("b", source="file"), _binding("a", source="default")])
    assert a == b


def test_the_fingerprint_moves_with_a_value_a_name_or_a_kind() -> None:
    base = _fingerprint([_binding()])
    assert _fingerprint([_binding(value="data/other.csv")]) != base
    assert _fingerprint([_binding(name="other_path")]) != base
    assert _fingerprint([_secret("orders_path")]) != base


def test_a_secret_reference_adds_its_name_and_kind_only() -> None:
    assert _fingerprint([_secret()]) == _fingerprint([_secret(source="file")])
    assert _fingerprint([_secret()]) != _fingerprint([_secret("other_key")])


def test_the_fingerprint_has_the_sha256_wire_shape() -> None:
    value = _fingerprint([_binding()])
    assert value.startswith("sha256:") and len(value) == len("sha256:") + 64


# --- build_run_result ------------------------------------------------------------------------


def test_the_builder_sets_both_fields_from_the_bindings() -> None:
    from decoy_engine.run_result import ParamBinding

    mixed = _mixed()
    built = build(params=[ParamBinding.model_validate(b) for b in mixed])
    payload = built.to_payload()
    assert [p["name"] for p in payload["params"]] == [b["name"] for b in mixed]
    assert payload["params_fingerprint"] == _fingerprint(mixed)


def test_the_builder_default_leaves_both_keys_out() -> None:
    for built in (build(), build(params=())):
        payload = built.to_payload()
        assert "params" not in payload and "params_fingerprint" not in payload


# --- export ----------------------------------------------------------------------------------


def test_the_run_result_kind_reduces_a_bound_location_on_export() -> None:
    from tests.unit.records._export_kinds import DEV_VERSION, export
    from tests.unit.records._helpers import PRODUCER, make, raw_of

    spec = records.kind_spec("run-result")
    assert spec is not None
    assert "/payload/params/*/value" in spec.path_fields
    doc = _with(
        [
            _binding(value=f"/srv/clients/{MARKER}/orders.csv"),
            _secret(),
            _binding("qa_path", value=f"https://host.example/{MARKER}"),
        ]
    )
    doc["producer"]["cli_version"] = DEV_VERSION
    rec = raw_of(make("run-result", doc, producer={**PRODUCER, "version": DEV_VERSION}))
    _header, (item,) = records.read_export(export([rec]))
    out = item.record.raw["payload"]["params"]
    assert out[0]["value"] == "orders.csv"
    assert "value" not in out[1]
    assert out[2]["value"] == reasons.REMOTE_LOCATION
    assert MARKER not in json.dumps(out[0]) + json.dumps(out[2])
