"""Stability tier of every public engine name (compatibility contract 3.6).

A name is frozen, experimental or documented internal. The tier belongs to an object, not to a
name: one object exported from two places has one tier. This module holds the rules; the census
in `tests/sentry/release/_census.py` applies them to every export and fails on a name with no
tier, an object with two, or a marker that disagrees with the registry.

Order of the rules for one export: an explicit `TIER_EXCEPTIONS` row; then identity (an object
`sdk` defines, an object in `EXPERIMENTAL_OBJECTS`, or an object a frozen path already exports);
then the package rule. A public subpackage that contract 3.4 does not name is documented
internal.
"""

from __future__ import annotations

import ast
import functools
import importlib
from collections.abc import Callable
from typing import Final

FROZEN: Final = "frozen"
EXPERIMENTAL: Final = "experimental"
INTERNAL: Final = "internal"
TIERS: Final = (FROZEN, EXPERIMENTAL, INTERNAL)

# A class or function docstring starts with this; a constant's module docstring does.
EXPERIMENTAL_MARKER: Final = "Experimental:"

# Modules whose exports are frozen whole (contract 3.4: `__init__.py` and `sdk.py`). Every other
# public package defaults to INTERNAL, unless one of its objects is also exported by a frozen
# path or carries a FROZEN row in `TIER_EXCEPTIONS`.
PACKAGE_TIERS: Final[dict[str, str]] = {
    "decoy_engine": FROZEN,
    "decoy_engine.sdk": FROZEN,
}

# `(module, name, tier)`: a name that must differ from its package rule. These are the subpackage
# names section 3.4 lists explicitly; each object stays frozen under every import path.
TIER_EXCEPTIONS: Final[tuple[tuple[str, str, str], ...]] = (
    ("decoy_engine.detection", "DetectorRun", FROZEN),
    ("decoy_engine.detection", "ModelRef", FROZEN),
    ("decoy_engine.detection", "NerRate", FROZEN),
    ("decoy_engine.detection", "log_detector_models", FROZEN),
    ("decoy_engine.detection", "log_detector_run", FROZEN),
    ("decoy_engine.detection", "ner_rates", FROZEN),
    ("decoy_engine.plan", "NO_SOURCES", FROZEN),
    ("decoy_engine.plan.checks", "StrategyRequirement", FROZEN),
    ("decoy_engine.profile", "profile_relationships_from_config", FROZEN),
    ("decoy_engine.profiling", "ModelHit", FROZEN),
)

# Everything `sdk.py` defines is experimental, derived by the census: a class or function whose
# `__module__` is this module, and a module-level constant assigned in its source. `ConfigError`
# and `ConnectorError` are `errors` objects that `sdk` re-exports, so they stay frozen.
EXPERIMENTAL_MODULE: Final = "decoy_engine.sdk"

# Experimental objects that live outside `sdk`, by identity: `(defining module, qualified name)`.
# Every export of the object, at the root, in `providers` or elsewhere, takes the tier.
EXPERIMENTAL_OBJECTS: Final[tuple[tuple[str, str], ...]] = (
    ("decoy_engine.contracts.column_shape", "SourceFacts"),
    ("decoy_engine.declared_casting._catalog", "compile_parser"),
    ("decoy_engine.declared_casting._catalog", "validate_format_spec"),
    ("decoy_engine.declared_casting._types", "CastOutcome"),
    ("decoy_engine.internal.faker_setup", "atomic_swap_db_providers"),
    ("decoy_engine.internal.faker_setup", "load_custom_providers"),
    ("decoy_engine.internal.faker_setup", "register_faker_list_provider"),
    ("decoy_engine.internal.faker_setup", "register_faker_provider"),
    ("decoy_engine.internal.faker_setup", "unregister_faker_provider"),
    ("decoy_engine.internal.pandas_compat", "arrow_to_frame"),
    ("decoy_engine.internal.pandas_compat", "arrow_to_frame_pair"),
    ("decoy_engine.internal.pandas_compat", "arrow_to_series"),
    ("decoy_engine.execution.pipeline._plan_run", "explain_pipeline"),
    ("decoy_engine.execution.pipeline._run_tuning", "RunTuning"),
    ("decoy_engine.internal.pandas_compat", "widened_columns"),
    ("decoy_engine.internal.exact_values._read", "table_to_pandas_exact"),
    ("decoy_engine.providers_v2._faker_adapter", "register_faker_provider_v2"),
)

# Public packages (paths under `decoy_engine`) that declare no `__all__`, so export nothing the
# census can classify. The list is exact and counted: a new package without `__all__` fails the
# census until it declares one or is added here with a reason in review.
NO_ALL_PACKAGES: Final[tuple[str, ...]] = (
    "codesets",
    "contracts",
    "detection.name_hints",
    "execution.native.chunked",
    "execution.native.protocol",
    "fileaccess.adapters",
    "internal",
    "reasons.config",
    "reasons.connector",
    "reasons.decoy",
    "reasons.physical",
    "reasons.plan",
    "reasons.platform",
    "reasons.post_scan",
    "reasons.pre_scan",
    "reasons.provider",
    "reasons.quality",
    "reasons.route",
    "reasons.runtime",
    "reasons.safe_output",
    "reasons.subset",
    "reasons.verification",
    "reasons.warning",
)

# A public package that needs an optional extra, keyed by its path under `decoy_engine`: the one
# dependency whose absence the census tolerates. Its declared names are then classified from
# source. Any other import error fails. The key is relative so the string-target sentry, which
# resolves every `decoy_engine.` path, does not need the extra installed.
OPTIONAL_EXTRAS: Final[dict[str, str]] = {"providers_v2.mimesis": "mimesis"}


def package_tier(module: str) -> str:
    """The tier a name exported by `module` gets when no other rule applies."""
    return PACKAGE_TIERS.get(module, INTERNAL)


# The consumer seam (contract 3.6): the censuses of this repo and of the CLI call these two
# functions instead of reading the tables above, so the identity rule exists once.


@functools.cache
def _assigned_constants(source: str) -> frozenset[str]:
    """Names assigned at module level in `source`; empty source is an error, not "none"."""
    out: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign):
            out |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.add(node.target.id)
    if not out:
        # Fail closed: an empty read must not turn every constant non-experimental.
        raise ValueError("no module-level constants found in the experimental module source")
    return frozenset(out)


def _is_constant(obj: object) -> bool:
    return not (isinstance(obj, type) or callable(obj))


def tier_key(name: str, obj: object) -> object:
    """One object has one key; a constant is keyed by its name too, as ints and strings repeat."""
    return (name, id(obj)) if _is_constant(obj) else id(obj)


def is_experimental_export(name: str, obj: object, read_source: Callable[[str], str]) -> bool:
    """True when the export `name` is bound to an object the registry marks experimental.

    A class or function by where it is defined, a constant by its name and object identity.
    `read_source` maps a module name to its source text; the caller owns the file read, as
    `contracts` does no file I/O.
    """
    if _is_constant(obj):
        # Imported here so `contracts` keeps its rule of no execution imports.
        sdk = importlib.import_module(EXPERIMENTAL_MODULE)
        return (
            name in _assigned_constants(read_source(EXPERIMENTAL_MODULE))
            and getattr(sdk, name, None) is obj
        )
    module = getattr(obj, "__module__", None)
    return module == EXPERIMENTAL_MODULE or (module, getattr(obj, "__qualname__", None)) in (
        EXPERIMENTAL_OBJECTS
    )


# Every `"<name>/vN"` string or bytes constant under `src/` is one of four things (contract 3.1,
# 3.3, the declared-casting registries, this table): a frozen format named in contract 3.1, a
# frozen derivation label listed in contract 3.3, a declared-casting format id (the F06 parse and
# output registries, documented in `docs/declared-casting.md`), or an internal tag listed here.
# The rule: a tag that reaches disk, `--json`, a signed or hashed record or a derivation input is
# frozen; a tag that never leaves the process is internal and needs a reason. `tests/sentry/release/test_tag_census.py` holds the four sets disjoint and
# complete, and scans written artifacts for every tag in this table. Tags formatted in the middle
# or built by concatenation are a known limit of the census.
INTERNAL_TAGS: Final[dict[str, tuple[str, str]]] = {
    "decoy-telemetry/v1": (
        "telemetry/_vocab.py",
        "names the closed span vocabulary; no span attribute, file or --json carries it",
    ),
}

# Derivation labels: the tag is an input to a key, a digest or a seed, so changing it changes
# output bytes or a stored digest. Contract 3.3 lists the same set. Value: the owning module.
DERIVATION_LABELS: Final[dict[str, str]] = {
    "canary-span-normalization/v1": "verification/canary/_types.py",
    "code_set/keyed-access/v1": "transforms/code_set.py",
    "decoy-engine/determinism/v1": "determinism/_derive.py",
    "decoy-engine/keyprovider/v1": "keyprovider.py",
    "decoy-engine/positional-prf/v1": "determinism/_positional_prf.py",
    "decoy-engine/protected-quarantine/v1": "declared_casting/_quarantine_local.py",
    "decoy-engine/strategy-root/v1": "determinism/_purpose.py",
    "decoy-probe/v1": "support/_probe.py",
    "decoy-publication-result/v1": "publication/_descriptor.py",
    "decoy-resume-key-check/v1": "internal/crypto.py",
    "decoy-run-params/v1": "run_result/_params.py",
    "decoy-vault-key-check/v1": "internal/crypto.py",
    "decoy.shuffle.unkeyed/v1": "execution/_strategies/_shuffle.py",
    "email_mask/key/v1": "execution/_strategies/_email_mask/_label.py",
    "ip_prefix/key/v1": "execution/_strategies/_ip_prefix/_handler.py",
    "ip_prefix/table/v1": "execution/_strategies/_ip_prefix/_handler.py",
    "faker/one-to-one-order/v1": "generation/pool/_modes/_one_to_one.py",
    "faker/pool-build/v1": "generation/pool/_builder.py",
    "fpe-sub-floor-synthetic/v1": "transforms/_text_mask_synthetic.py",
    "joint_mask/gen_row/v1": "transforms/joint_mask.py",
    "joint_mask/keyed_row/v1": "transforms/joint_mask.py",
    "joint_mask/null_fallback/v1": "transforms/joint_mask.py",
    "mask-strategy/bucket_perturb/v1": "determinism/_purpose.py",
    "mask-strategy/bucketize/v1": "determinism/_purpose.py",
    "mask-strategy/categorical/v1": "determinism/_purpose.py",
    "mask-strategy/code_set/v1": "determinism/_purpose.py",
    "mask-strategy/composite/v1": "determinism/_purpose.py",
    "mask-strategy/date_shift/v1": "determinism/_purpose.py",
    "mask-strategy/derived/v1": "determinism/_purpose.py",
    "mask-strategy/derived_aggregate/v1": "determinism/_purpose.py",
    "mask-strategy/email_mask/v1": "determinism/_purpose.py",
    "mask-strategy/faker/v1": "determinism/_purpose.py",
    "mask-strategy/formula/v1": "determinism/_purpose.py",
    "mask-strategy/fpe/v1": "determinism/_purpose.py",
    "mask-strategy/geo_generalize/v1": "determinism/_purpose.py",
    "mask-strategy/group/v1": "determinism/_purpose.py",
    "mask-strategy/group_key/v1": "determinism/_purpose.py",
    "mask-strategy/grouped_series/v1": "determinism/_purpose.py",
    "mask-strategy/hash/v1": "determinism/_purpose.py",
    "mask-strategy/ip_prefix/v1": "determinism/_purpose.py",
    "mask-strategy/joint_mask/v1": "determinism/_purpose.py",
    "mask-strategy/nested/v1": "determinism/_purpose.py",
    "mask-strategy/passthrough/v1": "determinism/_purpose.py",
    "mask-strategy/redact/v1": "determinism/_purpose.py",
    "mask-strategy/shuffle/v1": "determinism/_purpose.py",
    "mask-strategy/text_mask/v1": "determinism/_purpose.py",
    "mask-strategy/text_redact/v1": "determinism/_purpose.py",
    "mask-strategy/tokenize/v1": "determinism/_purpose.py",
    "mask-strategy/top_code/v1": "determinism/_purpose.py",
    "mask-strategy/truncate/v1": "determinism/_purpose.py",
    "mask-strategy/windowed_date/v1": "determinism/_purpose.py",
    "name_email/v1": "generation/composite/_name_email.py",
    "pinned-plan-fingerprint/v1": "generation/_pinned_plan.py",
    "tokenize-key/v1": "execution/_strategies/_tokenize.py",
}
