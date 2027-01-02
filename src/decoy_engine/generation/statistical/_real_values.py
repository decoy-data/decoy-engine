"""Does generating a statistical column put stored real source values out of the snapshot?

One owner for both kinds of value. A categorical column samples the labels in `top_values`; a
numeric column with an `exact_values` block samples the observed numbers, each held by at least K
rows. Either needs `allow_real_categories: true` on the column, unless the compiler verified the
snapshot as a DP release whose carrier the DP path reads instead (which ignores `exact_values`).
A quantile grid is interpolated, so it carries no consent. `load_spec` refuses by this answer and
`snapshot_kept_value_columns` reports by it, so the two cannot differ.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, Literal

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, Refusal, config_position, config_refusal
from decoy_engine.contracts.distribution_sentinels import SENTINELS_KEY
from decoy_engine.generation.statistical._numeric_shape import EXACT_KEY
from decoy_engine.generation.statistical._spec_refusals import is_known_carrier

__all__ = [
    "normalised_stats",
    "puts_real_values_out",
    "real_values_refusal",
    "snapshot_kept_value_columns",
]

Kept = Literal["labels", "numbers"]


def normalised_stats(raw: Any) -> dict[str, Any] | None:
    """The column's `stats` as one plain dict (absent means empty), or None for any other shape.
    Consent and sampling both read this dict, so they cannot see different numbers."""
    if raw is None:
        return {}
    return dict(raw) if isinstance(raw, Mapping) else None


def puts_real_values_out(
    kind: Any, col_stats: Mapping[str, Any], *, dp_verified: bool, carrier: str | None
) -> Kept | None:
    """`"labels"` or `"numbers"` when generating the column emits stored source values, else None.
    `carrier` is the DP carrier the compiler accepted: a DP column never reads `exact_values`."""
    if kind == "categorical":
        return None if dp_verified else "labels"
    if kind == "numeric" and carrier is None and col_stats.get(EXACT_KEY) is not None:
        return "numbers"
    return None


def real_values_refusal(
    name: Any,
    kind: Any,
    col_stats: Mapping[str, Any],
    *,
    dp_verified: bool,
    carrier: str | None,
    allowed: bool,
) -> tuple[Any, Refusal] | None:
    """`(code, refusal)` for a column that puts real values out without `allow_real_categories`."""
    put_out = puts_real_values_out(kind, col_stats, dp_verified=dp_verified, carrier=carrier)
    if put_out is None or allowed:
        return None
    at = config_position("statistical", Name(name), "allow_real_categories")
    if put_out == "labels":
        return (
            reasons.plan.STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED,
            config_refusal(
                at,
                Problem.NOT_ALLOWED,
                hint=(
                    "The snapshot's top_values contain REAL source values; emitting "
                    "them requires `allow_real_categories: true` on the column "
                    "(explicit disclosure opt-in), unless the compiler has verified "
                    "this snapshot as an OpenDP-certified DP release"
                ),
            ),
        )
    return (
        reasons.plan.STATISTICAL_REAL_NUMBERS_NOT_ALLOWED,
        config_refusal(
            at,
            Problem.NOT_ALLOWED,
            hint=(
                "The snapshot's exact_values hold REAL source numbers; sampling them "
                "requires `allow_real_categories: true` on the column (explicit "
                "disclosure opt-in). Add it, or choose another generator type"
            ),
        ),
    )


def require_numbers_consent(name: Any, col_stats: Mapping[str, Any], *, allowed: bool) -> None:
    """Refuse a fitted number column that holds `exact_values` when the column did not opt in.
    For a generator that takes a column entry without going through `load_spec`."""
    from decoy_engine._error_base import raise_bare
    from decoy_engine.generation.statistical._spec import _refuse

    refusal = real_values_refusal(
        name,
        "numeric",
        normalised_stats(col_stats) or {},
        dp_verified=False,
        carrier=None,
        allowed=allowed,
    )
    if refusal is not None:
        raise_bare(_refuse(*refusal))


def snapshot_kept_value_columns(
    snapshot: Mapping[str, Any], dp_verified: Collection[str] | str = ()
) -> tuple[str, ...]:
    """The columns of a `distribution-snapshot/v1` that keep real source values, in the order of
    `snapshot["columns"]`: labels (`top_values`), numbers (`exact_values`), observed sentinel
    dates, and every column of a joint table that holds cells. A quantile grid is interpolated
    and needs no consent, so it is not listed. A plain fit can keep exact numbers for a column that
    was not flagged (at most 30 distinct values, each on at least 10 rows); what counts is whether
    the column holds a non-null `exact_values` block.

    A column is left out for DP only when its name is in `dp_verified`, the columns the compiler
    verified as a DP release (a bare string counts as one name), and it records a carrier: the
    check generation uses. A `dp` block that merely stands in the file never leaves a column
    out, so the list fails toward listing."""
    verified = {dp_verified} if isinstance(dp_verified, str) else set(dp_verified)
    columns = snapshot.get("columns") or {}
    joint_names = dict.fromkeys(
        c
        for joint in snapshot.get("joints") or ()
        if joint.get("cells")
        for c in joint.get("columns") or ()
    )
    kept = [
        name
        for name, entry in columns.items()
        if name in joint_names or _keeps_values(entry, dp=name in verified)
    ]
    return tuple(kept) + tuple(n for n in joint_names if n not in columns)


def _keeps_values(entry: Mapping[str, Any], *, dp: bool) -> bool:
    stats = normalised_stats(entry.get("stats")) or {}
    carrier = entry.get("carrier") if dp else None
    carrier = carrier if is_known_carrier(carrier) else None
    put_out = puts_real_values_out(
        entry.get("kind"), stats, dp_verified=carrier is not None, carrier=carrier
    )
    if put_out == "labels" and not stats.get("top_values"):
        return False  # a redacted fit left no label
    if put_out is not None:
        return True
    sentinels = stats.get(SENTINELS_KEY)
    return entry.get("kind") == "datetime" and any(
        isinstance(s, Mapping) and (s.get("count") or 0) > 0
        for s in (sentinels if isinstance(sentinels, list) else ())
    )
