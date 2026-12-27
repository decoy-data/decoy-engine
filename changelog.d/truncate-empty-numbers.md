### Changed (truncate reads whole numbers with empty cells, TRUNCATE-EMPTY-NUMBERS, 2026-12-27)

A `truncate` rule runs on a column of whole numbers with empty cells, in pipelines and in the
`gdpr` and `pci` disguises. `truncate(3)` on `60601, 7, empty` gives `606, 7, empty`: each empty
cell stays empty and every other cell is read as the whole number. `categorical` refuses such a
column with `null_bearing_int_unsupported`. A `truncate` rule with `when:` on a number column is
refused, in chunked runs from the source schema, before the first chunk.

`truncate` cuts the text it gets, so the ZIP code `2134` stored as a number gives `213`. Use
`geo_generalize` for US ZIP codes.
