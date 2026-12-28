"""`starter_config`: one scan over many tables becomes one starter pipeline config.

Modeled on the CLI's `decoy init` scaffold (scan, suggest per column, leave each judgment
to a REVIEW note) generalized to many tables. Foreign keys are never inferred. A declared
relationship's key columns all hash under one shared namespace, the keyed-pseudonym join rule
of SDV's HMA1 (same key in, same token out across tables) and of the namespace registry's
same-FK same-mask check. `_starter_inference` makes the per-column decision; this module
reads the descriptors and holds no detector table.

The builder validates the config it returns (`PipelineConfig`) and the shape of each declared
relationship. It does not run `compile_plan`: `plan` sits above `profiling` in the import layers,
so the compile check lives in the tests and in the CLI. Which strategies need a namespace comes
from the shared requirement registry, never a list kept here. Output carries detector ids,
strategy names, counts and fixed copy, never a cell value.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import typing
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, NamedTuple

from decoy_engine import reasons
from decoy_engine.config import PipelineConfigError
from decoy_engine.contracts.column_shape import NOT_HASHABLE_SHAPES, ColumnShape
from decoy_engine.contracts.strategy_requirements import requirement_applies, requirements_for
from decoy_engine.detection.types import DetectorSource, ModelRef
from decoy_engine.profiling import recommendations
from decoy_engine.profiling._model_pass import ModelHit
from decoy_engine.profiling._starter_inference import (
    VALUES_ONLY_STRATEGY,
    StarterDecision,
    after_model_hits,
    complete_date_format,
    confident_matches,
    format_needed,
    infer_starter_strategy,
    must_remove,
    unreadable_review,
    values_only_match,
    values_only_review,
    without_name_rule,
)
from decoy_engine.profiling._starter_targets import (
    allocate_targets,
    check_relationship_shapes,
    check_starter_config,
    declared_key_namespaces,
    fit_fixed_width,
    refuse_shared_destinations,
    swap_placeholder_namespaces,
)
from decoy_engine.profiling.scan_set import SCAN_SET_SCHEMA, ScanSet
from decoy_engine.profiling.starter import (
    CLOUD_LEAD,
    DATE_NO_FORMAT_LEAD,
    KEY_LEAD,
    ColumnNote,
    KeyRules,
    NoteFacts,
    NotePart,
    Own,
    SharedKey,
    cloud_note,
    column_fit,
    column_note,
    formats_allowed,
    key_rules,
    long_note,
    one_line,
    reserved_renames,
)
from decoy_engine.safe_output import ConfigProblem

__all__ = [
    "DECIDED_BY",
    "ColumnSuggestion",
    "StarterConfig",
    "build_entry",
    "check_starter_config",
    "declared_key_namespaces",
    "detector_entry",
    "starter_config",
    "swap_placeholder_namespaces",
]

_KEY_STRATEGY = "hash"
_REDACT = "redact"
_DATE_FALLBACK_STRATEGY = _REDACT


DecidedBy = Literal[
    "regex",
    "classifier",
    "declared_key",
    "shared_key",
    "unique_key",
    "integer_key",
    "name_key",
    "fallback",
]
# The one list of `decided_by` values, for a caller that counts suggestions by rule.
DECIDED_BY: tuple[DecidedBy, ...] = typing.get_args(DecidedBy)


_KEY_WORDS: Mapping[str, DecidedBy] = MappingProxyType(
    {"shared": "shared_key", "unique": "unique_key", "name": "name_key"}
)


def _empty_entry() -> Mapping[str, Any]:
    return MappingProxyType({})


def _no_reasons() -> Mapping[tuple[str, str], ColumnNote]:
    return MappingProxyType({})


@dataclass(frozen=True)
class ColumnSuggestion:
    """What the starter writes for one column, before it becomes a config entry.

    Identity is `(table, column, source, detector_id)`; `detector_id` is empty when no detector
    decided (the fallback, or the integer-key rule). `model` and `band` are for a classifier
    suggestion and stay `None` for a regex one. `entry` is the column entry `starter_config`
    wrote to the config. `live` says a deterministic rule decided it (regex, declared key,
    integer-unique hash, fallback), and is false when a model chose it. `decided_by` names the rule.
    `inferred_key` says a name rule made this a key (`shared`: one name in two or more tables; `name`: this
    column's name alone).
    """

    table: str
    column: str
    strategy: str
    provider: str | None = None
    provider_config: Mapping[str, Any] = field(default_factory=_empty_entry)
    namespace: str | None = None
    deterministic: bool = False
    is_key: bool = False
    source: DetectorSource = "regex"
    detector_id: str = ""
    model: ModelRef | None = None
    band: Literal["high", "review"] | None = None
    confidence_bucket: str | None = None
    entry: Mapping[str, Any] = field(default_factory=_empty_entry)
    live: bool = True
    inferred_key: Literal["shared", "unique", "name"] | None = None

    @property
    def decided_by(self) -> DecidedBy:
        if self.is_key:
            return "declared_key"
        if self.inferred_key is not None:
            return _KEY_WORDS[self.inferred_key]
        if self.source == "classifier":
            return "classifier"
        if self.detector_id:
            return "regex"
        return "integer_key" if self.strategy == _KEY_STRATEGY else "fallback"

    def __post_init__(self) -> None:
        # `strategy`, `namespace` and `entry` describe one choice; a confirm matches on one and
        # applies another, so they must agree. Regex and classifier suggestions are both written.
        if self.live and self.source != "regex":
            raise ValueError("only a regex suggestion can be live")
        if self.entry and (
            self.entry.get("name") != self.column
            or self.entry.get("strategy") != self.strategy
            or self.entry.get("namespace") != self.namespace
        ):
            raise ValueError(
                "the suggestion's entry disagrees with its column, strategy or namespace"
            )


@dataclass(frozen=True)
class StarterConfig:
    """The starter pipeline and the copy that explains it.

    `notes` maps `(table, column)` to REVIEW text. The key `(table, "")` holds a note about the
    table's source and target (the cloud note). `reasons` holds the short note of each of those
    slots (`profiling.starter.ColumnNote`), built beside the long text from the same decision.
    """

    config: dict[str, Any]
    notes: Mapping[tuple[str, str], str]
    suggestions: tuple[ColumnSuggestion, ...]
    relationship_template: tuple[str, ...]
    shared_keys: tuple[SharedKey, ...] = ()
    # slot -> (the note without its join claim, the strategy the scan suggested, looks unique)
    # for each inferred shared key member: a review writes the claim from the final groups.
    shared_facts: Mapping[tuple[str, str], tuple[str, str, bool]] = field(default_factory=dict)
    reasons: Mapping[tuple[str, str], ColumnNote] = field(default_factory=_no_reasons)
    # slot -> the short parts of each shared key member that are not its join claim.
    shared_parts: Mapping[tuple[str, str], tuple[NotePart, ...]] = field(default_factory=dict)


def starter_config(
    scan: ScanSet,
    *,
    baseline_path: str | None = None,
    baseline_sha256: str | None = None,
    targets: Mapping[str, dict[str, Any]] | None = None,
    seed: int | None = None,
    relationships: Sequence[Mapping[str, Any]] = (),
) -> StarterConfig:
    """Build a starter pipeline config for the tables of `scan`.

    `relationships` are the user's declared `RelationshipConfig` dicts, copied unchanged; the
    scan does not carry them. `targets` maps a table to a full target descriptor that replaces
    the default. A declared relationship with no namespace gets a placeholder.
    A starter config has no `seed` unless one is passed; a config with no seed runs as seed 0.
    """
    if baseline_sha256 is not None and baseline_path is None:
        raise ValueError("baseline_sha256 needs baseline_path")
    _refuse_header_suspect(scan)
    check_relationship_shapes(scan, relationships)
    keys = declared_key_namespaces(relationships)
    allocated = allocate_targets(scan, targets or {})
    rules = key_rules(scan, keys, allocated, functools.partial(_own, allocated))
    suggestions: list[ColumnSuggestion] = []
    notes: dict[tuple[str, str], str] = {}
    short: dict[tuple[str, str], ColumnNote] = {}
    facts: dict[tuple[str, str], tuple[str, str, bool]] = {}
    body_parts: dict[tuple[str, str], tuple[NotePart, ...]] = {}
    sources: dict[str, Any] = {}
    tables: list[dict[str, Any]] = []
    for table in scan.tables:
        sources[table.name] = copy.deepcopy(table.descriptor)
        if table.descriptor["type"] != "file":
            notes[(table.name, "")] = CLOUD_LEAD
            short[(table.name, "")] = cloud_note()
        columns = []
        for stats in table.profile.fields:
            decision = _infer(stats, table.descriptor, allocated[table.name])
            key = keys.get((table.name, stats.name))
            hits = table.model_hits.get(stats.name, ())
            suggestion, lead, noted, kept = _decide(table.name, stats, decision, key, hits, rules)
            suggestions.append(suggestion)
            columns.append(dict(suggestion.entry))
            keyed = key is not None or suggestion.inferred_key is not None
            slot = (table.name, stats.name)
            zeros = table.leading_zero_counts.get(stats.name) or 0
            fit = column_fit(suggestion.entry, stats)
            notes[slot] = long_note(table, stats, lead, key, hits, keyed, fit)
            placeholder = key is not None and key[1]
            short[slot] = column_note(
                suggestion, noted, stats, hits, placeholder=placeholder, zeros=zeros, fit=fit
            )
            if suggestion.inferred_key == "shared":
                was = _decide_alone(table.name, stats, decision, key, hits)[0].strategy
                body = long_note(table, stats, kept, key, hits, keyed, fit)
                facts[slot] = (body, was, bool(stats.is_likely_unique))
                body_parts[slot] = short[slot].parts[1:]  # after the claim, as first shown
        tables.append({"name": table.name, "columns": columns})
        for slot in (s for s in rules.warnings if s[0] == table.name):
            notes[slot] = f"{notes[slot]} {rules.warnings[slot]}"
        if table.name not in (targets or {}):
            for column, said in fit_fixed_width(allocated[table.name], columns).items():
                slot = (table.name, column)
                notes[slot] = f"{notes[slot]} {said}"
                if slot in facts:
                    body, was, unique = facts[slot]
                    facts[slot] = (f"{body} {said}", was, unique)

    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {} if seed is None else {"seed": seed},
        "sources": sources,
        "tables": tables,
        "relationships": copy.deepcopy([dict(r) for r in relationships]),
        "targets": allocated,
    }
    if baseline_path is not None:
        config["scan_baseline"] = {"path": baseline_path, "schema": SCAN_SET_SCHEMA}
        if baseline_sha256 is not None:
            config["scan_baseline"]["sha256"] = baseline_sha256
    refuse_shared_destinations(allocated, [t["name"] for t in tables])
    check_starter_config(config)
    return StarterConfig(
        config=config,
        notes=MappingProxyType(notes),
        suggestions=tuple(suggestions),
        relationship_template=tuple(t.name for t in scan.tables),
        shared_keys=rules.groups,
        shared_facts=MappingProxyType(facts),
        reasons=MappingProxyType(short),
        shared_parts=MappingProxyType(body_parts),
    )


def _own(targets: Mapping[str, Any], table: Any, stats: Any) -> Own:
    """What a column gets when no key it belongs to decides for it."""
    decision = _infer(stats, table.descriptor, targets[table.name])
    hits = table.model_hits.get(stats.name, ())
    alone = _decide_alone(table.name, stats, decision, None, hits)
    s = alone.suggestion
    plain = s.strategy == _REDACT and not s.detector_id and not confident_matches(stats)
    removed = any(h.source == "classifier" and must_remove(h.detector_id) for h in hits)
    return Own(s.strategy, alone.facts.values_only, plain and not removed)


def _infer(stats: Any, source: Any, target: Any) -> StarterDecision:
    """The regex decision, without the name rule where the files cannot hold a token."""
    decision = infer_starter_strategy(stats)
    if decision.name_key and not formats_allowed(source, target):
        return without_name_rule()
    return decision


def _refuse_header_suspect(scan: ScanSet) -> None:
    """Refuse a scan whose first row the scan guard read as data: its column names may be values.
    The message names no table, column or path; the location is the table's position.
    """
    flagged = reasons.warning.SCAN_HEADER_SUSPECT.spec.ref
    problems = [
        ConfigProblem(
            str(reasons.config.STARTER_HEADER_SUSPECT),
            f"tables[{position}]",
            reasons.config.STARTER_HEADER_SUSPECT.spec.summary,
        )
        for position, table in enumerate(scan.tables)
        if flagged in table.warnings
    ]
    if problems:
        raise PipelineConfigError.from_problems(problems, prefix="starter config input is invalid")


class _Decided(NamedTuple):
    """A suggestion, the lead sentence of its long note and the facts its short note needs."""

    suggestion: ColumnSuggestion
    lead: str
    facts: NoteFacts = NoteFacts()
    kept: str = ""  # the part of the lead that a review's rewrite of the claim keeps


def _decide(
    table: str,
    stats: Any,
    decision: StarterDecision,
    key: tuple[str, bool] | None,
    hits: Sequence[ModelHit],
    rules: KeyRules,
) -> _Decided:
    """The suggestion for one column and the lead sentence of its note.

    `_decide_alone` decides the column by itself; the key rules then act on that result: a
    member of a shared key group gets `hash` in the group's namespace, and a key whose stored
    type `hash` cannot read never keeps `hash`. A declared key is never touched.
    """
    alone = _decide_alone(table, stats, decision, key, hits)
    space = rules.renamed.get(stats.name)
    if space is not None and key is None and alone.suggestion.namespace is not None:
        entry = MappingProxyType({**alone.suggestion.entry, "namespace": space})
        renamed = dataclasses.replace(alone.suggestion, namespace=space, entry=entry)
        alone = alone._replace(suggestion=renamed)
    call = None if alone.suggestion.is_key else rules.call(table, stats.name)
    if call is None:
        return _readable(alone, stats)
    if call.namespace is None:
        sentence = one_line(call.head)
        warned = dataclasses.replace(alone.facts, copies=call.members, shape=call.shape)
        if alone.suggestion.strategy != _KEY_STRATEGY:
            return _Decided(alone.suggestion, f"{sentence} {alone.lead}", warned)
        redact = _sealed(ColumnSuggestion(table, stats.name, _REDACT))
        return _Decided(redact, sentence, dataclasses.replace(warned, replaced=True))
    bare = ColumnSuggestion(
        table, stats.name, _KEY_STRATEGY, namespace=call.namespace, inferred_key="shared"
    )
    own = alone.lead if call.keep_lead and alone.facts.values_only else ""
    kept = " ".join(part for part in (call.after, own) if part)
    lead = " ".join(p for p in (f"{call.head}{alone.suggestion.strategy}{call.tail}", kept) if p)
    suggestion = _sealed(bare)
    if call.fields:
        declared = {**suggestion.entry, **copy.deepcopy(dict(call.fields))}
        suggestion = dataclasses.replace(suggestion, entry=MappingProxyType(declared))
    return _Decided(suggestion, one_line(lead), NoteFacts(group=call.members), one_line(kept))


def _readable(alone: _Decided, stats: Any) -> _Decided:
    """`alone`, or `redact` where it says `hash` and `hash` cannot read the stored shape. A
    declared key keeps its `hash`."""
    chosen = alone.suggestion
    shape = getattr(stats, "shape", ColumnShape.UNKNOWN)
    hashed = chosen.strategy == _KEY_STRATEGY and not chosen.is_key
    if not hashed or shape not in NOT_HASHABLE_SHAPES:
        return alone
    entry = MappingProxyType(build_entry(_REDACT, chosen.column))
    redact = dataclasses.replace(chosen, strategy=_REDACT, namespace=None, entry=entry)
    facts = dataclasses.replace(alone.facts, stored_decimal=shape is ColumnShape.FLOAT)
    return _Decided(redact, unreadable_review(shape, chosen.detector_id or "a key"), facts)


def _sealed(bare: ColumnSuggestion) -> ColumnSuggestion:
    return dataclasses.replace(bare, entry=MappingProxyType(_entry(bare)))


def _decide_alone(
    table: str,
    stats: Any,
    decision: StarterDecision,
    key: tuple[str, bool] | None,
    hits: Sequence[ModelHit],
) -> _Decided:
    """Order: a declared key, then a confident regex match, then the first high-band classifier
    hit whose detector has a starter entry, then the regex fallback. Other hits only add evidence.
    """
    if key is not None:
        bare = ColumnSuggestion(table, stats.name, _KEY_STRATEGY, namespace=key[0], is_key=True)
        return _Decided(_sealed(bare), KEY_LEAD.format(suggested=decision.strategy))
    if not confident_matches(stats):
        for hit in hits:
            chosen = _classifier_suggestion(table, stats, hit)
            if chosen is not None:
                return chosen
        decision = after_model_hits(decision, hits)
    bare = ColumnSuggestion(
        table,
        stats.name,
        decision.strategy,
        provider=decision.provider,
        provider_config=decision.provider_config,
        deterministic=decision.deterministic,
        detector_id=decision.detector_id,
        confidence_bucket=decision.confidence_bucket,
        inferred_key="name" if decision.name_key else None,
    )
    facts = NoteFacts(
        signals=decision.signals,
        values_only=decision.values_only,
        for_review=decision.for_review,
        stored_decimal=decision.stored_decimal,
    )
    return _Decided(_sealed(_named(bare)), decision.review, facts)


def _named(bare: ColumnSuggestion) -> ColumnSuggestion:
    """`bare` with the column name as its namespace, where the strategy requires one. A reserved
    name gets another one."""
    if not _needs_namespace(bare):
        return bare
    space = reserved_renames({bare.column}).get(bare.column, bare.column)
    return dataclasses.replace(bare, namespace=space)


def _classifier_suggestion(table: str, stats: Any, hit: ModelHit) -> _Decided | None:
    """The suggestion a high-band classifier hit writes, or None when it writes nothing.

    `hit.detector_id` is already the detector the label maps to (`_model_pass`). A date detector
    needs a complete format from a regex match of the same detector, so a column the scan could
    not read as one format stays `redact`.
    """
    if hit.source != "classifier" or hit.band != "high":
        return None
    choice = recommendations.starter_choice(hit.detector_id)
    if choice is None:
        return None
    date_format = complete_date_format(stats, hit.detector_id, choice)
    no_format = choice.detected_date_format and date_format is None
    if no_format:
        # The hit says date but the scan read no complete format. Falling through would let the
        # inferred strategy decide, and a likely-unique integer column would become `hash`.
        entry: dict[str, Any] | None = build_entry(_DATE_FALLBACK_STRATEGY, stats.name)
        note = DATE_NO_FORMAT_LEAD
    else:
        entry = detector_entry(hit.detector_id, stats.name, date_format=date_format)
        note = choice.review
    if entry is None:
        return None
    values_only = values_only_match(
        stats, hit.detector_id, entry["strategy"], entry.get("provider_config", {})
    )
    if values_only:
        note = values_only_review(hit.detector_id, hit.detector_id)
        entry = dict(
            _sealed(_named(ColumnSuggestion(table, stats.name, VALUES_ONLY_STRATEGY))).entry
        )
    suggestion = ColumnSuggestion(
        table,
        stats.name,
        entry["strategy"],
        provider=entry.get("provider"),
        provider_config=MappingProxyType(entry.get("provider_config", {})),
        namespace=entry.get("namespace"),
        source="classifier",
        detector_id=hit.detector_id,
        model=hit.model,
        band="high",
        entry=MappingProxyType(entry),
        live=False,
    )
    facts = NoteFacts(date_no_format=no_format, values_only=values_only)
    return _Decided(suggestion, note, facts)


def detector_entry(
    detector_id: str,
    column: str,
    *,
    date_format: str | None = None,
    shape: ColumnShape = ColumnShape.UNKNOWN,
) -> dict[str, Any] | None:
    """The column entry the starter writes for a column `detector_id` flagged, or None.

    None when the detector has no starter choice, when its date-format choice cannot read `shape`,
    or when its choice needs the detected date format and `date_format` is not given: the
    descriptor holds no format, so it never builds a `date_shift` the plan would refuse. A typed
    date `shape` needs no format and gets none. The namespace follows the same registry rule as
    `starter_config`, so a review that takes a detector's default writes what a scan would.
    """
    choice = recommendations.starter_choice(detector_id)
    if choice is None:
        return None
    provider_config: Mapping[str, Any] = choice.provider_config
    if choice.detected_date_format:
        needed = format_needed(choice.strategy, shape)
        if needed is None:
            return None
        if needed:
            if not isinstance(date_format, str) or not date_format.strip():
                return None
            provider_config = {**provider_config, "date_format": date_format}
    bare = ColumnSuggestion(
        "",
        column,
        choice.strategy,
        provider=choice.provider,
        provider_config=provider_config,
    )
    return _entry(_named(bare))


def _needs_namespace(s: ColumnSuggestion) -> bool:
    """Whether the registry requires a namespace on the entry this suggestion becomes."""
    entry = _entry(s)
    return any(
        req.path == ("namespace",) and requirement_applies(req, entry)
        for req in requirements_for(s.strategy)
    )


def build_entry(
    strategy: str,
    column: str,
    *,
    column_fields: Mapping[str, Any] | None = None,
    provider_config: Mapping[str, Any] | None = None,
    namespace: str | None = None,
) -> dict[str, Any]:
    """The one writer of a column entry's shape and key order.

    `column_fields` are the top-level `ColumnConfig` members (`provider`, `deterministic`),
    `provider_config` the free-form mapping. It checks nothing about the strategy: the starter
    passes what a detector descriptor chose, and `column_entry` (the review's entry point)
    checks what an operator typed against the strategy catalog before calling it.
    """
    fields = dict(column_fields or {})
    entry: dict[str, Any] = {"name": column, "strategy": strategy}
    if fields.get("provider"):
        entry["provider"] = fields.pop("provider")
    else:
        fields.pop("provider", None)
    if namespace is not None:
        entry["namespace"] = namespace
    if provider_config:
        entry["provider_config"] = copy.deepcopy(dict(provider_config))
    for name, value in fields.items():
        entry[name] = value
    return entry


def _entry(s: ColumnSuggestion) -> dict[str, Any]:
    return build_entry(
        s.strategy,
        s.column,
        column_fields={
            "provider": s.provider,
            **({"deterministic": True} if s.deterministic else {}),
        },
        provider_config=s.provider_config,
        namespace=s.namespace,
    )
