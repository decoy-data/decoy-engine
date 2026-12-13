### Fixed (Python 3.12 stack keeps the Python 3.10 results, PF-1, 2026-12-13)

On the Python 3.12.16 bundle stack (pyarrow 26) two source reads gave a different result from the 3.10 stack for the same input. A zoned nanosecond timestamp near the 1677 or 2262 edge was refused as `source_date_unrepresentable`, because the zone offset came from pyarrow, which changed its time zone library between the two stacks. A dictionary column with unsigned 64-bit indices converted instead of being refused as a value pandas cannot hold. Both now give the 3.10 result on both stacks.

A list view column (`list_view`, `large_list_view`) is now profiled as a nested column, so its distinct count is skipped like a list's. Before, the profile failed with `bounded source profile failed (TypeError)`. pyarrow 26 can read a list view from Parquet; a table in memory could always hold one.
