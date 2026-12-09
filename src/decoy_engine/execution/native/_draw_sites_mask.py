"""Masking-side DrawSite entries of the RNG draw-site inventory.

The whole-column permutation, the source-keyed HMAC family, the
span-keyed Faker, the per-group stream and the row-index-reseeded sites, in
catalogue order, plus the ``mask.formula`` site. ``_determinism_protocol.py``
splices them into ``DRAW_SITES``; the concatenation order there is part of
the determinism contract.
"""

from __future__ import annotations

from decoy_engine.execution.native._draw_site_types import _V6, DrawSite

MASK_DRAW_SITES: tuple[DrawSite, ...] = (
    # -- Masking: whole-column numpy permutation -----------------------------
    DrawSite(
        draw_site_id="mask.shuffle",
        family="numpy_pcg64",
        call_site="execution/_strategies/_shuffle.py::ShuffleStrategyHandler.run",
        entropy_root="mask_key",
        seed_derivation=(
            "int.from_bytes(derive(ctx.mask_key, plan.namespace, "
            'column.encode("utf-8"))[:8], "big"); unkeyed mode: '
            "derive(ctx.mask_key, UNKEYED_SHUFFLE_NAMESPACE, "
            '(job_seed.hex() + "/" + context_draw_identity(ctx, column))'
            '.encode("utf-8")), the identity being '
            '"<len>:<current_table>/<len>:<nested_outer_column or column>"'
        ),
        api_operation="numpy.random.default_rng(seed_int).permutation",
        call_shape="permutation(len(non_na_values))  # whole-column",
        consumes_variable_draws=False,
        identity="column",
        null_draw_behavior="nulls excluded before the draw; only non-null values are permuted",
        partitionable=False,
        config_fingerprint_source=(
            "namespace_registry(plan.namespace)+column_name; unkeyed mode: "
            "job_seed+current_table+(nested_outer_column or column_name)"
        ),
        provider_version=f"{_V6}; numpy NEP-19 PCG64",
        notes=(
            "Whole-column multiset permutation. A partition sees only its slice, "
            "so it cannot reproduce the global permutation order. Non-deterministic "
            "mode is unkeyed but drawn from the mask key with the job seed and the shared "
            "(table, column) draw identity bound in."
        ),
    ),
    # -- Masking: source-keyed HMAC family (per-row, partitionable) ----------
    DrawSite(
        draw_site_id="mask.hash",
        family="source_keyed_hmac",
        call_site="kernel/_scalar.py::hash_array",
        entropy_root="mask_key",
        seed_derivation="derive(seed, namespace, canonicalize_derive_source(value))",
        api_operation="determinism.derive -> HMAC-SHA256 digest hex",
        call_shape="derive(...).hex()[:truncate]  # per value",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null/NaN rows emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+truncate",
        provider_version=_V6,
        notes="The HMAC digest IS the output; no RNG object. Joinability-preserving.",
    ),
    DrawSite(
        draw_site_id="mask.categorical_deterministic",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_categorical.py::CategoricalStrategyHandler.run#1",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(ctx.mask_key, plan.namespace, _canonicalize_source(value), "
            "pool_size=len(categories))  # weighted path uses pool_size=_WEIGHTED_CDF_RES"
        ),
        api_operation="determinism.derive_index -> index in [0, pool_size)",
        call_shape="categories[derive_index(...)]  # per value; weighted: bisect over CDF",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+categories+weights",
        provider_version=_V6,
        notes=(
            "Deterministic mode. Out-of-core path reuses the same derive_index over the "
            "plan category pool (execution/out_of_core/_mask_group_b.py:336)."
        ),
        mirror_call_sites=(
            "execution/out_of_core/_mask_group_b.py::categorical_array#1",
            "execution/out_of_core/_mask_group_b.py::categorical_array#2",
        ),
    ),
    DrawSite(
        draw_site_id="mask.categorical_nondeterministic",
        family="position_keyed_aes",
        call_site="execution/_strategies/_categorical.py::_positional_picks#1",
        entropy_root="mask_key",
        seed_derivation=(
            "positional_prf(mask_key, namespace, site_code=2, row_offset + i) mod pool_size  "
            "# pool_size = len(categories), or the CDF resolution when weighted"
        ),
        api_operation="determinism.derive_positional_indices -> index in [0, pool_size)",
        call_shape="categories[positional_prf(...)]  # per non-null row; weighted: bisect over CDF",
        consumes_variable_draws=False,
        identity="row_index",
        null_draw_behavior="null rows emit null; the null still consumes its row ordinal",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+categories+weights",
        provider_version=_V6,
        notes="i is the handler-frame ordinal, not the source value; see the inventory doc.",
        mirror_call_sites=(
            "execution/native/_categorical_ext.py::native_categorical_positional#1",
        ),
    ),
    DrawSite(
        draw_site_id="mask.fpe",
        family="source_keyed_hmac",
        call_site="transforms/fpe.py::_fpe_value",
        entropy_root="mask_key",
        seed_derivation="derive(mask_key, namespace, FF1_KEY_LABEL)  # per-column AES-256 FF1 key",
        api_operation="NIST SP 800-38G FF1 (10 rounds, AES-256 CBC-MAC PRF; see transforms/_ff1.py)",
        call_shape="fpe_encrypt_value(value, key, tweak)  # per value, format-preserving",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows pass through unmasked; no keyed draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+alphabet/format",
        provider_version=_V6,
        notes=(
            "Keyed bijection, NIST SP 800-38G FF1 (Task 5.2, replacing the retired "
            "home-rolled HMAC-SHA256 Feistel). Reversible, but FF1 is unauthenticated: "
            "unmask always reports reversed_unverified for this strategy."
        ),
        mirror_call_sites=(
            "execution/_strategies/_fpe.py::FpeStrategyHandler.run",
            "execution/out_of_core/_mask_group_b.py::fpe_array",
        ),
    ),
    DrawSite(
        draw_site_id="mask.date_shift",
        family="source_keyed_hmac",
        call_site="execution/_strategies/_date_shift.py::_offsets",
        entropy_root="mask_key",
        seed_derivation=(
            "min_days + (int.from_bytes(derive(mask_key, namespace, value)[:8], "
            '"big") % range_size)'
        ),
        api_operation="HMAC-SHA256(column_key, value) reduced mod range_size",
        call_shape="per-value integer day offset in [min_days, max_days]",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null dates unchanged; unparseable cells record a format_error row error; no draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+min_days+max_days",
        provider_version=_V6,
        notes=(
            "Execution handler derives the offset via derive(mask_key, namespace, "
            "value) (execution/_strategies/_date_shift.py::_offsets). The mask key is the "
            "admitted secret; there is no key-free path."
        ),
        mirror_call_sites=("execution/_strategies/_date_shift.py::DateShiftStrategyHandler.run",),
    ),
    DrawSite(
        draw_site_id="mask.bucket_perturb",
        family="source_keyed_hmac",
        call_site="transforms/bucket_perturb.py::_perturb_date",
        entropy_root="mask_key",
        seed_derivation="derive(job_seed, namespace, _canonicalize_source(value_str))",
        api_operation="determinism.derive -> within-bucket offset",
        call_shape="per-value bucket position from the derived digest",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null; no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+bucket_size",
        provider_version=_V6,
    ),
    DrawSite(
        draw_site_id="mask.group_key",
        family="source_keyed_hmac",
        call_site="transforms/group_key.py::apply_group_key",
        entropy_root="mask_key",
        seed_derivation="derive(seed, namespace, source)  # per group-by source bytes",
        api_operation="determinism.derive -> 32-byte group key",
        call_shape="raw_bytes = derive(...); per distinct group source",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="deterministic on source bytes; nulls encode as their source form",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)",
        provider_version=_V6,
    ),
    DrawSite(
        draw_site_id="mask.code_set",
        family="source_keyed_hmac",
        call_site="transforms/code_set.py::_pick_from_seq",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(hmac_key=derive(mask_key, namespace or 'code_set', _KEYED_SALT), "
            "namespace, source, pool_size=hole_candidate_count)"
        ),
        api_operation="determinism.derive_index over the code-set hole candidates",
        call_shape="per value (mask) or per row_index (gen-mode) modular index",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null; no index draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+code_set_id",
        provider_version=_V6,
        notes="Gen-mode keys on row_index instead of source value; both are per-row.",
    ),
    DrawSite(
        draw_site_id="mask.joint_mask_keyed_row",
        family="source_keyed_hmac",
        call_site="reference_tables/_types.py::ReferenceTable.keyed_row",
        entropy_root="mask_key",
        seed_derivation=(
            "hmac_hex(hmac_key, key_value) % row_count, where hmac_key = "
            "derive(mask_key, namespace, _KEYED_ROW_SOURCE) (joint_mask.py:63)"
        ),
        api_operation="HMAC-SHA256 modular index into the id-sorted reference table",
        call_shape="keyed_row(key_value, hmac_key=...)  # per masked key value",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="selection keyed on the masked key value; deterministic",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+reference_table_version",
        provider_version=_V6,
        notes=(
            "keyed_row is the primitive; joint_mask (transforms/joint_mask.py:223) is "
            "the consumer. Deterministic WITHIN a table version only (index shifts if "
            "row_count changes)."
        ),
        mirror_call_sites=("transforms/joint_mask.py::validate_joint_mask_config",),
    ),
    # -- Masking: joint_mask seeded row streams (one per group) --------------
    DrawSite(
        draw_site_id="mask.joint_mask_null_fallback",
        family="numpy_pcg64",
        call_site="transforms/joint_mask.py::_pick_rows_mask",
        entropy_root="mask_key",
        seed_derivation=(
            "seed_bytes_to_int(derive(mask_key, namespace or 'joint_mask', "
            "b'joint_mask/null_fallback/v1' + lp(table) + lp(reference) + "
            "lp('\\x1f'.join(columns)))[:8]); lp = 4-byte big-endian length, then UTF-8"
        ),
        api_operation="numpy.random.default_rng(seed_int).integers",
        call_shape="rng.integers(0, row_count)  # one draw per null key_by value, in row order",
        consumes_variable_draws=False,
        identity="column",
        null_draw_behavior=(
            "draws only for rows whose key_by value is null; non-null keys select by "
            "mask.joint_mask_keyed_row and consume no draw"
        ),
        partitionable=False,
        config_fingerprint_source="namespace_registry(namespace)+table+reference+columns",
        provider_version=f"{_V6}; numpy NEP-19 PCG64",
        notes=(
            "Each group walks its own stream: the table, reference and target columns are in "
            "the derive source, so two groups of one run never pick the same row index. "
            "Stream-positional across null rows, so a partition cannot resume mid-stream."
        ),
    ),
    DrawSite(
        draw_site_id="mask.joint_mask_gen_row",
        family="numpy_pcg64",
        call_site="transforms/joint_mask.py::_pick_rows_gen",
        entropy_root="mask_key",
        seed_derivation=(
            "seed_bytes_to_int(derive(mask_key, namespace or 'joint_mask', "
            "b'joint_mask/gen_row/v1' + lp(table) + lp(reference) + "
            "lp('\\x1f'.join(columns)))[:8]); lp = 4-byte big-endian length, then UTF-8"
        ),
        api_operation="numpy.random.default_rng(seed_int).integers",
        call_shape="rng.integers(0, row_count, size=n)  # whole-frame, independent of source values",
        consumes_variable_draws=False,
        identity="column",
        null_draw_behavior="gen mode ignores key_by; every row draws, nulls included",
        partitionable=False,
        config_fingerprint_source="namespace_registry(namespace)+table+reference+columns",
        provider_version=f"{_V6}; numpy NEP-19 PCG64",
        notes=(
            "Gen mode runs only on the whole-frame route (joint_mask is a cross-row strategy "
            "the chunked and out-of-core routes decline). The stream is positional, so it is "
            "not partitionable."
        ),
    ),
    DrawSite(
        draw_site_id="mask.text_mask_date_shift",
        family="source_keyed_hmac",
        call_site="transforms/text_mask.py::_span_key",
        entropy_root="mask_key",
        seed_derivation=(
            'min_days + (int.from_bytes(span_key[:8], "big") % range_size); '
            "span_key = HMAC-SHA256(mask_key, matched_text)"
        ),
        api_operation="HMAC span key reduced mod range_size",
        call_shape="per-detected-span date offset",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="unparseable spans become the redaction token; no draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+detector+min/max_days",
        provider_version=_V6,
        notes="Free-text detector spans; the span text keys the shift.",
    ),
    # -- Masking: Faker seeded from a source-keyed span ----------------------
    DrawSite(
        draw_site_id="mask.text_mask_faker",
        family="faker_seed_instance",
        call_site="transforms/text_mask.py::_mask_faker",
        entropy_root="mask_key",
        seed_derivation='seed = int.from_bytes(span_key[:4], "big")  # span_key = HMAC(mask_key, text)',
        api_operation="Faker().seed_instance(seed) then provider method()",
        call_shape="fake.seed_instance(seed); method()  # per detected span",
        consumes_variable_draws=True,
        identity="source_value",
        null_draw_behavior="non-matching text untouched; only detected spans draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+detector->faker method",
        provider_version="Faker (seed_instance detaches a per-instance random.Random)",
        notes=(
            "4-byte seed keyspace. Provider draw count varies by provider, but each span "
            "reseeds from its own span key, so output is a pure function of the span text."
        ),
    ),
    # -- Masking: per-group sequential stream --------------------------------
    DrawSite(
        draw_site_id="mask.grouped_series_monotone_walk",
        family="per_group_stream",
        call_site="transforms/grouped_series.py::_apply_monotone_walk",
        entropy_root="mask_key",
        seed_derivation=(
            'int.from_bytes(derive(seed, namespace, str(g).encode("utf-8", '
            'errors="replace"))[:8], "big")  # one seed per group label g'
        ),
        api_operation="numpy.random.default_rng(g_seed).integers, advanced per row in group",
        call_shape="group_rng.integers(step, max_step + 1)  # sequential within a group",
        consumes_variable_draws=False,
        identity="group_key",
        null_draw_behavior="cumcount generator draws nothing; monotone_walk draws per non-first row",
        partitionable=False,
        config_fingerprint_source="namespace_registry(namespace)+group_by+order_by+step bounds",
        provider_version=f"{_V6}; numpy NEP-19 PCG64",
        notes=(
            "The walk is a sequential stream ordered by (group, order_by). A partition "
            "that splits a group cannot reproduce the cumulative sum. cumcount is a "
            "deterministic-no-draw sibling generator in the same module."
        ),
    ),
    # -- Masking: keyed index draws on the global row number -----------------
    DrawSite(
        draw_site_id="mask.windowed_date",
        family="source_keyed_hmac",
        call_site="transforms/windowed_date.py::_draw_offsets",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(seed, namespace, encode_int(2 * r + k), pool_size=span + 1)  "
            "# r = global row number, k = draw 0 or 1; one batch call per draw"
        ),
        api_operation="derive_index_batch (compiled, else the reference kernel) -> index in [0, span]",
        call_shape=(
            "min_days + idx(k=0)  # uniform; min/max of idx(k=0), idx(k=1) offsets for early/late; "
            "no call when span == 0"
        ),
        consumes_variable_draws=True,
        identity="row_index",
        null_draw_behavior="every row draws; anchor is required per row",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+anchor+min/max_days+distribution",
        provider_version=f"{_V6}; windowed_date keyed index draws (2026-11-20)",
        notes=(
            "Keyed on the GLOBAL row number r only, so any split of the rows reproduces the "
            "column. The draw index is part of the source (2r + k), never of the namespace, and "
            "the map is injective. r must be in [0, 2**62) so 2r + 1 fits int64. Replaced a "
            "per-row numpy Generator seeded from derive(seed, namespace, r.to_bytes(8)); output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract). Out-of-core mirror at execution/out_of_core/_mask_group_c.py already "
            "feeds row_index into the derive_index seed."
        ),
        uncertain=True,
        mirror_call_sites=("execution/out_of_core/_mask_group_c.py::group_c_array",),
    ),
)

# The mask.formula site (one Random reseeded per row from the mask key).
MASK_FORMULA_DRAW_SITE = DrawSite(
    draw_site_id="mask.formula",
    family="per_row_reseed",
    call_site="transforms/formula.py::FormulaStrategy.apply",
    entropy_root="mask_key",
    seed_derivation=(
        'digest_r = DeriveContext.for_column(mask_key, "formula/" + identity)'
        '.derive_source("formula/" + identity, r.to_bytes(8, "big")); '
        'rng.seed(int.from_bytes(digest_r, "big"))'
    ),
    api_operation="random.Random reseeded per row, exposed as randint/choice/random/gauss in the scope",
    call_shape="per non-null row: rng.seed(row_seed(r)); safe_eval(expr, make_mask_globals(rng), {'value': v})",
    consumes_variable_draws=True,
    identity="row_index",
    null_draw_behavior="null cells are skipped and derive nothing; every non-null row reseeds, whether or not its branch draws",
    partitionable=True,
    config_fingerprint_source="none (the formula text is not part of the seed)",
    provider_version=f"{_V6}; formula per-row keyed seed (2026-12-03)",
    notes=(
        "Only a formula that names randint, choice, random or gauss draws, and only that case is "
        "keyed. r is the global row number (the leaf position for a nested child). The identity "
        "is the (table, column) identity of the outer column. Replaced one Random per column "
        "seeded from sha256(column|formula); output changed once pre-GA with "
        "SEED_PROTOCOL_VERSION unchanged (see the compatibility contract)."
    ),
)
