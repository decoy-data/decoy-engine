### Changed (Experimental: `arrow_to_frame` pandas blob filter, DATE-RANGE-SENTINEL S5a-1a, 2026-11-30)

`arrow_to_frame` now passes pyarrow only the pandas descriptors of the fields the table still holds. A malformed or mismatched descriptor of a column that a projection removed no longer breaks the conversion or changes another column. The signature is unchanged.
