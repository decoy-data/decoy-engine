# 16. Token vault and unmask

Status: plan

## What it covers

Reversing a mask: `unmask_pipeline` for `fpe` columns, and the encrypted token vault
(`vault: true` on a column plus `decoy run --vault PATH`) that makes one-way strategies
reversible.

## Expected behaviour

- A vault is written only when both are true: a column declares `vault: true` and the
  operator passes a vault path. Otherwise a mask run writes no vault.
- `vault: true` needs a namespace, and is refused on `fpe` (already reversible) and on
  `passthrough` (never masked): `vault_requires_namespace`, `vault_strategy_reversible`,
  `vault_strategy_unmasked`.
- The vault (`decoy-vault/v3`) is a file of libsodium secretstream segments with an
  authenticated header. Its key derives from the run's mask key and the vault's own
  random id, so the vault plus the mask secret recovers every vaulted source value.
- Any change to a v3 file (header, segment order, a dropped or cut segment) is refused as
  `vault_tampered`. A wrong secret, or an edited `key_check` or `vault_id`, gives
  `vault_key_mismatch`. A `decoy-vault/v2` file still opens (read-only); a `decoy-vault/v1` file gives `vault_format_unsupported`.
- A vault written under a different seed-protocol version is refused before decryption
  (`vault_protocol_version_mismatch`). A wrong key gives `vault_key_mismatch`.
- `unmask_pipeline` takes the same config the mask run used. It reports a status per
  column: `reversed_unverified` for `fpe`, `vault_reversed`, `vault_reversed_unverified` or
  `vault_miss` for vaulted columns, `irreversible` for one-way columns with no vault, `untouched` for unmasked
  columns, `not_reversed_mixed` for a column that fpe made only in part.
- An fpe column is reversed only when the config proves how every non-null cell was made. A
  child key reverses with its parent's rule. A mixed column keeps its masked values.
- Where two source values masked to the same output, that entry is dropped and counted
  in `ambiguous_dropped`. Exact round trips are guaranteed only for collision-free
  maskings such as `hash` under a namespace.
- The vault file is not byte-reproducible (random IV and timestamp). Its contents are a
  pure function of config and sources.

## Checks

| Id | Run this | What should happen |
|---|---|---|
| VAULT-01 | Mask with `fpe` on an SSN column, then `unmask_pipeline` with the same config and secret. | Every value round-trips exactly. The column reports `reversed_unverified`. |
| VAULT-02 | Unmask VAULT-01's output with a different secret. | Values do not match the source, and the column still reports `reversed_unverified`: FF1 is unauthenticated, so a wrong key gives plausible wrong values with no error. |
| VAULT-03 | `hash` column with `vault: true` and a vault path, then unmask with the vault and no `vault_origin`. | Every value recovered. Status `vault_reversed_unverified`, `left_masked` 0. With `vault_origin="proven"` the status is `vault_reversed`. |
| VAULT-04 | Same column with `vault: true` but no vault path; and a vault path with no `vault: true` column. | No vault file is written in either case. |
| VAULT-05 | `vault: true` with no namespace; on `fpe`; on `passthrough`. | `plan.vault_requires_namespace`; `plan.vault_strategy_reversible`; `plan.vault_strategy_unmasked`, all at compile. |
| VAULT-06 | Two runs of one pipeline with different data. Unmask the second output with the first vault and no `vault_origin`, for each strategy that accepts `vault: true`. | Full-length `hash`: only values the two runs share come back. Every other strategy: `runtime.vault_origin_unproven` with the column names, and nothing is returned. |
| VAULT-07 | Open a vault with a different mask secret. | `runtime.vault_key_mismatch`. |
| VAULT-08 | Truncate the vault file; corrupt its magic bytes. | `runtime.vault_unreadable` for both. |
| VAULT-09 | `faker` column with `allow_collisions: true` and `vault: true` where two sources share a masked value; unmask with `vault_origin="proven"`. | Those entries are dropped. `ambiguous_dropped` is non-zero in the header and in the unmask report, and `left_masked` counts the cells. No value is recovered wrongly. |
| VAULT-10 | Search the vault file's bytes for a known source value. | Absent. Only the JSON header is readable, and it holds no values. |
| VAULT-11 | `fpe` with `validate_luhn: true` on a column where one source value fails Luhn, then unmask. | Luhn-valid sources round-trip exactly. The invalid one returns with its body exact and last digit normalised, and the report carries the caveat. |
| VAULT-12 | Unmask a table with an `fpe` column behind a `when:` and a second plain `fpe` column. | The gated column keeps its masked values: `not_reversed_mixed`, cause `when_gate`. The second column round-trips. |
| VAULT-13 | Unmask an `fpe` child key under each `orphan_policy`. | `fail` and `remap` round-trip. `preserve` and `warn` give `not_reversed_mixed`, cause `orphan_policy`, and the values stay masked. |
| VAULT-14 | Unmask a two-column `fpe` child key where one row had one null part. | The full keys round-trip. Both columns report one row with a null key as not recoverable. |
| VAULT-15 | Mask a `faker`, a `categorical` and a drawing `formula` column with `vault: true` and no `namespace`, then unmask with the config as written, the vault and `vault_origin="proven"`. | Every value recovered, `vault_reversed`. |

## Open points

- The `unmask.py` docstring says the config "carries the job seed (the secret)" and that
  anyone holding the config can reverse FPE. With the mask secret now required and held
  outside the config, that statement looks stale. Confirm what unmask needs today.
- `tokenize` uses a platform-supplied vault writer, which is a different mechanism from
  this file vault. The two share a word and little else; QA and docs should keep them
  apart.
- The compatibility contract calls the vault "the catastrophic one": a format change
  strands old vaults forever. There is no check here that an older vault file still
  opens. Add one with a stored fixture.
- FPE reversal is always reported `reversed_unverified`. A user cannot tell a correct
  reversal from a wrong-key one (VAULT-02). Decide whether that is acceptable for V1.
