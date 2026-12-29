Breaking: `run_pipeline_isolated` refuses a job that draws from a registered Faker function (`plan/isolated_function_not_carried`): call `run_pipeline`, pass `isolate=False`, or remove the function

### Fixed (an isolated run does not replace a registered function, ISOLATED-FUNCTIONS, 2026-12-29)

- `run_pipeline_isolated` refuses a job that draws from a function registered with
  `register_faker_provider_v2` or `register_faker_provider`, or from a word list of
  `load_custom_providers`. The child process does not have it. The error `plan/isolated_function_not_carried` names the column and the
  registered name.
- A job can also be refused although it would not draw from the function: when the function is for an
  optional pool of `composite_person` that the job does not ask for, or when a generated `faker` column
  has a type that only its own locale has.
- The memory probe does not measure such a job, and the notice of the run gives the reason.
