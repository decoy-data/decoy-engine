### Added (card mask that keeps the BIN, MASK-KEEP.2, 2026-12-10)

`fpe` with `checksum: luhn` takes an opt-in `keep_bin: 6` or `keep_bin: 8`. The masked card keeps its first 6 digits (BIN) or 8 digits (ISO/IEC 7812-1:2017 IIN), its length and its separators, and ends in a valid Luhn digit. The account digits are FF1-encrypted with the kept prefix added to the tweak, so the same seed gives the same output and `unmask` reverses it. Nothing changes unless a config names the option.

Plan compile refuses a bad value or combination with three new codes: `plan/fpe_keep_bin_invalid`, `plan/fpe_keep_bin_requires_luhn` and `plan/fpe_keep_bin_non_fpe_strategy`. The Python handler runs the option on every route. The compiled kernel has no path for it, so every native route declines the column with `fpe_checksum_not_native` and the kernel refuses a direct call. `strategy_catalog()` does not offer the option yet. What the kept prefix reveals is in `docs/what-we-cannot-prove.md`.
