"""Starter notes: the one module that words a starter column's note.

A column has two notes. The long note is the full advice sentence a config has always carried
(`long_note`). The short note (`ColumnNote`) is a few words a front end prints beside the column;
`note_legend` explains each kind once. The main kind of a short note comes from
`ColumnSuggestion.decided_by` in `main_part` and nowhere else, so the notes and a count of
suggestions by rule cannot disagree. Five refinements say what `decided_by` cannot: `ambiguous`,
`values_only`, `stored_decimal`, `date_no_format` and `not_hashable`. The `schema_fit` part, last
on a line, says what the rule changes about the column's type, length and uniqueness (`_fit`); the
long note ends with the same facts as sentences.

Every text here holds names, detector ids, strategy names and stored shapes, never a cell value,
a model id, a version or a rate. Those stay in the long note.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.declared_casting import MAX_PRECISION
from decoy_engine.profiling._starter_inference import confident_matches
from decoy_engine.profiling.starter._fit import DATE, NUMBER, TRUE_FALSE, Fit
from decoy_engine.profiling.starter._text_reads import TextRead, TextReads

if TYPE_CHECKING:
    from decoy_engine.profiling._model_pass import ModelHit
    from decoy_engine.profiling._starter_config import ColumnSuggestion
    from decoy_engine.profiling.scan_set import TableScan

__all__ = [
    "CLOUD_LEAD",
    "DATE_NO_FORMAT_LEAD",
    "KEY_LEAD",
    "NOTE_LEGEND",
    "ColumnNote",
    "NoteFacts",
    "NoteKind",
    "NotePart",
    "cloud_note",
    "column_note",
    "long_note",
    "main_part",
    "note_legend",
    "note_text_reads",
    "one_line",
    "rejected",
    "with_join_claim",
]

Slot = tuple[str, str]

# A note is one line: model and detector ids come from a pack file, so any control character in
# one is folded to a space before it can reach a YAML comment or a `.decoy` note.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SHOWN_OTHERS = 2
_SHOWN_MODEL_IDS = 2

KEY_LEAD = (
    "Key column of a declared relationship. hash with one namespace keeps the join after "
    "masking; the scan suggested {suggested}."
)
DATE_NO_FORMAT_LEAD = (
    "A model read this column as a date, but the scan found no single complete date format, so "
    "it stays redact until you choose one."
)
CLOUD_LEAD = (
    "`decoy run` does not read or write S3 or GCS until the CLI-CLOUD row lands. The target "
    "is a local masked/ directory next to this file."
)
_PLACEHOLDER_NOTE = (
    "Set the same namespace on the relationship and on every key column of it before "
    "running; `decoy validate` refuses the placeholder."
)
_LEADING_ZERO_NOTE = (
    "{count} sampled values in this column are a 0 then another digit, after an optional sign. "
    "The scan read it as a number, but `decoy run` reads CSV as text, so check that the "
    "strategy keeps leading zeros."
)
_TEXT_READ_NOTES = {
    TextRead.WRITTEN: (
        "The file stores this column as whole numbers. read_as_text in its source lets Decoy read "
        "the digits as text. Its tokens then equal those of the same ID that another file stores "
        "as text, if both columns have the same namespace and hash settings, the runs have the "
        "same secret, and the ID is spelled the same: 00123 and 123 stay two IDs. A condition on "
        "this column needs quotes."
    ),
    TextRead.DECIMAL: (
        "The file stores this column as decimal numbers, and hash reads them as written. Another "
        "column joins this one only with the same namespace, the same hash settings, the same "
        "secret and the same spelling of each ID: 123.00 and 123 are two IDs."
    ),
    TextRead.IN_A_CONDITION: (
        "This column stays a number, because a condition, a transform or a subset in the config "
        "names it. With read_as_text a comparison there needs quotes, so decoy init did not add "
        "the line. To join this ID with the same ID stored as text, put the quotes in and add "
        "this line to the source, with the name of the column: read_as_text: [column]."
    ),
    TextRead.LIKE_ITS_PEERS: (
        "This key stays a number, because a related key does: a decimal, a number in a "
        "fixed-width file, or a key that a condition names. With read_as_text on some of the "
        "related keys only, the relationship would not join."
    ),
}

# The plural of what a column held before it became text.
_HELD = {NUMBER: "numbers", DATE: "dates", TRUE_FALSE: "true/false values"}


def one_line(text: str) -> str:
    return _CONTROL.sub(" ", text)


class NoteKind(str, Enum):
    """The kinds of short note, in legend order. The main kinds are `decided_by` words and the
    five refinements; the rest add to a main kind or stand alone (`cloud`)."""

    REGEX = "regex"
    CLASSIFIER = "classifier"
    AMBIGUOUS = "ambiguous"
    VALUES_ONLY = "values_only"
    STORED_DECIMAL = "stored_decimal"
    DECLARED_KEY = "declared_key"
    SHARED_KEY = "shared_key"
    INTEGER_KEY = "integer_key"
    NAME_KEY = "name_key"
    FALLBACK = "fallback"
    DATE_NO_FORMAT = "date_no_format"
    NOT_HASHABLE = "not_hashable"
    MODEL_SAYS = "model_says"
    LEADING_ZEROS = "leading_zeros"
    READ_AS_TEXT = "read_as_text"
    STAYS_NUMBER = "stays_number"
    PLACEHOLDER = "placeholder"
    REJECTED = "rejected"
    CAN_BE_EMPTY = "can_be_empty"
    SCHEMA_FIT = "schema_fit"
    CLOUD = "cloud"


@dataclass(frozen=True)
class NotePart:
    kind: NoteKind
    text: str


@dataclass(frozen=True)
class ColumnNote:
    """The short note of one slot. `names` holds every `(table, column)` its long note embeds, so a
    front end can withhold the long text when any of them is unsafe to print."""

    parts: tuple[NotePart, ...]
    names: tuple[Slot, ...] = ()

    @property
    def short(self) -> str:
        return "; ".join(p.text for p in self.parts)

    @property
    def kinds(self) -> tuple[NoteKind, ...]:
        return tuple(p.kind for p in self.parts)


@dataclass(frozen=True)
class NoteFacts:
    """What `main_part` needs beyond the suggestion, as the scan decided it. `group` is the shared
    key group (every member); `copies` the other columns of a key `hash` cannot read, with the
    stored `shape`; `replaced` says that warning stands alone because it replaced `hash`."""

    signals: tuple[str, ...] = ()
    date_no_format: bool = False
    group: tuple[Slot, ...] = ()
    copies: tuple[Slot, ...] = ()
    shape: str = ""
    replaced: bool = False
    values_only: bool = False
    for_review: bool = False
    stored_decimal: bool = False


def _part(kind: NoteKind, text: str) -> NotePart:
    return NotePart(kind, one_line(text))


def _listed(slots: Sequence[Slot]) -> str:
    shown = ", ".join(f"{t}.{c}" for t, c in slots[:_SHOWN_OTHERS])
    more = len(slots) - _SHOWN_OTHERS
    return f"{shown} and {more} more" if more > 0 else shown


def _either(ids: Sequence[str]) -> str:
    return " or ".join([", ".join(ids[:-1]), ids[-1]] if len(ids) > 2 else ids)


def _shared_key(others: Sequence[Slot]) -> NotePart:
    text = f"shared key with {_listed(others)}" if others else "shared key"
    return _part(NoteKind.SHARED_KEY, text)


def main_part(
    suggestion: ColumnSuggestion,
    *,
    signals: Sequence[str] = (),
    values_only: bool = False,
    stored_decimal: bool = False,
    date_no_format: bool = False,
    others: Sequence[Slot] = (),
    has_evidence: bool = False,
) -> NotePart:
    """The one place a main kind is chosen, from `decided_by`. A word with no main kind (the
    legacy `unique_key`) gets a neutral part and never raises."""
    by = suggestion.decided_by
    if values_only:
        found = _either(signals) if signals else suggestion.detector_id
        return _part(NoteKind.VALUES_ONLY, f"values look like {found}, name gives no hint")
    if stored_decimal:
        found = _either(signals) if signals else suggestion.detector_id
        return _part(NoteKind.STORED_DECIMAL, f"found {found}, stored as decimal numbers")
    if by == "regex":
        if signals:
            return _part(NoteKind.AMBIGUOUS, f"found {_either(signals)}")
        return _part(NoteKind.REGEX, f"found {suggestion.detector_id}")
    if by == "classifier":
        if date_no_format:
            return _part(NoteKind.DATE_NO_FORMAT, "model says date, no single format found")
        return _part(NoteKind.CLASSIFIER, f"model found {suggestion.detector_id}")
    if by == "declared_key":
        return _part(NoteKind.DECLARED_KEY, "key of a declared relationship")
    if by == "shared_key":
        return _shared_key(others)
    if by == "integer_key":
        return _part(NoteKind.INTEGER_KEY, "unique whole numbers, likely a key")
    if by == "name_key":
        return _part(NoteKind.NAME_KEY, "key by its name, hash keeps equal values equal")
    if by == "fallback":
        # A confident detector can still end here when its shape or format is unusable.
        text = "redact for review" if has_evidence else "no PII found, safe default"
        return _part(NoteKind.FALLBACK, text)
    return _part(NoteKind.FALLBACK, "check suggested rule")


def rejected(strategy: str) -> NotePart:
    return _part(NoteKind.REJECTED, f"rejected, suggested {strategy}")


def cloud_note() -> ColumnNote:
    return ColumnNote((_part(NoteKind.CLOUD, "S3 and GCS are not read or written yet"),))


def _model_says(hits: Sequence[ModelHit], exclude: Iterable[str]) -> NotePart | None:
    skip = set(exclude)
    ids = list(dict.fromkeys(h.detector_id for h in hits if h.detector_id not in skip))
    if not ids:
        return None
    return _part(NoteKind.MODEL_SAYS, f"model says {', '.join(ids[:_SHOWN_MODEL_IDS])}")


def _fit_short(fit: Fit) -> str:
    parts = (
        f"{fit.was} becomes text" if fit.was else "",
        f"{fit.width} characters" if fit.width is not None else "",
        # A rule that can empty a cell says that first; its note line has no room for the cut.
        f"at most {fit.limit} characters" if fit.limit is not None and not fit.empties else "",
        f"every value is {fit.word}" if fit.word else "",
        "length can change" if fit.length_varies else "",
        "values can repeat" if fit.repeats else "",
    )
    return ", ".join(p for p in parts if p)


def _fit_long(fit: Fit) -> str:
    # "holds text" is a claim about the type, so only a column that changes type gets it.
    text, each = "After masking, this column holds", "After masking, every value in this column"
    if fit.width is not None:
        size = f"{fit.width} characters"
        first = f"{text} text of {size}." if fit.was else f"{each} has {size}."
    elif fit.limit is not None:
        size = f"at most {fit.limit} characters"
        first = (
            f"{text} text of {size}."
            if fit.was
            else f"After masking, a value in this column has {size}."
        )
    elif fit.word:
        word = fit.word
        first = f"{text} the text {word} in every value." if fit.was else f"{each} is {word}."
    elif fit.was:
        first = f"{text} text."
    else:
        first = ""
    sentences = [first]
    if fit.was:
        sentences.append(f"It held {_HELD[fit.was]} before.")
    if fit.length_varies:
        lead = "The" if first else "After masking, the"
        sentences.append(f"{lead} length of a value can change.")
    if fit.repeats:
        sentences.append("Two different values can become the same.")
    return " ".join(s for s in sentences if s)


def _extras(
    hits: Sequence[ModelHit], exclude: Iterable[str], *, placeholder: bool, zeros: int
) -> tuple[NotePart, ...]:
    said = _model_says(hits, exclude)
    found = (
        said,
        _part(NoteKind.PLACEHOLDER, "set the namespace") if placeholder else None,
        _part(NoteKind.LEADING_ZEROS, "leading zeros in sample") if zeros else None,
    )
    return tuple(p for p in found if p is not None)


def _regex_id(stats: Any) -> str:
    confident = confident_matches(stats)
    return str(getattr(confident[0], "detector_id", "")) if confident else ""


def column_note(
    suggestion: ColumnSuggestion,
    facts: NoteFacts,
    stats: Any,
    hits: Sequence[ModelHit],
    *,
    placeholder: bool,
    zeros: int,
    fit: Fit | None = None,
) -> ColumnNote:
    """The short note of one column: the not-hashable warning, then the main part, then the
    extras, in the order of the long note, then what the rule changes (`fit`)."""
    slot = (suggestion.table, suggestion.column)
    regex_id = _regex_id(stats)
    parts: list[NotePart] = []
    if facts.shape:
        parts.append(
            _part(NoteKind.NOT_HASHABLE, f"key stored as {facts.shape}, hash cannot read it")
        )
    if not facts.replaced:
        others = [m for m in facts.group if m != slot]
        parts.append(
            main_part(
                suggestion,
                signals=facts.signals,
                values_only=facts.values_only,
                stored_decimal=facts.stored_decimal,
                date_no_format=facts.date_no_format,
                others=others,
                has_evidence=facts.for_review or bool(hits or confident_matches(stats)),
            )
        )
    if fit is not None and fit.empties:
        parts.append(_part(NoteKind.CAN_BE_EMPTY, "a cell can come out empty"))
    parts += _extras(hits, (suggestion.detector_id, regex_id), placeholder=placeholder, zeros=zeros)
    if fit is not None and (said := _fit_short(fit)):
        parts.append(_part(NoteKind.SCHEMA_FIT, said))
    return ColumnNote(tuple(parts), facts.group or facts.copies)


def with_join_claim(
    body: Sequence[NotePart], slot: Slot, members: Sequence[Slot], *, has_evidence: bool = False
) -> ColumnNote | None:
    """The note of a member of an inferred shared key group: the claim of the final `members`
    (empty when no group remains), then `body`, the parts the scan wrote after the claim. With
    no claim and nothing but the schema part, a long note that still has text gets the neutral
    part first, so a slot with a long note always says why. None when nothing is left to say."""
    others = tuple(m for m in members if m != slot)
    parts = (*((_shared_key(others),) if members else ()), *body)
    if has_evidence and all(p.kind is NoteKind.SCHEMA_FIT for p in parts):
        parts = (_part(NoteKind.FALLBACK, "check suggested rule"), *parts)
    return ColumnNote(parts, tuple(members)) if parts else None


NOTE_LEGEND: Mapping[NoteKind, str] = {
    NoteKind.REGEX: "found X: a detector matched the sampled values; the rule is that detector's default.",
    NoteKind.CLASSIFIER: "model found X: an optional model read the column as X; the rule is its default.",
    NoteKind.AMBIGUOUS: "found X or Y: two detectors fit about equally; the rule follows the first one.",
    NoteKind.VALUES_ONLY: "values look like X, name gives no hint: hash, which keeps different values apart.",
    NoteKind.STORED_DECIMAL: "found X, stored as decimal numbers: redact, because hash and fpe cannot read decimals.",
    NoteKind.DECLARED_KEY: "key of a declared relationship: hash in one namespace keeps the join.",
    NoteKind.SHARED_KEY: "shared key with X: the same key name is in other tables; hash in one namespace keeps the join.",
    NoteKind.INTEGER_KEY: "unique whole numbers, likely a key: a join needs hash, one namespace and the same stored type.",
    NoteKind.NAME_KEY: "key by its name: hash keeps equal values equal; a join needs the same namespace and type.",
    NoteKind.FALLBACK: "no PII found, redact for review: no usable match. check suggested rule: confirm the rule set.",
    NoteKind.DATE_NO_FORMAT: "model says date, no single format found: the column stays redact until you pick one.",
    NoteKind.NOT_HASHABLE: "key stored as X, hash cannot read it: store the key as text or a whole number, then scan again.",
    NoteKind.MODEL_SAYS: "model says X: an optional model also flagged this; init --json shows the model and rate.",
    NoteKind.LEADING_ZEROS: "leading zeros in sample: decoy run reads CSV as text; check that the rule keeps them.",
    NoteKind.READ_AS_TEXT: "read as text: read_as_text in the source makes a whole number equal the same ID stored as text.",
    NoteKind.STAYS_NUMBER: "stays a number: no read_as_text line, because of its type, a related key or a condition.",
    NoteKind.PLACEHOLDER: "set the namespace: a declared key has a placeholder; set a real one before running.",
    NoteKind.REJECTED: "rejected, suggested X: a review turned down the suggested rule, so the column is redact.",
    NoteKind.CAN_BE_EMPTY: "a cell can come out empty: not a 5 or 9 digit ZIP code, or its 3-digit area is withheld.",
    NoteKind.SCHEMA_FIT: "becomes X, X characters, can repeat: the output may not fit the old type, length or unique rule.",
    NoteKind.CLOUD: "S3 and GCS are not read or written yet: the target is a local masked/ directory.",
}


def note_legend(kinds: Iterable[NoteKind]) -> tuple[str, ...]:
    """One legend line for each kind in `kinds`, in `NoteKind` order, no leading `#`."""
    wanted = set(kinds)
    return tuple(NOTE_LEGEND[k] for k in NoteKind if k in wanted)


def long_note(
    table: TableScan,
    stats: Any,
    lead: str,
    key: tuple[str, bool] | None,
    hits: Sequence[ModelHit],
    keyed: bool,
    fit: Fit | None = None,
) -> str:
    parts = [lead]
    evidence = _evidence(stats, hits, keyed=keyed)
    if evidence:
        parts.append(f"Model evidence: {evidence}.")
    if key is not None and key[1]:
        parts.append(_PLACEHOLDER_NOTE)
    zeros = table.leading_zero_counts.get(stats.name)
    if zeros:
        parts.append(_LEADING_ZERO_NOTE.format(count=zeros))
    if fit is not None:
        parts.append(_fit_long(fit))
    return " ".join(p for p in parts if p)


def _read_note(read: TextRead, decimal: tuple[int, int] | None) -> tuple[str, str]:
    """The long and the short words for `read`. `decimal`: (precision, places) of the column. A
    decimal with places is offered as a declaration only where `decimal/plain/v1` can hold it."""
    long, short = _TEXT_READ_NOTES[read], "stays a number"
    if read is not TextRead.DECIMAL or decimal is None or not decimal[1]:
        return long, short
    precision, places = decimal
    long = f"{long} Here each ID has {places} decimal places, so 123 is not the ID in this file."
    if 0 < places <= MAX_PRECISION and precision <= MAX_PRECISION:
        declared = f"{{id: decimal/plain/v1, precision: {MAX_PRECISION}, scale: {places}}}"
        return (
            f"{long} A CSV column that writes 123 can join with the same namespace and with "
            f"logical_type: decimal and parse_format: {declared} on that column.",
            f"{short}; a CSV ID without places joins after declaring it decimal with scale "
            f"{places}",
        )
    return (
        f"{long} A CSV column joins only if each ID in it is spelled the same, with its places.",
        f"{short}; a CSV ID joins only if spelled the same",
    )


def _without_text_reads(note: str, decimal: tuple[int, int] | None) -> str:
    """`note` without the sentences of `_with_text_read`, for a review that decides again."""
    for read in TextRead:
        note = note.removesuffix(_read_note(read, decimal)[0]).rstrip()
    return note


def _with_text_read(
    note: str,
    short: ColumnNote | None,
    read: TextRead | None,
    decimal: tuple[int, int] | None,
) -> tuple[str, ColumnNote | None]:
    """The long and the short note of a column with what `read` says. The long note ends with it;
    in the short note it stands before the schema part. Any earlier word on it goes."""
    kinds = (NoteKind.READ_AS_TEXT, NoteKind.STAYS_NUMBER)
    parts = [p for p in (short.parts if short else ()) if p.kind not in kinds]
    note = _without_text_reads(note, decimal)
    if read is not None:
        long, brief = _read_note(read, decimal)
        note = f"{note} {long}".strip()
        said = (
            _part(NoteKind.READ_AS_TEXT, "read as text")
            if read is TextRead.WRITTEN
            else _part(NoteKind.STAYS_NUMBER, brief)
        )
        last = len(parts) - 1 if parts and parts[-1].kind is NoteKind.SCHEMA_FIT else len(parts)
        parts.insert(last, said)
    return note, ColumnNote(tuple(parts), short.names if short else ()) if parts else None


def note_text_reads(
    reads: TextReads,
    decided: Mapping[Slot, TextRead],
    notes: dict[Slot, str],
    short: dict[Slot, ColumnNote],
) -> None:
    """Say in the notes what `write_lines` decided, and take out what an earlier call said."""
    for slot in reads.stored:
        note = notes.get(slot, "")
        decimal = reads.decimals.get(slot)
        if slot not in decided and _without_text_reads(note, decimal) == note:
            continue
        text, brief = _with_text_read(note, short.get(slot), decided.get(slot), decimal)
        if brief is None:
            notes.pop(slot, None)
            short.pop(slot, None)
        else:
            notes[slot], short[slot] = text, brief


def _evidence(stats: Any, hits: Sequence[ModelHit], *, keyed: bool = False) -> str:
    """One line naming each model hit: ids, versions, bands and buckets, never a value.

    A hit naming a detector other than the confident regex match says the regex was kept,
    except on a key (declared or inferred), where a key rule replaced the regex choice and the
    line only lists both views.
    """
    regex_id = _regex_id(stats)
    parts = []
    for hit in hits:
        qualifier = f"band {hit.band}" if hit.source == "classifier" else f"rate {hit.rate_bucket}"
        model = f"{hit.source} {hit.model.id} {hit.model.version}"
        if regex_id and hit.detector_id != regex_id and keyed:
            parts.append(f"{model} says {hit.detector_id} ({qualifier}), regex says {regex_id}")
        elif regex_id and hit.detector_id != regex_id:
            parts.append(
                f"{model} says {hit.detector_id} ({qualifier}), regex says {regex_id}; regex kept"
            )
        else:
            parts.append(f"{model}: {hit.detector_id} ({qualifier})")
    return " ".join(one_line("; ".join(parts)).split())
