"""The subkey label of `email_mask`.

Pattern: HKDF `info` label (RFC 5869 section 3.2, NIST SP 800-108r1 section 4). A key label
starts with a byte that is not valid in UTF-8, so it is distinct from every text input.
"""

from __future__ import annotations

__all__ = ["KEY_LABEL"]

# Two parts, so the printable name is a literal the tag census reads (`DERIVATION_LABELS`).
KEY_LABEL = b"\xff" + b"email-mask-key/v1"
