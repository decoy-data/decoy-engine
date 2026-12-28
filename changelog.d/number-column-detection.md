### Changed (detectors read whole numbers as digits, NUMBER-COLUMN-DETECTION, 2026-12-27)

The detectors read a whole number in a float column as its plain digits, without `.0`. A text cell
written as `123456789.0`, `1.23456789E+08` or `1.23456789E8` reads as its written digits; `1234567890.00` stays an
amount. The rule holds in a scan, a fit and the post-scan. `decoy fit` withholds a sensitive number
column also when a cell is empty.

Whole amounts in a float column can look like ZIP codes or phone numbers, as whole-number columns can.
A kind is reported when enough of the non-empty cells match it.

A floating-point Parquet column gets `redact` from `starter_config` when the usual strategy of its kind
cannot read decimals. The note says so: `found ssn, stored as decimal numbers` (note kind `stored_decimal`).
