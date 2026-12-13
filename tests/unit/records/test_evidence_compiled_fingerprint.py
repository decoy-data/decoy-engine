"""LANG-SIDECAR FP-E1: the optional ``compiled_pipeline_fingerprint`` of the ``cli-local-1`` evidence payload."""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from decoy_engine import records
from decoy_engine.records import RecordError, canonical_bytes
from decoy_engine.records._payloads import EvidencePayload
from tests.unit.records._helpers import evidence_corpus, make, raw_of

SAMPLE = "evidence-cli-local-1-compiled.json"
OLD_SAMPLES = (
    "evidence-cli-local-1.json",
    "evidence-cli-local-1-legacy.json",
    "evidence-cli-local-1-project.json",
    "evidence-cli-local-1-baseline.json",
)
# Bare 64 lowercase hex digits: not the `sha256:` tagged form, and no other case or length.
BAD_FORMS = [
    "sha256:" + "a" * 64,
    "A" * 64,
    "a" * 63,
    "a" * 65,
    "a" * 63 + "g",
    "a" * 64 + "\n",
    "",
    7,
]


def test_f7_the_corpus_sample_decodes_and_keeps_its_bytes() -> None:
    manifest = evidence_corpus(SAMPLE)
    model = EvidencePayload.model_validate(manifest)
    assert model.compiled_pipeline_fingerprint == manifest["compiled_pipeline_fingerprint"]
    env = make("evidence", manifest, labels={})
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)
    decoded = records.decode(records.encode(env))
    assert isinstance(decoded, records.DecodedRecord)
    assert (
        decoded.raw["payload"]["compiled_pipeline_fingerprint"]
        == (manifest["compiled_pipeline_fingerprint"])
    )


@pytest.mark.parametrize("bad", BAD_FORMS)
def test_f7_a_wrong_form_is_refused(bad: object) -> None:
    manifest = deepcopy(evidence_corpus(SAMPLE))
    manifest["compiled_pipeline_fingerprint"] = bad
    with pytest.raises(ValidationError):
        EvidencePayload.model_validate(manifest)
    with pytest.raises(RecordError):
        make("evidence", manifest, labels={})


@pytest.mark.parametrize("name", OLD_SAMPLES)
def test_f7_a_manifest_without_the_field_reads_and_keeps_its_bytes(name: str) -> None:
    manifest = evidence_corpus(name)
    assert "compiled_pipeline_fingerprint" not in manifest
    env = make("evidence", manifest, labels={})
    assert "compiled_pipeline_fingerprint" not in env.payload
    assert "compiled_pipeline_fingerprint" not in raw_of(env)["payload"]
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)


def test_f7_the_field_is_optional_and_never_given_a_stored_default() -> None:
    assert EvidencePayload.model_fields["compiled_pipeline_fingerprint"].default is None
    assert not EvidencePayload.model_fields["compiled_pipeline_fingerprint"].is_required()
