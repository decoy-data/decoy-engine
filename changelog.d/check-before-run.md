Breaking: a `PreScanFinding` has six fields, not four; read `table`, `column`, `sources` and `partial` by name.

### Added (a check for unmasked sensitive columns before a run, PRE-RUN-CHECK, 2026-12-27)

`check_unmasked_columns` reads a config and a scan of its sources and names each sensitive column
that the run leaves as it is: table, column, what it looks like, the rule's strategy and whether
only some rows are masked. It holds no value from the data. A column passes only when the config
shows that every detected kind goes in every row: a `text_redact` rule that does not list the kind,
`shuffle` or a `derive` copy of a flagged column is named. A rule that keeps a part on purpose, such
as `truncate` or `fpe` with `keep_first`, counts as masked. With `report_only=True` it never blocks,
and a check that fails reads `not_run`.

A `post_scan.dismissed` entry confirms a column for good, and no longer needs
`post_scan.integrity: true`. For a partial finding or a column with a rule, the entry names
`strategy: passthrough`.
