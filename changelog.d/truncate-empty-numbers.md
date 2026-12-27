### Changed (truncate reads whole numbers with empty cells, TRUNCATE-EMPTY-NUMBERS, 2026-12-27)

A `truncate` rule on a column of whole numbers with an empty cell now runs. The empty cell stays
empty and the other cells give the same text as without an empty cell. Before, the run stopped with
`null_bearing_int_unsupported`. This also lets the `gdpr` and `pci` disguises run on such a column.
`categorical` still refuses it.

`truncate` cuts the text it gets, so the ZIP code `2134` stored as a number gives `213`. Use
`geo_generalize` for US ZIP codes.
