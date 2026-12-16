### Fixed (repeated Parquet column names refused the same way on PyArrow 24 and 26, PF-1b, 2026-12-15)

A Parquet file with a repeated top-level column name is refused with the same message on both supported PyArrow versions, including when the read asks only for other columns. A missing or malformed file raises the same error type and text that PyArrow gives, and a badly encoded name on a nested column the read does not use no longer breaks the read.
