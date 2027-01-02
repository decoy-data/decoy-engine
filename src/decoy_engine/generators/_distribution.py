"""Distribution-snapshot column samplers, split out of columns.py (F11a).

These methods are a mixin folded into ``ColumnGenerator``. They read
``self.logger`` and are otherwise pure functions of (num_rows, snapshot,
seed). They live here only to keep the generator orchestration module under
the size cap; behavior is byte-identical to the in-class versions.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.contracts.calendar_range import (
    NS_END_DAY_NUMBER,
    NS_FIRST_DAY_NUMBER,
    NS_MAX_NS,
    NS_MIN_NS,
    NS_PER_DAY,
    admit_ns_datetime_snapshot,
)
from decoy_engine.contracts.distribution_sentinels import SENTINELS_KEY
from decoy_engine.generation.statistical import require_numbers_consent
from decoy_engine.generation.statistical._sentinels import (
    refuse_bare_block,
    refuse_bare_declaration,
    refuse_not_datetime,
)
from decoy_engine.generation.statistical.sentinel_draw import (
    open_spans,
    pick_sentinel,
    place_many,
    sentinel_cuts,
)


class _DistributionMixin:
    """Distribution-snapshot samplers for :class:`ColumnGenerator`."""

    def _generate_distribution_column(
        self,
        num_rows: int,
        column_config: dict[str, Any],
        table_name: str,
        reference_data: dict[str, pd.DataFrame],
    ) -> pd.Series:
        """V2 Phase 3 D6: generate rows whose distribution matches a
        source snapshot.

        Consumes a `snapshot` dict whose shape matches what
        `decoy_engine.quality.snapshot.compute_distribution_snapshot`
        emits per column (D1a). Dispatches on `snapshot.kind` so a
        single strategy covers numeric, categorical, and datetime
        source columns; freetext is deferred (V2 scope cut).

        Operator config:

            columns:
              age:
                strategy: distribution
                snapshot:
                  kind: numeric
                  bin_edges: [18, 30, 45, 60, 80]
                  bin_counts: [120, 340, 280, 190, 70]
                  # min / max / mean / std / quantiles are present
                  # in real snapshots but unused by the sampler.

        Determinism follows the same pattern as the other generators:
        per-column seed via `_column_seed`, so same key + same
        snapshot dict -> same output bytes.

        Verification: a column generated from a snapshot should score
        ~1.0 on the D5b `compute_shape_fidelity` against the source's
        snapshot (tests pin this contract).
        """
        column_name = column_config.get("name", "unnamed_column")
        document = column_config.get("snapshot_document")
        if document is not None:
            return self._generate_distribution_fitted_datetime(num_rows, column_config, document)
        snapshot = column_config.get("snapshot")
        if not isinstance(snapshot, dict):
            self.logger.warning(
                f"distribution column '{column_name}' has no snapshot dict; emitting nulls",
            )
            return pd.Series([None] * num_rows)

        kind = str(snapshot.get("kind") or "").lower()
        seed = self._column_ctx(column_name, column_config).base_int("np")

        # D6a: numeric. Numpy RNG for vectorized sampling + bitwise
        # determinism across machines/python versions when the
        # column_seed is stable.
        if kind == "numeric":
            # The sampler reads its fields from `stats` or from the top level, each on its own:
            # a non-null block in either place needs the consent.
            for fields in (snapshot, snapshot.get("stats")):
                require_numbers_consent(
                    column_name,
                    fields or {},
                    allowed=column_config.get("allow_real_categories") is True,
                )
            return self._generate_distribution_numeric(num_rows, snapshot, seed)

        # D6b: categorical. Weighted sampling from the snapshot's
        # top_values head, with a synthetic "<other>" bucket carrying
        # the collapsed tail weight from `other_count`.
        if kind == "categorical":
            return self._generate_distribution_categorical(num_rows, snapshot, seed)

        # D6c: datetime. Weighted year choice from year_bins, then
        # uniform timestamp within that year clipped to [min, max].
        if kind == "datetime":
            if column_config.get("preserve_values"):
                refuse_bare_declaration(str(column_name))
            return self._generate_distribution_datetime(num_rows, snapshot, seed)

        self.logger.warning(
            f"distribution column '{column_name}' has unsupported kind {kind!r}; emitting nulls",
        )
        return pd.Series([None] * num_rows)

    def _generate_distribution_numeric(
        self,
        num_rows: int,
        snapshot: dict[str, Any],
        seed: int,
    ) -> pd.Series:
        """D6a numeric sampler.

        Inverse-CDF sampling on the snapshot's histogram:
          1. Build per-bin probabilities from `bin_counts`.
          2. For each output row, pick a bin index proportional to that.
          3. Within the picked bin, sample uniformly between
             `bin_edges[i]` and `bin_edges[i+1]`.

        Degenerate cases:
          - No bins / empty arrays -> all nulls (logged).
          - Single bin with zero range (lo == hi, the
            constant-column case D1a explicitly handles) -> emit
            the constant value `num_rows` times. No randomness needed.
          - Total bin count zero -> all nulls (snapshot was empty
            on the source; nothing to sample from).

        Returns a Series of Python floats. Integer-valued source
        columns will land as floats; D6 doesn't try to infer int
        vs float from the snapshot (the snapshot doesn't carry a
        dtype hint). A downstream cast op or a `dtype: int` config
        can pin the output dtype if needed; deferred to a D6
        follow-up.
        """
        # D1a snapshot shape: per-column dict has `kind` at top level
        # and the kind-specific fields (bin_edges, bin_counts, min,
        # max, ...) nested under `stats`. Read from `stats` so the
        # snapshot can be passed in verbatim from compute_distribution_snapshot
        # without flattening. Fall back to top-level for callers
        # constructing simplified snapshots in tests / examples.
        stats = snapshot.get("stats") or {}
        bin_edges = stats.get("bin_edges") or snapshot.get("bin_edges") or []
        bin_counts = stats.get("bin_counts") or snapshot.get("bin_counts") or []
        if not bin_edges or not bin_counts:
            self.logger.warning(
                "distribution numeric snapshot missing bin_edges / bin_counts; emitting nulls",
            )
            return pd.Series([None] * num_rows)
        # bin_edges has len(bin_counts) + 1 entries by D1a convention.
        if len(bin_edges) != len(bin_counts) + 1:
            self.logger.warning(
                f"distribution numeric snapshot shape mismatch "
                f"(edges={len(bin_edges)}, counts={len(bin_counts)}); "
                "emitting nulls",
            )
            return pd.Series([None] * num_rows)

        rng = np.random.default_rng(seed)
        edges = np.asarray(bin_edges, dtype=float)
        counts = np.asarray(bin_counts, dtype=float)
        total = float(counts.sum())
        if total <= 0:
            self.logger.warning(
                "distribution numeric snapshot has zero total count; emitting nulls",
            )
            return pd.Series([None] * num_rows)

        # Constant-column case from D1a: lo == hi -> single bin with
        # edges [lo, hi] both equal. Just emit the constant.
        if len(counts) == 1 and edges[0] == edges[1]:
            return pd.Series([float(edges[0])] * num_rows)

        # Normal path: weighted bin choice + uniform within bin.
        probs = counts / total
        chosen_bins = rng.choice(len(counts), size=num_rows, p=probs)
        bin_lo = edges[chosen_bins]
        bin_hi = edges[chosen_bins + 1]
        # rng.uniform(low, high) is half-open [low, high); fine for
        # sampling - the snapshot's upper bound was inclusive of the
        # source max but np.histogram's right-most bin is closed, so
        # a tiny chance of sampling exactly at the open boundary is
        # not a real distribution loss.
        values = rng.uniform(bin_lo, bin_hi)
        return pd.Series(values)

    def _generate_distribution_categorical(
        self,
        num_rows: int,
        snapshot: dict[str, Any],
        seed: int,
    ) -> pd.Series:
        """D6b categorical sampler.

        Weighted sampling from the snapshot's `top_values` head. The
        tail values (everything past `top_k` distinct values at
        snapshot time) collapse into a single `other_count` weight in
        D1a's snapshot shape. We re-introduce that mass as a synthetic
        `<other>` bucket so the value-frequency distribution shape
        scores well on D5b without inventing fake category names.

        Snapshot shape (per D1a):

          stats:
            top_values:
              - {value: "Texas", count: 4200}
              - {value: "California", count: 3900}
              ...
            other_count: 850   # mass collapsed from tail

        Operators who want literal-only output (no `<other>`
        placeholder) can drop the placeholder downstream or set
        `other_label` on the config; see below.

        Determinism: per-column seed feeds numpy default_rng.
        rng.choice with explicit p= is bitwise stable across runs.

        Degenerate cases:
          - missing / empty top_values + zero other_count -> all nulls
          - non-dict top_values entry -> skipped (defensive)
          - zero total weight (top_values present but counts all 0) ->
            all nulls
        """
        # D1a snapshot shape: top_values + other_count nested under
        # `stats`. Fall back to top-level for simplified inline test
        # snapshots (matches D6a's two-layer read).
        stats = snapshot.get("stats") or {}
        top_values = stats.get("top_values") or snapshot.get("top_values") or []
        other_count = stats.get("other_count")
        if other_count is None:
            other_count = snapshot.get("other_count", 0)

        # Allow operator override of the tail placeholder. Default
        # picked to be visibly synthetic so it doesn't collide with
        # real category values; an empty string also works if the
        # downstream consumer prefers to filter.
        other_label = snapshot.get("other_label", "<other>")

        # Normalize the head into (value, weight) tuples. Skip malformed
        # entries silently rather than failing the whole column on a
        # single bad row in the snapshot.
        pairs: list[tuple[str, float]] = []
        for entry in top_values:
            if not isinstance(entry, dict):
                continue
            val = entry.get("value")
            cnt = entry.get("count", 0)
            if val is None:
                continue
            try:
                w = float(cnt)
            except (TypeError, ValueError):
                continue
            if w <= 0:
                continue
            pairs.append((str(val), w))

        # Synthetic tail bucket. Only add when there's actual collapsed
        # mass; emitting a 0-weight `<other>` would pollute the value
        # vocabulary for no benefit.
        try:
            tail_weight = float(other_count)
        except (TypeError, ValueError):
            tail_weight = 0.0
        if tail_weight > 0:
            pairs.append((other_label, tail_weight))

        if not pairs:
            self.logger.warning(
                "distribution categorical snapshot has no usable top_values "
                "or other_count; emitting nulls",
            )
            return pd.Series([None] * num_rows)

        values = [v for v, _ in pairs]
        weights = np.asarray([w for _, w in pairs], dtype=float)
        total = float(weights.sum())
        if total <= 0:
            self.logger.warning(
                "distribution categorical snapshot has zero total weight; emitting nulls",
            )
            return pd.Series([None] * num_rows)

        rng = np.random.default_rng(seed)
        probs = weights / total
        # rng.choice on a Python list of strings preserves dtype well
        # (object dtype Series); numpy's str-dtype default would
        # truncate to the longest seen string and break downstream
        # mask/compare ops that expect open-ended strings.
        chosen_idx = rng.choice(len(values), size=num_rows, p=probs)
        out = [values[i] for i in chosen_idx]
        return pd.Series(out, dtype=object)

    def _generate_distribution_datetime(
        self,
        num_rows: int,
        snapshot: dict[str, Any],
        seed: int,
    ) -> pd.Series:
        """D6c datetime sampler.

        Two-step inverse-CDF on D1a's datetime snapshot shape:
          1. Pick a year via weighted choice from `year_bins`
             (each entry is `{year, count}`).
          2. Sample a uniform timestamp within that year, clipped to
             [snapshot.min, snapshot.max] so a partial source year
             (data starts 2020-06-01) doesn't generate January 2020
             timestamps.

        Snapshot shape (per D1a `_datetime_stats`):

          stats:
            min: "2020-06-01T00:00:00"
            max: "2024-03-15T18:30:00"
            year_bins:
              - {year: 2020, count: 1200}
              - {year: 2021, count: 2100}
              ...

        Determinism: numpy default_rng seeded from the per-column
        seed; year choice + within-year uniform are both vectorized.
        Output dtype is pandas datetime64[ns] (matches how the source
        snapshot is keyed).

        Degenerate cases:
          - missing year_bins / empty -> nulls + warning
          - missing min or max -> nulls + warning (can't bound the
            uniform draw safely)
          - zero total bin count -> nulls
          - all bins in a single year that equals the only year in
            min/max -> uniform across [min, max] (the chosen year
            collapses to the full span)
        """
        stats = snapshot.get("stats") or {}
        if SENTINELS_KEY in stats:
            refuse_bare_block("distribution")
        year_bins = stats.get("year_bins") or snapshot.get("year_bins") or []
        min_iso = stats.get("min") or snapshot.get("min")
        max_iso = stats.get("max") or snapshot.get("max")

        if not year_bins:
            self.logger.warning(
                "distribution datetime snapshot missing year_bins; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")
        if not min_iso or not max_iso:
            self.logger.warning(
                "distribution datetime snapshot missing min/max; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")

        # Build year -> weight, filter malformed entries.
        years: list[int] = []
        weights_list: list[float] = []
        for entry in year_bins:
            if not isinstance(entry, dict):
                continue
            y = entry.get("year")
            c = entry.get("count", 0)
            try:
                yi = int(y)
                wi = float(c)
            except (TypeError, ValueError):
                continue
            if wi <= 0:
                continue
            years.append(yi)
            weights_list.append(wi)

        try:
            admitted = admit_ns_datetime_snapshot(min_iso, max_iso, years)
        except ValueError:
            # The bounds are source data values, so they stay out of the log.
            self.logger.warning(
                "distribution datetime snapshot has an unparseable min/max; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")
        ts_min_ns, ts_max_ns = admitted.min_ns, admitted.max_ns
        if ts_max_ns < ts_min_ns:
            self.logger.warning(
                "distribution datetime snapshot has max < min; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")
        if not years:
            self.logger.warning(
                "distribution datetime snapshot has no usable year_bins; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")

        weights = np.asarray(weights_list, dtype=float)
        total = float(weights.sum())
        if total <= 0:
            self.logger.warning(
                "distribution datetime snapshot has zero total year count; emitting nulls",
            )
            return pd.Series([pd.NaT] * num_rows, dtype="datetime64[ns]")

        rng = np.random.default_rng(seed)
        probs = weights / total
        chosen_idx = rng.choice(len(years), size=num_rows, p=probs)

        # Each row's window is its year clipped to the snapshot's min and max. The year edges are
        # whole-day numbers clipped to the nanosecond domain before they become integers of
        # nanoseconds, so the first and last partial years of the domain need no out-of-range date.
        years_arr = np.asarray([years[i] for i in chosen_idx], dtype=np.int64)
        starts = np.asarray([f"{y:04d}-01-01" for y in years_arr], dtype="datetime64[D]")
        ends = np.asarray([f"{y + 1:04d}-01-01" for y in years_arr], dtype="datetime64[D]")
        start_days = np.clip(starts.astype(np.int64), NS_FIRST_DAY_NUMBER, NS_END_DAY_NUMBER)
        end_days = np.clip(ends.astype(np.int64), NS_FIRST_DAY_NUMBER, NS_END_DAY_NUMBER)
        # A year that reaches past an end of the domain takes that end's exact limit, so the
        # partial days at 1677-09-21 and 2262-04-11 stay reachable. Clipped days never overflow.
        start_ns = np.where(start_days <= NS_FIRST_DAY_NUMBER, NS_MIN_NS, start_days * NS_PER_DAY)
        end_ns = np.where(end_days >= NS_END_DAY_NUMBER, NS_MAX_NS, end_days * NS_PER_DAY)
        lo_ns = np.maximum(start_ns, ts_min_ns)
        hi_ns = np.minimum(end_ns, ts_max_ns)
        # A clipped window can be inverted when the chosen year sits entirely outside
        # [min, max] (a snapshot integrity bug): clamp to the window start so a plausible value
        # is emitted rather than nulls or an out-of-range draw.
        bad = hi_ns <= lo_ns
        if bad.any():
            hi_ns = np.where(bad, lo_ns, hi_ns)
        rand_floats = rng.random(size=num_rows)
        offsets = (rand_floats * (hi_ns - lo_ns)).astype(np.int64)
        sample_ns = lo_ns + offsets
        return pd.Series(pd.to_datetime(sample_ns, unit="ns"))

    def _fitted_ordinary_ns(
        self,
        num_rows: int,
        spec: Any,
        seed: int,
        declared: np.ndarray[Any, Any],
    ) -> np.ndarray[Any, Any]:
        """Ordinary rows of a fitted column: pick a stored bucket by weight, place on its open spans.

        The bucket is chosen once; a declared day only shortens its span, so no weight moves to
        another bucket. A bucket's window is its first to its last nanosecond, within the fitted
        bounds, and its end is inclusive.
        """
        buckets = [b for b in spec.datetime_buckets or () if b.count > 0]
        rng = np.random.default_rng(seed)
        weights = np.asarray([float(b.count) for b in buckets])
        chosen = rng.choice(len(buckets), size=num_rows, p=weights / weights.sum())
        u = rng.random(size=num_rows)
        low = admit_ns_datetime_snapshot(str(spec.stats["min"]), str(spec.stats["max"]), ())
        out = np.empty(num_rows, dtype=np.int64)
        for at, bucket in enumerate(buckets):
            rows = chosen == at
            if not rows.any():
                continue
            first = _year_start_ns(bucket.start_year)
            last = _year_start_ns(bucket.end_year + 1) - 1
            window = (max(first, low.min_ns), min(last, low.max_ns))
            spans = open_spans(window[0], window[1], declared.tolist(), NS_PER_DAY)
            out[rows] = place_many(u[rows], spans)
        return out

    def _generate_distribution_fitted_datetime(
        self, num_rows: int, column_config: dict[str, Any], document: dict[str, Any]
    ) -> pd.Series:
        """A datetime column drawn from a whole fit document, with its declared sentinel days.

        The document, the source column and `preserve_values` go through the same loader the
        statistical generator uses, so both generators hold one validated spec. A declared day is
        drawn at its observed rate (`count / non_null_count`); every other row comes from the
        ordinary bins, placed on the open spans of their year. Declared days that pandas cannot
        hold (9999-12-31) come back as Python datetimes in an object column.
        """
        from decoy_engine.generation.statistical import load_spec
        from decoy_engine.generation.statistical._degenerate import check_degenerate
        from decoy_engine.generation.statistical._sample import _null_rate

        name = column_config.get("name", "unnamed_column")
        spec_cfg = {
            "name": name,
            "source_column": column_config.get("source_column", name),
            "preserve_values": column_config.get("preserve_values"),
            "null_probability": column_config.get("null_probability"),
        }
        spec = load_spec(spec_cfg, snapshot=document)
        check_degenerate(spec)
        if spec.kind not in ("datetime", "empty"):
            refuse_not_datetime(str(name))
        seed = self._column_ctx(str(name), column_config).base_int("np")
        sentinels = spec.sentinels or ()
        cuts = sentinel_cuts(sentinels, spec.non_null_count or 1)
        buckets = spec.datetime_buckets or ()
        ordinary = any(b.count > 0 for b in buckets)
        declared = np.asarray(
            sorted(s.day.toordinal() - date(1970, 1, 1).toordinal() for s in sentinels),
            dtype=np.int64,
        )
        if ordinary:
            # Its own stream: a `null_probability` override restarts `default_rng(seed)` for its mask.
            sampler_seed = int(np.random.default_rng([seed, 3]).integers(2**62))
            base = pd.Series(
                pd.to_datetime(
                    self._fitted_ordinary_ns(num_rows, spec, sampler_seed, declared), unit="ns"
                )
            )
            values: list[Any] = list(base)
        else:
            values = [None] * num_rows
        if cuts:
            draws = np.random.default_rng([seed, 1]).random(num_rows)
            for i, u in enumerate(draws):
                day = pick_sentinel(float(u), cuts)
                if day is not None:
                    values[i] = datetime(day.year, day.month, day.day)
        rate = _null_rate(spec.cell_format)
        if rate > 0:
            for i, u in enumerate(np.random.default_rng([seed, 2]).random(num_rows)):
                if u < rate:
                    values[i] = None
        if all(_inside_ns_range(s.day) for s in sentinels):
            return pd.Series(pd.to_datetime(values), dtype="datetime64[ns]")
        return pd.Series(values, dtype=object)


def _year_start_ns(year: int) -> int:
    """Nanoseconds at January 1 of `year`, held to the nanosecond domain's two ends."""
    day = int(np.datetime64(f"{year:04d}-01-01", "D").astype(np.int64))
    if day <= NS_FIRST_DAY_NUMBER:
        return NS_MIN_NS
    if day >= NS_END_DAY_NUMBER:
        return NS_MAX_NS + 1
    return day * NS_PER_DAY


def _inside_ns_range(day: date) -> bool:
    return NS_FIRST_DAY_NUMBER <= day.toordinal() - date(1970, 1, 1).toordinal() < NS_END_DAY_NUMBER
