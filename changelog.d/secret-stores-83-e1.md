### Added (secret store grammar and live Vault proof, 83-E1, 2026-12-10)

The secret-reference parser now picks its grammar from one table, `SCHEME_GRAMMARS`, instead of a hard-coded `vault` branch. `store_schemes()` lists the schemes that name a secret store. A new store adds one table row.

`SecretProviderRegistry.register` now refuses a provider named `param` or `store` (`RESERVED_SCHEMES`). Those names are config placeholders and must never resolve. Every other name registers as before.

The Vault adapter's live tests (nine) now run against a real Vault dev server over TLS (`scripts/ci/vault_live.sh`) and pass with zero skips. The adapter bounds connect and read to 10 seconds and passes `raise_on_deleted_version=True` explicitly, so a hvac 3 upgrade keeps the refusal.
