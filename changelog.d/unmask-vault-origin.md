Breaking: `unmask_pipeline` with a vault needs `vault_origin="proven"` or `"stated"` for every vaulted column that a full-length `hash` alone did not make, and raises `runtime/vault_origin_unproven` without it

### Changed (unmask asks where a vault comes from, UNMASK-VAULT-ORIGIN, 2026-12-30)

A vault does not record which run wrote a file, so `unmask_pipeline` now takes what you know as
`vault_origin`. Pass `"proven"` when you checked that one run wrote the vault and the files, or
`"stated"` when you only know it; one `VaultWriter` that recorded several runs is `"stated"`.
Without either, only full-length `hash` columns come back, and any other vaulted column that holds
a value is refused with `runtime/vault_origin_unproven` before anything is returned. The new status
`vault_reversed_unverified` marks values that are not proven, and each column report counts
`restored` and `left_masked` cells. Vault files are unchanged.

A caller can pass `pipeline_sha256` to `DeliveryStage.open` or `PublicationRequest`. The
publication record then carries it as `decoy-publication/v2`; without it the record is `v1` as
before.

Text comes back in one Unicode spelling per token: two spellings of one text, or two UTC offsets
of one instant, share a token.
