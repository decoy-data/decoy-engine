"""The prepared, validated categorical mapping shared by admission and execution.

Deterministic categorical needs two resolved inputs that never change within a run:
the string categories and, for the weighted variant, the integer CDF the oracle's
`_build_cdf` produces. `prepare_categorical` validates the config and builds both in
one place, so the native config gate (`categorical_config_rejection`), the chunked
output-type rule and the per-chunk kernel call all read the same artifact and cannot
disagree on what is admissible or what the weights resolve to. The chunked entry
builds it once per run and hands it to every chunk; nothing here runs per chunk.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine.contracts.category_weights import weights_shape_problem
from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._categorical import _admit_weights, _build_cdf
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode as Decline


@dataclass(frozen=True)
class PreparedCategorical:
    categories: tuple[str, ...]
    # None selects the uniform path; otherwise the oracle's `_build_cdf` output.
    cdf: tuple[int, ...] | None
    # The seeded non-deterministic variant: keyed by global row position, not source value.
    positional: bool = False


def prepare_categorical(
    name: str,
    *,
    deterministic: bool,
    namespace: str | None,
    provider_config: Mapping[str, Any],
) -> tuple[PreparedCategorical | None, Decline | None]:
    """`(artifact, None)` when the column can run on the native operator, else
    `(None, decline_code)`. The legacy reason string is `categorical_reason(code, name)`.

    The native operator admits ONLY the deterministic, namespaced, STRING-category
    variant. A non-deterministic categorical is position-keyed, which this
    source-keyed operator does not implement, so it declines here rather than silently
    running the always-deterministic native operator. Non-string categories decline
    (the oracle's data-dependent output type for them is not this operator's to reproduce). A
    weighted config whose CDF the oracle's `_build_cdf` would reject (nonpositive
    total, a below-resolution weight) declines too, so the table routes to the
    oracle, which raises the identical error instead of a native-side failure the
    oracle would not produce.
    """
    if not deterministic:
        return None, Decline.CATEGORICAL_NOT_DETERMINISTIC
    if not namespace:
        return None, Decline.CATEGORICAL_REQUIRES_NAMESPACE
    categories = provider_config.get("categories")
    if not isinstance(categories, (list, tuple)) or not categories:
        return None, Decline.CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST
    if not all(isinstance(c, str) for c in categories):
        return None, Decline.CATEGORICAL_CATEGORIES_NOT_ALL_STRING
    weights = provider_config.get("weights")
    cdf: tuple[int, ...] | None = None
    if weights is not None:
        if weights_shape_problem(weights, categories) is not None:
            return None, Decline.CATEGORICAL_WEIGHTS_SHAPE
        try:
            admitted = _admit_weights(weights)
        except StrategyError:
            return None, Decline.CATEGORICAL_WEIGHTS_NOT_NUMERIC
        if any(w < 0 for w in admitted):
            return None, Decline.CATEGORICAL_WEIGHTS_NEGATIVE
        try:
            cdf = tuple(_build_cdf(admitted))
        except StrategyError:
            return None, Decline.CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF
    return PreparedCategorical(tuple(categories), cdf), None


def categorical_reason(code: Decline, name: str) -> str:
    """The legacy reason string for a categorical decline: the code, a colon and the column."""
    return f"{code.value}:{name}"


def prepare_positional_categorical(
    name: str, *, namespace: str | None, provider_config: Mapping[str, Any]
) -> tuple[PreparedCategorical | None, Decline | None]:
    """Stage A of chunked admission for the SEEDED non-deterministic variant, from config
    alone: namespace, explicit all-string categories (no `from_profile`) and a CDF the
    oracle's `_build_cdf` can build. The compat veto, the static route decision, the
    evidence planner and `prepare_chunked_categoricals` all read this one verdict, so a
    config that fails it is refused at the veto and never reaches the oracle route.

    The validation is `prepare_categorical`'s own (called as the deterministic variant,
    which only affects its determinism gate) plus the two things its callers never needed:
    `from_profile`, and non-finite weights: the CDF arithmetic never validates them, so a
    NaN, an infinity or an overflowing sum escapes `_build_cdf` as a bare ValueError (or
    OverflowError), which is caught here and declined like any other unbuildable CDF."""
    if provider_config.get("from_profile"):
        return None, Decline.CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE
    try:
        artifact, code = prepare_categorical(
            name, deterministic=True, namespace=namespace, provider_config=provider_config
        )
    except (ValueError, OverflowError):
        return None, Decline.CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF
    if artifact is None:
        return None, code
    return PreparedCategorical(artifact.categories, artifact.cdf, positional=True), None


def source_is_string(schema: pa.Schema, name: str) -> bool:
    """Stage B: the compiled index kernel's admitted categorical source is exactly `string`."""
    return bool(name in schema.names and schema.field(name).type == pa.string())


def prepare_chunked_categoricals(
    col_seed_by_name: Mapping[str, Any], first_schema: pa.Schema
) -> dict[str, PreparedCategorical]:
    """The prepared artifact for every categorical column that is native-admissible:
    config-admissible (stage A) AND a `string` first-chunk source (stage B). This is the
    one predicate the string output-type pin and the native chunk call both consume, so a
    column is pinned exactly when the native operator could run it, on either chunked leg.
    A non-deterministic column is admitted only as the positional variant."""
    prepared: dict[str, PreparedCategorical] = {}
    for name, seed in col_seed_by_name.items():
        if seed.strategy != "categorical" or not source_is_string(first_schema, name):
            continue
        cfg = provider_config_to_dict(seed.provider_config)
        if seed.deterministic:
            artifact, _reason = prepare_categorical(
                name, deterministic=True, namespace=seed.namespace, provider_config=cfg
            )
        else:
            artifact, _reason = prepare_positional_categorical(
                name, namespace=seed.namespace, provider_config=cfg
            )
        if artifact is not None:
            prepared[name] = artifact
    return prepared
