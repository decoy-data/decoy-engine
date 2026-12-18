### Fixed (value-keyed masking docs, KEY-ONE, 2026-12-18)

The key-derivation guide now says that a `faker` rule with `deterministic: false` still needs the
mask secret when it sets `allow_collisions: true`, and that `vault: true` needs a secret of its own.
The backend guide now says to set `deterministic: true` and a `namespace` on the outer `nested`
column, not on a `provider_config.rules[]` child, and that a deterministic `coherent_with` group keys its bundle by
the first member in sorted name order. The strategy reference now gives the provider-based default
`namespace`.
