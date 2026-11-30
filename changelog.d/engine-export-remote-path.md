### Security (Default export drops non-local locations, ENGINE-EXPORT-REMOTE-PATH E1, 2026-11-28)

A default library export (`records.export_lines` without `keep_paths`) no longer leaks a URL,
host, query token or userinfo. A path field or the `pipeline` label keeps its file name only when
the whole value is a plain local path; any other value becomes `(remote location)`. An evidence
name (a fingerprint or `row_counts` key, a strategy table, a warning column and the other loose
names) that `approve_name` refuses gets `(remote location)` or a numbered form, the same for each
raw value in the record. Envelope, label, link and producer keys that the envelope models do not
declare are left out. Each such record is listed under `unstripped`. `Member.shown()` in config
refusals shows `<file>` for any value that is not provably local.

Local paths that change: paths with `@`, `?`, `#` or `%` (`payroll#2026.csv`), paths with a
doubled or leading double separator (`//tmp/x.csv`, `\\server\share\f.csv`) and paths with a
colon outside a drive prefix (`customer:/data/t.parquet`) now export as `(remote location)`. A
run-result `sample.scratch` folder is now reduced to its file name like the other run-result
paths. `keep_paths` output is unchanged.
