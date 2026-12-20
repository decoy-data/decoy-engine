### Fixed (a nested integer column keeps large integers beside a null, NESTED-SOURCE-EXACT, 2026-12-19)

A source column such as `list<int64>` that held a null inside one of its lists was read into pandas as `float64` for every cell, so each integer above 2**53 was rounded. The same happened for a list inside a struct, a `large_list`, a `fixed_size_list`, a list of lists and an unsigned list. A gated write over such a column (`formula` with a `when:`) then refused or returned the rounded integer.

The source read now rebuilds only these columns: a list-like or struct column with an integer leaf under a list and a null in that leaf. A cell that holds a null integer becomes an `object` array of Python integers and `None`. A cell with no null keeps the integer array pyarrow gives, and a column with no null leaf is not reread. Nested formula math on a cell that holds a null integer now gives Python integers, so the output type follows the source integer type and not `double`.

A list view (`list_view` or `large_list_view`) column is now read exactly as well. pyarrow 24 read a sliced list view with its real rows as `None`, which lost data in any read of such a column. The source read rebuilds every list view as a list before pyarrow converts it, including a view inside a list, a struct or a map.
