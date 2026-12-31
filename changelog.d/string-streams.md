### Changed (declared text, whole-number and date columns stream, STRING-STREAMS, 2026-12-31)

A job whose declared columns are all `string`, `integer` or `date`, with `error_policy` `fail` or
`null` and no `output_format`, now streams its output, so it is no longer limited by memory.
`execution_mode='stream'` accepts it. The output and the counts are the same as before. A bad
value on a late row still publishes nothing; the partial counts of such a failed run go up to the
block that failed.
