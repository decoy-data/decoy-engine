"""Strategy handlers for the pandas execution adapter (engine-v2 S9).

`SCALAR_HANDLERS` maps a strategy name to a handler instance. Slice 2a ships the
three no-backend strategies (passthrough, redact, truncate); later slices add
the keyed/backend strategies (faker, hash, date_shift, bucketize, categorical,
shuffle, formula, fpe) re-keyed onto S3's `derive`/`derive_index` + S5's
`PoolSampler`. SP-10 adds `derived` (closed-grammar row-context expression).
SP-08b adds `bucket_perturb` (coarse time-bucket datetime generalization).
SP-10b adds `derived_aggregate` (intra-table scalar aggregate fill).
SP-10c adds `grouped_series` (per-group series), `windowed_date` (bounded date
offset from an anchor column), and `group_key` (HKDF-keyed per-group identifier).
HC-3b adds `top_code` (numeric tail generalization, e.g. HIPAA Safe Harbor age>89).

`strategy_catalog()` is the public, enumerable description of those handlers. Each handler
declares its own catalog facts as class attributes; the function only reads them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from decoy_engine.contracts.strategy_requirements import SHAPE_REQUIREMENTS_BY_STRATEGY
from decoy_engine.execution._adapter import (
    StrategyHandler,
    StrategyInfo,
    StrategyOption,
    StrategyShape,
)
from decoy_engine.execution._strategies._bucket_perturb import BucketPerturbStrategyHandler
from decoy_engine.execution._strategies._bucketize import (
    BucketizeSettings,
    BucketizeStrategyHandler,
    render_exceptional_bucket_labels,
    resolve_bucketize_settings,
)
from decoy_engine.execution._strategies._categorical import (
    CategoricalStrategyHandler,
    finalize_gated_text,
)
from decoy_engine.execution._strategies._code_set import CodeSetHandler
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._strategies._derived import DerivedStrategyHandler
from decoy_engine.execution._strategies._derived_aggregate import DerivedAggregateStrategyHandler
from decoy_engine.execution._strategies._email_mask import EmailMaskStrategyHandler
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.execution._strategies._fpe import FpeStrategyHandler
from decoy_engine.execution._strategies._geo_generalize import GeoGeneralizeHandler
from decoy_engine.execution._strategies._group_key import GroupKeyStrategyHandler
from decoy_engine.execution._strategies._grouped_series import GroupedSeriesStrategyHandler
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._strategies._ip_prefix import IpPrefixStrategyHandler
from decoy_engine.execution._strategies._joint_mask import JointMaskHandler
from decoy_engine.execution._strategies._passthrough import PassthroughHandler
from decoy_engine.execution._strategies._redact import RedactHandler, redact_output_type
from decoy_engine.execution._strategies._shuffle import ShuffleStrategyHandler
from decoy_engine.execution._strategies._text_mask import TextMaskHandler
from decoy_engine.execution._strategies._text_redact import TextRedactHandler, redact_label
from decoy_engine.execution._strategies._tokenize import TokenizeStrategyHandler
from decoy_engine.execution._strategies._top_code import (
    TopCodeSettings,
    TopCodeStrategyHandler,
    render_exceptional_top_code,
    resolve_top_code_settings,
    top_code_warning,
)
from decoy_engine.execution._strategies._truncate import (
    TruncateHandler,
    truncate_params,
    validated_truncate_params,
)
from decoy_engine.execution._strategies._windowed_date import WindowedDateStrategyHandler
from decoy_engine.execution._strategies.nested import NestedStrategyHandler
from decoy_engine.plan.checks import REQUIREMENTS_BY_STRATEGY, StrategyRequirement, requirements_for

SCALAR_HANDLERS: dict[str, StrategyHandler] = {
    handler.name: handler
    for handler in (
        PassthroughHandler(),
        RedactHandler(),
        TruncateHandler(),
        FakerStrategyHandler(),
        HashStrategyHandler(),
        BucketizeStrategyHandler(),
        TopCodeStrategyHandler(),
        ShuffleStrategyHandler(),
        CategoricalStrategyHandler(),
        DateShiftStrategyHandler(),
        FormulaStrategyHandler(),
        FpeStrategyHandler(),
        TextRedactHandler(),
        TextMaskHandler(),
        NestedStrategyHandler(),
        JointMaskHandler(),
        GeoGeneralizeHandler(),
        CodeSetHandler(),
        DerivedStrategyHandler(),
        BucketPerturbStrategyHandler(),
        DerivedAggregateStrategyHandler(),
        GroupedSeriesStrategyHandler(),
        WindowedDateStrategyHandler(),
        GroupKeyStrategyHandler(),
        TokenizeStrategyHandler(),
        EmailMaskStrategyHandler(),
        IpPrefixStrategyHandler(),
    )
}


@dataclass(frozen=True)
class MaskStrategyListing:
    """Read-only facts about one registered handler, as `decoy list strategies` prints them."""

    name: str
    class_name: str
    module: str
    summary: str  # first non-blank docstring line of the handler class, "" when it has none


def describe_mask_strategies() -> list[MaskStrategyListing]:
    """One listing per registered mask strategy, in name order, from the handler registry."""
    out: list[MaskStrategyListing] = []
    for name in sorted(SCALAR_HANDLERS):
        cls = type(SCALAR_HANDLERS[name])
        doc = (cls.__doc__ or "").strip()
        out.append(
            MaskStrategyListing(
                name=name,
                class_name=cls.__name__,
                module=cls.__module__,
                summary=doc.splitlines()[0].strip() if doc else "",
            )
        )
    return out


def list_mask_strategies() -> list[str]:
    """Every registered mask strategy name, sorted."""
    return sorted(SCALAR_HANDLERS)


# Read from each class's own `__dict__`, never by attribute lookup: an inherited default would
# let a new handler satisfy the catalog without anyone deciding its facts.
_CATALOG_FIELDS: dict[str, type | tuple[type, ...]] = {
    "namespace_required": bool,
    "join_safe": bool,
    "wizard_options": tuple,
    "offer_in_wizard": bool,
}


def _catalog_row(handler: StrategyHandler) -> StrategyInfo:
    declared = vars(type(handler))
    for field, expected in _CATALOG_FIELDS.items():
        if field not in declared:
            raise TypeError(f"strategy handler {handler.name!r} does not declare {field!r}")
        if not isinstance(declared[field], expected):
            raise TypeError(f"strategy handler {handler.name!r}: {field!r} has the wrong type")
    options = declared["wizard_options"]
    if not all(isinstance(o, StrategyOption) for o in options):
        raise TypeError(f"strategy handler {handler.name!r}: wizard_options must hold options")
    names = [o.name for o in options]
    if len(set(names)) != len(names):
        raise TypeError(f"strategy handler {handler.name!r}: duplicate option names")
    requirements = requirements_for(handler.name)
    if not all(isinstance(r, StrategyRequirement) for r in requirements):
        raise TypeError(f"strategy handler {handler.name!r}: requirements must be descriptors")
    needs_namespace = any(r.path == ("namespace",) for r in requirements)
    if needs_namespace and not declared["namespace_required"]:
        raise TypeError(
            f"strategy handler {handler.name!r}: requires a namespace it does not declare"
        )
    shaped = SHAPE_REQUIREMENTS_BY_STRATEGY.get(handler.name)
    shape = (
        None
        if shaped is None
        else StrategyShape(
            family=shaped.family,
            declaration=(None if shaped.requirement is None else ".".join(shaped.requirement.path)),
            admitted=tuple(sorted(s.value for s in shaped.admitted)),
        )
    )
    return StrategyInfo(
        name=handler.name,
        namespace_required=declared["namespace_required"],
        join_safe=declared["join_safe"],
        options=options,
        offer_in_wizard=declared["offer_in_wizard"],
        requirements=requirements,
        shape=shape,
    )


def strategy_catalog() -> tuple[StrategyInfo, ...]:
    """One row per scalar strategy handler, sorted by name.

    A registry of descriptors, the shape of argparse and click option metadata and of the
    connector spec catalogs Airbyte and Singer publish: each handler declares what an operator
    may set on it, so a front end can prompt, validate and test from this data instead of
    keeping a parallel table.
    """
    unknown = sorted(set(REQUIREMENTS_BY_STRATEGY) - set(SCALAR_HANDLERS))
    if unknown:
        raise TypeError(f"required settings name unknown strategies: {unknown}")
    return tuple(sorted((_catalog_row(h) for h in SCALAR_HANDLERS.values()), key=lambda r: r.name))


@dataclass(frozen=True)
class OutputDeclaration:
    """What a scalar handler says about the cells it writes: they are the input cells
    (`is_input`), or strings of `string_width` UTF-8 bytes. Neither set means it declares nothing."""

    is_input: bool = False
    string_width: int | None = None


def output_declaration(
    strategy: str | None, provider_config: Sequence[tuple[str, Any]]
) -> OutputDeclaration:
    """The one place the handlers' optional output members (`output_is_input`,
    `output_string_width`) are read; the lifecycle and out-of-core spill estimates both call it."""
    handler = SCALAR_HANDLERS.get(strategy) if strategy is not None else None
    if getattr(handler, "output_is_input", False):
        return OutputDeclaration(is_input=True)
    width_of = getattr(handler, "output_string_width", None)
    width = width_of(provider_config) if callable(width_of) else None
    return OutputDeclaration(string_width=width)


def output_arrow_type(
    strategy: str | None, provider_config: Sequence[tuple[str, Any]], source_type: Any
) -> Any:
    """The Arrow type a handler declares for the cells it writes, or None when it declares none.

    The reader of the `output_arrow_type` member, which every handler that can fail a cell
    declares (sentry: `test_all_failed_type_declared.py`). `_row_errors.repair_all_missing_types`
    types a column whose every cell failed with it, so the column keeps a populated one's type."""
    handler = SCALAR_HANDLERS.get(strategy) if strategy is not None else None
    declare = getattr(handler, "output_arrow_type", None)
    return declare(provider_config, source_type) if callable(declare) else None


__all__ = [
    "SCALAR_HANDLERS",
    "BucketPerturbStrategyHandler",
    "BucketizeSettings",
    "BucketizeStrategyHandler",
    "CategoricalStrategyHandler",
    "CodeSetHandler",
    "DateShiftStrategyHandler",
    "DerivedAggregateStrategyHandler",
    "DerivedStrategyHandler",
    "EmailMaskStrategyHandler",
    "FakerStrategyHandler",
    "FormulaStrategyHandler",
    "FpeStrategyHandler",
    "GeoGeneralizeHandler",
    "GroupKeyStrategyHandler",
    "GroupedSeriesStrategyHandler",
    "HashStrategyHandler",
    "IpPrefixStrategyHandler",
    "JointMaskHandler",
    "NestedStrategyHandler",
    "OutputDeclaration",
    "PassthroughHandler",
    "RedactHandler",
    "ShuffleStrategyHandler",
    "StrategyInfo",
    "StrategyOption",
    "StrategyShape",
    "TextMaskHandler",
    "TextRedactHandler",
    "TokenizeStrategyHandler",
    "TopCodeSettings",
    "TopCodeStrategyHandler",
    "TruncateHandler",
    "WindowedDateStrategyHandler",
    "finalize_gated_text",
    "output_arrow_type",
    "output_declaration",
    "redact_label",
    "redact_output_type",
    "render_exceptional_bucket_labels",
    "render_exceptional_top_code",
    "resolve_bucketize_settings",
    "resolve_top_code_settings",
    "strategy_catalog",
    "top_code_warning",
    "truncate_params",
    "validated_truncate_params",
]
