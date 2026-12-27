### Changed (number columns with an empty cell are recognised, NUMBER-COLUMN-DETECTION, 2026-12-27)

The detectors read a whole number in a decimal (float) column as its plain digits, without `.0`. An
SSN, phone, card, MRN, CVV, ZIP code or date column is recognised with or without an empty cell, in a
scan, in a fit and in the post-scan. So `decoy fit` withholds a sensitive number column also when a
cell is empty, and the post-scan names a kept identifier that Parquet stores as decimal numbers.

The same holds for text that an export of a float column wrote: `123456789.0` reads as `123456789`, and
`1.23456789E+08` too, because it holds every digit. `1.23457E+08` does not, so it stays as it is. An
amount written with two decimals, such as `1234567890.00`, is not read as a whole number. A run masks
the cell as the file writes it, so `123456789.0` and `123456789` get different `hash` values.

A float column does not say whether a cell was written as `30387` or `30387.00`. Whole amounts in a
float column can therefore look like ZIP codes or phone numbers, as they do in a whole-number column:
a fit withholds such a column and the post-scan can warn about it. A column matches a kind only when
at least half of its cells do (40% when the column name says the kind), so amounts with cents do not.

`starter_config` keeps `redact` for a Parquet column stored as decimal numbers, because `hash` and
`fpe` cannot read one. The note now says which kind the scan found:
`found ssn, stored as decimal numbers` (new note kind `stored_decimal`). To keep a join, store the
column as text or whole numbers.
