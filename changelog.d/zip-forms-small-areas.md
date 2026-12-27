Breaking: a `geo_generalize` column with `type: zip` writes an empty cell for a value that is not a ZIP code of 5 or 9 digits, and for 112 more 3-digit prefixes

### Changed (ZIP cells and small areas in `geo_generalize`, GEO-ZIP-FORMS, 2026-12-27)

- A cell is read as a ZIP code only when it has 5 digits, 9 digits, or 5 and 4 digits with a hyphen or a space between them. Blanks around it are ignored, and a number is read as the whole number it holds. Any other cell that is not blank takes the last step of the cascade, `suppress`, and comes out empty. Examples are `2134`, `12` and `K1A 0B1`.
- The run says how many such cells a column has, in the new warning `warning/geo_generalize_zip_unreadable`. A ZIP that lost its leading zeros is one cause. It is not padded, because the value alone does not say which ZIP it was. Store ZIP codes as text, or pad them to 5 digits before the run.
- The population behind the 3-digit step now comes from the 2020 Census (Demographic and Housing Characteristics File, all ZCTAs with the same first three digits). Six prefixes with 20,000 people or fewer are new: 202, 204, 205, 369, 753 and 772. The 17 prefixes of the earlier list, from the 2000 Census, are still withheld. The `zip5` step counts rows only: it can keep a full ZIP that `k_threshold` rows share.
- A 3-digit prefix without a census count is withheld too. These are prefixes not in use, military mail, and the island areas 008 and 969.
- The warning `geo_generalize_cascade` counts only rows below the first step of the configured cascade. With `[zip3, state, suppress]`, a run in which every row keeps 3 digits gives no warning. A cell that is not a ZIP code counts in `geo_generalize_zip_unreadable` only, and a blank cell in neither.
- A warning of a strategy inside `nested` now names the column that holds the JSON text, for every strategy.
