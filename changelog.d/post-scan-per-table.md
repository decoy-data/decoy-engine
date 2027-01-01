### Fixed (post-scan output check judges each table once, GATE-PER-TABLE, 2027-01-01)

With `post_scan.integrity` on, the check now judges each table while the run still holds what it
masked: the same rows, the same removals and the same typed values. A collected run no longer
copies a source table to disk or reads it again at the end, and a run the check blocks leaves no
sealed quarantine file. A mask table with no result or no source to compare with ends with a named
reason instead of a clean report. A date column with an `output_format`, or a number such as `007`,
that a mask wrote back as the source spelled it is blocked on the full-frame, mixed and sequential
routes, in memory and with a sink.
A mask table supplied by a `source_loader` is judged on the sequential route with a sink too.
