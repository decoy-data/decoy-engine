"""`post_scan`: opt-in controls for the Post-scan phase.

`integrity` enables exactly the existing post-mask integrity suite (residual
PII, FK preservation, policy validation), report-only. It does not enable
Pre-scan discovery or any other Post-scan check; `post_validation` and
`fidelity_report` stay separate subpass controls.

`detectors`, `ner_model` and `ner_findings` choose model detectors for that suite. `dismissed`
confirms reviewed findings; the pre-run check reads it too, so it needs no `integrity`.
Each is dropped from the dump while it equals its default, so a config that predates them keeps
its exact dump and plan hash; a changed value moves the hash because it changes what the run
checks or, under `ner_findings: fail`, blocks on. Comparison is by value, not by what was
written (`_global_settings.py` precedent), so writing a default out does not move the hash.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any, Literal

import pyarrow as pa
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

from decoy_engine import reasons
from decoy_engine.config._pre_scan import canonical_detectors, checked_ner_model, inactive
from decoy_engine.config._tables import classify_table_kinds
from decoy_engine.contracts.declared_casting import declared_needs_resident
from decoy_engine.contracts.output_width import redact_with_is_string
from decoy_engine.detection.ner import DEFAULT_NER_MODEL, is_default_ner_model
from decoy_engine.detection.types import DetectorSource
from decoy_engine.reasons import ReasonCode

_DISMISSAL_INVALID = str(reasons.config.DISMISSAL_INVALID)


class Dismissal(BaseModel):
    """A reviewed finding: matches only the warning whose every field here is equal."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True, strict=True)

    table: str
    column: str
    detector_id: str
    source: DetectorSource
    model_id: str | None = None
    model_version: str | None = None
    strategy: str | None  # None: the column had no configured strategy

    @field_validator("table", "column", "detector_id", mode="before")
    @classmethod
    def _required_text(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise PydanticCustomError(_DISMISSAL_INVALID, "a dismissal field must be text.")
        return value

    @field_validator("strategy", "model_id", "model_version", mode="before")
    @classmethod
    def _optional_text(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, str):
            raise PydanticCustomError(_DISMISSAL_INVALID, "a dismissal field must be text or null.")
        return value

    @model_validator(mode="after")
    def _model_identity_iff_model_source(self) -> Dismissal:
        has_model = self.model_id is not None and self.model_version is not None
        if self.source == "regex" and (self.model_id is not None or self.model_version is not None):
            raise PydanticCustomError(_DISMISSAL_INVALID, "a regex dismissal names no model.")
        if self.source != "regex" and not has_model:
            raise PydanticCustomError(
                _DISMISSAL_INVALID, "a model dismissal needs model_id and model_version."
            )
        return self


def post_scan_dismissals(config: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The `post_scan.dismissed` entries of a validated config dict."""
    block = config.get("post_scan")
    block = block if isinstance(block, Mapping) else {}
    return [d for d in block.get("dismissed") or () if isinstance(d, Mapping)]


def dismissal_matches(
    dismissal: Mapping[str, Any],
    *,
    table: str,
    column: str,
    detector_id: str,
    source: str,
    model: tuple[str | None, str | None],
    strategy: str | None,
) -> bool:
    """Whether `dismissal` confirms this finding: every field equal. The one matching rule of the
    pre-run check and the post-scan review. `model` is `(id, version)`, both None for regex."""
    return (
        dismissal.get("table") == table
        and dismissal.get("column") == column
        and dismissal.get("detector_id") == detector_id
        and dismissal.get("source") == source
        and (dismissal.get("model_id"), dismissal.get("model_version")) == model
        and dismissal.get("strategy") == strategy
    )


class DistributionCheck(BaseModel):
    """`post_scan.distribution`: the tolerance, in percent, and what a breach does."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True, strict=True)

    # Strict, so `True` and `"5"` are refused instead of read as 1 and 5.
    tolerance_pct: float = Field(gt=0, le=100, strict=True)
    on_breach: Literal["warn"] = "warn"


class PostScanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    integrity: bool = False
    detectors: tuple[DetectorSource, ...] = ("regex",)
    ner_model: str = DEFAULT_NER_MODEL
    ner_findings: Literal["warn", "fail"] = "warn"
    dismissed: tuple[Dismissal, ...] = ()
    distribution: DistributionCheck | None = None

    @field_validator("detectors")
    @classmethod
    def _detectors(cls, value: tuple[DetectorSource, ...]) -> tuple[DetectorSource, ...]:
        return canonical_detectors(value)

    @field_validator("ner_model", mode="before")
    @classmethod
    def _ner_model(cls, value: Any) -> str:
        return checked_ner_model(value)

    @model_validator(mode="after")
    def _chosen_settings_must_run(self) -> PostScanConfig:
        if not self.integrity:
            if self.detectors != ("regex",):
                raise inactive("post_scan.detectors", "post_scan.integrity: true")
            if self.ner_findings == "fail":
                raise inactive("post_scan.ner_findings", "post_scan.integrity: true")
            if self.distribution is not None:
                raise inactive("post_scan.distribution", "post_scan.integrity: true")
        if "ner" not in self.detectors:
            if self.ner_findings == "fail":
                raise inactive("post_scan.ner_findings", "ner in post_scan.detectors")
            if "ner_model" in self.model_fields_set:
                raise inactive("post_scan.ner_model", "ner in post_scan.detectors")
        return self

    @model_serializer(mode="wrap")
    def _omit_defaults(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if tuple(data.get("detectors", ())) == ("regex",):
            data.pop("detectors", None)
        if is_default_ner_model(data.get("ner_model", "")):
            data.pop("ner_model", None)
        if data.get("ner_findings") == "warn":
            data.pop("ner_findings", None)
        if not data.get("dismissed"):
            data.pop("dismissed", None)
        if data.get("distribution") is None:
            data.pop("distribution", None)
        return data

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> Any:
        from decoy_engine.config._declared_casting import recover_serialization_schema

        return recover_serialization_schema(core_schema, handler)


def post_scan_integrity_requested(config: Mapping[str, Any]) -> bool:
    """True when a validated config dict opts in to Post-scan integrity."""
    block = config.get("post_scan")
    return bool(block.get("integrity")) if isinstance(block, Mapping) else False


def post_scan_distribution_tolerance(config: Mapping[str, Any]) -> float | None:
    """The run's `post_scan.distribution.tolerance_pct`, or `None` when the check is not asked for.
    Like the other readers it trusts a validated dict, and only an enabled suite asks."""
    if not post_scan_integrity_requested(config):
        return None
    block = config["post_scan"].get("distribution")
    if not isinstance(block, Mapping):
        return None
    value = block.get("tolerance_pct")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def post_scan_gate_applies(config: Mapping[str, Any]) -> bool:
    """True when a validated config dict needs the post-scan gate: a relationship is declared or
    Post-scan integrity is on. The one place that decision is made."""
    return bool(config.get("relationships")) or post_scan_integrity_requested(config)


def post_scan_sources(config: Mapping[str, Any]) -> tuple[DetectorSource, ...]:
    """The detector sources of the run's post-scan; empty when the run has none."""
    if not post_scan_integrity_requested(config):
        return ()
    return tuple(config["post_scan"].get("detectors") or ("regex",))


def post_scan_model_setting(config: Mapping[str, Any]) -> str | None:
    """The post-scan setting that asks for a model check (`post_scan.detectors` other than
    regex, or `post_scan.ner_findings: fail`), or `None`. Only an enabled suite asks."""
    if not post_scan_integrity_requested(config):
        return None
    block = config["post_scan"]
    detectors = block.get("detectors")
    # Anything other than a list of `regex` entries counts as a model ask: fail closed on a raw dict.
    if isinstance(detectors, list | tuple):
        asks = any(d != "regex" for d in detectors)
    else:
        asks = detectors is not None and detectors != "regex"
    if asks:
        return "post_scan.detectors"
    return "post_scan.ner_findings" if block.get("ner_findings") == "fail" else None


def post_scan_ner_findings(config: Mapping[str, Any]) -> str:
    """The run's `post_scan.ner_findings` mode, `warn` when unset: what the NER predicate of the
    verdict and the promotion of NER warnings read."""
    block = config.get("post_scan")
    return str(block.get("ner_findings") or "warn") if isinstance(block, Mapping) else "warn"


NO_SINK_KIND = "None"
# The sink classes whose staged output the gate may read back: the reference sink and the
# isolated child's staging sink, which stages into the same kind of private stage. Any other
# class, including a subclass, is a foreign producer: its files are never trusted, so it keeps
# its route and the gate is deferred.
_READABLE_SINK_KINDS = frozenset(
    {
        NO_SINK_KIND,
        "decoy_engine.execution._transactional_sink.ParquetTransactionalSink",
        "decoy_engine.execution._isolated_common.StagingSink",
    }
)


def post_scan_sink_kind(sink: object | None) -> str:
    """The class token of a sink (`"None"` for no sink): what readability is decided on."""
    real = _sink_behind_observers(sink)
    if real is None:
        return NO_SINK_KIND
    cls = type(real)
    return f"{cls.__module__}.{cls.__qualname__}"


def _sink_behind_observers(sink: object | None) -> object | None:
    """The sink a validation observer wraps, or `sink` itself.

    An observer says what it wraps with a read-only `inner_sink` property on its class. Reading
    the class, never the instance, keeps a sink that answers every attribute from being
    mistaken for one. A loop in the chain stops the walk."""
    seen: set[int] = set()
    while sink is not None and id(sink) not in seen:
        seen.add(id(sink))
        marker = inspect.getattr_static(type(sink), "inner_sink", None)
        if not isinstance(marker, property):
            break
        sink = marker.fget(sink) if marker.fget is not None else None
    return sink


def post_scan_output_readable(sink_kind: str) -> bool:
    """Whether the gate can read this sink's output back before it commits. No sink is readable:
    the routes that write none hand their outputs back resident."""
    return sink_kind in _READABLE_SINK_KINDS


def post_scan_resident_reason(config: Mapping[str, Any]) -> ReasonCode | None:
    """Why a job must stay on the resident route for the post-scan gate, or `None`.

    Only a model check needs resident values (the passes read `TableBatches.resident`); regex
    integrity and declared keys are judged from batches and staged files. A sink the gate cannot
    read keeps the route it takes on main and the gate is deferred for it, because a resident run
    never writes a sink (plan, Foreign sinks)."""
    if post_scan_model_setting(config) is not None:
        return reasons.route.POST_SCAN_MODELS_RESIDENT
    return None


# The key strategies whose written keys are known to compare as the resident ones do. `hash`
# writes text whatever it reads (from text or whole numbers); the others from text only.
_KEYS_FROM_TEXT = frozenset({"fpe", "faker", "passthrough"})


def written_keys_admitted(
    config: Mapping[str, Any],
    sources: Mapping[str, Any],
    *,
    post_validation: bool = False,
    fidelity_report: bool = False,
) -> bool:
    """Whether a linked job may write to a sink that asks for its written keys to be checked
    (`gate_checks_written_keys`). Reads the config and each source's schema, and no row.

    False keeps the job on the resident path: a job that is not pure masking, a feature that
    reads whole tables (`post_validation` and `fidelity_report` are the run's own arguments), a
    key type not shown to compare the same way once written, a declared type on a key column or
    one that needs the whole output, or a `large_string` column a resident run would narrow.

    The caller still has to bring a sink with `write`, `write_batches`, `commit` and `abort`
    (a run with a sink that asks and lacks one is refused before anything is written), and to
    keep the job whole for anything it does to the outputs itself after the run."""
    tables = [t for t in config.get("tables") or () if isinstance(t, Mapping)]
    links = config.get("relationships") or ()
    if not links or post_scan_integrity_requested(config):
        return False
    settings = config.get("global_settings") or {}
    if post_validation or fidelity_report or settings.get("post_validation"):
        return False
    if (config.get("quarantine") or {}).get("enabled"):
        return False
    if any(kind != "mask" for kind in classify_table_kinds(dict(config)).values()):
        return False
    # A declared type that one table cannot stream (quarantine, an output format, a type that is
    # not one Arrow type on every chunk) keeps a linked job whole too.
    if declared_needs_resident(config):
        return False
    keys = {
        (end["table"], name)
        for link in links
        for end in (link["parent"], *link["children"])
        for name in end["columns"]
    }
    columns: dict[tuple[str, str], Mapping[str, Any]] = {}
    for table in tables:
        if table.get("transforms"):
            return False
        for column in table.get("columns") or ():
            # A declared key is cast before the join, which the disk route does not do.
            if (
                column.get("vault")
                or _own_type(column)
                or (column.get("logical_type") and (table["name"], column["name"]) in keys)
            ):
                return False
            columns[(table["name"], column["name"])] = column
    if any(
        pa.types.is_large_string(field.type)
        and (columns.get((name, field.name)) or {}).get("strategy") != "hash"
        for name, source in sources.items()
        for field in getattr(source, "schema", ())
    ):
        return False
    return all(
        _key_compares(columns.get((table, name)), sources.get(table), name) for table, name in keys
    )


def _own_type(column: Mapping[str, Any]) -> bool:
    """A `redact` replacement that is neither text nor a number: what type it gives a column is
    not shown to be the resident one."""
    if column.get("strategy") != "redact":
        return False
    config = column.get("provider_config") or {}
    value = config.get("redact_with")
    if isinstance(value, int | float) and not isinstance(value, bool):
        return False
    return not redact_with_is_string(config)


def _key_compares(column: Mapping[str, Any] | None, source: Any, name: str) -> bool:
    schema = getattr(source, "schema", None)
    if schema is None or name not in schema.names:
        return False
    strategy = "passthrough" if column is None else column.get("strategy", "passthrough")
    kind = schema.field(name).type
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return strategy == "hash" or strategy in _KEYS_FROM_TEXT
    return strategy == "hash" and pa.types.is_integer(kind)


def post_scan_sink_refusal(
    config: Mapping[str, Any], sink_kind: str, *, deferred: bool
) -> ReasonCode | None:
    """Why an explicit `post_scan.integrity: true` run must be refused before it starts, or `None`.

    Declared keys alone defer on a sink the gate cannot read (plan, Foreign sinks). The column
    suite has no report-only fallback that blocks, so integrity with a sink present and either an
    unreadable sink or a deferred gate refuses, fail closed."""
    if not post_scan_integrity_requested(config) or sink_kind == NO_SINK_KIND:
        return None
    if deferred or not post_scan_output_readable(sink_kind):
        return reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE
    return None
