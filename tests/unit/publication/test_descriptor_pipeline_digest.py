"""The publication record can name the pipeline file of the run: `decoy-publication/v2`.

A run that gives no digest writes `v1` as before, and every `v1` record still reads.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.publication import PublicationRequest, decode_descriptor, encode_descriptor
from tests.unit.publication import _doc
from tests.unit.publication._publish_support import descriptor
from tests.unit.publication._stage_support import Run, deliver
from tests.unit.publication._vault_publish_support import binding

DIGEST = "5" * 64
V2 = "decoy-publication/v2"


def v2_doc(**over: Any) -> dict[str, Any]:
    return _doc.doc(**{"schema": V2, "pipeline_sha256": DIGEST, **over})


def test_a_v2_record_reads_back_the_same_bytes() -> None:
    data = _doc.encode(v2_doc())
    read = decode_descriptor(data)
    assert read.pipeline_sha256 == DIGEST
    assert encode_descriptor(read) == data


def test_a_v1_record_names_no_pipeline() -> None:
    data = _doc.encode(_doc.doc())
    assert decode_descriptor(data).pipeline_sha256 is None


@pytest.mark.parametrize(
    ("document", "check"),
    [
        (_doc.doc(pipeline_sha256=DIGEST), "unknown_field"),
        (_doc.doc(schema=V2), "missing_field"),
        (v2_doc(pipeline_sha256=None), "wrong_type"),
        (v2_doc(pipeline_sha256=DIGEST + "\n"), "bad_token"),
        (_doc.doc(schema="decoy-publication/v3"), "schema_unknown"),
        (_doc.doc(schema=2), "schema_unknown"),
    ],
    ids=["v1_extra", "v2_without", "v2_null", "v2_newline", "v3", "schema_number"],
)
def test_a_record_that_does_not_fit_its_tag_is_refused(
    document: dict[str, Any], check: str
) -> None:
    with pytest.raises(ValueError) as caught:
        decode_descriptor(_doc.encode(document))
    assert str(caught.value) == f"descriptor_refused:{check}"


@pytest.mark.parametrize("digest", ["", "5" * 63, "sha256:" + DIGEST, DIGEST + "\n", "A" * 64, 5])
def test_a_request_takes_only_a_hex_digest(digest: Any) -> None:
    with pytest.raises(ValueError, match="pipeline_sha256"):
        PublicationRequest("op", pipeline_sha256=digest)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX durable pointer")
@pytest.mark.parametrize("vault", [False, True], ids=["plain", "vault"])
@pytest.mark.parametrize("digest", [None, DIGEST], ids=["no_digest", "digest"])
def test_a_delivered_run_records_the_digest_it_was_given(
    run: Run, vault: bool, digest: str | None
) -> None:
    stage = run.open(pipeline_sha256=digest)
    run.stage_files(stage)
    if vault:
        (run.base / "vaults").mkdir()
        bound, root_fd = binding("ambient", run.base)
        assert root_fd == -1
        stage.set_vault(bound)
    assert deliver(stage).state == "delivered"
    record = descriptor(run.folder / "r1")
    assert (record["vault"] is not None) == vault
    if digest is None:
        assert record["schema"] == "decoy-publication/v1"
        assert "pipeline_sha256" not in record
    else:
        assert (record["schema"], record["pipeline_sha256"]) == (V2, digest)
