"""The subkey label of `email_mask`.

A fixed source that the strategy derives beside value-keyed sources under its own root, so it is a
purpose source (`determinism._purpose`, rule 3). Pattern: HKDF `info` label (RFC 5869 section 3.2,
NIST SP 800-108r1 section 4).
"""

from __future__ import annotations

from decoy_engine.determinism import purpose_source

__all__ = ["KEY_LABEL"]

KEY_LABEL = purpose_source("email_mask/key/v1")
