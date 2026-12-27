"""email_mask DrawSite and provider-primitive data siblings.

The catalogue entry and its primitive association are spliced into ``DRAW_SITES`` and
``_SOURCE_KEYED_PRIMITIVE`` from here, appended last so no existing entry or digest moves.
"""

from __future__ import annotations

from decoy_engine.execution.native._draw_site_types import _V6, DrawSite

EMAIL_MASK_DRAW_SITES: tuple[DrawSite, ...] = (
    DrawSite(
        draw_site_id="mask.email_mask",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_email_mask/_handler.py::_token",
        entropy_root="mask_key",
        seed_derivation=(
            "derive(K, namespace, token_input(nfc_normalize(cell))); K = derive(email_mask_root, "
            "namespace, purpose_source('email_mask/key/v1') || len(keep) || keep)"
        ),
        api_operation="determinism.derive -> HMAC-SHA256 digest hex",
        call_shape="derive(...).hex()[:20] + '@' + kept domain or class domain  # per value",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null/NaN rows emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+keep",
        provider_version=f"{_V6}; email_mask strategy root (2026-12-27)",
        notes=(
            "The token input is the local part as written and the domain in ASCII lower case, "
            "or the whole cell when it has no usable domain. The domain part of the output "
            "takes no draw. email_mask has no native operator, so this site is catalogued for "
            "totality and audit. Key: the email_mask strategy root of the mask key."
        ),
    ),
)

EMAIL_MASK_PRIMITIVE: dict[str, str] = {"mask.email_mask": "derive"}
