"""GP2: generation-local pool bridge for scalar Faker ``faker_type`` columns.

Generation's per-row ``faker`` path (``synthesize.py::_faker``) pays a fresh
``Faker.seed_instance`` + provider call on every row (~9-18k rows/s). Masking
already solved this shape by POOLING: build a bounded ``ValuePool`` once,
select from it vectorized. This module ports that pattern to generation.

It is deliberately NOT the V2 ``PoolBuilder``/``ProviderRegistry`` machinery
masking's ``faker`` strategy uses: that seam expects a registered V2 semantic
provider name (``person_email``, ``company_name``, ...), and generation's raw
``faker_type`` values (``first_name``, ``city``, ``pyint``, ...) are not
registered there. Instead, for a closed allowlist of exact-semantic scalar
types, this builds the pool directly from the SAME reflection surface
``_faker``'s per-row path already resolves through
(``decoy_engine.internal.faker_setup``), then wraps the result into a
``ValuePool`` and reuses the shared ``PoolSampler`` (REUSE mode only --
generation is full-frame, not chunked, so there is no per-row source value to
key a deterministic ``derive_index`` draw on; see finding R2 in the S6
plan).

Determinism (spec B): both the pool build and the selection
draw are keyed off the SAME per-column ``GenDeriveContext`` root
(``strategy_config_fingerprint``-derived, so identity-scoped per column) via
two disjoint HMAC label domains, ``"faker_pool_build"`` and
``"faker_pool_selection"``. Build seeds a FRESH ``make_faker(locale)``
instance once (mirrors ``providers_v2/_faker_adapter.py:224``); selection
seeds ``PoolSampler``'s non-deterministic ``numpy.random.default_rng`` path.
Neither seed can be recovered from the other, and two pooled columns with
different config never collapse onto one selection stream (their
fingerprints, and therefore their roots, differ).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, ClassVar

import numpy as np
import pyarrow as pa
from faker import VERSION as _FAKER_VERSION
from faker import Faker

from decoy_engine.determinism import seed_bytes_to_int
from decoy_engine.generation.pool import (
    DEFAULT_POOL_SIZE,
    KEY_OPT_OUT_TYPES,
    POOL_ELIGIBLE_LOCALE_PAIRS,
    pool_take,
)
from decoy_engine.generation.pool._cardinality import CardinalityMode
from decoy_engine.generation.pool._cased import cased_provider
from decoy_engine.generation.pool._sampler import PoolSampler
from decoy_engine.generation.pool._value_pool import ValuePool, _freeze_array
from decoy_engine.generators.derivation import (  # noqa: F401  (the families are re-exported)
    POOL_BUILD_FAMILY,
    POOL_SELECTION_FAMILY,
    TABLE_KEY,
    GenDeriveContext,
)
from decoy_engine.generators.derivation import pool_seeds as _pool_seeds
from decoy_engine.internal.faker_locale import requested_locale
from decoy_engine.internal.faker_setup import make_faker, resolve_pool_provider

# Spec C, confirmed: an IMMUTABLE closed allowlist, not
# "reflection exists => poolable". Exact-semantic, non-key, non-structured
# scalar payload types only. Everything else -- the ~190-type long tail, any
# potential unique-key type (email, uuid*, ssn, phone_number, user_name,
# url/domain_name/hostname, street_address/postcode, ean/isbn/upc, ...) --
# stays on the per-row path in `_faker`. A new type is NEVER added here by
# inference; it needs its own determinism proof.
# The type a faker column takes when it names none; every generation route reads this one value.
DEFAULT_FAKER_TYPE = "word"

POOL_ELIGIBLE_FAKER_TYPES: frozenset[str] = frozenset(
    {
        "first_name",
        "last_name",
        "name",
        "prefix",
        "suffix",
        "city",
        "state",
        "country",
        "job",
        "company",
    }
)

# The locale-pair allowlist (type certified only in the locales the harness ran) is generated
# into `pool/_eligible.py` by `scripts/faker-determinism/write_eligible.py`; it is re-exported
# here for the existing callers. A new pair is NEVER added by inference.

# Plan correction (2026-09-17): the original 1000 came from the GP1 parallelism
# spike's crossover, which is the wrong number here -- pool build cost is
# dominated by the fixed ~10k-call pool_size (DEFAULT_POOL_SIZE), not by n, so
# pooling a column between roughly 1k and 25k-30k rows actually ran SLOWER than
# the per-row loop (measured: n=1000 pooled ~1.8k rows/s vs per-row ~9.2k rows/s;
# crossover observed around n~25k-30k). 50000 sits safely past that measured
# crossover with margin, so no row count regresses. This is a conservative
# placeholder, not the true optimum: a GP1 probe run on the reference host should
# refine it back down toward the real crossover.
N_THRESHOLD = 50_000

# GenDeriveContext.family_bytes labels (spec B). Frozen wire
# format: changing either string reseeds every pooled column that ships
# today, which is a SEED_PROTOCOL_VERSION-worthy break, not a casual rename.


def pool_size_for(rows: int) -> int:
    """Values the pool of a `rows`-row column holds: a small table never builds 10,000.

    The one place the size is decided. The pool build, the budget reservation and the preflight
    all read it, so the charge matches what is built.
    """
    return min(rows, DEFAULT_POOL_SIZE)


def pool_in_build_order(rows: int) -> bool:
    """Whether the column is the pool itself, in build order, rather than picks from it.

    A table no longer than its pool needs no draws: every built value appears once.
    """
    return rows <= DEFAULT_POOL_SIZE


def pool_opted_out(
    col: Mapping[str, Any], *, table: str, key_columns: frozenset[tuple[str, str]]
) -> bool:
    """Whether a column opted out of pooling: the one reader of the column's `pooled` key.

    Only an explicit `pooled: false` opts out; absent, null and `true` leave admission to
    `pool_eligible`. `unique: true` also opts out: a pool holds about 10,000 values and draws
    from them with replacement, so it cannot promise distinct values. So does a column that
    other columns join on (`key_columns`, from `key_column_set`) when its type is one of
    `KEY_OPT_OUT_TYPES`: a pooled key repeats values, which a parent key must not. Legacy-ten and
    original certified-pair types keep pooling as keys. Every admission site passes this as
    `opted_out`, so a further opt-out reason is added here once.
    """
    if col.get("pooled") is False or col.get("unique") is True:
        return True
    faker_type = col.get("faker_type", DEFAULT_FAKER_TYPE)
    return (table, col.get("name")) in key_columns and faker_type in KEY_OPT_OUT_TYPES


def pool_eligible(faker_type: str, requested_locale: Any, n: int, *, opted_out: bool) -> bool:
    """Cheap, instance-independent gate: should `_faker` attempt pooling?

    This is NOT the full eligibility decision -- it doesn't know yet whether
    `faker_type` is custom-overridden or available for the effective locale.
    That check has to happen against the actual pool-build Faker instance
    under one lock acquisition (`resolve_pool_provider`, spec
    C), which `build_and_sample` does. `pooled: true` never overrides this
    gate: an ineligible `faker_type` or a below-threshold `n` stays per-row
    regardless of what the column sets (spec: AUTO + opt-out
    ONLY, no forced-on knob).

    Locale-aware (faker-widening ADDITION slice): `POOL_ELIGIBLE_FAKER_TYPES`
    is still the legacy global allowlist -- one of those 10 types pools in
    ANY locale, exactly as before this slice, and is never locale-checked.
    A type from `POOL_ELIGIBLE_LOCALE_PAIRS` pools only in its own certified
    locale. `requested_locale` is taken AS REQUESTED, not resolved through
    `make_faker`: an absent/falsy locale maps to Faker's own default
    (`en_US`) for admission purposes, a `str` locale is checked as given
    (an uncertified or invalid string just misses the set), and anything
    else -- most importantly a locale LIST, which `make_faker` accepts but a
    frozenset of `(type, str)` tuples cannot hash against -- declines to the
    per-row path rather than raising.
    """
    if opted_out:
        return False
    # The row minimum covers only the group A and B types S1b-B added. Legacy-ten and original
    # certified-pair columns pool at any row count, the pool being `pool_size_for(n)` long.
    if faker_type in KEY_OPT_OUT_TYPES and n < N_THRESHOLD:
        return False
    if faker_type in POOL_ELIGIBLE_FAKER_TYPES:
        return True
    if requested_locale is None:
        locale = "en_US"
    elif isinstance(requested_locale, str):
        locale = requested_locale
    else:
        return False
    return (faker_type, locale) in POOL_ELIGIBLE_LOCALE_PAIRS


def try_pool(
    col: dict[str, Any],
    n: int,
    seed: int,
    derive_key: Any,
    instance_default_locale: str | None,
    faker_kwargs: dict[str, Any],
    *,
    key_columns: frozenset[tuple[str, str]],
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
) -> list[Any] | None:
    """`_faker`'s one-call entry point into the GP2 pool bridge, and into the computed draws.

    A `faker_type` on a computed draw (uuid4, random_int, random_element) returns its word-stream
    text here, so the whole-table route equals the streamed one.

    Returns `None` when the column is ineligible (cheap gate) or the locked
    resolver forced a fallback (`build_and_sample`); either way `_faker` falls
    through to its unchanged per-row loop. Keeping this dispatch here (not
    inline in `synthesize.py`) keeps that file -- allowlisted near its own LOC
    ceiling -- a thin caller; this module carries the branching. Recomputes
    `col.get("locale")` rather than taking it as a param (cheap, and `_faker`
    needs the value too either way).

    `provider_snapshot` (5a-faker, additive) forwards straight through to
    `build_and_sample`'s own resolver call; `None` (the default) resolves
    against the live custom-provider registry exactly as before.
    """
    faker_type = col.get("faker_type", DEFAULT_FAKER_TYPE)
    from decoy_engine.generation.stream._computed_draw import (
        ComputedDrawStream,
        faker_type_draw_spec,
    )

    spec = faker_type_draw_spec(col, numeric=False, provider_snapshot=provider_snapshot)
    if spec is not None:
        ctx = GenDeriveContext.for_column(
            derive_key=derive_key, column_config=col, fallback_seed=seed
        )
        return ComputedDrawStream(spec, ctx).next_batch(0, n)
    if n < 1:
        return None  # an empty column draws nothing, so there is no pool to build
    requested = requested_locale(col.get("locale"), instance_default_locale)
    opted_out = pool_opted_out(col, table=col.get(TABLE_KEY, ""), key_columns=key_columns)
    if not pool_eligible(faker_type, requested, n, opted_out=opted_out):
        return None
    gen_ctx = GenDeriveContext.for_column(
        derive_key=derive_key, column_config=col, fallback_seed=seed
    )
    return build_and_sample(
        faker_type=faker_type,
        faker_kwargs=faker_kwargs,
        n=n,
        gen_ctx=gen_ctx,
        effective_locale=requested,
        pool_size=pool_size_for(n),
        build_order=pool_in_build_order(n),
        provider_snapshot=provider_snapshot,
        letter_case=col.get("letter_case"),
    )


def build_pool_values(
    faker_type: str,
    effective_locale: str | None,
    build_seed: bytes,
    pool_size: int,
    faker_kwargs: dict[str, Any],
    *,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    letter_case: str | None = None,
) -> tuple[list[Any], bool, bool]:
    """The production pool-BUILD seam (determinism harness slice 0, C0).

    Extracted from `build_and_sample` so the determinism harness can build
    the exact same ordered `pool_size`-length value list production does,
    without also running the selection draw. `build_and_sample` calls this
    (via `_build_and_sample_returning_pool`, one call, no second divergent
    build) rather than restating the build inline -- see that function.

    A FRESH `Faker` instance, never the per-row path's cached/shared one:
    the pool is built exactly once from one `seed_instance` call, so there
    is no per-thread reuse hazard to guard against (spec B
    mirrors `providers_v2/_faker_adapter.py:224`). `make_faker` (not raw
    `Faker(...)`) preserves the invalid-locale-falls-back-to-en_US contract.

    Returns `(values, exact_name_available, custom_override_present)`.
    `values` is `[]` when `faker_type` is custom-overridden or unavailable
    for `effective_locale` -- callers branch on the two bool flags, never on
    `values` truthiness, to tell "genuinely empty pool" apart (impossible
    today: `pool_size` is always > 0) from "build declined".
    """
    try:
        faker_inst = make_faker(effective_locale)
        provider_callable, exact_name_available, custom_override_present = resolve_pool_provider(
            faker_inst, faker_type, provider_snapshot=provider_snapshot
        )
        if custom_override_present or not exact_name_available:
            return [], exact_name_available, custom_override_present
        assert provider_callable is not None  # noqa: S101 -- exact_name_available guarantees this
        provider_callable = cased_provider(provider_callable, letter_case)

        faker_inst.seed_instance(int.from_bytes(build_seed, "big", signed=False))
        raw_values = [provider_callable(**faker_kwargs) for _ in range(pool_size)]
        return raw_values, exact_name_available, custom_override_present
    except BaseException:
        del build_seed
        raise


def _arrow_form(raw_values: list[Any]) -> pa.Array[Any] | None:
    """The pool's Arrow form, or `None` for values Arrow cannot hold as one array.

    Without it the sampler gathers from the object array, which gives the same values.
    """
    try:
        return pa.array(raw_values)
    except pa.ArrowException:
        return None


def _build_and_sample_returning_pool(
    *,
    faker_type: str,
    faker_kwargs: dict[str, Any],
    n: int,
    build_seed: bytes,
    selection_seed: bytes,
    effective_locale: str | None,
    pool_size: int,
    build_order: bool = False,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    letter_case: str | None = None,
) -> tuple[list[Any] | None, list[Any] | None, bool, bool]:
    """Build the pool ONCE (`build_pool_values`) and sample from that exact
    pool -- never a second, independently-built pool (determinism harness
    slice 0, C2). `build_and_sample` delegates here and discards
    `pool_values`; the determinism worker calls this directly so the digest
    it takes of `pool_values` and the digest it takes of `sampled_output`
    are guaranteed to come from the SAME build, not two builds compared for
    equality (which cannot bind two runtime builds under mutable
    custom-provider registration or other process-local state).

    Returns `(pool_values, sampled_output, exact_name_available,
    custom_override_present)`; the first two are `None` together when the
    build declined (mirrors `build_and_sample`'s `None` return).
    """
    try:
        raw_values, exact_name_available, custom_override_present = build_pool_values(
            faker_type,
            effective_locale,
            build_seed,
            pool_size,
            faker_kwargs,
            provider_snapshot=provider_snapshot,
            letter_case=letter_case,
        )
        if custom_override_present or not exact_name_available:
            return None, None, exact_name_available, custom_override_present

        values = _freeze_array(np.array(raw_values, dtype=object))
        pool = ValuePool(
            values=values,
            provider=f"gen.faker_pool.{faker_type}",
            locale=effective_locale or "default",
            config_hash="",
            seed=build_seed,
            size=pool_size,
            build_time_ms=0.0,
            backend_type="faker",
            backend_version=_FAKER_VERSION,
            distinct_count=len(set(values.tolist())),
            arrow=_arrow_form(raw_values),
        )
        if build_order:
            return (
                values.tolist(),
                values.tolist()[:n],
                exact_name_available,
                custom_override_present,
            )
        sampled = PoolSampler().sample(
            pool, n, mode=CardinalityMode.REUSE, seed=selection_seed, deterministic=False
        )
        return values.tolist(), sampled.tolist(), exact_name_available, custom_override_present
    except BaseException:
        del build_seed, selection_seed
        raise


class PooledSelector:
    """One pooled column's selection as a persistent stream, for batched generation.

    `build_and_sample` draws `integers(0, pool_size, size=n)` in one call. This holds the same
    `default_rng(selection_seed)` and advances it `size=batch` per call, which yields the same
    indices in the same order (a Generator's stream is position-based, NumPy's documented
    sequential-draw behavior), so streamed batches concatenate to the whole-table draw. The pool
    is built once, before the first batch.
    """

    # Every public method that draws indices. Observers and mutants of the pick read this list
    # instead of naming a method, so a new entry point is one edit and a sentry fails if it is
    # missing (`tests/unit/generation/pool/test_pick_methods.py`).
    PICK_METHODS: ClassVar[tuple[str, ...]] = ("select", "take")

    def __init__(self, values: Any, selection_seed: bytes, *, build_order: bool = False) -> None:
        try:
            self._values = values
            # Build order serves the pool front to back, so no draw depends on a batch cut.
            self._build_order = build_order
            self._next = 0
            self._arrow = _arrow_form(values.tolist())
            self._rng = np.random.default_rng(seed_bytes_to_int(selection_seed))
        except BaseException:
            del selection_seed
            raise

    @property
    def has_arrow(self) -> bool:
        """True when the pool also has an Arrow form, so `take` can serve it."""
        return self._arrow is not None

    def _indices(self, size: int) -> np.ndarray[Any, Any]:
        if self._build_order:
            start, self._next = self._next, self._next + size
            return np.arange(start, self._next)
        return self._rng.integers(0, len(self._values), size=size)

    def take(self, size: int) -> pa.Array[Any]:
        """The next `size` picks as one Arrow array, with no Python list in between."""
        if self._arrow is None:
            raise ValueError("this pool has no Arrow form; read it with select")
        return pool_take(self._arrow, self._indices(size))

    def select(self, size: int) -> list[Any]:
        """The same picks as Python values, gathered from the object array.

        The draw is the one `take` makes. A list consumer gathers from the object array because
        an Arrow take then `to_pylist` builds every str again (about 20x slower at 1M picks).
        """
        return list(self._values[self._indices(size)].tolist())


def open_pooled_selector(
    *,
    faker_type: str,
    faker_kwargs: dict[str, Any],
    gen_ctx: GenDeriveContext,
    effective_locale: str | None,
    pool_size: int = DEFAULT_POOL_SIZE,
    build_order: bool = False,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    letter_case: str | None = None,
) -> PooledSelector | None:
    """Build the pool once and return its persistent selector, or `None` when the build
    declines (custom override or provider unavailable for the locale): the caller then runs the
    column per row, decided before the first batch."""
    build_seed, selection_seed = _pool_seeds(gen_ctx)
    raw_values, exact_name_available, custom_override_present = build_pool_values(
        faker_type,
        effective_locale,
        build_seed,
        pool_size,
        faker_kwargs,
        provider_snapshot=provider_snapshot,
        letter_case=letter_case,
    )
    if custom_override_present or not exact_name_available:
        return None
    return PooledSelector(
        _freeze_array(np.array(raw_values, dtype=object)), selection_seed, build_order=build_order
    )


def build_and_sample(
    *,
    faker_type: str,
    faker_kwargs: dict[str, Any],
    n: int,
    gen_ctx: GenDeriveContext,
    effective_locale: str | None,
    pool_size: int = DEFAULT_POOL_SIZE,
    build_order: bool = False,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    letter_case: str | None = None,
) -> list[Any] | None:
    """Build a bounded value pool and REUSE-sample `n` values from it.

    Returns `None` (never raises) when the locked resolver snapshot shows
    `faker_type` is custom-overridden or unavailable for `effective_locale`
    -- the caller must fall through to its own unchanged per-row loop, which
    still carries the unknown -> `word` fallback for a genuinely unrecognized
    name; this function does not apply that fallback itself.

    `provider_snapshot` (5a-faker, additive): forwarded to
    `resolve_pool_provider` so a caller comparing this pooled build against
    a separate call (e.g. the shadow-parity oracle) resolves custom
    overrides against the SAME captured registry state on both sides,
    instead of two independent live reads. `None` (the default) resolves
    against the live registry exactly as before.

    Delegates to `_build_and_sample_returning_pool` (determinism harness
    slice 0, C0) for the actual build + selection, discarding the pool it
    also returns -- this function's own contract is the selection output
    only. Behavior-preserving: see
    `tests/unit/generation/test_faker_pool_seam_characterization.py` for the
    pre-extraction byte-identical proof.
    """
    build_seed, selection_seed = _pool_seeds(gen_ctx)

    _pool_values, sampled_output, _exact_name_available, _custom_override_present = (
        _build_and_sample_returning_pool(
            faker_type=faker_type,
            faker_kwargs=faker_kwargs,
            n=n,
            build_seed=build_seed,
            selection_seed=selection_seed,
            effective_locale=effective_locale,
            pool_size=pool_size,
            build_order=build_order,
            provider_snapshot=provider_snapshot,
            letter_case=letter_case,
        )
    )
    return sampled_output


__all__ = [
    "N_THRESHOLD",
    "POOL_ELIGIBLE_FAKER_TYPES",
    "POOL_ELIGIBLE_LOCALE_PAIRS",
    "PooledSelector",
    "build_and_sample",
    "build_pool_values",
    "open_pooled_selector",
    "pool_eligible",
    "pool_in_build_order",
    "pool_opted_out",
    "pool_size_for",
    "try_pool",
]
