### Changed (`bucketize` runs natively on the chunked routes, BUCKET-TOPCODE-NATIVE A5b, 2026-12-07)

On the chunked routes, `bucketize` on an `int8` to `int64`, `uint8` to `uint32` or `float64` column
now runs on the native operator, on the explicit and the automatic entry. Output values and Arrow
types equal the pandas path. A `bucketize` column that declares an integer output, or has a width
of `2**53` or more, still runs on the pandas path. When a `bucketize` column runs natively and
another column of the same table stays on the pandas path and can raise a row error, the whole table
runs on the pandas path, so the failing chunk returns every row error in order. The unified route is
unchanged.
