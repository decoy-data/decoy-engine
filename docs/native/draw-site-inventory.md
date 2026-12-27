# RNG draw-site inventory (native columnar-streaming program)

Status: record

This is the exhaustive catalog of every place the engine consumes randomness
to produce masked or generated output. It is the evidence base for the native
columnar-streaming determinism protocol (Task 0.3), which must reproduce each
site's byte sequence exactly. The machine-checkable companion, one `DrawSite`
entry per section here, lives in
`src/decoy_engine/execution/native/_determinism_protocol.py` (`DRAW_SITES`),
and `tests/native/test_draw_site_inventory_coverage.py` fails if a new
strategy, generation kind, or RNG-bearing file escapes the catalog.

This task adds a catalog, a data list, and a test only. It changes no masking
or generation behavior.

## How to read a site

Each site records the fields Task 0.3 versions by. The load-bearing ones:

- `seed_derivation`: the exact expression that seeds the draw today, verbatim
  from the code. This is what the protocol preserves.
- `call_shape`: whole-column (`permutation(n)`, `choices(k=n)`) versus per-row
  (`derive_index(...)`, `row_int(family, i)`).
- `identity`: what a single draw is keyed on (`row_index`, `source_value`,
  `group_key`, or `column` for a whole-column stream).
- `partitionable`: whether a partitioned or batched pass can reproduce the same
  value for a given output row as one serial pass.

### The partitionability rule

A site is partitionable when a row's output is a pure function of that row's
own key. Two shapes are NOT partitionable:

1. Whole-column streams (`permutation(n)`, `choices(k=n)`, `default_rng.random(n)`,
   `integers(size=n)`). Row `i`'s value depends on the position of every earlier
   draw in one stream, and a partition boundary breaks that ordering.
2. Per-group sequential streams (a monotone walk accumulated across a group).
   Splitting a group across partitions loses the running state.

Per-row source-keyed derivations (the whole `source_keyed_hmac` family) and
per-row-reseeded streams (reseeded from a stable per-row identity) ARE
partitionable.

## Summary

- 51 catalogued draw sites (plus 45 mirror call sites: the pandas substrate,
  the out-of-core batched path, the delegation handlers, and the 9 identifier
  provider adapters).
- 33 partitionable, 18 not.
- Family breakdown: `source_keyed_hmac` 20, `numpy_pcg64` 11, `faker_seed_instance`
  6, `python_mt19937` 6, `per_row_reseed` 3, `position_keyed_aes` 3,
  `per_group_stream` 1, `gen_derive_context` 1.
- GP2 (2026-09-17) added `gen.faker_pool_build` / `gen.faker_pool_selection`: a
  generation-local pool bridge for a closed allowlist of scalar `faker_type`
  columns (`generation/_faker_pool.py`), separate from the V2 PoolBuilder seam
  `gen.pool_build_faker` / `gen.pool_nondeterministic` serve.
- 1 site flagged uncertain: `mask.windowed_date` (the draw keys on the row number,
  so partitionability depends on the native executor pinning a global row number;
  see that section).

### Three keyed primitives

Every `source_keyed_hmac` site derives from one of three primitives in
`decoy_engine.determinism._derive`, all built on the same HKDF-SHA256 +
HMAC-SHA256 envelope:

- `derive(seed, namespace, source)`: the 32-byte digest (used raw or hex).
- `derive_index(seed, namespace, source, *, pool_size)`: the digest reduced to
  an index in `[0, pool_size)`.
- `derive_value(seed, namespace, source, *, domain)`: `domain.from_bytes(derive(...))`,
  a domain-typed wrapper the `providers_v2` identifier adapters use.

The determinism envelope for every keyed site is HKDF-SHA256 (RFC 5869) extract
plus HMAC-SHA256 (RFC 2104) with `SEED_PROTOCOL_VERSION = 7` mixed into the HMAC
input, implemented in `decoy_engine.determinism._derive`. numpy sites follow the
NEP-19 `default_rng` (PCG64) seed-stability contract; Python sites use the
CPython Mersenne Twister via `random.Random`.

## Two determinism roots

The engine keys masked output and generated output from two different roots,
both named honestly in the catalog's `entropy_root` field.

- Masking: `entropy_root = mask_key`. `StrategyContext.mask_key` is the 8-byte
  `job_seed` verbatim when no KeyProvider secret is configured (the pre-GA
  path), or a 32-byte HKDF root derived from a real secret (DE-02). `derive`
  and `derive_index` accept both lengths.
- Generation: `entropy_root = job_seed`. The 8-byte generation seed is threaded
  as `seed` and turned into per-column, per-family, per-row material by
  `GenDeriveContext` (`generators/derivation.py`), which is itself catalogued as
  the `gen_derive_context` substrate.

---

## Family: source_keyed_hmac (21 sites)

The HMAC/HKDF digest IS the pseudo-randomness. There is no RNG object and no
stream position. Every site keys on the source value (or, for `code_set` in
generation mode, the row index) and is therefore partitionable: a batch
reproduces a row's output from that row's key alone. This family is the reason
the out-of-core route already works, and it is the shape the native executor
should push everything else toward.

### mask.hash
`kernel/_scalar.py:75`. `derive(seed, namespace, canonicalize_derive_source(value))`,
emitted as `.hex()[:truncate]`. Joinability-preserving. Null/NaN rows emit null
and consume no derivation.

### mask.tokenize
`execution/_strategies/_tokenize.py:124` (MG-5 reversible tokenization). V0 is
string-only: a coded, value-free `tokenize_requires_string_dtype` preflight rejects
any source column that is not string/object dtype, which sidesteps every OTHER
`mask.hash` canonicalization branch (int-null-widening, float, tz-naive datetime)
entirely -- none of those dtypes ever reaches this handler. Within that string-only
domain, the fresh surrogate is drawn from an NFC-normalized value, like `mask.hash`'s
own string branch (`_canonicalize_source`), not a raw `str(value)`:
`derive(K_tok, namespace, nfc_normalize(str(value)).encode())`, emitted as
`'tok_' + .hex()[:32]`, where `K_tok = derive(mask_key, namespace, b'tokenize-key/v1'
|| len(scope) || scope)` binds the vault's own `derivation_scope` (B-6 D2: two vaults
tokenize apart, and a token payload is never a `mask.hash` output). The `(plaintext, token)` pair -- `plaintext` is the SAME
NFC-normalized string the token derives from -- is then recorded in the platform
token vault; the vault is EXTERNAL STATE and its `lookup_existing` may override the
freshly drawn token with a previously stored one (the vault is the identity
boundary). Null/NaN rows emit null and consume no derivation. `tokenize` is never
native-routed (no compiled kernel; per-cell vault callback), so this site is
catalogued for totality/audit, not a native draw. Wiring the full per-value
`_canonicalize_source` dispatch (lifting the string-only restriction) is a tracked
V1 follow-up.

### mask.email_mask
`execution/_strategies/_email_mask/_handler.py::_token` (opt-in address mask).
Text cells only (`email_mask_requires_text` otherwise). `derive(K, namespace,
token_input(NFC(cell)))` under the per-`keep` subkey `K = derive(mask_key,
namespace, b"\xff\x10email_mask/key/v1" || len(keep) || keep)` (`mask_key` is
the `email_mask` strategy root), emitted as
`.hex()[:20]` followed by `@` and a domain that takes no draw. Null rows emit
null and consume no derivation. No native operator, so catalogued for
totality and audit.

### mask.ip_prefix
`execution/_strategies/_ip_prefix/_handler.py::_masked` (opt-in address mask).
Text cells only (`ip_prefix_requires_text` otherwise). Per kept prefix with
scope bytes `S`: a host part of 20 bits or more is FF1 under `derive(mask_key,
namespace, b"\xff\x10ip_prefix/key/v1")`, a shorter one the rank of AES-256 blocks
under `derive(mask_key, namespace, b"\xff\x10ip_prefix/table/v1" || S)`, where
`mask_key` is the `ip_prefix` strategy root. Null rows
emit null and consume no derivation. No native operator, so catalogued for
totality and audit.

### mask.categorical_deterministic
`execution/_strategies/_categorical.py::keyed_categorical_picks`. The only mode of a masking
categorical rule. Uniform path:
`derive_index(mask_key, namespace, faker_key_bytes(value), pool_size=len(categories))`, then
`categories[index]`. Weighted path: `derive_index(..., pool_size=_WEIGHTED_CDF_RES)` then a bisect
over the CDF. The key is the typed value, so an integer, a float and a text of the same digits are
three keys, and the scope is the written or bound namespace, else `mask.categorical`. Mirror: the
out-of-core categorical kernel (`execution/out_of_core/_mask_group_b.py::categorical_array`)
calls the same function.

### mask.fpe
`transforms/fpe.py:349`. NIST SP 800-38G FF1 (AES-256, Algorithms 5/6; Task 5.2,
2026-09-11, replaced the earlier home-rolled 8-round HMAC-SHA256 Feistel
entirely); the per-column key is `derive(mask_key, namespace, FF1_KEY_LABEL)`,
and the tweak is the pinned wire format from `transforms.fpe.build_ff1_tweak`.
A keyed bijection (reversible) under the deployable profile's domain floor
(`radix ** length >= FF1_MIN_DOMAIN`); below the floor `_permute` fails closed
(`FpeUnencryptableError`) rather than emitting an undefined-security output.
Out-of-core mirror at `_mask_group_b.py:132`.

### mask.date_shift
`execution/_strategies/_date_shift.py:303`.
`offset_from_index(derive(mask_key, namespace, value)[:8] % draw_size)`, an
HKDF-then-HMAC-SHA256 keyed offset: the index picks one day of the window
other than 0 (`transforms/date_shift.py`). The mask key is the admitted secret; there
is no key-free path.

### mask.bucket_perturb
`transforms/bucket_perturb.py:119`. `derive(job_seed, namespace, _canonicalize_source(value_str))`
reduced mod `bucket_size - 1` picks one day of the bucket other than the source's own.

### mask.group_key
`transforms/group_key.py:171`. `derive(seed, namespace, source)` per distinct
group-by source, giving a 32-byte group key. Generation reuses the same call
(the `group_key` generation kind maps here).

### mask.categorical_nondeterministic
`execution/_strategies/_categorical.py::_positional_picks`. Seeded and position-keyed: the
positional PRF of `ctx.row_offset + i` under `ctx.mask_key` and `plan.namespace` (site code 2,
`determinism/_positional_prf.py`), reduced modulo `len(categories)` per non-null row, one batch call
per column (weighted configs reduce modulo `_WEIGHTED_CDF_RES` and use the shared CDF, as the
deterministic site does). `i` is the
ordinal within the frame the handler receives: the physical row for a plain whole-frame table,
the match ordinal under `when:`, the synthetic-frame ordinal under FK orphan remapping. The
output does not depend on the source value, only on its nullness. Partitionable by row
ordinal. The chunked and resident native route (`execution/native/_categorical_ext.py`,
`native_categorical_positional`) calls `derive_position_index_batch` over the same row numbers
and reproduces the oracle byte for byte.

### mask.code_set
`transforms/code_set.py::_pick_from_seq` (mask mode) and `transforms/code_set.py::_pick_gen`
(gen mode). Both modes key on the source value and never on a row.

- Mask: `int(hmac_hex(derive(mask_key, namespace or 'code_set', _KEYED_SALT), source_text)[:8], 16)
  % hole_candidate_count`, resolved against the corpus minus the input's own code.
- Gen: `derive_index(mask_key, namespace, faker_key_bytes(value, surrogatepass), pool_size)` over
  the corpus, or over the source chapter's candidates with `chapter_preserve`. Integer 7 and the
  text `'7'` are two keys, and a column with few distinct values gives few distinct codes.

Both are per distinct value and partitionable.

### mask.joint_mask_keyed_row
`reference_tables/_types.py:87`. `keyed_row` selects a row at
`HMAC(hmac_key, key_value) % row_count` over the id-sorted reference table, with
`hmac_key = derive(mask_key, namespace, _KEYED_ROW_SOURCE)` (the joint_mask
consumer at `transforms/joint_mask.py:223`). Deterministic WITHIN a table
version only: the modular index shifts if `row_count` changes.

### mask.text_mask_date_shift
`transforms/text_mask.py:308`. A detected free-text date span shifts by
`offset_from_index(int.from_bytes(span_key[:8]) % draw_size)`, never 0, where the
span key is `HMAC-SHA256(mask_key, matched_text)`. The span text keys the shift.

### mask.faker
`execution/_strategies/_faker.py::FakerStrategyHandler.run`. The masking `faker` strategy with a
pool provider. Every cardinality mode is keyed on the source value under the mask key, and
`deterministic: false` is refused. The value-visible draw is the pool SELECTION. Each distinct
source value gets a home slot `derive_index(mask_key, namespace, faker_key_bytes(source),
pool.size)` through `derive_pool_indices`.

- `reuse` delivers the home slot.
- `unique` and `match_source_cardinality` place the whole distinct set one to one with
  `place_one_to_one`, in the order `derive(faker_root, 'faker/one-to-one-order', purpose source + namespace + key bytes)`, and
  refuse with `uniqueness_impossible` when the pool holds fewer distinct values than sources.
- `scale_source_cardinality` keeps the home slots and checks the whole set first.

No row receives its own source value. Each home slot goes through `keyed_slots`, which redraws a
self-pick under the namespace plus `/computed:own-value` over the slots that are left. A slot that
was already allowed keeps its first index. The native route reaches it through `run_kernel_step`.
The protocol provider for this site emulates the first draw only, not the redraw. A refusal on the
native route names no table or column.

The pool BUILD is `gen.pool_build_faker_keyed`, derived from the mask key. The site is
partitionable for `reuse` only: the three set-level modes read the whole distinct set, so a route
that splits the column must see all of it, and the out-of-core route declines `unique` and
`match_source_cardinality`. The non-deterministic selection, `mask.faker_nondeterministic`, is
not reachable from a supported rule.

### mask.faker_computed_value
`execution/_strategies/_faker_positional.py::computed_mask_draw`. The masking `faker`
strategy, deterministic mode, on `random_int_range` and `random_choice`. These providers
have no pool: the value is a pure function of its key. Row value is
`derive_index(mask_key, selection_namespace + '/computed:' + provider, faker_key_bytes(source),
pool_size=count)`, mapped to `lo + index * step` or `elements[index]`. A null source
re-emits null and consumes no derivation. Partitionable by source value.

No row receives its own source value. A self-pick is redrawn through `keyed_slots` under the
namespace plus `/computed:own-value`, over the values that are left. The native route reaches it
through `deterministic_computed_array`. The protocol provider for this site emulates the first
draw only, not the redraw. A refusal on the native route names no table or column.

### mask.faker_computed_position
Same function, non-deterministic reuse mode on `random_int_range` and `random_choice`.
Keyed on `job_seed` and the row number `row_offset + i` through the positional PRF (site code 3), with the same index mapping. The key
is `job_seed`, not `mask_key`: the mode generates values and does not re-identify a source
value. A null row keeps its row number. Partitionable by global row number.

### mask.faker_computed_uuid_value
Same function, deterministic mode on `uuid`. Takes 16 bytes of
`derive(mask_key, selection_namespace + '/computed:uuid', faker_key_bytes(source))` and sets the
RFC 9562 version 4 and variant bits. Equal sources give equal uuids under one mask key.
Partitionable by source value.

### mask.faker_computed_uuid_position
Same function, non-deterministic reuse mode on `uuid`. Keyed on `job_seed` and
`encode_int(row_offset + i)` through the hash kernel (still HMAC, not the positional PRF), same uuid
formatting. Partitionable by global row number.

### mask.faker_nondeterministic
`execution/_strategies/_faker.py:114`. Position-keyed on `job_seed`, for non-deterministic
`cardinality_mode: reuse`. Row `g` takes
`pool.values[i]`, where `i` is the positional PRF of `g` under `job_seed` and the selection
namespace (site code 1, `determinism/_positional_prf.py`), reduced modulo `pool.size`, and `g = ctx.row_offset + i` and `i` is the row's ordinal in the frame the handler
receives: the physical row for a whole-frame table, the match ordinal under `when:`, the
synthetic-frame ordinal under FK orphan remapping, the flattened leaf ordinal for a nested
child. The source value is
ignored; a null row keeps its ordinal and emits null. The selection namespace is the
configured `namespace`, else `faker-nd/{len(table)}:{table}/{len(column)}:{column}`
(length-prefixed so path-like names cannot collide; a nested child uses the outer column).
`None` and `""` both mean "not configured". The pool is built exactly as before, from the
original namespace; the selection namespace never reaches the build. The key is `job_seed`,
not `mask_key`: non-deterministic mode generates fresh values and does not re-identify a
source value. Partitionable by row ordinal. The whole-frame oracle is the reference; the
chunked native route mirrors it in `execution/native/draw/_faker_array.py`
(`sample_faker_array_positional`), which calls `derive_position_index_batch` over a dense `uint64`
row-number array `[row_offset, row_offset + n)` with `root=job_seed`, so every chunk reproduces
the whole-frame draw from its global offset. The mirror runs only for string-output providers
in the C1 allowlist, with an explicit `pool_size` and no `when:`.

### gen.pool_deterministic
`generation/pool/_sampler.py:225`.
`derive_index(seed, namespace, canonical, pool_size)` per non-null source row.
The bundle path (`_sampler.py:355`) and the pool adapter
(`generation/pool/_pool_adapter.py:156`) share the same per-row derive.

### gen.identifier_deterministic
`providers_v2/identifiers/_ssn.py:159`. The 9 synthetic-identifier adapters
(`ssn`, `npi`, `ein`, `iban`, `pan`, `icd10`, `mrn`, `ndc`, `cusip`) share this
shape:
`derive_value(seed=spec.seed, namespace=spec.namespace, source=canonical, domain=SsnDomain(rng_config=spec.extra))`,
where `derive_value(seed, ns, src, domain) = domain.from_bytes(derive(seed, ns, src))`.
Per-row source-keyed, so partitionable. These adapters are `poolable=False`
(`generate_batch` raises in deterministic mode), so they are NOT subsumed by
`gen.pool_deterministic`: each is a genuinely separate per-row site. `spec.seed`
carries `mask_key` on the masking side and `job_seed` on pure generation, both
valid `derive` IKM lengths. Wired into output via the provider registry
(`generation/pool/_builder.py` for the non-deterministic build path,
`composite/_provider.py` imports `NpiDomain`). Mirrors: the other 8 adapters'
`derive_value` call.

### mask.windowed_date (UNCERTAIN)
`transforms/windowed_date.py::_draw_offsets`. For global row
number `r` and draw `k` (0, or 1 for the second draw of `early`/`late`) the offset is
`min_days + derive_index(seed, namespace, encode_int(2 * r + k), pool_size=span + 1)`,
one batch call per draw through the pool sampler's index kernel (compiled when the
companion is installed, the reference kernel otherwise, same bytes). `early` takes the
smaller of the two offsets, `late` the larger. A zero-width window draws nothing. The
draw index is part of the source, never of the namespace, and `(r, k) -> 2r + k` is
injective. `r` must be in `[0, 2**62)`, so `2r + 1` fits int64; anything else raises
`windowed_date_row_number_out_of_range`. Before GEN-WINDOWED-BATCH S2 this site built a
fresh `default_rng` per row from `derive(seed, namespace, i.to_bytes(8, "big"))`; output
changed once, pre-GA, with `SEED_PROTOCOL_VERSION` unchanged. Partitionable ONLY if the
native executor preserves the same global row number under partitioning. The out-of-core
mirror (`execution/out_of_core/_mask_group_c.py`) already feeds a row index into the
derive seed. Flagged uncertain for that reason.

---

## Family: numpy_pcg64 (10 sites)

Draws from a `numpy.random.Generator` (`default_rng`, PCG64). Most are
whole-column vector draws and are therefore NOT partitionable.

### mask.shuffle
`execution/_strategies/_shuffle.py:80`. Whole-column, multiset-preserving
permutation. Seed:
`int.from_bytes(derive(mask_key, plan.namespace, column.encode("utf-8"))[:8], "big")`,
then `default_rng(seed).permutation(len(non_na_values))`. NOT partitionable: a
partition sees only its slice and cannot reproduce the global permutation order.
Nulls are excluded before the draw. Non-deterministic mode is unkeyed but still
drawn from the mask key: namespace `UNKEYED_SHUFFLE_NAMESPACE`, source
`job_seed.hex() + "/" + context_draw_identity(ctx, column)`. The identity is
`<len>:<current_table>/<len>:<nested_outer_column or column>`, the same one
non-deterministic Faker's default selection namespace uses (`execution/_adapter.py`),
and an empty `current_table` fails closed with `faker_positional_table_unknown`.

### gen.null_probability
`generation/synthesize.py:516`.
`np.random.default_rng(GenDeriveContext.for_column(...).base_int("np")).random(n) < null_prob`.
This one draw IS the null decision: one float per row from a single contiguous
stream, so row `i` depends on `n` and stream position. NOT partitionable. V1
mirror at `generators/columns.py:221`.

### gen.distribution_snapshot
`generators/_distribution.py:141`. `default_rng(col_seed)` then whole-column
`choice(k, size=num_rows, p=probs)`, `uniform(lo, hi)`, or `random(num_rows)`.
Numeric, categorical, and datetime samplers all draw whole-column vectors
(`:141`, `:266`, `:386`). NOT partitionable.

### gen.distribution
`generation/kinds/_parametric.py:67`. `default_rng(base_int("dist"))` then, per batch,
`random(size)` (uniform), scaled and shifted by separate ufuncs so there is no fused multiply-add,
with an optional `np.clip` to `min`/`max`. The `dist` family is separate
from `np` so the value stream never shares uniforms with `gen.null_probability`. Draws of sizes
k and n-k concatenate to one draw of n, so batching does not change values. NOT partitionable.

### gen.pool_nondeterministic
`generation/pool/_sampler.py:122`.
`np.random.default_rng(int.from_bytes(seed, "big"))` then
`integers(0, pool.size, size=n)` or `permutation(...)[:k]`. Seeded but
stream-positional across the whole output, so NOT partitionable.

### gen.faker_pool_selection
`generation/_faker_pool.py:192`. GP2's generation-local pool REUSE selection:
`selection_seed = GenDeriveContext.for_column(...).family_bytes("faker_pool_selection")[:8]`
seeds `default_rng` for `integers(0, pool.size, size=n)` -- mechanically the same
whole-column draw as `gen.pool_nondeterministic`, but keyed from the column's OWN
`GenDeriveContext` root rather than `job_seed` directly, so two pooled columns
with different config never collapse onto one selection stream. Seeded but
stream-positional, so NOT partitionable. Mirror: `generation/pool/_sampler.py:136`.

### gen.computed_draw
`generation/stream/_computed_draw.py::ComputedDrawStream`. Generate-side `uuid4`, `random_int`,
`random_element` and `provider: uuid`, `random_int_range`, `random_choice`. One
`PCG64(GenDeriveContext.base_int("draw"))` per column; each value takes a fixed number of raw
64-bit words (uuid two, the others one), so row `r` starts at word `r * words`. A batch restores
the saved state, calls `advance(offset * words)` and reads `size * words` words. Index is
`word % count`. Partitionable by global row number.

### gen.composite_member_draw
`generation/composite/_frames.py::RowLatents.build`. One `derive(seed, namespace, frame)` per framed
row, read as four big-endian 64-bit words that select the members of a keyed composite (address,
person, name_email, custom). A null frame draws nothing. When masking, a member whose first pick
equals the cell's own source value takes one redraw under `namespace + OWN_SUFFIX`
(`RowLatents.latent`, the mirror call site). Keyed on the source frame, so partitionable.

### gen.identifier_nondeterministic
`providers_v2/identifiers/_ssn.py:165`. Every identifier adapter has two unseeded
`np.random.default_rng()` draws: one in `generate()` (per row) and one in
`generate_batch()` (per batch), across all 9 adapters. Non-deterministic by the
S4 random-by-default contract: output differs run to run, so NOT partitionable.
Mirrors: the second `generate_batch` draw and the other 8 adapters.

### gen.composite_build_pool
`generation/composite/_provider.py:116`.
`np.random.default_rng(int.from_bytes(seed, "big"))` (seed = `spec.seed` or
`b"\x00" * 8`) drawing `integers` and `bytes(8)` to fill a bundle value pool
before sampling. Build-side, not per output row. Mirrors: `_name_email.py:134`,
`_custom.py:206`, `_address.py:96`, `_person.py:142`.

---

### mask.joint_mask_null_fallback
`transforms/joint_mask.py:376`. In mask mode a row whose `key_by` value is null has no key to
select by, so it draws a reference row index from one seeded stream: `default_rng(seed)
.integers(0, row_count)` per null row, in row order. The seed is
`seed_bytes_to_int(derive(mask_key, namespace or "joint_mask", source)[:8])` with
`source = b"joint_mask/null_fallback/v1" + lp(table) + lp(reference) + lp("\x1f".join(columns))`
and `lp` a 4-byte big-endian length followed by UTF-8. Each group (table, reference, target
columns) walks its own stream. NOT partitionable: the draws are positional across the null rows.
Non-null keys select by `mask.joint_mask_keyed_row` and draw nothing here.

### mask.joint_mask_gen_row
`transforms/joint_mask.py:415`. In gen mode every row draws its reference row index independent of
the source: `default_rng(seed).integers(0, row_count, size=n)`, seeded like the null fallback with
the label `b"joint_mask/gen_row/v1"`. NOT partitionable (one positional stream per group). Gen mode
runs only on the whole-frame route: `joint_mask` is a cross-row strategy that the chunked and
out-of-core routes decline.

## Family: python_mt19937 (6 sites)

Draws from a stdlib `random.Random`. All three advance one stream across the
column (whole-column `choices(k=n)` or a per-row `choice`/`choices` loop on a
single instance), so none is partitionable: a partition cannot resume a Python
RNG mid-stream.

### gen.categorical
`generation/synthesize.py:388`.
`random.Random(GenDeriveContext.for_column(...).base_int("py")).choices(cats, weights=weights, k=n)`:
one whole-column call. V1 mirror at `generators/columns.py:412`.

### gen.lookup
`generation/kinds/_lookup.py:254`. The `gen.categorical` call over a pinned lookup list:
`random.Random(GenDeriveContext.for_column(...).base_int("py")).choices(values, weights=weights, k=n)`,
one whole-column call. The seed fingerprint holds the file's content digest from the plan, never its
path. NOT partitionable.

### gen.reference
`generation/_synthesize_derived.py:156`. `random.Random(col_seed)` then per row
`choice(ref_vals)` or `choices(..., k=1)`; the `sequential` distribution draws
nothing (`ref_vals[i % len]`). Cardinality repair
(`generators/columns.py:596-656`) adds `shuffle`/`choices` on the same stream.
V1 mirror at `generators/columns.py:507`. The chunked `ReferenceStream` draws `random`
keys in bulk through `generation/kinds/_mt_replay.py::replay_randbelow`, which replays
CPython's `_randbelow`: same bytes and same final `Random` state as the per-row `choice`.

### gen.categorical_unique
`generation/_unique.py`. `random.Random(base_int("py")).sample(distinct, min(n, len))`:
sampling without replacement for `unique: true`; a `None` category fills the rows
past the distinct count.

### gen.reference_unique
`generation/_unique.py`. `random.Random(base_int("py")).sample(ref_vals, n)` for
`unique: true`; the `sequential` distribution slices `ref_vals[:n]` and draws nothing.

### gen.unique_pair
`generation/_unique.py`. `random.Random(base_int("unique_pair")).sample(range(P_a * P_b), n)`
for a `unique_together` entry, decoded to one key from each parent.

---

## Family: per_row_reseed (3 sites)

One `random.Random` reseeded every row from a stable per-row key. Cross-row
order does not matter, so all are partitionable even though a row can draw a
variable number of values internally (the reseed contains it).

### gen.formula_per_row
`generators/columns.py:202`. Per row:
`local_seed = gen_ctx.row_int("py", i); row_rng.seed(local_seed); self.faker.seed_instance(gen_ctx.row_int("faker", i))`,
then `safe_eval(formula, scope)`. The referenced-formula post-pass
(`generators/_formula.py:144`) and the V2 delegation
(`generation/_synthesize_derived.py:84`) mirror it.

### gen.statistical_per_row
`generation/statistical/_sample.py:260`. `rng.seed(col_seed + i)` per row (the
legacy per-row idiom, not `GenDeriveContext`), then an inverse-CDF or weighted
draw. Reseed-per-row makes any chunking byte-identical to a serial pass, the WS4
chunk-safety contract. `freetext` draws a variable number of `randrange` calls
within a row, but the per-row reseed contains it.
The datetime branch lives in `generation/statistical/_datetime_draw.py::sample_datetime`
(split out of `sample_column` for size): same reseed, same draw order.

### mask.formula
`transforms/formula.py::FormulaStrategy.apply`. One `random.Random` reseeded before every
populated cell from that cell's value: `seed = int.from_bytes(DeriveContext.for_column(root,
namespace).derive_sources(namespace, keys)[i], "big")` for each distinct key
`faker_key_bytes(cell, surrogatepass)`, then `rng.seed(seed)`. The generator is exposed into the
eval scope as `randint`/`choice`/`random`/`gauss`. `root` is the 32-byte mask key (a longer one is
reduced by HMAC-SHA256) and `namespace` is the written or bound scope, else `mask.formula`. The
seed depends on the key, the scope and the value only: not on a row, a table, a column or a nested
rule index. Null cells skip evaluation and derive nothing. Only a formula that names a draw
function is keyed; one that does not reads no key, and its row numbers only locate an error. A
nested child keys on its leaf value the same way. Partitionable (`entropy_root = mask_key`).

---

## Family: faker_seed_instance (6 sites)

`Faker.seed_instance(seed)` detaches the instance onto its own `random.Random`
and reseeds it, then a provider method draws. Draw count per call varies by
provider, but each site reseeds from a per-row or per-span key, so output is a
pure function of that key.

### gen.faker_unique_retry
`generation/_unique.py`. After a unique faker row repeats a value, retry `k` reseeds from
`row_int("faker_unique", i * 1000 + k - 1)`. The seen set makes a row depend on earlier
rows, so the site is not partitionable.

### gen.faker_per_row
`generation/synthesize.py:476`. Per row:
`faker_inst.seed_instance(gen_ctx.row_int("faker", i))` then `provider_func(**kwargs)`.
`row_int` is an HMAC over the faker family key and `i`. Partitionable. V1 mirror
at `generators/columns.py:329` is byte-identical.

### mask.text_mask_faker
`transforms/text_mask.py:262`. `seed = int.from_bytes(span_key[:4], "big")` where
`span_key = HMAC(mask_key, matched_text)`, then `Faker().seed_instance(seed)` and
a provider method per detected span. 4-byte seed keyspace. Partitionable: each
span reseeds from its own span key.

### gen.pool_build_faker
`generation/pool/_builder.py:161`. The Faker pool builder. Pool seed:
`derive(job_seed, "pool/{provider}/{locale}/{namespace}", config_hash)[:8]`
(`_derive_pool_seed`, `_builder.py:57`), threaded as `ProviderSpec.seed` into
`adapter.generate_batch`. Build-time draw. Partitionable in the sense that pool
identity is a pure function of `(job_seed, provider, locale, config, namespace)`,
so a cached pool and a rebuilt pool of the same identity are value-identical. The
physical seed happens in the provider adapter: `providers_v2/_faker_adapter.py:224`
(`fake.seed_instance(int.from_bytes(spec.seed, "big"))`) and, for the Mimesis
adapter, a fresh `Generic(locale, seed=int.from_bytes(spec.seed))` per batch
(`providers_v2/mimesis/_adapter.py:167`). Both are catalogued as mirrors here.

### gen.pool_build_faker_keyed
`generation/pool/_builder.py::mask_key_build_seed`. The pool build of a value-keyed rule. Seed:
`derive(faker_root, "faker/pool-build", purpose_source("faker/pool-build/v1"))[:8]`, one derivation shared by every namespace, so
`global_settings.seed` never moves the output. Entropy root `mask_key`; every other rule keeps
building under `gen.pool_build_faker` from `job_seed`. The sentry reads both functions, so the
keyed build cannot move back onto `job_seed` and a new `derive` call in `_builder.py` needs a row.

### gen.faker_pool_build
`generation/_faker_pool.py:176`. GP2's generation-local pool BUILD -- NOT
`gen.pool_build_faker` above (that's the V2 PoolBuilder/ProviderRegistry seam
masking's `faker` strategy uses; generation's raw `faker_type` values, like
`first_name` or `city`, are not V2-registered providers). Two closed allowlists:
`_faker_pool.POOL_ELIGIBLE_FAKER_TYPES` (the legacy global types, any locale) and
`_faker_pool.POOL_ELIGIBLE_LOCALE_PAIRS` (the widening slice's locale-scoped
`(faker_type, locale)` pairs). Gated by a locked resolver snapshot for
custom-override/locale availability. Seed:
`build_seed = GenDeriveContext.for_column(...).family_bytes("faker_pool_build")[:8]`,
then ONE `faker.seed_instance(int.from_bytes(build_seed, "big"))` on a fresh
instance seeds a batch of `pool_size` provider calls. Keyed off the column's OWN
root (fingerprint-derived), so identity-scoped per column and independent of every
other column's pool. Partitionable (pool identity is a pure function of that root).
Paired with `gen.faker_pool_selection` (`numpy_pcg64` family, above) for the REUSE
draw.

---

## Family: per_group_stream (1 site)

### mask.grouped_series_monotone_walk
`transforms/grouped_series.py:274`. Per group label `g`, one seed
`int.from_bytes(derive(seed, namespace, str(g).encode("utf-8", errors="replace"))[:8], "big")`
seeds `default_rng(g_seed)`, which is then advanced per row within the group by
`integers(step, max_step + 1)` and accumulated. NOT partitionable: the walk is a
sequential stream ordered by `(group, order_by)`, and a partition that splits a
group cannot reproduce the cumulative sum. The `cumcount` generator in the same
module is a deterministic-no-draw sibling (position within the sorted group).

---

## Family: gen_derive_context (1 site)

### gen.derive_context
`generators/derivation.py:158`. Not a draw itself: the keying layer every
generation family (`py`, `np`, `faker`) is seeded from. `for_column` resolves one
32-byte column root by one of four paths (fresh `os.urandom(32)`; legacy
`derive_key("col:" + name)`; keyed `derive_key("gen:" + strategy_config_fingerprint(cfg))`;
unkeyed `sha256(job_seed.to_bytes(8) + fingerprint)`). Then
`family_key = HMAC(root, b"fam:" + family)`, `base_int(family)` is the full-width
family key, and `row_int(family, i) = HMAC(family_key, family, extra=i.to_bytes(8))`.
`row_int` is a pure function of `(root, family, i)` and is partitionable;
`base_int` seeds whole-column consumers that may not be. `strategy_config_fingerprint`
excludes the display name and null probability, so a rename never shifts output.

---

## Deterministic, no draw

The following live masking strategies and generation kinds consume no
randomness and are recorded in the coverage maps against the
`deterministic_no_draw` sentinel, so they are accounted for rather than silently
omitted:

- Masking: `passthrough`, `redact`, `truncate`, `bucketize`, `top_code`,
  `geo_generalize`, `derived`, `derived_aggregate`, `text_redact`, `nested`
  (delegates to a child handler).
- Generation: `sequence`, `derived`, `derived_aggregate`.

## Out of scope (surveyed, not output-producing)

These consume randomness but not to produce masked or generated output, so they
are outside the determinism envelope this program governs. They are noted here
so the exclusion is deliberate, not an oversight:

- Profiling and sampling: `profile/_source.py`, `profile/_walk.py`,
  `execution/_chunked_profile.py` (a fixed `random.Random(0)` over row sampling).
- Evaluation metrics: `quality/synth_report.py` (DCR computation).
- Test fixtures: `profiling/eval/fixtures.py`.
- Determinism primitives and Faker plumbing: `determinism/_derive.py`,
  `internal/faker_setup.py`, `internal/crypto.py`, `expressions/_safe_eval.py`
  (the eval-scope factory; the actual formula draws are catalogued at the
  formula sites).
- Orchestration and estimation that only thread seeds or quote a call shape in a
  string: `execution/_chunked.py`, `execution/_chunked_fk.py` (a diagnostic
  message string quotes `derive(...)`), `execution/_pipeline.py`,
  `execution/out_of_core/_spill_estimate.py`, and the `providers_v2` base
  adapter / package `__init__` / errors modules (which document the three keyed
  primitives in prose but hold no draw). Every provider draw that produces output
  (`SSN`, `NPI`, `EIN`, `IBAN`, `PAN`, `ICD-10`, `MRN`, `NDC`, `CUSIP`) IS
  catalogued above; nothing in `providers_v2` that emits a value is excluded.

## How the coverage test enforces completeness

`tests/native/test_draw_site_inventory_coverage.py`:

- Cross-checks the coverage maps against three LIVE registries: masking against
  `execution._strategies.SCALAR_HANDLERS`, generation against
  `config._tables.GENERATE_TYPES`, and the synthetic-identifier providers against
  the `providers_v2` `ProviderRegistry` (every registered provider whose adapter
  is an identifier adapter class must be in `PROVIDER_IDENTIFIER_SITES`). A new
  strategy, generation kind, or identifier provider fails until catalogued.
- Runs a static scan over seven output-producing roots, now including
  `providers_v2`, matching the three keyed primitives (`derive`, `derive_index`,
  `derive_value`) plus the numpy/Python RNG constructors, `seed_instance`, the
  whole-column numpy ops, and the Mimesis `Generic(` seeded constructor. Prose
  (docstrings and comments) is stripped first so only real call sites count. Any
  matched file must be a catalogued `call_site`/mirror or one of five allowlisted
  non-output files, so a new RNG-bearing source file fails until catalogued.

## Protocol freeze (Task 0.3)

Task 0.3 builds one `DrawSiteProvider` per catalogued site
(`execution/native/_draw_site_providers.py`, re-exported from
`_determinism_protocol.py`) and proves via an exact goldens gate
(`tests/native/test_determinism_goldens.py`) that each provider reproduces what
the current engine draws at that site. Every gate test invokes the REAL shipped
transform / handler / primitive (never a second copy of the same formula) and
drives the provider on the same identity. 21 draw sites route through the
shipped code:

- 20 reproduce the shipped OUTPUT byte-for-byte: `mask.shuffle`
  (`ShuffleStrategyHandler`), `mask.hash` (`hash_array`), `mask.group_key`
  (`apply_group_key`), `mask.bucket_perturb` (`apply_bucket_perturb`),
  `mask.date_shift` (`DateShiftStrategyHandler`), `mask.categorical_deterministic`
  (`CategoricalStrategyHandler`, uniform + weighted), `mask.code_set`
  (`_pick_from_seq`, mask mode), `mask.joint_mask_keyed_row`
  (`ReferenceTable.keyed_row`), `gen.pool_deterministic` + `mask.faker`
  (`PoolSampler.sample`), `gen.identifier_deterministic` (`SsnAdapter`),
  `mask.grouped_series_monotone_walk` (`_apply_monotone_walk`), `mask.windowed_date`
  (`apply_windowed_date`), `gen.categorical` / `gen.reference` /
  `gen.null_probability` / `gen.faker_per_row` (`synthesize.py`),
  `gen.statistical_per_row` (`sample_column`), `gen.faker_pool_build` +
  `gen.faker_pool_selection` (`_faker_pool.build_and_sample`).
- 1 is keyed-material: `mask.fpe`. The provider emits the per-column FF1 KEY
  (`derive(mask_key, namespace, FF1_KEY_LABEL)`); the ciphertext is reproduced by
  driving that key through the shipped `fpe_encrypt_value` and matching the real
  `FpeStrategyHandler` output. The FF1 arithmetic is transform semantics,
  deferred to Task 0.4's pure-Python reference.

The compound source-keyed sites (`mask.fpe` key, `mask.code_set` and
`mask.joint_mask_keyed_row` two-step keyed selection) have dedicated providers
that reproduce the shipped derivation exactly, including the correct key source
(a fixed `FPE_KEY_LABEL`, an intermediate `_KEYED_SALT` / `_KEYED_ROW_SOURCE`
`derive` step, and the `hmac_hex` modular selection). Drift tests pin the three
inlined byte-constants and the inlined `hmac_hex` / `hole_resolve` to the shipped
symbols. The remaining sites are proven at the seed-derivation level in
`tests/native/test_determinism_protocol.py`: whole-column and per-group global
sites (`mask.shuffle`, `mask.grouped_series_monotone_walk`, `gen.categorical`,
`gen.reference`, `gen.null_probability`, `gen.distribution_snapshot`,
`gen.pool_nondeterministic`, `gen.composite_build_pool`) refuse a
partitioned request with `site_not_partitionable`; the remaining non-deterministic-by-contract
site (`gen.identifier_nondeterministic`) refuses reproduction with
`site_not_reproducible`. With the gate green, the protocol is FROZEN: each
site's `provider_version` below is locked, and any change to a seed derivation,
call shape, or version is a `SEED_PROTOCOL_VERSION`-class event.

The `unit_float_from_bits53(raw_u64)` primitive extracts the upper 53 bits of a
FULL 64-bit value (`(raw_u64 >> 11) / 2**53`), matching NumPy's own `random()`
construction and always `< 1.0` (the all-ones input maps to `(2**53 - 1) / 2**53`).

Registry: exactly one provider per catalogued `draw_site_id` (51 sites; 33
partitionable, 18 not). An import-time invariant fails if the registry drifts
from `DRAW_SITES`.

| draw_site_id                      | family              | partitionable | provider_version |
| --------------------------------- | ------------------- | ------------- | --------------------------------------------------------------- |
| gen.faker_per_row                 | faker_seed_instance | yes           | seed_protocol_v7 (GenDeriveContext); Faker seed_instance |
| gen.faker_pool_build              | faker_seed_instance | yes           | seed_protocol_v7 (GenDeriveContext.family_bytes); Faker seed_instance |
| gen.faker_unique_retry            | faker_seed_instance | no            | seed_protocol_v7 (GenDeriveContext); Faker seed_instance |
| gen.pool_build_faker              | faker_seed_instance | yes           | seed_protocol_v7 (pool_seed via derive); Faker/provider adapter |
| gen.pool_build_faker_keyed        | faker_seed_instance | yes           | seed_protocol_v7 (pool_seed via derive); Faker/provider adapter |
| mask.text_mask_faker              | faker_seed_instance | yes           | Faker (seed_instance detaches a per-instance random.Random) |
| gen.derive_context                | gen_derive_context  | yes           | seed_protocol_v7 |
| gen.computed_draw                 | numpy_pcg64         | yes           | seed_protocol_v7 (GenDeriveContext); numpy NEP-19 PCG64 |
| gen.composite_build_pool          | numpy_pcg64         | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| gen.distribution                  | numpy_pcg64         | no            | seed_protocol_v7 (GenDeriveContext); numpy NEP-19 PCG64 |
| gen.distribution_snapshot         | numpy_pcg64         | no            | seed_protocol_v7 (GenDeriveContext); numpy NEP-19 PCG64 |
| gen.faker_pool_selection          | numpy_pcg64         | no            | seed_protocol_v7 (GenDeriveContext.family_bytes); numpy NEP-19 PCG64 |
| gen.identifier_nondeterministic   | numpy_pcg64         | no            | numpy NEP-19 PCG64 |
| gen.null_probability              | numpy_pcg64         | no            | seed_protocol_v7 (GenDeriveContext); numpy NEP-19 PCG64 |
| gen.pool_nondeterministic         | numpy_pcg64         | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| mask.joint_mask_null_fallback     | numpy_pcg64         | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| mask.joint_mask_gen_row           | numpy_pcg64         | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| mask.shuffle                      | numpy_pcg64         | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| mask.grouped_series_monotone_walk | per_group_stream    | no            | seed_protocol_v7; numpy NEP-19 PCG64 |
| gen.formula_per_row               | per_row_reseed      | yes           | seed_protocol_v7 (GenDeriveContext); CPython MT + Faker |
| gen.statistical_per_row           | per_row_reseed      | yes           | CPython Mersenne Twister (no numpy; bit-stable inverse-CDF) |
| gen.categorical                   | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| gen.reference                     | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| gen.lookup                        | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| gen.categorical_unique            | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| gen.reference_unique              | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| gen.unique_pair                   | python_mt19937      | no            | seed_protocol_v7 (GenDeriveContext); CPython Mersenne Twister |
| mask.formula                      | per_row_reseed      | yes           | seed_protocol_v7; formula value-keyed seed (S5, 2026-12-20) |
| gen.identifier_deterministic      | source_keyed_hmac   | yes           | seed_protocol_v7 |
| gen.pool_deterministic            | source_keyed_hmac   | yes           | seed_protocol_v7 |
| gen.composite_member_draw         | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.bucket_perturb               | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.categorical_deterministic    | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.categorical_nondeterministic | position_keyed_aes  | yes           | seed_protocol_v7 |
| mask.code_set                     | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.date_shift                   | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.faker                        | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.faker_nondeterministic       | position_keyed_aes  | yes           | seed_protocol_v7 |
| mask.faker_computed_value         | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.faker_computed_position      | position_keyed_aes  | yes           | seed_protocol_v7 |
| mask.faker_computed_uuid_value    | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.faker_computed_uuid_position | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.fpe                          | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.group_key                    | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.hash                         | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.tokenize                     | source_keyed_hmac   | yes           | seed_protocol_v7 (fresh token; vault reuse is external state) |
| mask.email_mask                   | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.ip_prefix                    | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.joint_mask_keyed_row         | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.text_mask_date_shift         | source_keyed_hmac   | yes           | seed_protocol_v7 |
| mask.windowed_date                | source_keyed_hmac   | yes           | seed_protocol_v7; windowed_date keyed index draws (2026-11-20) |

## References

- RFC 5869 (HKDF-SHA256), RFC 2104 (HMAC-SHA256): the keyed-derivation envelope.
- NumPy NEP-19 (`numpy.random.default_rng`): the seed-stability contract for the
  `numpy_pcg64` sites.
- CPython `random.Random` (Mersenne Twister MT19937): the seed-stability contract
  for the `python_mt19937` / `per_row_reseed` sites.
- `SEED_PROTOCOL_VERSION` (`determinism/_derive.py`): the single compatibility
  knob mixed into every keyed HMAC input; currently 7 (Task 5.2 bumped 6 -> 7
  for the FF1 primitive swap).
