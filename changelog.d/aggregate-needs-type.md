Breaking: a `derived_aggregate` `sum`, `mean`, `min` or `max` over a column it cannot calculate with, text among them, is refused (`plan/derived_aggregate_needs_type`), as is a whole-number `sum` past the 64-bit range (`plan/derived_aggregate_total_out_of_range`).

### Fixed (aggregates need a column type, AGGREGATE-TYPES, 2026-12-31)

`sum` and `mean` of `derived_aggregate` take numbers, `min` and `max` also dates. Declare the source column `as integer`
or `as decimal`, for `min` and `max` also `as date`. `count` takes every column. New reason code:
`plan/derived_aggregate_needs_type`.

A generate aggregate over a number generator calculates with numbers: the `sum` of 1, 2, 3, 4 is 10, and its
column has a number type. The source column does not change.

On a generated column, `output_type: int` or `decimal(n)` makes an aggregate calculate with the numbers, also over text.
`min` and `max` take generated dates (`windowed_date`, or `output_type: date`), `sum` and `mean` refuse them.

A generate aggregate reads a column with an `output_type` as the job writes it.
A `sum` is exact over the whole numbers it reads; one past the 64-bit range is refused (`plan/derived_aggregate_total_out_of_range`).
Blank cells are left out of every aggregate, also in a date column or a dictionary column.
