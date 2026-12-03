### Fixed (assembler labels, ASSEMBLER-LABELS, 2026-12-03)

A source whose pandas labels are integers or tuples (a Parquet file written from a frame with
integer or MultiIndex columns) now masks like any other source. The engine reads each such column
under its field name, so a plan that names the column by its field name finds it, and the output
fields equal the source fields.

A table whose stored pandas labels differ from its field names (a relabelled field, two fields
swapped, a stored index named like a label) is now refused before masking, with
`output_assembly_columns_mismatch`. Before, a rule or a `when:` predicate could read the wrong
column, or the raw source column could be copied over a masked one. To fix such a file, drop its
stale pandas metadata.
