Breaking: `decoy_engine.register_secret_provider` and `decoy_engine.ConnectorAuthError` are removed from the package root; import `register_secret_provider` from `decoy_engine.secret_providers`, where it works as before, and note that `ConnectorAuthError` is deleted (nothing raised it)

### Removed (root surface, 24zj W7, 2026-12-05)

The last two pending rows are gone from the root-surface table, and the `pending` reason kind is no longer accepted, so a new `pending:` row fails the reason check. `register_secret_provider` stays at `decoy_engine.secret_providers` because the published Vault integration example calls it. The engine root now exports only names with a recorded reason. The floors `HEAD_FLOOR` (350) and `MIN_NAMES` (1186) in `tests/sentry/release` are unchanged and were not lowered.
