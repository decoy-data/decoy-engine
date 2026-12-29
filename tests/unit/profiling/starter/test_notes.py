"""INIT-REVIEW-QUIET E1: a starter column carries a short value-free note and one legend.

`starter_config` returns `reasons`, one `ColumnNote` per note slot. The main kind of a note comes
only from `ColumnSuggestion.decided_by` through `_notes.main_part`, so the notes and
`suggestion_counts` cannot disagree. The long notes in `StarterConfig.notes` are unchanged.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import decoy_engine
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.detection.types import DetectorMatch, ModelRef
from decoy_engine.profiling import (
    DECIDED_BY,
    ColumnSuggestion,
    ModelHit,
    ScanSet,
    StarterConfig,
    scan_sources,
    starter_config,
)
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteFacts, NoteKind, note_legend
from decoy_engine.profiling.starter._notes import main_part
from decoy_engine.validation.starter_review import ReviewDecision, ReviewVerdict, apply_review

CANARY = "CANARY-notes-4b1e"
LGBM = ModelRef("lgbm-v1", "0.1.0")
SPACY = ModelRef("en_core_web_sm", "3.8.0")
IDS = [f"C{i:03d}" for i in range(1, 31)]
K = NoteKind
EXTRAS = {
    K.MODEL_SAYS,
    K.LEADING_ZEROS,
    K.READ_AS_TEXT,
    K.STAYS_NUMBER,
    K.PLACEHOLDER,
    K.REJECTED,
    K.CLOUD,
    K.CAN_BE_EMPTY,
    K.SCHEMA_FIT,
}
REFINEMENTS = {"ambiguous", "values_only", "stored_decimal", "date_no_format", "not_hashable"}
EMAIL = DetectorMatch(detector_id="email", match_rate=0.95)
PHONE = DetectorMatch(detector_id="us_phone", match_rate=0.9)
ISO = DetectorMatch(detector_id="iso_date", match_rate=0.9)  # confident, no complete format
Tables = dict[str, dict[str, list[Any]]]


def _scan(tmp_path: Path, tables: Tables) -> ScanSet:
    tmp_path.mkdir(parents=True, exist_ok=True)
    sources = {}
    for name, columns in tables.items():
        path = tmp_path / f"{name}.csv"
        pd.DataFrame(columns).to_csv(path, index=False)
        sources[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    return scan_sources(sources)


def _patch(
    scan: ScanSet,
    table: str,
    column: str,
    *,
    shape: ColumnShape | None = None,
    matches: list[DetectorMatch] | None = None,
    hits: tuple[ModelHit, ...] = (),
    zeros: int = 0,
    descriptor: dict[str, Any] | None = None,
) -> ScanSet:
    out = []
    for t in scan.tables:
        if t.name == table:
            fields = []
            for f in t.profile.fields:
                if f.name == column and shape is not None:
                    f = dataclasses.replace(f, shape=shape)
                if f.name == column and matches is not None:
                    f = dataclasses.replace(f, detector_matches=matches)
                fields.append(f)
            t = dataclasses.replace(
                t,
                profile=dataclasses.replace(t.profile, fields=fields),
                model_hits={**t.model_hits, **({column: hits} if hits else {})},
                leading_zero_counts={**t.leading_zero_counts, **({column: zeros} if zeros else {})},
                descriptor=descriptor if descriptor is not None else t.descriptor,
            )
        out.append(t)
    return dataclasses.replace(scan, tables=tuple(out))


def _classifier(detector_id: str, band: str = "high") -> ModelHit:
    return ModelHit("classifier", detector_id, LGBM, band, None)


def _ner(detector_id: str) -> ModelHit:
    return ModelHit("ner", detector_id, SPACY, None, ">=50%")


def _one(tmp_path: Path, column: str = "c", **patch: Any) -> StarterConfig:
    scan = _scan(tmp_path, {"t": {column: [f"word{i}" for i in range(20)]}})
    return starter_config(_patch(scan, "t", column, **patch))


def _keyed(*names: str) -> Tables:
    return {
        n: {"customer_id": IDS * (i + 1), "note": ["x"] * 30 * (i + 1)} for i, n in enumerate(names)
    }


def _suggestion(result: StarterConfig, table: str, column: str) -> ColumnSuggestion:
    return next(s for s in result.suggestions if (s.table, s.column) == (table, column))


def _rows(tmp_path: Path) -> list[tuple[str, StarterConfig, tuple[str, str], tuple[str, ...], str]]:
    """(label, result, slot, kinds, short) for each kind of note a scan writes."""
    rel = {
        "parent": {"table": "p", "columns": ["id"]},
        "children": [{"table": "k", "columns": ["pid"]}],
        "orphan_policy": "warn",
    }
    ids = [str(i) for i in range(1, 21)]
    pair = _scan(tmp_path / "pair", {"p": {"id": ids}, "k": {"pid": ids}})
    keyed = _keyed("a", "b")
    float_text = _patch(
        _scan(tmp_path / "ft", keyed), "a", "customer_id", shape=ColumnShape.FLOAT, matches=[EMAIL]
    )
    ints: Tables = {"a": {"item_id": list(range(1, 31))}, "b": {"item_id": IDS * 2}}
    float_int = _patch(_scan(tmp_path / "fi", ints), "a", "item_id", shape=ColumnShape.FLOAT)
    cloud = {"type": "s3", "format": "csv", "bucket": "b", "key": "in/t.csv"}
    cloud_scan = _patch(
        _scan(tmp_path / "cl", {"t": {"c": ["x"] * 20}}), "t", "c", descriptor=cloud
    )
    t, c = ("t", "c")
    fallback = "no PII found, safe default"
    review = "redact for review; model says email"
    cut = "every value is REDACTED"
    wide = "64 characters"
    made_up = "length can change, values can repeat"
    number = f"number becomes text, {wide}"
    return [
        (
            "fallback",
            _one(tmp_path / "r1"),
            (t, c),
            ("fallback", "schema_fit"),
            f"{fallback}; {cut}",
        ),
        (
            "regex",
            _one(tmp_path / "r2", matches=[EMAIL]),
            (t, c),
            ("regex", "schema_fit"),
            f"found email; {made_up}",
        ),
        (
            "ambiguous",
            _one(tmp_path / "r3", matches=[EMAIL, PHONE]),
            (t, c),
            ("ambiguous", "schema_fit"),
            f"found email or us_phone; {made_up}",
        ),
        (
            "integer key",
            starter_config(_scan(tmp_path / "in", {"t": {"c": ids}})),
            (t, c),
            ("integer_key", "schema_fit"),
            f"unique whole numbers, likely a key; {number}",
        ),
        (
            "declared key, placeholder",
            starter_config(pair, relationships=[rel]),
            ("p", "id"),
            ("declared_key", "placeholder", "schema_fit"),
            f"key of a declared relationship; set the namespace; {number}",
        ),
        (
            "declared key, namespace",
            starter_config(pair, relationships=[{**rel, "namespace": "ns"}]),
            ("p", "id"),
            ("declared_key", "schema_fit"),
            f"key of a declared relationship; {number}",
        ),
        (
            "shared key",
            starter_config(_scan(tmp_path / "sh", _keyed("customers", "orders", "invoices"))),
            ("customers", "customer_id"),
            ("shared_key", "schema_fit"),
            f"shared key with orders.customer_id, invoices.customer_id; {wide}",
        ),
        (
            "not hashable, strategy kept",
            starter_config(float_text),
            ("a", "customer_id"),
            ("not_hashable", "stored_decimal", "schema_fit"),
            "key stored as float, hash cannot read it; found email, stored as decimal numbers; "
            f"number becomes text, {cut}",
        ),
        (
            "not hashable, hash replaced",
            starter_config(float_int),
            ("a", "item_id"),
            ("not_hashable", "schema_fit"),
            f"key stored as float, hash cannot read it; number becomes text, {cut}",
        ),
        (
            "classifier",
            _one(tmp_path / "r4", hits=(_classifier("email"),)),
            (t, c),
            ("classifier", "schema_fit"),
            f"model found email; {made_up}",
        ),
        (
            "date without format",
            _one(tmp_path / "r5", "dob", hits=(_classifier("iso_date"),)),
            (t, "dob"),
            ("date_no_format", "schema_fit"),
            f"model says date, no single format found; {cut}",
        ),
        (
            "values only",
            _one(tmp_path / "r11", hits=(_classifier("iso_date"),)),
            (t, c),
            ("values_only", "schema_fit"),
            f"values look like iso_date, name gives no hint; {wide}",
        ),
        (
            "leading zeros",
            _one(tmp_path / "r6", zeros=3),
            (t, c),
            ("fallback", "leading_zeros", "schema_fit"),
            f"{fallback}; leading zeros in sample; {cut}",
        ),
        (
            "model agrees",
            _one(tmp_path / "r7", matches=[EMAIL], hits=(_classifier("email"),)),
            (t, c),
            ("regex", "schema_fit"),
            f"found email; {made_up}",
        ),
        (
            "model disagrees",
            _one(tmp_path / "r8", matches=[EMAIL], hits=(_classifier("person_name"), _ner("ssn"))),
            (t, c),
            ("regex", "model_says", "schema_fit"),
            f"found email; model says person_name, ssn; {made_up}",
        ),
        (
            "unusable detector keeps evidence wording",
            _one(tmp_path / "r9", "dob", matches=[ISO], hits=(_classifier("email"),)),
            (t, "dob"),
            ("fallback", "model_says", "schema_fit"),
            f"{review}; {cut}",
        ),
        (
            "review-band hit on a fallback",
            _one(tmp_path / "r10", hits=(_classifier("email", "review"),)),
            (t, c),
            ("fallback", "model_says", "schema_fit"),
            f"{review}; {cut}",
        ),
        (
            "cloud table",
            starter_config(cloud_scan),
            (t, ""),
            ("cloud",),
            "S3 and GCS are not read or written yet",
        ),
    ]


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> list[Any]:
    return _rows(tmp_path_factory.mktemp("notes"))


def test_each_kind_of_scan_writes_its_note(rows: list[Any]) -> None:
    for label, result, slot, kinds, short in rows:
        reason = result.reasons[slot]
        assert tuple(k.value for k in reason.kinds) == kinds, label
        assert reason.short == short, label


def test_reasons_and_notes_share_their_slots(rows: list[Any]) -> None:
    for label, result, *_ in rows:
        assert result.reasons.keys() == result.notes.keys(), label


def test_the_cloud_table_note_is_only_a_cloud_part(rows: list[Any]) -> None:
    result = next(r for label, r, *_ in rows if label == "cloud table")
    assert result.reasons[("t", "")].kinds == (K.CLOUD,)
    assert all(s.column != "" for s in result.suggestions)


def test_names_are_empty_unless_the_long_note_embeds_names(rows: list[Any]) -> None:
    named = {"shared key", "not hashable, strategy kept", "not hashable, hash replaced"}
    for label, result, slot, *_ in rows:
        assert bool(result.reasons[slot].names) == (label in named), label


def test_a_shared_key_names_the_whole_group_even_when_the_long_note_abbreviates(
    tmp_path: Path,
) -> None:
    tables = _keyed("t1", "t2", "t3", "t4", "t5", "t6")
    result = starter_config(_scan(tmp_path, tables))
    group = tuple((t, "customer_id") for t in tables)
    for slot in group:
        assert result.reasons[slot].names == group
    long_note = result.notes[group[0]]
    assert "and 2 more" in long_note
    assert all(f"{t}.{c}" in long_note for t, c in group[:4])
    short = result.reasons[group[0]].short
    assert short == "shared key with t2.customer_id, t3.customer_id and 3 more; 64 characters"


def test_not_hashable_names_the_other_copies(tmp_path: Path) -> None:
    scan = _patch(_scan(tmp_path, _keyed("a", "b")), "a", "customer_id", shape=ColumnShape.FLOAT)
    result = starter_config(scan)
    assert result.reasons[("a", "customer_id")].names == (("b", "customer_id"),)
    assert "b.customer_id" in result.notes[("a", "customer_id")]


# --- vocabulary: one list of main kinds, taken from decided_by ----------------------------------


def test_the_main_kinds_are_decided_by_words_plus_five_refinements() -> None:
    main = {k.value for k in NoteKind if k not in EXTRAS}
    assert main <= set(DECIDED_BY) | REFINEMENTS
    assert set(DECIDED_BY) - {"unique_key"} <= {k.value for k in NoteKind}
    assert "unique_key" not in main


def test_every_column_row_has_one_main_kind_taken_from_decided_by(rows: list[Any]) -> None:
    refined = {
        "regex": {"ambiguous", "values_only", "stored_decimal"},
        "classifier": {"date_no_format", "values_only"},
    }
    for label, result, slot, *_ in rows:
        if slot[1] == "":
            continue
        by = _suggestion(result, *slot).decided_by
        mains = [k for k in result.reasons[slot].kinds if k not in EXTRAS]
        if label.startswith("not hashable"):
            assert mains[0] is K.NOT_HASHABLE, label
            mains = mains[1:] or [K(by)]
        assert len(mains) == 1, label
        assert mains[0].value == by or mains[0].value in refined.get(by, set()), label


def test_main_part_takes_every_decided_by_word_without_raising() -> None:
    classifier = ColumnSuggestion(
        "t", "c", "redact", source="classifier", detector_id="email", live=False
    )
    made = {
        "regex": ColumnSuggestion("t", "c", "redact", detector_id="email"),
        "classifier": classifier,
        "declared_key": ColumnSuggestion("t", "c", "hash", is_key=True),
        "shared_key": ColumnSuggestion("t", "c", "hash", inferred_key="shared"),
        "unique_key": ColumnSuggestion("t", "c", "hash", inferred_key="unique"),
        "integer_key": ColumnSuggestion("t", "c", "hash"),
        "name_key": ColumnSuggestion("t", "c", "hash", inferred_key="name"),
        "fallback": ColumnSuggestion("t", "c", "redact"),
    }
    assert set(made) == set(DECIDED_BY)
    for word, suggestion in made.items():
        assert suggestion.decided_by == word
        assert main_part(suggestion).text


def test_a_legacy_unique_key_decision_gets_the_neutral_fallback_part() -> None:
    part = main_part(ColumnSuggestion("t", "c", "hash", inferred_key="unique"))
    assert (part.kind, part.text) == (K.FALLBACK, "check suggested rule")


def test_shared_key_lists_two_other_members_then_the_count() -> None:
    shared = ColumnSuggestion("t", "c", "hash", inferred_key="shared")
    others = (("a", "x"), ("b", "x"), ("c", "x"), ("d", "x"))
    assert main_part(shared, others=others[:1]).text == "shared key with a.x"
    assert main_part(shared, others=others).text == "shared key with a.x, b.x and 2 more"


# --- no model facts, no values ------------------------------------------------------------------


def test_no_short_text_names_a_model_id_version_band_or_rate(rows: list[Any]) -> None:
    banned = ("lgbm", "en_core_web_sm", "0.1.0", "3.8.0", "band", "rate", ">=50%")
    in_long = 0
    for _, result, slot, *_ in rows:
        for reason in result.reasons.values():
            assert not any(word in reason.short for word in banned)
        in_long += any(word in result.notes[slot] for word in ("lgbm-v1", "en_core_web_sm"))
    assert in_long >= 4, "the long note of the same slot keeps the model facts"


def test_a_cell_value_is_in_no_short_text_and_no_legend_line(tmp_path: Path) -> None:
    scan = _scan(tmp_path, {"t": {"memo": [f"{CANARY}-{i}" for i in range(20)]}})
    result = starter_config(scan)
    text = " ".join(r.short for r in result.reasons.values()) + " ".join(NOTE_LEGEND.values())
    assert CANARY not in text


# --- legend -------------------------------------------------------------------------------------


def test_every_kind_has_one_legend_line_in_enum_order() -> None:
    assert set(NOTE_LEGEND) == set(NoteKind)
    lines = note_legend(reversed(list(NoteKind)))
    assert lines == tuple(NOTE_LEGEND[k] for k in NoteKind)


def test_the_legend_lists_only_the_requested_kinds() -> None:
    assert note_legend([K.CLOUD, K.REGEX, K.CLOUD]) == (NOTE_LEGEND[K.REGEX], NOTE_LEGEND[K.CLOUD])
    assert note_legend([]) == ()


def test_legend_lines_are_short_plain_one_line_text() -> None:
    for kind, line in NOTE_LEGEND.items():
        assert len(line) <= 98, kind
        assert not line.startswith("#"), kind
        assert not re.search(r"[\x00-\x1f\x7f-\x9f]", line), kind


# --- one owner and layering, by construction ----------------------------------------------------

SRC = Path(decoy_engine.__file__).parent


def test_note_parts_are_built_only_in_the_notes_module() -> None:
    for path in SRC.rglob("*.py"):
        if path == SRC / "profiling" / "starter" / "_notes.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "NotePart":
                pytest.fail(f"{path.relative_to(SRC)}:{node.lineno} builds a NotePart")


def test_main_part_is_the_only_reader_of_decided_by_in_the_notes_module() -> None:
    tree = ast.parse((SRC / "profiling" / "starter" / "_notes.py").read_text(encoding="utf-8"))
    readers = {
        fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef)
        for n in ast.walk(fn)
        if isinstance(n, ast.Attribute) and n.attr == "decided_by"
    }
    assert readers == {"main_part"}


def test_the_review_fold_imports_nothing_from_the_note_or_key_modules() -> None:
    tree = ast.parse((SRC / "validation" / "starter_review.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        for name in names:
            parts = name.split(".")
            assert parts[:3] != ["decoy_engine", "profiling", "starter"] or not (
                len(parts) > 3 and parts[3].startswith("_")
            ), name


def test_a_shared_member_whose_only_evidence_agrees_keeps_one_note_through_a_review(
    tmp_path: Path,
) -> None:
    scan = _patch(
        _scan(tmp_path, _keyed("a", "b")),
        "a",
        "customer_id",
        matches=[EMAIL],
        hits=(_ner("email"),),
    )
    built = starter_config(scan)
    slot = ("a", "customer_id")
    assert "Model evidence" in built.shared_facts[slot][0]
    assert built.reasons[slot].short == "shared key with b.customer_id; 64 characters"
    decisions = [ReviewDecision(*slot, ReviewVerdict.SKIP)]
    assert apply_review(built, []).reasons == built.reasons
    assert apply_review(built, decisions).reasons == built.reasons
    dropped = [ReviewDecision("b", "customer_id", ReviewVerdict.DROP)]
    result = apply_review(built, dropped)
    assert "Model evidence" in result.notes[slot]
    assert result.reasons[slot].names == ()
    assert result.reasons.keys() == result.notes.keys()
    # The survivor still runs hash, so its legend line must not name another strategy.
    table = next(t for t in result.config["tables"] if t["name"] == "a")
    assert next(c for c in table["columns"] if c["name"] == "customer_id")["strategy"] == "hash"
    legend = note_legend(result.reasons[slot].kinds)
    assert legend and not any("rule is redact" in line for line in legend)


def test_the_fields_of_note_facts_keep_their_positions() -> None:
    """A caller may pass the facts by position, so a new field goes last."""
    names = [f.name for f in dataclasses.fields(NoteFacts)]
    assert names[:6] == ["signals", "date_no_format", "group", "copies", "shape", "replaced"]
