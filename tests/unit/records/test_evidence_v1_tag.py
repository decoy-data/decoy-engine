"""E4b: the evidence kind writes ``cli-evidence/v1`` and still reads ``cli-local-1`` as an alias."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.records import RecordError, canonical_bytes, kind_spec
from decoy_engine.signed_evidence import SignedEvidenceError
from decoy_engine.signed_evidence._statement import parse_statement
from tests.unit.records._helpers import CORPUS, INVOCATION, PRODUCER, T0, corpus, make, raw_of

NEW_TAG = "cli-evidence/v1"
OLD_TAG = "cli-local-1"
OLD_RECORD = "decoy-record-evidence-cli-local-1.json"
# The id and digest the engine stamped on this record before E4b. The file is never regenerated.
OLD_ID = "sha256:e7dd0b65ef360c892f259ede9e8ce8987192b12ed978261afc691aa9fd6be4cc"
_BUILD: dict[str, Any] = {"producer": PRODUCER, "invocation_id": INVOCATION, "created_at": T0}
OLD_DIGEST = "sha256:c2d01ad640fd970bdef8c6f71a45b3d6a5a5d8556fe81f4a8ebdf078d60313b3"


def _export(rec: dict[str, Any], **kw: Any) -> tuple[Any, list[Any]]:
    lines = list(records.export_lines([rec], producer=PRODUCER, exported_at=T0, **kw))
    header, *items = records.read_export(lines)
    return header, items


def _new_record() -> dict[str, Any]:
    return raw_of(make("evidence", corpus("evidence-cli-evidence-v1.json")))


def test_evidence_kind_writes_the_new_tag_and_reads_the_old_one() -> None:
    spec = kind_spec("evidence")
    assert spec is not None
    assert spec.payload_schema == NEW_TAG and spec.read_aliases == frozenset({OLD_TAG})


def test_a_cli_evidence_v1_manifest_stores_reads_and_exports() -> None:
    manifest = corpus("evidence-cli-evidence-v1.json")
    env = make("evidence", manifest)
    assert env.payload_schema == NEW_TAG and env.payload == manifest
    got = records.decode(records.encode(env))
    assert isinstance(got, records.DecodedRecord)
    assert got.view.manifest_hash == manifest["manifest_hash"]  # type: ignore[attr-defined]
    header, (item,) = _export(raw_of(env))
    assert header.withheld_records == () and header.paths_stripped is True
    payload = item.record.raw["payload"]
    assert payload["input_fingerprints"]["claims"]["path"] == "claims.csv"
    assert "/srv/" not in str(payload)


def test_the_new_corpus_entry_is_the_old_manifest_with_only_the_tag_and_its_hash_changed() -> None:
    old = corpus("evidence-cli-local-1.json")
    new = corpus("evidence-cli-evidence-v1.json")
    assert old.pop("schema_version") == OLD_TAG and new.pop("schema_version") == NEW_TAG
    # The manifest hash covers the tag, so it moves with it.
    assert old.pop("manifest_hash") != new.pop("manifest_hash")
    assert old == new


def test_an_old_cli_local_1_envelope_reads_byte_for_byte_with_its_own_id() -> None:
    data = (CORPUS / OLD_RECORD).read_bytes()
    got = records.decode(data)
    assert isinstance(got, records.DecodedRecord) and got.kind == "evidence"
    assert got.id == OLD_ID and got.raw["payload_digest"] == OLD_DIGEST
    assert got.raw["payload_schema"] == OLD_TAG and got.raw["payload"]["schema_version"] == OLD_TAG
    assert records.encode(got.raw) == data


def test_an_old_cli_local_1_envelope_exports_with_paths_stripped_not_withheld() -> None:
    got = records.decode((CORPUS / OLD_RECORD).read_bytes())
    assert isinstance(got, records.DecodedRecord)
    header, (item,) = _export(got.raw)
    assert header.withheld_records == () and header.record_count == 1
    assert header.paths_stripped is True
    payload = item.record.raw["payload"]
    assert payload["input_fingerprints"]["claims"]["path"] == "claims.csv"
    assert item.record.raw["payload_schema"] == OLD_TAG
    # keep_paths copies the old record untouched, id included.
    _, (kept,) = _export(got.raw, keep_paths=True)
    assert kept.record.raw == got.raw


def test_an_old_and_a_new_evidence_record_decode_to_the_same_kind_and_fields() -> None:
    old = records.decode((CORPUS / OLD_RECORD).read_bytes())
    new = records.decode(canonical_bytes(_new_record()))
    assert isinstance(old, records.DecodedRecord) and isinstance(new, records.DecodedRecord)
    assert old.kind == new.kind == "evidence"
    a = old.view.model_dump(exclude={"schema_version", "manifest_hash"})  # type: ignore[attr-defined]
    b = new.view.model_dump(exclude={"schema_version", "manifest_hash"})  # type: ignore[attr-defined]
    assert a == b
    assert old.view.schema_version == OLD_TAG  # type: ignore[attr-defined]
    assert new.view.schema_version == NEW_TAG  # type: ignore[attr-defined]


def test_a_writer_cannot_stamp_an_inner_cli_local_1_under_the_new_tag() -> None:
    with pytest.raises(RecordError) as caught:
        records.build("evidence", corpus("evidence-cli-local-1.json"), **_BUILD)
    assert caught.value.code == "record_invalid"
    assert caught.value.fields == ("payload.schema_version",)


@pytest.mark.parametrize("tag", ["cli-local-2", "cli-evidence/v2", "other/v1", ""])
def test_any_other_inner_tag_is_refused(tag: str) -> None:
    manifest = copy.deepcopy(corpus("evidence-cli-evidence-v1.json"))
    manifest["schema_version"] = tag
    with pytest.raises(RecordError) as caught:
        records.build("evidence", manifest, **_BUILD)
    assert caught.value.code == "record_invalid"


@pytest.mark.parametrize(
    ("outer", "inner"),
    [
        (NEW_TAG, OLD_TAG),
        # The grammar reads `family-N` and `family/vN` as one family and major, so the check
        # must compare the stored tag, not the kind's write tag.
        ("cli-evidence-1", NEW_TAG),
        (OLD_TAG, NEW_TAG),
    ],
)
def test_a_stored_record_whose_inner_tag_differs_from_its_outer_tag_is_refused(
    outer: str, inner: str
) -> None:
    from tests.unit.records._helpers import seal

    raw = _new_record()
    raw["payload_schema"] = outer
    raw["payload"]["schema_version"] = inner
    with pytest.raises(RecordError) as caught:
        records.decode(canonical_bytes(seal(raw)))
    assert caught.value.code == "record_invalid"
    assert caught.value.fields == ("payload.schema_version",)


@pytest.mark.parametrize("tag", [OLD_TAG, NEW_TAG])
def test_a_cli_manifest_without_a_statement_schema_is_unsigned_legacy(tag: str) -> None:
    manifest = canonical_bytes({"schema_version": tag, "producer": "decoy-cli"})
    with pytest.raises(SignedEvidenceError) as caught:
        parse_statement(manifest)
    assert caught.value.status == "UNSUPPORTED"
    assert caught.value.code == "LEGACY_INTEGRITY_ONLY"


@pytest.mark.parametrize(
    "name",
    [
        "evidence-cli-local-1-legacy.json",
        "evidence-cli-local-1-project.json",
        "evidence-cli-local-1-baseline.json",
        "evidence-cli-local-1-compiled.json",
    ],
)
def test_every_cli_local_1_sample_decodes_and_exports_through_the_alias(name: str) -> None:
    from tests.unit.records._helpers import seal

    raw = _new_record()
    raw["payload"] = corpus(name)
    raw["payload_schema"] = OLD_TAG
    sealed = seal(raw)
    got = records.decode(canonical_bytes(sealed))
    assert isinstance(got, records.DecodedRecord) and got.raw["payload_schema"] == OLD_TAG
    header, (item,) = _export(got.raw)
    assert header.withheld_records == () and header.record_count == 1
    assert item.record.raw["payload_schema"] == OLD_TAG
