### Added (Closed text sources for safe text, F31 AE1b2, 2026-12-06)

`decoy_engine.safe_output` exports `SafeText`, `SafeName`, `SafePath`, `SafeCount`, `WITHHELD`,
`register_mint_callers`, `safe_reason_summary` and `safe_error_label`. The last two are the only
functions that may call `SafeText.from_closed_source`: one reads a reason summary from a catalog
snapshot taken at import, the other the closed exception label. The names are internal and no
existing text or behavior changes.
