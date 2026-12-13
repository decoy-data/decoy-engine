"""E4a: a kind reads the older schema tags it lists as exact aliases, and nothing else."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from decoy_engine import records
from decoy_engine.records import _registry
from decoy_engine.records._export_rules import pointer_rule
from decoy_engine.records._read_model import read_model_of
from decoy_engine.records._registry import KindSpec
from tests.unit.records._helpers import INVOCATION, PRODUCER, T0, raw_of, seal

KIND = "t-evidence"
WRITE_TAG = "t-evidence/v1"
ALIAS = "t-local-1"
PATH = "/work/data/in.csv"


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: str


def _spec(**over: Any) -> KindSpec:
    args: dict[str, Any] = {
        "kind": KIND,
        "payload_schema": WRITE_TAG,
        "write_model": _Payload,
        "read_model": read_model_of(_Payload),
        "path_fields": ("/payload/source",),
        "export_rule": pointer_rule(("/payload/source",)),
        "diff_rule": "t",
        "canary_fixture": "t",
        "read_aliases": frozenset({ALIAS}),
    }
    args.update(over)
    return KindSpec(**args)


@pytest.fixture(autouse=True)
def _test_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(_registry._registry, KIND, _spec())


def _record(tag: str) -> dict[str, Any]:
    env = records.build(
        KIND,
        {"source": PATH},
        producer=PRODUCER,
        invocation_id=INVOCATION,
        created_at=T0,
    )
    raw = raw_of(env)
    assert raw["payload_schema"] == WRITE_TAG
    return seal({**raw, "payload_schema": tag})


def test_a_record_with_an_aliased_tag_reads_with_the_current_model() -> None:
    """AT-E4a1."""
    got = records.decode(records.encode(_record(ALIAS)))
    assert isinstance(got, records.DecodedRecord)
    assert got.view.model_dump()["source"] == PATH
    assert got.raw["payload_schema"] == ALIAS


def test_the_write_tag_still_reads() -> None:
    got = records.decode(records.encode(_record(WRITE_TAG)))
    assert isinstance(got, records.DecodedRecord)


def test_an_aliased_record_is_stripped_in_a_default_export_not_withheld() -> None:
    """AT-E4a2."""
    lines = list(
        records.export_lines([_record(ALIAS)], producer=PRODUCER, exported_at=T0, keep_paths=False)
    )
    items = list(records.read_export(lines))
    header = items[0]
    assert header.withheld_records == ()
    assert header.paths_stripped is True
    assert len(items) == 2
    payload = items[1].record.raw["payload"]
    assert PATH not in str(payload)
    assert items[1].record.raw["payload_schema"] == ALIAS


@pytest.mark.parametrize("tag", ["t-local-2", "t-local-0", "t-other-1", "x"])
def test_an_unlisted_tag_is_refused_corrupt(tag: str) -> None:
    """AT-E4a3: the alias is exact, not a family; an unknown tag keeps today's refusal."""
    with pytest.raises(records.RecordError) as err:
        records.decode(records.encode(_record(tag)))
    assert err.value.code == "record_corrupt"


def test_an_unlisted_tag_is_withheld_from_a_default_export() -> None:
    lines = list(
        records.export_lines(
            [_record("t-local-2")], producer=PRODUCER, exported_at=T0, keep_paths=False
        )
    )
    header = next(iter(records.read_export(lines)))
    assert len(header.withheld_records) == 1


@pytest.mark.parametrize(
    "aliases",
    [
        frozenset({WRITE_TAG}),
        frozenset({"no-major"}),
        frozenset({"t-local-01"}),
        frozenset({"t-evidence/v2"}),
        frozenset({"t-evidence-1"}),
        frozenset({ALIAS, "bad tag"}),
    ],
)
def test_a_kind_spec_refuses_a_self_or_malformed_alias(aliases: frozenset[str]) -> None:
    """AT-E4a4: refused when the spec is built, so it never reaches register_kind."""
    with pytest.raises(ValueError):
        _spec(kind="t-new", read_aliases=aliases)


def test_a_reserved_kind_declares_no_alias() -> None:
    with pytest.raises(ValueError):
        KindSpec(kind="t-res", payload_schema="t-res/v1", read_aliases=frozenset({ALIAS}))


def test_accepts_is_canonical_or_exact_alias() -> None:
    spec = _spec()
    assert spec.accepts_tag(WRITE_TAG) and spec.accepts_tag(ALIAS)
    assert not spec.accepts_tag("t-local-2") and not spec.accepts_tag(None)


def test_is_read_alias_is_exact_and_guards_non_strings() -> None:
    spec = _spec()
    assert spec.is_read_alias(ALIAS)
    assert not spec.is_read_alias(WRITE_TAG)
    assert not spec.is_read_alias("t-local-2")
    assert not spec.is_read_alias(None) and not spec.is_read_alias(["t-local-1"])


def test_a_later_major_of_the_write_tag_needs_a_newer_reader() -> None:
    got = records.decode(records.encode(_record("t-evidence/v2")))
    assert isinstance(got, records.RecordNeedsNewer)
