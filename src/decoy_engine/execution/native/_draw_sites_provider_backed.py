"""Provider-backed DrawSite entries of the RNG draw-site inventory.

Sites whose draw goes through a provider layer: the pool-backed masking
Faker and the Faker value-pool build behind it (the V2 PoolBuilder /
ProviderRegistry seam), and the providers_v2 synthetic-identifier adapters.
In catalogue order; ``_determinism_protocol.py`` splices them into
``DRAW_SITES`` and the concatenation order there is part of the determinism
contract.
"""

from __future__ import annotations

from decoy_engine.execution.native._draw_site_types import _V6, DrawSite

PROVIDER_BACKED_DRAW_SITES: tuple[DrawSite, ...] = (
    # -- Masking: pool-backed Faker (build + select) -------------------------
    DrawSite(
        draw_site_id="mask.faker",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_faker.py::FakerStrategyHandler.run#2",
        entropy_root="mask_key",
        seed_derivation=(
            "home slot = derive_index(faker_root, namespace, faker_key_bytes(source), pool.size) "
            "per distinct source (derive_pool_indices); reuse and scale keep it; unique and "
            "match_source_cardinality place the distinct set one to one with place_one_to_one, "
            "in the order derive(faker_root, 'faker/one-to-one-order', purpose source + namespace + key bytes); scale first "
            "checks the whole set of fixed draws"
        ),
        api_operation=(
            "determinism.derive_index_batch -> home slot; place_one_to_one for the one-to-one "
            "modes; PoolSampler.sample"
        ),
        call_shape=(
            "pool_values[slot]  # one slot per distinct source value; reuse: its home slot; "
            "unique and match: a one-to-one placement over the distinct set; scale: its home "
            "slot, refused with uniqueness_impossible when the set misses its target"
        ),
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null source rows re-emit null and consume no index",
        partitionable=True,
        config_fingerprint_source=(
            "namespace_registry(namespace)+provider+pool build config+cardinality_mode+scale"
        ),
        provider_version=f"{_V6}; faker strategy root (2026-12-26)",
        notes=(
            "The masking 'faker' strategy, the only mode of a value-replacing pool provider: "
            "deterministic false is refused. The draw is the pool SELECTION; the pool BUILD is "
            "gen.pool_build_faker_keyed, from the mask key. Reuse keys on the typed "
            "faker_key_bytes. Partitionable for reuse only: unique, match_source_cardinality "
            "and scale_source_cardinality read the whole distinct set, so a route that splits "
            "the column must see all of it (the out-of-core route declines unique and match). "
            "Computed providers are mask.faker_computed_value and its siblings; the "
            "position-keyed lanes are not reachable from a supported rule. No row receives its own "
            "source value: every route draws through keyed_slots, which redraws a self-pick "
            "under the OWN_SUFFIX namespace over the allowed slots. The native route reaches it "
            "through run_kernel_step. The protocol provider for this site emulates the first "
            "draw only."
            " Key: the faker strategy root of the mask key, where it was the mask key; output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract)."
        ),
        mirror_call_sites=(
            "generation/pool/_sampler.py::PoolSampler.sample#2",
            "execution/native/_operator_step.py::run_kernel_step",
        ),
    ),
    # -- Generation: Faker value-pool build (build-time draw) ----------------
    DrawSite(
        draw_site_id="gen.pool_build_faker",
        family="faker_seed_instance",
        call_site="generation/pool/_builder.py::PoolBuilder.build",
        entropy_root="job_seed",
        seed_derivation=(
            "pool_seed = derive(job_seed, 'pool/{provider}/{locale}/{namespace}', "
            "config_hash)[:8]  # _derive_pool_seed (_builder.py:57)"
        ),
        api_operation="adapter.generate_batch(spec=ProviderSpec(seed=pool_seed))",
        call_shape="build 'size' fresh values via a pool_seed-seeded Faker/provider batch",
        consumes_variable_draws=True,
        identity="none",
        null_draw_behavior="build-time; the pool is filled before any output row is drawn",
        partitionable=True,
        config_fingerprint_source="PoolBuilder.identity_for(provider, seed, locale, config, namespace)",
        provider_version=f"{_V6} (pool_seed via derive); Faker/provider adapter",
        notes=(
            "The Faker pool builder the spec calls out. Pool identity is a pure function "
            "of (job_seed, provider, locale, config, namespace), so a cached and a rebuilt "
            "pool of the same identity are value-identical (partition-safe). The physical "
            "seed_instance is in the Faker adapter (providers_v2/_faker_adapter.py:224: "
            'fake.seed_instance(int.from_bytes(spec.seed, "big"))); the Mimesis adapter '
            "seeds a fresh Generic(locale, seed=int.from_bytes(spec.seed)) per batch "
            "(providers_v2/mimesis/_adapter.py:167)."
        ),
        mirror_call_sites=(
            "generation/pool/_builder.py::_derive_pool_seed",
            "providers_v2/_faker_adapter.py::FakerAdapter.generate_batch",
            "providers_v2/mimesis/_adapter.py::MimesisAdapter._generic",
        ),
    ),
    # -- Generation: keyed Faker value-pool build (mask-key seed) ------------
    DrawSite(
        draw_site_id="gen.pool_build_faker_keyed",
        family="faker_seed_instance",
        call_site="generation/pool/_builder.py::mask_key_build_seed",
        entropy_root="mask_key",
        seed_derivation=(
            "pool_seed = derive(faker_root, 'faker/pool-build', purpose_source('faker/pool-build/v1'))[:8]"
        ),
        api_operation="adapter.generate_batch(spec=ProviderSpec(seed=pool_seed))",
        call_shape="build 'size' fresh values via a pool_seed-seeded Faker/provider batch",
        consumes_variable_draws=True,
        identity="none",
        null_draw_behavior="build-time; the pool is filled before any output row is drawn",
        partitionable=True,
        config_fingerprint_source="PoolBuilder.identity_for(provider, seed, locale, config, namespace)",
        provider_version=f"{_V6} (pool_seed via derive); Faker/provider adapter; faker strategy root (2026-12-26)",
        notes=(
            "The pool build of a value-keyed rule (deterministic selection). The build seed is "
            "one fixed derivation of the faker root, shared by every namespace, so "
            "global_settings.seed never moves a value-keyed output. Any other rule builds under "
            "gen.pool_build_faker, from job_seed. The physical seeding is the adapters' "
            "(mirrored by gen.pool_build_faker)."
            " Key: the faker strategy root of the mask key, where it was the mask key; output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract)."
        ),
    ),
    # -- Providers_v2: synthetic-identifier adapters -------------------------
    DrawSite(
        draw_site_id="gen.identifier_deterministic",
        family="source_keyed_hmac",
        call_site="providers_v2/identifiers/_ssn.py::SsnAdapter.generate#1",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_value(seed=spec.seed, namespace=spec.namespace, source=canonical, "
            "domain=SsnDomain(rng_config=spec.extra))  where derive_value(seed, ns, src, "
            "domain) = domain.from_bytes(derive(seed, ns, src))"
        ),
        api_operation="determinism.derive_value -> domain.from_bytes(HMAC-SHA256 digest)",
        call_shape="derive_value(...) per non-null source row; poolable=False",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="deterministic mode only when source_value is present; null passes to the unseeded path",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+domain(rng_config=spec.extra)",
        provider_version=_V6,
        notes=(
            "The 9 synthetic-identifier adapters (ssn, npi, ein, iban, pan, icd10, mrn, "
            "ndc, cusip) share this shape. derive_value is a THIRD keyed primitive beside "
            "derive/derive_index: a thin domain-typed wrapper over derive "
            "(determinism/_derive.py:342). poolable=False, so these are NOT subsumed by "
            "gen.pool_deterministic: each is a genuinely separate per-row source-keyed "
            "site. spec.seed carries mask_key on the masking side and job_seed on pure "
            "generation; both are valid derive IKM lengths. Mirrors list the other 8 "
            "adapters' derive_value call."
        ),
        mirror_call_sites=(
            "providers_v2/identifiers/_npi.py::NpiAdapter.generate#1",
            "providers_v2/identifiers/_ein.py::EinAdapter.generate#1",
            "providers_v2/identifiers/_iban.py::IbanAdapter.generate#1",
            "providers_v2/identifiers/_pan.py::PanAdapter.generate#1",
            "providers_v2/identifiers/_icd10.py::Icd10Adapter.generate#1",
            "providers_v2/identifiers/_mrn.py::MrnAdapter.generate#1",
            "providers_v2/identifiers/_ndc.py::NdcAdapter.generate#1",
            "providers_v2/identifiers/_cusip.py::CusipAdapter.generate#1",
        ),
    ),
    DrawSite(
        draw_site_id="gen.identifier_nondeterministic",
        family="numpy_pcg64",
        call_site="providers_v2/identifiers/_ssn.py::SsnAdapter.generate#2",
        entropy_root="none",
        seed_derivation="np.random.default_rng()  # unseeded, S4 random-by-default contract",
        api_operation="numpy.random.default_rng() then the provider's generate_random(rng=...)",
        call_shape="per row in generate(); per batch in generate_batch()",
        consumes_variable_draws=True,
        identity="none",
        null_draw_behavior="non-deterministic path draws fresh values; not reproducible",
        partitionable=False,
        config_fingerprint_source="none(non-deterministic)",
        provider_version="numpy NEP-19 PCG64",
        notes=(
            "Every identifier adapter has two unseeded default_rng() draws: one in "
            "generate() (per row) and one in generate_batch() (per batch), across all 9 "
            "adapters. Non-deterministic by contract (output differs run to run)."
        ),
        mirror_call_sites=(
            "providers_v2/identifiers/_ssn.py::SsnAdapter.generate_batch",
            "providers_v2/identifiers/_npi.py::NpiAdapter.generate#2",
            "providers_v2/identifiers/_ein.py::EinAdapter.generate#2",
            "providers_v2/identifiers/_iban.py::IbanAdapter.generate#2",
            "providers_v2/identifiers/_pan.py::PanAdapter.generate#2",
            "providers_v2/identifiers/_icd10.py::Icd10Adapter.generate#2",
            "providers_v2/identifiers/_mrn.py::MrnAdapter.generate#2",
            "providers_v2/identifiers/_ndc.py::NdcAdapter.generate#2",
            "providers_v2/identifiers/_cusip.py::CusipAdapter.generate#2",
        ),
    ),
)
