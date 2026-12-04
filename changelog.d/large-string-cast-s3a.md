### Changed (a targeted `large_string` column runs on the unified slice, LARGE-STRING-CAST S3a, 2026-12-04)

A table under 100,000 rows with a masking rule on a `large_string` column (written by Polars, DuckDB and some Parquet writers) now runs on the unified slice, like the same table with a `string` column. Before, it went to the pandas oracle. The rule can be `redact`, `truncate`, `text_redact`, `text_mask`, `hash`, `faker`, `categorical`, `bucket_perturb`, `date_shift` or `fpe`. The output is the output of the oracle on the same table. If one array holds more than 2 GiB of text, nothing changes and the table stays on the oracle.

Tables of 100,000 rows or more, and a targeted column with its own `when:`, keep the oracle. No reason code, `--json` shape or contract changes.
