"""The one local-location rule: `local_form`, `export_name` and the evidence name pass.

Rows A, R and O of the export-remote-path plan, and the properties H1 to H5. "Path" is
`export_name(v)`. "Name" is the value at an evidence `row_counts` key after a default export of a
record that holds no other refused name.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine import records
from decoy_engine.reasons import REMOTE_LOCATION, is_remote, local_form
from decoy_engine.records._export_rules import export_name
from tests.unit.records._helpers import PRODUCER, T0, evidence_corpus, make, raw_of

P = REMOTE_LOCATION
T = "marker"


def file_name_on_base(value: str) -> str:
    """The base engine's `file_name`, copied so H3 compares with today's output."""
    parts = [p for p in re.split(r"[\\/]+", value) if p]
    return parts[-1] if parts else value


def _exported_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw = raw_of(make("evidence", payload))
    lines = list(records.export_lines([raw], producer=PRODUCER, exported_at=T0))
    _, item = list(records.read_export(lines))
    out: dict[str, Any] = item.record.raw["payload"]
    return out


def _name_out(value: str) -> str:
    """The `row_counts` key the `claims` count leaves under."""
    payload = evidence_corpus("evidence-cli-local-1.json")
    payload["row_counts"] = {value: 2, "other": 1}
    out = _exported_payload(payload)
    (key,) = [k for k, v in out["row_counts"].items() if v == 2]
    return key


PATH_ACCEPT = [
    # A1
    ("/work/pipelines/claims.yaml", "claims.yaml"),
    ("pipelines/claims.yaml", "claims.yaml"),
    # A2
    ("C:/Users/a/x.csv", "x.csv"),
    ("a:/b", "b"),
    # A3
    ("C:\\Users\\a\\x.csv", "x.csv"),
    # A4
    ("/data/médecins/out.csv", "out.csv"),
    ("médecins", "médecins"),
    # A5
    ("First Name", "First Name"),
    ("/data/q3 report/x.csv", "x.csv"),
    # A7
    ("0.9.0", "0.9.0"),
    ("faker.name", "faker.name"),
    ("cli-local-1", "cli-local-1"),
    # A8
    ("data\\out\\ledger.txt", "ledger.txt"),
    ("data/out\\x.csv", "x.csv"),
]


@pytest.mark.parametrize(("value", "path"), PATH_ACCEPT)
def test_a_local_value_is_accepted_and_keeps_its_file_name(value: str, path: str) -> None:
    assert local_form(value) == value
    assert not is_remote(value)
    assert export_name(value) == path


NAME_REFUSED = [
    "/work/pipelines/claims.yaml",
    "pipelines/claims.yaml",
    "C:/Users/a/x.csv",
    "a:/b",
    "C:\\Users\\a\\x.csv",
    "data\\out\\ledger.txt",
    "data/out\\x.csv",
]


@pytest.mark.parametrize("value", NAME_REFUSED)
def test_a_path_shaped_name_is_refused_at_a_name_position(value: str) -> None:
    assert _name_out(value) == P


NAME_KEPT = [
    "médecins",
    "First Name",
    "0.9.0",
    "faker.name",
    "cli-local-1",
    "0.4.0.dev3+g1a2b3c",
    P,
    "(remote location) (2)",
]


@pytest.mark.parametrize("value", NAME_KEPT)
def test_a_plain_name_is_kept_at_a_name_position(value: str) -> None:
    assert _name_out(value) == value


REFUSED = {
    "R1": f"https:\\\\h\\hook\\{T}",
    "R2": f"https:\\/\\/h\\/hook\\/{T}",
    "R3": f"https%3A%2F%2Fh%2Fhook%2F{T}",
    "R4": f"https://u:{T}@h/x",
    "R5": f"//id.example/callback?access_token={T}",
    "R6": f"//server/share/{T}.csv",
    "R7": f"https:/h/hook/{T}",
    "R8a": f"a/b.csv\n{T}",
    "R8b": f"{T}\x00",
    "R8c": f"{T}\n",
}


@pytest.mark.parametrize("row", sorted(REFUSED))
def test_a_value_that_is_not_provably_local_is_the_placeholder(row: str) -> None:
    value = REFUSED[row]
    assert local_form(value) is None
    assert is_remote(value)
    assert export_name(value) == P


@pytest.mark.parametrize("row", sorted(set(REFUSED) - {"R3"}))
def test_a_refused_value_at_a_name_position_is_the_placeholder(row: str) -> None:
    assert _name_out(REFUSED[row]) == P


def test_a_percent_encoded_name_is_kept_as_a_named_limit() -> None:
    """R3, Name column: `approve_name` accepts `%` (a V2 follow-up)."""
    assert _name_out(REFUSED["R3"]) == REFUSED["R3"]


OVER_REDACTED = [
    # O1
    "payroll?year=2026.csv",
    "payroll#2026.csv",
    "/tmp/x/payroll@2026.csv",
    "C:/Users/a@b/x.csv",
    "report%2F2026.csv",
    # O2
    "/var/run//x/output.csv",
    "///x",
    "//tmp/x.csv",
    "\\\\server\\share\\f.csv",
    # O3
    "customer:/data/t.parquet",
    "file:/run/secrets/x",
]


@pytest.mark.parametrize("value", OVER_REDACTED)
def test_a_named_over_redaction_is_the_placeholder(value: str) -> None:
    assert local_form(value) is None
    assert export_name(value) == P


def test_the_placeholder_is_a_fixed_point() -> None:
    assert local_form(P) is None
    assert export_name(P) == P


def test_a_non_string_is_not_local() -> None:
    assert local_form(None) is None and local_form(3) is None and is_remote(b"x")


# Properties.

_WORD = st.text(
    alphabet=st.characters(categories=("Lu", "Ll", "Nd"), include_characters="_.-"),
    min_size=1,
    max_size=8,
)
_SEGMENT = st.lists(_WORD, min_size=1, max_size=3).map(" ".join)
_PLAIN = st.tuples(
    st.sampled_from(["", "/", "\\"]),
    st.lists(st.tuples(_SEGMENT, st.sampled_from(["/", "\\"])), min_size=1, max_size=4),
).map(lambda t: t[0] + "".join(s + sep for s, sep in t[1])[:-1])
_DRIVE = st.tuples(
    st.sampled_from("abcXYZ"),
    st.sampled_from(["/", "\\"]),
    st.lists(_SEGMENT, min_size=1, max_size=4),
).map(lambda t: f"{t[0]}:{t[1]}" + t[1].join(t[2]))
_CARRIERS = ["//", "\\\\", "/\\", "\\/", "%", "@", "?", "#", ":", "\n", "\x00", "\x1f"]
_SECRET = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=6, max_size=10).map(
    lambda s: "zq" + s
)


@settings(max_examples=300, deadline=None)
@given(st.text())
def test_h1_output_alphabet(value: str) -> None:
    out = export_name(value)
    assert out == P or local_form(out) == out
    assert local_form(value) in (None, value)


@settings(max_examples=200, deadline=None)
@given(
    _PLAIN | _DRIVE,
    _SECRET,
    st.sampled_from(_CARRIERS),
    st.booleans(),
    st.text(alphabet="ab/.", max_size=4),
)
def test_h2_a_secret_beside_a_carrier_never_leaves_a_location(
    prefix: str, secret: str, carrier: str, before: bool, suffix: str
) -> None:
    middle = carrier + secret if before else secret + carrier
    # The secret follows "x", so a ":" carrier can never be a one-letter drive prefix.
    value = prefix + "x" + middle + suffix
    assert secret not in export_name(value)


_NAME_CARRIERS = ["/", "\\", ";", "=", "@", "\n", "\x00"]


@settings(max_examples=60, deadline=None)
@given(_SECRET, st.sampled_from(_NAME_CARRIERS), st.text(alphabet="ab ", max_size=3))
def test_h2_a_secret_beside_a_refused_name_character_never_leaves_a_name(
    secret: str, carrier: str, suffix: str
) -> None:
    value = "x" + carrier + secret + suffix
    payload = evidence_corpus("evidence-cli-local-1.json")
    payload["row_counts"] = {value: 2}
    payload["strategies"][0]["table"] = value
    payload["timings"][0]["column"] = value
    payload["key_label"] = value
    payload["warnings"] = [{"code": value, "provider": value, "column": value, "detail": {}}]
    out = _exported_payload(payload)
    assert secret not in json.dumps(out, ensure_ascii=False)


@settings(max_examples=300, deadline=None)
@given(_PLAIN | _DRIVE)
def test_h3_an_accepted_value_keeps_todays_output(value: str) -> None:
    assert local_form(value) == value
    assert export_name(value) == file_name_on_base(value)


@settings(max_examples=300, deadline=None)
@given(st.text() | _PLAIN)
def test_h4_export_name_is_a_fixed_point(value: str) -> None:
    once = export_name(value)
    assert export_name(once) == once


def test_h4_exporting_an_exported_record_leaves_it_unchanged() -> None:
    payload = evidence_corpus("evidence-cli-local-1.json")
    payload["pipeline_path"] = f"https://h/hook/{T}"
    payload["row_counts"] = {f"https://u:{T}@h/x": 2, "médecins": 1}
    raw = raw_of(make("evidence", payload, labels={"pipeline": f"https:/h/{T}"}))
    first = list(records.export_lines([raw], producer=PRODUCER, exported_at=T0))
    record = json.loads(first[1])["record"]
    second = list(records.export_lines([record], producer=PRODUCER, exported_at=T0))
    assert json.loads(second[1]) == {"type": "record", "source_id": None, "record": record}
    assert json.loads(second[0])["unstripped"] == []


@settings(max_examples=300, deadline=None)
@given(st.text(alphabet=st.characters(categories=("Cs", "Co", "Cc", "Zs", "Po", "Sm", "Ll"))))
def test_h5_the_rule_never_raises(value: str) -> None:
    local_form(value)
    is_remote(value)
    export_name(value)


def test_h5_a_lone_surrogate_is_refused_and_exported_as_the_placeholder() -> None:
    value = "a\ud800b"
    assert local_form(value) is None and export_name(value) == P
