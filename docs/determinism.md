# Determinism and the seed protocol

Decoy is deterministic by design: the same inputs produce the same masked or
generated output. This is what makes a masked dataset reproducible, makes joins
stable across tables, and makes a masking run auditable.

## The guarantee

Every deterministic-mode column routes through one primitive:

```
derive(seed, namespace, source) -> 32 bytes (HMAC-SHA256)
```

The same `(seed, namespace, source)` produces byte-identical output across processes
and across days. A masked value also depends on the key its strategy derives from
(`docs/security/key-derivation.md`, Strategy roots). This holds within one
engine release. Until 1.0 another release may give other masked values, also with the same
seed-protocol version; the changelog and the compatibility contract name each such change.
To join old and new masked rows, mask both with one release. The current `SEED_PROTOCOL_VERSION` is
exposed as `decoy_engine.SEED_PROTOCOL_VERSION`; a bump re-keys every keyed value and
is release-noted.

From this primitive the engine builds the higher-level mappings:
`derive_index(...)` for picking a pool position (faker, categorical), and
`derive_value(...)` for domain-typed values.

## Two levels of "same output"

There are two reproducibility scopes, and they have different requirements.

### Same seed, same machine: the `seed`

`global_settings.seed` is optional. A config with no seed runs as seed 0
(`DEFAULT_SEED`), for masking, generation and profiling alike, so an omitted
seed and `seed: 0` give the same output. Set a seed to vary the seeded draws.
With a fixed seed, the same config
plus the same input produces the same output on repeated runs. This covers
local reproducibility and the byte-equal-across-runs invariant the golden tests
pin.

### Same key, any machine: the master key (generation)

A bare seed is reproducible per input but not portable across machines on the
keyed paths. For **synthetic generation** (`--mode generate`) that is
bitwise-identical across machines, supply a master key and a stable key label:

```
decoy run pipeline.yaml --mode generate --master-key <64-char-hex> --key-label customers_q4
```

The master key can also come from the `DECOY_MASTER_KEY` environment variable.
The key label has no YAML equivalent; it is supplied only via `--key-label`.
The same master key plus the same key label always yield bitwise-identical
generated output across runs and machines; changing the key label produces
different output, so pick something durable. The master key drives generation only and does not
affect masking -- portable masking is configured separately via the masking
secret (see the next section).

See [security/key-derivation](security/key-derivation.md) for how the master
key is split into per-field subkeys.

### Keyed masking: mask_key, not job_seed

`job_seed` (above) drives reproducibility for *generation*. Every re-identification-protecting *masking*
derivation (`fpe`, `hash`, `date_shift`, `code_set`, `joint_mask`,
deterministic `faker`/`categorical`/composites, and the token vault's
encryption key) instead draws from a separate value, `mask_key`, sourced
through a `KeyProvider`. Configure it with `global_settings.mask_secret_ref`
(`env:NAME` or `file:/PATH`, resolved to a >=32-byte secret) or a
programmatic `run(key_provider=...)`. There is no `job_seed` fallback in any
release phase: a keyed plan with no admitted secret of at least 32 bytes is
refused with `keyed_strategy_requires_secret` before any source is read. A plan
with no keyed strategy never uses `mask_key`. See [security/key-derivation](security/key-derivation.md)
for the full model.

## What is deterministic

### A source read from a folder of parts

With `parts` set, the table is the rows of the matching files, in the order of their file names
compared by UTF-8 bytes. Names compare as text: `part-10` comes before `part-2`, so pad numbers
with zeros (`part-002`). The output is that of one Parquet file with the same rows in the same
order.

| Change to the set | Strategy keyed by value (`hash`, `fpe`, `date_shift`, `faker`, deterministic `categorical`) | Strategy keyed by row position or order (`shuffle`, `joint_mask`, non-deterministic `categorical`, `windowed_date`, a `formula` that draws) |
|---|---|---|
| Same rows, cut into other parts, same order | Same | Same |
| A part renamed so the order changes | Each row keeps its output; rows move | Outputs can change |
| A part added at the end | Old rows keep their output | Outputs can change |
| A part added or removed elsewhere | Remaining rows keep their output | Outputs can change |

Modes that place the whole set of distinct values (`unique`, `match_source_cardinality`) depend
on that set.

- `letter_case` on a masked `faker` column changes how a fake is written, never which is drawn. It
  enters no key derivation, pool build seed or default namespace, so two columns that share a
  namespace agree on the fake and each writes it in its own case. The map follows the Unicode tables
  of the running Python. On a generated `faker` column the key is left out of the column's seed.
- Keyed mask strategies in deterministic mode: `faker`, `hash`, `fpe`,
  `date_shift`, `categorical`, `shuffle`. Same source value plus same namespace
  yields the same masked value.
- `date_shift` never shifts by 0 days, and `bucket_perturb` never draws the source's own day, so
  the masked date is never the real date of its row (decided 2026-12-27). The keyed digest is
  reduced by the number of allowed days, and the index picks one of them in order.
- A keyed masking `faker` pick from a set (a pooled provider, `random_choice` or
  `random_int_range`) never delivers the row's own source value (NO-OWN-VALUE S2, decided
  2026-12-21). Composite members (`first_name`, `last_name`, `dob`, `provider_name`,
  `practice_address`, every `composite_custom` slot and the `composite_address` street) follow the
  same rule (NO-OWN-VALUE S3a, decided 2026-12-23), keyed under the group namespace plus
  `/computed:own-value`. `uuid` does not draw from a set and is not covered. A pick that lands on the row's own value is redrawn once from the same keys, under
  the namespace plus `/computed:own-value`, over the values that are left. The redraw is a pure
  function of the mask key, the namespace and the source value, so it is stable across rows, order,
  chunks and routes. The protocol version does not change. "Own value" includes the source in
  another letter case or spacing: canonical caseless matching (Unicode Standard, section 3.13.5,
  D145), with outer and repeated spaces ignored and the dotted and dotless i as one letter.
- Non-deterministic `faker` is refused: `deterministic: false` on `faker` fails with
  `faker_requires_value_key`, so no public config reaches the position-keyed draw described next.
  The engine keeps that draw only as a legacy native route (see the draw-site inventory). The
  legacy draw is seeded by the job seed and the row's position in the frame being masked, so
  the same seed and input give the same output. Two columns with no namespace draw different
  rows; two that share a namespace share a stream. It is keyed by position, not by
  source value, so it does not preserve joins. The chunked route runs it natively with
  the same draw, from each chunk's global row offset, so chunk size does not change the
  output (it needs an explicit `pool_size` and a string-output provider from the
  documented list, and no `when:`). The `unique`, `match_source_cardinality`
  and `scale_source_cardinality` modes draw one seeded whole-column stream from the
  job seed instead.
- A `when:` selects rows by the original source values of the columns it names, so output does
  not depend on column order or names, whichever column the job masks first.
- Non-deterministic `categorical`: a validated config reads every `categorical`
  rule as keyed by source value. A config passed unvalidated keeps a written or
  default `deterministic: false` and draws from the `categorical` root of the mask
  key and the row's position in the frame being masked, so the same mask secret
  and input give the same output and the job seed does not change it. That draw
  does not preserve joins.
- Non-deterministic `shuffle` (the default when `deterministic` is not set): the
  permutation is drawn from the mask key with the job seed and the table and column
  names bound in, so the same config, seed and secret give the same output. It needs no namespace,
  and the same column in two tables gets two different permutations.
- Strategies that are deterministic by construction: `bucketize` (same value,
  same bucket), `redact` and `text_redact` (pure function of input and config),
  `truncate`, and `formula` when it names no draw function (a pure function of the cell). A
  `formula` that names `randint`, `choice`, `random` or `gauss` is keyed instead: each row
  draws from the mask secret, the table and column, and the row number, so it needs a mask
  secret. A `nested` child formula keys on the JSON leaf position.
- Foreign-key remapping: a masked join is byte-stable across runs (see
  [relationships](relationships.md)).
- Generation in seeded mode: same seed yields the same synthetic table.

## The Faker output lock

The deterministic `faker` strategy and the generator's `faker` types depend on the pinned Faker release, so its data is
part of the guarantee. `scripts/faker-determinism/output_lock.json` records a digest of every provider's output for the
pinned version in every locale, at two fixed clocks. The sentries in `tests/sentry/dependencies/` fail when the pin and
the lock disagree. A Faker bump rewrites the lock with `scripts/faker-determinism/output_lock.py --write`, and the
changelog names each changed pair. See [the compatibility contract](compatibility-contract.md), section 3.3.

## What is NOT deterministic

- Anything outside the keyed primitives. Wall-clock timings, log ordering under
  threading, and other run metadata are not part of the output contract; only
  the masked or generated table values are.

## Namespaces and determinism

The `namespace` argument is what scopes determinism. Two columns in the same
namespace map identical source values to identical outputs (this is how
foreign keys stay joined). Two columns in different namespaces are independent.
Keyed strategies (`hash`, `fpe`, `date_shift`, and deterministic-mode
`shuffle`) require a namespace; a keyed column without one is a wiring error
that the engine rejects rather than silently mis-keying.

## FPE key and tweak model

FPE uses a single AES-256 key per `(mask_key, namespace)`, derived as
`derive(mask_key, namespace, b"ff1-key/v1")`, where `mask_key` is the key `fpe` is
handed: its strategy root (`docs/security/key-derivation.md`). This is a single-key/varying-tweak
key model (one key, varying tweak per column). The underlying primitive is
NIST SP 800-38G FF1 (Algorithms 5/6, AES-256 via the `cryptography` package),
which replaced the engine's earlier home-rolled 8-round HMAC-SHA256 Feistel
entirely (Task 5.2, `SEED_PROTOCOL_VERSION` 6 -> 7; see
[docs/security/de-01-ff1-adoption.md](security/de-01-ff1-adoption.md) for the
conformance claim and known leakage). The tweak is a pinned wire format
(`transforms.fpe.build_ff1_tweak`): a version byte, a scope byte (column vs.
join_group vs. text-span), a big-endian length prefix, then the column name
(or `fpe_join_group`) as strict UTF-8.

This means:

- Two columns in the same namespace with different names receive the same key
  but different tweaks, so their ciphertexts are independent (the F3
  domain-separation invariant).
- A given source value in a given column always produces the same ciphertext
  within one seed and namespace: `fpe("alice", key, tweak="email")` is
  byte-stable across runs.
- **Renaming a column changes its FPE tweak and therefore its ciphertext.**
  If you rename `email` to `contact_email` and re-run the mask, `unmask` with
  the original column name will not reverse the new ciphertexts. Re-run unmask
  against the new column name, or treat the rename as a re-keying event.
- FF1 requires a minimum admissible domain (`radix ** length >= 1,000,000`); a
  value whose in-charset body falls short fails closed
  (`FpeUnencryptableError`, code `fpe.unencryptable_domain`) rather than
  masking under a domain too small for the cipher to be well-defined.

The implementation is in `src/decoy_engine/execution/_strategies/_fpe.py`
(key derivation) and `src/decoy_engine/transforms/fpe.py` (deployable-profile
wrapper) plus `src/decoy_engine/transforms/_ff1.py` (the FF1 primitive itself).

### FPE join groups (opt-in, SP-46)

By default, two FPE columns in the same namespace encrypt the same value
to different ciphertexts (different tweaks). This is the correct behaviour
for independent columns.

In telco and similar schemas, two columns from different tables
(e.g. `subscribers.msisdn` and `cdr.called_msisdn`) contain the same domain
values and must join after masking. To make that join work, both columns need
identical ciphertext for the same plaintext -- which requires a shared tweak.

Set `fpe_join_group: "<name>"` in `provider_config` on every column that must
join. Members of the same group share the tweak (the group name replaces the
column name), so the same plaintext encrypts to the same ciphertext and the
join survives masking.

```yaml
columns:
  - name: msisdn
    strategy: fpe
    namespace: phone_ns
    provider_config:
      charset: digits
      fpe_join_group: phone_e164

  - name: called_msisdn
    strategy: fpe
    namespace: phone_ns
    provider_config:
      charset: digits
      fpe_join_group: phone_e164
```

Requirements enforced at compile time:

- A group must have at least two members (a singleton group raises
  `fpe_join_group_singleton`).
- All members must use the `fpe` strategy (`fpe_join_group_non_fpe_member`).
- All members must declare the same `charset`, `preserve_separators`,
  `validate_luhn`, and `checksum` (`fpe_join_group_config_mismatch`).
- All members must belong to the same namespace (`fpe_join_group_namespace_mismatch`).

**Security note:** activating a join group intentionally waives the
per-column domain-separation guarantee (F3). The plan manifest records this
decision explicitly as a compile-time warning. Two columns in the same group
encrypt the same value identically, so an analyst who can observe both columns
can link records across them by matching ciphertext (cross-table
re-identification) and pool their frequency distributions - exactly the linkage
the join enables, but also the attack surface it opens. This is the correct trade-off
for a schema that requires cross-table joins; do not use join groups when
columns should be cryptographically independent.

Key derivation is NOT affected by the join group. The tweak is not part of
the `derive()` envelope, so no `SEED_PROTOCOL_VERSION` bump is required.
Default behaviour (no `fpe_join_group`) is byte-identical to pre-SP-46
output.

## Deterministic shuffle and column names

The `shuffle` strategy binds the column name into its derivation source:
`derive(mask_key, namespace, column_name.encode("utf-8"))`, where `mask_key` is the
`shuffle` strategy root. This ensures that
two shuffle columns in the same namespace draw distinct permutations. Without
the column-name binding, both columns would share one permutation and their
values would permute in lockstep, re-linking records across columns that masking
is meant to decouple.

## Generation determinism (v6 rewrite, F2/F3)

Prior to `SEED_PROTOCOL_VERSION` v6, the synthetic-generation path used a
per-column integer seed derived by truncating the HKDF key material to 4 bytes
(`generators/derivation.py`, the old `synthetic_column_seed`), then adding a
row index for per-row variation: `column_seed + i`. That design had two
correctness defects (F2 and F3 in `docs/remediation-source.md`):

- **F2.** A 32-bit keyspace makes birthday collisions between columns likely
  at realistic column counts, and allows brute-force recovery of a generated
  column's seed.
- **F3.** With `column_seed + i`, column A (base `S`) and column B (base
  `S+1`) produced seeds that were row-shift-identical, so adjacent generated
  columns were statistically correlated across rows.

The v6 rewrite replaces `synthetic_column_seed` with
`GenDeriveContext` (`generators/derivation.py`). One full-32-byte column
root is resolved per column (keyed path: full `derive_key("gen:" +
fingerprint + ":" + identity)`, no truncation; identity is the table name plus
the column name, so renaming a column or moving it to another table re-keys it).
Per-RNG-family and per-row sub-keys are
derived from that root via `_gen_hmac`, which mixes `SEED_PROTOCOL_VERSION`
into its HMAC input (mirroring the mask-path envelope in
`determinism/_derive.py`). The three RNG families (`py`, `np`, `faker`)
each receive a distinct family key, so they no longer share one integer.
Per-row derivation uses `row_int(family, i)` rather than `base_int + i`,
eliminating the cross-column row-shift correlation.

Generation now mixes the protocol version byte the same way the mask
envelope does. This makes `SEED_PROTOCOL_VERSION` the single compatibility
knob across both determinism roots: a bump re-keys BOTH masked output and
synthetic-generation output. A v5 vault over a synthetic column cannot be
unmasked under v6 (the seeds diverge). The explicit cross-version vault
protocol guard (detect the mismatch and surface a clear error rather than
returning wrong values) is deferred to the vault-hardening work (F13 in
`docs/remediation-source.md`).

The V2 generation engine (`generation/synthesize.py`) null-injection path
was unified to V1's numpy-vectorized mask in the same rewrite: both engines
now call `numpy.random.default_rng(base_int("np")).random(n) < null_prob`
with the same seed derivation, so null-probability columns are byte-identical
across V1 and V2. Before v6, V2 used a per-row Python `random.Random` reseed
loop, which was fraction-convergent but not byte-identical.

The v6 bump is a pre-GA hard cutover: no manifests exist in the wild, so
there is no migration path needed for existing vaults at this point.
`SEED_PROTOCOL_VERSION` is stamped into every compiled plan by the plan
compiler (`plan/_compile.py`); the current value is always readable from
`decoy_engine.SEED_PROTOCOL_VERSION`.
