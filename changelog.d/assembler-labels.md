### Fixed (assembler labels, ASSEMBLER-LABELS, 2026-12-03)

A source file can store pandas column labels that differ from its real field names. Examples are a
relabelled field, two fields that swapped labels, a stored index named like a data column, and
integer, `None` or tuple labels. These sources now run. The engine names every column by its field
name, whatever the stored labels say. A rule, a `when:` predicate and the profile all use the field
name, and each output column holds the values of the field the rule named. Before, a rule or a
`when:` predicate could read the wrong column, or the source column could be copied over a masked
one.

A rule that names a stored label instead of the field name now gets the unknown-column error.
The unused pandas-adapter `read_parquet` helper is removed.

The pandas metadata of an output Parquet file is rebuilt from the output schema, so a stored
source label is never carried into the output.
