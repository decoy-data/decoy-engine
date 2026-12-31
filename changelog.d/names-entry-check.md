Breaking: a table, column, reference, namespace or layout name that begins `scheme://user:password@` with anything after it is now refused (`name_holds_password`); rename the column or table.
### Changed (a name that holds a password is refused where it comes in, NAMES, 2026-12-30)

A validated or compiled config, source headers, names files, footers and supplied tables as a run
or a profile prepares them, profiled frames, scan and subset sources, review decisions and the
exact and DP fit refuse a name that itself begins `scheme://user:password@`, with
`config/name_holds_password` and a position, never the name. The config parsers report it as
`PipelineConfigError`. SQL discovery, policy expansion, unmask and standalone validators do not
check yet.
