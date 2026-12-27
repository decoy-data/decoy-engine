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
        provider_version=f"{_V6}; numpy NEP-19 PCG64; shuffle strategy root (2026-12-26)",
        notes=(
            "Whole-column multiset permutation. A partition sees only its slice, "
            "so it cannot reproduce the global permutation order. Non-deterministic "
            "mode is unkeyed but drawn from the mask key with the job seed and the shared "
            "(table, column) draw identity bound in."
            " Key: the shuffle strategy root of the mask key, where it was the mask key;"
            " output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the"
            " compatibility contract)."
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
        call_site="execution/_strategies/_categorical.py::keyed_categorical_picks#1",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(key=categorical_root, namespace=resolved scope, faker_key_bytes(value), "
            "pool_size=len(categories))  # weighted: pool_size=_WEIGHTED_CDF_RES, then a bisect "
            "over the CDF; the scope is the written or bound namespace, else mask.categorical"
        ),
        api_operation="determinism.derive_index -> index in [0, pool_size)",
        call_shape="categories[derive_index(...)]  # per value; weighted: bisect over CDF",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null and consume no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+categories+weights",
        provider_version=f"{_V6}; categorical strategy root (2026-12-26)",
        notes=(
            "The only mode of a masking categorical rule. The key is faker_key_bytes of the typed "
            "value, so an integer, a float and a text of the same digits are three keys. Both "
            "routes call keyed_categorical_picks: the full-frame handler and the out-of-core "
            "adapter (execution/out_of_core/_mask_group_b.py::categorical_array). "
            "mask.categorical_nondeterministic is not reachable from a supported rule."
            " Key: the categorical strategy root of the mask key, where it was the mask key; "
            "output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
        ),
        mirror_call_sites=("execution/_strategies/_categorical.py::keyed_categorical_picks#2",),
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
        seed_derivation="derive(fpe_root, namespace, FF1_KEY_LABEL)  # per-column AES-256 FF1 key",
        api_operation="NIST SP 800-38G FF1 (10 rounds, AES-256 CBC-MAC PRF; see transforms/_ff1.py)",
        call_shape="fpe_encrypt_value(value, key, tweak)  # per value, format-preserving",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows pass through unmasked; no keyed draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+alphabet/format",
        provider_version=f"{_V6}; fpe strategy root (2026-12-26)",
        notes=(
            "Keyed bijection, NIST SP 800-38G FF1 (Task 5.2, replacing the retired "
            "home-rolled HMAC-SHA256 Feistel). Reversible, but FF1 is unauthenticated: "
            "unmask always reports reversed_unverified for this strategy."
            " Key: the fpe strategy root of the mask key, where it was the mask key;"
            " output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the"
            " compatibility contract)."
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
            "offset_from_index(int.from_bytes(derive(date_shift_root, namespace, value)[:8], "
            '"big") % draw_size)  # the days of the window other than 0, in order'
        ),
        api_operation="HMAC-SHA256(column_key, value) reduced mod draw_size",
        call_shape="per-value integer day offset in [min_days, max_days], never 0",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null dates unchanged; unparseable cells record a format_error row error; no draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+min_days+max_days",
        provider_version=f"{_V6}; date_shift strategy root (2026-12-26); no zero shift (2026-12-27)",
        notes=(
            "Execution handler derives the offset via derive(mask_key, namespace, "
            "value) (execution/_strategies/_date_shift.py::_offsets). The mask key is the "
            "admitted secret; there is no key-free path."
            " Key: the date_shift strategy root of the mask key, where it was the mask key; "
            "output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
        ),
        mirror_call_sites=("execution/_strategies/_date_shift.py::DateShiftStrategyHandler.run",),
    ),
    DrawSite(
        draw_site_id="mask.bucket_perturb",
        family="source_keyed_hmac",
        call_site="transforms/bucket_perturb.py::_perturb_date",
        entropy_root="mask_key",
        seed_derivation=(
            "offset_from_index(int.from_bytes(derive(bucket_perturb_root, namespace, "
            '_canonicalize_source(value_str))[:8], "big") % (bucket_size - 1))'
        ),
        api_operation="determinism.derive -> shift inside the bucket",
        call_shape="per-value shift to a day of the bucket other than the source's own",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null; no derivation",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+bucket_size",
        provider_version=f"{_V6}; bucket_perturb strategy root (2026-12-26); never the own day (2026-12-27)",
        notes=(
            "Key: the bucket_perturb strategy root of the mask key, where it was the mask "
            "key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.group_key",
        family="source_keyed_hmac",
        call_site="transforms/group_key.py::apply_group_key",
        entropy_root="mask_key",
        seed_derivation="derive(group_key_root, namespace, source)  # per group-by source bytes",
        api_operation="determinism.derive -> 32-byte group key",
        call_shape="raw_bytes = derive(...); per distinct group source",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="deterministic on source bytes; nulls encode as their source form",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)",
        provider_version=f"{_V6}; group_key strategy root (2026-12-26)",
        notes=(
            "Key: the group_key strategy root of the mask key, where it was the mask key; "
            "output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.code_set",
        family="source_keyed_hmac",
        call_site="transforms/code_set.py::_pick_from_seq",
        entropy_root="mask_key",
        seed_derivation=(
            "mask: int(hmac_hex(derive(code_set_root, namespace or 'code_set', _KEYED_SALT), "
            "source_text)[:8], 16) % hole_candidate_count; "
            "gen: derive_index(code_set_root, namespace, faker_key_bytes(value, surrogatepass), "
            "pool_size=corpus size, or the chapter's candidates when chapter_preserve)"
        ),
        api_operation=(
            "mask: HMAC-SHA256 hex digest reduced modulo the hole candidates; "
            "gen: determinism.derive_index over the corpus"
        ),
        call_shape=(
            "per distinct source value: seq[hole_resolve(index, position)]['code']  "
            "# mask keys on the text of the value, gen on its typed bytes"
        ),
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="null rows emit null; no index draw",
        partitionable=True,
        config_fingerprint_source=(
            "namespace_registry(namespace)+code_set_id+corpus+mode+chapter_preserve"
        ),
        provider_version=f"{_V6}; code_set strategy root (2026-12-26)",
        notes=(
            "Both modes key on the source value and never on a row. Mask mode picks from the "
            "corpus minus the input's own code. Gen mode (MASK-VALUE-KEYED S4) keys on the full "
            "mask key and the typed value bytes, so integer 7 and the text '7' are two keys; a "
            "column with few distinct values gives few distinct codes. The gen draw is "
            "transforms/code_set.py::_pick_gen."
            " Key: the code_set strategy root of the mask key, where it was the mask key;"
            " output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the"
            " compatibility contract)."
        ),
        mirror_call_sites=("transforms/code_set.py::_pick_gen",),
    ),
    DrawSite(
        draw_site_id="mask.joint_mask_keyed_row",
        family="source_keyed_hmac",
        call_site="reference_tables/_types.py::ReferenceTable.keyed_row",
        entropy_root="mask_key",
        seed_derivation=(
            "hmac_hex(hmac_key, key_value) % row_count, where hmac_key = "
            "derive(joint_mask_root, namespace, _KEYED_ROW_SOURCE) (joint_mask.py:63)"
        ),
        api_operation="HMAC-SHA256 modular index into the id-sorted reference table",
        call_shape="keyed_row(key_value, hmac_key=...)  # per masked key value",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="selection keyed on the masked key value; deterministic",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+reference_table_version",
        provider_version=f"{_V6}; joint_mask strategy root (2026-12-26)",
        notes=(
            "keyed_row is the primitive; joint_mask (transforms/joint_mask.py:223) is "
            "the consumer. Deterministic WITHIN a table version only (index shifts if "
            "row_count changes)."
            " Key: the joint_mask strategy root of the mask key, where it was the mask"
            " key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see"
            " the compatibility contract)."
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
            "seed_bytes_to_int(derive(joint_mask_root, namespace or 'joint_mask', "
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
        provider_version=f"{_V6}; numpy NEP-19 PCG64; joint_mask strategy root (2026-12-26)",
        notes=(
            "Each group walks its own stream: the table, reference and target columns are in "
            "the derive source, so two groups of one run never pick the same row index. "
            "Stream-positional across null rows, so a partition cannot resume mid-stream."
            " Key: the joint_mask strategy root of the mask key, where it was the mask"
            " key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see"
            " the compatibility contract)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.joint_mask_gen_row",
        family="numpy_pcg64",
        call_site="transforms/joint_mask.py::_pick_rows_gen",
        entropy_root="mask_key",
        seed_derivation=(
            "seed_bytes_to_int(derive(joint_mask_root, namespace or 'joint_mask', "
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
        provider_version=f"{_V6}; numpy NEP-19 PCG64; joint_mask strategy root (2026-12-26)",
        notes=(
            "Gen mode runs only on the whole-frame route (joint_mask is a cross-row strategy "
            "the chunked and out-of-core routes decline). The stream is positional, so it is "
            "not partitionable."
            " Key: the joint_mask strategy root of the mask key, where it was the mask"
            " key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see"
            " the compatibility contract)."
        ),
    ),
    DrawSite(
        draw_site_id="mask.text_mask_date_shift",
        family="source_keyed_hmac",
        call_site="transforms/text_mask.py::_span_key",
        entropy_root="mask_key",
        seed_derivation=(
            'offset_from_index(int.from_bytes(span_key[:8], "big") % draw_size); '
            "span_key = HMAC-SHA256(text_mask_root, matched_text)"
        ),
        api_operation="HMAC span key reduced mod draw_size",
        call_shape="per-detected-span date offset, never 0",
        consumes_variable_draws=False,
        identity="source_value",
        null_draw_behavior="unparseable spans become the redaction token; no draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+detector+min/max_days",
        provider_version=f"{_V6}; text_mask strategy root (2026-12-26); no zero shift (2026-12-27)",
        notes=(
            "Free-text detector spans; the span text keys the shift."
            " Key: the text_mask strategy root of the mask key, where it was the mask"
            " key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see"
            " the compatibility contract)."
        ),
    ),
    # -- Masking: Faker seeded from a source-keyed span ----------------------
    DrawSite(
        draw_site_id="mask.text_mask_faker",
        family="faker_seed_instance",
        call_site="transforms/text_mask.py::_mask_faker",
        entropy_root="mask_key",
        seed_derivation='seed = int.from_bytes(span_key[:4], "big")  # span_key = HMAC(text_mask_root, text)',
        api_operation="Faker().seed_instance(seed) then provider method()",
        call_shape="fake.seed_instance(seed); method()  # per detected span",
        consumes_variable_draws=True,
        identity="source_value",
        null_draw_behavior="non-matching text untouched; only detected spans draw",
        partitionable=True,
        config_fingerprint_source="namespace_registry(namespace)+detector->faker method",
        provider_version="Faker (seed_instance detaches a per-instance random.Random); text_mask strategy root (2026-12-26)",
        notes=(
            "4-byte seed keyspace. Provider draw count varies by provider, but each span "
            "reseeds from its own span key, so output is a pure function of the span text."
            " Key: the text_mask strategy root of the mask key, where it was the mask"
            " key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see"
            " the compatibility contract)."
        ),
    ),
    # -- Masking: per-group sequential stream --------------------------------
    DrawSite(
        draw_site_id="mask.grouped_series_monotone_walk",
        family="per_group_stream",
        call_site="transforms/grouped_series.py::_apply_monotone_walk",
        entropy_root="mask_key",
        seed_derivation=(
            'int.from_bytes(derive(grouped_series_root, namespace, str(g).encode("utf-8", '
            'errors="replace"))[:8], "big")  # one seed per group label g'
        ),
        api_operation="numpy.random.default_rng(g_seed).integers, advanced per row in group",
        call_shape="group_rng.integers(step, max_step + 1)  # sequential within a group",
        consumes_variable_draws=False,
        identity="group_key",
        null_draw_behavior="cumcount generator draws nothing; monotone_walk draws per non-first row",
        partitionable=False,
        config_fingerprint_source="namespace_registry(namespace)+group_by+order_by+step bounds",
        provider_version=f"{_V6}; numpy NEP-19 PCG64; grouped_series strategy root (2026-12-26)",
        notes=(
            "The walk is a sequential stream ordered by (group, order_by). A partition "
            "that splits a group cannot reproduce the cumulative sum. cumcount is a "
            "deterministic-no-draw sibling generator in the same module."
            " Key: the grouped_series strategy root of the mask key, where it was the mask "
            "key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
        ),
    ),
    # -- Masking: keyed index draws on the global row number -----------------
    DrawSite(
        draw_site_id="mask.windowed_date",
        family="source_keyed_hmac",
        call_site="transforms/windowed_date.py::_draw_offsets",
        entropy_root="mask_key",
        seed_derivation=(
            "derive_index(windowed_date_root, namespace, encode_int(2 * r + k), pool_size=span + 1)  "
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
        provider_version=f"{_V6}; windowed_date keyed index draws (2026-11-20); windowed_date strategy root (2026-12-26)",
        notes=(
            "Keyed on the GLOBAL row number r only, so any split of the rows reproduces the "
            "column. The draw index is part of the source (2r + k), never of the namespace, and "
            "the map is injective. r must be in [0, 2**62) so 2r + 1 fits int64. Replaced a "
            "per-row numpy Generator seeded from derive(seed, namespace, r.to_bytes(8)); output "
            "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
            "contract). Out-of-core mirror at execution/out_of_core/_mask_group_c.py already "
            "feeds row_index into the derive_index seed."
            " Key: the windowed_date strategy root of the mask key, where it was the mask "
            "key; output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the "
            "compatibility contract)."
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
        "seed_of[k] = int.from_bytes(DeriveContext.for_column(root, namespace)"
        ".derive_sources(namespace, keys)[i], 'big') for each distinct key "
        "k = faker_key_bytes(cell, surrogatepass); rng.seed(seed_of[k])  "
        "# root = the 32-byte formula strategy root; "
        "namespace = the written or bound scope, else mask.formula"
    ),
    api_operation=(
        "random.Random reseeded before each populated cell from its value's seed, exposed as "
        "randint/choice/random/gauss in the scope"
    ),
    call_shape=(
        "per non-null cell: rng.seed(seed_of[key(cell)]); "
        "safe_eval(expr, make_mask_globals(rng), {'value': v})  # one seed per distinct value"
    ),
    consumes_variable_draws=True,
    identity="source_value",
    null_draw_behavior=(
        "null cells skip evaluation and derive nothing; a formula that names no draw function "
        "derives no seed and needs no key"
    ),
    partitionable=True,
    config_fingerprint_source=(
        "namespace_registry(namespace), else mask.formula; the formula text drives evaluation "
        "and is not part of the seed"
    ),
    provider_version=f"{_V6}; formula value-keyed seed (S5, 2026-12-20); formula strategy root (2026-12-26)",
    notes=(
        "Only a formula that names randint, choice, random or gauss draws, and only that case is "
        "keyed. The seed depends on the key, the scope and the value, never on a row, a table, a "
        "column or a nested rule index; row_numbers only locate an evaluation error. A nested "
        "child keys on its leaf value the same way. Replaced the per-row seed derived from the "
        "row number (2026-12-20); output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged "
        "(see the compatibility contract)."
        " Key: the formula strategy root of the mask key, where it was the mask key; output "
        "changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility "
        "contract)."
    ),
)
