"""categorical strategy (engine-v2 S9): remap values onto a category pool.

Re-keyed onto S3/S5 (S9 spec §4 row 8): the replacement set is a pool of
`provider_config["categories"]`; deterministic mode maps each source value to a
category via `derive_index(job_seed, namespace, faker_key_bytes(value),
pool_size=len(categories))` (same source -> same category within a namespace).
Non-deterministic mode is reproducible but NOT source-keyed: the draw for the non-null
row at ordinal `g = ctx.row_offset + local_index` is the positional PRF of `g` under `mask_key`
and the namespace (site code 2, `determinism/_positional_prf.py`), so the same job seed
gives the same output and the output does not depend on the source value (no join
preservation). `g` is the ordinal within the frame this handler receives: the physical row
for a plain whole-frame table, the match ordinal under `when:`, the synthetic-frame
ordinal under FK orphan remapping. Every native route draws the same bytes through the same
PRF. Null positions preserved (a null still consumes its ordinal).

MG-1 S5 extension (2026-06-01): `weights` and `from_profile`.
- ``cfg["weights"]``: list of floats matching ``categories`` (must be
  same length, non-negative, at least one > 0). Normalized + routed
  through a CDF so picks follow the configured distribution. When
  unset, the uniform path (V1 byte identity) is preserved.
- ``cfg["from_profile"]``: True signals that the plan compiler should
  pull (labels, data) from the column's ``FieldStats.distribution``
  and emit them as ``categories + weights`` on the seed. By the time
  the runtime sees the plan, ``from_profile`` is informational and
  the actual ``categories`` + ``weights`` are already set; the
  plan-compile change lives in ``decoy_engine.plan._compile``.

Sprint 13 / coercion-13 S3 (2026-07-03, GATE-1 Q4 sibling of the truncate
fail-closed fix): ``categories = list(cfg.get("categories", []))`` used to
silently iterate the CHARACTERS of a plain-string ``categories`` value
(e.g. a Studio free-text field submitted with no coercion), corrupting
the output to single resampled characters instead of masking with the
intended category set. `run` now raises `StrategyError` when
``categories`` is present and not a list/tuple, with or without ``from_profile``
(a masking rule refuses ``from_profile`` at compile). `check_categorical_categories`
(plan/_checks_categorical.py) rejects the same shape at compile time;
this is the defense-in-depth backstop.

The deterministic + weighted path uses a CDF over a fixed integer
resolution so ``derive_index(..., pool_size=_WEIGHTED_CDF_RES)`` picks
a uniform integer that maps through the CDF to a weighted category.
Same source value + same namespace + same weights => same category.
"""

from __future__ import annotations

import bisect
import math
import sys
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text
from decoy_engine._execution_error import name_repr
from decoy_engine.contracts.value_keyed import (
    category_label_kind,
    category_output_type,
    gated_text_column,
)
from decoy_engine.determinism import derive_index
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._positional_keys import row_positions, rule_bound_namespace
from decoy_engine.generation.pool import derive_positional_indices
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.plan._types import ColumnSeed

# Resolution for the deterministic-weighted CDF. 1_000_000 supports
# weights down to 1e-6 with the precision the CDF rounding allows.
_WEIGHTED_CDF_RES = 1_000_000

_POSITION_DOMAIN_CODE = reasons.runtime.CATEGORICAL_POSITION_OUT_OF_DOMAIN
_POSITIONAL_SITE = "mask.categorical_nondeterministic"


# Exact weight types, decided on `type(w)` alone so a subclass (bool, a float subclass with
# a lying `__float__`) is refused rather than trusted. Integer members are built from C type
# codes because named numpy integer aliases differ by platform.
_EXACT_INT_TYPES: frozenset[type] = frozenset({int} | {np.dtype(c).type for c in "bBhHiIlLqQ"})
_EXACT_FLOAT_TYPES: frozenset[type] = frozenset({float, np.float16, np.float32, np.float64})
_MAX_DOUBLE_RATIO = float.as_integer_ratio(sys.float_info.max)


def _admit_weights(weights: Sequence[Any]) -> list[Any]:
    """The weights unchanged, as a list, once every one is an exact admitted type.

    The single type admission for categorical weights: every route that builds a CDF
    (resident handler, out-of-core group B, native prepared artifact) passes the raw
    configured weights here, never a coerced copy, and `_build_cdf` calls it again."""
    for i, w in enumerate(weights):
        if type(w) not in _EXACT_INT_TYPES and type(w) not in _EXACT_FLOAT_TYPES:
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_WEIGHTS_NONPOSITIVE,
                strategy="categorical",
                message=f"categorical weight at index {i:d} is not a number; cannot normalize.",
            )
    return list(weights)


def _exact_ratios(weights: Sequence[Any]) -> list[tuple[int, int]]:
    """Each weight as an exact `(numerator, power-of-two denominator)`; refusals run as
    whole-vector passes (type, then non-finite) and report the lowest index only."""
    weights = _admit_weights(weights)
    ratios: list[tuple[int, int]] = []
    for i, w in enumerate(weights):
        if type(w) in _EXACT_INT_TYPES:
            ratios.append((int(w), 1))
            continue
        x = float(w)
        if not math.isfinite(x):
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_WEIGHTS_NONPOSITIVE,
                strategy="categorical",
                message=f"categorical weight at index {i:d} is NaN or infinite; cannot normalize.",
            )
        ratios.append(float.as_integer_ratio(x))
    return ratios


def _build_cdf(weights: Sequence[Any]) -> list[int]:
    """Cumulative integer thresholds over ``_WEIGHTED_CDF_RES``: entry i is the exclusive
    upper bound for category i, so ``bisect_right(cdf, x)`` maps a uniform ``x`` in
    ``[0, _WEIGHTED_CDF_RES)`` to its category.

    Exact arithmetic, so the result does not depend on the interpreter's float summation
    (CPython 3.12 made ``sum()`` of floats compensated). Every finite binary64 value is a
    dyadic rational (IEEE 754-2019 section 3.3; ``float.as_integer_ratio``), so scaling to
    the largest power-of-two denominator makes each weight, prefix sum ``C_i`` and total
    ``T`` an exact ``int``. Thresholds are ``(2 * C_i * RES + T) // (2 * T)`` (round half
    up): the integer-frequency normalization of range coding and ANS (Witten, Neal, Cleary
    1987, CACM 30(6); Duda 2013, arXiv:1311.2540).

    Refusals, each a whole-vector pass reporting the lowest index and no weight value:
    not a number, NaN or infinite, negative, total above the largest double or zero, and
    a positive weight whose slot rounds to zero width (QA-3 F9: such a category would
    never be selected)."""
    ratios = _exact_ratios(weights)
    for i, (num, _) in enumerate(ratios):
        if num < 0:
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_WEIGHTS_NEGATIVE,
                strategy="categorical",
                message=f"categorical weight at index {i:d} is negative.",
            )
    denom = max((d for _, d in ratios), default=1)
    scaled = [num * (denom // d) for num, d in ratios]
    total = 0
    for v in scaled:
        total += v
    max_num, max_den = _MAX_DOUBLE_RATIO
    if total * max_den > max_num * denom:
        raise StrategyError(
            code=reasons.runtime.CATEGORICAL_WEIGHTS_NONPOSITIVE,
            strategy="categorical",
            message="categorical weights sum above the largest finite double; cannot normalize.",
        )
    if total == 0:
        raise StrategyError(
            code=reasons.runtime.CATEGORICAL_WEIGHTS_NONPOSITIVE,
            strategy="categorical",
            message="categorical weights sum to 0; cannot normalize.",
        )
    cdf: list[int] = []
    running = 0
    prev_threshold = 0
    for i, v in enumerate(scaled):
        running += v
        threshold = (2 * running * _WEIGHTED_CDF_RES + total) // (2 * total)
        if v > 0 and threshold == prev_threshold:
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_WEIGHT_BELOW_RESOLUTION,
                strategy="categorical",
                message=(
                    f"categorical weight at index {i:d} is below the CDF resolution "
                    f"(1 / {_WEIGHTED_CDF_RES:d} of total). The category would never be "
                    "selected; remove the category or raise its weight."
                ),
            )
        prev_threshold = threshold
        cdf.append(threshold)
    return cdf


def _weighted_pick(categories: Sequence[str], cdf: Sequence[int], bucket: int) -> str:
    """Map a bucket in ``[0, _WEIGHTED_CDF_RES)`` to its category: right bisect, last-category
    clamp. Both modes call this, so a bucket on a threshold picks the same category in each."""
    return categories[min(bisect.bisect_right(cdf, bucket), len(categories) - 1)]


def _categorical_config(cfg: dict[str, Any]) -> tuple[list[Any], list[Any] | None]:
    """Resolve and validate `categories` and `weights`: the one validation both the full-frame
    handler and the out-of-core adapter run, so a bad config refuses the same way on each route.

    The messages carry the shape and the length only, never a category or a weight value."""
    raw_categories = cfg.get("categories")
    is_list = isinstance(raw_categories, (list, tuple))
    if (raw_categories is not None and not is_list) or (
        is_list and raw_categories and category_label_kind(raw_categories) is None
    ):
        # Fail closed (Sprint 13 GATE-1 Q4): a string would iterate as characters and silently
        # corrupt the output; a list of mixed kinds has no one output type. The compile check
        # refuses both first; this is the runtime backstop. Only type names are printed.
        found = (
            "a list of mixed or unsupported label kinds ("
            + ", ".join(sorted({type(v).__name__ for v in raw_categories}))
            + "); use all strings, all integers or all floats"
            if is_list
            else f"a {type(raw_categories).__name__}, not a list; provide categories as a list"
        )
        raise StrategyError(
            code=reasons.runtime.CATEGORICAL_CATEGORIES_NOT_LIST,
            strategy="categorical",
            message=f"categorical categories is {found}.",
        )
    categories = list(cfg.get("categories", []))
    if not categories:
        raise StrategyError(
            code=reasons.runtime.CATEGORICAL_REQUIRES_CATEGORIES,
            strategy="categorical",
            message="categorical strategy provided no categories.",
        )
    weights_raw = cfg.get("weights")
    weights: list[Any] | None = None
    if weights_raw is not None:
        if not isinstance(weights_raw, (list, tuple)) or len(weights_raw) != len(categories):
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_WEIGHTS_SHAPE,
                strategy="categorical",
                message=(
                    "categorical weights must be a list with the same length as categories "
                    f"({len(categories)}); got {type(weights_raw).__name__}"
                    f"{f' len={len(weights_raw)}' if hasattr(weights_raw, '__len__') else ''}."
                ),
            )
        weights = _admit_weights(weights_raw)
    return categories, weights


def _wide_text(series: pd.Series) -> pa.Array | pa.ChunkedArray | None:
    """A finished text column as Arrow with wide offsets, or None when it holds no text.

    The type is read from the values' own storage, never from a pandas dtype name: an Arrow-backed
    column keeps its chunks through Arrow interchange, and Python-backed or object text is built
    as `large_string` with pandas null semantics, so no narrow inference can reject an aggregate
    or a row that the width owner has not yet judged."""
    dtype = series.dtype
    if isinstance(dtype, pd.ArrowDtype):
        return pa.Array.from_pandas(series) if is_text(dtype.pyarrow_dtype) else None
    if isinstance(dtype, pd.StringDtype):
        if dtype.storage in ("pyarrow", "pyarrow_numpy"):
            return pa.Array.from_pandas(series)
        return pa.array(series, type=pa.large_string(), from_pandas=True)
    if pd.api.types.is_object_dtype(dtype):
        return pa.array(series, type=pa.large_string(), from_pandas=True)
    return None


def finalize_gated_text(df: pd.DataFrame, column: str) -> None:
    """Rewrite a gated text categorical's column in place as the `gated_text_column` result,
    stored as an Arrow-backed pandas column, so its pandas dtype and schema metadata are the
    same whichever route finished the gate. A column that holds no text is left as it is.

    The oracle gate calls this through `finalize_gated`, and the unified-slice reconstruction
    calls it after it replays the gate, so the two cannot disagree on the column."""
    wide = _wide_text(df[column])
    if wide is not None:
        df[column] = pd.Series(
            pd.arrays.ArrowExtensionArray(gated_text_column(wide)),
            index=df.index,
            name=column,
        )


def labels_column(picks: list[object], categories: Sequence[Any]) -> Any:
    """`picks` as a column value for the frame, typed from the label kind, never inferred.

    Integer labels become a nullable Int64 so a label past 2**53 beside a null stays exact. A
    column with no label at all (every row null) is built with the label kind's Arrow type, so
    it leaves the frame as that type and not as Arrow `null`. String and float labels with a
    value already infer without loss."""
    if all(v is None for v in picks):
        return pd.array(picks, dtype=pd.ArrowDtype(category_output_type(categories)))
    if category_label_kind(categories) == "int":
        return pd.array(picks, dtype="Int64")
    if category_label_kind(categories) == "float":
        # Typed from the label kind like the all-null build above; a null is NaN.
        built = pa.array(picks, type=category_output_type(categories))
        return built.to_numpy(zero_copy_only=False)
    return picks


def keyed_categorical_picks(
    values: Iterable[Any],
    missing: Sequence[bool] | np.ndarray[Any, Any],
    *,
    key: bytes,
    namespace: str,
    categories: Sequence[Any],
    cdf: Sequence[int] | None,
) -> list[object]:
    """Deterministic picks keyed on each source value: the one keyed draw both routes call.

    `missing` is the caller's own missing mask (pandas `isna()`, or Arrow validity) and has no
    default: a row it marks emits null and draws nothing, so the two routes agree on a valid NaN
    only because each states what it counts as missing. Uniform: `derive_index` over the pool
    (V1 byte identity). Weighted: `derive_index` over `_WEIGHTED_CDF_RES` through `_weighted_pick`."""
    try:
        out: list[object] = []
        for value, is_missing in zip(values, missing, strict=True):
            if is_missing:
                out.append(None)
            elif cdf is None:
                idx = derive_index(
                    key, namespace, faker_key_bytes(value), pool_size=len(categories)
                )
                out.append(categories[idx])
            else:
                bucket = derive_index(
                    key, namespace, faker_key_bytes(value), pool_size=_WEIGHTED_CDF_RES
                )
                out.append(_weighted_pick(categories, cdf, bucket))
        return out
    except BaseException:
        del key
        raise


def _positional_picks(
    ctx: StrategyContext,
    *,
    n: int,
    na_mask: np.ndarray[Any, Any],
    categories: Sequence[str],
    cdf: Sequence[int] | None,
    namespace: str,
) -> list[object]:
    """Non-deterministic picks: one positional-PRF draw per column, keyed on the row number.

    The key is the full-table row number (`row_positions` is its single owner), so a
    `when:`-selected row draws the same as in an ungated run (C8-iii-d). A null row keeps its
    number and emits null."""
    positions = row_positions(
        ctx.row_offset, n, getattr(ctx, "gate_positions", None), code=_POSITION_DOMAIN_CODE
    )
    idx = derive_positional_indices(
        positions,
        root=ctx.mask_key,
        namespace=namespace,
        site=_POSITIONAL_SITE,
        pool_size=len(categories) if cdf is None else _WEIGHTED_CDF_RES,
    )
    out: list[object] = []
    for i in range(n):
        if na_mask[i]:
            out.append(None)
        elif cdf is None:
            out.append(categories[int(idx[i])])
        else:
            out.append(_weighted_pick(categories, cdf, int(idx[i])))
    return out


class CategoricalStrategyHandler:
    """Remap a column onto a fixed category pool (derive_index-keyed)."""

    name: str = "categorical"
    namespace_required: bool = True
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option("categories", "str_list", ("gold", "silver", "bronze"), required=True),
        option("weights", "float_list", (0.5, 0.3, 0.2)),
        option("deterministic", "bool", True, location="column"),
    )
    offer_in_wizard: bool = True

    def finalize_gated(self, df: pd.DataFrame, column: str, plan: ColumnSeed) -> pd.DataFrame:
        """The gate's last word on the column, so the output type is the one
        `category_output_type` names and not the source's, whatever the gate matched.

        When no row holds a value (the gate matched none of the non-null rows, or the source is
        all null) the column is built in the label type. Text labels go through
        `gated_text_column`, the one materializer both routes share: the finished column is
        `string` (as one array or several legal ones) whatever pandas storage holds it and
        whether the gate matched zero, some or all rows."""
        categories, _ = _categorical_config(provider_config_to_dict(plan.provider_config))
        if df[column].isna().all():
            df[column] = labels_column([None] * len(df), categories)
            return df
        if category_label_kind(categories) == "str":
            finalize_gated_text(df, column)
        return df

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        cfg = provider_config_to_dict(plan.provider_config)
        categories, weights = _categorical_config(cfg)

        source = df[column]
        na_mask = source.isna().to_numpy()

        if plan.namespace is None:
            mode = "deterministic" if plan.deterministic else "non-deterministic"
            raise StrategyError(
                code=reasons.runtime.CATEGORICAL_REQUIRES_NAMESPACE,
                strategy="categorical",
                message=f"column {name_repr(column)} uses {mode} categorical but has no namespace.",
            )
        cdf = _build_cdf(weights) if weights is not None else None
        # getattr: handlers are also driven with hand-built contexts that predate this field.
        # Admission accepts only the deterministic subset; a declined column still passes through
        # so the run counts the rows Python masked. No residual-warning phase exists here, so a
        # native return is the whole result.
        seq = getattr(ctx, "seq_native", None)
        if seq is not None:
            tokens = seq.categorical_column(
                ctx,
                df,
                column,
                namespace=plan.namespace,
                mask_key=ctx.mask_key,
                categories=categories,
                cdf=cdf,
            )
            if tokens is not None:
                df[column] = labels_column(tokens, categories)
                return df, []
        if not plan.deterministic:
            picks = _positional_picks(
                ctx,
                n=len(source),
                na_mask=na_mask,
                categories=categories,
                cdf=cdf,
                namespace=rule_bound_namespace(ctx, plan.namespace),
            )
            df[column] = labels_column(picks, categories)
            return df, []
        # Deterministic keys on the canonical source value.
        out = keyed_categorical_picks(
            source,
            na_mask,
            key=ctx.mask_key,
            namespace=plan.namespace,
            categories=categories,
            cdf=cdf,
        )

        df[column] = labels_column(out, categories)
        return df, []
