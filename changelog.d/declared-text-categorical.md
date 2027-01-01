### Fixed (declared text on a categorical column, CAT-TEXT, 2026-12-31)

A categorical (dictionary) Parquet column of strings with a declared text type is read as text.
Before, the run refused it with `declared_cast_input_type_incompatible`.
