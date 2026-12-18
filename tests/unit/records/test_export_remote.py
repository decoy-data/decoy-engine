"""A default export holds no remote location: rows X1 to X14 and X17 of the export-remote-path plan.

Every record is a real decoded record, built from the evidence corpus with ``records.build``.
The sentinel is the word ``marker``; each refusal row asserts it is absent from the export.
The X17 golden lines were captured on the base engine by
``tests/unit/records/_capture_export_parity.py``.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.reasons import REMOTE_LOCATION
from decoy_engine.records import canonical_bytes
from tests.unit.records._export_kinds import BUILDERS, PARITY, RUN_RESULT_CORPUS, export
from tests.unit.records._helpers import (
    SHA_A,
    evidence_corpus,
    make,
    raw_of,
    sample_payload,
    seal,
)

P = REMOTE_LOCATION
T = "marker"
URL_USER = f"https://u:{T}@h/x"


def _evidence(edit: Callable[[dict[str, Any]], None] | None = None, **kw: Any) -> dict[str, Any]:
    payload = evidence_corpus("evidence-cli-local-1.json")
    if edit is not None:
        edit(payload)
    return raw_of(make("evidence", payload, **kw))


def _run_result(sample_scratch: str | None = None, log_path: str | None = None) -> dict[str, Any]:
    payload = json.loads(RUN_RESULT_CORPUS.read_text(encoding="utf-8"))
    if sample_scratch is not None:
        payload["sample"] = {
            "rows": 10,
            "roots": ["members"],
            "head_tables": {},
            "scratch": sample_scratch,
        }
    if log_path is not None:
        payload["links"]["log"] = {"path": log_path, "sha256": SHA_A}
    return raw_of(make("run-result", payload))


def _read(lines: list[bytes]) -> tuple[Any, list[Any]]:
    header, *items = records.read_export(lines)
    return header, items


def _one(rec: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    lines = export([rec])
    assert T.encode() not in b"".join(lines)
    header, (item,) = _read(lines)
    assert isinstance(item.record, records.DecodedRecord)
    return header, item.record.raw


def _payload(rec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = _one(rec)[1]["payload"]
    return out


# Planted records, one builder per row.


def x1() -> dict[str, Any]:
    return _evidence(lambda p: p.update(pipeline_path=f"https://h/hook/{T}"))


def x2() -> dict[str, Any]:
    def edit(p: dict[str, Any]) -> None:
        p["input_fingerprints"]["claims"]["path"] = f"//id.example/callback?access_token={T}"

    return _evidence(edit)


def _rekey(mapping: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    return {new if k == old else k: v for k, v in mapping.items()}


def x3() -> dict[str, Any]:
    def edit(p: dict[str, Any]) -> None:
        for field in ("input_fingerprints", "output_fingerprints", "row_counts"):
            p[field] = _rekey(p[field], "claims", URL_USER)

    return _evidence(edit)


def x4() -> dict[str, Any]:
    warning = {"code": "probe", "provider": None, "column": URL_USER, "detail": {"note": T}}
    return _evidence(lambda p: p.update(warnings=[warning]))


def _x5_baseline(p: dict[str, Any]) -> None:
    p["scan_baseline"] = {
        "path": f"https:\\\\h\\{T}.json",
        "fingerprint": None,
        "fingerprint_method": None,
        "size_bytes": None,
    }


def _x5_output(p: dict[str, Any]) -> None:
    p["output_fingerprints"]["ledger"]["path"] = f"s3://bucket/{T}/ledger.txt"


def _x5_input(p: dict[str, Any]) -> None:
    p["input_fingerprints"]["médecins"]["path"] = f"https://intranet.corp/{T}/médecins.csv"


def _x5_project(p: dict[str, Any]) -> None:
    p.update(path_base="project", project_manifest=f"https:/h/hook/{T}")


X5_EDITS = {
    "scan_baseline": (_x5_baseline, lambda p: p["scan_baseline"]["path"]),
    "output": (_x5_output, lambda p: p["output_fingerprints"]["ledger"]["path"]),
    "input": (_x5_input, lambda p: p["input_fingerprints"]["médecins"]["path"]),
    "project_manifest": (_x5_project, lambda p: p["project_manifest"]),
}


def x6() -> dict[str, Any]:
    def edit(p: dict[str, Any]) -> None:
        p["strategies"][0]["table"] = URL_USER
        p["row_counts"] = _rekey(p["row_counts"], "claims", URL_USER)
        p["timings"][0]["column"] = f"https:\\/\\/h\\/{T}"
        p["key_label"] = f"//u:{T}@h"

    return _evidence(edit)


def _x7_keys() -> tuple[str, str, str]:
    return f"https://a:{T}@h/x", f"https://b:{T}@h/y", f"https://c:{T}@h/z"


def x7() -> dict[str, Any]:
    a, b, c = _x7_keys()

    def edit(p: dict[str, Any]) -> None:
        p["row_counts"] = {a: 1, b: 2, c: 3, "(remote location) (2)": 4}
        fps = p["input_fingerprints"]
        p["input_fingerprints"] = {a: fps["claims"], b: fps["médecins"]}

    return _evidence(edit)


def x8() -> list[dict[str, Any]]:
    return [
        _evidence(labels={"pipeline": f"https:/h/hook/{T}"}),
        _evidence(labels={"pipeline": f"https%3A%2F%2Fh%2Fhook%2F{T}"}),
    ]


def x12() -> list[dict[str, Any]]:
    planted = _run_result(sample_scratch=f"https:/h/hook/{T}", log_path=f"https:/h/hook/{T}")
    sample = raw_of(make("sample-run", sample_payload(scratch_dir=URL_USER)))
    return [planted, sample]


def _x13_pair() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """An evidence record and a linked sample-run with four unknown envelope keys, and the same
    sample-run without them."""
    evidence = _evidence()
    clean = raw_of(make(links=[{"rel": "evidence", "id": evidence["id"]}]))
    extra = copy.deepcopy(clean)
    extra["labels"][f"https://h/hook/{T}"] = "local"
    extra["note"] = f"Bearer {T}"
    extra["links"][0]["note"] = T
    extra["producer"]["build"] = T
    return [evidence, seal(extra)], [evidence, clean]


def x13() -> list[dict[str, Any]]:
    return _x13_pair()[0]


# X1 to X8.


def test_x1_a_remote_pipeline_path_is_the_placeholder() -> None:
    assert _payload(x1())["pipeline_path"] == P


def test_x2_a_query_token_path_is_the_placeholder() -> None:
    assert _payload(x2())["input_fingerprints"]["claims"]["path"] == P


def test_x3_a_userinfo_key_is_renamed_in_every_map_and_keeps_its_entry() -> None:
    before = evidence_corpus("evidence-cli-local-1.json")
    out = _payload(x3())
    assert set(out["row_counts"]) == {P, "médecins"}
    assert out["row_counts"][P] == before["row_counts"]["claims"]
    assert out["row_counts"]["médecins"] == before["row_counts"]["médecins"]
    assert set(out["input_fingerprints"]) == {P, "médecins"}
    assert (
        out["input_fingerprints"][P]["fingerprint"]
        == (before["input_fingerprints"]["claims"]["fingerprint"])
    )
    assert out["input_fingerprints"][P]["path"] == "claims.csv"
    assert set(out["output_fingerprints"]) == {P, "ledger"}
    assert out["output_fingerprints"][P]["size_bytes"] == 2048


def test_x4_a_remote_warning_column_is_the_placeholder_and_detail_is_dropped() -> None:
    (warning,) = _payload(x4())["warnings"]
    assert warning == {"code": "probe", "provider": None, "column": P, "detail": {}}


@pytest.mark.parametrize("field", sorted(X5_EDITS))
def test_x5_each_remote_evidence_path_is_the_placeholder(field: str) -> None:
    edit, read = X5_EDITS[field]
    assert read(_payload(_evidence(edit))) == P


def test_x6_one_raw_name_gets_one_name_and_distinct_raws_get_distinct_names() -> None:
    out = _payload(x6())
    table = out["strategies"][0]["table"]
    assert table in out["row_counts"] and out["row_counts"][table] == 2
    names = {table, out["timings"][0]["column"], out["key_label"]}
    assert len(names) == 3
    assert names == {P, "(remote location) (2)", "(remote location) (3)"}
    assert out["strategies"][1]["table"] == "claims"


def test_x7_numbered_names_skip_a_literal_and_follow_code_point_order() -> None:
    out = _payload(x7())
    assert out["row_counts"] == {
        P: 1,
        "(remote location) (3)": 2,
        "(remote location) (4)": 3,
        "(remote location) (2)": 4,
    }
    assert set(out["input_fingerprints"]) == {P, "(remote location) (3)"}
    assert out["input_fingerprints"][P]["path"] == "claims.csv"
    assert out["input_fingerprints"]["(remote location) (3)"]["path"] == "médecins.csv"


def test_x8_a_remote_pipeline_label_is_the_placeholder() -> None:
    lines = export(x8())
    assert T.encode() not in b"".join(lines)
    header, items = _read(lines)
    assert [i.record.raw["labels"]["pipeline"] for i in items] == [P, P]
    assert header.withheld_records == ()


# X9 to X11.


def _planted() -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = {
        "x1": [x1()],
        "x2": [x2()],
        "x3": [x3()],
        "x4": [x4()],
        "x6": [x6()],
        "x7": [x7()],
        "x8": x8(),
        "x12": x12(),
    }
    for field, (edit, _) in X5_EDITS.items():
        rows[f"x5-{field}"] = [_evidence(edit)]
    return rows


@pytest.mark.parametrize("row", sorted(_planted()))
def test_x9_a_record_that_held_a_refused_value_is_listed_unstripped(row: str) -> None:
    recs = _planted()[row]
    header, items = _read(export(recs))
    assert header.paths_stripped is True and header.withheld_records == ()
    listed = {(u.id, u.source_id) for u in header.unstripped}
    assert listed == {(i.record.id, r["id"]) for i, r in zip(items, recs, strict=True)}


def test_x9_an_envelope_with_unknown_keys_is_listed_unstripped() -> None:
    recs = x13()
    header, items = _read(export(recs))
    assert [(u.id, u.source_id) for u in header.unstripped] == [(items[1].record.id, recs[1]["id"])]


def test_x9_a_record_with_local_values_only_is_not_listed() -> None:
    header, _ = _read(export([_evidence()]))
    assert header.unstripped == () and header.paths_stripped is True


def _x10_records() -> list[dict[str, Any]]:
    recs = [r for row in _planted().values() for r in row]
    evidence = recs[0]
    recs.append(raw_of(make(links=[{"rel": "evidence", "id": evidence["id"]}])))
    return recs


def test_x10_one_export_of_every_planted_record_holds_no_marker() -> None:
    recs = _x10_records()
    lines = export(recs)
    assert T.encode() not in b"".join(lines)
    header, items = _read(lines)
    assert len(items) == len(recs) and header.withheld_records == ()
    for item in items:
        assert isinstance(item.record, records.DecodedRecord)
        raw = item.record.raw
        assert records.record_id(raw) == raw["id"]
        assert raw["payload_digest"] == records.payload_digest(raw["payload"])
    assert items[-1].record.raw["links"][0]["id"] == items[0].record.id


def test_x11_keep_paths_keeps_every_planted_value_and_key() -> None:
    recs = _x10_records() + x13()
    lines = export(recs, keep_paths=True)
    header, items = _read(lines)
    assert header.unstripped == () and header.paths_stripped is False
    for original, item in zip(recs, items, strict=True):
        assert canonical_bytes(item.record.raw) == canonical_bytes(original)
        assert item.source_id is None
    extra = items[-1].record.raw
    assert extra["note"] == f"Bearer {T}" and extra["producer"]["build"] == T
    assert extra["labels"][f"https://h/hook/{T}"] == "local" and extra["links"][0]["note"] == T


# X12 to X14.


def test_x12_remote_run_result_and_sample_paths_are_the_placeholder() -> None:
    planted, sample = x12()
    local = _run_result(sample_scratch=".decoy/sample/abc")
    lines = export([planted, sample, local])
    assert T.encode() not in b"".join(lines)
    header, items = _read(lines)
    assert all(isinstance(i.record, records.DecodedRecord) for i in items)
    out = [i.record.raw["payload"] for i in items]
    assert out[0]["links"]["log"]["path"] == P and out[0]["sample"]["scratch"] == P
    assert out[1]["scratch_dir"] == P
    assert out[2]["sample"]["scratch"] == "abc"
    assert {u.source_id for u in header.unstripped} == {planted["id"], sample["id"]}


def test_x13_unknown_envelope_keys_are_dropped_and_known_keys_kept() -> None:
    planted, clean = _x13_pair()
    header, items = _read(export(planted))
    _, twins = _read(export(clean))
    raw = items[1].record.raw
    assert isinstance(items[1].record, records.DecodedRecord)
    assert "note" not in raw and "build" not in raw["producer"]
    assert set(raw["labels"]) == {"pipeline", "tables", "status"}
    assert set(raw["links"][0]) == {"rel", "id"}
    assert raw == twins[1].record.raw
    assert records.record_id(raw) == raw["id"]
    assert raw["links"][0]["id"] == items[0].record.id
    assert [u.source_id for u in header.unstripped] == [planted[1]["id"]]


def test_x14_a_label_table_reserves_the_placeholder() -> None:
    def edit(p: dict[str, Any]) -> None:
        p["row_counts"] = {f"https://a:{T}@h/x": 7, "médecins": 1}
        p["strategies"][0]["table"] = f"https://b:{T}@h/y"

    rec = _evidence(edit, labels={"pipeline": "pipelines/claims.yaml", "tables": [P]})
    out = _payload(rec)
    assert out["row_counts"] == {"(remote location) (2)": 7, "médecins": 1}
    assert out["strategies"][0]["table"] == "(remote location) (3)"


# X17.


def test_x17_clean_records_keep_their_exported_bytes() -> None:
    kinds = sorted(BUILDERS)
    lines = export([BUILDERS[k]() for k in kinds])
    header = json.loads(lines[0])
    assert header["unstripped"] == [] and header["withheld_records"] == []
    for kind, line in zip(kinds, lines[1:], strict=True):
        assert line == (PARITY / f"{kind}.jsonl").read_bytes(), kind
    again = export([json.loads(line)["record"] for line in lines[1:]])
    assert json.loads(again[0])["unstripped"] == []
    for first, second in zip(lines[1:], again[1:], strict=True):
        assert json.loads(second) == {**json.loads(first), "source_id": None}


def test_x17_typed_values_are_never_judged() -> None:
    by_kind = {k: json.loads((PARITY / f"{k}.jsonl").read_bytes())["record"] for k in BUILDERS}
    scan = by_kind["scan-set"]["payload"]["tables"][0]["descriptor"]
    assert scan["delimiter"] == "\t"
    layout = by_kind["evidence"]["payload"]["output_fingerprints"]["ledger"]["layout"]
    assert layout["columns"][0]["pad"] == " "
    run = by_kind["run-result"]
    assert run["producer"]["version"] == "0.4.0.dev3+g1a2b3c"
    assert run["payload"]["producer"]["cli_version"] == "0.4.0.dev3+g1a2b3c"


@pytest.mark.parametrize("old", ["pandas", "unified_slice"])
def test_a_sealed_record_with_an_old_native_state_is_exported_not_withheld(old: str) -> None:
    from tests.unit.records._export_kinds import run_result_record

    record = run_result_record()
    record["payload"]["route"]["native"]["state"] = old
    from tests.unit.records._helpers import seal

    lines = export([seal(record)])
    header = json.loads(lines[0])
    assert header["withheld_records"] == [] and header["unstripped"] == []
    assert json.loads(lines[1])["record"]["payload"]["route"]["native"]["state"] == old


def test_an_unknown_native_state_is_still_withheld() -> None:
    from tests.unit.records._export_kinds import run_result_record
    from tests.unit.records._helpers import seal

    record = run_result_record()
    record["payload"]["route"]["native"]["state"] = "zz_marker_state"
    header = json.loads(export([seal(record)])[0])
    assert len(header["withheld_records"]) == 1


def test_the_export_states_cover_the_writer_states() -> None:
    from typing import get_args

    from decoy_engine.records._historical import RunResultExport
    from decoy_engine.run_result import NativeRoute

    def words(model: Any) -> set[str]:
        (literal,) = (
            a for a in get_args(model.model_fields["state"].annotation) if a is not type(None)
        )
        return set(get_args(literal))

    export_native = RunResultExport.model_fields["route"].annotation.model_fields["native"]
    (export_route,) = (a for a in get_args(export_native.annotation) if a is not type(None))
    assert words(NativeRoute) <= words(export_route)
    assert {"pandas", "unified_slice"} <= words(export_route)
