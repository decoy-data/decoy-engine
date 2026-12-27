### Fixed (a number with a huge exponent no longer stops Python, NUMBER-EXPONENT, 2026-12-27)

A CSV cell or a text cell such as `1e2147483648` (an exponent of ten or more digits) could end the
Python process on Linux without a message, or give a wrong number on any system. It now counts as text
that is no number, as `1e400` does. An id such as `8849e16348876223060ed1` had the same effect.

- A CSV column with such a cell is read as text. The other columns, and every file without such a
  cell, are read as before, with the same values.
- `bucketize` and `top_code` report the cell as a `format_error`. A negative exponent of that length
  counts as 0. In a text column `top_code` gives a whole number of any size above the cap its
  `over_label`; before, a very large one did not finish.
- New in `decoy_engine.profiling`: `long_exponent_mask`, for a program that calls `pandas.read_csv`
  itself.
