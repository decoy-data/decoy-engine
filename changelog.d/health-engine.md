### Fixed (faults found in a code review, HEALTH-ENGINE, 2027-01-01)

- `bucketize` with `declared_integer_output: null` on a column declared as a whole number compiles;
  it stopped with a Python error.
