Breaking: composite members never deliver the row's own source value, so self-picked members and affected lone localities change once, a `composite_custom` slot with too few values refuses, and `generate_bundle` with `frames` now needs `deterministic=True` and a typed source for every output column

### Changed (composite members, NO-OWN-VALUE S3a, 2026-12-23)

Composite members never deliver the row's own source value. In `composite_name_email`, `composite_person`, `composite_provider` and `composite_custom`, a picked member (`first_name`, `last_name`, `dob`, `provider_name`, `practice_address`, every custom slot) whose keyed pick is the row's own value gets a second keyed pick over the other values, under the group namespace plus `/computed:own-value`. A member whose first pick was allowed keeps its output.

`email` is built from the delivered names. `npi` and the email domain are unchanged. Grouped `composite_address` and `composite_city_state_zip` outputs keep their bytes. A lone address or city/state/zip column now excludes the source values of the roles it does not list, and a lone address also checks its source street, so its locality can move once.

A `composite_custom` slot with fewer than two values, or two values that include the source, refuses with `own_value_no_alternative` or `own_value_forced_swap`. These errors read `masking draw` and name no table or column, on every route. A direct `generate_bundle` call with `frames` now needs `deterministic=True` and a typed source for every output column, or it refuses with `deterministic_requires_source_and_seed`.

`SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked members and affected lone localities to move back once.
