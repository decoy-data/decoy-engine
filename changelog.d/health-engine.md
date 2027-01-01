### Fixed (faults found in a code review, HEALTH-ENGINE, 2027-01-01)

- `bucketize` with `declared_integer_output: null` on a column declared as a whole number compiles;
  it stopped with a Python error. An explicit `declared_integer_output: false` now gives the plan
  one option pair, as the serialized plan already did; the output type, values and route do not
  change.
- The count of short spans that `text_mask` handled is the same in chunks as in one run. The
  `text_mask_sub_floor_span_handled` warning also carries one integer `spans.<detector>` count for
  each detector that handled a span.
- A starter reads `source.age` in a `when` as the column `age`, as a run does. A column that a
  `when` compares only with text keeps its text read after a review; a column that it compares
  with a number stays a number.
- `profile_columns` with `sample_strategy="head"` and a row cap reads the first rows. It took random
  rows, so its results can change.
- The check of an aggregate's input types asks the provider registry of the caller for the columns a
  provider writes, as the planner does. A rebound provider can remove a compile refusal that the
  default registry gave.
