"""The `ip_prefix` strategy: the network prefix kept, the host replaced under a key.

An address is read as a family and a number (`_address`). Its first `k` bits are written as they
are, and the host part, the remaining `h` bits, is written as the next host of that prefix in a
keyed order (`_host_order`). With `S` the scope bytes of the prefix:

    h >= 20: FF1 under K = derive(mask_key, namespace, KEY_LABEL)
    h <  20: AES block weights under T = derive(mask_key, namespace, TABLE_LABEL || S)

Pattern: HKDF purpose separation (RFC 5869 section 3.2 `info`; NIST SP 800-108r1 section 4 Label
and Context) through the engine's `derive` envelope.

A frame is handled by its distinct addresses, grouped by kept prefix. The handler applies the
option, namespace, secret and cell-type rules itself, before it writes a cell, so a hand-built
plan or context is refused like a compiled one. Refusal text is the code's summary: no cell,
column setting or key material is in it.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine.contracts.ip_keep import (
    KEEP_V4_KEY,
    KEEP_V6_KEY,
    keep_bits,
    keep_problem,
)
from decoy_engine.determinism import derive
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._ip_prefix._address import (
    NOT_AN_ADDRESS,
    Address,
    read_address,
    write_address,
)
from decoy_engine.execution._strategies._ip_prefix._host_order import (
    ff1_next,
    scope_bytes,
    table_next,
    uses_ff1,
)
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.keyprovider import (
    KEY_REQUIRED_GUIDANCE,
    MIN_SECRET_BYTES,
    KeyedStrategyRequiresSecret,
)
from decoy_engine.plan._types import ColumnSeed

__all__ = ["IpPrefixStrategyHandler"]

# Each label is two literals, so the printable name is one the tag census reads
# (`DERIVATION_LABELS`). The leading 0xFF byte is in no UTF-8 text.
KEY_LABEL = b"\xff" + b"ip-prefix-key/v1"
TABLE_LABEL = b"\xff" + b"ip-prefix-table/v1"

_WIDTH = {4: 32, 6: 128}


def _settings(plan: ColumnSeed) -> tuple[dict[int, int], str]:
    """`({family: keep bits}, namespace)`, or the coded refusal of the broken rule."""
    provider_config = provider_config_to_dict(plan.provider_config)
    problem = keep_problem(provider_config)
    if problem == "option_unknown":
        raise StrategyError(code=reasons.runtime.IP_PREFIX_OPTION_UNKNOWN, strategy="ip_prefix")
    if problem is not None:
        raise StrategyError(code=reasons.runtime.IP_PREFIX_KEEP_INVALID, strategy="ip_prefix")
    if plan.namespace is None:
        raise StrategyError(code=reasons.runtime.IP_PREFIX_REQUIRES_NAMESPACE, strategy="ip_prefix")
    v4, v6 = keep_bits(provider_config)
    return {4: v4, 6: v6}, plan.namespace


def _masked(
    addresses: set[Address], keeps: dict[int, int], ctx: StrategyContext, namespace: str
) -> dict[Address, str]:
    """The text written for each address, one kept prefix after another.

    The mask key is read inside each derive call, so no name in this frame holds its bytes.
    """
    prefixes: dict[tuple[int, int], list[Address]] = {}
    for address in addresses:
        bits = _WIDTH[address.family] - keeps[address.family]
        prefixes.setdefault((address.family, address.value >> bits), []).append(address)
    written: dict[Address, str] = {}
    for (family, prefix), members in prefixes.items():
        bits = _WIDTH[family] - keeps[family]
        scope = scope_bytes(family, keeps[family], prefix)
        hosts = [member.value & ((1 << bits) - 1) for member in members]
        if uses_ff1(bits):
            after = ff1_next(derive(ctx.mask_key, namespace, KEY_LABEL), scope, bits, hosts)
        else:
            after = table_next(derive(ctx.mask_key, namespace, TABLE_LABEL + scope), bits, hosts)
        for member, host in zip(members, after, strict=True):
            written[member] = write_address(Address(family, prefix << bits | host))
    return written


class IpPrefixStrategyHandler:
    """Another address of the same family with the same leading bits."""

    name: str = "ip_prefix"
    namespace_required: bool = True
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option(KEEP_V4_KEY, "int", 16, required=True),
        option(KEEP_V6_KEY, "int", 48, required=True),
    )
    offer_in_wizard: bool = False

    def run(
        self,
        df: Any,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[Any, list[QualityWarning]]:
        keeps, namespace = _settings(plan)
        # The run path admits a secret first; this fires when the handler is driven directly.
        if len(ctx.mask_key) < MIN_SECRET_BYTES:
            raise KeyedStrategyRequiresSecret(KEY_REQUIRED_GUIDANCE)
        col = df[column]
        cells, nulls = col.tolist(), col.isna().tolist()
        if all(nulls):
            return df, []
        if not all(null or isinstance(cell, str) for cell, null in zip(cells, nulls, strict=True)):
            raise StrategyError(code=reasons.runtime.IP_PREFIX_REQUIRES_TEXT, strategy="ip_prefix")
        read = {
            cell: read_address(cell) for cell, null in zip(cells, nulls, strict=True) if not null
        }
        addresses = {address for address in read.values() if address is not None}
        written = _masked(addresses, keeps, ctx, namespace)
        out: list[str | None] = []
        malformed = 0
        for cell, null in zip(cells, nulls, strict=True):
            if null:
                out.append(None)
                continue
            address = read[cell]
            out.append(NOT_AN_ADDRESS if address is None else written[address])
            malformed += address is None
        df[column] = out
        if not malformed:
            return df, []
        warning = QualityWarning(
            code=reasons.warning.IP_PREFIX_MALFORMED_VALUES,
            provider="ip_prefix",
            column=column,
            detail={"malformed_count": malformed},
        )
        return df, [warning]
