"""Strategy roots: one key per masking strategy, derived from the mask root.

    root_of(strategy) = HKDF-SHA256(ikm = mask_root, salt = STRATEGY_ROOT_SALT,
                                    info = "mask-strategy/<strategy>/v1", length = 32)

Rule 1. A key is used for one purpose (NIST SP 800-57 Part 1 Rev. 5, section 5.2). A strategy
derives every key, seed and draw from its own root. `hash` is the one strategy on the mask root:
its token is the join key of a namespace.
Rule 2. A root is made from a mask root of 32 bytes or more, for a registered strategy name.
Rule 3. A fixed source that a strategy derives beside value-keyed sources under one root is a
purpose source: it starts with 0xFF 0x10. No UTF-8 text starts with 0xFF (RFC 3629, section 3),
an integer key starts with the four length bytes of its body, a boolean key is one byte below
0x02, and the two tagged key domains start with 0xFF 0x01 and 0xFF 0x02
(`generation.pool._canonicalize`).

Pattern: HKDF-SHA256 key separation by label (NIST SP 800-108r1, section 4: Label and Context;
RFC 5869, section 3.2: `info` binds a derived key to its purpose; cryptography (PyCA)).
The same shape as the key provider's mask root and the positional PRF key: a salt of its own.
"""

from __future__ import annotations

from typing import Final

from decoy_engine.determinism._hkdf import hkdf_sha256

STRATEGY_ROOT_SALT: Final = b"decoy-engine/strategy-root/v1"
MIN_ROOT_BYTES: Final = 32
# Every name a route can hand a key to (the scalar handlers and the two group node kinds), with
# the HKDF info of its root. Each label is written out so the tag census can classify it. A sentry
# holds the names equal to the handler registry.
_STRATEGY_LABELS: Final = {
    "passthrough": "mask-strategy/passthrough/v1",
    "redact": "mask-strategy/redact/v1",
    "truncate": "mask-strategy/truncate/v1",
    "faker": "mask-strategy/faker/v1",
    "hash": "mask-strategy/hash/v1",
    "bucketize": "mask-strategy/bucketize/v1",
    "top_code": "mask-strategy/top_code/v1",
    "shuffle": "mask-strategy/shuffle/v1",
    "categorical": "mask-strategy/categorical/v1",
    "date_shift": "mask-strategy/date_shift/v1",
    "formula": "mask-strategy/formula/v1",
    "fpe": "mask-strategy/fpe/v1",
    "text_redact": "mask-strategy/text_redact/v1",
    "text_mask": "mask-strategy/text_mask/v1",
    "nested": "mask-strategy/nested/v1",
    "joint_mask": "mask-strategy/joint_mask/v1",
    "geo_generalize": "mask-strategy/geo_generalize/v1",
    "code_set": "mask-strategy/code_set/v1",
    "derived": "mask-strategy/derived/v1",
    "bucket_perturb": "mask-strategy/bucket_perturb/v1",
    "derived_aggregate": "mask-strategy/derived_aggregate/v1",
    "grouped_series": "mask-strategy/grouped_series/v1",
    "windowed_date": "mask-strategy/windowed_date/v1",
    "group_key": "mask-strategy/group_key/v1",
    "tokenize": "mask-strategy/tokenize/v1",
    "<composite>": "mask-strategy/composite/v1",
    "<group>": "mask-strategy/group/v1",
}
STRATEGY_NAMES: Final = frozenset(_STRATEGY_LABELS)
# Strategies that derive on the mask root itself. This set only shrinks, so it is written out:
# a new name enters `STRATEGY_NAMES` alone and derives from its own root.
ROOT_STRATEGIES: Final = frozenset(
    {
        "passthrough", "redact", "truncate", "faker", "hash", "bucketize", "top_code",
        "shuffle", "categorical", "date_shift", "formula", "fpe", "text_redact", "text_mask",
        "nested", "joint_mask", "geo_generalize", "code_set", "derived", "bucket_perturb",
        "derived_aggregate", "grouped_series", "windowed_date", "group_key", "tokenize",
        "<composite>", "<group>",
    }
)  # fmt: skip
# The first two bytes of every purpose source. 0xFF 0x01 and 0xFF 0x02 are value domains.
PURPOSE_LEAD: Final = b"\xff\x10"
_LABEL_MAX = 255


def purpose_source(label: str) -> bytes:
    """The derive source of one fixed label inside a strategy root: the lead, then the label."""
    raw = label.encode("ascii")
    if not raw or len(raw) > _LABEL_MAX:
        raise ValueError("a purpose label is 1 to 255 ASCII bytes")
    return PURPOSE_LEAD + raw


def strategy_label(strategy: str) -> str:
    """The HKDF info of one strategy root."""
    label = _STRATEGY_LABELS.get(strategy)
    if label is None:
        raise ValueError("not a registered strategy name")
    return label


def strategy_root(mask_root: bytes, strategy: str) -> bytes:
    """The root `strategy` derives from: its own, or the mask root for a `ROOT_STRATEGIES` name."""
    try:
        label = strategy_label(strategy)
        if len(mask_root) < MIN_ROOT_BYTES:
            raise ValueError("a strategy root needs a mask root of 32 bytes or more")
        if strategy in ROOT_STRATEGIES:
            return mask_root
        return hkdf_sha256(
            ikm=mask_root, salt=STRATEGY_ROOT_SALT, info=label.encode("ascii"), length=32
        )
    except BaseException:
        del mask_root  # a traceback keeps this frame: the root must not be among its locals
        raise
