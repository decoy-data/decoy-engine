"""Masking-side per-draw-site determinism providers (native program, Task 0.3).

The compound source-keyed sites (the FF1 column key, the code_set and
joint_mask two-step keyed selections), the whole-column / per-group / per-row
numpy streams (shuffle, grouped-series walk, windowed date) and the
self-seeded ``mask.formula`` Random. The text-mask span providers stay in
``_draw_site_providers.py`` beside their ``_span_key``. Re-exported from
``_draw_site_providers.py``; see its docstring for the cited methodology.
"""

from __future__ import annotations

import hashlib
import hmac
import random
from collections.abc import Sequence
from typing import Any

import numpy as np

from decoy_engine.determinism import derive, derive_index, purpose_source
from decoy_engine.determinism._group_label import group_label_source
from decoy_engine.execution.native.protocol.providers_base import DrawSiteProvider

# ---------------------------------------------------------------------------
# source_keyed_hmac COMPOUND sites: the draw is a two-step keyed derivation
# (a derive() key, then an HMAC-hex modular selection) or a fixed-label column
# key. A single derive() call cannot express these, so each is its own provider
# that reproduces the EXACT keyed material the shipped transform computes. The
# downstream arithmetic (FF1 rounds for fpe; hole-resolve for code_set) is
# transform semantics, not randomness, and stays with the transform / Task 0.4.
#
# The three byte-constants below are cited from the shipped modules; a drift
# test (test_determinism_protocol.py) asserts each equals the shipped symbol.
# hmac_hex / hole_resolve are reimplemented inline (they are three-line pure
# utilities) rather than imported, to keep this frozen protocol module free of
# a heavy transforms-package import cycle; drift tests pin both to the shipped
# implementations byte-for-byte.
# ---------------------------------------------------------------------------

# transforms/fpe.py (FF1_KEY_LABEL). Task 5.2: retired the Feistel-era
# `b"fpe-key/v1"` label; the drift test now pins this to the FF1 key label.
_FPE_KEY_LABEL = b"ff1-key/v1"
# transforms/code_set.py (_KEYED_SALT).
_CODE_SET_KEYED_SALT = purpose_source("code_set/keyed-access/v1")
# transforms/joint_mask.py:64 (_KEYED_ROW_SOURCE).
_JOINT_MASK_KEYED_ROW_SOURCE = b"joint_mask/keyed_row/v1"
# transforms/joint_mask.py (_NULL_FALLBACK_LABEL, _GEN_ROW_LABEL).
_JOINT_MASK_NULL_FALLBACK_LABEL = b"joint_mask/null_fallback/v1"
_JOINT_MASK_GEN_ROW_LABEL = b"joint_mask/gen_row/v1"


def _hmac_hex(key: bytes, value: Any) -> str | None:
    """HMAC-SHA256(key, str(value)) hex. Mirrors ``internal/crypto.py:hmac_hex``."""
    try:
        if value is None:
            return None
        return hmac.new(
            key, str(value).encode("utf-8", errors="replace"), hashlib.sha256
        ).hexdigest()
    except BaseException:
        del key
        raise


def _hole_resolve(idx: int, position: int | None) -> int:
    """Map an index into ``seq`` minus the hole at ``position`` back to ``seq``.

    Mirrors ``transforms/_codeset_index.py:hole_resolve`` exactly.
    """
    if position is None or idx < position:
        return idx
    return idx + 1


class FpeKeyProvider(DrawSiteProvider):
    """``mask.fpe``: the per-column FF1 KEY (arithmetic deferred to Task 0.4).

    Shipped FPE derives ONE AES-256 key per ``(mask_key, namespace)`` as
    ``derive(mask_key, namespace, FF1_KEY_LABEL)`` (a fixed label, NOT a
    per-value source), then applies NIST SP 800-38G FF1 with a tweak built
    from the column name (``execution/_strategies/_fpe.py``,
    ``transforms/fpe.py``). This provider reproduces the KEY only; the FF1
    arithmetic is the transform's (and Task 0.4's pure-Python reference). The
    key is source-independent, so partitionable.
    """

    draw_site_id = "mask.fpe"

    def column_key(self, mask_key: bytes, namespace: str) -> bytes:
        try:
            return derive(mask_key, namespace, _FPE_KEY_LABEL)
        except BaseException:
            del mask_key
            raise

    def partitioned_draw(self, mask_key: bytes, namespace: str) -> bytes:
        try:
            self.assert_partitionable()
            return self.column_key(mask_key, namespace)
        except BaseException:
            del mask_key
            raise


class CodeSetKeyedSelectProvider(DrawSiteProvider):
    """``mask.code_set`` (mask mode): two-step keyed selection index.

    Shipped mask-mode selection (``transforms/code_set.py:_pick_from_seq``):
    ``hmac_key = derive(mask_key, namespace or "code_set", _KEYED_SALT)``, then
    ``idx = int(hmac_hex(hmac_key, key_value)[:8], 16) % candidate_count``, then
    ``seq[hole_resolve(idx, position)]``. Keyed on the masked key value, so
    partitionable. (Gen mode is a separate ``derive_index(job_seed, ...)`` path;
    the strategy's primary draw is the mask-mode selection reproduced here.)
    """

    draw_site_id = "mask.code_set"

    def hmac_key(self, mask_key: bytes, namespace: str | None) -> bytes:
        try:
            return derive(mask_key, namespace or "code_set", _CODE_SET_KEYED_SALT)
        except BaseException:
            del mask_key
            raise

    def select_index(
        self, mask_key: bytes, namespace: str | None, key_value: str, candidate_count: int
    ) -> int:
        try:
            hex_digest = _hmac_hex(self.hmac_key(mask_key, namespace), key_value)
            if hex_digest is None:
                raise ValueError("hmac_hex returned None for a non-None key_value")
            return int(hex_digest[:8], 16) % candidate_count
        except BaseException:
            del mask_key
            raise

    def resolve_hole(self, idx: int, position: int | None) -> int:
        return _hole_resolve(idx, position)

    def partitioned_draw(
        self, mask_key: bytes, namespace: str | None, key_value: str, candidate_count: int
    ) -> int:
        try:
            self.assert_partitionable()
            return self.select_index(mask_key, namespace, key_value, candidate_count)
        except BaseException:
            del mask_key
            raise


class JointMaskKeyedRowProvider(DrawSiteProvider):
    """``mask.joint_mask_keyed_row``: two-step keyed reference-row index.

    Shipped selection (``reference_tables/_types.py:keyed_row`` via
    ``transforms/joint_mask.py``): ``hmac_key = derive(mask_key, namespace,
    _KEYED_ROW_SOURCE)``, then ``index = int(hmac_hex(hmac_key, key_value)[:8], 16)
    % row_count`` into the id-sorted table. Keyed on the masked key value, so
    partitionable (deterministic WITHIN a table version only; the index shifts if
    ``row_count`` changes).
    """

    draw_site_id = "mask.joint_mask_keyed_row"

    def hmac_key(self, mask_key: bytes, namespace: str) -> bytes:
        try:
            return derive(mask_key, namespace, _JOINT_MASK_KEYED_ROW_SOURCE)
        except BaseException:
            del mask_key
            raise

    def row_index(self, mask_key: bytes, namespace: str, key_value: str, row_count: int) -> int:
        try:
            hex_digest = _hmac_hex(self.hmac_key(mask_key, namespace), key_value)
            if hex_digest is None:
                raise ValueError("hmac_hex returned None for a non-None key_value")
            return int(hex_digest[:8], 16) % row_count
        except BaseException:
            del mask_key
            raise

    def partitioned_draw(
        self, mask_key: bytes, namespace: str, key_value: str, row_count: int
    ) -> int:
        try:
            self.assert_partitionable()
            return self.row_index(mask_key, namespace, key_value, row_count)
        except BaseException:
            del mask_key
            raise


class _JointMaskStreamProvider(DrawSiteProvider):
    """A joint_mask numpy stream seeded under its own ``derive`` source.

    Shipped seed (``transforms/joint_mask.py``): ``default_rng(seed_bytes_to_int(derive(mask_key,
    namespace or "joint_mask", source)[:8]))`` where ``source`` is the stream label then the
    length-prefixed UTF-8 of the table, the reference and the ``\\x1f``-joined target columns.
    The provider reproduces the source bytes; the caller runs ``derive`` and
    ``seed_bytes_to_int(derived[:8])`` itself, so no key is bound here. Whole-column or
    per-null-row stream positions advance one generator, so NON-partitionable.
    """

    label: bytes = b""

    @staticmethod
    def _length_prefixed(text: str) -> bytes:
        raw = text.encode("utf-8")
        return len(raw).to_bytes(4, "big") + raw

    def source(self, table: str, reference: str, columns: Sequence[str]) -> bytes:
        return (
            self.label
            + self._length_prefixed(table)
            + self._length_prefixed(reference)
            + self._length_prefixed("\x1f".join(columns))
        )


class JointMaskNullFallbackProvider(_JointMaskStreamProvider):
    """``mask.joint_mask_null_fallback``: one ``integers(0, row_count)`` per null key, in row order."""

    draw_site_id = "mask.joint_mask_null_fallback"
    label = _JOINT_MASK_NULL_FALLBACK_LABEL


class JointMaskGenRowProvider(_JointMaskStreamProvider):
    """``mask.joint_mask_gen_row``: gen mode's whole-frame ``integers(0, row_count, size=n)``."""

    draw_site_id = "mask.joint_mask_gen_row"
    label = _JOINT_MASK_GEN_ROW_LABEL


# ---------------------------------------------------------------------------
# numpy_pcg64 whole-column streams: NON-partitionable (stream-positional).
# ---------------------------------------------------------------------------


class ShuffleProvider(DrawSiteProvider):
    """``mask.shuffle``: whole-column multiset permutation (numpy PCG64).

    Seed EXACTLY ``int.from_bytes(derive(mask_key, namespace, column.encode())[:8], "big")``,
    then ``np.random.default_rng(seed).permutation(len(non_null))``. Whole-column,
    so NON-partitionable: a partition sees only its slice and cannot reproduce the global order.
    """

    draw_site_id = "mask.shuffle"

    def seed_int(self, mask_key: bytes, namespace: str, column: str) -> int:
        try:
            return int.from_bytes(derive(mask_key, namespace, column.encode("utf-8"))[:8], "big")
        except BaseException:
            del mask_key
            raise

    def permutation(self, mask_key: bytes, namespace: str, column: str, n: int) -> np.ndarray:
        try:
            rng = np.random.default_rng(self.seed_int(mask_key, namespace, column))
            return rng.permutation(n)
        except BaseException:
            del mask_key
            raise


class GroupedSeriesWalkProvider(DrawSiteProvider):
    """``mask.grouped_series_monotone_walk``: per-group sequential stream.

    Per group label ``g``: seed
    ``int.from_bytes(derive(mask_key, namespace, group_label_source(g))[:8], "big")``
    seeds ``default_rng(g_seed)``, advanced per row within the group by
    ``integers(step, max_step + 1)`` and accumulated from ``start``. NON-partitionable:
    splitting a group across partitions loses the running sum.
    """

    draw_site_id = "mask.grouped_series_monotone_walk"

    def group_seed_int(self, mask_key: bytes, namespace: str, group_label: Any) -> int:
        try:
            source = group_label_source(group_label)
            return int.from_bytes(derive(mask_key, namespace, source)[:8], "big")
        except BaseException:
            del mask_key
            raise

    def group_generator(
        self, mask_key: bytes, namespace: str, group_label: Any
    ) -> np.random.Generator:
        try:
            return np.random.default_rng(self.group_seed_int(mask_key, namespace, group_label))
        except BaseException:
            del mask_key
            raise

    def walk(
        self,
        mask_key: bytes,
        namespace: str,
        group_label: Any,
        group_len: int,
        *,
        start: int,
        step: int,
        max_step: int,
    ) -> list[int]:
        """Reproduce one group's monotone walk: ``start`` then cumulative steps."""
        try:
            rng = self.group_generator(mask_key, namespace, group_label)
            out: list[int] = []
            cumulative = start
            for _ in range(group_len):
                out.append(cumulative)
                cumulative += int(rng.integers(step, max_step + 1))
            return out
        except BaseException:
            del mask_key
            raise


class WindowedDateProvider(DrawSiteProvider):
    """``mask.windowed_date``: keyed index draws on ``2 * row + k``.

    For global row ``r`` and draw ``k`` (0, or 1 for the second draw of ``early`` and
    ``late``) the offset is ``min_days + derive_index(mask_key, namespace, source,
    pool_size=span + 1)``, where ``source`` is the length-prefixed signed big-endian encoding of
    ``2 * r + k`` (the same canonical int the pool sampler uses; reproduced inline here, and
    pinned to the shipped helper by a drift test). ``early`` takes the smaller of the two
    offsets, ``late`` the larger. A zero-width window draws nothing. The offset keys on the
    GLOBAL row number only, so any split of the rows reproduces it.
    """

    draw_site_id = "mask.windowed_date"

    def draw_source(self, global_row_index: int, draw: int) -> bytes:
        n = 2 * global_row_index + draw
        body = n.to_bytes((n.bit_length() + 8) // 8, "big", signed=True)
        return len(body).to_bytes(4, "big") + body

    def partitioned_draw(
        self,
        mask_key: bytes,
        namespace: str,
        global_row_index: int,
        *,
        min_days: int,
        max_days: int,
        distribution: str,
    ) -> int:
        """One row's offset from its GLOBAL index: a partition reproduces it unchanged."""
        try:
            self.assert_partitionable()
            span = max_days - min_days
            if span == 0:
                return min_days
            pool_size = span + 1
            draws = [
                min_days
                + derive_index(
                    mask_key,
                    namespace,
                    self.draw_source(global_row_index, k),
                    pool_size=pool_size,
                )
                for k in range(1 if distribution == "uniform" else 2)
            ]
            if len(draws) == 1:
                return draws[0]
            return min(draws) if distribution == "early" else max(draws)
        except BaseException:
            del mask_key
            raise


class MaskFormulaProvider(DrawSiteProvider):
    """``mask.formula``: one ``random.Random`` reseeded before every cell from a per-value key.

    The seed is the big-endian integer of ``derive(mask_key, namespace, canonical_value)`` with
    ``canonical_value`` the ``faker_key_bytes`` of the source value, so a cell depends on the key,
    the namespace and its value only. Partitionable. The engine and this reference share
    ``transforms.formula.value_seeds``.
    """

    draw_site_id = "mask.formula"

    def value_seed(self, mask_key: bytes, namespace: str, canonical_value: bytes) -> int:
        try:
            from decoy_engine.transforms.formula import value_seeds

            return next(value_seeds(mask_key, namespace, [canonical_value]))
        except BaseException:
            del mask_key
            raise

    def rng(self, mask_key: bytes, namespace: str, canonical_value: bytes) -> random.Random:
        try:
            return random.Random(self.value_seed(mask_key, namespace, canonical_value))
        except BaseException:
            del mask_key
            raise

    def partitioned_draw(self, mask_key: bytes, namespace: str, canonical_value: bytes) -> float:
        """The first ``random()`` of the value's Random."""
        try:
            return self.rng(mask_key, namespace, canonical_value).random()
        except BaseException:
            del mask_key
            raise
