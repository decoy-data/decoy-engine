### Fixed (subset preflight no longer prints key categories, AE-PREFLIGHT-DTYPE, 2026-12-13)

Subset preflight refusals for float keys and key type mismatches named the full column type. For an Enum or a fixed-category Categorical key, that text listed the categories, which are cell values. The messages now name the type family only, for example `Enum`.
