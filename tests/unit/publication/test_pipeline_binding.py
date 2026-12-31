"""A stored record answers a request that names a pipeline only when it names the same one."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.publication import (
    PublicationRequest,
    decode_descriptor,
    encode_descriptor,
    publish_tables,
)
from decoy_engine.publication._sink_state import Exit, recover
from tests.fileaccess.publication._chain_support import anchor_at
from tests.unit.publication import _doc
from tests.unit.publication._publish_support import make_out, tables
from tests.unit.publication._vault_publish_support import OUT_REL, prepare

A, B = "a" * 64, "b" * 64
V2 = "decoy-publication/v2"
CONFLICT = str(reasons.decoy.PUBLICATION_OPERATION_CONFLICT)

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX durable publish")


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    anchor_at(monkeypatch, tmp_path)
    prepare(tmp_path)
    return tmp_path


def _publish(base: Path, op: str, digest: str | None) -> Any:
    out, _ = make_out("ambient", base, OUT_REL)
    return publish_tables(out, tables("seed"), PublicationRequest(op, pipeline_sha256=digest))


def _record(base: Path) -> bytes:
    return (base / OUT_REL / "_decoy_publication.json").read_bytes()


@posix
@pytest.mark.parametrize("second_op", ["one", "two"], ids=["same_operation", "other_operation"])
@pytest.mark.parametrize("stored", [A, None], ids=["other_digest", "v1"])
def test_a_record_of_another_pipeline_is_not_adopted(
    base: Path, stored: str | None, second_op: str
) -> None:
    first = _publish(base, "one", stored)
    before = _record(base)
    again = _publish(base, second_op, B)
    assert (again.outcome, again.reason_code) == ("operation_conflict", CONFLICT)
    assert not again.durable
    assert _record(base) == before
    assert again.result_id == first.result_id  # the content alone is the same


@posix
@pytest.mark.parametrize(
    ("stored", "asked"), [(A, A), (A, None), (None, None)], ids=["same", "none_asked", "both_none"]
)
def test_a_record_that_meets_the_request_is_adopted(
    base: Path, stored: str | None, asked: str | None
) -> None:
    _publish(base, "one", stored)
    assert _publish(base, "one", asked).outcome == "already_committed"


@posix
@pytest.mark.parametrize("stored", [A, None], ids=["other_digest", "v1"])
def test_recovery_of_an_uncertain_commit_compares_the_pipeline(
    base: Path, stored: str | None
) -> None:
    done = _publish(base, "one", stored)
    uncertain = replace(
        done, outcome="commit_uncertain", reason_code=None, durable=False, visible=True
    )
    out, _ = make_out("ambient", base, OUT_REL)
    exit_, receipt = recover(out, uncertain, B)
    assert exit_ is not Exit.FOUND
    assert (receipt.outcome, receipt.reason_code) == ("operation_conflict", CONFLICT)
    assert not receipt.durable
    met, sealed = recover(out, uncertain, stored)
    assert (met, sealed.outcome) == (Exit.FOUND, "already_committed")


@pytest.mark.parametrize(
    ("over", "check"),
    [({"pipeline_sha256": A}, "unknown_field"), ({"schema": V2}, "missing_field")],
    ids=["v1_with_digest", "v2_without"],
)
def test_the_encoder_refuses_a_tag_that_does_not_fit_the_digest(
    over: dict[str, Any], check: str
) -> None:
    descriptor = replace(decode_descriptor(_doc.encode(_doc.doc())), **over)
    with pytest.raises(ValueError) as caught:
        encode_descriptor(descriptor)
    assert str(caught.value) == f"descriptor_refused:{check}"
