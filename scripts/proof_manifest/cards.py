"""Capability cards and invariant checks held beside the proof manifest generator."""

from __future__ import annotations

import ipaddress
import json


def _nested_leaf_replaced_sibling_kept(col, i, o):
    """Each selected leaf is replaced and the untouched sibling is written back as it was."""
    for a, b in zip(i, o, strict=True):
        src, out = json.loads(a[col]), json.loads(b[col])
        if out["note"] != src["note"] or out["name"] == src["name"]:
            return False
    return True


def _network_kept_host_replaced(col, i, o):
    """Each output is another address of the same /16 or /48."""
    for a, b in zip(i, o, strict=True):
        source, out = ipaddress.ip_address(a[col]), ipaddress.ip_address(b[col])
        prefix = 16 if source.version == 4 else 48
        if out == source or out not in ipaddress.ip_network(f"{source}/{prefix}", strict=False):
            return False
    return True


IP_PREFIX_CARD = {
    "strategy_id": "ip_prefix",
    "title": "IP address keeping the network prefix",
    "column": "client_ip",
    "values": ["198.51.100.23", "198.51.200.7", "2001:db8:12:3400::9"],
    "column_cfg": {
        "namespace": "ip",
        "provider_config": {"keep_bits_v4": 16, "keep_bits_v6": 48},
    },
    "invariant": "The first 16 bits of an IPv4 address and 48 of an IPv6 address are kept; the "
    "host is replaced by another host of the same network.",
    "check": _network_kept_host_replaced,
    "namespaces": {"ip": {"declared_by": ["t.client_ip"]}},
}
