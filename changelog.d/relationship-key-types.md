Breaking: a relationship between a number key and a text key, or between two other key types that never match, is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (key types of a relationship, KEY-TYPES, 2026-12-28)

- The case you meet most: a generated `sequence` is text, and a Parquet child holds the ID as an integer. Add `read_as_text: [cust_id]` to the source of the child. To keep integers in both files, give the sequence `output_type: int` instead.
- A relationship whose two key columns can never hold an equal key is refused with `plan/relationship_key_types_differ`. An example is a customer ID that is a number in a Parquet file and text in a CSV file. Each column of a composite key is checked.
- `decoy validate` refuses it when it can see both types, also for a generated key whose type the config fixes. If only the data shows the type, as for a key that a transform derives, the run refuses before it masks the child table.
- `PandasExecutionAdapter.run`, `run_sequential` and the out-of-core runner check the tables they are given, whoever compiled the plan. A run with a `subset:` gives the same refusal as validation.
- The error names the column and the change that makes the keys match, for example `read_as_text` for a Parquet source.
- A column of unknown type or with only empty cells is not refused. Integers, decimals, floats and booleans still match each other.
- The compiled plan warns with `plan/namespace_key_types_differ` when a number column and a text column share a `namespace` and no relationship.
