### Fixed (redact keeps the type of a non-string literal, TYPE-ROUNDTRIP S2, 2026-12-04)

`redact` with an int, a float that is not NaN or a bool `redact_with` now writes `int64`, `double` or `bool` on every pandas route and in every chunk, with a nullable field. Before, a column with a null became `double`, an all-null chunk was typed `null`, and a chunked job whose chunks differed in nulls failed with `chunked_schema_mismatch`. `group_key` and `derived` columns that read a redacted column now see `0`, not `0.0`. A `when:`-gated or nested call, an int outside `int64`, NaN and `None` keep the earlier output.

A `derived` expression that reads an `Int64` or `boolean` column now gets plain Python values, so its bounds and `slice()` apply to those cells as they do to other columns.

The pandas `redact` output type for an int, float or bool literal now equals the native kernel's type, so the kernel test that pinned that difference now asserts they agree. `derived` bounds keep an integer above 2**53 exact, and a `derived` identity over a `UInt32` or `Int32` column keeps its type.
