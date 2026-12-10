"""INIT-FK-KEYS E1b: a likely-unique key is flagged in its note, never rewritten.

The helpers and fixtures are the ones of `test_keys.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import write_fixed_width
from decoy_engine.config import parse_pipeline_config
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.distribution_behavior import distribution_behavior_for
from decoy_engine.detection.types import DetectorMatch
from decoy_engine.profiling import (
    DETECTOR_DESCRIPTORS,
    ScanSet,
    StarterConfig,
    scan_sources,
    starter_config,
)
from decoy_engine.profiling._starter_inference import infer_starter_strategy
from decoy_engine.profiling.starter import KeyRules
from tests.unit.profiling.starter.test_keys import (
    CUSTOMER_IDS,
    NOT_HASHABLE,
    ORDER_IDS,
    SENTENCE,
    S,
    _classifier,
    _compile,
    _entry,
    _fwf,
    _patch,
    _scan,
    _sug,
)

# --- E1b: a likely-unique key is flagged, never rewritten ------------------------------------------

BAD_LABELS = ("coarsens", "collapses")
ORD_UNIQUE = ORDER_IDS[:30]
# Matches no detector, so a key of these is `redact`.
PLAIN_UNIQUE = [f"k{i}-zz" for i in range(30)]
CODES = [f"C{n:02d}0" for n in range(1, 31)]
OFFER = (
    "Likely key: the column name is a key name and the values look unique in the scanned rows. "
    "The suggestion below can make keys collide."
)
GENERIC_NAMES = ["pk", "rowid", "id", "key", "uuid", "guid"]


def _bad(strategy: str) -> bool:
    return distribution_behavior_for(strategy) in BAD_LABELS


def _one(tmp_path: Path, column: str, values: list[Any] = CUSTOMER_IDS) -> ScanSet:
    return _scan(tmp_path, "t", tables={"t": {column: values}})


def _main(monkeypatch: pytest.MonkeyPatch, scan: ScanSet) -> list[dict[str, Any]]:
    """The tables of a scan with the unique-key flag switched off: what main writes."""
    with monkeypatch.context() as m:
        m.setattr(KeyRules, "unique_call", lambda *a, **k: None)
        return starter_config(scan).config["tables"]  # type: ignore[no-any-return]


def _assert_offer(
    result: StarterConfig, parent: tuple[str, str], child: tuple[str, str], groups: int = 0
) -> None:
    p, c = _entry(result, *parent), _entry(result, *child)
    assert p["strategy"] == c["strategy"] in ("truncate", "redact")
    assert p.get("provider_config") == c.get("provider_config")
    assert "namespace" not in p and "namespace" not in c
    assert _sug(result, *parent).inferred_key is None and _sug(result, *child).inferred_key is None
    assert result.notes[parent].startswith(OFFER)
    assert not result.notes[child].startswith("Likely key")
    assert len(result.shared_keys) == groups


def test_a_redacted_unique_key_keeps_redact_and_gets_the_offer(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "orders"))
    assert _entry(result, "orders", "order_id") == {"name": "order_id", "strategy": "redact"}
    sug = _sug(result, "orders", "order_id")
    assert (sug.decided_by, sug.inferred_key) == ("fallback", None)
    assert result.notes[("orders", "order_id")].startswith(OFFER)
    assert result.shared_keys == ()


def test_a_redacted_unique_key_is_not_rewritten_in_a_two_table_scan(tmp_path: Path) -> None:
    pool = {"a": {"order_id": ORD_UNIQUE}, "b": {"note": [f"n {i}" for i in range(30)]}}
    result = starter_config(_scan(tmp_path, "a", "b", tables=pool))
    assert _entry(result, "a", "order_id")["strategy"] != "hash"
    assert result.notes[("a", "order_id")].startswith(OFFER)


@pytest.mark.parametrize("name", GENERIC_NAMES)
@pytest.mark.parametrize(
    ("values", "strategy"), [(PLAIN_UNIQUE, "redact"), (CUSTOMER_IDS, "truncate")]
)
def test_a_bare_generic_name_keeps_its_strategy_and_gets_the_offer(
    tmp_path: Path, name: str, values: list[Any], strategy: str
) -> None:
    result = starter_config(_one(tmp_path, name, values))
    assert _entry(result, "t", name)["strategy"] == strategy
    assert "namespace" not in _entry(result, "t", name)
    assert _sug(result, "t", name).inferred_key is None
    assert result.notes[("t", name)].startswith(OFFER)


def test_codex_r1_two_csv_tables_keep_truncate_and_offer(tmp_path: Path) -> None:
    # `diagnosis.id` is unique, but `claims.diagnosis_id` refers to it. Hashing one side alone
    # takes the join from 60 matches to none, so both keep the strategy main gave them.
    pool = {"diagnosis": {"id": CODES}, "claims": {"diagnosis_id": CODES * 2}}
    result = starter_config(_scan(tmp_path, "diagnosis", "claims", tables=pool))
    _assert_offer(result, ("diagnosis", "id"), ("claims", "diagnosis_id"))
    assert _entry(result, "diagnosis", "id")["strategy"] == "truncate"


def _fwf_claims(tmp_path: Path) -> dict[str, Any]:
    layout = {
        "columns": [
            {"name": "diagnosis_id", "start": 0, "width": 4, "type": "str", "align": "right"}
        ]
    }
    path = tmp_path / "claims.fwf"
    write_fixed_width(pd.DataFrame({"diagnosis_id": CODES * 2}), layout, path)
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}


def _csv_diagnosis(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "diagnosis.csv"
    pd.DataFrame({"id": CODES}).to_csv(path, index=False)
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def test_codex_r2_a_fixed_width_child_keeps_truncate_and_the_offer(tmp_path: Path) -> None:
    sources = {"diagnosis": _csv_diagnosis(tmp_path), "claims": _fwf_claims(tmp_path)}
    result = starter_config(scan_sources(sources))
    _assert_offer(result, ("diagnosis", "id"), ("claims", "diagnosis_id"))


def test_codex_r2_a_one_file_self_join_keeps_truncate_and_the_offer(tmp_path: Path) -> None:
    pool = {"t": {"id": CODES, "parent_id": CODES[:10] * 3}}
    result = starter_config(_scan(tmp_path, "t", tables=pool))
    _assert_offer(result, ("t", "id"), ("t", "parent_id"))


def test_codex_r3_a_composite_join_through_redacted_revisions_keeps_redact(
    tmp_path: Path,
) -> None:
    # current_revisions(document_id, id) joins events(document_id, revision_id). Both revision
    # columns are redacted on main, and hashing only `id` would split a composite join that works.
    docs = [f"d{i}-zz" for i in range(30)]
    pool = {
        "current_revisions": {"document_id": docs, "id": PLAIN_UNIQUE},
        "events": {"document_id": docs * 2, "revision_id": PLAIN_UNIQUE[:10] * 6},
    }
    result = starter_config(_scan(tmp_path, "current_revisions", "events", tables=pool))
    # `document_id` is a shared key (E1), so it is hashed in one namespace on both sides.
    _assert_offer(result, ("current_revisions", "id"), ("events", "revision_id"), groups=1)
    assert _entry(result, "current_revisions", "id") == {"name": "id", "strategy": "redact"}


def _parquet(tmp_path: Path, name: str, column: str, values: list[Any]) -> dict[str, Any]:
    path = tmp_path / f"{name}.parquet"
    pd.DataFrame({column: values}).to_parquet(path, index=False)
    return {"type": "file", "format": "parquet", "path": str(path)}


def test_the_flag_never_changes_a_strategy_in_any_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mixed = scan_sources(
        {
            "diagnosis": _parquet(tmp_path, "diagnosis", "id", CODES),
            "claims": _fwf_claims(tmp_path),
            "pq": _parquet(tmp_path, "pq", "order_id", PLAIN_UNIQUE),
        }
    )
    selfjoin = _scan(tmp_path, "t", tables={"t": {"id": CODES, "parent_id": CODES[:10] * 3}})
    csvs = _scan(
        tmp_path,
        "diagnosis",
        "claims",
        tables={"diagnosis": {"id": CODES}, "claims": {"diagnosis_id": CODES * 2}},
    )
    for scan in (mixed, selfjoin, csvs):
        assert starter_config(scan).config["tables"] == _main(monkeypatch, scan)
    flagged = starter_config(mixed)
    assert flagged.notes[("diagnosis", "id")].startswith(OFFER)
    assert flagged.notes[("pq", "order_id")].startswith(OFFER)


def test_non_unique_key_in_one_table_is_unchanged(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "orders"))
    stats = next(
        f
        for t in _scan(tmp_path, "orders").tables
        for f in t.profile.fields
        if f.name == "customer_id"
    )
    today = infer_starter_strategy(stats)
    assert _entry(result, "orders", "customer_id")["strategy"] == today.strategy
    assert result.notes[("orders", "customer_id")] == today.review
    assert _sug(result, "orders", "customer_id").inferred_key is None


def test_a_unique_column_that_is_not_key_named_is_unchanged(tmp_path: Path) -> None:
    result = starter_config(_one(tmp_path, "notes"))
    assert _sug(result, "t", "notes").inferred_key is None
    assert not result.notes[("t", "notes")].startswith("Likely key:")


def test_a_unique_integer_key_keeps_its_integer_key_hash_and_note(tmp_path: Path) -> None:
    scan = _scan(tmp_path, "t", tables={"t": {"order_id": list(range(1, 21))}})
    result = starter_config(scan)
    today = infer_starter_strategy(scan.tables[0].profile.fields[0])
    assert _sug(result, "t", "order_id").decided_by == "integer_key"
    assert result.notes[("t", "order_id")] == today.review


@pytest.mark.parametrize("detector_id", sorted(DETECTOR_DESCRIPTORS))
def test_a_classifier_choice_on_a_unique_key_is_kept_and_flagged(
    tmp_path: Path, detector_id: str
) -> None:
    hit = (_classifier(detector_id),)
    plain = _patch(_one(tmp_path, "notes"), "t", "notes", matches=[], hits=hit)
    keyed = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", matches=[], hits=hit)
    today = _entry(starter_config(plain), "t", "notes")["strategy"]
    result = starter_config(keyed)
    assert _sug(result, "t", "customer_id").inferred_key is None
    assert _entry(result, "t", "customer_id")["strategy"] == today
    assert result.notes[("t", "customer_id")].startswith(OFFER) == _bad(today)
    assert (
        f"classifier lgbm-v1 0.1.0: {detector_id} (band high)" in result.notes[("t", "customer_id")]
    )


@pytest.mark.parametrize("shape", NOT_HASHABLE)
def test_a_not_hashable_unique_key_never_gets_hash(tmp_path: Path, shape: ColumnShape) -> None:
    mrn = _classifier("mrn")
    for hits in ((), (mrn,)):
        scan = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", shape=shape, hits=hits)
        result = starter_config(scan)
        assert _entry(result, "t", "customer_id")["strategy"] != "hash"
        assert SENTENCE in result.notes[("t", "customer_id")]
        assert result.shared_keys == ()
        _compile(result.config)
    ints = _patch(_one(tmp_path, "order_id", list(range(1, 21))), "t", "order_id", shape=shape)
    again = starter_config(ints)
    assert _entry(again, "t", "order_id") == {"name": "order_id", "strategy": "redact"}
    assert _sug(again, "t", "order_id").decided_by == "fallback"
    assert SENTENCE in again.notes[("t", "order_id")]


def test_a_classifier_hash_on_a_not_hashable_unique_key_becomes_redact(tmp_path: Path) -> None:
    scan = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", shape=S.FLOAT, matches=[])
    scan = _patch(scan, "t", "customer_id", hits=(_classifier("mrn"),))
    result = starter_config(scan)
    assert _entry(result, "t", "customer_id") == {"name": "customer_id", "strategy": "redact"}
    assert _sug(result, "t", "customer_id").decided_by == "fallback"
    assert SENTENCE in result.notes[("t", "customer_id")]


def test_a_flagged_key_still_says_regex_kept(tmp_path: Path) -> None:
    # The key rule rewrites nothing, so the regex choice really was kept.
    scan = _patch(
        _scan(tmp_path, "customers"), "customers", "customer_id", hits=(_classifier("email"),)
    )
    result = starter_config(scan)
    note = result.notes[("customers", "customer_id")]
    assert _entry(result, "customers", "customer_id")["strategy"] == "truncate"
    assert "regex says icd10" in note and "regex kept" in note


def test_a_unique_key_with_the_reserved_name_is_flagged_and_valid(tmp_path: Path) -> None:
    reserved = "decoy-set-namespace-customer_id"
    scan = _patch(_one(tmp_path, reserved, PLAIN_UNIQUE), "t", reserved, matches=[])
    result = starter_config(scan)
    assert _entry(result, "t", reserved) == {"name": reserved, "strategy": "redact"}
    assert result.notes[("t", reserved)].startswith(OFFER)
    parse_pipeline_config(result.config)


@pytest.mark.parametrize("detector_id", [*DETECTOR_DESCRIPTORS, ""])
def test_a_key_destroying_unique_key_strategy_is_kept_and_flagged(
    tmp_path: Path, detector_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _one(tmp_path, "customer_id")
    match = [DetectorMatch(detector_id=detector_id, match_rate=0.95)] if detector_id else []
    hit = (_classifier(detector_id),) if detector_id else ()
    for scan in (
        _patch(base, "t", "customer_id", matches=match),
        _patch(base, "t", "customer_id", matches=match, hits=hit),
        _patch(base, "t", "customer_id", matches=[], hits=hit),
    ):
        result = starter_config(scan)
        assert result.config["tables"] == _main(monkeypatch, scan)
        strategy = _entry(result, "t", "customer_id")["strategy"]
        assert not _bad(strategy) or result.notes[("t", "customer_id")].startswith(OFFER)


def test_a_unique_key_in_a_fixed_width_table_keeps_its_suggestion(tmp_path: Path) -> None:
    source = _fwf(tmp_path, "c", [f"C{i:03d}" for i in range(1, 31)], "str", 4)
    result = starter_config(scan_sources({"c": source}))
    assert _sug(result, "c", "customer_id").inferred_key is None
    assert _entry(result, "c", "customer_id")["strategy"] != "hash"
