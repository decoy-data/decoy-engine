### Added (`keep: [state]` for address groups, GEO-KEEP G2, 2026-12-22)

`composite_city_state_zip` and `composite_address` take `provider_config: {keep: [state]}` on the masked members, with `state` declared as a `passthrough` column outside the group. The state is delivered exactly as the source had it, including its Arrow type, and city and zip come from a row of that state. A null or unknown state stays as written and its row draws from the whole table. Three pending reasons: `plan/composite_keep_invalid` (the config check refuses a bad `keep` before any source is read), `warning/locality_keep_unknown_value` and `warning/locality_small_candidate_set` (both are counts of rows, never a value).

#### Changed (address draws leave out the source row's own values, GEO-KEEP G2, 2026-12-22)

Every address-group draw now leaves out the rows of the source row's own city, zip and state (the source state on a full mask), and a masked street is never the source street. A masked address changes from the 0.28.19 output, and a full mask no longer returns the source state. The framed draw of the two address generators takes the typed `member_sources` of every role, so a call with `frames` and no member sources is refused with `deterministic_requires_source_and_seed`. The post-run determinism sample includes a kept role in the source tuple.
