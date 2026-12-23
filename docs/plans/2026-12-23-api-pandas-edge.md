Status: plan

# API-PANDAS-EDGE: one typed schema for in-memory data, Arrow in and Arrow out

Date: 2026-12-23. Revision 1. Base: engine `origin/main` `a8234c9` (0.28.19). CLI `origin/main` `22d343a` (pins `decoy-engine==0.28.19`).

Roadmap row: 15b API-PANDAS-EDGE in CLI `docs/roadmap/no-guessing.md` (1.x, engine and CLI). V1 is not released. This plan is work ahead: slice S1 is additive and waits for nothing.

Rules consulted: dev-rules `README.md` (routing table), `00-universal.md`, `development-loop.md` (PLAN), `profiles/local-operations.md`, `risk-and-exceptions.md`, `feature-dev.md`, `api-and-compatibility.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `architecture.md`, `reuse-first.md`, `proportionality.md`, `security.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/compatibility-contract.md` (3.4, 3.6, 4.1); CLI `docs/roadmap/no-guessing.md`, `post-1.0-plan.md` ("The rule"), `2.0-holding.md`, `working-rules.md` sections 3 and 4.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo under `src/decoy/`. Line numbers are at the base commits above. Probes ran on pandas 2.3.3 and pyarrow 26.0.1 with the CLI venv and the engine checkout on `PYTHONPATH`. The engine has no `.venv` yet.

Risk: R2 (type meaning of source data, a public surface, the value-leak rule). No slice is R3.

## 1. Goal and the pinned guarantee

Goal of the row: in-memory data reaches the engine as Arrow with one schema. That schema is resolved once, from the physical types and the config's declarations, before admission and staging. A DataFrame is converted once, at the API edge, with that schema. Nothing reads a cell to pick a type.

What S1 promises, and nothing more:

1. Two new functions exist in a new module, `decoy_engine.contracts.source_schema`: `resolve_source_schema` and `typed_source_table`. Neither takes a DataFrame. Neither imports pandas.
2. `resolve_source_schema` returns the same schema for the same physical schema and the same column entries. It receives no cell, so no cell can change its answer.
3. A column whose physical type is Arrow `null` (what a pandas `object` column and an untyped all-null column look like before any cell is read) gets its type from a declaration, or is refused with a "declare this" message that names the column.
4. A table built from a DataFrame with the resolved schema gives the same `run_pipeline` output bytes as the same data handed over as an Arrow table.
5. No call that works today changes: no output byte, default, reason text or refusal. No existing function calls the new code. The two no-guessing sentry baselines do not change.

## 2. Non-goals

- No change to `run_pipeline`, `profile_source`, `prepare_declared_sources` or any route. Wiring the resolver into the run is S4.
- No pandas-touching code in the engine. The one DataFrame converter is a CLI slice (S3).
- No removal or deprecation. `arrow_to_frame`, `arrow_to_frame_pair`, `arrow_to_series`, `widened_columns`, `generated_table_to_pandas` and `PandasExecutionAdapter` stay as they are. Rows 16 to 19 own them.
- No change to `declared_arrow_type` or its vocabulary. It has no float, binary or `date64` name (probe: `float64`, `double`, `binary`, `date64`, `time64[us]` give `None`). See Open points.
- No cast between two real types. A typed column keeps its physical type even when `dtype:` names another.
- No PyCapsule intake in S1 (see section 3 for why).
- `read_csv_source` and `read_fixed_width` return DataFrames. Row 4 owns them.

## 3. Established solutions

Search actually run on 2026-12-23: four WebSearch calls and three WebFetch calls (the Arrow PyCapsule page was read; the Polars page redirected and the pandas method page gave 404, so those two were not read). In the codebase: `rg` for `from_pandas`, `Schema.from_pandas`, `infer_dtype`, `_pandas_meta`, `declared_arrow_type`, and the two sentry baselines. Local probes checked each pyarrow claim below.

| Source | What it says | Use here |
|---|---|---|
| `pyarrow.Table.from_pandas(df, schema=, preserve_index=, safe=)` (Arrow pandas integration docs; probe) | With `schema` the output has exactly that schema. A schema column missing from the frame raises. A frame column not in the schema is dropped without a word. `safe=True` refuses a lossy cast (`1.5` to `int64` raises). Error text quotes a cell (`Could not convert 'x' with type str`). | The S3 converter is this one call with the resolved schema. The edge must check column sets itself and must report failures by class only. |
| `pyarrow.Schema.from_pandas` on a zero-row slice (probe) | Reads dtypes only. `object` gives `null`. `float64`, `Int64`, `string`, `datetime64[ns, UTC]`, `uint64`, `ArrowDtype` give their exact types. On the full frame the same call infers: an `object` column of text gives `string`, an all-null one gives `null`, a mixed one raises. | "Physical dtype" is the zero-row schema. It is pyarrow's own dtype table, not a hand copy. |
| Arrow PyCapsule interface (arrow.apache.org, read) | `__arrow_c_stream__` exports a stream with no pyarrow dependency. `requested_schema` is best effort: the producer may ignore it, and it is "not to allow arbitrary schema transformations". A capsule is consumed once. | Not a way to declare types. A pandas frame exports through `from_pandas` with no schema (probe: an `object` all-null column arrives as `null`, values inferred), so taking "any Arrow object" would let inference back in. S1 takes `pa.Table` only. |
| DataFrame interchange protocol (pandas docs via search) | pandas 3.0 deprecates `__dataframe__`. pandas 2.3 `from_dataframe` already prefers the PyCapsule path and recommends it for new work. | Do not build on the interchange protocol. |
| Polars (search) | `polars.from_arrow` takes `ArrowArrayExportable` and `ArrowStreamExportable`, and a `schema`. Polars implements the PyCapsule interface from 1.3. | Pattern: accept Arrow objects, let the caller state the schema. `schema_overrides` was not confirmed by the search. |
| narwhals (search, Quansight post) | Consumes `__arrow_c_stream__` and exports it; falls back to `to_arrow`. | Confirms the direction. No dependency added: one `from_pandas` call does not need a compatibility layer. |
| DuckDB, Ibis | The searches returned nothing on them. | No claim made. |

Design followed: explicit schema at the boundary, as in `pyarrow.csv.ConvertOptions(column_types=)`, which the F06 contract already cites (`contracts/declared_casting.py:9`). Custom code left: the rule that picks a declared type for a `null` field, about 60 lines. No library knows this config.

## 4. Current state

1. The engine run is already Arrow in and Arrow out. `run_pipeline` takes `Mapping[str, pa.Table | LazySource]` (`execution/_pipeline.py:112-114`) and `ExecutionResult.outputs` is `dict[str, pa.Table]` (`execution/_adapter.py:70`). No public run entry takes a DataFrame.
2. A supplied table with no descriptor is profiled from the table itself (`profile/_source.py:157-179`, `ResidentTableSource`). But a config with a mask table must have a non-empty `sources:` block (`config/_pipeline.py:275`), and a same-name descriptor is profiled from its file.
3. The DataFrame edge is in the CLI. `CLI:api.py:37` imports pandas at module load. `_arrow_schema` calls `pa.Schema.from_pandas(value, preserve_index=False)` (`CLI:api.py:334`), which reads cells. `_to_pa_table` calls `pa.Table.from_pandas(value, preserve_index=False)` (`CLI:api.py:265`), which reads them again. The table is then written to a temp Parquet file (`CLI:api.py:326`) and read back. So one frame has its schema derived twice from cells and once from a footer. `decoy.scan` uses the same staging (`CLI:api.py:773`).
4. On return, `decoy.mask` converts with `generated_table_to_pandas` or `table.to_pandas()` (`CLI:api.py:704`).
5. The CLI has no `pandas` extra. pandas arrives through the engine (`pyproject.toml:60` in the engine).
6. Declarations that exist today. A mask column may carry `dtype`, "the declared dtype of this column's raw source value" (`config/_tables.py:139`), resolved to an exact Arrow type by `declared_arrow_type` (`contracts/declared_dtype.py:83`). A column may carry the F06 contract `logical_type` plus `parse_format` (`config/_tables.py:146-147`, `contracts/declared_casting.py:141`), whose input is text, or bytes when `binary_input` is true (`contracts/declared_casting.py:200`). Its parsed type comes from `arrow_type` (`declared_casting/_boundary.py:77`).
7. The declaration boundary checks names, not types. `check_columns_declared` (`profile/_declared_columns.py:237`) refuses a source column the config does not list. Its message names a position, never the column, because an undeclared name may be a data value (`profile/_declared_columns.py:3`). The run calls it at `execution/pipeline/_routing_facts.py:90-94`. The one staging writer is `stage_typed_sources` (`declared_casting/_stream.py:101`).
8. Sentries. `tests/sentry/layout/test_no_pandas_import.py` counts every pandas import and every `.to_pandas` or `.from_pandas` (`tests/sentry/layout/_no_infer_scan.py:48`). `tests/sentry/layout/test_no_runtime_inference.py` counts `Table.from_pandas` without a schema, every `Schema.from_pandas`, `pa.array` without a type and the rest; its `SETUP_TIME` exempt list is empty (line 40). Baselines today: 207 pandas entries, 947 inference entries (9 `Table.from_pandas:no-schema`, 1 `Schema.from_pandas`, 5 `infer_dtype`; other rows own them). The CLI baselines list `decoy/api.py::_arrow_schema::Schema.from_pandas` and `decoy/api.py::_to_pa_table::Table.from_pandas:no-schema`.
9. Public surface. A new root name needs a row in `tests/sentry/baselines/root-surface.json` and a dated owner `approved_growth` decision (`tests/sentry/release/test_root_surface.py:3-5`). `contracts` declares no `__all__` and is on the counted list (`contracts/stability.py:79-81`), so a module there is importable by path, has the documented internal tier and adds nothing to the census. The CLI already reads `decoy_engine.contracts.stability` this way (contract 3.6).
10. Pandas metadata. About 20 modules read the `b"pandas"` schema blob through `_pandas_meta` (for example `execution/native/_real_type_admission.py`, `execution/_mem_estimate_schema.py`, `safe_output/_file_metadata.py`). That is where a frame's dtypes are read again inside the engine. S1 does not touch it.
11. Size rule: 600 lines goal, 700 max (`tests/sentry/test_module_size.py:72-73`).

## 5. Design

### 5.1 The names (S1)

New module `contracts/source_schema.py`. Two functions, no class.

```python
def resolve_source_schema(
    table: str, columns: Sequence[Mapping[str, Any]], physical: pa.Schema
) -> pa.Schema: ...

def typed_source_table(data: pa.Table, resolved: pa.Schema) -> pa.Table: ...
```

`columns` is the table's column entries from the config (`tables[i].columns`). Only `name`, `dtype` and the five F06 keys (`CONTRACT_FIELDS`, `contracts/declared_casting.py:227`) are read. `physical` is the schema the data has before any cell is read: `table.schema` for Arrow, the zero-row schema for a frame.

### 5.2 The resolution rule

For each field of `physical`, in order:

| Physical type | Column entry | Resolved type |
|---|---|---|
| Any type with no `null` inside | any, or none | The physical type. The declaration is not read. |
| `null` | `dtype` that `declared_arrow_type` resolves | That type. |
| `null` | no usable `dtype`, F06 contract present | `binary` when `build_contract(...).binary_input`, else `string`. |
| `null` | `dtype` set, names no exact type, no F06 contract | Refused, by name. |
| `null` | entry with neither | Refused, by name. |
| `null` | no entry for this name | Refused, by position. |
| Nested with `null` inside (`list<null>`, `struct` child, `dictionary<values=null>`) | any | Refused, by name. S1 resolves top level only. |

`dtype` is read before the F06 contract because it is the config's direct statement about the raw value. The result is `physical` with each `null` field replaced by `field.with_type(resolved)`. Field order, nullability and metadata are kept.

`typed_source_table` applies a resolved schema to an Arrow table. A `null` column is cast to its resolved type (a cast from `null` cannot fail and reads no value). Every other column is passed through as the same object. If no column changed, the input table is returned. If one changed, the `b"pandas"` schema key is dropped, because it would still describe the old type; other keys stay. A `resolved` schema whose names or non-null types differ from `data.schema` is a caller bug and raises `ValueError`.

### 5.3 The edge converter (S3, CLI)

One function replaces `_to_pa_table` and `_arrow_schema` in `CLI:api.py`:

1. Frame: `physical = pa.Schema.from_pandas(frame.iloc[:0], preserve_index=False)`. Zero rows, so no cell is read.
2. The existing name gate runs on `physical` (`prepared_sources`, as today).
3. `resolved = resolve_source_schema(name, columns, physical)`.
4. Frame: `pa.Table.from_pandas(frame, schema=resolved, preserve_index=False, safe=True)`, inside the existing `_class_only` wrapper, then drop the `b"pandas"` key. Arrow table: `typed_source_table(table, resolved)`.

The schema is derived once and used for the gate, the conversion and the run. pandas is imported inside this function only.

### 5.4 Messages

One new reason code, config namespace: `source_column.type_undeclared`, summary "A source column has no physical type and no usable declared type." It goes in a new catalog file with `since=UNRELEASED`, as `reasons/runtime/_validator_dates.py` did.

A PR may add a code this way. The rule is `CONTRIBUTING.md:57`: declare a new reason with `since=UNRELEASED`, name it in the `changelog.d/` fragment as the code span `config/source_column.type_undeclared`, and do not edit `REGISTRY_VERSION` (`reasons/_registry.py:26`, `1.46.0`), the `docs/reasons.md` version sentence, a `reason-manifest-v*.json` fixture, `consumer-contract.json` or `reason-registry-release.json`. Release prep stamps them. dev-rules `profiles/local-operations.md:151` says the same: the version is stamped at release and PRs only add codes. `CONTRIBUTING.md:59` names two checks to run before merge: `python scripts/release/reason_release_pin.py --check` and `python scripts/dev/registry_renumber.py --check --main origin/main`.

Registry tests S1 keeps green: `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_baseline_frozen.py`, `tests/sentry/test_reason_minor_fixtures.py` (an unreleased identity needs no minor fixture), `tests/sentry/test_reason_policy_single_source.py`, `tests/sentry/test_reason_registry_when_rows.py` and `tests/sentry/release/test_reason_unreleased_import.py` (the new catalog file must bind `UNRELEASED as UNRELEASED`).

The error is `PipelineValidationError(message, path=..., code=...)` (`errors.py:40`), the class and text shape of `source_refusal` (`profile/_csv_reader.py:207`). Table and column names go through `name_text` (`_execution_error.py:26`), which prints `<name>` for a name that fails `approve_name`.

| Case | Text after `source_column.type_undeclared: source <table> ` | `path` |
|---|---|---|
| No declaration | `column <column> has no type in the data and none in the config; add dtype to the column, or give the column a typed dtype before the call` | `tables.<table>.columns.<column>.dtype` |
| Inexact `dtype` | `column <column> declares a dtype that names no exact Arrow type; use string, large_string, bool, an integer width, date32, timestamp[unit] or decimal128(p, s)` | same |
| Nested | `column <column> has an untyped nested field; cast it to a typed list, struct or dictionary before the call` | none |
| No entry | `column <i> of <n> has no type in the data and no config entry; list every column of the table` | none |

A message holds table and column names, positions and counts, and fixed type names. It never holds the declared `dtype` text, a cell or exception text. A column is named only when its name matched a config entry, so the name is a config identifier. This keeps the position rule of `profile/_declared_columns.py:3` for names the config does not know.

## 6. Design notes

- Deep module (architecture). Pain: the CLI derives a frame's schema in two functions, and the engine will need the same answer for supplied tables in S4. One function owns the rule; callers pass a schema and get a schema.
- Interface segregation. The resolver takes column entries and a schema, not the whole config and not the data. It cannot read a cell because it never holds one.
- Dependency direction. The rule sits in `contracts` (tier of `config` and `profile` in `.importlinter`), so `profile`, `execution` and the CLI can all call it. It imports `pyarrow`, `contracts.declared_dtype`, `contracts.declared_casting`, `reasons`, `errors` and `_execution_error` only.
- No new structure beyond one module. No registry, no class, no option.
- Pattern followed: explicit column types at the read boundary (`pyarrow.csv.ConvertOptions`), and `Table.from_pandas(schema=)` for the conversion.
- Where each fact lives once. Declared `dtype` to Arrow type: `declared_arrow_type`. F06 input kind: `DeclaredColumnContractV1.binary_input`. pandas dtype to Arrow type: pyarrow, through the zero-row schema. Name text: `name_text`. Null-field rule: `resolve_source_schema`. The refusal text shape is the one copy: `source_refusal` lives in a module that imports pandas (`profile/_csv_reader.py:44`), so `contracts` cannot import it.

## 7. Behavior

- Same inputs, same schema. The answer does not depend on row count or cell values.
- A table with no `null` field resolves to its own schema, and `typed_source_table` returns the same table object.
- An all-null `null` column with `dtype: decimal128(10, 2)` becomes a `decimal128(10, 2)` column of nulls with the same length.
- Nothing is logged. S1 adds no log line, so the logging item of the done-state has nothing to wire. S3 adds none either: a refusal is raised, not logged.

## 8. Failure modes

| Failure | What happens |
|---|---|
| `null` field, nothing declared | Coded refusal by name, before any conversion. |
| `dtype: float64` on a `null` field | Refused as inexact. The remedy in the text (type the column in the frame) works. See Open points. |
| `dtype` with white space around it | Resolves as today: `declared_arrow_type` strips first (`contracts/declared_dtype.py:85`). S1 does not change that resolver. |
| Invalid F06 fields on a raw entry | `build_contract` raises `DeclaredCastContractError`, the registered value-free rejection. It passes through. |
| Column name that is a locator or holds a secret | Printed as `<name>`. |
| Duplicate field names in `physical` | Each resolves by name. The run's own guard still refuses them (`execution/_guards.py:76`). S3 must run that check before converting. |
| Mixed `object` column under `dtype: string` (S3) | `from_pandas` raises `ArrowTypeError`. The edge reports the class only. The `3` is never turned into `"3"`. |
| Frame column not in the resolved schema (S3) | `from_pandas` would drop it. The name gate refuses it first. |
| A raised error keeps a cause | The refusal is raised outside any `except` block. Tests assert `__cause__ is None and __context__ is None`. |

## 9. Slices

| Slice | What | Risk | Contract bucket | Depends on | Tests | Docs | Sentry baselines |
|---|---|---|---|---|---|---|---|
| S1 (engine) | `contracts/source_schema.py`, one reason code | R2 | 1.x minor: adds names and a code beside the old ones | nothing | section 10 | changelog fragment, `_MAP.md` contracts row | none change |
| S2 (CLI) | Additive Arrow path: a function that takes `pa.Table` data and returns Arrow, as a new function beside `decoy.mask`. `decoy.mask` keeps its result. pandas imported lazily | R2 | 1.x minor | V1 released; an engine release with S1; CLI minimum pin | new API tests; `decoy.mask` goldens unchanged | CLI API page, `versioning.md` list | CLI pandas baseline: `api.py::None::import pandas` moves into a function |
| S3 (CLI) | The one converter (5.3). `decoy[pandas]` extra. An undeclared `object` column is refused; the timing and form of that refusal are a product decision | R2 | Changes an experimental surface (`2.0-holding.md`, "Not frozen in 1.x") | S2 | frame cases of section 10 moved to the CLI; refusal text | "Experimental:" changelog line, API page | CLI inference baseline shrinks: `_to_pa_table::Table.from_pandas:no-schema` and its `via:` rows go. |
| S4 (engine) | The declaration boundary resolves supplied schemas once; admission and staging read that schema | R2 | "1.x if opt in, else 2.0"; whether and when the run does this is a product decision | rows 5 and 14 | route parity on typed-null columns | contract 3.4 | engine `_pandas_meta` readers shrink |
| S5 (engine, CLI) | A source declared as supplied in memory, so the CLI stops writing a temp Parquet file | R2 | 1.x minor: a refusal becomes a success | S3; config schema review | no temp file; same bytes | config reference | none expected |

S2 and S3 get their own CLI plan. The two engine names are internal by path in S1. The engine release that S2 pins registers them as experimental (registry row and the contract 3.6 list). Removing the engine's pandas exports stays in rows 16 to 19.

Tickets. One tracker ticket per slice. The title starts with the repo it changes.

| Ticket | Risk | Playbook | Blocked by |
|---|---|---|---|
| `engine:` S1, source schema resolver and reason code | R2 | feature | nothing |
| `cli:` S2, Arrow in and Arrow out function | R2 | feature | S1 in a released engine, the CLI pin, V1 released |
| `cli:` S3, the one DataFrame converter and the `pandas` extra | R2 | contract | S2 |
| `engine:` S4, the run resolves supplied schemas once | R2 | contract | roadmap rows 5 and 14 |
| `engine:` and `cli:` S5, in-memory source (one ticket per repo, engine first) | R2 | contract | S3 |

## 10. Acceptance tests for S1

Written first; each fails before the module exists. `tests/unit/contracts/test_source_schema.py`:

| Id | Test | Asserts |
|---|---|---|
| AT1 | `test_typed_fields_keep_their_physical_type` (parametrized: int64, uint64, double, bool, string, large_string, date32, `timestamp[ns, tz=UTC]`, `decimal128(10, 2)`, duration, `dictionary<string>`, `list<int64>`) | resolved equals physical, also when `dtype` names another type |
| AT2 | `test_null_field_takes_its_declared_dtype` (string, int64, date32, `decimal128(10, 2)`, `timestamp[us, tz=UTC]`) | exact resolved type; order and other fields kept |
| AT3 | `test_null_field_under_a_cast_contract_is_text_or_binary` | `string` for a text format, `binary` for `cobol/comp-3/v1`; `dtype` wins when both are set |
| AT4 | `test_null_field_without_a_declaration_is_refused_by_name` | code, `path`, exact message; no cause, no context |
| AT5 | `test_inexact_dtype_is_refused_without_echoing_it` (`float64`, `decimal`, a non-string) | code; the dtype text is absent from the message |
| AT6 | `test_unsafe_names_are_withheld` | `<name>` in place of a URL-shaped column name |
| AT7 | `test_null_field_with_no_entry_is_refused_by_position` | "column 2 of 3"; the name is absent |
| AT8 | `test_untyped_nested_field_is_refused` (`list<null>`, struct child, `dictionary<values=null>`) | code |
| AT9 | `test_all_null_column_becomes_typed_nulls` | type, length, null count; untouched columns are the same objects; `b"pandas"` key dropped, another key kept |
| AT10 | `test_a_typed_table_is_returned_unchanged` | `is` the input |
| AT11 | `test_a_schema_for_another_table_is_a_value_error` | `ValueError` |

`tests/integration/arrow_edge/test_frame_and_arrow_agree.py` (pandas is a test dependency; these model the S3 recipe):

| Id | Test | Asserts |
|---|---|---|
| AT12 | `test_cells_do_not_change_the_resolved_schema` | Four frames with the same dtypes and different `object` cells (text, ints, mixed, all null) give equal zero-row schemas and equal resolved schemas |
| AT13 | `test_frame_in_equals_arrow_in_output_bytes` (`execution_mode` auto and `full_frame`) | `run_pipeline` on the converted frame and on the same data built as `pa.table` with the resolved schema: equal tables with `check_metadata=True`, and equal IPC stream bytes |
| AT14 | `test_mixed_object_column_fails_closed_under_a_declared_type` | Arrow raises; no table is produced |
| AT15 | `test_arrow_out_round_trips_types` | pass-through columns of the output keep `decimal128`, `date32`, zoned timestamp, `uint64` above 2**53 and a typed-null `string` column, with equal values |
| AT16 | the two sentries, unchanged baselines | `git diff --stat tests/sentry/baselines/pandas-imports.json tests/sentry/baselines/runtime-inference.json` is empty and both sentry files pass |

What this is and is not: AT1 to AT11 are enumerated cases. AT12 is the property "cells do not matter", run on four hand-picked frames, not generated ones. AT13 and AT15 pin behavior the engine has today; they do not prove every route.

## 11. Choke point

Rule: the type of a source column comes from its physical type or a declaration, never from a cell. Sites: the resolver (S1), the CLI converter (S3), the engine declaration boundary (S4).

Enforced by construction in two ways. The resolver's signature holds no data, so it cannot infer. Every other spelling of inference is counted by `tests/sentry/layout/test_no_runtime_inference.py`, which walks the syntax tree of all of `src/`, scans new files by default and has an empty exempt list. Its twin `test_no_pandas_import.py` does the same for pandas use. Both run in the `sentry` step of `scripts/dev/gates.sh`. No allowlist entry is added.

The one mutation that must turn the guard red: in `contracts/source_schema.py`, replace the declared lookup for a `null` field with a call that reads data, `pa.array(values)`. Expected: `new site: decoy_engine/contracts/source_schema.py::resolve_source_schema::pyarrow.array:no-type x1`. For S3 the same mutation is dropping `schema=` from the `from_pandas` call (`Table.from_pandas:no-schema`).

## 12. Placement

| New file | Directory | CODEMAP "Where Things Go" row | Beside |
|---|---|---|---|
| `src/decoy_engine/contracts/source_schema.py` | `src/decoy_engine/contracts/` (19 modules, limit 25) | "Versioned contracts": `src/decoy_engine/contracts/<contract>.py` | `contracts/declared_dtype.py` |
| `src/decoy_engine/reasons/config/_source_schema.py` | `src/decoy_engine/reasons/config/` | "Reason codes": one catalog package per namespace | `reasons/config/_part2.py` |
| `tests/unit/contracts/test_source_schema.py` | `tests/unit/contracts/` | "Versioned contracts": contract tests | `tests/unit/contracts/test_declared_dtype.py` |
| `tests/integration/arrow_edge/test_frame_and_arrow_agree.py` | `tests/integration/arrow_edge/` | "Pipeline spine and routes": execution tests | `tests/integration/source_read/` |
| `changelog.d/api-pandas-edge-s1.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |

No map change. Consumer pairing (proportionality): `resolve_source_schema` and `typed_source_table` have no production caller in S1. S3 calls both; S4 calls the resolver. The row does not close before S3 lands.

## 13. Size

| File | Before | After |
|---|---|---|
| `src/decoy_engine/contracts/source_schema.py` | 0 | about 150 |
| `src/decoy_engine/reasons/config/_source_schema.py` | 0 | about 20 |
| `src/decoy_engine/reasons/config/__init__.py` | 6 | 7 |
| `src/decoy_engine/_MAP.md` | 61 | 61 (one row names the new module) |
| `tests/unit/contracts/test_source_schema.py` | 0 | about 260 |
| `tests/integration/arrow_edge/test_frame_and_arrow_agree.py` (plus `__init__.py`) | 0 | about 200 |
| `changelog.d/api-pandas-edge-s1.md` | 0 | about 8 |

About 640 hand-written lines, one PR. Public names added: `resolve_source_schema`, `typed_source_table`, and the reason `reasons.config.SOURCE_COLUMN_TYPE_UNDECLARED`. No root export, no `__all__` change, no size-census entry. A build past about 800 lines stops and explains.

## 14. Open decisions

Open product decisions for this row are tracked outside this repo; S1 does not depend on them.

## 15. Open points

- Declared floats. `declared_arrow_type` has no `float64`. Extending its table also changes what the chunked FK gate reads (`execution/_chunked_fk_dtype_safety.py:101`), so it needs its own slice after V1. Until then a float column must be typed in the frame.
- `dictionary` columns from a pandas categorical keep their physical type. The value type comes from the categories, which pyarrow reads. A categorical with no categories is refused as nested.
- PyCapsule intake (`__arrow_c_stream__`) is cheap to add in S2 with `pa.table(obj)`, but a pandas frame must be turned away there by type, or it brings inference back.
- S3 must decide the code for a failed declared conversion. Today it is a class-only `TypeError`. A second registry code is likely.
- The CLI comment at `CLI:api.py:271-285` says a supplied table always needs a real file. Point 2 of section 4 shows the engine now profiles a descriptor-less table. S5 starts from there.
- `working-rules.md` sections 3 and 4 apply at merge: record the row status and shipped-log entry in the CLI roadmap.

## 16. Test depth for S1

```text
Test scope
Tiers:        T0, T1
Named tests:  tests/unit/contracts/test_source_schema.py (AT1 to AT11),
              tests/integration/arrow_edge/test_frame_and_arrow_agree.py (AT12 to AT15)
Selection:    scripts/dev/gates.sh --keep-going tests/unit/contracts tests/integration/arrow_edge
              (default selection adds tests that import the changed modules)
Plus:         the six registry tests of section 5.4 and the two --check scripts (one new code)
Guards:       tests/sentry/layout/test_no_runtime_inference.py, tests/sentry/layout/test_no_pandas_import.py,
              tests/sentry/layout/test_import_layers.py (layers step), tests/sentry/test_module_size.py,
              tests/sentry/release/test_public_census.py
Triggers:     none (no fixture, lock, schema, frozen surface or version pin changes)
Mutations:    listed below
Full suite:   not at slice
```

T0: after each edit, the touched test file with `-x`. T1: on each commit and on the final head, the gates script above (env, ruff, format, mypy, sentry, layers, licenses, tests).

Mutations on the resolution logic, rerun on the final head (recurring defect 9), each with the test that must go red:

| Mutation | Red test |
|---|---|
| Return `string` for an undeclared `null` field | AT4 |
| Let a declared `dtype` override a typed field | AT1 |
| Read the F06 contract before `dtype` | AT3 |
| Treat `list<null>` as typed | AT8 |
| Name the column when it has no config entry | AT7 |
| Put the `dtype` text in the message | AT5 |
| Skip `name_text` | AT6 |
| Keep the `b"pandas"` key after a retype | AT9 |
| Add `pa.array(values)` to the module | inference sentry (section 11) |
| Add `import pandas` to the module | pandas sentry |
