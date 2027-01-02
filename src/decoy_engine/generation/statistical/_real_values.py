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
from typing import Any, Final, Literal

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, Refusal, config_position, config_refusal
from decoy_engine.generation.statistical._numeric_shape import EXACT_KEY

__all__ = ["puts_real_values_out", "real_values_refusal", "snapshot_kept_value_columns"]

Kept = Literal["labels", "numbers"]
_CARRIERS: Final = ("number", "flag", "text")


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
                "disclosure opt-in), or a fit without `--include-values`, which keeps "
                "the quantile grid only"
            ),
        ),
    )


def snapshot_kept_value_columns(
    snapshot: Mapping[str, Any], dp_verified: Collection[str] = ()
) -> tuple[str, ...]:
    """The columns of a `distribution-snapshot/v1` that keep real source values, in snapshot order:
    labels (`top_values`), numbers (`exact_values`), and every column of a joint table that holds
    cells. A raw fit's quantile grid is interpolated from real values and needs no consent, so it
    is not listed. A redacted fit left none.

    A column is left out for DP only when its name is in `dp_verified`, the columns the compiler
    verified as a DP release, and it records a carrier: the check generation uses. A `dp` block
    that merely stands in the file never leaves a column out, so the list fails toward listing."""
    kept: list[str] = []
    for name, entry in (snapshot.get("columns") or {}).items():
        stats = entry.get("stats") or {}
        carrier = entry.get("carrier") if name in dp_verified else None
        carrier = carrier if carrier in _CARRIERS else None
        put_out = puts_real_values_out(
            entry.get("kind"), stats, dp_verified=carrier is not None, carrier=carrier
        )
        if put_out == "labels" and not stats.get("top_values"):
            put_out = None  # a redacted fit left no label
        if put_out is not None:
            kept.append(name)
    for joint in snapshot.get("joints") or ():
        if joint.get("cells"):
            kept.extend(c for c in joint.get("columns") or () if c not in kept)
    return tuple(kept)
