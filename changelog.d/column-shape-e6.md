### Added (run_mask_chunked takes the caller's source schemas, COLUMN-SHAPE-RULE E6, 2026-11-30)

`run_mask_chunked` has a new keyword, `sources`, a `SourceFacts` that carries the caller's Arrow schemas. It gives a schema for each other table of the config, and for the masked table when the input has no chunk. Without it, a multi-table config or a zero-chunk input is refused with `column_shape_required` when a strategy needs a column shape. `None` keeps the old behavior. When the input has a first chunk, the chunk's own schema still decides the shape of the masked table.
