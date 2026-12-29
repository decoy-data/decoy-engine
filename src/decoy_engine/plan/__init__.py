"""Plan module: compile pipeline config + profile into a versioned plan artifact.

Public API:

    from decoy_engine.plan import (
        Plan,
        PlanCompileError,
        S1_STUB_REGISTRY,
        compile_plan,
        plan_from_yaml,
        plan_to_yaml,
    )

`pipeline_config_hash(config)` is the compiler's semantic config hash (``Plan.pipeline_config_hash``),
exported under a public name: it ignores ``sources`` and ``targets`` and key order, so a caller can
fingerprint a config the same way the plan does.

`compile_plan(config, profile, *, decoy_engine_version)` is the keystone
S1 deliverable. Given a parsed pipeline config dict and a Profile (from
`decoy_engine.profile`), it runs five compile-time checks and produces
a frozen `Plan` dataclass. The plan is YAML-serializable; same input
produces byte-identical output (the S1 determinism contract).

S1 ships the plumbing plus five foundational checks. S2-S9 add per-module
rules. See the [compile-check ownership table] in
docs/v2/sprints/engine-v2/sprint-01-profile-plan-and-fixtures.md for the
canonical sprint-by-sprint map.

Source patterns: Plan shape draws from SQL compiler IR + dbt's manifest
model (immutable artifact, byte-stable serialization, audit-trail-first).
PlanCompileError follows clang-style error rendering: code + path +
human-readable message. Determinism contract mirrors PERF.BASE.2.
"""

from __future__ import annotations

from decoy_engine.contracts.column_shape import NO_SOURCES, SourceFacts

# Bound before `_compile`: the transforms import `refusal_error` from this package while it
# initializes, and `_compile` loads them.
from decoy_engine.plan._errors import PlanCompileError, refusal_error  # isort: skip

from decoy_engine.plan._compile import _hash_config as pipeline_config_hash
from decoy_engine.plan._compile import compile_plan, run_config_only_checks
from decoy_engine.plan._seed import job_seed_for_config
from decoy_engine.plan._serialize import plan_from_yaml, plan_to_yaml
from decoy_engine.plan._types import (
    ColumnSeed,
    DpVerification,
    GenerationPlan,
    GroupSeed,
    NamespaceBinding,
    OrderingNode,
    PinnedSnapshot,
    PinnedStatisticalSpec,
    Plan,
    PlanCompileResult,
    PlanRelationship,
    PlanRelationshipEnd,
    SeedEnvelope,
    TableSeed,
)
from decoy_engine.plan.checks._ner_models import run_ner_models
from decoy_engine.plan.checks._relationship_keys import NamespaceTypeSplit, namespace_type_splits

__all__ = [
    "NO_SOURCES",
    "ColumnSeed",
    "DpVerification",
    "GenerationPlan",
    "GroupSeed",
    "NamespaceBinding",
    "NamespaceTypeSplit",
    "OrderingNode",
    "PinnedSnapshot",
    "PinnedStatisticalSpec",
    "Plan",
    "PlanCompileError",
    "PlanCompileResult",
    "PlanRelationship",
    "PlanRelationshipEnd",
    "SeedEnvelope",
    "SourceFacts",
    "TableSeed",
    "compile_plan",
    "job_seed_for_config",
    "namespace_type_splits",
    "pipeline_config_hash",
    "plan_from_yaml",
    "plan_to_yaml",
    "refusal_error",
    "run_config_only_checks",
    "run_ner_models",
]
