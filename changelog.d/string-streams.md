### Changed (declared text, whole-number and date columns stream, STRING-STREAMS, 2026-12-31)

A job whose declared columns are all `string`, `integer` or `date`, with `error_policy` `fail` or
`null` and no `output_format`, now streams its output, so it is no longer limited by memory.
`execution_mode='stream'` accepts it. Several unlinked tables stream one by one when every table of
the job can stream; if one cannot, the job stays in memory as before. In an `auto` run that splits
such a job, the memory estimate can leave out an input that is then read whole.

The output, its types and the counts of a finished run are the same as before, with one exception: a
`group_key` whose group column is empty in every row is written as `string` when streamed, where the
whole-table route writes an Arrow `null` column.

Cells that `null` replaces no longer use memory that grows with their number. A bad value on a late
row still publishes nothing; the partial counts of such a failed run go up to the block that failed,
and with bad values in several columns or tables either may be named. A run given a sink writes these
tables through it, and the result no longer holds them.

