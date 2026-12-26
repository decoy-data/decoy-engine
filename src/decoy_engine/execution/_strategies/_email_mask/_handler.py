"""The `email_mask` strategy: a keyed local part, the domain or its class kept.

Each non-null cell is written as `token@domain` (`_address` owns what is read and written):

    K = derive(mask_key, namespace, KEY_LABEL || len(keep) || keep)
    token = hex(derive(K, namespace, token_input(NFC(cell))))[:20]

Pattern: HKDF purpose separation (RFC 5869 section 3.2 `info`; NIST SP 800-108r1 section 4 Label
and Context) through the engine's `derive` envelope, the same shape as the `tokenize` subkey.

The handler applies the option, namespace, secret and cell-type rules itself, before it writes a
cell, so a hand-built plan or context is refused like a compiled one. Refusal text is the
registered summary: no cell, column setting or key material is in it.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine.contracts.email_keep import (
    KEEP_CHOICES,
    KEEP_KEY,
    keep_problem,
    keep_value,
)
from decoy_engine.determinism import derive
from decoy_engine.determinism._derive import DeriveContext
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._email_mask._address import (
    masked_address,
    nfc_text,
    token_input,
)
from decoy_engine.execution._strategies._email_mask._label import KEY_LABEL
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.keyprovider import (
    KEY_REQUIRED_GUIDANCE,
    MIN_SECRET_BYTES,
    KeyedStrategyRequiresSecret,
)
from decoy_engine.plan._types import ColumnSeed

__all__ = ["EmailMaskStrategyHandler"]

_TOKEN_HEX_LEN = 20


def _summary(code: str) -> str:
    return reasons.get("runtime", code).summary


def _settings(plan: ColumnSeed) -> tuple[str, str]:
    """`(keep, namespace)`, or the coded refusal of the broken rule."""
    provider_config = provider_config_to_dict(plan.provider_config)
    problem = keep_problem(provider_config)
    if problem == "option_unknown":
        raise StrategyError(
            code=reasons.runtime.EMAIL_MASK_OPTION_UNKNOWN,
            strategy="email_mask",
            message=_summary(reasons.runtime.EMAIL_MASK_OPTION_UNKNOWN),
        )
    if problem is not None:
        raise StrategyError(
            code=reasons.runtime.EMAIL_MASK_KEEP_INVALID,
            strategy="email_mask",
            message=_summary(reasons.runtime.EMAIL_MASK_KEEP_INVALID),
        )
    if plan.namespace is None:
        raise StrategyError(
            code=reasons.runtime.EMAIL_MASK_REQUIRES_NAMESPACE,
            strategy="email_mask",
            message=_summary(reasons.runtime.EMAIL_MASK_REQUIRES_NAMESPACE),
        )
    return keep_value(provider_config), plan.namespace


def _token_context(ctx: StrategyContext, namespace: str, keep: str) -> DeriveContext:
    """The column's token HMAC context under its subkey. The mask key is read inside the derive
    call, so no name in this frame holds its bytes."""
    label = KEY_LABEL + len(keep).to_bytes(4, "big") + keep.encode("ascii")
    return DeriveContext.for_column(derive(ctx.mask_key, namespace, label), namespace)


def _token(keyed: DeriveContext, namespace: str, text: str) -> str:
    plaintext = token_input(text).encode("utf-8", "surrogatepass")
    return keyed.derive_source(namespace, plaintext).hex()[:_TOKEN_HEX_LEN]


class EmailMaskStrategyHandler:
    """Keyed local-part token plus the source domain or its class."""

    name: str = "email_mask"
    namespace_required: bool = True
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option(KEEP_KEY, "str", "domain_class", required=True, choices=KEEP_CHOICES),
    )
    offer_in_wizard: bool = False

    def run(
        self,
        df: Any,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[Any, list[QualityWarning]]:
        keep, namespace = _settings(plan)
        # The run path admits a secret first; this fires when the handler is driven directly.
        if len(ctx.mask_key) < MIN_SECRET_BYTES:
            raise KeyedStrategyRequiresSecret(KEY_REQUIRED_GUIDANCE)
        col = df[column]
        cells, nulls = col.tolist(), col.isna().tolist()
        if all(nulls):
            return df, []
        if not all(null or isinstance(cell, str) for cell, null in zip(cells, nulls, strict=True)):
            raise StrategyError(
                code=reasons.runtime.EMAIL_MASK_REQUIRES_TEXT,
                strategy="email_mask",
                message=_summary(reasons.runtime.EMAIL_MASK_REQUIRES_TEXT),
            )
        keyed = _token_context(ctx, namespace, keep)
        out: list[str | None] = []
        malformed = 0
        for cell, null in zip(cells, nulls, strict=True):
            if null:
                out.append(None)
                continue
            text = nfc_text(cell)
            written, unusable = masked_address(text, keep, _token(keyed, namespace, text))
            out.append(written)
            malformed += unusable
        df[column] = out
        if not malformed:
            return df, []
        warning = QualityWarning(
            code=reasons.warning.EMAIL_MASK_MALFORMED_VALUES,
            provider="email_mask",
            column=column,
            detail={"malformed_count": malformed},
        )
        return df, [warning]
