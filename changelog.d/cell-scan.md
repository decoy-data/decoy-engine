### Added (count of cells with an exact sensitive form, CELL-SCAN, 2026-12-27)

A scan counts, in every column that holds text, the non-empty cells with an email address, US
social security number, payment card number, IBAN or US phone number in an exact form, in total
and per kind. The counts cover the rows the scan read. `scan-set/v1` gains `cell_scan` on each
field (`null` where the column was not checked), and `TableScan.cell_scans` holds the same counts.
Only counts are kept. PII scores, candidate flags, drift and verdicts are unchanged.
