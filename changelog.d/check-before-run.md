Breaking: a `PreScanFinding` has six fields, not four; read `table`, `column`, `sources` and `partial` by name.

### Added (a check for unmasked sensitive columns before a run, PRE-RUN-CHECK, 2026-12-27)

`check_unmasked_columns` reads a config and a scan of its sources and names each sensitive column
that the run leaves as it is: table, column, what it looks like, the rule's strategy and whether
only some rows are masked. It holds no value from the data. A column passes only when the config shows that every detected
kind goes in every row. A rule that can leave a value readable, `bucketize`, `top_code` and
`shuffle` among them, is named, and so is a `derive` copy of a flagged column.

A `post_scan.dismissed` entry confirms a column for good, and no longer needs
`post_scan.integrity: true`. For a partial finding or a column with a rule, the entry names
`strategy: passthrough`.
