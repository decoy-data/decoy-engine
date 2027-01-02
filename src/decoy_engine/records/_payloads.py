"""Payload models the records package owns: local evidence and sample-run.

``EvidencePayload`` mirrors the manifest ``decoy run --evidence-out`` writes (schema
``cli-local-1``); the CLI still builds the manifest, and the platform importer decodes it through
this model. Every field is typed: names, relative paths, versions, hashes, counts and enum-like
words, no free text and no cell value.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from decoy_engine._value_free import Count, SharedRules
from decoy_engine.run_result import Hex64, SafeName, Sha256

__all__ = ["EvidencePayload", "ExportLayout", "SampleRunPayload"]

Number = StrictInt | StrictFloat
# The `cli-local-1` manifest predates the shared value-free types, so its names and paths
# keep their wider shape: a manifest already on disk must still read. New payloads use SafeName,
# Sha256 and the other shared types.
_PLAIN = r"^[^\x00-\x1f\x7f]+$"
# A name is any non-empty str: the shared rule `is_plain_name`, which accepts every name the config does.
Name = Annotated[StrictStr, StringConstraints(min_length=1)]
RelPath = Annotated[StrictStr, StringConstraints(min_length=1, max_length=1024, pattern=_PLAIN)]
# Sample-run paths are machine paths, reduced to file names by export, so they stay loose too.
PathText = RelPath


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class FileFingerprint(_Model):
    path: RelPath
    fingerprint: Sha256 | None
    fingerprint_method: Literal["full"] | None
    size_bytes: Count | None


class LayoutColumn(_Model):
    name: SafeName
    start: Count
    width: Annotated[StrictInt, Field(ge=1)]
    type: Literal["str", "int", "float"] = "str"
    pad: Annotated[StrictStr, StringConstraints(min_length=1, max_length=1)] = " "
    align: Literal["left", "right"] = "left"


class ExportLayout(_Model):
    """The structural shape a fixed-width layout must have to leave in a default export: names,
    byte offsets and enum words only. ``OutputFingerprint.layout`` is a loose dict so an older
    manifest still reads; export proves a layout against this model instead."""

    columns: Annotated[tuple[LayoutColumn, ...], Field(min_length=1)]
    # Unset, true and false are three different settings, so an absent key stays absent.
    exact_record_width: StrictBool = False


class InputExportLayout(ExportLayout):
    """The layout of an INPUT of a run. It is the config's own layout, where `exact_record_width`
    is true, false or unset, and an unset setting stays absent. An output layout describes a file
    that was written, so it keeps the explicit `false` of `ExportLayout`."""

    # Unset, true and false are three different settings, so an absent key stays absent.
    exact_record_width: StrictBool | None = None  # type: ignore[assignment]

    @model_serializer(mode="wrap")
    def _omit_unset_width(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if data.get("exact_record_width") is None:
            data.pop("exact_record_width", None)
        return data


class OutputFingerprint(FileFingerprint):
    # Additive to cli-local-1: older manifests have neither key.
    format: Literal["csv", "parquet", "fixed_width"] | None = Field(default=None)
    layout: dict[str, Any] | None = Field(default=None)


class InputFingerprint(OutputFingerprint):
    """An input says its format and layout as an output does. Additive to cli-local-1 too."""


class EvidenceWarning(_Model):
    code: Name
    provider: Name | None
    column: Name | None
    detail: dict[str, StrictStr | StrictInt | StrictFloat | StrictBool | None]


class Timing(_Model):
    strategy_type: Name
    column: Name
    elapsed_ms: Number
    peak_memory_delta_kb: Number | None


class _StrategyRules(SharedRules):
    """The rule of `conditional`, run by the write model and the decoder's read model."""

    @field_validator("conditional", mode="after", check_fields=False)
    @classmethod
    def _conditional_is_said(cls, value: Any) -> Any:
        # Runs only when the key is present, so an explicit null is refused here.
        if value is None:
            raise PydanticCustomError("conditional_value", "conditional is true or false")
        return value


class Strategy(_Model, _StrategyRules):
    table: Name
    column: Name
    strategy: Name
    # Whether the configured rule has a `when`. Additive: absent says "not recorded" and stays
    # absent, so an older record keeps its bytes; it is never given a stored default.
    conditional: StrictBool | None = None


class _BindingRules(SharedRules):
    """The pair rules of the project binding, run by the write model and the decoder's read model."""

    @field_validator("path_base", mode="after", check_fields=False)
    @classmethod
    def _path_base_is_project(cls, value: Any) -> Any:
        # Runs only when the key is present, so an explicit null or another base is refused here.
        if value != "project":
            raise PydanticCustomError("path_base_value", "path_base is project")
        return value

    @model_validator(mode="before")
    @classmethod
    def _binding_pair(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and ("path_base" in data) != ("project_manifest" in data):
            missing = "project_manifest" if "path_base" in data else "path_base"
            detail: InitErrorDetails = {
                "type": PydanticCustomError("binding_pair", "path_base and project_manifest pair"),
                "loc": (missing,),
                "input": None,
            }
            raise ValidationError.from_exception_data(cls.__name__, [detail])
        return data


class EvidencePayload(_Model, _BindingRules):
    # Writers stamp `cli-evidence/v1`; `cli-local-1` is the older tag the kind still reads. The
    # codec holds this field equal to the envelope tag, so a writer cannot stamp the old one.
    schema_version: Literal["cli-evidence/v1", "cli-local-1"]
    producer: Literal["decoy-cli"]
    run_id: Name
    run_timestamp: Name
    cli_version: Name
    engine_version: Name
    pipeline_path: RelPath
    pipeline_fingerprint: Sha256
    input_fingerprints: dict[Name, InputFingerprint]
    output_fingerprints: dict[Name, OutputFingerprint]
    row_counts: dict[Name, Count]
    key_label: Name | None
    warnings: tuple[Name | EvidenceWarning, ...]
    timings: tuple[Timing, ...]
    strategies: tuple[Strategy, ...]
    manifest_hash: Sha256
    # Additive to cli-local-1: written together inside a decoy.yaml project, else absent.
    # Absent must stay absent for the manifest_hash, so these are never given a stored default.
    path_base: Literal["project"] | None = None
    project_manifest: RelPath | None = None
    # Additive to cli-local-1: the pipeline's scan baseline, hashed at run start. Absent when the
    # pipeline names none; a path with a null fingerprint when the file could not be read.
    scan_baseline: FileFingerprint | None = None
    # Additive to cli-local-1: SHA-256 (bare hex, no `sha256:` tag) of the YAML a `.decoy` pipeline
    # compiles to. Absent for a YAML run and for older manifests; never given a stored default.
    compiled_pipeline_fingerprint: Hex64 | None = None


class ColumnRef(_Model):
    table: SafeName
    column: SafeName


class SampleOutput(_Model):
    table: SafeName
    path: PathText
    sha256: Sha256


class SampleRunPayload(_Model):
    """Metadata of one ``--sample N`` run. Sample rows are scratch and never part of a record."""

    sample_size: Annotated[StrictInt, Field(ge=1)]
    root_table: SafeName
    table_rows: dict[SafeName, Count]
    subset_seed_counts: dict[SafeName, Count]
    approximate_columns: tuple[ColumnRef, ...]
    scratch_dir: PathText
    outputs: tuple[SampleOutput, ...]
    ttl_seconds: Annotated[StrictInt, Field(ge=1)]
