"""The fixed report texts of `decoy_engine.unmask`, and what its verdicts read from a config.

Every text is fixed: no config value and no cell.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

from decoy_engine.plan.column_access._transform_ops import transform_op_writes
from decoy_engine.plan.column_access._value_origin import (
    ORPHAN_POLICY,
    SEVERAL_PARENT_RULES,
    WHEN_GATE,
    WRITTEN_BY_ANOTHER_RULE,
    WRITTEN_BY_JOINT_MASK,
)

if TYPE_CHECKING:
    import pyarrow as pa

    from decoy_engine.transforms.fpe_options import FpeSettings

_LUHN_CAVEAT = (
    "validate_luhn recomputes the check digit on decrypt; round trip is "
    "byte-exact iff the source was Luhn-valid"
)
_CHECKSUM_CAVEAT = (
    "checksum={scheme} recomputes the check digit on decrypt; round trip is "
    "byte-exact iff the source was valid for the scheme"
)
_FPE_UNVERIFIED_CAVEAT = (
    "UNVERIFIED: FF1 is unauthenticated, so a wrong key yields a plausible-looking "
    "but WRONG plaintext with no signal that it is wrong. This caveat applies "
    "regardless of whether a mask secret was supplied (Task 5.2 P4); there is "
    "no authenticated-reversal mode for FF1 today."
)

# Why a column stays as it is, and what the user can do.
MIXED_DETAIL: Final = {
    WHEN_GATE: (
        "left as it is: a `when:` gate masked some rows only, and the masked data does not say "
        "which. Unmask the rows of the gate on their own, with a config that has no `when:` on "
        "the gated column."
    ),
    ORPHAN_POLICY: (
        "left as it is: an orphan key did not get the rule the other keys got, and the masked "
        "data does not say which rows held one. If the mask run had no orphan keys, set "
        "`orphan_policy: fail` on the relationship in the config you unmask with."
    ),
    WRITTEN_BY_JOINT_MASK: (
        "left as it is: a `joint_mask` group also writes this column, so its values are not "
        "only fpe output. They cannot be recovered."
    ),
    WRITTEN_BY_ANOTHER_RULE: (
        "left as it is: another column's rule also writes this column, so its values are not "
        "only fpe output. They cannot be recovered."
    ),
    SEVERAL_PARENT_RULES: (
        "left as it is: the column references parent keys that were masked with different rules, "
        "and the masked data does not say which parent a row used. Give the parent keys one "
        "`fpe_join_group` before the next mask run to make the column reversible."
    ),
}
VAULT_ALSO: Final = (
    " The column declares vault: true, so the mask run's vault file recovers it too."
)
KEPT_DETAIL: Final = "the run kept this column; it holds its source values"
PARENT_VALUE_NOTE: Final = "It is a foreign key, so it may still hold its parent's masked value."


def fpe_detail(settings: FpeSettings) -> str:
    """The caveats of an fpe reversal. FF1 is unauthenticated, so a wrong key gives plausible but
    wrong text with no signal, with or without a secret: the status is never a plain `reversed`.
    A check digit is recomputed, not stored, so it is exact only for a source that was valid."""
    if settings.checksum is not None:
        return f"{_CHECKSUM_CAVEAT.format(scheme=settings.checksum)} {_FPE_UNVERIFIED_CAVEAT}"
    if settings.validate_luhn:
        return f"{_LUHN_CAVEAT} {_FPE_UNVERIFIED_CAVEAT}"
    return _FPE_UNVERIFIED_CAVEAT


def present_columns(table_cfg: Mapping[str, Any], table: pa.Table) -> list[dict[str, Any]]:
    """The configured columns `table` holds, in config order, then a bare entry per other column."""
    present = set(table.schema.names)
    configured = [c for c in table_cfg.get("columns") or [] if c.get("name") in present]
    others = sorted(present - {c["name"] for c in configured})
    return [*configured, *({"name": column} for column in others)]


def run_can_rewrite(table_cfg: Mapping[str, Any], col_cfg: Mapping[str, Any]) -> bool:
    """Whether something beside a masking rule can have changed the column's values: a transform
    that writes it (or an op whose writes cannot be named), or a declared cast that turns a token
    or an unreadable value into null."""
    if col_cfg.get("sentinel_to_null") or col_cfg.get("error_policy") == "null":
        return True
    for op in table_cfg.get("transforms") or []:
        written = transform_op_writes(op)
        if written is None or col_cfg["name"] in written:
            return True
    return False
