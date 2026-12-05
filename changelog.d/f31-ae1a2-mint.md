### Added (SafeName and SafePath mints, F31 AE1a2, 2026-12-04)

Internal only: `decoy_engine._safe_text` gains `SafeName.identifier` and `SafePath.local_display`.
Each mints only when the calling function is listed in the mint registry, and the path rules
withhold URLs, userinfo, queries and connection strings. A `SafeText.literal_template` slot now
prints a minted name or path and withholds any other value. `approve_name` moved into the leaf;
`decoy_engine.reasons` still exports the same object.
