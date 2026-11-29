### Added (shared digit checks, FIT-CODES-TEXT slice E, 2026-11-29)

`decoy_engine.profiling` now exports `ascii_digits_mask` and `leading_zero_mask`. The first is true for a cell that is only ASCII digits. The second is true for an optional sign, a zero, then another ASCII digit. The scan leading-zero count and the digit-class learner both use them, so the scan now counts signed codes such as `-01` and no longer counts a zero followed by a Unicode digit. The starter-config note says the count only.

`distribution_snapshot_document` takes an optional keyword `padded_code_columns`. A digit-only categorical column named there, and withheld by a detector or by the release floor, is written as redacted free text with its lengths and digit class and no labels. Without the keyword, or with `include_values=True`, nothing changes.
