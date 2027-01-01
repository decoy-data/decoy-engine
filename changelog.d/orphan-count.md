### Changed (orphan counts and fixed-width errors, ORPHAN-COUNT, 2027-01-01)

A job with `orphan_policy: preserve` or `remap` that finds orphan rows now says so, as `warn`
does: one `orphan_fk` warning per relationship, with the count in `orphan_rows`. Its `note` says
that the rows keep their original key values (`preserve`) or that the parent column's rule was
applied to their keys (`remap`; a key the rule cannot mask is handled as a row error). The job is
not blocked and its output does not change. One entry point cannot count:
`run_mask_pipeline_chunked` masks a child without its parent's keys, so no warning from it does not
mean that there are no orphan rows.

A fixed-width line that cannot be read now has the reason code `runtime/fixed_width_parse_error`. The
error names the table, and carries `line`, `column`, `expected_length` and `found_length` where
they apply. The message says what to fix and does not hold the line's content.
