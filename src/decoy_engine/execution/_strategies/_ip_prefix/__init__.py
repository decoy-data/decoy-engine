"""The `ip_prefix` strategy: the network prefix kept, the host replaced under a key."""

from __future__ import annotations

from decoy_engine.execution._strategies._ip_prefix._handler import IpPrefixStrategyHandler

__all__ = ["IpPrefixStrategyHandler"]
