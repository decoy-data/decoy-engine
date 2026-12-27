"""ip_prefix DrawSite and provider-primitive data siblings.

The catalogue entry and its primitive association are spliced into ``DRAW_SITES`` and
``_SOURCE_KEYED_PRIMITIVE`` from here, appended last so no existing entry or digest moves.
"""

from __future__ import annotations

from decoy_engine.execution.native._draw_site_types import _V6, DrawSite

IP_PREFIX_DRAW_SITES: tuple[DrawSite, ...] = (
    DrawSite(
        draw_site_id="mask.ip_prefix",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_ip_prefix/_handler.py::_masked",
        entropy_root="mask_key",
        seed_derivation=(
            "K = derive(ip_prefix_root, namespace, purpose_source('ip_prefix/key/v1')) for a host "
            "part of 20 bits or more; T = derive(ip_prefix_root, namespace, "
            "purpose_source('ip_prefix/table/v1') || S) below"
        ),
        api_operation="determinism.derive -> FF1 key, or AES-256 block weight key",
        call_shape="ff1_next(K, S, h, hosts) | table_next(T, h, hosts)  # per kept prefix",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null/NaN rows emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+keep_bits",
        provider_version=f"{_V6}; ip_prefix strategy root (2026-12-27)",
        notes=(
            "S is the family, the keep length and the kept prefix. The output of an address is a "
            "function of the address, so it does not depend on the other rows. ip_prefix has no "
            "native operator, so this site is catalogued for totality and audit. Key: the "
            "ip_prefix strategy root of the mask key."
        ),
    ),
)

IP_PREFIX_PRIMITIVE: dict[str, str] = {"mask.ip_prefix": "derive"}
