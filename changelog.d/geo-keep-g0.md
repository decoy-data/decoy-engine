Breaking: the shipped reference table `us_zip5_city_state` is version 2.0 with no `population` column

### Changed (full GeoNames locality table, GEO-KEEP G0, 2026-12-21)

The shipped table `us_zip5_city_state` now holds 40,977 rows for 50 states and DC, from GeoNames
postal codes (CC BY 4.0). It has the columns `id`, `zip`, `city`, `state` and `state_name`. The
`population` column is gone, so a `joint_mask` that lists it is refused with
`joint_mask_column_not_in_reference`.

The three address composites read this one table, and `us_localities.csv` is deleted. Every masked
and generated address changes, and so does every `joint_mask` output on this table. `geo_generalize`
with a `state` level now finds the state of any ZIP in the table.

`NOTICE` carries the GeoNames credit. `scripts/reference_tables/build_us_zip5.py` rebuilds the
table from the committed snapshot. Each shipped table has a SHA-256 pin in the registry.
