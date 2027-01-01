"""Strict Pydantic adapter for the V2 pipeline-config dict.

PipelineConfig is the choke-point: every caller (the `decoy plan` CLI,
the platform job runner, future SDK consumers) validates the parsed
YAML through `PipelineConfig.model_validate(...).model_dump()` before
handing the dict to `compile_plan` or `profile_source`. The engine
functions stay `config: dict`-typed per S1 spec; the adapter is what
guarantees the dict is well-formed.

Per the ratified six axes (advisory 2026-05-27):
- Strict validation (extra="forbid" at every level).
- Closed-Literal pins on `orphan_policy` (preserve | remap | warn | fail)
  and source/target `format` (csv | parquet; `FileSource.format` additionally
  allows `fixed_width` per S4, engine-finish-open-ended program).
- Single pipeline per file (no `pipelines: [...]` top-level).
- `SourceDescriptor` AND `TargetDescriptor` discriminated unions support
  `file` + `s3` + `gcs` variants in V1 (S14-CLOUD-SRC-S3GCS +
  S15-CLOUD-TGT-S3GCS, 2026-05-30). SFTP rides S18; DB rides V2.1.
- Inline declarations only (no separate `pools:` or top-level
  `namespaces:` registry blocks; planner builds those from column-level
  declarations).
- No V1 YAML compatibility (`nodes` / `edges` / graph-mode rejected by
  extra="forbid").

Source patterns: shape draws from dbt's manifest.json (strict schema
validation at the package boundary) and the Pydantic 2 discriminated-
union pattern (https://docs.pydantic.dev/latest/concepts/unions/#discriminated-unions).

`override_sources(config, sources=...)` is the job-time API the platform
runner uses to swap the source binding without rewriting the rest of
the pipeline (per advisory axis 2: source is a job-time parameter; the
pipeline ships a default binding for CLI / dev workflows, the runner
ships the real binding).
"""

from __future__ import annotations

from decoy_engine._config_text import refused_table
from decoy_engine.config._delivery import DeliveryConfig, refuse_unreleased_delivery
from decoy_engine.config._entry_names import refuse_config_names
from decoy_engine.config._errors import PipelineConfigError
from decoy_engine.config._fixed_width import FixedWidthColumn, FixedWidthLayout
from decoy_engine.config._generate_option_catalog import (
    GenerateTypeOptions,
    generate_option_catalog,
)
from decoy_engine.config._generate_options import (
    refuse_unlisted_generate_families,
    same_batch_option,
)
from decoy_engine.config._generate_relational import (
    GenerateInputRef,
    aggregate_problems,
    aggregate_via_target,
    is_exact_sequence_key,
    is_per_parent_aggregate,
    is_self_reference,
    iter_generate_input_refs,
    parent_key_problem,
    parent_lookup_problems,
    per_parent_bounds,
    per_parent_problems,
    reference_root,
    self_reference_problems,
)
from decoy_engine.config._generate_type_checks import (
    categorical_arrow_type,
    categorical_categories,
    constant_arrow_type,
    generated_arrow_type,
    parametric_arrow_type,
    parse_output_type,
    refuse_fixed_width_output_types,
)
from decoy_engine.config._generate_unique import (
    UNIQUE_FAKER_ATTEMPTS,
    declares_unique,
    distinct_categories,
    value_key,
)
from decoy_engine.config._global_settings import DpGenerateSettings, GlobalSettings
from decoy_engine.config._namespaces import (
    NAMESPACE_PLACEHOLDER_PREFIX,
    NamespaceConfig,
    engine_namespace,
    refuse_namespace_placeholder,
)
from decoy_engine.config._override import override_sources
from decoy_engine.config._parse import (
    parse_delivery_config,
    parse_pipeline_config,
    parse_relationship_config,
    pre_scan_hash_input,
    with_stamped_mask_tables,
)
from decoy_engine.config._pipeline import CONFIG_ROOT_KEYS, PipelineConfig
from decoy_engine.config._post_scan import (
    NO_SINK_KIND,
    Dismissal,
    PostScanConfig,
    dismissal_matches,
    post_scan_dismissals,
    post_scan_distribution_tolerance,
    post_scan_gate_applies,
    post_scan_integrity_requested,
    post_scan_model_setting,
    post_scan_ner_findings,
    post_scan_output_readable,
    post_scan_resident_reason,
    post_scan_sink_kind,
    post_scan_sink_refusal,
    written_keys_admitted,
)
from decoy_engine.config._pre_scan import (
    PreScanConfig,
    pre_scan_requested,
)
from decoy_engine.config._relationships import (
    OrphanPolicyLiteral,
    RelationshipConfig,
    RelationshipEnd,
    relationship_shape_error,
)
from decoy_engine.config._scan_baseline import OnDrift, ScanBaselineConfig
from decoy_engine.config._sources import (
    FILE_SOURCE_PATH_FIELDS,
    SOURCE_LOCATOR_FIELDS,
    SOURCE_PATH_FIELDS,
    FileSource,
    GCSSource,
    S3Source,
    SourceDescriptor,
)
from decoy_engine.config._subset import (
    SubsetBudgetConfig,
    SubsetConfig,
    SubsetPredicateConfig,
    SubsetSeedConfig,
)
from decoy_engine.config._tables import (
    GENERATE_TYPES,
    ColumnConfig,
    GenerateColumnConfig,
    TableConfig,
    classify_table_kinds,
    declared_column_places,
    generate_columns_of,
)
from decoy_engine.config._targets import (
    FileTarget,
    GCSTarget,
    S3Target,
    TargetDescriptor,
    duplicate_target_groups,
)
from decoy_engine.config._transforms import (
    DERIVED_ORIGIN,
    SOURCE_ORIGIN,
    DedupeOp,
    DeriveOp,
    DropColumnOp,
    FilterOp,
    LimitOp,
    SortOp,
    TransformOp,
    final_bindings,
    parse_ops,
    typed_source_columns,
)

__all__ = [
    "CONFIG_ROOT_KEYS",
    "DERIVED_ORIGIN",
    "FILE_SOURCE_PATH_FIELDS",
    "GENERATE_TYPES",
    "NAMESPACE_PLACEHOLDER_PREFIX",
    "NO_SINK_KIND",
    "SOURCE_LOCATOR_FIELDS",
    "SOURCE_ORIGIN",
    "SOURCE_PATH_FIELDS",
    "UNIQUE_FAKER_ATTEMPTS",
    "ColumnConfig",
    "DedupeOp",
    "DeliveryConfig",
    "DeriveOp",
    "Dismissal",
    "DpGenerateSettings",
    "DropColumnOp",
    "FileSource",
    "FileTarget",
    "FilterOp",
    "FixedWidthColumn",
    "FixedWidthLayout",
    "GCSSource",
    "GCSTarget",
    "GenerateColumnConfig",
    "GenerateInputRef",
    "GenerateTypeOptions",
    "GlobalSettings",
    "LimitOp",
    "NamespaceConfig",
    "OnDrift",
    "OrphanPolicyLiteral",
    "PipelineConfig",
    "PipelineConfigError",
    "PostScanConfig",
    "PreScanConfig",
    "RelationshipConfig",
    "RelationshipEnd",
    "S3Source",
    "S3Target",
    "ScanBaselineConfig",
    "SortOp",
    "SourceDescriptor",
    "SubsetBudgetConfig",
    "SubsetConfig",
    "SubsetPredicateConfig",
    "SubsetSeedConfig",
    "TableConfig",
    "TargetDescriptor",
    "TransformOp",
    "aggregate_problems",
    "aggregate_via_target",
    "categorical_arrow_type",
    "categorical_categories",
    "classify_table_kinds",
    "constant_arrow_type",
    "declared_column_places",
    "declares_unique",
    "dismissal_matches",
    "distinct_categories",
    "duplicate_target_groups",
    "engine_namespace",
    "final_bindings",
    "generate_columns_of",
    "generate_option_catalog",
    "generated_arrow_type",
    "is_exact_sequence_key",
    "is_per_parent_aggregate",
    "is_self_reference",
    "iter_generate_input_refs",
    "override_sources",
    "parametric_arrow_type",
    "parent_key_problem",
    "parent_lookup_problems",
    "parse_delivery_config",
    "parse_ops",
    "parse_output_type",
    "parse_pipeline_config",
    "parse_relationship_config",
    "per_parent_bounds",
    "per_parent_problems",
    "post_scan_dismissals",
    "post_scan_distribution_tolerance",
    "post_scan_gate_applies",
    "post_scan_integrity_requested",
    "post_scan_model_setting",
    "post_scan_ner_findings",
    "post_scan_output_readable",
    "post_scan_resident_reason",
    "post_scan_sink_kind",
    "post_scan_sink_refusal",
    "pre_scan_hash_input",
    "pre_scan_requested",
    "reference_root",
    "refuse_config_names",
    "refuse_fixed_width_output_types",
    "refuse_namespace_placeholder",
    "refuse_unlisted_generate_families",
    "refuse_unreleased_delivery",
    "refused_table",
    "relationship_shape_error",
    "same_batch_option",
    "self_reference_problems",
    "typed_source_columns",
    "value_key",
    "with_stamped_mask_tables",
    "written_keys_admitted",
]
