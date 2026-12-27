### Changed (a CSV scan reads number columns as the file writes them, SCAN-READS-TEXT, 2026-12-27)

`scan_sources` shows the detectors the text of each number column in a local CSV file:

- An SSN, ZIP code or CVV that starts with 0 is recognised.
- One empty cell does not change what the scan says about a number column. `starter_config` writes the
  same rule and the same note with and without it, so a key joins two files also when one of them has
  an empty cell.
- An amount written with decimals, such as `30387.00`, is not reported as a ZIP code or a phone number.

A column whose filled cells are all written as whole numbers has the type `integer` and an exact count
of different values, also above 2^53. A decimal column stays `float`, and so does a column with no filled
cell. A comparison with an older scan of the same file can show a kind the older scan does not hold.

A starter written for such a column can keep a part of the value: a ZIP code column with an empty cell
gets `truncate` with 3 digits, the rule every ZIP code column gets.

The scan stops with `runtime/lazy_source_changed` when the file has another number of rows the second
time it is read. A CSV in S3 or GCS keeps the typed read, so its leading zeros are not seen.
`profile_columns` takes the optional `text`, the columns as the source writes them.
