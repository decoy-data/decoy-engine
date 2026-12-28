### Fixed (warning counts on the chunked lane, CHUNK-WARNING-COUNTS, 2026-12-28)

A run that masks a table in chunks now reports the same counts as a full-frame run for
`email_mask_malformed_values`, `ip_prefix_malformed_values`, `top_code_generalized`,
`date_shift_group_value_empty`, `fpe_partial_plaintext_disclosure` and
`text_mask_sub_floor_span_handled`. Before, a chunked run could report the counts of one chunk, or
several partial warnings for one column. Masked output does not change.

The `text_mask_sub_floor_span_handled` detail has one more key per detector, `handled_<detector>`,
with the same count that `by_detector` shows. A per-chunk result of a run with an `fpe` column has a
`checked_values` entry in `quality_metrics`, the number of values behind `total_values`.
