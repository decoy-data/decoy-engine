### Changed (post-scan warns about kept columns, POSTSCAN-KEPT, 2026-12-27)

With `post_scan.integrity: true`, a `passthrough` column that still matches a detector is now a
`warning` in the report, not `info`. The message says how to confirm the choice with a
`post_scan.dismissed` entry, which turns the finding back into `info`. A warning does not block a
run, and `post_scan.ner_findings: fail` does not fail a `passthrough` column. Exit codes and the
report tag do not change.
