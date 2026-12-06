### Changed (`top_code` runs natively on the chunked routes, BUCKET-TOPCODE-NATIVE A5a, 2026-12-06)

On the chunked routes, `top_code` on an `int8` to `int64`, `uint8` to `uint32` or `float64` column now
runs on the native operator, on the explicit and the automatic entry. Output values, Arrow types and
the `top_code_generalized` warning counts equal the pandas path. Any other source type, such as
`float32`, still runs on the pandas path and reports `source_type_not_numeric`. The unified route is
unchanged.
