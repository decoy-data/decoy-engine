### Added (count of cells with an exact sensitive form, CELL-SCAN, 2026-12-27)

`detection/cell_scan.py::count_cells` counts the non-empty cells of a text column that hold an
email address, US social security number, payment card number, IBAN or US phone number in an exact
form, in total and per kind. It returns counts only. No scan output changes: nothing calls it yet.
