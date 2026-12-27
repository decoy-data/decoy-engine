# Key derivation and the KeyProvider model

This document describes how `decoy-engine` sources the secret behind every
re-identification-protecting derivation, how that secret is turned into
purpose-scoped keys, and what happens when no secret (or a weak one) is
supplied. It supersedes the earlier `DECOY_MASTER_KEY` / `make_key_resolver`
design, which was never wired into the live masking path -- see the
[DE-02 KeyProvider design brief](https://github.com/decoy-data/decoy-engine/blob/main/docs/security/de-02-keyprovider-design.md)
for the finding and the migration (excluded from the built docs site; see
`docs/conf.py`).

## The mask_key model (DE-02)

Every keyed strategy handler -- `fpe`, `hash`, `date_shift`, `code_set`,
`joint_mask`, `categorical`, deterministic `faker`/composites, and the token
vault's stream key -- consumes a single per-job value: `StrategyContext.mask_key`
(bytes). Handlers draw from `mask_key`, **never** from `job_seed` (the
8-byte generation-reproducibility seed). This is a one-slot substitution: the
same `derive(...)` domain separation by namespace and per-purpose label that
existed before DE-02 applies unchanged; only the root IKM fed into it moved.

```
mask_key = HKDF-SHA256(secret, purpose/version)     (a >=32-byte secret is admitted)
```

A plan with a keyed strategy and no admitted secret is refused. There is no
`job_seed` fallback.

### What the mask key controls

The mask key controls every masked value that is drawn by its source value. Equal
source values give equal fake values, in any row order, in any subset of the rows
and on any route. A top-level masking `faker` rule is in this group by default: it is
value-keyed when `deterministic` is omitted and `cardinality_mode` is omitted or
`reuse`, and it is not in a `coherent_with` group (`resolve_deterministic` in
`src/decoy_engine/contracts/value_keyed.py`). That rule is the only place that
decides keyed-ness. Config validation and the secret check that runs before
validation both call it, so a raw config and its validated form cannot disagree.

Because the rule is keyed, it needs the mask secret. With none, the run refuses with
`keyed_strategy_requires_secret` before any source is read.

Namespaces choose which columns agree. A value-keyed `faker` rule that names no
namespace gets `kind/<provider>/<locale>/<pool_size>/<config digest>`
(`default_namespace` in `value_keyed.py`). An explicit `namespaces:` block or
relationship binding outranks that default (`build_namespace_registry`).

Position-keyed draws still use the job seed. These are `faker` columns in a
`coherent_with` group, other `nested` children, and all generation. The `unique`,
`match_source_cardinality` and `scale_source_cardinality` modes are value-keyed and need
the mask secret. A `faker` rule outside a composite group with `deterministic: false` is
refused with `faker_requires_value_key`. A composite member with `deterministic: false`
needs no secret, unless it also sets `allow_collisions: true` or `vault: true`.
`allow_collisions: true` draws by value, so it needs the mask secret. `vault: true` needs
the mask secret on its own.

### Strategy roots

A strategy does not derive from the mask key itself. It derives from its own root:

```
root = HKDF-SHA256(mask_key, salt="decoy-engine/strategy-root/v1", info="mask-strategy/<name>/v1", 32)
```

`hash` is the one exception: its tokens are the join keys of a namespace, so it derives from the mask
key. Every other strategy, a composite group and a composite foreign-key group derive from a root of
their own. A `nested` leaf uses the root of the leaf's strategy, a foreign-key child uses the root of
its parent's strategy, and a pool built ahead of the draw is built under the `faker` root. In the rest of this document and in the strategy
reference and `docs/determinism.md`, the `mask_key` of a strategy is the key that strategy is handed: its root.

A keyed column with a mask key shorter than 32 bytes is refused with
`keyed_strategy_requires_secret`.

The namespace `vault` and a namespace that holds `/computed:` are reserved for the engine.

### The seed note

`global_settings.seed` is optional. An omitted seed runs as seed 0
(`DEFAULT_SEED` in `src/decoy_engine/contracts/job_seed.py`), for masking,
generation and profiling alike. The seed does not key a value-keyed `faker` rule: a
changed job seed keeps its output, and a changed mask secret moves it
(`tests/parity/test_phase_d_faker_seq_real.py`). Do not treat the seed as a secret.

## Where the secret comes from

The engine only ever accepts raw bytes. It never fetches, generates, or
stores a secret itself:

- **`SecretKeyProvider`** wraps a caller-supplied `bytes` secret (>=32 bytes,
  enforced at construction) and derives `mask_key()` as
  `HKDF-SHA256(secret, salt=<keyprovider salt>, info="decoy/mask/{key_version}")`.
- **`SeedKeyProvider`** stays importable but is **never a secret**: keyed work given one fails
  with `keyed_strategy_requires_secret`. `job_seed` drives generation and position-keyed draws only.
- **`global_settings.mask_secret_ref`** is a *reference*, never the secret itself, resolved by the
  versioned `secret-provider/v1` contract (see [secret providers](secret-providers.md)): `env:NAME`,
  `file:/PATH` (hex- or base64-decoded for the mask root; any other requirement needs an explicit
  `?encoding=`) or a registered provider such as `vault://`. Admission runs before any source is
  read (`decoy_engine.secret_providers.admit_mask_key`).
- A programmatic `run(key_provider=...)` (any object implementing the
  `KeyProvider` protocol: `key_version` + `mask_key()`) takes precedence over
  `mask_secret_ref`.

The raw secret is **never serialized** by the engine into a plan or a log.
The non-secret `key_version` label (e.g. `"v1"`, or `"seed"` for the
no-secret fallback) is a safe-to-record identifier for which key era
produced an artifact. Recording it into an evidence manifest is a
platform-layer concern, not an engine guarantee: the engine emits no
evidence manifest itself; the commercial platform's evidence assembler is
what stamps `provider.key_version` onto a job so an auditor can confirm two
jobs shared a key era without recovering any key material. Per-tenant secret
management (KMS, rotation policy, tenancy) is likewise a platform-layer
concern; the engine ships no KMS client.

## Fail-closed enforcement

Presence and strength (`>= 32` bytes) of the resolved secret are enforced at
every masking choke point -- `run_pipeline`'s fail-fast pre-flight and each
adapter's `StrategyContext` construction (including the out-of-core runner)
-- via `decoy_engine.keyprovider.require_mask_key`, so no entry point can
run keyed masking off a weak or absent secret at GA. This also covers nested
strategy children and any column declared `vault: true` (a vault-bound
column is always treated as keyed re-identification surface, even under an
otherwise-anonymizing strategy, because it persists a reversible mapping).

Error types (`decoy_engine.keyprovider`, all subclasses of `MaskSecretError`):

| Error | Code | Raised when |
|---|---|---|
| `KeyedStrategyRequiresSecret` | `keyed_strategy_requires_secret` | A plan with a keyed strategy runs with no admitted secret (any release phase), is given a `SeedKeyProvider`, or its resolved key is < 32 bytes. |
| `MissingMaskSecret` | `missing_mask_secret` | A `mask_secret_ref` points at an unset env var or an unreadable file. |
| `WeakMaskSecret` | `weak_mask_secret` | A resolved secret is shorter than 32 bytes (enforced at `SecretKeyProvider` construction, pre-GA or GA). |
| `MaskSecretError` (`bad_secret_ref`) | `bad_secret_ref` | The reference is malformed, or the material is not decodable (an unrecognized scheme is `secret_provider_unknown`). |

A keyed plan with no admitted secret, a `SeedKeyProvider`, or a mask key under 32 bytes
hard-errors with `KeyedStrategyRequiresSecret` in **every** release phase (the pre-GA `job_seed`
fallback was removed by F13). Material rules are per algorithm, not a universal 32-byte rule; see
[secret providers](secret-providers.md).

For local development, a throwaway secret is enough:

```bash
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
```

```yaml
global_settings:
  seed: 42            # optional; an omitted seed runs as seed 0
  mask_secret_ref: "env:DECOY_MASK_SECRET"
```

## Implementation

- `src/decoy_engine/keyprovider.py`: `KeyProvider` protocol, `SecretKeyProvider`,
  `SeedKeyProvider`, ref resolution, and the fail-closed gate
  (`require_mask_key` / `resolve_key_provider`).
- `src/decoy_engine/execution/_adapter.py`: `StrategyContext.mask_key`, the
  field every strategy handler reads.
- `src/decoy_engine/execution/_pipeline.py`: `run_pipeline` resolves the
  provider once (fail-fast) and threads it into every route.
- `src/decoy_engine/config/_global_settings.py`: the `mask_secret_ref` field.
- `src/decoy_engine/vault/_format.py`: each token vault's stream key derives from
  `mask_key` and the vault's own id, not `job_seed` -- see [token vault](token-vault.md).

## The legacy `derive_key` resolver (superseded)

`src/decoy_engine/context.py` still exposes `make_key_resolver` and an
`ExecutionContext.derive_key` / `pipeline_derive_key` pair. This predates
DE-02. Do not confuse it with the `mask_key` model above:

- `ExecutionContext.derive_key` (`context.py`) was the legacy **mask**
  resolver. The V1 strategy class that consumed it, `transforms/fpe.py`
  calling `self.derive_key("mask")`, is dead on the live masking path (the
  V1 `transforms/date_shift.py` class was deleted): V2 handlers key off
  `StrategyContext.mask_key` instead. `ExecutionContext.pipeline_derive_key`
  was the legacy generate resolver.
- Synthetic *generation* determinism on the live path takes its key material
  from the `derive_key` **keyword argument to `run_pipeline`**, threaded into
  `GenDeriveContext` (`generators/derivation.py`) -- a separate input from
  `ExecutionContext.derive_key`, despite the shared name.

`DECOY_MASTER_KEY` and `make_key_resolver` are superseded for masking by the
`KeyProvider` model; do not use them, or the env var, to reason about the
strength of masked output. Masked output keys off `mask_key`, never the
legacy resolver.

## Relationship to the evidence manifest

The evidence manifest is a **platform** artifact, not an engine one. The
engine exposes a job's non-secret `key_version` (e.g. `"v1"` for a
`SecretKeyProvider`, `"seed"` for the no-secret fallback), never any key
material; the commercial platform's evidence assembler is what records
`provider.key_version` into the manifest. Auditors can then confirm that two
jobs used the same key era by comparing `key_version` values; they cannot
reconstruct any key from the label alone.

See [SQL surfaces](sql-surfaces.md) for the companion security doc covering
SQL injection surfaces, and [token vault](token-vault.md) for the vault's
own threat model.

## HKDF implementation

Every HKDF-SHA256 call above (`mask_key`, the per-namespace `derive` key, the vault key, the
pipeline and model-pack keys) goes through `decoy_engine.determinism._hkdf`, which delegates the
RFC 5869 arithmetic to PyCA `cryptography` (`HKDF`, `HKDFExpand`, `HKDF.extract`). The engine adds one
rule over the primitive: an empty salt is refused on both `hkdf_extract` and the one-shot
`hkdf_sha256`, because RFC 5869 and PyCA would otherwise derive under the all-zero salt. Moving
from the earlier stdlib implementation changed no derived byte: the RFC 5869 §A vectors and a
corpus captured from the stdlib function (`tests/fixtures/hkdf/engine-vectors.json`) pin it.

## Address token keys (email_mask)

`email_mask` derives a per-`keep` subkey and then the per-value token under it
(`execution/_strategies/_email_mask/`):

```
K = derive(mask_key, namespace, b"\xff\x10email_mask/key/v1" || len(keep) || keep)
token = hex(derive(K, namespace, token_input(NFC(cell))))[:20]
```

`len(keep)` is four big-endian bytes. `token_input` is the address with its
domain in ASCII lower case, or the whole cell when it has no usable domain.
`mask_key` here is the `email_mask` strategy root (see Strategy roots above). The
key source is a purpose source: it starts with a byte that is not valid in UTF-8,
so it is distinct from every text input. The label is purpose separation in the RFC 5869 §3.2 sense.

## Host order keys (ip_prefix)

`ip_prefix` writes each host of a kept prefix as the next host in a keyed order
(`execution/_strategies/_ip_prefix/`). With `S` = family (one byte, 4 or 6),
keep length (one byte), then the kept prefix in `ceil(k / 8)` bytes, big-endian,
unused low bits zero, and `h` the host bits:

```
h >= 20:  K = derive(mask_key, namespace, b"\xff\x10ip_prefix/key/v1")
          tweak = build_ff1_tweak(0x04, hex(S))
          E(x) = FF1-encrypt(K, tweak) over the h bits of x, charset "01"
h < 20:   T = derive(mask_key, namespace, b"\xff\x10ip_prefix/table/v1" || S)
          E(x) = the rank of AES-256(T, x as a 16-byte block) among all hosts
written:  E^-1((E(x) + 1) mod 2^h)
```

FF1 is used only for domains of at least 1 000 000 (NIST SP 800-38G Rev. 1
second public draft). Below that the rank of a block cipher output is the prefix
cipher of Black and Rogaway. `mask_key` here is the `ip_prefix` strategy root (see
Strategy roots above). Each key source is a purpose source: it starts with a byte
that is not valid in UTF-8, so it is distinct from every text input.

## Token keys (tokenize)

The `tokenize` strategy does not use `derive(mask_key, namespace, ...)` directly,
which is `hash`'s derivation. It first derives a per-vault subkey and then the
per-value token under it (`execution/_strategies/_tokenize.py`):

```
K_tok = derive(mask_key, namespace, b"tokenize-key/v1" || len(scope) || scope)
token = "tok_" + hex(derive(K_tok, namespace, NFC(plaintext))[:16])
```

`mask_key` here is the `tokenize` strategy root (see Strategy roots above).

`scope` is the vault's own `derivation_scope` (non-secret, vault-unique, 16-64
bytes). The label is purpose separation in the RFC 5869 §3.2 sense, carried in
`derive`'s framed source like `vault-key/v1` and `ff1-key/v1`. Neither
`SEED_PROTOCOL_VERSION` nor `derive`, its salt or its info format changes.
