"""GP2 generation-local Faker pool DrawSite data siblings.

Split out of ``_determinism_protocol.py`` per that module's own
decomposition-target comment ("split ``DRAW_SITES`` into ``_draw_sites_mask.py``
/ ``_draw_sites_gen.py`` data siblings re-exported here if it grows further"):
``_determinism_protocol.py`` is allowlisted at its recorded LOC ceiling
(``tests/sentry/test_module_size.py``), so a new catalogued draw site lands
here and is spliced into ``DRAW_SITES`` by that module, instead
of regrowing an already-capped file.

Three entries: the GP2 pool BUILD and REUSE-SELECTION sites for a closed
allowlist of scalar ``faker_type`` generate columns (see
``generation/_faker_pool.py``), and ``mask.faker_nondeterministic``, the masking
Faker's position-keyed reuse selection (see
``execution/_strategies/_faker_positional.py``).
"""

from __future__ import annotations

from decoy_engine.execution.native._draw_site_types import _V6, DrawSite

GEN_POOL_DRAW_SITES: tuple[DrawSite, ...] = (
    # -- Generation: GP2 generation-local Faker pool BUILD --------------------
    # NOT gen.pool_build_faker: that site is the V2 PoolBuilder/ProviderRegistry
    # seam masking's `faker` strategy uses. Generation's raw `faker_type` values
    # (first_name, city, ...) are not V2-registered providers, so `_faker`
    # bridges a CLOSED ALLOWLIST of them through a generation-local builder
    # instead (`generation/_faker_pool.py`) that reuses the shared ValuePool +
    # PoolSampler primitives without going through PoolBuilder/ProviderRegistry.
    DrawSite(
        draw_site_id="gen.faker_pool_build",
        family="faker_seed_instance",
        call_site="generation/_faker_pool.py::build_pool_values",
        entropy_root="job_seed",
        seed_derivation=(
            'build_seed = GenDeriveContext.for_column(...).family_bytes("faker_pool_build")[:8]; '
            'faker.seed_instance(int.from_bytes(build_seed, "big", signed=False))'
        ),
        api_operation="Faker.seed_instance(build_seed_int) then provider_callable() x pool_size",
        call_shape="build 'pool_size' fresh values via ONE seed_instance + a batch of calls",
        consumes_variable_draws=True,
        identity="none",
        null_draw_behavior="build-time; the pool is filled before any output row is drawn",
        partitionable=True,
        config_fingerprint_source="strategy_config_fingerprint(column_config)",
        provider_version=f"{_V6} (GenDeriveContext.family_bytes); Faker seed_instance",
        notes=(
            "Eligibility (closed allowlist + n >= N_THRESHOLD + not opted out via "
            "`pooled: false`, further gated by a locked resolver snapshot for custom-"
            "override/locale availability) decides whether THIS site or gen.faker_per_row "
            "fires for a given faker column -- GEN_KIND_TO_SITE maps the `faker` kind to "
            "gen.faker_per_row only and cannot express that split; the predicate-aware "
            "runtime check lives in test_pooled_faker_draw_sites.py. Build and selection "
            "(gen.faker_pool_selection) are keyed off the SAME column root via disjoint "
            "HMAC label domains, so neither seed is derivable from the other."
        ),
    ),
    # -- Generation: GP2 generation-local Faker pool REUSE SELECTION ----------
    DrawSite(
        draw_site_id="gen.faker_pool_selection",
        family="numpy_pcg64",
        call_site="generation/_faker_pool.py::PooledSelector.__init__",
        entropy_root="job_seed",
        seed_derivation=(
            "selection_seed = GenDeriveContext.for_column(...).family_bytes("
            '"faker_pool_selection")[:8]'
        ),
        api_operation="PoolSampler.sample(pool, n, mode=REUSE, seed=selection_seed, deterministic=False)",
        call_shape="rng.integers(0, pool.size, size=n)  # whole-column, via PoolSampler",
        consumes_variable_draws=False,
        identity="column",
        null_draw_behavior="generation has no source column; every row draws a pool index",
        partitionable=False,
        config_fingerprint_source="strategy_config_fingerprint(column_config)",
        provider_version=f"{_V6} (GenDeriveContext.family_bytes); numpy NEP-19 PCG64",
        notes=(
            "REUSE only: generation is full-frame, not "
            "chunked, so there is no per-row source value to key a deterministic "
            "derive_index draw on the way mask.faker/gen.pool_deterministic do. "
            "Mechanically identical to gen.pool_nondeterministic (same PoolSampler "
            "REUSE branch) but keyed from THIS column's own family_bytes label, never "
            "job_seed directly, so two pooled columns with different config never "
            "collapse onto one selection stream. The streamed `provider` column on the pool "
            "draw path (GEN-STREAM-ALL S2b) draws the same selection: one persistent "
            "default_rng seeded from the `faker_pool_selection` label (via pool_seeds), "
            "`size` indices per batch, so its batches concatenate to the whole-table draw. "
            "Its pool is built by PoolBuilder.build (gen.pool_build_faker) from the "
            "`faker_pool_build` label."
        ),
        mirror_call_sites=(
            "generation/pool/_sampler.py::derive_pool_indices#2",
            "generation/stream/_provider.py::_open_pool",
        ),
    ),
    # -- Masking: non-deterministic reuse Faker selection (position-keyed) ----
    # Not a generation site; it sits beside the pool sites because it is the same pool-backed
    # Faker family and this module exists to keep `_determinism_protocol.py` at its LOC ceiling.
    DrawSite(
        draw_site_id="mask.faker_nondeterministic",
        family="position_keyed_aes",
        call_site="execution/_strategies/_faker.py::FakerStrategyHandler.run#1",
        entropy_root="job_seed",
        seed_derivation=(
            "positional_prf(job_seed, selection_namespace, site_code=1, row_offset + i) "
            "mod pool.size  # selection_namespace = plan.namespace or "
            "'faker-nd/{len(table)}:{table}/{len(column)}:{column}'"
        ),
        api_operation="determinism.derive_positional_indices -> index in [0, pool.size)",
        call_shape="pool.values[positional_prf(...)]  # per non-null row, one batch call per column",
        consumes_variable_draws=False,
        identity="row_index",
        null_draw_behavior="null rows emit null; the null still consumes its row ordinal",
        partitionable=True,
        config_fingerprint_source="plan.namespace or the table/column default+provider+pool build config",
        provider_version=_V6,
        notes=(
            "Non-deterministic reuse Faker. i is the handler-frame ordinal, not the source value; "
            "the pool is built from the plan namespace and the selection namespace only keys the "
            "draw. Keyed on job_seed, not mask_key, because it generates rather than "
            "re-identifies; see the inventory doc."
        ),
        mirror_call_sites=("execution/native/draw/_faker_array.py::sample_faker_array_positional",),
    ),
)

# The computed Faker draws (uuid, bounded integer, element choice) have no pool: the value is a pure
# function of its key. `computed_mask_draw` draws it keyed on the source value under the mask key, or
# on the row's full-table number under the job seed. The integer and choice legs take an index
# (`derive_index`); the uuid leg takes 16 bytes of `derive` (`hash_array(..., truncate=32)`), so
# each leg has its own site and a native route can reproduce either one with its own primitive.
# Kept in this module, beside the other pool-family faker sites, because `native/` is at its
# module-count freeze; the protocol appends these after the first catalogue cut.
COMPUTED_DRAW_SITES: tuple[DrawSite, ...] = (
    DrawSite(
        draw_site_id="mask.faker_computed_value",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_faker_positional.py::computed_mask_draw#3",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(faker_root, selection_namespace + '/computed:' + provider, "
            "canonical(source), pool_size=count)"
        ),
        api_operation="determinism.derive_index -> index in [0, count)",
        call_shape="int: lo + index * step | choice: elements[index]",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null source rows re-emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+provider+min/max/step or elements",
        provider_version=f"{_V6}; faker strategy root (2026-12-26)",
        notes=(
            "Deterministic mode of the masking faker strategy on random_int_range and "
            "random_choice. The namespace suffix keeps the draw apart from any pool selection "
            "in the same column namespace. No row receives its own source value: a self-pick "
            "is redrawn through keyed_slots under the OWN_SUFFIX namespace. The native route "
            "reaches it through deterministic_computed_array. The protocol provider for this "
            "site emulates the first draw only."
            " Key: the faker strategy root of the mask key, where it was the mask key; output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract)."
        ),
        mirror_call_sites=(
            "execution/native/draw/_computed_batch.py::deterministic_computed_array",
        ),
    ),
    DrawSite(
        draw_site_id="mask.faker_computed_position",
        family="position_keyed_aes",
        call_site="execution/_strategies/_faker_positional.py::computed_mask_draw#4",
        entropy_root="job_seed",
        seed_derivation=(
            "positional_prf(job_seed, selection_namespace + '/computed:' + provider, "
            "site_code=3, row_offset + i) mod count"
        ),
        api_operation="determinism.derive_positional_indices -> index in [0, count)",
        call_shape="int: lo + index * step | choice: elements[index]",
        consumes_variable_draws=False,
        identity="global_row_number",
        null_draw_behavior="null source rows re-emit null; the null still consumes its row number",
        partitionable=True,
        config_fingerprint_source="plan.namespace or the table/column default+provider+args",
        provider_version=_V6,
        notes=(
            "Non-deterministic reuse mode on random_int_range and random_choice. Keyed on "
            "job_seed, not mask_key, because it generates values and does not re-identify a "
            "source value (same stance as mask.faker_nondeterministic)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.faker_computed_uuid_value",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_faker_positional.py::computed_mask_draw#1",
        entropy_root="mask_key",
        seed_derivation=(
            "derive(faker_root, selection_namespace + '/computed:uuid', canonical(source)).hex()[:32]"
        ),
        api_operation="determinism.derive -> 16 bytes, formatted as an RFC 9562 version 4 uuid",
        call_shape="uuid: version and variant bits set on 16 derived bytes, 8-4-4-4-12 lowercase hex",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null source rows re-emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+provider",
        provider_version=f"{_V6}; faker strategy root (2026-12-26)",
        notes=(
            "Deterministic mode of the masking faker strategy on uuid. Equal sources give equal "
            "uuids under one mask key. The uuid is the keyed digest, not a random_bytes draw."
            " Key: the faker strategy root of the mask key, where it was the mask key; output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.faker_computed_uuid_position",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_faker_positional.py::computed_mask_draw#2",
        entropy_root="job_seed",
        seed_derivation=(
            "derive(job_seed, selection_namespace + '/computed:uuid', encode_int(row_offset + i))"
            ".hex()[:32]"
        ),
        api_operation="determinism.derive -> 16 bytes, formatted as an RFC 9562 version 4 uuid",
        call_shape="uuid: version and variant bits set on 16 derived bytes, 8-4-4-4-12 lowercase hex",
        consumes_variable_draws=False,
        identity="global_row_number",
        null_draw_behavior="null source rows re-emit null; the null still consumes its row number",
        partitionable=True,
        config_fingerprint_source="plan.namespace or the table/column default+provider",
        provider_version=_V6,
        notes=(
            "Non-deterministic reuse mode on uuid. Keyed on job_seed, not mask_key, because it "
            "generates values and does not re-identify a source value."
        ),
    ),
    DrawSite(
        draw_site_id="gen.computed_draw",
        family="numpy_pcg64",
        call_site="generation/stream/_computed_draw.py::ComputedDrawStream._words",
        entropy_root="job_seed",
        seed_derivation=(
            'np.random.PCG64(GenDeriveContext.for_column(derive_key, col, seed).base_int("draw"))'
        ),
        api_operation="PCG64.advance(offset * words_per_value) then PCG64.random_raw(size * words)",
        call_shape=(
            "uuid: two raw words, 16 bytes, version and variant bits set | "
            "int: lo + (word % count) * step | choice: elements[word % count]"
        ),
        consumes_variable_draws=False,
        identity="global_row_number",
        null_draw_behavior="every row draws; null_probability is gen.null_probability afterwards",
        partitionable=True,
        config_fingerprint_source="strategy_config_fingerprint(column_config)",
        provider_version=f"{_V6} (GenDeriveContext); numpy NEP-19 PCG64",
        notes=(
            "Row-addressed: a value depends only on its row number, so batch layout and call "
            "order cannot change a column. Generate side of the computed Faker draws."
        ),
    ),
    DrawSite(
        draw_site_id="gen.composite_member_draw",
        family="source_keyed_hmac",
        call_site="generation/composite/_frames.py::RowLatents.build",
        entropy_root="job_seed",
        seed_derivation="derive(seed=spec.seed, namespace=namespace, source=frame)",
        api_operation="determinism.derive per framed row; four big-endian u64 words select members",
        call_shape="words = derive(...) as >u8[4]; member slot = word[part] % pool_size  # per row",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null frame rows draw nothing: words stay zero and the row is not present",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+composite spec",
        provider_version=_V6,
        notes=(
            "First pick of every keyed composite member (address, person, name_email, custom). "
            "When masking, a member whose first pick equals the cell's own source value is "
            "redrawn once under namespace + OWN_SUFFIX (RowLatents.latent); an allowed first "
            "pick keeps its bytes."
        ),
        mirror_call_sites=("generation/composite/_frames.py::RowLatents.latent",),
    ),
)

__all__ = ["COMPUTED_DRAW_SITES", "GEN_POOL_DRAW_SITES"]
