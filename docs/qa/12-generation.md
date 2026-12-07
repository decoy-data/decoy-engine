# 12. Generation

Status: plan

## What it covers

`mode: generate`: building tables from a schema with no source data. Column types
`sequence`, `faker`, `categorical`, `reference`, `formula`, `derived`,
`derived_aggregate`, `constant`, `distribution`, `windowed_date`, `group_key`,
`grouped_series` and `statistical` (section 13). Options `unique`, `unique_together`,
`pooled`, `null_probability` and `locale`.

## Expected behaviour

- Same seed (or master key and label) and same config give byte-identical tables.
- Each column's stream depends on the column's own name and config, so two columns with
  identical settings do not produce identical values (roadmap row 24i).
- Numbers stay numeric inside the generator: arithmetic in `derived` and ordering in
  `grouped_series` work on numbers, not strings (row 24j).
- The schema is strict per type. A misspelled option, a bad `faker_type`, negative
  weights or a duplicate column name is refused at validate (row 24k).
- `reference` columns draw only from generated parent keys. There are no orphans.
- `unique: true` is accepted on `sequence`, `categorical`, `faker` and `reference`, and
  refused elsewhere with `config.generate_unique_unsupported`. A domain too small for
  the row count is refused at validation.
- `unique_together` makes listed pairs of `reference` columns distinct.
- A `faker` column on an eligible type pools automatically at 50,000 rows or more
  (about 10,000 values, so it repeats). `pooled: false` turns that off. `pooled: true`
  does not force it on.
- Generation runs on Python and NumPy only. The Rust companion does not affect it.
- `--rows N` previews a generate pipeline at small size and writes nothing.

## Checks

| Id | Run this | What should happen |
|---|---|---|
| GEN-01 | Generate a three-table schema twice with the same seed, in two processes. | Byte-identical output files. |
| GEN-02 | Two `faker` columns with identical settings (`first_name`) in one table, 10,000 rows. | The columns draw from separate streams, so they are not equal row for row. Some rows can match by chance; fail only if they match on every row. |
| GEN-03 | `sequence` with `start: 100`, `step: 5`; then `step: 0`. | 100, 105, 110 and so on; then refused at validate. |
| GEN-04 | `categorical` with weights 0.7, 0.2, 0.1 on 100,000 rows; then weights that are all zero; then a negative weight. | Each share is within 4 standard errors of its weight, √(w(1−w)/n): ±0.6, ±0.5 and ±0.4 points. Then both bad configs refused at validate, naming the column. |
| GEN-05 | `reference` child of a generated parent, 60 children over 30 parents. | Every child key exists in the parent table. Row count is exactly 60. |
| GEN-06 | `reference` with `min_per_parent: 2`, `max_per_parent: 4`; then bounds the row counts cannot satisfy. | Every parent has 2 to 4 children; then refused. |
| GEN-07 | `unique: true` on a `faker` `uuid4` column of 500 rows; on a `categorical` with 5 categories and 500 rows. | First has 500 distinct values. Second is refused at validation as a domain too small. |
| GEN-08 | `unique: true` on a `formula` column; `unique: true` with `pooled: true`; `unique: "true"`. | `config.generate_unique_unsupported`; `config.generate_unique_conflict`; `config.generate_option_type`. |
| GEN-09 | `unique_together: [[item_id, shelf_id]]` with 600 rows over 50 by 20 parents; then 1,200 rows. | 600 distinct pairs; then refused, since only 1,000 pairs exist. |
| GEN-10 | `faker` `first_name` at 200,000 rows; the same at 500 rows; the same with `pooled: false`. | The first has at most 10,000 distinct values (`DEFAULT_POOL_SIZE`). Record the distinct counts for all three, and confirm the same seed reproduces each. |
| GEN-11 | `derived` column `price * quantity` over generated float and sequence columns. | Numeric result, correct to the row. Not string concatenation. |
| GEN-12 | `null_probability: 0.25` on 100,000 rows; then `null_probability: 1.5`. | The null share is within 0.55 points of 25% (4 standard errors). Then refused at validate. |
| GEN-13 | A column option misspelled (`weigths`), an unknown `faker_type`, a duplicate column name. | Each refused at validate with exit 1, naming the column. |
| GEN-14 | Generate `city`, `state` and `zip` as three `faker` columns. | **Exploratory.** Record how often the three agree. Coherent geography is not available in generate mode yet (see the open point). |
| GEN-15 | Generate a plan where a unique column needs the whole column at once. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_unique`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-16 | Generate a plan where a derived column reads its sibling columns row by row. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_derived`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-17 | Generate a plan where a formula column is coerced as a whole column. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_formula`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-18 | Generate a plan where a grouped series sorts by group and restores order. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_grouped_series`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-19 | Generate a plan where a derived aggregate reduces a whole column. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_derived_aggregate`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-20 | Generate a plan where a group key needs group-scoped keys across the table. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_group_key`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-21 | Generate a plan where an inherit column reads its own table. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_inherit_self`. The output equals the whole-table output. |
| GEN-22 | Generate a plan where the provider draw path has no batch stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_provider_batch`. The output equals the whole-table output. |
| GEN-23 | Generate a plan where a composite provider column draws a group of fields. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_provider_group`. The output equals the whole-table output. |
| GEN-24 | Generate a plan where a custom provider callback has no batch-stable output. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_provider_custom_callback`. The output equals the whole-table output. |
| GEN-25 | Generate a plan where the provider name does not resolve to a registered provider. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_provider_unresolved`. The output equals the whole-table output. |
| GEN-26 | Generate a plan where a conditional categorical column reads a sibling row by row. | If the table has a streamed column and nothing else reads this column, the run takes the streamed core and `GenerationResult.declines` lists the column with the code `route.gen_legacy_categorical_condition_on`. Otherwise the run keeps the whole-table route and `GenerationResult.reason` is `legacy:` plus that code. The output equals the whole-table output. |
| GEN-27 | Generate a plan where the categories are not a non-empty list. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_categories_not_a_nonempty_list`. The output equals the whole-table output. |
| GEN-28 | Generate a plan where the weights do not match the categories. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_weights_do_not_match_categories`. The output equals the whole-table output. |
| GEN-29 | Generate a plan where the conditional category entries are malformed. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_by_entries_malformed`. The output equals the whole-table output. |
| GEN-30 | Generate a plan where an integer category is outside the 64-bit range. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_int_category_outside_int64`. The output equals the whole-table output. |
| GEN-31 | Generate a plan where the categories are not one supported scalar type. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_mixed_or_unsupported_category_types`. The output equals the whole-table output. |
| GEN-32 | Generate a plan where a reference column points at its own table. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_to_own_table`. The output equals the whole-table output. |
| GEN-33 | Generate a plan where a reference with a per-parent count bound needs repair over the whole column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_cardinality_repair`. The output equals the whole-table output. |
| GEN-34 | Generate a plan where a reference with a fitted fan-out needs the whole column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_fitted_fanout`. The output equals the whole-table output. |
| GEN-35 | Generate a plan where a reference column names a parent column that is not in the plan. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_parent_unresolved`. The output equals the whole-table output. |
| GEN-36 | Generate a plan where a reference column's parent column cannot stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_parent_ineligible`. The output equals the whole-table output. |
| GEN-37 | Generate a plan where reference columns form a cycle. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_reference_cycle`. The output equals the whole-table output. |
| GEN-38 | Generate a plan where a column in a unique_together pair needs the whole column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_unique_pair`. The output equals the whole-table output. |
| GEN-39 | Generate a plan where a column with fresh determinism has no repeatable stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_determinism_fresh`. The output equals the whole-table output. |
| GEN-40 | Generate a plan where a windowed date anchored through a reference needs the parent row. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_via`. The output equals the whole-table output. |
| GEN-41 | Generate a plan where a windowed date anchor is not a column of its table. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_not_in_table`. The output equals the whole-table output. |
| GEN-42 | Generate a plan where a windowed date anchor is not an earlier column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_not_earlier`. The output equals the whole-table output. |
| GEN-43 | Generate a plan where a windowed date anchor cannot be reproduced per row. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_not_reproducible`. The output equals the whole-table output. |
| GEN-44 | Generate a plan where a windowed date anchor column cannot stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_ineligible`. The output equals the whole-table output. |
| GEN-45 | Generate a plan where a windowed date anchor has an unsupported type. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_windowed_date_anchor_type_unsupported`. The output equals the whole-table output. |
| GEN-46 | Generate a plan where a lookup column is in a table with no rows. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_empty_table`. The output equals the whole-table output. |
| GEN-47 | Generate a plan where a lookup column emits only nulls. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_all_null_output`. The output equals the whole-table output. |
| GEN-48 | Generate a plan where the lookup list value type is not known before the draw. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_value_type_unknown`. The output equals the whole-table output. |
| GEN-49 | Generate a plan where a lookup list holds a null entry. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_null_entry`. The output equals the whole-table output. |
| GEN-50 | Generate a plan where a lookup list holds a NaN entry. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_nan_entry`. The output equals the whole-table output. |
| GEN-51 | Generate a plan where a lookup list is not one scalar type. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_lookup_value_type`. The output equals the whole-table output. |
| GEN-52 | Generate a plan where an inherit column names a parent that is not in the plan. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_inherit_parent_unresolved`. The output equals the whole-table output. |
| GEN-53 | Generate a plan where an inherit column's via reference is not an earlier column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_inherit_via_not_earlier`. The output equals the whole-table output. |
| GEN-54 | Generate a plan where an inherit column's parent cannot stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_inherit_parent_ineligible`. The output equals the whole-table output. |
| GEN-55 | Generate a plan where a statistical column depends on a column that cannot stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_dependent`. The output equals the whole-table output. |
| GEN-56 | Generate a plan where a statistical column has no compiled spec. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_spec_unknown`. The output equals the whole-table output. |
| GEN-57 | Generate a plan where a statistical column's spec is not pinned to a snapshot. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_spec_unpinned`. The output equals the whole-table output. |
| GEN-58 | Generate a plan where a statistical column has no declared cell format. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_type_inferred`. The output equals the whole-table output. |
| GEN-59 | Generate a plan where a statistical column has no declared type. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_untyped`. The output equals the whole-table output. |
| GEN-60 | Generate a plan where a statistical condition column is not an earlier column. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_condition_not_earlier`. The output equals the whole-table output. |
| GEN-61 | Generate a plan where a statistical condition column cannot stream. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_statistical_condition_ineligible`. The output equals the whole-table output. |
| GEN-62 | Generate a plan where a faker column uses a custom or unresolved provider. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_faker_custom_or_unresolved_provider`. The output equals the whole-table output. |
| GEN-63 | Generate a plan where a table repeats a column name. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_duplicate_column_name`. The output equals the whole-table output. |
| GEN-64 | Generate a plan where a column has a generator kind that has no streamed route. | The run keeps the whole-table route. `GenerationResult.reason` is `legacy:` plus the code `route.gen_legacy_unknown_kind`. The output equals the whole-table output. |

## Open points

- **Coherent composites are not reachable from generate mode.** The 2026-11-08 audit
  found generated New York ZIPs starting with 5, 0, 4 and 7, and `composite_person` as a
  `faker_type` producing plain words. Roadmap row 24p (GEN-PROVIDERS) is not started.
  GEN-14 documents the gap; it is expected to fail until 24p ships.
- A generated child does not inherit a parent attribute (`claims.member_state` matched
  its member's state 6% of the time in the audit). No build row was found for this.
- `distribution` in `docs/strategies.md` means "sample from a snapshot dict", while
  roadmap row 24q adds parametric `distribution` (uniform, poisson, zipf) and `constant`
  in a PR not yet merged. Confirm which is in V1 before writing checks for them.
- A `formula` column that reads a later-declared `formula` sibling sees a null
  placeholder, silently. Confirm validate refuses forward references.
- Rows 24n (GEN-REL: parent-anchored date windows, self-reference hierarchies) is not
  started. Leave those out of V1 QA unless it lands.
