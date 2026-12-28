### Fixed (a number with a huge exponent no longer stops Python, NUMBER-EXPONENT, 2026-12-27)

A CSV cell or a text cell such as `1e2147483648` (an exponent of ten or more significant digits) could end the
Python process on Linux without a message, or give a wrong number on any system. It now counts as text
that is no number, as `1e400` does. An id such as `8849e16348876223060ed1` had the same effect.

- A CSV column with such a cell is read as text, all its cells. The other columns keep their types and
  values, unless the records are wider than the header and the cell is in the extra first fields.
- `bucketize` reports the cell as a `format_error`, or reads it as 0 when the exponent is negative.
  `top_code` does the same in a pandas `string` column. In an object column it compares the exact
  number, so one above the cap gets `over_label`.
- New in `decoy_engine.profiling`: `long_exponent_mask`, for a program that calls `pandas.read_csv`
  itself.
