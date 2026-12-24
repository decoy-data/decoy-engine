Status: plan

# API-PANDAS-EDGE: one typed schema for in-memory data, Arrow in and Arrow out

Date: 2026-12-23. Revision 2 (plan review round 1). Base: engine `origin/main` `a8234c9` (0.28.19). CLI `origin/main` `22d343a` (pins `decoy-engine==0.28.19`).

Roadmap row: 15b API-PANDAS-EDGE in CLI `docs/roadmap/no-guessing.md` (1.x, engine and CLI). V1 is not released. This plan is work ahead: slices S0 and S1 change no behavior and wait for nothing.

Rules consulted: dev-rules `README.md` (routing table), `00-universal.md`, `development-loop.md` (PLAN), `profiles/local-operations.md`, `risk-and-exceptions.md`, `feature-dev.md`, `api-and-compatibility.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `architecture.md`, `reuse-first.md`, `proportionality.md`, `security.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/compatibility-contract.md` (3.4, 3.6, 4.1); CLI `docs/roadmap/no-guessing.md`, `post-1.0-plan.md` ("The rule"), `2.0-holding.md`, `working-rules.md` sections 3 and 4.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo under `src/decoy/`. Line numbers are at the base commits above.

Probes: every pyarrow and pandas claim was run on both installs, the engine venv (pyarrow 24.0.0, the locked version, pandas 2.3.3) and the CLI venv (pyarrow 26.0.1, pandas 2.3.3). Results were the same on both unless a line says otherwise. Sentry claims were measured on a scratch copy of the tree at the base commit with the engine venv.

Risk: R2 (type meaning of source data, a public surface, the value-leak rule). No slice is R3.

## 1. Goal and the pinned guarantee

Goal of the row: in-memory data reaches the engine as Arrow with one schema. That schema is resolved once, from the physical types and the config's declarations, before admission and staging. A DataFrame is converted once, at the API edge, with that schema. Nothing reads a cell to pick a type.

What S0 promises: `declared_arrow_type` returns the same answer for every input as before, and no longer builds a type through a dynamic attribute lookup. The inference baseline shrinks by 15 rows and gains none.

What S1 promises, and nothing more:

1. Two new functions and two small frozen records exist in a new module, `decoy_engine.contracts.source_schema`. Nothing there takes a DataFrame or imports pandas.
2. `resolve_source_schema` gives the same result for the same physical schema and the same column entries. It receives no cell, so no cell can change its answer.
3. A column whose physical type is Arrow `null` (what a pandas `object` column and an untyped all-null column look like before any cell is read) gets its type from a declaration. If it has none, the result lists it as unresolved and holds no schema. The text for it names the column only when the config has an entry for that name.
4. A table built from a DataFrame with the resolved schema holds the same Arrow data as the same values built directly as an Arrow table, and `run_pipeline` gives equal output for both.
5. No call that works today changes: no output byte, default, reason text or refusal. No existing function calls the new code. S1 changes neither no-guessing baseline; that holds only on top of S0.

## 2. Non-goals

- No change to `run_pipeline`, `profile_source`, `prepare_declared_sources` or any route. Wiring the resolver into the run is S4.
- No pandas-touching code in the engine. The one DataFrame converter is a CLI slice (S3).
- No coded refusal in S1 and no reason-registry change. The code lands with its first producer (section 5.5).
- No removal or deprecation. `arrow_to_frame`, `arrow_to_frame_pair`, `arrow_to_series`, `widened_columns`, `generated_table_to_pandas` and `PandasExecutionAdapter` stay as they are. Rows 16 to 19 own them.
- No change to what `declared_arrow_type` accepts or returns. S0 changes only how the decimal constructor is found. The vocabulary still has no float, binary or `date64` name (probe: `float64`, `double`, `binary`, `date64`, `time64[us]` give `None`). See Open points.
- No cast between two real types. A typed column keeps its physical type even when `dtype:` names another.
- No PyCapsule intake in S1 (see section 3 for why).
- `read_csv_source` and `read_fixed_width` return DataFrames. Row 4 owns them.

## 3. Established solutions

Search actually run on 2026-12-23: four WebSearch calls and three WebFetch calls (the Arrow PyCapsule page was read; the Polars page redirected and the pandas method page gave 404, so those two were not read). In the codebase: `rg` for `from_pandas`, `Schema.from_pandas`, `infer_dtype`, `_pandas_meta`, `declared_arrow_type`, and the two sentry baselines. Local probes checked each pyarrow claim below.

| Source | What it says | Use here |
|---|---|---|
| `pyarrow.Table.from_pandas(df, schema=, preserve_index=, safe=)` (Arrow pandas integration docs; probe) | With `schema` the output has exactly that schema. A schema column missing from the frame raises. A frame column not in the schema is dropped without a word. `safe=True` refuses a lossy cast of a typed column (`float64` `1.5` to `int64` raises). It does not protect `object` cells: object `[1.0, 2.5]` under `int64` gives `[1, 2]`, an object `datetime` under `date32` loses its time, and a naive `datetime` under `timestamp[us, tz=UTC]` is taken as UTC. Error text quotes a cell (`Could not convert 'x' with type str`). | The S3 converter is this one call with the resolved schema. The edge must check column sets itself, must report failures by class only, and needs its own loss check for `object` cells under a declared type (section 5.3). |
| `pyarrow.Schema.from_pandas` on a zero-row slice (probe) | Reads no cell. `object` gives `null`. `float64`, `Int64`, `string`, `datetime64[ns, UTC]`, `uint64`, `ArrowDtype` give their exact types. One exception: for a categorical it converts the category values, which are part of the dtype. `pd.Categorical([1, "X"])` raises `ArrowInvalid` and the text quotes `'X'`. The result also carries a `b"pandas"` metadata blob. On the full frame the same call infers: an `object` column of text gives `string`, an all-null one gives `null`, a mixed one raises. | "Physical dtype" is the zero-row schema. It is pyarrow's own dtype table, not a hand copy. The call sits inside the class-only wrapper because of the categorical case. |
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
8. The name gate accepts three kinds of declared column (`declared_columns`, `profile/_declared_columns.py:73-91`): `columns` entries, the targets of `drop_column` transforms, and the child columns of a composite relationship. Only a `columns` entry has a `dtype` field.
9. `declared_arrow_type` builds a width-named decimal with `getattr(pa, f"decimal{width}")` (`contracts/declared_dtype.py:104-107`). The inference sentry counts that as `dynamic-call` (`tests/sentry/baselines/runtime-inference.json:5`) and counts every function that reaches it as a `via:` site. A new caller would be a new site, and the baseline may only shrink. On both installs `pa.decimal32`, `decimal64`, `decimal128` and `decimal256` exist. The floor is `pyarrow>=14.0.0` (`pyproject.toml:71`), and an absent constructor gives `None` today because `AttributeError` is in `_CONSTRUCTOR_REFUSALS` (`contracts/declared_dtype.py:23`).
10. Sentries. `tests/sentry/layout/test_no_pandas_import.py` counts every pandas import and every `.to_pandas` or `.from_pandas` (`tests/sentry/layout/_no_infer_scan.py:48`). `tests/sentry/layout/test_no_runtime_inference.py` counts `Table.from_pandas` without a schema, every `Schema.from_pandas`, `pa.array` without a type and the rest; its `SETUP_TIME` exempt list is empty (line 40). Baselines today: 207 pandas entries, 947 inference entries (9 `Table.from_pandas:no-schema`, 1 `Schema.from_pandas`, 5 `infer_dtype`; other rows own them). The CLI baselines list `decoy/api.py::_arrow_schema::Schema.from_pandas` and `decoy/api.py::_to_pa_table::Table.from_pandas:no-schema`.
11. Public surface. A new root name needs a row in `tests/sentry/baselines/root-surface.json` and a dated owner `approved_growth` decision (`tests/sentry/release/test_root_surface.py:3-5`). `contracts` declares no `__all__` and is on the counted list (`contracts/stability.py:79-81`), so a module there is importable by path, has the documented internal tier and adds nothing to the census. The CLI already reads `decoy_engine.contracts.stability` this way (contract 3.6).
12. Pandas metadata. About 20 modules read the `b"pandas"` schema blob through `_pandas_meta` (for example `execution/native/_real_type_admission.py`, `execution/_mem_estimate_schema.py`, `safe_output/_file_metadata.py`). That is where a frame's dtypes are read again inside the engine. S0 and S1 do not touch it.
13. Size rule: 600 lines goal, 700 max (`tests/sentry/test_module_size.py:72-73`).

## 5. Design

### 5.0 S0: a fixed decimal lookup

In `contracts/declared_dtype.py`, replace `getattr(pa, f"decimal{width}")` with a fixed table keyed by the four widths the regex already admits (`32`, `64`, `128`, `256`; `contracts/declared_dtype.py:68-70`). Each entry looks its constructor up when called, not when the module loads, so on a pyarrow that lacks `decimal32` the call still raises `AttributeError` inside the existing `try` and the answer is still `None`. A width outside the four never reaches the table, because the regex does not match it (`decimal512(5,2)` and `decimal16(3,1)` give `None` today and after).

A characterization test is written first and passes on the unchanged code. It pins the answer for the whole vocabulary: the 16 simple aliases in mixed case and with white space around them, the four timestamp units with and without a zone, the four decimal widths with a valid and an invalid precision and a negative scale, `decimal(p, s)` and `numeric(p, s)`, widths 16 and 512, and names outside the vocabulary. One more case removes `pa.decimal32` with `monkeypatch` and expects `None`.

Measured on the scratch copy with the fixed table applied: the sentry reports 15 stale rows and no new site. The rows to delete from `tests/sentry/baselines/runtime-inference.json` (947 entries to 932):

- `contracts/declared_dtype.py::declared_arrow_type::dynamic-call`
- the four direct callers: `execution/_chunked_fk_dtype.py::reject_mismatched_chunked_fk_declared_dtype`, `execution/_chunked_fk_dtype_safety.py::declared_fk_hash_dtype_is_safe`, `execution/_chunked_fk_edge_checks.py::_remap_pair_undeclared`, `plan/checks/_composite_keep.py::_check_member`
- ten rows further up the call graph: `execution/_chunked_oracle.py::_oracle_masked._masked`, `execution/_pipeline_context.py::build_run_context`, `execution/chunked/_oracle_step.py::oracle_chunk_step`, `execution/native/chunked/_mixed_route.py::MixedHalf.assemble`, `plan/_compile.py::compile_plan`, `plan/_compile.py::run_config_only_checks`, `plan/checks/_composite_keep.py::_check_group`, `plan/checks/_composite_keep.py::check_composite_keep`, `plan/checks/_provider_bindings.py::admit_provider_bindings`, `plan/checks/_provider_bindings.py::config_bindings`

Eleven of these keys also have an `approved_growth` row in `scripts/dev/sentry_registry.toml` (lines 234 to 237 and 251 to 257). The ratchet refuses a growth row whose key left the baseline (`tests/sentry/ratchet/_bounds.py:101`), so S0 removes those eleven rows in the same diff (`scripts/dev/ratchet_check.py` names any that are left). With the table in place, a stub resolver that calls `declared_arrow_type` and `build_contract` adds no site (measured). Without it, the same stub is one new `via:` site (measured).

S0 is its own slice. It is a refactor of a resolver the chunked FK gate reads, it ships and is reviewed alone, and it makes S1 a diff with no baseline change at all.

### 5.1 The names (S1)

New module `contracts/source_schema.py`.

```python
@dataclass(frozen=True)
class UnresolvedColumn:
    position: int            # 1-based, in the physical schema
    count: int               # fields in the physical schema
    kind: Literal["undeclared", "inexact_dtype", "nested"]
    column: str | None       # the config entry's name; None when no entry matched

@dataclass(frozen=True)
class SourceSchemaResolution:
    schema: pa.Schema | None                 # None when anything is unresolved
    unresolved: tuple[UnresolvedColumn, ...]

def resolve_source_schema(
    columns: Sequence[Mapping[str, Any]], physical: pa.Schema
) -> SourceSchemaResolution: ...

def unresolved_text(table: str, item: UnresolvedColumn) -> str: ...

def typed_source_table(data: pa.Table, resolved: pa.Schema) -> pa.Table: ...
```

`columns` is the table's `columns` entries from the config (`tables[i].columns`). Only `name`, `dtype` and the five F06 keys (`CONTRACT_FIELDS`, `contracts/declared_casting.py:227`) are read. `physical` is the schema the data has before any cell is read: `table.schema` for Arrow, the zero-row schema for a frame.

The resolver reports; it does not raise. This follows the engine rule that a validation returns a frozen report. It lists every unresolved column in one pass, so a user fixes a config once. The caller turns the report into its refusal.

### 5.2 The resolution rule

For each field of `physical`, in order:

| Physical type | `columns` entry for this name | Result |
|---|---|---|
| Any type with no `null` inside | any, or none | The physical type. The declaration is not read. |
| `null` | F06 contract present, with or without `dtype` | `binary` when `build_contract(...).binary_input`, else `string`. |
| `null` | no F06 contract, `dtype` that `declared_arrow_type` resolves | That type. |
| `null` | no F06 contract, `dtype` set, names no exact type | Unresolved, `inexact_dtype`, `column` set. |
| `null` | entry with neither | Unresolved, `undeclared`, `column` set. |
| `null` | no entry | Unresolved, `undeclared`, `column` is `None`. |
| Nested with `null` inside (`list<null>`, a `struct` child, `dictionary<values=null>`) | entry present | Unresolved, `nested`, `column` set. S1 resolves top level only. |
| Nested with `null` inside | no entry | Unresolved, `nested`, `column` is `None`. |

An F06 contract is read first, and then `dtype` is not consulted: under a contract `dtype` names the type after parsing (`plan/_checks_declared_casting.py` holds it to the logical type's family), and the raw input must be text or bytes (`declared_casting/_boundary.py`, the physical check). Invalid F06 fields raise the registered rejection whether or not `dtype` is set. `dtype` decides only when there is no contract.

An Arrow extension type is not looked inside. An extension over `null`, `list<null>` or a struct with a `null` child counts as typed. pandas cannot produce these.

When nothing is unresolved, `schema` is `physical` with each `null` field replaced by `field.with_type(resolved)`. Field order, nullability and field metadata are kept. Schema metadata is always dropped: a source's own keys reach an engine schema only through the output functions, and the `b"pandas"` blob describes a frame's dtypes; after resolution it is stale or redundant, and about 20 engine modules would read it (section 4, point 12).

Columns the config knows without a `columns` entry. A `drop_column` target and a composite relationship child pass the name gate (section 4, point 8) but have no `dtype` field. If such a column is typed in the data, it resolves like any typed column. If it is `null`, it is unresolved with `column` set to `None`. The remedy that always works is in the text: give the column a typed dtype before the call. S3 may drop `drop_column` targets from a frame before it converts; that is a choice for the CLI plan.

`typed_source_table` applies a resolved schema to an Arrow table. A `null` column is cast to its resolved type (a cast from `null` cannot fail and reads no value). Every other column keeps its buffers. When `data.schema` already equals `resolved`, metadata included, the input table is returned. A `resolved` schema whose names or non-null types differ from `data.schema` is a caller bug and raises `ValueError`.

### 5.3 The edge converter (S3, CLI)

One function replaces `_to_pa_table` and `_arrow_schema` in `CLI:api.py`:

1. Frame: `physical = pa.Schema.from_pandas(frame.iloc[:0], preserve_index=False)`, inside the existing `_class_only` wrapper. Zero rows, so no cell is read; the wrapper is for the categorical case in section 3.
2. The existing name gate runs on `physical` (`prepared_sources`, as today).
3. `resolution = resolve_source_schema(columns, physical)`. Unresolved columns become the coded refusal of section 5.5.
4. Frame: `pa.Table.from_pandas(frame, schema=resolution.schema, preserve_index=False, safe=True)`, inside `_class_only`, then drop the `b"pandas"` key. Arrow table: `typed_source_table(table, resolution.schema)`.
5. Loss check. `safe=True` does not cover `object` cells (section 3). For each `object` column that was given a declared type, S3 must refuse a conversion that changed a value: a fraction cut to an integer, a time of day cut to a date, a naive time read as zoned. The check reads cells to validate a declared type, not to choose one. Its design belongs to the CLI plan.

The schema is derived once and used for the gate, the conversion and the run. pandas is imported inside this function only.

### 5.4 Text

`unresolved_text(table, item)` returns the one text for an unresolved column. It is the only place the wording lives.

| `kind`, `column` | Text after `source <table> ` |
|---|---|
| `undeclared`, set | `column <column> has no type in the data and none in the config; add dtype to the column, or give the column a typed dtype before the call` |
| `inexact_dtype`, set | `column <column> declares a dtype that names no exact Arrow type; use string, large_string, bool, an integer width, date32, timestamp[unit] or decimal128(p, s)` |
| `nested`, set | `column <column> has an untyped nested field; cast it to a typed list, struct or dictionary before the call` |
| `undeclared`, `None` | `column <i> of <n> has no type in the data and no columns entry; add a columns entry with dtype, or give the column a typed dtype before the call` |
| `nested`, `None` | `column <i> of <n> has an untyped nested field and no columns entry; cast it to a typed list, struct or dictionary before the call` |

Rules for the text:

- A column is named only when its name matched a `columns` entry. Then the name is a config identifier. A name the config does not know may be a data value (a header row read as names), and `name_text` does not make such a value safe: `name_text("123-45-6789")` returns it unchanged. So an unmatched column is shown by position and count only. This keeps the rule of `profile/_declared_columns.py:3`.
- Matched names and the table name still go through `name_text` (`_execution_error.py:26`), which prints `<name>` for a locator or credential shape.
- `UnresolvedColumn.column` holds the matched config name as written, for a caller that builds a config path such as `tables.<table>.columns.<column>.dtype`. It is a config identifier, never a header the config does not know. A caller that prints the path applies `name_text` to its parts.
- The text never holds the declared `dtype` value, a cell or exception text.
- The type list in the `inexact_dtype` text is the canonical subset. `declared_arrow_type` also accepts `str`, `object` and `utf8` (all `string`), `boolean`, `decimal32`, `decimal64`, `decimal256`, `decimal(p, s)` and `numeric(p, s)`. A test resolves every name the text lists.

### 5.5 The reason code lands with its first producer

S1 adds no reason code. A code registered now would be stamped into the registry at the next release with no path that a user can reach. No existing code fits either: `source_file.undeclared_column` means the config does not list the column, and raising it for a listed column with no type would change the meaning of a shipped code.

The code `config/source_column.type_undeclared` ("A source column has no physical type and no usable declared type.") is added by the engine ticket that ships with S3, together with the helper that raises it from a `SourceSchemaResolution` as `PipelineValidationError` (`errors.py:40`, the class and shape of `source_refusal`, `profile/_csv_reader.py:207`). That helper raises outside any `except` block, so `__cause__` and `__context__` are `None`.

That ticket may add the code under the current registry rule. `CONTRIBUTING.md:57`: declare a new reason with `since=UNRELEASED`, name it in the `changelog.d/` fragment as the code span `config/source_column.type_undeclared`, and do not edit `REGISTRY_VERSION` (`reasons/_registry.py:26`, `1.46.0`), the `docs/reasons.md` version sentence, a `reason-manifest-v*.json` fixture, `consumer-contract.json` or `reason-registry-release.json`. Release prep stamps them. dev-rules `profiles/local-operations.md:151` says the same: the version is stamped at release and PRs only add codes. `CONTRIBUTING.md:59` names two checks to run before merge: `python scripts/release/reason_release_pin.py --check` and `python scripts/dev/registry_renumber.py --check --main origin/main`. The registry tests it keeps green: `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_baseline_frozen.py`, `tests/sentry/test_reason_minor_fixtures.py`, `tests/sentry/test_reason_policy_single_source.py`, `tests/sentry/test_reason_registry_when_rows.py` and `tests/sentry/release/test_reason_unreleased_import.py` (the new catalog file must bind `UNRELEASED as UNRELEASED`).

## 6. Design notes

- Deep module (architecture). Pain: the CLI derives a frame's schema in two functions, and the engine will need the same answer for supplied tables in S4. One function owns the rule; callers pass a schema and get a result.
- Interface segregation. The resolver takes column entries and a schema, not the whole config and not the data. It cannot read a cell because it never holds one.
- Validation returns a frozen report (engine rule, `CLAUDE.md`). The resolver does not raise for data conditions; the refusal has one home, added with its first producer.
- Dependency direction. The rule sits in `contracts` (tier of `config` and `profile` in `.importlinter`), so `profile`, `execution` and the CLI can all call it. It imports `pyarrow`, `contracts.declared_dtype`, `contracts.declared_casting` and `_execution_error` only.
- No new structure beyond one module: no registry, no option.
- Pattern followed: explicit column types at the read boundary (`pyarrow.csv.ConvertOptions`), and `Table.from_pandas(schema=)` for the conversion.
- Where each fact lives once. Declared `dtype` to Arrow type: `declared_arrow_type`. Decimal width to constructor: the S0 table. F06 input kind: `DeclaredColumnContractV1.binary_input`. pandas dtype to Arrow type: pyarrow, through the zero-row schema. Name text: `name_text`. Null-field rule: `resolve_source_schema`. Wording: `unresolved_text`.

## 7. Behavior

- Same inputs, same result. The answer does not depend on row count or cell values.
- A table with no `null` field and no `b"pandas"` key resolves to its own schema, and `typed_source_table` returns the same table object.
- An all-null `null` column with `dtype: decimal128(10, 2)` becomes a `decimal128(10, 2)` column of nulls with the same length.
- Two unresolved columns give two items, in schema order.
- Nothing is logged. S0 and S1 add no log line, so the logging item of the done-state has nothing to wire.

## 8. Failure modes

| Failure | What happens |
|---|---|
| `null` field, nothing declared | Listed as unresolved. `schema` is `None`, so no caller can convert by accident. |
| `dtype: float64` on a `null` field | Unresolved as `inexact_dtype`. The remedy in the text (type the column in the frame) works. See Open points. |
| `dtype` with white space around it | Resolves as today: `declared_arrow_type` strips first (`contracts/declared_dtype.py:85`). S0 pins this in the characterization test and does not change it. |
| Invalid F06 fields on a raw entry | `build_contract` raises `DeclaredCastContractError`, the registered rejection, and it passes through. Its `__cause__` is `None`; its `__context__` is the pydantic `ValidationError` (probe). That error describes config input, not cells, and the models hide input (`hide_input_in_errors=True`, `contracts/declared_casting.py:144`). S1 does not change that path. |
| Matched column name that is a locator or holds a secret | Printed as `<name>`. |
| Header the config does not know | Never printed; position and count only. |
| Duplicate field names in `physical` | Each resolves by name. The run's own guard still refuses them (`execution/_guards.py:76`). S3 must run that check before converting. |
| Categorical with unconvertible category values (S3) | The zero-row schema call raises and quotes a value. The class-only wrapper reports the class. |
| Mixed `object` column under `dtype: string` (S3) | `from_pandas` raises `ArrowTypeError`. The edge reports the class only. The `3` is never turned into `"3"`. |
| `object` cells that convert with loss (S3) | Not caught by `safe=True`. The S3 loss check refuses them (section 5.3, step 5). |
| Frame column not in the resolved schema (S3) | `from_pandas` would drop it. The name gate refuses it first. |

## 9. Slices

| Slice | What | Risk | Contract bucket | Depends on | Tests | Docs | Sentry baselines |
|---|---|---|---|---|---|---|---|
| S0 (engine) | Fixed decimal lookup in `declared_arrow_type` | R2 (a resolver the FK gate reads) | 1.x patch: no visible change | nothing | characterization test, written first | none | `runtime-inference.json`: 15 rows removed, none added (947 to 932). `sentry_registry.toml`: 11 `approved_growth` rows removed. `pandas-imports.json`: no change |
| S1 (engine) | `contracts/source_schema.py` | R2 | 1.x minor: adds names beside the old ones | S0 | section 10 | changelog fragment, `_MAP.md` contracts row | none change, measured on top of S0 |
| S2 (CLI) | Additive Arrow path: a function that takes `pa.Table` data and returns Arrow, as a new function beside `decoy.mask`. `decoy.mask` keeps its result. pandas imported lazily | R2 | 1.x minor | V1 released; an engine release with S1; CLI minimum pin | new API tests; `decoy.mask` goldens unchanged | CLI API page, `versioning.md` list | CLI pandas baseline: `api.py::None::import pandas` moves into a function |
| S3 (engine, then CLI) | Engine: the reason code and the helper that raises it (5.5). CLI: the one converter (5.3) with its loss check, `decoy[pandas]` extra. An undeclared `object` column is refused; the timing and form of that refusal are a product decision | R2 | Changes an experimental surface (`2.0-holding.md`, "Not frozen in 1.x"); the code is an additive registry entry | S2 | frame cases of section 10 moved to the CLI; refusal text; loss cases | "Experimental:" changelog line, API page | CLI inference baseline shrinks: `_to_pa_table::Table.from_pandas:no-schema` and its `via:` rows go |
| S4 (engine) | The declaration boundary resolves supplied schemas once; admission and staging read that schema | R2 | "1.x if opt in, else 2.0"; whether and when the run does this is a product decision | rows 5 and 14 | route parity on typed-null columns | contract 3.4 | engine `_pandas_meta` readers shrink |
| S5 (engine, CLI) | A source declared as supplied in memory, so the CLI stops writing a temp Parquet file | R2 | 1.x minor: a refusal becomes a success | S3; config schema review | no temp file; same file bytes | config reference | none expected |

S2 and S3 get their own CLI plan. The engine names are internal by path in S1. The engine release that S2 pins registers them as experimental (registry row and the contract 3.6 list). Removing the engine's pandas exports stays in rows 16 to 19.

Tickets. One tracker ticket per slice. The title starts with the repo it changes.

| Ticket | Risk | Playbook | Blocked by |
|---|---|---|---|
| `engine:` S0, fixed decimal lookup in the declared dtype resolver | R2 | refactor | nothing |
| `engine:` S1, source schema resolver | R2 | feature | S0 |
| `cli:` S2, Arrow in and Arrow out function | R2 | feature | S1 in a released engine, the CLI pin, V1 released |
| `engine:` S3, reason code and refusal helper | R2 | contract | S1 |
| `cli:` S3, the one DataFrame converter and the `pandas` extra | R2 | contract | S2, the engine S3 ticket in a released engine |
| `engine:` S4, the run resolves supplied schemas once | R2 | contract | roadmap rows 5 and 14 |
| `engine:` and `cli:` S5, in-memory source (one ticket per repo, engine first) | R2 | contract | S3 |

## 10. Acceptance tests

S0, in `tests/unit/contracts/test_declared_dtype.py`, written first and green on the unchanged code:

| Id | Test | Asserts |
|---|---|---|
| AT0a | `test_the_whole_vocabulary_resolves_as_recorded` | the table of section 5.0, input to exact type or `None` |
| AT0b | `test_an_absent_decimal_constructor_resolves_to_nothing` | with `pa.decimal32` removed, `decimal32(5, 2)` gives `None` |
| AT0c | the inference sentry with the 15 rows deleted | `test_runtime_inference_matches_the_baseline` passes; the diff of the baseline file has deletions only |

S1, written first; each fails before the module exists. `tests/unit/contracts/test_source_schema.py`:

| Id | Test | Asserts |
|---|---|---|
| AT1 | `test_typed_fields_keep_their_physical_type` (parametrized: int64, uint64, double, bool, string, large_string, date32, `timestamp[ns, tz=UTC]`, `decimal128(10, 2)`, duration, `dictionary<string>`, `dictionary<double>`, `list<int64>`) | resolved equals physical, also when `dtype` names another type, also with no entry |
| AT2 | `test_null_field_takes_its_declared_dtype` (string, int64, date32, `decimal128(10, 2)`, `timestamp[us, tz=UTC]`) | exact resolved type; order and other fields kept |
| AT3 | `test_null_field_under_a_cast_contract_is_text_or_binary` | `string` for a text format, `binary` for `cobol/comp-3/v1`, the same when `dtype` is set; invalid fields raise with and without `dtype` |
| AT4 | `test_null_field_without_a_declaration_is_unresolved` | `schema is None`; one item with kind, position, count and `column`; exact text; two such columns give two items in order |
| AT5 | `test_inexact_dtype_is_unresolved_without_echoing_it` (`float64`, `decimal`, a non-string) | kind `inexact_dtype`; the dtype value is absent from the text; every type name the text lists resolves |
| AT6 | `test_a_matched_unsafe_name_is_withheld_in_text` | a URL-shaped name that has an entry prints as `<name>`; `column` holds the entry's name as written |
| AT7 | `test_null_field_with_no_entry_is_shown_by_position` | "column 2 of 3"; `column is None`; with the header `123-45-6789` that text is absent from the message and from `repr` of the result |
| AT8 | `test_untyped_nested_field_is_unresolved` (`list<null>`, struct child, `dictionary<values=null>`; each with an entry and with none) | kind `nested`; with an entry the name is in the text; with none, `column is None` and the header `123-45-6789` is absent from the text and from `repr` of the result |
| AT9 | `test_the_pandas_key_is_always_dropped` | a typed physical schema with a `b"pandas"` key and another key resolves to a schema with only the other key |
| AT10 | `test_all_null_column_becomes_typed_nulls` | type, length, null count; untouched columns have the same buffer addresses as the input |
| AT11 | `test_an_equal_table_is_returned_unchanged` | `is` the input when schemas are equal with metadata |
| AT12 | `test_a_schema_for_another_table_is_a_value_error` | `ValueError` |

`tests/integration/arrow_edge/test_frame_and_arrow_agree.py` (pandas is a test dependency; these model the S3 recipe):

| Id | Test | Asserts |
|---|---|---|
| AT13 | `test_cells_do_not_change_the_resolved_schema` | Four frames with the same dtypes and different `object` cells (text, ints, mixed, all null) give equal zero-row schemas and equal results. A categorical with string categories keeps `dictionary<string>`. A categorical whose categories cannot convert makes the zero-row call raise, which is why S3 wraps it |
| AT14 | `test_frame_built_and_hand_built_tables_agree` (`execution_mode` auto and `full_frame`) | Input A is the frame converted with the resolved schema, `b"pandas"` key dropped. Input B is built from Python lists with `pa.table(..., schema=resolved)` and split into three chunks. First: `A.equals(B)` with `check_metadata=True`, which is the check on the conversion. Then: `run_pipeline` outputs are equal by value (`equals(check_metadata=True)`), and have equal IPC stream bytes after `combine_chunks()` where no null sits in a column pandas already typed as fixed width. With a null in `datetime64` (naive or zoned), `timedelta64`, `float64` or `float32`, nullable `Int64` or `Float64`, or `category`, the bytes under the null slot differ (Arrow leaves them undefined), while written Parquet and CSV bytes are identical. Columns the resolver types itself are byte-equal |
| AT15 | `test_mixed_object_column_fails_closed_under_a_declared_type` | Arrow raises; no table is produced |
| AT16 | `test_arrow_out_round_trips_types` | pass-through columns of the output keep `decimal128`, `date32`, zoned timestamp, `uint64` above 2**53 and a typed-null `string` column, with equal values |
| AT17 | the two sentries on the S1 head | both pass, and `git diff --stat <S0 head> -- tests/sentry/baselines/` is empty |

What this is and is not. AT1 to AT12 are enumerated cases. AT13 is the property "cells do not matter", run on hand-picked frames, not generated ones. AT14 proves two things: the conversion under a resolved schema gives the same Arrow data as direct construction, and the run does not depend on how the input was built or chunked. It does not prove every route. AT16 pins behavior the engine has today.

## 11. Choke point

Rule: the type of a source column comes from its physical type or a declaration, never from a cell. Sites: the resolver (S1), the CLI converter (S3), the engine declaration boundary (S4).

Enforced by construction in two ways. The resolver's signature holds no data, so it cannot infer. Every other spelling of inference is counted by `tests/sentry/layout/test_no_runtime_inference.py`, which walks the syntax tree of all of `src/`, scans new files by default and has an empty exempt list. Its twin `test_no_pandas_import.py` does the same for pandas use. Both run in the `sentry` step of `scripts/dev/gates.sh`.

Baseline effect, measured: S0 deletes 15 rows of `runtime-inference.json` and adds none. S1 adds no row and deletes none. No allowlist entry is added by either slice. If S1 were built without S0, the sentry would report `new site: decoy_engine/contracts/source_schema.py::resolve_source_schema::via:decoy_engine.contracts.declared_dtype.declared_arrow_type x1`; that is why S0 blocks S1.

The one mutation that must turn the guard red: in `contracts/source_schema.py`, replace the declared lookup for a `null` field with a call that reads data, `pa.array(values)`. Expected: `new site: decoy_engine/contracts/source_schema.py::resolve_source_schema::pyarrow.array:no-type x1`. For S0 the mutation is putting the `getattr` back: the sentry reports the `dynamic-call` site as new. For S3 it is dropping `schema=` from the `from_pandas` call (`Table.from_pandas:no-schema`).

## 12. Placement

| New file | Directory | CODEMAP "Where Things Go" row | Beside |
|---|---|---|---|
| `src/decoy_engine/contracts/source_schema.py` | `src/decoy_engine/contracts/` (19 modules, limit 25) | "Versioned contracts": `src/decoy_engine/contracts/<contract>.py` | `contracts/declared_dtype.py` |
| `tests/unit/contracts/test_source_schema.py` | `tests/unit/contracts/` | "Versioned contracts": contract tests | `tests/unit/contracts/test_declared_dtype.py` |
| `tests/integration/arrow_edge/test_frame_and_arrow_agree.py` | `tests/integration/arrow_edge/` | "Pipeline spine and routes": execution tests | `tests/integration/source_read/` |
| `changelog.d/api-pandas-edge-s1.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |

S0 adds no file. No map change. Consumer pairing (proportionality): the S1 names have no production caller in S1. S3 calls them; S4 calls the resolver. The row does not close before S3 lands.

## 13. Size

S0:

| File | Before | After |
|---|---|---|
| `src/decoy_engine/contracts/declared_dtype.py` | 120 | about 130 |
| `tests/unit/contracts/test_declared_dtype.py` | 91 | about 160 |
| `tests/sentry/baselines/runtime-inference.json` | 947 entries | 932 entries |
| `scripts/dev/sentry_registry.toml` | 11 `approved_growth` rows for these keys | 0 |

About 80 hand-written lines. No public name added or changed.

S1:

| File | Before | After |
|---|---|---|
| `src/decoy_engine/contracts/source_schema.py` | 0 | about 170 |
| `src/decoy_engine/_MAP.md` | 61 | 61 (one row names the new module) |
| `tests/unit/contracts/test_source_schema.py` | 0 | about 280 |
| `tests/integration/arrow_edge/test_frame_and_arrow_agree.py` (plus `__init__.py`) | 0 | about 210 |
| `changelog.d/api-pandas-edge-s1.md` | 0 | about 8 |

About 670 hand-written lines, one PR. Names added: `resolve_source_schema`, `unresolved_text`, `typed_source_table`, `SourceSchemaResolution`, `UnresolvedColumn`. No reason code, no root export, no `__all__` change, no size-census entry. A build past about 800 lines stops and explains.

## 14. Open decisions

Open product decisions for this row are tracked outside this repo; S1 does not depend on them.

## 15. Open points

- Declared floats. `declared_arrow_type` has no `float64`. Extending its table also changes what the chunked FK gate reads (`execution/_chunked_fk_dtype_safety.py:101`), so it needs its own slice after V1. Until then a float column must be typed in the frame.
- Categoricals. A `dictionary` column keeps its physical type. Its value type comes from the dtype of the categories. `pd.Categorical([])` has object categories and gives `dictionary<values=null>` on both installs, which is unresolved as nested. An empty categorical whose categories have a real dtype (for example `float64`) gives `dictionary<values=double>` and is kept.
- PyCapsule intake (`__arrow_c_stream__`) is cheap to add in S2 with `pa.table(obj)`, but a pandas frame must be turned away there by type, or it brings inference back.
- S3 must decide the code for a failed or lossy declared conversion. Today it is a class-only `TypeError`. A second registry code is likely.
- The CLI comment at `CLI:api.py:271-285` says a supplied table always needs a real file. Point 2 of section 4 shows the engine now profiles a descriptor-less table. S5 starts from there.
- `working-rules.md` sections 3 and 4 apply at merge: record the row status and shipped-log entry in the CLI roadmap.

## 16. Test depth for S0 and S1

```text
Test scope (S0)
Tiers:        T0, T1
Named tests:  tests/unit/contracts/test_declared_dtype.py (AT0a, AT0b)
Selection:    scripts/dev/gates.sh --keep-going tests/unit/contracts
              (default selection adds the tests of the four direct callers)
Guards:       tests/sentry/layout/test_no_runtime_inference.py, the ratchet tests under tests/sentry/ratchet/
Triggers:     none
Full suite:   not at slice

Test scope (S1)
Tiers:        T0, T1
Named tests:  tests/unit/contracts/test_source_schema.py (AT1 to AT12),
              tests/integration/arrow_edge/test_frame_and_arrow_agree.py (AT13 to AT16)
Selection:    scripts/dev/gates.sh --keep-going tests/unit/contracts tests/integration/arrow_edge
Guards:       tests/sentry/layout/test_no_runtime_inference.py, tests/sentry/layout/test_no_pandas_import.py,
              tests/sentry/layout/test_import_layers.py (layers step), tests/sentry/test_module_size.py,
              tests/sentry/release/test_public_census.py
Triggers:     none (no fixture, lock, schema, frozen surface or version pin changes)
Full suite:   not at slice
```

T0: after each edit, the touched test file with `-x`. T1: on each commit and on the final head, the gates script above (env, ruff, format, mypy, sentry, layers, licenses, tests).

Mutations, rerun on the final head (recurring defect 9), each with the test that must go red:

| Slice | Mutation | Red test |
|---|---|---|
| S0 | Map width `256` to `pa.decimal128` | AT0a |
| S0 | Look the constructors up when the module loads | AT0b |
| S0 | Put the `getattr` back | inference sentry |
| S1 | Return `string` for an undeclared `null` field | AT4 |
| S1 | Let a declared `dtype` override a typed field | AT1 |
| S1 | Read the F06 contract before `dtype` | AT3 |
| S1 | Treat `list<null>` as typed | AT8 |
| S1 | Set `column` from the header when no entry matched | AT7, AT8 |
| S1 | Put the `dtype` value in the text | AT5 |
| S1 | Skip `name_text` for a matched name | AT6 |
| S1 | Keep the `b"pandas"` key | AT9 |
| S1 | Return a schema when one column is unresolved | AT4 |
| S1 | Add `pa.array(values)` to the module | inference sentry (section 11) |
| S1 | Add `import pandas` to the module | pandas sentry |
