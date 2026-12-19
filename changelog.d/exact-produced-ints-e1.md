### Fixed (a `derived` column keeps large integers beside a missing value, EXACT-PRODUCED-INTS, 2026-12-19)

A `derived` expression that gave an integer on one row and a missing value on another produced a `float64` column, so an integer above 2**53 was rounded and one at or above 2**63 changed type. The handler now builds the column from the original integers: `int64`, or `uint64` past the signed range, and a nullable integer array when a row is missing. The value and the missing rows reach the output exactly, and a later `derived` reader of that column sees the exact integer, including an unsigned one.

The final conversion to Arrow now checks object columns first. Integers that no single Arrow type holds exactly (an integer a float cannot represent beside a float, or integers that fit neither `int64` nor `uint64` together) are refused with `masked_output_not_convertible`, naming the column and no value. FK key arrays use the same integer range rule as the new shared helper; their errors and messages are unchanged.

#### Changed (one numeric model for `derived`, EXACT-PRODUCED-INTS E1, 2026-12-19)

The `derived` evaluator, its comparisons, functions and bounds now see only Python numbers. A NumPy scalar used to round a Python integer to its own width, so one mixed comparison could pick the wrong branch. Four results change, and the first three reach a masked `Float32` column (a pandas-written parquet file with `Float32` reads back as one):

- A comparison with an integer above 2**24 is exact. It was rounded to float32.
- Arithmetic on a `Float32` column (`c + 1`, `c * 2`) runs at 64 bits, in type and in value. It ran at 32 bits.
- A comparison with a float literal compares the stored float32 value exactly, so `c == 0.1` is now false. It was true.
- Division and floor division of floats follow IEEE on every route: a zero divisor gives a signed infinity or NaN. A native float or literal division by zero used to fail the run. Integer-only `1 / 0` and `1 // 0` still fail.

Bounds are parsed once and clipped exactly. A quoted integer bound (`"9223372036854775809"`) stays an exact integer. A float32 result is now clipped by its bounds, which it skipped before. An integer past the interpreter's digit limit, or text that is not a number, is refused as `derived_bounds_invalid` without echoing the value. An inverted interval is compared exactly and refused without the numbers. A float clipped by an integer or decimal bound lands on the nearest float inside the interval, and an interval with no such float fails the row with a fixed reason. A `Float32` column with no missing cell stays `float32` when it is selected unchanged.

A derived column in generation keeps exact integers: `int64`, or `uint64` past the signed range, with the null rows in place. Integers that fit neither together, or an integer a float cannot hold beside a float, are refused with `generation_value_type_mismatch`.
