Breaking: `run_pipeline_isolated` refuses a job that draws from a registered Faker function (`plan/isolated_function_not_carried`): call `run_pipeline`, pass `isolate=False`, or remove the function

### Fixed (an isolated run does not replace a registered function, ISOLATED-FUNCTIONS, 2026-12-29)

- `run_pipeline_isolated` refuses a job that draws from a function registered with
  `register_faker_provider_v2` or `register_faker_provider`, or from a word list of
  `load_custom_providers`. The child process does not have it. The error `plan/isolated_function_not_carried` names the column and the
  registered name.
- The memory probe does not measure such a job, and the notice of the run gives the reason.
