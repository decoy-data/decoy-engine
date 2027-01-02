# Decoy Compatibility Contract — The Frozen Surface

> **Status:** governance document. **Audience:** every engineer touching
> `decoy-engine`, `decoy` (CLI), or `decoy-platform`. **Post-launch this is a
> required pre-read before any feature branch.** **Maintained by:** PO.

## Why this document exists

We want to add features as **minor** releases that existing users can adopt
without re-masking their data, re-generating their reports, or losing access to
their vaults. The alternative — cutting a new major version every time we add a
capability — punishes our most committed users and stalls adoption.

That is only possible if we agree, in writing and in advance, on what is
**frozen** (cannot change within a major version) versus what is **fluid** (free
to change). This document is that agreement. If you are about to change anything
in the "frozen surface" below, stop and follow the decision procedure in §5.

The one-sentence rule of thumb, which you can hand to any contributor:

> **A new version adds capability and reads everything older versions wrote;
> output for an unchanged config never changes within a major; the vault is
> forever.**

## 1. The pre-GA → GA flip (read this first)

Today we are **pre-GA**, and engineering-best-practices **§8.1 ("pre-GA = hard
delete")** is in force: breaking changes need no shims, no migration adapters,
no deprecation horizons. That rule is correct right now.

**The first CLI release, 0.1.0, ships pre-GA, and so does every 0.1.x release after it (decided
2026-12-26).** A break stays possible, and the changelog names it. The flip comes with CLI 1.0, when
the product is stable. Until then two releases may write different bytes for the same input, secret
and config, and the changelog names each change of masked values. One release is deterministic on
every route. One rule does not wait: the vault is readable forever from the first vault that
a user writes (§3.2), and that can happen with 0.1.0.

**The day we reach GA, §8.1 inverts for everything in §3 below.**
"Defensive code for users who don't exist" becomes "the product feature that
keeps paying users working." There is no gradual transition. The single most
important cultural event at GA is recognizing that the frozen surface is now
frozen, and that the team's reflex of "just delete it and refresh the fixtures"
is, for that surface, now a breaking change to a customer.

**Additive (written keys checked for a sink that asks, 2027-01-01).** A sink with
`gate_checks_written_keys = True`, with `write`, `write_batches`, `commit` and `abort`, receives a
linked pure masking job as it is written and has its declared keys checked before the commit; other sinks behave as before. `decoy_engine.config` gains
`written_keys_admitted`. Through such a sink a column that is empty in every row is `string` in
Parquet output where a resident run gives `null`, as the chunked lane already does.

**Additive (declared types through a checking sink, LINKED-TYPED, 2027-01-01).** `written_keys_admitted` admits a
declared type on a column that is not a key, where one table could stream it, and a `redact` with a number. A column
empty in every row and redacted with a number has the number's type (`int64` or `float64`) in Parquet through such a
sink, `null` on a resident run.

**Pre-GA corrections already taken (F13, 2026-10-30).** The keyed `job_seed` fallback is removed in
every release phase: keyed work with no admitted secret fails with `keyed_strategy_requires_secret`, and
`SeedKeyProvider` is import-compatible but never a secret. `KeyProvider` (the two-member protocol) is
unchanged and duck-typed providers keep working through `secret_providers.prepare_legacy`; the new
`secret-provider/v1` protocol, `decoy_engine.secret_providers` exports and the `secret_registry` /
`secret_cache_policy` keywords of `run_pipeline` are additive. Removed pre-GA with no shim:
`keyprovider.resolve_mask_secret_ref` and `resolve_key_provider`.

**Pre-GA corrections taken with the file-access policy (A-4 merged with F13, 2026-11-01).** Additive:
every file-reading or file-writing public entry point listed in `decoy_engine.fileaccess.ENTRY_POINTS`
takes a keyword-only `file_access: FileAccess | None = None` (`run_pipeline` now has 42 frozen
parameters: F13's `secret_registry` and `secret_cache_policy`, A-4's `file_access`, and project-layout E2's `quarantine_path`), and
`keyprovider.key_provider_from_ref(ref, *, key_version: str | None = None, file_access=None) ->
KeyProvider` is one of them. New registered reasons: `runtime.secret_file_permissions_unsafe` and
`decoy.file_access_denied`. Breaking, no shim: a `file:` mask secret readable by group or other is
refused; `env:` and `file:` secrets are never cached even with a positive `SecretCachePolicy` TTL.
`resolve_mask_secret_ref` stays deleted (F13).

**Pre-GA corrections taken with the project layout (E2, 2026-11-09).** Additive: `run_pipeline(...,
quarantine_path: str | None = None)` is keyword-only. It replaces `quarantine.output_path` for that run,
applied after the plan and its config hash are built, so the hash and the caller's dict do not change.
Anything but `None` or a non-blank `str` raises `ExecutionError` (`invalid_execution_knob`) before any
source is read. Breaking, no shim: the engine logger no longer writes `logs/decoy_engine.log` when the
logging config has no `file`; a caller that wants a log file passes `file`.

**Pre-GA additive keyword with GEN-CLI E1 (#460, 2026-11-10).** `run_pipeline(..., base_dir: str |
Path | None = None)` is keyword-only (44 frozen parameters). Relative config paths resolve against it;
`None` leaves every path as written (today's behavior).

**Pre-GA correction (vault key floor, 2026-11-12).** Breaking, no shim: `VaultWriter`, `load_vault` and
the run-entry vault key-match guard refuse a key that is not the 32-byte mask root with
`weak_mask_secret`, and `vault_writer_for_config` raises `keyed_strategy_requires_secret` when no secret
is admitted, for every config. Seed-keyed vaults written by older engines no longer open and are
regenerated with their masked output under a secret; there is no migration. Section 3.2 says when a
vault becomes readable forever and what is permanent from then on.

**Pre-GA correction (freeze batch O1, `when:` on integer columns, 2026-11-18).** Breaking, no shim: a
`when:` predicate over an integer column compares exactly beyond 2**53, for a value or an integer
literal, on every route, and uses one NaN-style rule for a blank cell on every route and column class:
`!=`, `not in` and `not (...)` select a blank row; `==`, `in` and the ordering tests do not. FK keys,
declared integers, `date_shift` anchors, `top_code` columns and `group_key` siblings used the pandas
`NA` rule before, so they now mask more rows. A null-bearing integer column that a `when:` reads and
that passes through is written as `int64` instead of `double`.

**Pre-GA correction (`group_key` null group value, 2026-12-02).** Breaking, no shim: a row whose
`group_by` value is null gets a null key on every route. It was keyed from the text "None", "<NA>"
or "nan", so it shared a key with a real string of that spelling. Rows with a real "None", "<NA>" or
"nan" string keep a key derived from that string.

**Pre-GA change, FIXED-WIDTH-FRAME (decided 2027-01-02).** Breaking for a fixed-width source that sets no `exact_record_width`. The setting is now `true`, `false` or unset (`bool | None`, unset by default, and an unset value is still left out of a dumped config). Unset: a character outside the declared columns (before the first column, in a gap between two columns, or after the last column) must be a space, or the read stops with `FixedWidthOutsideColumnsError` (`runtime/fixed_width_outside_columns_not_blank`, a `FixedWidthParseError`; `line` is set, the message names the position and never the character), and the run adds one `fixed_width_line_lengths_differ` warning for a table whose lines differ in length from its first line (`detail`: `table`, `rows` = how many lines differ, `first_line` = the number of the first one, `message`). `true`: also every line is exactly as long as the layout, as before. `false`: neither check, which is the old reading. A line shorter than the layout is refused in all three. The count in the warning is that of a complete pass. Counts come from a read that reaches the end of the file, so a whole read, a lazy read and the row count give the same numbers and a run warns once; a sample read that stops early records nothing. A capped sample and a direct lazy iterator check only what they read; "before anything is published" is the guarantee of a run, which counts the whole file first. An input layout stored without the flag is exported without it (an output layout keeps its explicit `false`). A run result lists the warning once per table. `start` and `width` count characters of the decoded UTF-8 line (decided 2027-01-01); the layout text that said bytes is corrected. With `exact_record_width` unset, a file whose non-blank lines all have ONE length in bytes but more than one in characters is refused as a file that may be laid out by byte positions (optional trailing spaces can give the same pattern), before anything is published with `FixedWidthBytePositionsError` (`runtime/fixed_width_byte_positions`; the message names the first line whose character length differs, never content, and the way out). Only the unset mode makes this check, at the end of the file: `true` reports a short or overlong line first, and `false` does not check. The check measures one byte length and more than one character length over the non-blank lines. With one such line, or with one character length (all ASCII text with equal byte lengths is that case), there is nothing to compare, so this check never refuses; a line shorter than the layout is still refused in every mode, first and with its own code (`fixed_width_parse_error`), and when its byte length would fit the layout its message names byte positions as the likely cause. One UTF-8 byte order mark at the very start of the file is removed before the first line is measured, checked and cut, so every field of the first line can change (a second one stays in the data, as the CSV reader's `utf-8-sig` does). A short line whose length in bytes would fit the layout now says the file may have been written by byte positions. `false` turns this check off too. The byte order mark is removed in every mode, including `false`, so any field of the first line of a file that starts with one can change; this is the one exception to "no masked byte changes" below. Lines whose trailing blanks were cut usually differ in bytes, so this check is then silent and only the length warning speaks. A last line ending in a lone carriage return keeps it (exactly one `\r\n` or `\n` is removed as the line end; a further `\r` is data, so a line that ends in `\r\r\n` or a lone `\r` may now be refused). Re-pin: a layout whose file has text in a gap or after the last column now needs `exact_record_width: false` or a column for that text; the frozen config schema shows the new type. No masked byte, vault format or determinism baseline changes, except the fields of the first line of a fixed-width file that starts with a byte order mark.

**Pre-GA additive warnings and fields with ORPHAN-COUNT (2027-01-01).** `orphan_policy: preserve` and `remap` now add the `orphan_fk` warning that `warn` adds, with `detail["note"]` saying what happened to the key; `warn` adds no note. `FixedWidthParseError` has the reason code `runtime.fixed_width_parse_error` and the attributes `table`, `line`, `column`, `expected_length` and `found_length`, each `None` when it does not apply. A caller that treated the presence of `orphan_fk` as "the policy is `warn`" reads `note` instead. No output, schema, config key or vault format changes. `run_mask_pipeline_chunked` masks a child without its parent's keys, so under `remap` it cannot count orphan rows: it adds no `orphan_fk` warning, and the absence of one does not mean there are no orphans.

**Pre-GA additive fields with UNMASK-ORIGIN (2026-12-27).** `UnmaskColumnReport.cause: str = ""` and `UnmaskResult.warnings: tuple[str, ...] = ()` are new, each last and with a default. `UnmaskColumnReport.status` has a new value, `not_reversed_mixed`; `cause` is then one of `when_gate`, `orphan_policy`, `written_by_joint_mask`, `written_by_another_rule` or `several_parent_rules`. A reader of `status` treats a value it does not know as "not reversed". `decoy_engine.config.with_stamped_mask_tables(config) -> dict` is new: a copy of a config whose mask tables hold the defaults validation writes into a dump. `unmask_pipeline` reads its config through it, so it raises `PipelineConfigError` for a table with `columns` that `TableConfig` or the default-name rule refuses. No reason code, schema, config key or vault format changes.

**Pre-GA correction (`unmask` and the vault, UNMASK-VAULT-ORIGIN, 2026-12-30).** Breaking, no shim.
`unmask_pipeline` takes `vault_origin`, keyword only: `None` (the default), `"stated"` or `"proven"`;
any other value raises `ValueError`. With `None` and a vault, only a column that a full-length `hash`
alone can have made comes back, and any other vaulted column that holds a value raises
`runtime.vault_origin_unproven` with the `(table, column)` names in `.columns`
([token vault](security/token-vault.md)). Before, every vaulted column came back. A caller passes
`"proven"` only when one `decoy-publication/v2` record matches all four: the bytes of each masked
file, the bytes of the vault, the bytes of the pipeline file, and the file listed at the target path
of the table it is unmasked as. It is also the caller's word that the run which wrote the record
collected the vault: a vault filled through `VaultWriter.add` is stated. A `v1` record proves nothing, so a vault an older engine wrote can be
stated, not proven. A caller that only has a statement passes `"stated"`. A vault now drops a masked
value that any row received without an original (null or absent source), so
`collect_vault_entries` returns None as the source of such a row and `VaultWriter.add` takes it;
the vault format is unchanged. `UnmaskColumnReport.status` has a new value, `vault_reversed_unverified`, for
`None` and `"stated"`; `vault_reversed` now means `"proven"`. `UnmaskColumnReport` has two new fields,
last and with a default of `None`: `restored` and `left_masked`. The vault formats and their readers
do not change. The publication record has a new tag, `decoy-publication/v2`: `v1` plus
`pipeline_sha256`, written only when the caller passes `pipeline_sha256` to `DeliveryStage.open` or
`PublicationRequest`. A request that carries a digest is never answered by an existing record with
another digest or by a `v1` record: for the same result the outcome is `operation_conflict` with
`decoy.publication_operation_conflict`. Another result stays "occupied" in an ordinary publication
(under another operation id) and "commit not visible" in the recovery of an uncertain commit.
Without a statement a vault value can come back in another spelling of the same value; it is
reported as not verified. `v1` records stay readable, and a caller that passes nothing writes the same
bytes as before. An engine without this change treats a `v2` run folder as occupied and does not
write into it.

**Pre-GA change with GATE-PER-TABLE (2027-01-01).** With `post_scan.integrity` on, the output check judges each mask table while the run holds what it masked, and puts the report together from those results. Judged this way: the sequential route (collected and with a sink), the resident full-frame route and the collected mixed route. These routes keep the older check: the unified slice, out of core, streamed mixed, the chunked and split full-frame routes and every other staged sink. A run the check blocks seals no quarantine file, on every route. A mask table with no result, no output or no source to compare with fails by a named `pass_failed_with` value (`post_scan_table_not_judged`, `post_scan_table_without_a_source`), and a source loader run that is not sequential, or that runs on a host without the scratch writer the sequential tee needs (POSIX descriptor flags, so not Windows), is still reported as deferred. The declared-key check keeps its own copy: a table read through a loader or transformed as it loads has its key and declared-cast columns written to private scratch Parquet for it. A survivor among covered cells is reported with its share of them, not 1.0. No reason code, schema or config key changes.

**Pre-GA change with FIT-REAL-NUMBERS (2027-01-02).** A `type: statistical` column whose snapshot column holds a non-null `exact_values` block now needs `allow_real_categories: true`, as a categorical column does, because it samples the observed numbers. The `distribution` generator asks the same of a numeric snapshot that holds `exact_values`; a histogram-only snapshot is unchanged. `load_spec` refuses it with the new plan reason `statistical_real_numbers_not_allowed`, so `validate` shows it before a run; a config that set the opt-in, a quantile-grid column and a column the compiler verified as a DP release with a carrier are unchanged. A plain `decoy fit` can keep exact values for a column that was not flagged (at most 30 distinct values, each on at least 10 rows); what counts is whether the fitted column holds a non-null `exact_values` block, and such a column needs the opt-in or another generator type. A missing or null `stats` means empty; any other shape that is not an object is refused. Additive name: `decoy_engine.generation.statistical.snapshot_kept_value_columns(snapshot) -> tuple[str, ...]` returns the snapshot columns that keep real values (labels in `top_values`, numbers in `exact_values`, observed sentinel dates, and the columns of a joint table that holds cells), in the order of `snapshot["columns"]`, leaving out a column only when its name is in the optional `dp_verified` set (a bare string counts as one name) and it records a carrier; a quantile grid is not listed. No schema or config key changes.

**Pre-GA additive name with VALIDATE-SUBSET-EDGES E1 (2026-11-24).** `decoy_engine.subset.drop_subset_block(config) -> dict` returns the run config with its `subset` block set to `None`, or the input dict itself when it has no block. `split_subset_config` now also refuses a bad `subset.edge_directions` entry (`subset_unknown_edge`, `subset_dangling_not_acknowledged`) before any read; no reason code, schema or config key changes, and a config that passed before passes now.

**Additive (rows set aside per table, 2027-01-01).** `QuarantineSummary` gains `rows_by_table`, the distinct rows removed from each table, and `quality_metrics["quarantine"]` holds it. No other field changes.

**Additive (span counts as data, 2027-01-01).** The `detail` of the `text_mask_sub_floor_span_handled` warning gains one `spans.<detector>` count for each detector that handled a span. `by_detector` and `total` keep their values for one run.

**Pre-GA change with STRING-STREAMS (2026-12-31).** A config whose declared columns are all `string`, `integer` or `date`, with `error_policy` other than `quarantine` and no `output_format`, now streams into a transactional sink and is admitted by `execution_mode="stream"`, which refused it with `declared_casting`. Output values, types and the counts of a finished run do not change, with one exception: a `group_key` over a group column that is null in every row is written as `string` when streamed, where the whole-table route writes an Arrow `null` column (the difference recorded for chunked routes). Unlinked tables stream one by one when every table of the job can stream. In an `auto` run that splits such a job, the memory estimate can leave out an input that is then read whole. The column that an aborted run names can differ when several columns hold bad values. A run that used to return the tables in `ExecutionResult.outputs` with a sink given now writes them through the sink and returns them empty, as other streamed runs do. The partial counts of an aborted streamed run go up to the block that failed. No reason code, schema or config key changes.

**Pre-GA additive names with RATCHET-BURNDOWN BD-E4 (2026-12-07).** `decoy_engine.execution.list_mask_strategies() -> list[str]`, `decoy_engine.checksums.list_schemes() -> list[str]` and `decoy_engine.validators.list_validators() -> list[str]` each return the names of their registry, sorted, as a new list per call. `list_schemes` equals `recognized_schemes()`. They return names only, so a caller no longer reads the private registries. `decoy_engine.execution.describe_mask_strategies() -> list[MaskStrategyListing]` returns, per strategy in name order, a frozen record with `name`, `class_name`, `module` and `summary` (the first docstring line of the handler class), read from the same registry; `strategy_catalog()` does not carry those fields. No reason code, schema, config key or exit code changes.

**Pre-GA additive name with GEN-CATALOG GC3-E (2026-11-17).** `decoy_engine.code_set_catalog() -> dict[str, str]` returns each shipped code set name with its one-line description, in name order, read from the engine registry. It returns a new dict per call and reads no corpus file. No reason code, schema, config key or exit code changes.

**Pre-GA additive keyword with SUB-RUN E2 (2026-11-12).** `run_pipeline(..., subset_request:
SubsetRequest | Literal["config", "skip"] = "config")` is keyword-only (46 frozen parameters). `"config"`
applies a `subset:` block, `"skip"` runs the full sources, a `SubsetRequest` replaces the block; any other
value raises `ExecutionError` (`invalid_execution_knob`) before any read. `decoy_engine.subset` adds
`split_subset_config`, `SubsetSplit` and the E1 names, and `SubsetSelection` gains the opaque
`materialization_check` stage-transfer field (never an output). A config with no `subset:` block behaves
exactly as before.

**Pre-GA additive keyword with RUN-STREAM E5 (2026-11-15).** `run_pipeline(..., resident_fallback: bool =
False)` is keyword-only (47 frozen parameters). With `True` on a plain `auto` run, the run reads whole,
before routing, each caller `LazySource` it cannot keep lazy (a vault run, a declared-casting table, a
relationship job without a bounded route, a transform-bearing mask table under a post-scan gate), so the
route and the post-scan verdict are those of a run handed those tables resident. `False` disables that
pre-pass for every other caller. It is a no-op under `execution_mode="stream"`, an explicit route and a
tokenize job. The pre-pass is private: nothing is added to `decoy_engine.execution.pipeline` or the engine
root. `RouteSummary` gains `native_executed: bool | None`, true only when an executed column ran a compiled
backend from the operator registry. The no-sink lazy auto-chunk lane returns one resident output with either
keyword value.

**Pre-GA removals with PROP-SURFACE E-S1b (2026-11-30).** Breaking, no shim (section 1, pre-GA hard delete; no caller of any of these exists):
`run_pipeline` loses the keywords `progress_interval_s`, `secret_registry` and `secret_cache_policy`, so it has 44 frozen
parameters. The progress interval is the module default of 1.0 second; the keyed-mask secret is admitted through the
process registry with the cache disabled, and `SecretCachePolicy` has no per-run setter (`admit_mask_key` still takes both).
`ExecutionContext` loses `resolve_connector`, `captured_outputs`, `pool_resolver`, `column_relationships` and `export()`; it keeps
`logger`, `derive_key`, `pipeline_derive_key` and `instance_default_locale`. `emit_fidelity`, `emit_quarantine`, the
`StructuredEvents.fidelity` and `quarantine` methods and the `node_id` keyword of `emit_step` and `StructuredEvents.step` are removed.
The earlier additive paragraphs above (F13, the 42, 46 and 47 counts) record their own dates and are not rewritten.

**Pre-GA removal with PROP-SURFACE E-S1c (2026-11-30).** Breaking, no shim (section 1, pre-GA hard delete; only tests passed it):
`run_pipeline` loses the keyword `stream_chunked_output`, so it has 43 frozen parameters. This replaces the 2026-10-02 paragraph
on that keyword. A caller with a sink that needs resident outputs passes no sink and writes `result.outputs`; the streamed file is
still byte-identical to `pq.write_table` of the resident table. The reason `route.streaming_disabled` is retired as a tombstone
with no successor, because no run takes that decision any more. Its code stays resolvable.

**Pre-GA rename with PRE-FREEZE E1 (2026-12-13).** Two reason codes get clearer names. The old codes stay as
tombstones that name their successor, so persisted evidence and log lines that carry them still read.

| Old | New | Meaning |
|---|---|---|
| `route.legacy_lane` | `route.dispatcher_off` | the chunked dispatcher is turned off, so output stays resident |
| `safe_output.legacy_withheld` | `safe_output.unchecked_withheld` | older log lines were withheld because their text was not checked |

A run now reports `route.dispatcher_off` where it reported `route.legacy_lane`. A consumer that matches the old
string must match the new one. `safe_output.legacy_withheld` has no engine emitter; the parked platform emits it.

**Pre-GA additive keyword with RUN-STREAM E8 (2026-12-05).** `run_pipeline(..., stream_tables: frozenset[str] | None =
None)` is keyword-only (44 frozen parameters; the 43 above plus this one). It is valid only with `execution_mode="stream"`
and streams just the named mask tables; admission, declared-column checks and FK edge checks still read the whole config.
A bad value, or the keyword without `execution_mode="stream"`, raises `invalid_execution_knob`. `None` leaves every run
unchanged. `stream_precheck(config)` is a new config-only helper in `decoy_engine.execution` (not a root export). It
returns the reason a config alone keeps the output resident, so a `stream` run refuses declared casting before any read.

**Pre-GA additive keyword with PRE-FREEZE E2a (2026-12-13).** `run_pipeline(..., tuning: RunTuning | None =
None)` is keyword-only (45 frozen parameters; the 44 above plus this one). `RunTuning` is a new experimental root
export holding the six rollout switches (`chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`,
`unified_slice_enabled`, `use_byte_estimate_routing`, `use_probe_routing`, `resident_fallback`) under shorter field
names. `None` leaves every run unchanged. Passing `tuning` together with one of those keywords set away from its default
raises `TypeError`. The six keywords stay for now; their removal is a separate pre-GA change.

**Pre-GA removal with PRE-FREEZE E2c (2026-12-23).** `run_pipeline` and `explain_pipeline` lose the six keywords
`chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`, `unified_slice_enabled`, `use_byte_estimate_routing`,
`use_probe_routing` and `resident_fallback`, so `run_pipeline` has 39 frozen parameters (the 45 above minus six). `explain_pipeline` (experimental tier,
`contracts/stability.py`) mirrors the `run_pipeline` signature and loses the same six.
`tuning=RunTuning(...)` is the only way to set them; the fields are `chunked_dispatcher`, `multi_table_dispatch`,
`unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback`. An old keyword raises `TypeError`
(unexpected keyword argument). `run_pipeline_isolated` binds its forwarded keywords against the `run_pipeline`
signature before any staging or spawn, so it raises the same `TypeError` and starts no worker. A
`RunTuning` crossing its JSON boundary still goes through `RunTuning.from_json`. Removed pre-GA with no shim.

**Pre-GA additive type with ROUTE-LABEL-TRUTH 1b-ii-b (2026-12-01).** `decoy_engine.execution.pipeline.RouteDecline`
is a new frozen dataclass: `table`, `column`, `strategy`, `code` and `summary`, with `column` and `strategy` `None` for a
table-wide cause. `RouteSummary` gains `declines: tuple[RouteDecline, ...]` and `executed_backends: tuple[str, ...]`,
read from `quality_metrics` only. Both default to `()`, so an existing `RouteSummary(...)` call keeps working. Both are empty when the run recorded no decline or no lane evidence. The engine root
is unchanged; `route_summary` stays the root name. Output data is unchanged.

**Pre-GA additive fields with ROUTE-OUTPUT-AGREE E2 (2026-12-15).** `RouteSummary` gains seven fields, all with defaults, so an existing `RouteSummary(...)` call keeps working: `planned_route`, `planned_reason_code` and `lane` (the plan the engine made before dispatch, read from `quality_metrics["route_plan"]`), `transitions` (a tuple of `{from_route, to_route, code}` mappings, one per late route change, in order), `label` (the route that ran plus the backend that ran), `native_applicable` (true when the run recorded a backend) and `native_state` (`native`, `arrow`, `python` or `mixed`, or `None`). `quality_metrics["route_plan"]["transitions"]` is filled for a mixed fallback and for a lane planned and not taken. A full-frame run outside the unified slice adds the unstable `quality_metrics["full_frame_backends"]` block. The run-result `native.state` enum becomes `native | arrow | python | mixed`; the tolerant read model still accepts the old `pandas` and `unified_slice` values. Output data is unchanged.

**Pre-GA additive fields with ROUTE-LABEL-TRUTH E-EV (2026-12-02).** `RouteSummary` gains `compiled_kernel_ran: bool`
(default `False`) and `backend_mix: str | None` (default `None`; `"compiled"`, `"arrow"`, `"mixed"`, `"python"`). Both read
the per-column `executed_backend` of the unified-slice nodes, the chunked columns and the out-of-core and sequential
disposition entries (top-level `quality_metrics` keys `out_of_core_<strategy>` and `sequential_<strategy>`). A
`mixed` sequential REMAP entry counts as a compiled run. `text_redact` and `text_mask` columns now report
`executed_backend` `rust_companion` (and the slice node's `compiled_kernel_executed` and the chunked
`compiled_kernel_executed` become true) only when the compiled span kernel saw a batch; the out-of-core text
dispositions count those batches and no longer book a call for an empty array. Output data is unchanged.

**Pre-GA additive function with F24 84-E2 (2026-11-18).** `decoy_engine.generation.generated_lifecycle_terms(config, spec_widths)`
is a new name; it returns the resident bytes and the largest unique working set of a config's generate tables for
`estimate_job`. `estimate_job` now fills the three lifecycle fields of `JobEstimate` for generate-only and mixed jobs
too. `peak_bytes` of a generate-only job stays `None`, and a mixed job stays `priceable=False`; no existing value
changes. New note text: `lifecycle not priced: generated column {column} has no width source`.

**Pre-GA additive fields with SAMPLE SE2 (2026-11-12).** `ExecutionResult.sample_source_rows: dict[str, pa.Table] | None`
(default `None`, hidden from `repr`, not compared) holds the first kept source rows per table, only for a sample
request with `display_rows > 0`. `RunResult.sample: SampleMarker | None` (`rows`, `roots`, `head_tables`,
`scratch`) is optional under `decoy-run-result/v1`; it is left out of the written payload when unset, so an old
record reads unchanged. A sample stamps `quality_metrics["subset"]["sample"]`. `run_pipeline` is unchanged.

**Pre-GA additive keyword with SAMPLE SE4 (2026-11-29).** `build_run_result` takes `sample: SampleMarker | None = None`
and sets `RunResult.sample`; `decoy_engine.run_result` exports `SampleMarker`. With the default the document has no
`sample` key, so it is byte-identical to the corpus `run-result-v1.json`.

**Pre-GA additive field with NATIVE-MISSING-WARN (2026-11-21).** `ExecutionResult.native_fallback_code: str | None`
(default `None`, hidden from `repr`, not compared) is `native_companion_missing` when the plan needs a compiled kernel
and none that it needs is available. It is never written to a document. The reason `warning/native_companion_missing`
ships in 0.28.3 (registry 1.33.0).

**Pre-GA correction (main health, 2026-10-31).** `RESERVED_NAMES` of the `when` closed grammar gains `type`
(additive to the list, breaking for a config whose `when:` references a column named `type`, which now fails
with `when_outside_closed_grammar`). It is listed on every interpreter rather than derived from
`keyword.softkwlist`, so a config validates identically on every supported Python. The list is frozen
on purpose; after GA any further addition is a breaking change.

**Pre-GA correction (FREEZE-S5, 2026-11-20).** `RESERVED_NAMES` of the `when` closed grammar gains nine
words: `null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith` and `endswith`. They are held
back for later grammar (SQL-style literals and string operators), so adding one to the grammar is not a second
breaking change. A config whose `when:` reads a column with one of these names now fails with
`when_outside_closed_grammar`; rename the column. Reserved names match exactly and case-sensitively, so `NULL`
and `Between` stay columns. The set is pinned by an exact snapshot, and a sentry checks that every keyword
literal in `when_grammar.lark` is reserved.

**Pre-GA correction (SUB-STOP, 2026-11-05).** A config with `subset:` set is refused by every run entry
(`run_pipeline`, `run_pipeline_isolated`, `run_mask_pipeline_chunked`, `run_mask_chunked`, `run_native_or_oracle_chunked`) and by `compile_plan`,
with `config.subset_run_unsupported` (registry 1.6.0). Before, the block validated and the run silently masked
the full sources. `plan_subset` and `run_subset` are unchanged; run them first and point `sources:` at their output.

**Pre-GA correction (DATE-SHIFT-UNKEYED E1, 2026-11-16).** `keyed_columns_for_config` and
`secret_requirements_for_config` now walk a raw table dict's mask `columns` even when the same dict holds a
non-empty `generate_columns`. Before, such a dict was skipped, so a keyed column could hide. A validated config
(`PipelineConfig.model_validate(...).model_dump()`) cannot have both kinds, so its output and ordering do not
move. The unexported V1 class `transforms.date_shift.DateShiftStrategy` and its three private helpers are
deleted; `_detect_format` and `_COMMON_FORMATS` stay.

**Pre-GA correction (CONFIG-EXPLICIT E1, 2026-11-08).** A csv file source must set `has_header` (registry
1.15.0). An old config without it fails validation with `source_file.has_header_required` and the fix line
"add `has_header: true` if the first row names the columns (the old default)". `column_names_file`, a path to a
one-record header file for a headerless source, is additive. A csv dump now always carries `has_header`, so the
physical `plan_hash` moves for those configs while `pipeline_config_hash` does not. Three registered codes that
were reserved are now raised by `FileSource` (`source_file.no_header_columns`,
`source_file.column_names_with_header`, `source_file.csv_param_on_non_csv`), alongside the new
`source_file.has_header_required`, `source_file.column_names_source_conflict` and
`source_file.column_names_file_invalid`. No schema version moves. `resolve_csv_dialect` and the public
`build_profile_source` are now file-access entry points: with no installed policy under `forbid_ambient()`
either raises `FileAccessUnavailable` before dispatch, including an inline-only descriptor for the resolver and a
non-file descriptor for `build_profile_source`. Ambient callers are unchanged.

**Pre-GA correction (CONFIG-EXPLICIT E2c, 2026-11-10).** Every source column must be declared in the config,
supplied tables included. `profile_source`, `run_pipeline` and `run_pipeline_isolated` refuse an undeclared column
(`source_file.undeclared_column`) or a source with no `tables` entry (`source_file.undeclared_table`) from headers,
footers and schemas, before any data row is read, staged, profiled or masked. Fixtures that relied on the DE-03
`warn` pass-through now declare the column as `passthrough`; that path is reached only by drift after the gate.
`run_pipeline` gains `source_loader_schemas`, required with a `source_loader` and refused without one, and
`profile_source` gains the keyword-only `declared` capability. No registry code is added. The chunked entries are
unchanged here; CONFIG-EXPLICIT E2d gates them (below).

**Pre-GA correction (declared table never dropped, LOADER-SRC, 2026-11-14).** A table that masks through a
`source_loader`, has strategies under `tables:` and no `sources:` entry or caller table is refused by `run_pipeline`
before the loader runs or any data row is read, as `ConfigError` with reason `config/loader_table_undeclared` (new). After the plan is built,
`run_pipeline` also refuses any supplied mask table that has no plan entry, as
`ConfigError` with reason `config/declared_table_dropped` (new). Both texts name the table, never a value. Before
this, such a run returned the loader's rows unmasked. A declared table that nothing supplies is unchanged (no
output for it). Loader tables with a `sources:` entry are unchanged.

**Pre-GA addition (scan baseline and namespace placeholder, SCAN-MULTI S3-engine.1, 2026-11-14).** `PipelineConfig`
gains the optional `scan_baseline: {path: str, schema: "scan-set/v1"}` block, default absent and omitted from
`model_dump()` while unset, so a config without it hashes as before. The block is a pointer no run reads, so it
is left out of `pipeline_config_hash` (with `sources`, `targets`, `pre_scan` and `name`): two configs that differ
only in `scan_baseline` hash the same. (SCAN-CHECKS D-1 adds the optional `scan_baseline.on_drift: warn | fail`, omitted from the dump while unset. When set it is hashed, because it decides whether a run is refused; `path` and `schema` stay out. `decoy-run-result/v1` gains the check id `scan_drift`, and `build_run_result` takes `pre_checks`. Both are additive. A reader from before this change refuses the new config key, and a tolerant `RunResultRead` reads the new check id as a plain token. F15 E2 adds the optional `scan_baseline.sha256`, 64 lowercase hex characters in a strict string, omitted from the dump while unset; when `on_drift` is set it is hashed with `on_drift`. It also tightens the released `on_drift: fail`: the config is refused with `config/scan_baseline_unbound` unless `sha256` is set. This is a pre-GA tightening of a key released in 0.28.0, allowed while `is_pre_ga()` holds; a config with `on_drift: fail` and no digest must add one.) `ColumnConfig.namespace` and
`RelationshipConfig.namespace` refuse any value starting `decoy-set-namespace-` with `config/namespace_placeholder_unset`
(new, `since` unreleased), naming the field location and never the value. No shipped config used the prefix. No
artifact tag changes. `DEFAULT_STRATEGY_BY_DETECTOR` is now derived from `profiling.DETECTOR_DESCRIPTORS` with its
content unchanged.

PRE-SCAN-RUN E1 (additive): writing a `pre_scan` block now turns the run-start pre-scan on, so the dump keeps a written block even when every field is the default (it still drops a block that was never written, so a config without one dumps as before). `decoy_engine.config.pre_scan_requested(config)` is the one reader of that switch. `pre_scan` gains `on_findings: warn | fail` (default `warn`, omitted from the dump while `warn`; a reader from before this change refuses the key). The block stays out of the plan hash under `warn`. Under `fail` the hash takes `{on_findings, detectors, ner_model}` with their effective values (`ner_model` only when `ner` is listed), because those decide whether a run blocks. `decoy-run-result/v1` gains the check id `pre_scan` (a tolerant `RunResultRead` keeps an unknown id as a token), and `build_run_result(pre_checks=...)` accepts at most one `pre_scan` then at most one `scan_drift` check, in that order. New reasons, pending: `pre_scan.uncovered_pii`, `pre_scan.uncovered_pii_blocked` and `warning.drift_not_checked`. `scan_baseline.on_drift` is not read by any run yet: the run-start drift check is planned (row 32 DRIFT), and the run warns with `warning.drift_not_checked` until it lands.

PRE-SCAN-RUN E2 (additive): `decoy_engine.profiling.evaluate_pre_scan(config, core)` returns a value-free `PreScanVerdict` (table names, column names and detector source names only) and `PreScanVerdict.to_check()` builds the `pre_scan` run result check. `PreScanBlockedError` (code `pre_scan.uncovered_pii_blocked`) and `PreScanFailedError` (code `pre_scan.profile_failed`) are registered coded families in the reason adapter, so the codes reach the run result instead of `decoy.unexpected_error`. `PreScanWarning` is a `UserWarning`. No run calls them yet.

**PRE-RUN-CHECK (additive, decided 2026-12-27).** `decoy_engine.verification.check_unmasked_columns(config, core, *, report_only=False)` returns the `PreScanVerdict` of the pre-run check of unmasked sensitive columns. A column passes only when the config proves that every detected kind goes in every row. That comes from the walk `unmask` reverses by, so a key column that a parent link leaves as it is (an unlisted child, a kept parent, `orphan_policy` `preserve` or `warn`, a generated parent) is a finding and a column that a grouped rule overwrites is not. A strategy that replaces each value by a keyed or random new one passes (`hash`, `redact`, `faker`, `categorical` without `from_profile`, `code_set`, `tokenize`, `date_shift`, `bucket_perturb`, `windowed_date`, `group_key`, `grouped_series`, composite providers), and `fpe` when its charset holds the characters of the kind (all ten digits, plus all letters for a kind written with letters). `truncate` (shorter than every value of the kind), `text_redact` and `text_mask` (by detector list and unmatched text), `geo_generalize` (no `zip5` level) and `joint_mask` (the columns it lists) pass with the right options. Every other strategy, `bucketize`, `top_code`, `formula`, `derived`, `nested` and `shuffle` among them, is a finding. A column that a `derive` transform makes carries the kinds of the columns its expression reads. `evaluate_pre_scan` gains `report_only` (never `failed`) and `masked_rows`. With `report_only`, `check_unmasked_columns` also turns an exception of the check into `not_run`. A finding (`PreScanFinding`) goes from four fields to six: `kinds` (detector id, source and, for a model, its id and version) and `strategy` are new, and it has the property `confirm_strategy`. Code that unpacks a finding into four names breaks; read the fields by name (`table`, `column`, `sources`, `partial`); findings of columns that only look like dates come last. `PreScanVerdict.not_run()` is new, and the `pre_scan` run result check can read `not_run` with the code `pre_scan.profile_failed` and zero counts.

A column whose every kind has a `post_scan.dismissed` entry passes the check, also under `pre_scan.on_findings: fail`, and counts in `pass`. For a partial finding, or a column with a rule, the entry names `strategy: passthrough`, because a finding is about values that stay as they are. `post_scan.dismissed` no longer needs `post_scan.integrity: true` (the refusal `config.post_scan_inactive` for it is gone). The plan hash holds the `post_scan` block as before, so a confirmation moves it while the masked output stays the same, and no config that was accepted before changes its dump or plan hash. A reader from before this change refuses a config that has `dismissed` without `integrity`. With a `pre_scan` block the block keeps its meaning; a confirmation that the run already had under `integrity: true` now also lets this check pass.

INIT-SCAN-SCAFFOLD E1 (frozen refusal, 2026-11-26): a `pre_scan.detectors` or `post_scan.detectors` list without `regex` is no longer refused with `config.detectors_invalid` ("detectors must include regex."). `canonical_detectors` adds `regex` and returns the canonical order, so `[ner]` parses as `[regex, ner]` and `[]` as `[regex]`. A repeated source and an unknown source still raise as before, and `ner_model` without `ner` still raises `config.pre_scan_ner_inactive`. Two configs that differ only in how they name regex now parse, dump and hash alike. Dumps always carry `regex`, so an older engine still reads them; an older engine refuses a hand-written list without it. `evaluate_pre_scan` reads the same rule through `PreScanConfig`, so its `detectors` field keeps its sorted bytes.

**Pre-GA correction (one environment flag rule, DUP-FREEZE E3, 2026-11-14).** Every boolean engine flag reads
through one parser (`decoy_engine.internal.env_flags.env_flag`). The accepted set, after `strip().lower()`, is
`1`, `true`, `yes`, `on` (true) and `0`, `false`, `no`, `off` (false); an unset or empty variable gives the flag's
default. Any other spelling raises `decoy_engine.errors.EnvFlagError` (reason `config/env_flag_invalid`, new,
`since` unreleased), whose text names the variable and never the value. `DECOY_ML_DISABLED` accepted only `1`
before and now accepts the set; an unknown spelling there leaves ML off (`classifier_status()` reports
`disabled`), and from `ModelPackLoader.is_ml_disabled` it raises. An unknown `DECOY_PACK_REQUIRE_SIGNATURE` raises
`EnvFlagError` instead of `ModelPackLoadError`, so `load()` callers catch the new error; `load_with_fallback`
still returns `None` and its warning no longer holds the value. The engine-set `DECOY_INSIDE_ISOLATED_WORKER`
marker reads through the same parser, so any accepted true spelling counts as inside a worker. The custom
provider folder variable `CUSTOM_PROVIDERS_DIR` is renamed `DECOY_CUSTOM_PROVIDERS_DIR` with no alias.

**Pre-GA correction (retired route reasons removed, 2026-11-16).** The two route tombstones the v0.16.0 reframe left
behind, the requested-check reason and the resident-output reason that `route/post_scan_integrity_requested` and
`route/post_scan_integrity` replaced, are deleted from the registry. This is a one-time exception to the append-only
rule, approved by the owner before GA. `reasons.find("route", <code>)` returns `None` for both, and a persisted
record that names one reads as `decoy/unknown_reason_from_future` with the original identity kept in its context,
the same path a record from a newer engine takes. `REGISTRY_VERSION` stays `1.29.0`, so engine 0.27.0 and the first
release with this change report one registry version with two different catalogs. An engine branch forked before
this change sees the two identities as stale in its registry checks until it rebases.

**Pre-GA correction (connector usage outcomes, 2026-11-17).** Eight released connector codes change their `rules`
from outcome `execution`, retry `unknown` to outcome `configuration`, retry `configuration_repair`:
`connector/ambiguous_name`, `connector/column_not_found`, `connector/duplicate_relation`,
`connector/extension_unavailable`, `connector/extension_untrusted_location`, `connector/relation_not_found`,
`connector/unsupported_column_type` and `connector/value_not_representable`. Each names a problem the user fixes in
the config or the database, so the CLI now exits 1 for them instead of 3. This is a one-time exception to the
append-only rule, approved by the owner before GA. It is a closed list in
`scripts/release/reason_pre_ga_corrections.py`: the release pin check and the v1 append-only check accept only these
eight identities, only the `rules` field and only this exact old and new value. Any other change to a released reason
still fails. `REGISTRY_VERSION` stays `1.29.0`, so a consumer that keys on the outcome or retry of these codes sees
the new values under the same registry version until the next release recaptures the pin.

**Pre-GA corrections taken with the freeze batch (X0, 2026-11-18).** The engine gets a third tier. Section 3.4
froze `__init__.py` and `sdk.py` whole, so every name in `sdk.py` was frozen by default. Section 3.6 moves these names to
experimental: the connector SDK objects defined in `decoy_engine.sdk` and their root re-exports (the root re-exports of
all but `PermanentError` and `TransientError` were removed in 24zj W2), the `CAP_*` flags and
`SDK_VERSION`, and the six provider registration functions (the root re-exports of five of them were removed in 24zj W4; they stay in
`decoy_engine.providers` and `decoy_engine.providers_v2`). `ConfigError` and `ConnectorError` stay frozen because
`sdk` only re-exports them from `errors`. No name is removed or renamed. A public subpackage that section 3.4 does not
name now defaults to documented internal. Later slices of the batch add their own lines here: the `FormulaStrategy`
base removal, the public renames, and the `when:`, compressed-CSV and pass-through output changes.

**Pre-GA output change (date_shift `jitter_days`, DATE-SHIFT-JITTER, 2026-11-19).** `date_shift` now reads
`jitter_days: N` as the window `[-N, N]` on every route. Before, no route read the key and a config with it shifted by
up to a year. Output changes for every config that sets `jitter_days` (the shipped disguises when a client applies
them, the recommendations default, platform fixtures). `jitter_days` together with `min_days` or `max_days` is refused
at plan compile, as is a `jitter_days` that is not an integer, is negative or is past the day-bound limit, and any `min_days` or
`max_days` past that limit (see the 2026-12-25 day-bounds paragraph). Configs that set `min_days` and `max_days` keep
today's `int()` coercion and window. One new plan reason, `date_shift_window_invalid`. Re-pin checklist: the platform
fixtures that use `jitter_days` (`fixtures/build_hr.py`, `build_logistics.py`, `build_retail.py`, `build_energy.py`,
`build_mortgage_credit.py`, `build_insurance.py`) and any stored date_shift output made from a `jitter_days` config.

**Public renames.** This table owns every public rename since the 0.16.0 taxonomy split, so a consumer
maps an old name to its new one in one place. Kinds are `symbol`, `wire key`, `config key`, `reason code`
and `CLI-visible label`. A `symbol` row names a dotted import path: the new path must import and the old
one must not (`tests/sentry/test_contract_renames_table.py` checks both). The CLI keeps its own retired
list and points here for the pairs. A rename takes a new row in the release that makes it.

<!-- renames-table:start -->
| old | new | kind | since | note |
|---|---|---|---|---|
| `decoy_engine.storm` | `decoy_engine.detection`, `decoy_engine.profiling`, `decoy_engine.verification` | symbol | 0.16.0 | Package split by concern. |
| `decoy_engine.run_storm` | `decoy_engine.profile_columns` | symbol | 0.16.0 | Top-level re-export. |
| `decoy_engine.StormProfile` | `decoy_engine.ColumnProfile` | symbol | 0.16.0 | Top-level re-export. |
| `decoy_engine.run_storm_post_mask` | `decoy_engine.verification.run_post_mask` | symbol | 0.16.0 | The new name is not a top-level re-export. |
| `decoy_engine.StormPostMaskReport` | `decoy_engine.verification.PostMaskReport` | symbol | 0.16.0 | The new name is not a top-level re-export. |
| `run_storm: true` | `post_scan: {integrity: true}` | config key | 0.17.0 | Pipeline config `version: 2` is required; `PipelineConfig.run_storm` became `PipelineConfig.post_scan`. |
| `quality_metrics["storm_postmask"]` | `quality_metrics["post_scan_integrity"]` | wire key | 0.17.0 | Run result key. |
| `storm-post-mask/v1` | `post-scan-integrity/v2` | wire key | 0.17.0 | Report schema tag. |
| `storm.scan` | `pre_scan.profile` | wire key | 0.17.0 | Profiler event name. |
| `route/run_storm_requested` | `route/post_scan_integrity_requested` | reason code | 0.17.0 | The old identity was a registry tombstone until 0.28.0 removed it. The new one was retired in 0.25.0 and points at `route/post_scan_models_resident`. |
| `route/run_storm` | `route/post_scan_integrity` | reason code | 0.17.0 | The old identity was a registry tombstone until 0.28.0 removed it. |
| `CUSTOM_PROVIDERS_DIR` | `DECOY_CUSTOM_PROVIDERS_DIR` | config key | 0.24.0 | Environment variable, no alias. |
<!-- renames-table:end -->

F22 (atomic and idempotent publication, row 59) adds no public renames. The owner did not approve its four names (`CommitUncertain`, `LockUnavailable`, `LockTimeout`, `LeafTooLarge`) on 2026-11-12, so they stay internal `decoy_engine.fileaccess` classes, and a consumer sees them only as the reason codes `decoy/publication_commit_uncertain`, `decoy/publication_lock_unavailable`, `decoy/publication_lock_timeout` and `decoy/publication_failed`.

**Pre-GA output change (generate-side computed draws, GEN-NONFAKER-DRAWS S3, 2026-12-03).** A generate column of `faker_type` `uuid4`, `random_int` or `random_element`, or of `provider` `uuid`, `random_int_range` or `random_choice`, draws from one seeded word stream per column, so the same seed gives new values. Ranges, element sets, uuid version 4 layout and column types are unchanged. `faker_type` `text` and `paragraph` now pool (GEN-STREAM-ALL group A) and give new values for the same seed. Arguments outside the contract keep the per-row path and their bytes. A code rollback is safe. Re-pin checklist: any stored output of these generate shapes.

**Pre-GA output change (date_shift zoned text cells, DATE-SHIFT-FORMAT S1, 2026-12-01).** A `date_shift` text cell with a `%z` or `%Z` format now keeps the UTC offset it was written with, so a cell's output no longer depends on its batch or chunk. A `%Z` column of one named zone whose cells span a DST change writes `UTC-04:00` where it wrote `EDT`. Columns whose cells share one offset, and naive columns, are byte for byte unchanged. A text cell that is exactly `now` or `today` is now a `format_error` row error (`date_shift` and `bucket_perturb`) where it was the current time. A code rollback is safe. Re-pin checklist: any stored `date_shift` output made from a zoned text column that spans a DST change.

**Pre-GA output contract (date_shift typed column on the unified slice, DATE-SHIFT-TYPED T3a, 2026-12-04).** The compiled output field of a `date_shift` column over a `date32` source is `date32`, where every other masked column is text. Output values and the pandas schema metadata equal the pandas path, so no stored output changes. A zero-row typed column is `double`, as on the pandas path. A `date64` source, a typed `when:` and a declared-format column stay on the pandas path. No frozen snapshot holds the compiled field.

**Pre-GA output contract (date_shift typed column on the chunked route, DATE-SHIFT-TYPED T3b, 2026-12-06).** A `date32` `date_shift` column runs natively on the chunked route and is not pinned to `string`. Its chunks are `date32`, an empty chunk is `double`, and a later chunk that arrives as an Arrow `null` column stays `null`, each as on the pandas path.

**Pre-GA refusal added (date formats, DATE-FORMAT-RULES, 2026-12-26).** The `date_format` of a `date_shift` column
writes a full date: a year (`%Y`, `%y`, or `%G` with `%V` and a weekday) and a day of that year (`%j`, a month with
`%d`, or a week number with a weekday), or `%x` or `%c`. The `date_format` of a `bucket_perturb` column is fine enough
for its bucket: a `week` or `month` bucket needs a format that writes a day (`%d`, `%j`, a weekday, `%x`, `%c`), a
`quarter` bucket one that writes a month or a day, and a format that writes only a year is refused with every bucket.
Both strategies refuse a week form the parser refuses: `%U` or `%W` without a year and one of `%a`, `%A`, `%w`, and,
in a format without `%U` or `%W`, `%G` or `%V` outside the form `%G` with `%V` and a weekday (or beside `%Y` or
`%j`). The rules hold for a column, a `nested` child and every column type. The codes are the existing
`plan/date_shift_date_format_unsupported` and `plan/bucket_perturb_date_format_unsupported`; a handler reached
without compile refuses with `runtime/date_shift_requires_date_format` and `runtime/bucket_perturb_invalid_config`,
and native admission declines with `route/date_shift_requires_date_format` and
`route/bucket_perturb_date_format_unsupported`. This paragraph replaces two things in
the 2026-10-07 `bucket_perturb` format plan: its line that a year-only format is accepted, and, of the formats it
lists under "Compile cleanly", the entries `%Y`, `100%% %Y`, `%%%Y` and `%%Q %Y`, which are refused; the other
entries of that list stay accepted. A config the rules accept keeps its output (class A, section 4.7); the refusal
takes no class of that table. Re-check: every `date_shift` `date_format` that is not a full date and every
`bucket_perturb` `date_format` without a day.

**Pre-GA refusal added (relationship child keys, FK-CHILD-STRATEGY, 2026-12-26).** `run_config_only_checks` and
`compile_plan` (and `run_pipeline` through it) refuse three kinds of relationship config. A child key column that names
a masking strategy is refused with `plan/relationship_child_rule_mismatch` when its parent key is unmasked or has a
`when`, or uses a strategy that can return a source value and the child does not repeat its `strategy` and
`provider_config`. A `remap` or `fail` relationship whose child is declared masked is refused with
`plan/relationship_orphan_policy_unmasked` when a relationship above it can pass on an unmasked orphan. The same code
refuses a `remap` whose parent key strategy cannot mask an orphan, and relationships that share a masked column of a
composite child key where one policy keeps orphans and another does not. A relationship is refused with
`plan/relationship_key_order_unsupported` when it reads a masked member of a composite child key and its child is in the
same table or in a table that leads back to it. The full-frame and sequential routes refuse with that code, before a
table is masked, a job where a masked member of a composite child key has a second writer or is read before the key is
written. The out-of-core route runs composite child keys that share a masked column. The full rules are in
`docs/relationships.md`. A config the rules accept keeps its output (class A, section 4.7); the refusal takes no class of
that table. Re-check: every child key column whose strategy is neither `from_parent` nor `passthrough`, every chain that
mixes orphan policies, and every self-reference with a composite key.

**Pre-GA refusal added (rule of a child key, CHILD-KEY-RULE, 2026-12-28).** `run_config_only_checks` and `compile_plan`
(and `run_pipeline` through it) refuse a listed foreign key child column of a masked parent key with
`plan/relationship_child_rule_differs`, unless it is `from_parent` or repeats the parent's rule as written, after the
column model filled its defaults (`deterministic: false` equals leaving it out). A `provider_config` option on one side only, a value of another type, another namespace, `passthrough` and a `when` of its own are differences. The
path is the `strategy` of the child column, and the fix is `from_parent` or the parent's rule, both with no `when`. The rule has to match every
rule the values can come from, the rule that masks the orphans of a `remap` relationship included. The key of a middle
table may differ when a `remap` relationship below it masks orphans with its rule. The refusals of FK-CHILD-STRATEGY
come first and keep their codes, and `namespace_ambiguity` comes first in `compile_plan`. A run gives this refusal at
plan compile, before a table is masked. `passthrough` under a masked parent key was a documented form and is now
refused. The output of an accepted config does not change. Re-check: every child key column whose strategy is not
`from_parent`. The full rules are in [relationships](relationships.md).

**Pre-GA refusal added (date_shift `date_format` required, DATE-SHIFT-FORMAT, 2026-11-20).** A `date_shift` column
without `provider_config.date_format` is refused at plan compile with `date_shift_requires_date_format`, in both
compile entry points and before any source read. The engine no longer detects the format from a sample. A top-level
column whose own declared parse format supplies the date shape is exempt; a nested child, including one under a
declared parent, is not. A runtime reason with the same code backs the handler. `starter_config` and the starter
review write the detected variant only when every detector hit parses with it (`format_pattern_complete`, new on
`DetectorMatch` and `FieldStats`, default false) and write `redact` otherwise; the starter now offers `date_shift` for
`eu_date` too, and iso_date and us_date starters lose the fixed `min_days`/`max_days`. Re-pin checklist: the platform
disguise application path (parked row PLATFORM-DISGUISE-DATE-FORMAT), `api/templates/upload_csv_mask_to_s3.yaml`, the
platform fixtures with `date_shift`, and any config built without `date_format`. The CLI follow-up
(DATE-SHIFT-FORMAT-CLI) must merge before the CLI re-pins to the release that carries this.

**Pre-GA change (starter model hits, INIT-SCAN-SCAFFOLD E2, 2026-11-26).** `ColumnSuggestion.live` changes meaning.
It said "written into the config", which is true of every starter entry. It now says a deterministic rule chose the
entry (regex, declared key, integer-unique hash, fallback) and is false when a classifier chose it. `starter_config`
reads `TableScan.model_hits`: a high-band classifier hit writes its detector's entry only when no regex match is
confident, and NER or review-band hits add note evidence only. `ColumnSuggestion.decided_by` is new and read-only.
`starter_config` now refuses a scan with a `scan_header_suspect` table with the new reason `config/starter_header_suspect` (ships in 0.28.5, registry 1.35.0)
(a coded, value-free `PipelineConfigError` at `tables[<index>]`).

**Pre-GA change (starter shared keys, INIT-FK-KEYS E1, 2026-12-09).** `starter_config` now suggests `hash` in one
namespace for a key-named column (last word `id`, `key`, `uuid` or `guid`) that two or more scanned tables share, where
it suggested `truncate`, `redact` or another per-column strategy before. The suggestion is a starter output, not a
declared relationship: `relationships` stays as the caller passed it. `StarterConfig` gains `shared_keys`
(`tuple[SharedKey, ...]`, default empty), `ColumnSuggestion` gains `inferred_key` (default `None`), and
`ColumnSuggestion.decided_by` gains `shared_key` and `unique_key`. `profiling.DECIDED_BY` is the one ordered list of
its values, and `profiling.starter` is a new package (`SharedKey`, `KeyRules`, `key_rules`). All additions have
defaults. A group forms only when its members span two or more tables, read and write `csv` or `parquet`, and are read
as one shape, text or integer. `apply_review` rebuilds `shared_keys` from the reviewed config. A consumer that indexes by `decided_by` must read `DECIDED_BY`. No key is ever written as `hash` when its stored
type is `float` or `timestamp_naive`, which the hash canonicalizer refuses.

**Pre-GA change (starter reads whole-number keys as text, READ-AS-TEXT, 2026-12-29).** `starter_config` names each
integer column of a Parquet source that it writes as `hash` in `read_as_text` of that source. The keys that declared
relationships connect are decided together: if one of them must stay a number (a decimal, or a number in a fixed-width
file), none gets the line. `apply_review` decides again from the reviewed entries. It changes
only the lines that the starter wrote and leaves an entry of the user as it is. It adds no line for a column that a
`when`, a transform or a subset names, because the config would then be refused. The token of such a column is the one
its text has, so it differs from the token of an earlier starter; a config that is already written does not change. Text
and integer copies of one key name now form one shared key when the integers come from Parquet. A review keeps a shared key only while all its columns have
the same `hash` settings and are read as one type. `StarterConfig` gains
`text_reads` (default empty), and `NoteKind` gains `read_as_text` and `stays_number`, so a consumer that lists the note
kinds must add them. A table that a caller hands over for such a config must hold the column as text.
`decoy_engine.plan` gains `namespace_type_splits` and its result type `NamespaceTypeSplit`: the typed form of the
warning `plan/namespace_key_types_differ`, for a caller that writes its own text. The text of that warning now names the
number column first.

**Pre-GA change (starter short notes, INIT-REVIEW-QUIET E1, 2026-12-16).** `StarterConfig` gains `reasons`
(`Mapping[tuple[str, str], ColumnNote]`, one short note per key of `notes`) and `shared_parts`, both with defaults.
`profiling` exports `ColumnNote`, `NotePart`, `NoteKind`, `NOTE_LEGEND` and `note_legend`. The main kind of a note is
the `decided_by` word, refined only for `ambiguous`, `date_no_format` and `not_hashable`. The long text in `notes` does
not change. All additions are additive.

**Pre-GA change (starter strategies for values-only matches, INIT-STARTERS, 2026-12-27).** `starter_config` now writes
`hash` for a column that a detector or classifier recognised by its values alone, with no hint in the column name,
when the starter of that kind cuts, merges or removes values, and it gives such a column a note
that says so also when `hash` was already the choice. A column stored as `float` or `timestamp_naive` keeps the earlier
suggestion, which `hash` cannot read. The `icd10` starter is `hash`. `NoteKind` gains
`values_only` with its `NOTE_LEGEND` line, and the main kind of a note is now refined for `ambiguous`, `values_only`,
`date_no_format` and `not_hashable`. A consumer that lists the note kinds must add it. The suggestion is a starter
output: a config already written keeps its output, its plan hash and its artifacts.

**Pre-GA change (starter hashes a column named like a key, INIT-STARTERS, 2026-12-27).** `starter_config` now writes
`hash`, in a namespace named after the column, where it wrote `redact` and all of these hold: no detector matched the
column at any rate, no classifier named a kind without a starter or one that must be removed, its last word is `id`, `key`, `uuid` or `guid`, its
source and target are `csv` or `parquet`, and it is stored as text or a whole number. `DECIDED_BY` gains `name_key` (before `fallback`), `ColumnSuggestion.inferred_key` gains the value
`name`, and `NoteKind` gains `name_key` with its `NOTE_LEGEND` line. A consumer that indexes by `decided_by` must read
`DECIDED_BY`. A unique whole number column that a classifier calls a card security code gets `redact`. A config already written keeps its output, its plan hash and its artifacts.

**Pre-GA change (starter hashes a decimal key, INIT-STARTERS, 2026-12-29).** `starter_config` now writes `hash` where it
wrote `redact` for a column that a Parquet source stores as a decimal, when no detector decided it and its name says key,
or every value is a whole number and the values look unique. For a decimal with places the second sign needs the whole
file read; a sample is not enough. A column with neither sign keeps `redact`, and so does a `float` column, which `hash`
cannot read. `hash` reads the written digits of a decimal, so two decimal keys join when they have the same number of
places; a shared key group holds decimals with places only together with decimals of the same places. A column that holds a
kind that must be removed (by a confident detector match, or without one by a classifier) is in no shared key group,
whatever its type, so it no longer gets `hash` because another table has a column of the same name. `TableScan` gains `decimal_columns` and `TextReads`
gains `decimals` (both default empty); a saved scan carries neither. A config already written keeps its output, its plan
hash and its artifacts.

**Pre-GA change (detectors read whole decimals as numbers, INIT-STARTERS, 2026-12-29).** A column of decimals whose every
non-empty value is a whole number is now read by the detectors as the column of whole numbers it is: `321549876.00` as
`321549876`. One value with a fraction keeps the whole column as written. This reaches the scan, the starter, the check
before a run and the check after a run. A run with `pre_scan.on_findings: fail` can therefore now stop on such a column,
where it passed; a `post_scan.dismissed` entry or a masking strategy covers it. A column of whole amounts can be named
like the same column of integers, for example five digits as a ZIP code. A scan of a sample reads such columns of a
local Parquet file once more; a sampled cloud object is read as written. No masked value of an existing config changes.
For the starter, a decimal with places now counts as whole numbers when the local file read says so. Where the plan's
shape table says that the rule of a found kind cannot read a decimal (`fpe` for a card number), `starter_config` writes
`redact`, as it does for a kind found in a float column; a kind that only a model finds, in a column with no name hint,
keeps the `hash` of the values-only key rule. `decoy_engine.detection` gains `all_whole`,
`batches_are_whole`, `head_of`, `stated_columns` and `whole_columns`, which profiling and verification use.

**Pre-GA change (starter ZIP rule, INIT-STARTERS, 2026-12-27).** `starter_config` and the starter review now write
`geo_generalize` with `type: zip` and `cascade: [zip3, suppress]` for a ZIP column, where they wrote `truncate` with
`length: 3`. A cell that is not a 5 or 9 digit ZIP code comes out empty, and so does one whose 3-digit area is
withheld. In Parquet an empty (null) cell becomes empty text. `NoteKind` gains `can_be_empty` with its `NOTE_LEGEND`
line. A config already written keeps its output, its plan hash and its artifacts.

**Pre-GA change (starter notes name a column that no longer fits, INIT-STARTERS, 2026-12-27).** `NoteKind` gains
`schema_fit` with its `NOTE_LEGEND` line. It is the last part of a short note whose rule can change the column's type,
longest value or uniqueness, and the long note in `notes` ends with the same facts as sentences. A front end that
prints or lists kinds sees one new word, and a note that was one part can now be two. The `integer_key` legend line
changes its wording. `StarterConfig` fields, the config, its plan hash and masked output do not change.

**Pre-GA change (number columns, NUMBER-COLUMN-DETECTION, 2026-12-27).** The detectors read a whole number in a
float column, and a text cell written as `123456789.0` or `1.23456789E+08`, as its written digits. The rule holds in
`scan_sources`, `profile_columns`, `distribution_snapshot_document` and `run_post_mask`. `NoteKind` gains
`stored_decimal` with its `NOTE_LEGEND` line, one more refinement of the main kind; a consumer that lists the note
kinds must add it. No schema tag, key or masked output changes (class A, section 4.7).

**Pre-GA addition (text for detection in a fit, FIT-DETECTION-TEXT, 2026-12-27).** `distribution_snapshot_document`
gains the optional `detection_text`, the table with every cell as text. A column is withheld when a detector knows its
text or its typed form, except a number written with two or more decimals, which its text decides. The statistics read
only `df`. A frame with other columns or another row count, or without text for a filled cell of `df`, raises
`ValueError`; text for an empty cell of `df` is ignored. Anything but a frame raises `TypeError`. Without the argument nothing changes, and the schema tag and keys stay (class A, section 4.7).

**Pre-GA change (scan reads text, SCAN-READS-TEXT, 2026-12-27).** `scan_sources` gives the detectors the text of the
columns that hold numbers in a local CSV. In `scan-set/v1`, `dtype` is `integer` for a float column whose non-empty
scanned cells are all written as whole signed 64-bit numbers, and for an integer column of a Parquet file with a null. The tag, the fields and the reader stay. `diff_scan_documents`
does not compare `dtype`; a comparison of records from two engine versions can report drift. The scan refuses a file whose
scanned rows differ between its two reads with `runtime/lazy_source_changed`. `profile_columns` gains the optional
`text`. A config already written keeps its plan hash and its output (class A, section 4.7).

With `post_scan.distribution`, a column under a `coarsens` strategy (such as `truncate` or `bucketize`) that is 90%
distinct or more and comes out with fewer distinct values now adds one `distinct_ratio` row of severity `warning`.
Strategies whose output nulls do not follow their source nulls are not reported. The row has the fields of every
other row of the section and the report tag stays `v3`.

**Pre-GA change (ZIP cells and small areas, GEO-ZIP-FORMS, 2026-12-27).** Breaking, no shim. A `geo_generalize` column
with `type: zip` reads a cell as a ZIP only when it has 5 or 9 digits (see `docs/strategies.md` for the forms). Every
other non-blank cell comes out empty and is counted in the new warning `geo_generalize_zip_unreadable`. The shipped table `us_zip3_population` is version 2.0: 2020 Census population per 3-digit
prefix, with the columns `population` and `small_2000`. A prefix with 20,000 people or fewer, a prefix of the earlier
list, and a prefix without a census count are not written by the `zip3` step. No config key, plan hash or artifact shape changes. Pin the
engine version to keep the old output.

**Pre-GA change (`hipaa` disguise, 2026-12-27).** The `hipaa` disguise is version `2026-12-27`, named "HIPAA
identifiers". Its name, summary, regulation line and `why` texts say what the rules cover. The ZIP rule
starts at three digits (`cascade: [zip3, state, suppress]`), so a config made from it writes no full ZIP. Triggers,
expected fields and the other field rules are those of `2026-06-29`. The engine ships one version of each disguise and
nothing looks up an older one, because a config holds the rules themselves. An existing `hipaa` config keeps the cascade
it holds and gets the ZIP behaviour of the entry above from the engine. A tool that compares a recorded version with the shipped one, such as a template check, sees the new date.

**Pre-GA change (ZIP rule in chunks, ZIP-CHUNKS, 2026-12-27).** Additive. A `geo_generalize` column with `type: zip`,
no step but `zip3` before `suppress`, a `k_threshold` of 20,000 or less and no `when:` is admitted by `run_mask_chunked`,
`run_mask_pipeline_chunked`, the automatic chunked route, the mixed route and the out-of-core route. Every other cascade
keeps its refusal. Masked values and warning counts are those of the full-frame route. The chunked routes write the column
as `string`, also for a chunk without rows. `OUT_OF_CORE_SUPPORTED_STRATEGIES` gains `geo_generalize`; as for `code_set`,
membership means that some configs are admitted. No config key, plan hash, reason code or artifact shape changes.

**Pre-GA change (`gdpr` disguise text, 2026-12-27).** The `gdpr` disguise is version `2026-12-27`. The `why` text of its
ZIP rule says that the first 3 digits stay and that small areas stay visible. Every rule, trigger and expected field is
that of `2026-06-12`, so masked output does not change.

**Pre-GA change (disguise summaries, 2026-12-29).** The `ccpa`, `default`, `ferpa`, `gdpr`, `pc` and `sox` disguises
are version `2026-12-29`. Their summaries say what their rules cover: `ccpa` has no hash rule and its rules match US
phone numbers and IPv4 addresses, as the phone rules of `default`, `ferpa`, `pc` and `sox` match US numbers; `ferpa`
has no rule for grades, `gdpr` shifts dates where its summary said that they are generalised, and `sox` has no rule
for pay amounts. Every rule, trigger and expected field is unchanged, so masked output does not change. A config holds
its rules and runs as before, because the engine does not compare a pin with the shipped version. A policy expansion
records the pin it was given in its fingerprint, so a pin moved to the new date changes that fingerprint. A check that
compares a recorded version with the shipped one, such as the CLI's template check, needs the new date.

**Pre-GA change (optional seed, KEY-ONE E1, 2026-12-09).** `global_settings.seed` is optional: the frozen config
schema drops it from `required` and types it `integer` or `null`, default `null`. A config with no seed, or `seed: null`,
runs as seed 0, as it did in the plan compiler already. `decoy_engine.contracts.job_seed.DEFAULT_SEED` (0) is the one
constant for that value; the plan's seed validator and `profile_source` both read it. `profile_source` with no `seed=`
and no config seed now samples with seed 0 and raises no warning, where it sampled from OS entropy. `starter_config`
`seed` defaults to `None` where it defaulted to 42, and a starter config has no `seed` key unless one is passed. Every
config valid before stays valid and keeps its output. `pipeline_config_hash` treats an omitted or null seed as 0. Before reverting the engine, set `seed: 0` in seedless or null-seed configs so the old schema accepts them.

**Pre-GA default change (value-keyed `faker`, KEY-ONE E3, 2026-12-11).** Breaking, no shim. A top-level masking `faker` rule outside a composite group, with `deterministic` omitted and `cardinality_mode` omitted or `reuse`, is now value-keyed: config validation writes `deterministic: true` into the dump, and the draw is the existing keyed pick (`derive_pool_indices`, or `computed_mask_draw` for `uuid`, `random_int_range` and `random_choice`) from the mask key. Equal source values give equal fake values, and the value no longer depends on row order, on the rows in the run, or on the route. The rule needs the mask secret: with none, the run refuses with `keyed_strategy_requires_secret` before any source is read. A value-keyed `faker` rule with no `namespace` gets the namespace that the `namespaces:` block or a relationship binds for its column, else `<table>.<column>`. This also applies to an explicit `deterministic: true` and to `allow_collisions: true` on a `faker` rule, which `deterministic_namespace_missing` refused before; `categorical` keeps that refusal. `deterministic: false` keeps the position draw from the seed, byte for byte. `unique`, `match_source_cardinality`, `scale_source_cardinality`, composite groups (`coherent_with`), `nested` children, every other strategy and all of generation keep their bytes. A config validated again after its first dump reads the written `deterministic` as explicit, so only the first validation of a raw config applies the default. No derivation label is added and `SEED_PROTOCOL_VERSION` does not change; no determinism golden moves. The testflight fingerprints for `a_healthcare_claims` and `a_healthcare_claims.data` are re-recorded, because that job's `name` and `email` rules omit `deterministic`. A value-keyed `faker` rule now builds its pool without its namespace: one pool per provider, locale, config and size serves every namespace, and the namespace only keys the pick from it (`generation.pool._identity.pool_namespace`). The pool values of a rule written with an explicit `deterministic: true` and a namespace change with this, as the default rule's do. A position-mode rule keeps its per-namespace pool, and `_derive_pool_seed`, its `pool/{provider}/{locale}/{namespace}` label and `SEED_PROTOCOL_VERSION` do not change. The contract tier gains `decoy_engine.contracts.value_keyed` with `resolve_deterministic`, `composite_member_names`, `default_namespace` and the namespace-binding readers the plan registry shares. Before reverting the engine, write `deterministic: false` on each default `faker` rule to keep the old output.

**Changed (S1, deliberate breaking changes, MASK-VALUE-KEYED, 2026-12-14).** Unseeded composite `generate_bundle` and `build_pool` across all six factories and unseeded `generate_batch` calls on PoolAdapter, FakerAdapter and MimesisAdapter now produce the same values as explicit seed zero, the default job seed. Before, each call drew a fresh seed from the operating system. For fresh generation request `determinism: fresh` in config or pass `fresh_seed()` as the library seed. `resolve_seed(None)` raises `seed_required`; generation callers use `resolve_generation_seed`, which gives zero for a missing seed and passes an explicit 8-byte or 32-byte seed through. The six composite factories keep no pool between calls. `SEED_PROTOCOL_VERSION` does not change. Seeded output keeps its bytes, with one exception: Mimesis `person_dob` now draws years 2000 to the year before the engine DOB anchor, where Mimesis used the year it was imported, so a Mimesis-backed DOB pool built in a later year can change. **Changed (S1b, MASK-VALUE-KEYED, 2026-12-14).** A value-keyed `faker` rule that names no namespace and has no `namespaces:` or relationship binding gets the kind scope `kind/<provider>/<locale>/<pool_size>/<config digest>` where it got `<table>.<column>`. Columns of one provider with the same locale, build config and effective pool size now map a source value to one fake. Write `namespace:` on a column to keep it apart. Two columns of one provider that differ in a pool setting are not linked. Shared value-keyed faker pools are built from a seed derived from the mask key (`derive(mask_key, "faker/pool-build", b"")[:8]`), so pooled `reuse` output changes once, even with a written or bound namespace, and changing only `global_settings.seed` keeps masked output. A rule that is not value-keyed still builds from the job seed. New derivation label: `faker/pool-build`. `SEED_PROTOCOL_VERSION` does not change. **Changed (S2, MASK-VALUE-KEYED, 2026-12-16).** A masking `faker` rule outside a `coherent_with` group is value-keyed in every cardinality mode, and `categorical` masking always draws from the source value and the mask key. `deterministic: false` on a masking `faker` rule is refused with `faker_requires_value_key`, and `deterministic: false` on `categorical` reads as true. `unique` and `match_source_cardinality` give each distinct source value its own pool value: a value keeps the pool value `reuse` mode would give it unless another value of the same column claims that slot first, so the result depends on the key and on the set of distinct values in the column, never on row order, chunking, route or run. These two modes refuse with `uniqueness_impossible` only when the pool holds fewer distinct values than the column, and a profiled compile refuses it when the exact distinct count proves it. A scale of 1 or more keeps the fixed draws and refuses a colliding set before output; a scale below 1 refuses when the drawn pool values exceed the target. `categorical` masking accepts every source type the keyed faker accepts (floats and timezone-naive timestamps included), and `from_profile: true` on it is refused at compile. A categorical rule that names no namespace takes `mask.categorical`. `faker` and `categorical` nested children are value-keyed and need the mask secret. Post-validation judges `unique` and `match_source_cardinality` on the delivered rows only, and a `when:`-gated column gets the `cardinality_not_checked` warning. New derivation label: `faker/one-to-one-order`. `SEED_PROTOCOL_VERSION` does not change. **Changed (S3, MASK-VALUE-KEYED, 2026-12-18).** A composite group (`coherent_with`) is value-keyed as a whole: every member is a `faker` rule that draws by source value from the mask key, and the group keys on the complete source tuple in provider-role order, each member framed as a presence byte and, when present, a four-byte length and `faker_key_bytes` of the value (`composite_custom` uses its bundle slot order, then any member the bundle does not name in the head's `coherent_with` order). Masking output of every composite changes once, including an explicit `deterministic: true`, because the key moves from the first sorted member to the tuple (decided 2026-12-11, plan section 14, Q6). A null member stays null and a row whose members are all null delivers a null bundle. `deterministic: false` on a composite member is refused with `faker_requires_value_key`, and a composite needs the mask secret (`keyed_strategy_requires_secret`). A group that writes no namespace and has no binding takes `kind/<composite provider>/default/10000/<digest>` in place of `composite/<table>/<members>`, so two tables with the same roles link; a `namespaces:`, relationship or profile binding of the whole group outranks that default, and conflicting claims still raise `namespace_ambiguity`. `composite_bindings` keeps its return shape. `CompositeGenerator.generate_bundle` takes an optional `frames` list of framed bytes beside `source`; the scalar `source` path keeps its results for text and integers, and now also keys floats and timezone-naive timestamps. The non-keyed `job_seed` branch of the masking handler is removed; unseeded generation keeps `generate_bundle(deterministic=False)`. The column-access declaration of a composite reads every group member. New derivation labels: none. `SEED_PROTOCOL_VERSION` does not change.
**Changed (S3 exact integers, MASK-VALUE-KEYED, 2026-12-19).** A null-bearing integer column read by a deterministic `faker`, an ungated `hash` or a composite group ingests as an exact nullable integer of the same width and stays one in the frame; there is no second copy of the source values. Class D (a data-loss fix). A `when:`-gated write into such a column follows GATED-TYPE-LEAK: the target ingests exact, a zero-match gate and an integer or whole-float write deliver `int64` with the untouched rows exact (`[2**53, 2**53+1, 7, null]`, gate on the 7, write 10, delivers `int64 [2**53, 2**53+1, 10, null]`), and a bool or a fraction beside the retained integers is refused with `gated_string_output_on_numeric_unsupported`, naming no value. A non-keyed reader (formula, FPE) of such a column that no gated write targets and no `derived` expression reads (EXACT-PRODUCED-INTS E1 keeps those exact) reads float64 with NaN (`str(value)` gives `"7.0"`) until a whole-column write replaces it; a column a gated write targets reads as integers (`"7"`).
**Changed (S4 code_set, MASK-VALUE-KEYED, 2026-12-20).** `code_set` in `mode: gen` draws from the source value: `derive_index` keyed on the full mask key (it took the first 8 bytes), the namespace and `faker_key_bytes` of the value, with no row position. One value gets one code across rows, order, subsets and tables that share the rule, key, namespace and corpus. With `chapter_preserve` the exact source text still picks the chapter and the excluded code first. A column with few distinct values gives few distinct codes. Output moves in three cases: (a) every `code_set` gen job, null-free or not, because it is now keyed by value bytes and the full key; (b) `code_set` mask on an integer column that holds a null, which keys `"7"` where the widened float gave `"7.0"`; (c) a `chapter_preserve` job on such a column that was refused with `code_set_chapter_absent` on `"7.0"`, which can now deliver. `code_set` joins `scalar_reads_live`, so both modes read the exact nullable integer. The handler memoizes per distinct value in both modes, keyed on text and value bytes (integer 7 and string `"7"` are two keys). `faker_key_bytes` and `_canonicalize_source` take a `surrogatepass` option that only `code_set` uses, so a lone surrogate in text still delivers; strict UTF-8 stays the default for every other caller. Gen without `chapter_preserve` can return the source code for a fixed share of distinct values. No error text changes, and `SEED_PROTOCOL_VERSION` does not change. Chunked and out-of-core keep declining gen. Before reverting the engine, expect gen output to move back once. A nested child that keys on the live value (deterministic `faker`, ungated `hash`, `code_set`) now keeps an integer leaf exact when another leaf in the batch is a float, so a nested `hash` or `code_set` output for an integer above 2**53 beside a float changes once. **Changed (S5 formula, MASK-VALUE-KEYED, 2026-12-20).** A `formula` that names `randint`, `choice`, `random` or `gauss` draws from the source value: each cell seeds `random.Random` from `derive(mask_key, namespace, faker_key_bytes(value))`, where it seeded from `derive(mask_key, "formula/" + <table, column and rule identity>, row number)`. The namespace is the written or bound one, else `mask.formula`; the table, column and nested rule index no longer enter the draw. One value gets one output across rows, order, subsets, chunks and tables that share the key and scope, and a column with few distinct values gives few distinct outputs. Output moves in two cases: (a) every drawing formula job, null-free or not; (b) a drawing formula over an integer column that holds a null, which evaluates `7` where the widened float gave `7.0`. A formula that draws nothing is unchanged. A drawing formula joins `scalar_reads_live`, so its column stays an exact nullable integer. `faker_key_bytes` keys a lone surrogate with `surrogatepass` here too. The `mask.formula` reference provider takes `(mask_key, namespace, canonical_value)`: `row_seed` is now `value_seed`, and `partitioned_draw` and `rng` take the same arguments. `transforms.formula.row_seeds` is replaced by `value_seeds`. `SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect drawing-formula output to move back once. This entry is the dated pre-GA record for the one determinism golden that moves: the `mask.formula` digest in `tests/native/test_draw_site_providers_golden.py`, re-pinned because the provider now seeds from the value. **Changed (S6 nested, MASK-VALUE-KEYED, 2026-12-21).** A nested child uses its own namespace in either form, then the agreed enclosing binding or written column namespace, then its strategy default. A nested column that writes a namespace different from its `namespaces:` or relationship binding is now refused with `namespace_ambiguity`, as faker and composite columns are. A blank or otherwise invalid written single-form child namespace is refused. Output can move once where a binding now reaches a child or a formerly ignored single-form child namespace takes effect. Reverting restores the prior scope selection for those jobs. The four catalogue corrections for categorical, faker, code_set and formula document existing draws. The seed protocol version stays the same.
**Changed (no own value, NO-OWN-VALUE S2, 2026-12-23).** Breaking, no shim. A value-keyed masking `faker` pick (pooled providers, `random_choice`, `random_int_range`, nested children, modes `reuse`, `unique`, `match_source_cardinality` and `scale_source_cardinality`) never delivers the row's own source value. A value whose keyed pick is its own value gets a second keyed pick over the other values, under the namespace plus `/computed:own-value`. Other values keep their output in `reuse`. In `unique` and `match_source_cardinality` a changed claim can move another value. A replacement set with fewer than two distinct values refuses with `own_value_no_alternative`. A two-value set whose source holds one of them refuses with `own_value_forced_swap`. A set where the two leak checks and the key disagree refuses with `own_value_comparison_unproven`. On the whole-frame and pandas routes the errors name the table and column. Composite member errors read `masking draw` on every route. On the native route they read `masking draw` and name neither. The pool byte budgets (pool cache and out-of-core) now count each masking pool's own-value index, so a run close to its budget can now refuse with `pool_exceeds_cache_budget` (pool cache) or `out_of_core_faker_pool_budget_exceeded` (out-of-core). `SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked values to move back once.

**Changed (composite members, NO-OWN-VALUE S3a, 2026-12-23).** Breaking, no shim. Composite members never deliver the row's own source value. In `composite_name_email`, `composite_person`, `composite_provider` and `composite_custom`, a picked member (`first_name`, `last_name`, `dob`, `provider_name`, `practice_address`, every custom slot) whose keyed pick is the row's own value gets a second keyed pick over the other values, under the group namespace plus `/computed:own-value`. A member whose first pick was allowed keeps its output. `email` is built from the delivered names. `npi` and the email domain are unchanged. Grouped `composite_address` and `composite_city_state_zip` outputs keep their bytes. A lone address or city/state/zip column now excludes the source values of the roles it does not list, and a lone address also checks its source street, so its locality can move once. A `composite_custom` slot with fewer than two values, or two values that include the source, refuses with `own_value_no_alternative` or `own_value_forced_swap`. A direct `generate_bundle` call with `frames` now needs a typed source for every output column and `deterministic=True`, or it refuses with `deterministic_requires_source_and_seed`. `SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked members and affected lone localities to move back once.
**Pre-GA change (address reference table, GEO-KEEP G0, 2026-12-21).** Breaking, no shim. The shipped table `us_zip5_city_state` is now version 2.0: 40,977 rows for 50 states and DC, from GeoNames postal codes (CC BY 4.0, credit in `NOTICE`). Its `population` column is gone and it gains `state_name`. `composite_city_state_zip`, `composite_address` and `composite_provider` read this table, and `us_localities.csv` is removed. Every masked and generated address changes, and so does every `joint_mask` output on this table. A `joint_mask` that lists `population` is refused with `joint_mask_column_not_in_reference`. `geo_generalize` now finds the state of any ZIP in the table; the 50-row table left most ZIPs without a state. The pool tag `locality/v1` does not change. A new GeoNames snapshot changes every masked address again, so pin the engine version to keep the old output. Reverting restores the CSV and the 50-row table.

**Pre-GA change (address `keep` and own-value exclusion, GEO-KEEP G2, 2026-12-22).** Breaking, no shim. `composite_city_state_zip` and `composite_address` take `provider_config: {keep: [state]}` on the masked members, with `state` declared `passthrough` and every member declared `string` or `large_string` with no parsing or output contract. The kept column is delivered as the source had it. A wrong `keep` config is refused with `composite_keep_invalid` before any source is read. Every address draw now leaves out the rows of the source city and zip, a full mask leaves out the source state, and a masked street is never the source street, so masked addresses change again. A framed `generate_bundle` call on the two address generators needs `member_sources`. Two warnings count rows only: `locality_keep_unknown_value` and `locality_small_candidate_set`. Pin the engine version to keep the 0.28.19 output.

**Changed (strategy roots, KEY-LABEL-SEPARATION, 2026-12-26).** Breaking, no shim. `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask` and `shuffle` derive from their own root, `HKDF-SHA256(mask_key, salt "decoy-engine/strategy-root/v1", info "mask-strategy/<name>/v1", 32 bytes)`, so their output changes once. `hash` tokens, vault files and vault-backed reversal do not change, and `SEED_PROTOCOL_VERSION` does not change. Fixed vector: with the mask key `SHA-256("decoy-probe/v1")`, namespace `probe/fpe`, column tweak identity `probe.fpe` and alphabet `0123456789`, the `fpe` value `123456` encrypts to `320692`. An `fpe` column is reversed by the build that masked it. The fixed source of the `code_set` per-column key is now the purpose source `code_set/keyed-access/v1` (bytes `FF 10`, then the label). The namespace `vault` and a namespace that holds `/computed:` are reserved for the engine on every path: `namespace_reserved` or `computed_draw_namespace_reserved` at compile, `namespace_reserved` at run. This entry is the dated pre-GA record for the one draw-site provider golden that moves: the `mask.code_set` digest in `tests/native/test_draw_site_providers_golden.py`, re-pinned because the per-column key comes from the purpose source; the selection and hole-resolution values of that scenario are unchanged.

**Changed (strategy roots for dates, formula, series and categories, KEY-LABEL-SEPARATION, 2026-12-26).** Breaking, no shim. `date_shift`, `bucket_perturb`, `formula`, `grouped_series`, `windowed_date` and `categorical` derive from their own root, by the formula of the entry above, so their keyed output changes once. `categorical` with `deterministic: false` changes once too: a validated config reads it as keyed, and a config passed unvalidated draws by row position under the `categorical` root (the draw needs the mask secret, not the job seed alone). A `categorical` column needs a mask secret on every entry point, a compiled plan handed to the adapter included: a run without one is refused with `keyed_strategy_requires_secret`. A faker position draw is keyed on the job seed and is unchanged. Fixed vector: with the mask key of the test suite's throwaway provider, namespace `probe/categorical`, categories `x`, `y`, `z`, the first four rows are `x`, `x`, `y`, `x`. `hash` tokens, vault files and vault-backed reversal do not change, and `SEED_PROTOCOL_VERSION` does not change. Fixed vector: with the mask key `SHA-256("decoy-probe/v1")`, namespace `probe/date_shift`, `min_days: -30` and `max_days: 30`, `date_shift` moves `2024-01-15` to `2024-01-10`. A strategy root is 32 bytes, so the reduction of a longer key inside `formula` and its label `decoy-engine/formula-root/v1` are removed, and `transforms.formula.value_seeds` takes a 32-byte root only.

**Changed (strategy roots for faker, groups and every remaining strategy, KEY-LABEL-SEPARATION, 2026-12-26).** Breaking, no shim. `faker`, `group_key`, composite groups, composite foreign-key group nodes and every other strategy derive from their own root, by the formula of the entry above; `hash` is the one strategy on the mask key. The keyed output of `faker`, composites and `group_key` changes once, also inside `nested`. A `faker` position draw (`deterministic: false`) is keyed on the job seed and does not change. `hash` tokens, vault files and vault-backed reversal do not change, and `SEED_PROTOCOL_VERSION` does not change. The two fixed sources of the `faker` root are purpose sources (bytes `FF 10`, then the label): the pool build seed of a value-keyed rule is `derive(faker_root, "faker/pool-build", purpose_source("faker/pool-build/v1"))[:8]`, and every source of the one-to-one order in `faker/one-to-one-order` is `purpose_source("faker/one-to-one-order/v1")`, then the length-prefixed namespace, then the value's key bytes. Fixed vector: with the mask key `SHA-256("decoy-probe/v1")`, the pool build seed is `1f7d874d79e0db4b`, and a `faker` rule with provider `person_first_name`, namespace `ns` and no other option masks `alice` to `Lindsey`. The support probe builds its pool from that seed. This entry is the dated pre-GA record for the one draw-site provider golden that moves: the `gen.pool_build_faker_keyed` digest in `tests/native/test_draw_site_providers_golden.py`, re-pinned because the fixed source of the build seed is a purpose source.

**Changed (group values, GROUP-NUMBERS, 2026-12-29).** Breaking, no shim. A `group_key` over a float `group_by` writes a whole value below 2^53 as integer text, so `101.0` has the key of `101`. A `monotone_walk` reads the group value from its own column and takes the text `group_key` uses, so a `monotone_walk`, masked or generated, gives new values for a group whose value text or group changes: a whole float below 2^53 (such as `101.0`, now written `101`), an integer that was read as a float (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell), and rows with no group value. A float such as `1.5` keeps its walk. Rows with no group value, NaN included, are one group, and their walk is derived from the purpose source `grouped_series/no-group/v1`, not from the text `None`. No golden or `SEED_PROTOCOL_VERSION` changes. Before reverting the engine, expect the keys and walks of these cases to move back once.

**Changed (text_mask sub-floor default, ZIP-DEFAULT, 2026-12-29).** An unset `text_mask` `sub_floor_span` means `redact`; it used to stop the run with `fpe_unencryptable_domain` at the first value FF1 cannot encrypt. A span that holds a digit which is not ASCII is redacted under `fpe`, `faker` and `date_shift`, whatever `sub_floor_span` says, and is counted in the same warning. A run that finished before writes the same bytes unless it masked such a span. No option is removed, and no derivation label, golden or `SEED_PROTOCOL_VERSION` changes. Before reverting the engine, write `sub_floor_span: redact` on each `text_mask` rule that relied on the default, nested rules included, and keep any policy already written.

**Changed (a masked date is never the real date, DATE-NEVER-REAL, 2026-12-27).** Breaking, no shim. `date_shift` and a `text_mask` date span draw from the days of the window other than 0, in order, each with the same chance: with `n` such days, the keyed digest modulo `n` picks one. `bucket_perturb` draws in the same way from the days of the bucket other than the source's own. So the output of every `bucket_perturb` column, and of every `date_shift` column and date span whose window holds 0, changes once. A window without 0 keeps its output. The digest, the namespaces, the strategy roots, the compiled companion and `SEED_PROTOCOL_VERSION` do not change. Fixed vectors, which replace the `date_shift` vector of the 2026-12-26 entry above: with the mask key `SHA-256("decoy-probe/v1")`, `date_shift` in namespace `probe/date_shift` with `min_days: -30` and `max_days: 30` moves `2024-01-15` to `2024-01-28`, and `bucket_perturb` in namespace `probe/bucket_perturb` with `bucket: month` moves `2024-01-15` to `2024-01-04`. A `date_shift` column with `group_by` and rows without a group value adds the warning `date_shift_group_value_empty`. Re-pin: any stored output of these strategies.

**Changed (IBAN spans in free text, IBAN-SPANS, 2026-12-27).** Breaking, no shim. The `iban` detector of
`text_redact` and `text_mask` reads a number in two ways. For a country in the IBAN registry, it matches two
letters and two digits followed by the number of letters and digits of that country's length, in either case,
with a valid structure and mod 97. It also matches capitals, digits and whitespace that pass mod 97 for a country
in the engine's own list, at any IBAN length: the two letters and two digits written together, then 11 to 34
such characters, of which the letters and digits make 15 to 34 with the first four. A number that neither way
accepts, such as `FK97` followed by 11 zeros, is not matched. At most 30 whitespace characters may stand between
two characters of a number in the first way. Spans that overlap are one span. Stored output can change for
affected cells; other cells keep their bytes. The companion's detector catalog version is 4, and a companion
with another version takes the Python path. Column-level detection, `SEED_PROTOCOL_VERSION` and the keys do not
change. Re-pin: stored output of these strategies for affected cells.

**Changed (no own value in another spelling, OWN-VALUE-FOLD, 2026-12-27).** Breaking, no shim. A source value that differs from a drawn value only in letter case or in outer or repeated spaces is now the same value (canonical caseless matching, Unicode Standard section 3.13.5, with the dotted and the dotless i as one letter). A value-keyed masking `faker` pick, `random_choice`, a nested `faker` child and a composite member drawn from a pool take the second keyed pick where the first matches. In `reuse` no other pooled row moves. With `keep: [state]`, a state in a spelling that only this comparison knows (for example with a dotless i) now counts as that state, so its row draws from that state instead of the whole country. In `unique` and `match_source_cardinality` a changed claim can move another value. Letters that the Python version's Unicode tables do not know are compared as written. A set that holds fewer than two values that differ under this comparison refuses with `own_value_no_alternative`, and two such values over a source that holds one of them refuses with `own_value_forced_swap`. Each pool's own-value index is larger, so a run close to a pool byte budget can refuse with `pool_exceeds_cache_budget` or `out_of_core_faker_pool_budget_exceeded`. `code_set`, `categorical`, `shuffle`, the post-run checks and `SEED_PROTOCOL_VERSION` do not change. Mask related tables again together: files masked by different versions can disagree on a moved key. Fixed vector: with the mask key `SHA-256("decoy-probe/v1")`, a `faker` rule with provider `random_choice`, namespace `ns` and elements `Red`, `Green`, `Blue`, `Gold` masks `green` to `Gold` and `Green` to `Red`. Re-pin: any stored output of these draws whose source is a drawn value in another spelling.

**Pre-GA correction (COLUMN-SHAPE E1a, 2026-11-21).** Breaking for stored artifacts, no shim. A profile
column now carries `shape` (`text`, `date`, `timestamp_tz`, `timestamp_naive`, `integer`, `float`, `decimal`,
`decimal_wide`, `boolean`, `other`, `unknown`). Profile JSON gains the field and `schema_version` stays 1: a
profile written before it loads as `unknown`, which fails closed, and a token the engine does not know is refused
with a `ValueError` that names the field. `shape` is in `profile_hash`, so every `profile_hash` moves once (the
pinned digest in `tests/unit/profile/test_hash_regression.py`), and the physical `plan_hash` moves with it.
`PLAN_VERSION` goes from 4 to 5 and `Plan.column_shapes` (the shape of each column under a shape-reading
strategy, omitted from the YAML when empty) joins the physical `plan_hash`; `pipeline_config_hash` does not move.
A stored plan is checked for its `plan_version` before any other field: a version-4 plan is refused with
`plan/plan_recompile_required` (compile it again from its config), a newer, missing or non-integer version with
`plan/plan_version_unsupported`, and a stored shape token the engine does not know with `plan/stored_shape_unknown`.
The three codes are registered unreleased. `compile_plan(..., source_schemas=None)` and
`capture_physical_plan_inputs(..., source_loader_schemas=None)` are additive keywords. No masking behaviour
moves in this slice: `date_shift` still needs `date_format` on every shape. A code rollback is safe: an engine
from before this slice ignores `column_shapes` and the profile's `shape`.

**Pre-GA correction (COLUMN-SHAPE E1b, 2026-11-21).** `date_shift` reads a source column that is natively a
date (`date`) or a zoned timestamp (`timestamp_tz`) with no `date_format`, and writes the same Arrow type back
(a zoned timestamp keeps its unit and zone and moves by whole calendar days in its own zone, so its
wall-clock time holds across a DST change; a typed date shifts as a calendar date with no pandas date range
limit, and a `date64` source stays `date64`). A typed date was text before.
A `date_format` on such a column is accepted and not used (compile warning `plan/column_shape_format_unused`),
and `preserve_values` needs no format there. A `timestamp_naive`, integer, float, decimal, boolean or other
column is refused at compile with `plan/column_shape_mismatch` (a naive timestamp failed at run time with
`timezone_naive_datetime` before, and an integer column such as `20240115` with a `date_format` was parsed as a date). The digest input of a typed date is its ISO text, so one namespace gives one
offset across a CSV table and a Parquet table. A text column keeps `date_shift_requires_date_format`. The config-only
pass (`decoy validate`) defers a column whose type it cannot see, so a missing `date_format` on a Parquet
pipeline is refused at compile instead; a CSV or fixed-width column is still refused config-only. Declared (F06)
date columns keep their text output. Both new codes are registered unreleased. No stored format moves.

**Pre-GA correction (COLUMN-SHAPE E2, 2026-11-22).** `bucket_perturb` no longer detects a date format from
its cells. A text column (CSV, fixed width, a string column, a `nested` child) with no `provider_config.date_format`
is refused at plan compile with `plan/column_shape_required` (new, ships in 0.28.4, registry 1.34.0); the config-only pass
refuses it for CSV and fixed-width sources and defers a Parquet, database or Arrow column to compile, as for
`date_shift`. A source column that is natively a date runs with no format, keeps its Arrow type, and shifts as a
calendar date with no pandas date range limit; the digest input is its ISO text, so one namespace gives one
position across a CSV table and a Parquet table. A `date_format` on such a column is accepted and not used
(`plan/column_shape_format_unused`), and `preserve_values` needs no format there. A zoned or naive timestamp,
integer, float, decimal, boolean or other column is refused with `plan/column_shape_mismatch`. A bucket position
that could fall outside years 1 to 9999 on a typed date stops the run with
`runtime/date_outside_strategy_range`. `apply_bucket_perturb` takes a `DatePartition`, built from the column's
`date_format`; a missing, blank or non-text format raises `runtime/bucket_perturb_requires_date_format`. Detection stays in `decoy scan`, the starter config and the free
text strategies only (`tests/sentry/test_no_runtime_format_detection.py`). No stored format moves.

**Pre-GA correction (COLUMN-SHAPE E3, 2026-11-21).** Breaking for configs, no shim. `bucketize` and `top_code`
refuse a text column unless it declares `logical_type` (integer with a `parse_format`, or for `bucketize` a decimal
with precision 15 or less), at compile with `plan/column_shape_required`. A shape the strategy cannot read is
`plan/column_shape_mismatch`: a decimal under `top_code`, a decimal wider than 15 digits under `bucketize`, or a
decimal `bucketize` whose width is not a whole number from 1 to 10^15. A typed integer or float needs nothing, a
typed decimal runs only under `bucketize` with a whole-number width. The handlers refuse a column the plan does
not list as typed with `runtime/column_shape_required`. A `bucketize` or `top_code` over an undeclared text column
therefore stops compiling, and their per-row `format_error` can no longer come from a compiled run. The nested
`bucketize` child is always text, so it is always refused. `bucketize` reads `preset` and `width` in one place,
`contracts/bucketize_width.py`; a sentry pins its callers. The F06 declared-casting output rule now covers
`top_code` on an integer and `bucketize` on a decimal, and a preset on a declared integer is admitted. The plan
hash and the physical plan hash move for any pipeline that uses `bucketize`, `top_code` or `fpe`. Adding the
recommended declaration changes typed output: `bucketize` under `lower` writes integers where it wrote text.
`column_shape_required` (plan and runtime) ships in 0.28.4 (registry 1.34.0).

**Pre-GA correction (TYPE-ROUNDTRIP S1, 2026-12-03).** `shuffle` writes the source column's Arrow type and exact values on every pandas route (full frame, sequential and the physical shadow that delegates to them). A null or NaN stays in its row, and `large_string` leaves as `string` as every carried text column does. Before, a column with a null became `double` and values above 2**53 were rounded, a null-free `uint64` above 2**63 failed the job with an uncoded error, nanoseconds were lost, and decimal, `date64` and timestamp unit types were re-inferred. The same output type rule is the ROUTE-OUTPUT-CONTRACT statement for `shuffle`. Exclusions keep the earlier output: a nested call, a column an earlier node wrote, a column whose type is not flat (list, struct, map, view, dictionary and extension types), a 32-bit-offset text column of 2 GB or more, and a column a later node names. The permutation does not change. No plan hash, seed protocol, route or reason code moves.

**Pre-GA correction (TYPE-ROUNDTRIP S2, 2026-12-04).** `redact` with an `int` `redact_with` in the `int64` range, a `float` that is not NaN or a `bool` writes the literal's type into the working frame (`Int64`, `float64`, `boolean`), so the output is `int64`, `double` or `bool` with a nullable field, on every pandas route and in every chunk. This is the ROUTE-OUTPUT-CONTRACT rule for non-string `redact`, as the S1 paragraph is for `shuffle`. Later steps that read the column (`group_key`, `derived`, an FK child map) read the published value `0`, not `0.0`. Before, a column with a null or NaN became `double`, values derived from it used `0.0`, an all-null chunk was typed `null`, and a chunked job whose chunks differed in nulls failed with `chunked_schema_mismatch`. A nested call, an int outside `int64`, NaN, `None`, a non-scalar literal and a mixed-type column the kernel reads as a list keep the earlier behavior. A `when:` predicate still reads the original values. The out-of-core route already wrote the literal type and is unchanged.

**Pre-GA correction (GATED-TYPE-LEAK, 2026-12-17).** A `when:`-gated `redact` with a kept literal now writes a column type chosen at stitch time, not the literal's own type: an integer literal stays `int64` beside the retained integers, where before the column became `double`, and a whole-number float literal over an integer column is written as an integer (negative zero is refused). A nested call keeps the earlier behavior.

**Pre-GA correction (BUCKET-TOPCODE-NATIVE S1a, 2026-11-24).** Three byte changes in the `bucketize` handler, on every route that runs it. With an integer width, a finite value of magnitude 2**53 or more (B2) and either infinity (B3) now give one `format_error` row error with the reason `value is out of range under bucketize` and a null cell; before, the label was rounded or the cast failed with no code. A valid NaN stays ordinary missing. With quarantine on the row leaves the main output; with the fail policy the job fails before it publishes. With a float width, an integer source of any pandas dtype is converted to float64 with round-to-nearest before the division (B4), so `int64[pyarrow]` gives the labels NumPy `int64` and nullable `Int64` already gave and no longer raises with the value in the message: 9007199254740993 at width 2.5 gives lower `9007199254740992.0`. Values below 2**53 and float sources are unchanged. No plan hash, seed protocol, route or reason code moves.

**Pre-GA determinism golden re-record (TESTFLIGHT-GOLDENS, 2026-11-25).** Breaking for the committed testflight fingerprints of two jobs, no shim. PR #770 (UF-DOMAIN S1) writes a column no rule changes from the source Arrow column on every pandas route. In job `d_longitudinal_visits`, `clinic_stays.clinic_id` (a nullable integer) is now `int64` and was `double`; in job `e_hostile_edge_cases`, the zero-row `empty_table.seq_id` is now `string` and was `null`. Row counts, null counts and every other column are unchanged, and the output is the same across `PYTHONHASHSEED` values. `testflight/golden_fingerprints.json` is re-recorded for those two jobs on Linux; the other jobs keep their golden. The nightly `testflight` workflow was red from 2026-11-23 to 2026-11-25 until this re-record.

**Pre-GA correction (COMPANION-REDS, 2026-11-23).** The physical `plan_hash` and `activation_hash` of an auto-routed
no-FK full-frame job move once (a forced full-frame job is excluded). The resident-fit verdict and its code join the hash (#767, ships in 0.28.4), and its byte
figures stay out of it, so a lazy and a resident input of the same job on the same host give the same hash. The
hash still covers `facts.budget_bytes`, so it can differ between hosts when no explicit budget is set.
`pipeline_config_hash` does not move. No schema version moves.

**Pre-GA correction (GEN-NONFAKER-DRAWS S1a, 2026-11-23).** The physical `plan_hash` and `activation_hash` move once
for every unified-slice job, because `CapabilityMatrix` gains a `draw` field (`pool` or `computed`) and
`registry_fingerprint()` hashes the dump of every provider's matrix. Both hashes are written to output evidence. No
other input to the fingerprint changes: with `draw` removed the fingerprint equals the one on the previous main, and a test
pins that. `pipeline_config_hash` does not move. No schema version moves.

**Pre-GA correction (GEN-NONFAKER-DRAWS S2, 2026-11-24).** `lorem_text` becomes a poolable provider, so a generate
column `provider: lorem_text` draws from a pool of Faker paragraphs instead of one seeded Faker call per row. Its values
change; the type stays text. The masking side had refused `lorem_text` at compile, so no earlier masked output exists.
The new reasons `route/faker_computed_output_type_unsupported` and
`runtime/out_of_core_faker_computed_output_type_unsupported` ship in 0.28.6 (registry 1.36.0). No schema version moves.

**Pre-GA correction (GEN-STREAM-ALL S1b-B, 2026-11-30).** Generated bytes change once for Faker columns of `word`,
`sentence`, `date_of_birth`, `email`, `safe_email`, `free_email`, `company_email`, `user_name`, `phone_number`, `url`,
`domain_name`, `ipv4`, `street_address`, `address`, `postcode` and `zipcode`: at 50,000 rows or more they draw from a
pool in the certified locales instead of one seeded Faker call per row. A column of these types that a `reference`
or `inherit` column joins on keeps the per-row draw. No schema version, seed protocol or older pooled column
moves. `generate_rows` refuses a table with such a pooled column with `CODE_NOT_CLASS_A`.

**Pre-GA correction (GEN-STREAM-ALL S1b-C, 2026-12-05).** Generated bytes change once for Faker columns of the legacy-ten
types and the original certified locale pairs below 50,000 rows: they now pool at any row count. The pool holds
`min(rows, 10,000)` values. A column of 10,000 rows or fewer is the pool in build order, and a longer one picks from
10,000 values. The 50,000 row minimum stays for the group A and B types. Output at 50,000 rows or more does not move.
Join-key columns move too, unless their type is a group A or B type: the key opt-out covers only those types and
keeps them per row. A legacy-ten or original-pair column that a `reference` or `inherit` column joins on, such as a
`company` parent key, pools below 50,000 rows (it already did at 50,000 or more). Its parent values change, and so do
the child values drawn from it. The pool repeats values, as it already did at 50,000 rows or more. No schema version
or seed protocol moves. `generate_rows` refuses a table with such a column at
any row count with `CODE_NOT_CLASS_A`.

**Pre-GA correction (FAKER-MIGRATE S2, 2026-12-02).** The pinned Faker moves from 40.23.0 to 40.54.0, and the
deterministic output of the affected `faker` provider and locale pairs changes once. In `en_US` only the currency
providers and `uuid1` and `uuid7` move; the name, address, email and phone providers and every harness-locale route and
composite cell are unchanged. In other locales, `synthetic_account_number` (11 locales), the `vi_VN` address providers and
`pt_BR` `person_phone` move. `uuid1` and `uuid7` no longer read the calendar. No schema version, seed protocol or
derivation label moves. The parked platform stays on Faker 40.23.0 until it repins.

**Pre-GA correction (DELIV E2f, `decoy-publication/v1` members, 2026-11-23).** Breaking for older readers, no new
version, no kept reader. In the `decoy-publication/v1` descriptor: `rows` is nullable (an int, or null; the key
stays required, and a `tables=` name that does not end in `.parquet` records null); `role` widens from `table` to
`table`, `quarantine` or `report`; the path rule is stricter and shared by writer and reader (at most 8
components, no reserved name, no path that is a folder of another); duplicate paths give `bad_path` (the order
check is `a > b`, so an equal pair reaches the duplicate rule). `StageDir` gains `open_subdir` and `entries`, and
`publish_unit` takes `members=` beside `tables=`. An older reader that meets such a unit cannot load its
descriptor, treats the folder as occupied and refuses; it never overwrites the unit. Rerunning the same run id on
such a reader refuses, and a new run id is unaffected.

Until GA: use this document as the design target so we don't paint ourselves
into a corner. After GA: this document is binding.


## 2. The compatibility surface is wider than the API

The instinct is "don't break the public API." For Decoy the API is the
*smallest* part of the surface. We are a tool that produces **persisted
artifacts users keep** and that promises **stable output across runs.** Those
two facts, not the function signatures, are where breakage actually happens —
silently, with no error message, in a user's pipeline weeks later. Internalize
the four categories in §3.

## 3. The frozen surface

Within a major version, these MUST NOT change in a way that breaks an existing
user. Each entry names the concrete thing in the codebase.

### 3.1 Persisted artifact formats (the biggest surface)

The engine already version-tags every persisted artifact with a `name/vN` tag.
As of this writing the tags include:

```
distribution-snapshot/v1   decoy-vault/v3        vault-key/v2
decoy-vault/v2 (read-only) vault-key/v1 (read-only)
ff1-key/v1                 quality-report/v1     synth-report/v1
quality-diagnostic/v1      quality-fidelity/v1   quality-policy/v1
quality-shape-fidelity/v1  post-scan-integrity/v3    name-hints/v1
ssn/v1  npi/v1  pan/v1  iban/v1  ein/v1  mrn/v1  ndc/v1  icd10/v1
cusip/v1  address/v1  locality/v1  person/v1  provider/v1
composite/v1  custom/v1   ... (every disguise spec)
subset-manifest/v1         decoy-run-result/v1
decoy-record/v1            sample-run/v1         decoy-library-export/v1
decoy-job-log/v1         cli-evidence/v1
scan-set/v1             scan-diff/v1
decoy-resume-run/v1    decoy-resume-table/v1
lock/v1
decoy-publication/v1    decoy-publication/v2    immutable_directory/v1    publication/v1    checkpoint-index/v1
pinned-plan/v1          decoy-safe-output/v1      decoy-quarantine/v1
decoy-support-bundle/v1 decoy-reasons/v1          decoy-model-pack/v1
dps-marginal/v3         post-scan-integrity/v2    canary-span-report/v1
flagged-redacted/v1     phase-result/v1           phase-event/v1
decoy.evidence.statement/v1    decoy.trust-policy/v1    decoy.required-catalog/v1
policy-expansion/v1     secret-provider/v1
```

**Tags added with the freeze batch (FREEZE-S7a, 2026-11-20).** Every `"<name>/vN"` literal in engine source
is classified, and `tests/sentry/release/test_tag_census.py` fails on a new unclassified one. The 21 tags
after `lock/v1` above were persisted, exported or reserved with no listing before. Twelve are pinned without reading a
written artifact, and the map cites `S7A-KL-1` for them: `post-scan-integrity/v2` and `flagged-redacted/v1` are
older versions the engine still reads; `publication/v1` and `checkpoint-index/v1` are reserved record kinds with
no model yet; `decoy-support-bundle/v1`, `decoy-reasons/v1` and `canary-span-report/v1` name a typed constant
the engine does not write to a file itself; `dps-marginal/v3` has a writer that needs the `opendp` extra.
`phase-result/v1` and `phase-event/v1` are frozen because the wire form `to_wire` builds carries the tag; no
engine code calls `to_wire` yet, so they have no engine writer either. `policy-expansion/v1` is the `schema` field
`expansion_to_dict` writes (the policy fingerprint excludes it), and `secret-provider/v1` is the `api_version` field of
`SecretDescriptor.to_dict()`; both are pinned at the constant. The other nine are read from a written
artifact by a sentry. The census reads Python string and bytes constants under `src/decoy_engine`. Tags formatted in
the middle or built by concatenation, and tags in Rust or YAML files, are out of its scope (`S7A-KL-2`). A tag that never leaves the process is internal
(`decoy_engine.contracts.stability.INTERNAL_TAGS`, with a reason), and a
sentry scans written artifacts to confirm no internal tag appears in one. Derivation labels are in 3.3.

A user runs `decoy fit`, keeps the `distribution-snapshot/v1` artifact, and
feeds it to a later engine version. That artifact is a **contract**.

`decoy-run-result/v1` is the record of one `decoy run` (status, exit code, per-table outcome,
delivery, checks, timings). The engine owns its shape (`decoy_engine.RunResult` to write,
`decoy_engine.RunResultRead` to read). Every string in it is an enum or a validated name, reference,
hash, version or timestamp, never a data value or message. The write model refuses unknown fields and
enum values; the read model ignores added fields, reads a new enum value as a string and reads a
reason it cannot validate as `null`. Numbers and flags are strict on both sides (`False` is not a `0`,
`"1"` is not a `1`). The `schema` key is required on read and accepts only `decoy-run-result/v1`: a
document of another major (`/v2`), free text or a missing key is refused, never read as v1; a reader
that wants `/v2` support adds a new model under a new tag. `route.sink` (RUN-STREAM E6) is an
optional reference under `/v1`: `"used"` or one reason code that says why the caller did not use an
output sink. It is left out of the written payload while unset. An older writer omits it, and a
reader reads the missing field as `null`. A value that is not a safe reference (free text, a path)
is refused on write. `build_run_result` takes it as `sink=`, default `None`. `route.compiled_kernel_ran`,
`route.executed_backends` and `route.backend_mix` (SYNTHEA-PRODSIM P0, 2026-12-26) are optional backend
evidence under `/v1`, copied from the `route_summary(...)` the caller passes as `route=`. The first is a
strict boolean. The other two hold only the fixed words of `run_result/_backend_names.py`: the name of each
backend that ran, and `compiled`, `arrow`, `mixed`, `python` or `not_observed` for the run. The write model
refuses any other word. The builder writes all three or none: a run with no route summary, and a
record from an older engine, has none of the keys. An empty `executed_backends` list and a `null`
`backend_mix` are stated values and stay in the document; a `null` in either of the other two fields is refused. On a document without the evidence,
`RunResultRead` gives `None` for the first two and the marker `Unrecorded.UNRECORDED` for `backend_mix`, and
writes none of them back; test `compiled_kernel_ran is None` to see that the evidence is absent. The
`RouteView` protocol gains the same three members, which `RouteSummary` already has. Hand-authored corpus
samples (the v1 sample, its cross-minor variants and one with backend evidence) are in
`tests/integration/compat_corpus/run_result/`.

`decoy-record/v1` is the envelope of the local record library (`decoy_engine.records`): kind, payload tag, a
content-addressed `id` (SHA-256 of the canonical envelope without `id`, parsed first so a reformatted file keeps
its id), `payload_digest`, closed `labels`, typed `links`, and the payload. The kind registry owns each kind's payload
tag and models: `evidence` (`cli-evidence/v1`, the CLI manifest; the older `cli-local-1` is read as an exact alias), `run-result` (`decoy-run-result/v1`), `sample-run/v1`
(metadata of a `--sample N` run, never rows), `scan-set` (`scan-set/v1`, the engine's `ScanSetCore`), and the reserved `publication` and `checkpoint`. A record of a
kind or payload major this version does not know is returned as an opaque record or as `RecordNeedsNewer`, never
dropped. A default export withholds such a record (its id goes in the header's `withheld_records`); `keep_paths` copies it byte for byte. `decoy-library-export/v1` is the JSON Lines export format and
`decoy-job-log/v1` the header of a job log. Corpus samples are in `tests/integration/compat_corpus/records/`.

The `evidence` payload (`cli-evidence/v1`) is written under that tag from PRE-FREEZE E4b on. A record stored under the older tag `cli-local-1` stays valid: the kind lists it as an exact read alias, so it keeps its bytes and id and still decodes. The alias makes it eligible for a default export, which strips its paths. A record whose payload does not fit the write model (for example one with an extra key) is still withheld and listed in `withheld_records`. The alias is an exact string match, not a family match. The manifest's own `schema_version` must equal the tag on the envelope, so a new record carries `cli-evidence/v1` in both places, and `records.build("evidence")` refuses an inner `cli-local-1`. A reader needs an engine with E4b to read a `cli-evidence/v1` record, so a CLI or platform that reads new records must pin that engine or a later one. The `cli-local-1` sample names below are stored corpus files; the `cli-evidence/v1` manifest sits beside them.

The payload also accepts two additive optional keys, `path_base` (exactly `"project"`) and `project_manifest` (path text or `null`), both present or both absent (a reader refuses a half pair, a null `path_base` and any base other than `"project"`), as a run inside a `decoy.yaml` project writes them. Absent keys stay absent, and `project_manifest` is a path field in a default export.

An entry of `input_fingerprints` also accepts the optional `format` and `layout` that an entry of `output_fingerprints` has. Absent stays absent, so the `manifest_hash` of a manifest without them is unchanged, and a default export checks an input `layout` as it checks an output one. A reader from before this change accepts the record: it keeps the keys in the raw payload and leaves them out of the typed view, and it reads an export the same way. Its default export withholds the whole record, and its writer refuses the keys, so the CLI writes them only after it pins the engine that declares them.

It also accepts the optional `scan_baseline` member (SCAN-CHECKS B-1): the `FileFingerprint` shape (`path`, `fingerprint`, `fingerprint_method`, `size_bytes`) of the baseline file the pipeline points at, hashed at run start. The fingerprint is `null` when the file could not be read. Absent stays absent, so the `manifest_hash` of a run with no baseline is unchanged, and `scan_baseline/path` is a path field in a default export. A reader from before this change refuses the key, so the CLI writes it only after it pins the engine that reads it. The sample is `evidence-cli-local-1-baseline.json`.

It also accepts the optional `compiled_pipeline_fingerprint` (LANG-SIDECAR FP-E1): 64 lowercase hex digits with no `sha256:` tag, the SHA-256 of the YAML a `.decoy` pipeline compiles to. Absent stays absent, so the `manifest_hash` of a YAML run or an older manifest is unchanged. Any other form is refused. A reader from before this change refuses the key, so the CLI writes it only after it pins the engine that reads it. The sample is `evidence-cli-local-1-compiled.json`.

`lock/v1` is the runtime lock (`decoy_engine.support`: `RuntimeLock`, `build_runtime_lock`, `read_runtime_lock`, `compare_runtime_locks`, `run_probe`, `probe_status`, `ProbeError`). It is canonical JSON of the library versions and two content digests that masked or generated bytes depend on, plus an optional `key_version` label. The reader refuses an unknown tag, a missing tag, a missing field except `probe`, which is optional and omitted when absent, and a wrong type (`True` is not a count, `"7"` is not a `7`, and a `null` `probe` is a wrong type), and ignores a field added under `lock/v1`. `probe` is the digest of the synthetic probe (`run_probe`), a SHA-256 over fixed public inputs run through the engine's Python reference code for the keyed hash, FF1 and the seeded Faker pool; `probe_status` reports `ok` only when it equals the golden for the current seed protocol. It never holds a key, a key check value, a path or a host name. The `key_version` label rule is `decoy_engine.keyprovider.is_key_version_label`, shared with the resume store records. A hand-written sample is in `tests/integration/compat_corpus/runtime-lock/`.

`decoy-resume-run/v1` and `decoy-resume-table/v1` are the two files of a `decoy run --resume` store (`decoy_engine.delivery.resume`: `RunRecord`, `TableRecord` and their encoders and decoders). They are canonical JSON read by the strict reader the publication descriptor uses: exact tag, every field, no unknown field, exact types (`False` is not a `0`, `"1"` is not a `1`), `re.fullmatch` shapes (a digest with a trailing newline is refused), relative artifact paths and at most 64 KiB. There is no tolerant read model: a change to either shape takes a new tag. They hold digests, counts, tokens and one path relative to the run folder (the artifact's placed path, the same trust class as the F22 descriptor the delivered run folder carries), never a cell value or a key. `RUN.json` is capped at 64 KiB, which holds about 337 tables; `encode_run_record` refuses a longer table list with `oversize` and the caller treats that run as not resumable. Corpus samples are in `tests/integration/compat_corpus/resume/`.

`scan-set/v1` is the record of one multi-table scan (`decoy_engine.scan_sources`). The engine
owns its shape: `ScanSetCore` to write (unknown fields refused), `ScanSetCoreRead` to read
(unknown fields ignored). It holds counts, rates, type labels, detector ids and column names.
Column names are the producer's header text; when the scan's header guard flags a header row
that looks like data, the core writes positional names (`c0..cn`) instead. A misdeclared header
the guard cannot recognise (a person name, an address) is the stated limit. The core holds no
cell value. The optional per-table `detail` member of `scan_set_to_dict(detail=True)` is
the nested `ColumnProfile` dict; it is additive-only within `/v1` and is not part of the core.

The root exports `RunResult`, `RunResultRead`, `RUN_RESULT_SCHEMA` and `ScanSetCore` as part of this artifact contract, so they stay at `decoy_engine` while the formats are frozen; `ScanSetCoreRead` stays at `decoy_engine.profiling`.

Each table also holds `basis` (`whole` or `sample`) and `scanned_rows`, the rows the field counts were taken over
(PROFILE-SAMPLE-LABELS). `whole` is written only when the read reached the end of the source, with an exact
`row_count` equal to `scanned_rows`; `key_candidates` is empty on a `sample`: the write model refuses a sampled key claim, and a read of a core with no `basis`, or any `basis` other than `whole`, drops its stored `key_candidates` (they were never proven by a whole read), so that core stays readable and exportable. Both members have read defaults, so a
core written before them reads as `basis: "sample"` with `scanned_rows: null`. A `basis` string outside the two
values reads as `sample`, so a third value added in a later minor is not a break. `basis`, `scanned_rows` and the two
values are frozen at 1.0. A plain profile document (`profile_document`, `ColumnProfile`) gains the same `basis` key, the
last field of the dataclass.

`scan-diff/v1` is the record of the drift between two scans (`decoy_engine.profiling`: `diff_scan_documents`,
`diff_scan_tables`, `scan_diff_to_dict`). The engine owns its shape: `ScanDiffCore` to write (unknown fields
refused, scores floats (bool and strings refused), drift kinds a closed set) and `ScanDiffCoreRead` to read (unknown fields ignored). The
tag is required. A reader accepts `scan-diff/v1` and `scan-diff/v1.<minor>`, and refuses another major, a missing tag
and text after the tag. A drift kind this reader does not know (one a later minor could add) is refused with fixed
text, because a reader that dropped a kind could report a drifted diff as clean. The five kinds are, per table,
`pii_bucket_increased`, `new_high_pii_field` and `new_quasi_identifier_group`, and, per set, `table_added` and
`no_common_table` (the one kind when no table matches). `tables_removed` and `detectors_changed` are information, not
drift. The document holds table and column names, PII scores, buckets, quasi-identifier group names, a risk delta and
engine versions, never a cell value. `read_scan_set` is the one reader of a parsed `scan-set/v1` or
`scan-set/v1.<minor>` document, with the same tag rule. The new names are exported from `decoy_engine.profiling`, not
from `decoy_engine`. Corpus samples and the parity pairs are in `tests/integration/compat_corpus/scan_diff/`.

A bound baseline (F15 E2) is the scan file whose bytes `scan_baseline.sha256` pins. `decoy_engine.profiling.bind_baseline` hashes the bytes, checks the digest, and only then parses them with the engine's strict JSON parser, which now also refuses a number that overflows to infinity (`1e999`). `BaselineBindingError` carries `pre_scan.baseline_digest_mismatch` or `pre_scan.baseline_unreadable` (both since UNRELEASED) with fixed text. `evaluate_drift` returns a `DriftVerdict` (`passed`, `warned` with `pre_scan.drift_detected`, or with `pre_scan.baseline_unbound` when the baseline has no digest and nothing drifted, or `failed` with `pre_scan.drift_blocked`) holding table and column names and drift kinds only. The new names are exported from `decoy_engine.profiling`, not from `decoy_engine`.

`post-scan-integrity/v3` is the report `run_post_mask` returns (v2 until SCAN-ML M4). Recorded pre-GA semantic change
(POSTSCAN-STREAM PS-4, 2026-11-12): each `fk_preservation[]` finding now derives from the declared
keys' facts (`verification/postmask/_keys.py`) and no longer from an orphan rate. `fail` means the run
introduced orphans; `warning` means every output orphan was already in the source, or the key carries
only warning codes; `info` means no orphan; `error` means the key has no counts (an output that could
not be read, a missing key column, or a type mismatch over a comparable source). The 0.1% and 1%
thresholds and the `orphan_policy: skip` demotion are gone, so one introduced orphan in a large table
now fails where it used to be `info`. A child tuple declared under several parents is counted once
against their union, and each of its edges carries those counts. `parent_column` and `child_column`
join composite names with `", "` (was `","`). Added optional fields: `parent_columns` and
`child_columns` (the names one by one) and `source_orphan_count` (`null` when the source side was not
counted). `run_post_mask` gains the keyword-only `keys=` (the facts a caller has already counted);
without it the facts are counted from the two frame dicts, over the edges whose tables are all in the
output frames, as before. A relationship entry that does not parse now raises
`PipelineConfigError` (names only). An `error` finding carries `total_child_rows` 0, because a key
with no counts has none. With `keys=`, an edge that has no key fact reads `error`. Without `keys=`, a
float key column, NumPy or nullable `Float32`/`Float64`, with at least one non-null value, all of
them whole numbers in the Int64 range (pandas' reading of a nullable integer column, such as a
self-reference with a null root), is compared as an integer key. A column with any fraction stays
float, so against an integer parent it is still a type mismatch, and so is an all-null float column.
The tag stayed `v2` for that change; the field set only grew.

Recorded pre-GA semantic change (DATE-RANGE-SENTINEL S6, 2026-12-03): a `date_shift` or `bucket_perturb` column
that declares `preserve_values` dates leaves the rows whose source value is a declared date out of its residual-PII
identity count, and an affected `residual_pii[]` finding carries the optional `declared_sentinel_rows` count. Policy
validation still reads whole-column equality from every row. A column that is unchanged only because every non-null
row is a declared sentinel date now grades `info` where it used to grade `fail`; one unchanged non-sentinel row still
grades `fail`. A column with a `when` gate is not excluded. The tag stays `v3`; the field set only grew.

Row 31 DI-1b (2026-11) adds the optional `post_scan.distribution: {tolerance_pct, on_breach}` config block and an
optional `distribution` section of the v3 report. `tolerance_pct` is a strict number above 0 and at most 100;
`on_breach` is `warn` only until the blocking slice, so `fail` is refused at config load. The block needs
`post_scan.integrity: true` (`config.post_scan_inactive` otherwise), is left out of the dump while absent (a
config without it keeps its dump and plan hash) and is hashed when set. The report section holds one row per
checked fact (`table`, `column`, `fact`, `severity`, `delta_pct`), no source or output value, and is absent
unless the block is set, so a v3 reader that ignores unknown keys is unaffected. A run that asks for the check
and has a transform-bearing mask table, a source loader or a deferred gate is refused (a transform-bearing table
with the existing `runtime/post_scan_integrity_transforms_unsupported`, the others with
`runtime/post_scan_distribution_deferred`, new, `since` unreleased). Registry version and manifests are
untouched until the release.

`distribution-snapshot/v2` (row 24f, 2026-11) is what a plain `decoy fit` now writes
(`distribution_snapshot_document` with `include_values=False`). Only the datetime bucket changed:
`year_bins` entries are `{start_year, end_year, count}` year ranges instead of `{year, count}`.
The raw writer, the DP writer and `include_values=True` keep writing v1, and every reader accepts
both (`decoy_engine.contracts.distribution_snapshot`). A raw fit that names
`preserve_values_by_column` (DATE-RANGE-SENTINEL S7) also writes v2, with one-year ranges, and adds
an optional `stats.sentinels` list of `{date, count}` beside `year_bins`
(`decoy_engine.contracts.distribution_sentinels`). A reader from before this field reads only the
ordinary bins and emits no sentinel; an all-sentinel column gives it nothing to sample. The same change moves `value_policy` to
`flagged-redacted/v2` (every unflagged column is also floored at 10 rows); readers accept v1 and
v2. A column too small to floor is listed in `redacted_columns`. Generated output of a statistical
column fitted from a new plain snapshot changes; an old snapshot generates as before. A plain v2
numeric histogram accompanying `exact_values` or `quantile_grid` has one bin; without either block,
it has equal-width bins on a 1, 2, 5 grid and every non-empty bin is held by at least 10 rows.
`numeric_bins` outside 1 to 1000 is refused with `quality.numeric_bins_invalid` (new, `since`
unreleased) by every snapshot writer, and above 1000 by the DP fit (`dp_numeric_bins_invalid`).

`cell_format.char_class` (FIT-CODES-TEXT, 2026-11) is one new optional member of the `cell_format` block
of a `freetext` column entry. It carries on both `distribution-snapshot/v1` (the raw writer and
`include_values=True`, through `compute_distribution_snapshot(..., cell_format=True)`) and
`distribution-snapshot/v2` (the plain redacted writer). Its only value is `"digits"`: every non-blank
cell of the column is ASCII `0` to `9` (`re.fullmatch("[0-9]+", cell)`), so the sampler draws digit strings
at the fitted lengths. It is one enum token with no source value, so `scrub_cell_format` keeps `"digits"`
and nulls any other value. This engine reads it under both tags, and a snapshot without it generates as
before. This is a recorded exception to the additive-field rule below: an engine older than this
change does not ignore the member. Its strict decoder refuses it with `statistical_cell_format_invalid`
and never misreads it. The same holds for a pinned plan: an older engine that reads a plan whose stored
`cell_format` holds `char_class` requires exactly six members and refuses it with the same code. A new tag was not minted: the old reader fails closed with a coded refusal,
and one member does not justify a v3. After 1.0 the member and its single value are frozen; a new value
is additive in 1.x and needs the same old-reader note.

`post-scan-integrity/v3` (the dict `run_post_mask` returns and `run_pipeline` stamps under
`quality_metrics["post_scan_integrity"]`) is minted by SCAN-ML M4 (2026-11), because
`match_rate` can now be `null`. The engine's verdict reader accepts v2 and v3. Each `residual_pii` finding gains `source` (`regex`, `classifier` or `ner`), `model`
(`{id, version}` of the model that ran, or `null`), `band` (the classifier's `high` or `review`),
`dismissed` and `promoted`; `match_rate` is `null` for a classifier finding, so a reader that
assumes a number needs a `null` case. The report gains `detectors` (the runs), `tables_checked`
(every output table the residual-PII check read, clean tables included) and `config_sha256`
(`null` unless the caller sets it). A regex-only report keeps every earlier key and value.

**Pre-GA severity change (kept columns, 2026-12-27).** In a `post-scan-integrity/v3` report, a detector hit on a
`passthrough` column is `warning` where it was `info`, for `regex`, `classifier` and `ner` findings, so
`warning_count` rises and `pass_count` falls. A matching `post_scan.dismissed` entry gives `info` with
`dismissed: true`. The tag, the keys, the `fail` and `error` rules and what blocks a run do not change.

**Pre-GA change to what blocks (kept rows, 2026-12-28).** Rows outside a column's `when:` condition,
and a child key whose whole key chain keeps every row, are left out of the detector, source
comparison and policy checks of their column. The column is a `warning` with the number of kept rows
(without a number where the run removed rows or the column could not be compared),
so runs that were withheld for them now publish. In a `when:` column of `hash`, `redact`,
`tokenize` or `text_redact`, one selected row that still holds a source value the rule had to
change now fails. `docs/relationships.md`
says which columns are still judged in full. The tag `post-scan-integrity/v3` and its keys do not
change.

**Rules:**

- **Never mutate the shape under an existing tag.** If you change what
  `distribution-snapshot/v1` contains, you have broken every holder of one.
  Changing the shape means minting `distribution-snapshot/v2` and **keeping a v1
  reader.**
- **New code reads all historical versions.** The current engine must load every
  `/vN` it has ever written. Readers are append-only; you add `v2` support, you
  never remove `v1` support within a major.
- **New fields are additive and optional.** Adding an optional field to a `/v1`
  artifact that old readers safely ignore is allowed and preferred over a version
  bump. Removing or repurposing a field is not.

**New in Sprint G (2026-07-03):** FK-aware subsetting (`decoy_engine.subset`)
writes a `subset-manifest.json` evidence artifact tagged `subset-manifest/v1`
(`SubsetManifest.manifest_version`). It is counts-and-identifiers-only by
design (no raw key value, no raw filter-predicate literal), so it carries no
re-identification risk on its own, but the same rule applies: a shape change
mints `subset-manifest/v2` with a kept `v1` reader. The `subset:` block added
to `PipelineConfig` (`config/_subset.py`) is additive and optional (`None` by
default, unchanged behavior for every existing config, except that a run now
refuses a config that sets it: see the SUB-STOP correction in section 1); it is part of the
§3.4 config contract like any other optional block.

### 3.2 The vault (the catastrophic one)

`decoy-vault/v3` + `vault-key/v2` back re-identification. If a new engine version
cannot read an old vault, **users can never unmask the data they already
masked.** That is unrecoverable, not inconvenient.

**Rule:** the vault format is **forever-readable.** Treat it as the most
conservative format we own. A vault change is a new version *plus* a permanent
reader for every prior version, reviewed by the PO. There is no "pre-GA hard
delete" exception for the vault once a real vault exists in the wild.

**Pre-GA hard cutover to v2 (F13, 2026-06-26):** `decoy-vault/v1` was replaced
by `decoy-vault/v2` without a v1 reader. This is legal only pre-GA because no
vaults exist in the wild. The forever-readable rule begins at the first
in-the-wild vault. From that point forward, a v2 reader is
permanent and any future format bump must add a v3 alongside a kept v2 reader.

**Format bump to v3 (F09 E1, decided 2026-11-18):** `decoy-vault/v3` (libsodium
secretstream, an authenticated header, a key per vault) is the current format and the only one
written. `decoy-vault/v2` (Fernet) stays readable: `vault/_v2_reader.py` is the read-only v2 reader,
and `_reader._open_vault` picks v2 or v3 from the magic bytes in one place. A v2 file opens under the
same 32-byte key as before and is never adopted as a current vault (`reads_as_own` needs v3).
`decoy-vault/v1` was already unsupported before this change and stays refused with
`vault_format_unsupported`. Both the v2 reader and the v3 reader, `vault-key/v1` and `vault-key/v2`
(`VAULT_KEY_LABEL`) and the key check label are permanent. `VaultWriter` takes a `PreparedSecret` or
the older `bytes` mask key (`VaultWriter(prepared_or_key, *, file_access=None)`); both go through the
same preparation and give the same vault, and the writer owns a clone, closed by `close()`. The
`bytes` form is the frozen call and has no removal date.

**GA-flip checklist (vault key floor, 2026-11-12).** The section 3.2 forever-readable freeze takes effect
at the first real vault, in any format, which after slice 0 can only be written under a secret of at
least 32 bytes; from that vault on, the v3 reader, the v2 reader (kept, read-only), the 32-byte vault key
length and the vault key labels are permanent, per this contract's own pre-GA to GA rule (section 1).
Before that vault, narrowing which keys open a v2 file was a legal pre-GA hard delete: seed-keyed
vaults stopped opening and are regenerated.

### 3.3 The determinism guarantee (the silent one)

Backed by `docs/determinism.md`, the `determinism/` module, the
`validation/post/_checks/_determinism_sample.py` post-check, and the golden
tests that compare against stored values: `tests/unit/determinism/test_derive_vectors.py`
(reference vectors), `tests/unit/determinism/test_hkdf.py` and
`tests/native/test_draw_site_providers_golden.py` (a digest per draw-site provider), with
`tests/native/test_determinism_goldens.py` checking that the shipped engine's output equals those
providers for the sites it lists (byte for byte, `mask.fpe` by key). The other provider sites are
pinned only at the provider (`RGF1-KL-2` in `docs/frozen-surfaces.md`).
`tests/integration/golden/test_determinism_invariants.py` compares two runs of the current code,
so it catches nondeterminism, not a changed derivation. The files under
`tests/snapshots/golden/mask_faker_seeded`, `mask_hash_only` and `mask_redact`
have had no reader since the V1 graph runner was deleted; they are known limit
`RGF1-KL-2` in [frozen surfaces](frozen-surfaces.md).

The guarantee: **same input + same seed → byte-identical output, forever, within
a major version.** It starts with 1.0 (decided 2026-12-26). Before that it holds within one release,
and the changelog names each change of masked values. A user who masked with one version and later masks *new rows*
with an update — expecting the new rows to join to the old output (same person →
same pseudonym across runs) — is relying on the derivation (HKDF-SHA256 `derive`,
FPE keying, Faker seeding) being unchanged. Change any of it and you break that
user with **zero error message.**

**Derivation labels (frozen).** These tags are inputs to a key, a digest or a seed. Changing one changes
output bytes or a stored digest with no error, so each is part of the determinism guarantee. The list equals
`decoy_engine.contracts.stability.DERIVATION_LABELS`, and the census fails on a tag that is neither here, in
3.1, a declared-casting format id (`docs/declared-casting.md`) nor internal. The 14 declared-casting ids (`string/exact/v1`,
`cobol/comp-3/v1` and the rest) name a format a user declares in config; the F06 parse and output registries own them.
`fpe-key/v1` is a retired label: no live code uses it, and `ff1-key/v1` replaced it. `ff1-key/v1` is the one label that 3.1 lists too. `vault-key/v1` (`derive(mask_key, "vault", b"vault-key/v1")`) is also a derivation label, but only 3.1 lists it, so it is not in the block below.

```
canary-span-normalization/v1           decoy-engine/determinism/v1
decoy-engine/keyprovider/v1            decoy-engine/protected-quarantine/v1   decoy-probe/v1
decoy-publication-result/v1            decoy-resume-key-check/v1     decoy-vault-key-check/v1
decoy.shuffle.unkeyed/v1               fpe-sub-floor-synthetic/v1    joint_mask/gen_row/v1
joint_mask/keyed_row/v1                joint_mask/null_fallback/v1   name_email/v1
pinned-plan-fingerprint/v1             tokenize-key/v1               decoy-engine/positional-prf/v1
decoy-engine/strategy-root/v1
mask-strategy/passthrough/v1   mask-strategy/redact/v1   mask-strategy/truncate/v1
mask-strategy/faker/v1   mask-strategy/hash/v1   mask-strategy/bucketize/v1
mask-strategy/top_code/v1   mask-strategy/shuffle/v1   mask-strategy/categorical/v1
mask-strategy/date_shift/v1   mask-strategy/formula/v1   mask-strategy/fpe/v1
mask-strategy/text_redact/v1   mask-strategy/text_mask/v1   mask-strategy/nested/v1
mask-strategy/joint_mask/v1   mask-strategy/geo_generalize/v1   mask-strategy/code_set/v1
mask-strategy/derived/v1   mask-strategy/bucket_perturb/v1   mask-strategy/derived_aggregate/v1
mask-strategy/grouped_series/v1   mask-strategy/windowed_date/v1   mask-strategy/group_key/v1
mask-strategy/tokenize/v1   mask-strategy/composite/v1   mask-strategy/group/v1
code_set/keyed-access/v1   faker/pool-build/v1   faker/one-to-one-order/v1
grouped_series/no-group/v1
```

**Rules:**

- The derivation path (`determinism/_derive.py` and everything it feeds) is
  frozen within a major. A change to it is a major bump, even if the public API
  is untouched.
- **A changed golden baseline in CI is the alarm.** If a committed snapshot
  changes, that is the signal that you altered a user-visible guarantee. Golden
  baselines are updated only as a conscious, reviewed, version-gated act — never
  as a "tests went red so I refreshed them" reflex.

**Current state (v6, 2026-06-26, pre-GA):** `SEED_PROTOCOL_VERSION` was bumped
from 5 to 6 by the F2/F3 generation-determinism rewrite (see `CHANGELOG.md`
and `docs/determinism.md`). Both masked output and synthetic-generation output
shifted. This is a pre-GA hard cutover; no vaults exist in the wild. The
`SEED_PROTOCOL_VERSION` byte is now mixed into the generation-path HMAC as well
as the mask-path envelope, so it is the single compatibility knob across both
roots. CONSEQUENCE for future maintainers: any future `SEED_PROTOCOL_VERSION`
bump re-keys synthetic-generation output too, even a bump made for a mask-only
reason. There is no longer a "mask-only" envelope change; budget for the
generation shift (and a corpus re-baseline) whenever you bump the version.
A v5 vault over a synthetic column cannot be unmasked under v6.

The vault format is now `decoy-vault/v3` (F09 E1); `decoy-vault/v2` (F13, 2026-06-26) is read-only
and kept. Both files stamp `SEED_PROTOCOL_VERSION` in an unencrypted header; `load_vault` reads that
header before any decryption attempt and raises a typed
`VaultError(code="vault_protocol_version_mismatch")` on a mismatch, distinct
from the wrong-seed `vault_key_mismatch`. Cross-version unmask is not supported
and was not supported before F13; F13 makes the failure diagnosable rather than
opaque.

**Current state (column identity, 2026-11-08, pre-GA):** the generation column
root now mixes the column identity (table name plus column name) with the
strategy fingerprint, so columns with identical settings no longer draw the same
stream. Generated output changes for existing seeds and keys, and renaming a
column or moving it to another table re-keys it. `SEED_PROTOCOL_VERSION` is
deliberately NOT bumped: it is shared with the mask path, so a bump would re-key
all mask output for a generation-only change. Pinned plans are guarded by the
engine version recorded in their `runtime_identity`, so a plan pinned before this
change is refused by a newer engine instead of silently regenerating differently.

**Current state (v7, 2026-09-11, pre-GA):** `SEED_PROTOCOL_VERSION` moved 6 -> 7
(Task 5.2, DE-01 resolution): the `fpe` strategy's cipher, and the `fpe`-branch
text-mask spans (ZIP, SSN, phone, PAN), now run NIST SP 800-38G FF1 (AES-256)
in place of the retired 8-round HMAC-SHA256 Feistel construction. Every
deterministic mask output changes, not only `fpe` columns (same
cross-both-roots consequence the v6 paragraph above describes). The fpe key
derivation label moves from the retired `fpe-key/v1` to `ff1-key/v1` (domain
separation: no v6 key material is ever reachable under FF1). The fpe tweak is
no longer a raw UTF-8 identity string; it is the framed wire format
`build_ff1_tweak` builds (version byte, scope byte, big-endian UTF-8-length
field, identity bytes -- see `docs/native/crypto-testing-reference.md` §3.2).
See `docs/security/de-01-ff1-adoption.md` for the conformance claim, key/tweak
model, and documented leakage. The mutation grading of the FF1 primitive
(the crypto crown jewel) is in `docs/quality/tq-coverage-audit.md`; the ledger text is behind
the history tag. A v6 vault cannot be unmasked under v7.

**Text normalization is pinned to one Unicode version (2026-12-12).** Before hashing,
text is normalized with Unicode NFC. The compiled companion (Rust) carries Unicode 17.0.0
tables, and the Python path normalizes with `unicodedata2==17.0.1`, which carries the same
data, instead of the interpreter's own `unicodedata`. Both paths derive the same token for
every text value. This is not a derivation change (`derive` is unchanged), so it is not
gated by `SEED_PROTOCOL_VERSION`. Output changes only for text with a character assigned
after the interpreter's own Unicode version (13.0 on Python 3.10, 14.0 on 3.11, 15.0 on
3.12): data masked on a Python-only install before this change is re-keyed for such text.

The sequential FK route (`run_sequential`, the bounded route for relationship-bearing
jobs) also hashes on the companion when it is installed. It uses the same kernel as the
out-of-core route, so the same admitted input types (utf8, large_utf8, bool, the eight
integer widths) and the same accepted Unicode nuance above apply, and its output is
byte-identical to the Python handler otherwise. Admission sits behind the existing ingest
guards. An integer hash column that holds a null is hashed, not rejected: the token is
keyed on the exact integer, so it matches the other routes. `null_bearing_int_unsupported`
covers only `categorical`, for parent and payload columns alike. A matched child key
inherits the parent's masked value and never calls the kernel. REMAP orphan keys are minted
on the companion only when their parent column ran there, and each orphan batch is admitted
on its own inferred type; so the parent-key derivation is single-normalization, while a native
parent's orphan batches may split between the companion and Python (a batch that declines).
Any such split stays within the accepted native-vs-Python NFC envelope and ties no referential
constraint, because orphan keys reference no parent row. `ExecutionResult.quality_metrics["sequential_hash"]` records the backend
per column (`scalar`, `fk_inherited`, `fk_remap`) with a value-free reason when a column
stays on Python. A native fault aborts the run and is never retried in Python; whether the
tables written before it are discarded depends on the sink (a `TransactionalSink` aborts, a
plain callable has already delivered them).

The same native `hash` covers every acyclic FK shape the sequential route masks: a multi-hop
chain, a diamond, a child with several parents (first declared parent wins, unchanged),
self-reference, a junction table, and a single-level composite key. A column that is both a
child and a parent key (a chain's middle column) mints its orphan keys on the companion
without ever being rehashed as a matched child. A composite tuple is built from per-member
tokens, so a tuple that mixes an admitted member with a declined one (for example a string and a
decimal) is native for the first and Python for the second. A composite foreign key that is
itself the parent of another composite key (`A.(k,j) -> B.(k,j) -> C.(k,j)`) runs as before
while every key matches: the tuples inherit the root's tokens. A genuine orphan on a `remap`
hop of that chain cannot be re-derived on the sequential route, so the run stops with
`sequential_composite_fk_chain_unsupported`, naming the tables and columns involved (the
full-frame route keeps its raw `orphan_remap_parent_missing`). The other orphan policies still
run on that shape. Follow-up: REMAP through a composite chain needs a scalar seed per composite
member, which the planner does not compile today.

`fpe` payload columns also mask on the companion on the sequential route (slice D2c-i),
through the same compiled kernel the chunked route uses. Unlike hash, FPE does NOT NFC-normalize,
so its native output is byte-identical to the Python handler with NO Unicode-version nuance. A
string or fixed-width integer `fpe` FK key also runs on the companion: the parent derives once,
matched children inherit its tokens, and REMAP orphans are minted by the parent's kernel call.
Admission is configuration-aware: a column with a non-`string` Arrow type (an integer key
excepted), no namespace or an invalid charset declines to the Python handler (which raises its
usual coded error). A `checksum` scheme (luhn, npi, ean13, gtin, isbn13, vin) runs native on a
payload column whose charset is inside the scheme's ASCII alphabet (digits, and for vin ASCII
letters and digits); a wider charset, `iban` or an unknown scheme declines. A checksum FK key
declines too, and its REMAP orphans stay on Python
(`fpe_remap_parent_stays_python:<parent column>`). A per-cell encryption error (out-of-charset,
sub-minimum domain, over-length, a bad check digit) fails the run closed before any value is
written, so the table publishes nothing. The handler's residual-risk warnings
(`fpe_partial_plaintext_disclosure`,
`fpe_join_group_active`) still emit on the native path. `quality_metrics["sequential_fpe"]`
records the backend per column.

The same nuance applies to deterministic `categorical`: the keyed index derives
from the NFC-normalized source value, so for source text with a codepoint newer
than the running Python's Unicode version the companion and Python paths can
select different categories. The companion selection is canonical, and the
out-of-core route only runs a string source on the companion (documented in
`docs/strategies.md`, categorical). Deterministic `categorical` payload columns also
mask on the companion on the sequential route (slice D2c-ii), through the same
compiled index kernel, carrying this same accepted NFC nuance; a non-deterministic /
non-namespaced / non-string-category / non-string-source / unbuildable-CDF column
declines to Python, and a `categorical` FK key column stays Python (native REMAP is
hash-only). `quality_metrics["sequential_categorical"]` records the backend per column;
the SEQ disposition is now emitted per registered strategy (`sequential_hash`,
`sequential_fpe`, `sequential_categorical`), each key present only when that strategy
recorded a decision.

`bucket_perturb` carries the same nuance: the within-bucket offset derives from the
NFC-normalized source value, so a `date_format` with a Unicode literal suffix holding
a codepoint newer than the running Python's Unicode version can land on a different
day on the companion and Python paths. The companion result is canonical; ASCII
formats are identical (documented in `docs/strategies.md`, bucket_perturb).

`derived` and `formula` share one missing-cell rule with the masking kernels from 2026-11-13
(slice DUP-DEFECTS E2): `None`, any float NaN, `Decimal('NaN')`, `pd.NaT`,
`numpy.datetime64('NaT')` and `pd.NA` are missing; the strings `"NaT"` and `""` are values.
Before, `derived` and `formula` counted only `None` and float NaN. This is a one-time pre-GA
output break, with no shim and no flag, for rows where a referenced cell is `Decimal('NaN')`, a
numpy NaN scalar, `NaT` or `pd.NA`: `explicit_null` now writes a null where the expression ran,
`sentinel` and `default` now substitute for those cells (an expression that then fails the row
reports today's value-free text), and `formula` substitutes `""` and counts it. Rows without such
a reference are unchanged. No `SEED_PROTOCOL_VERSION` change.

**2026-11-13, generate `formula` types (pre-GA break).** A generate `formula` now reads a plain
`sequence`, an int or float `faker` column and a numeric column with nulls as numbers, not as
cell text. Output of such a formula changes (`a * 2` was `'11'`, is `2`), a column a formula
reads keeps its numeric Parquet type unless another reader needs it as text, and a formula that
raises fails the run instead of writing nulls. No seed draw moves and
`SEED_PROTOCOL_VERSION` is unchanged. The record of the refreeze, with the before and after digests and the fixture changes, is `docs/records/2026-11-13-formula-typing-refreeze.md` at the tag `docs-history-2026-12`.

**2026-11-14, joint_mask streams and composite seeds (pre-GA break).** The null-key fallback of
`joint_mask` mask mode and all of `joint_mask` gen mode seed NumPy from
`derive(job_seed, namespace, source)` instead of `job_seed[:8]`. The source is
`b"joint_mask/null_fallback/v1"` or `b"joint_mask/gen_row/v1"` followed by the length-prefixed
(4-byte big-endian) UTF-8 table name, reference name and `\x1f`-joined target columns, so every
group draws its own stream. Output changes for rows with a null `key_by` and for every row of a
`mode: gen` group; rows with a non-null `key_by` use the unchanged keyed path and are byte-identical.
No shim and no flag. Composite specs resolve one seed per call (`resolve_generation_seed`): a seeded spec,
including the deterministic composite masking path with a 32-byte mask key, produces the same bytes
as before, and only a spec with no seed changes (since 2026-12-14 it is the job's default seed, zero; see the S1 entry below). `SEED_PROTOCOL_VERSION` is unchanged: no `derive` input layout changes, only two new sources.

**2026-11-14, one canonical JSON owner (pre-GA break, DUP-FREEZE E1).** Every digest, HMAC
and signature input is now built by `decoy_engine._canonical.canonical_json_bytes`: sorted keys,
compact separators, UTF-8 text written as-is, NaN and Infinity refused. The same module holds the
one frozen seed form, `seed_fingerprint_bytes` (ASCII-escaped, byte-for-byte what
`strategy_config_fingerprint` and the pool `_config_hash` wrote before), named under
`SEED_PROTOCOL_VERSION`. No seed, pool seed or generated output byte moves, and no record id or
CLI evidence manifest hash moves. Some digests change, with no shim and no flag.
`pipeline_config_hash`, the phase envelope bytes, the pinned-plan fingerprint, the model pack
signature scope, `profile_hash`, `PinnedEnvelope.digest` and the reproducibility `config_digest`
move only for content that holds non-ASCII text; the physical-input identity hash and the subset
request fingerprint move for every config (they used default separators and a `repr` fallback).
A pinned plan or resume fingerprint made before the change
refuses with its existing digest-mismatch code and is rebuilt; a model pack signed over non-ASCII
manifest text is signed again. Plan compile now refuses a config value JSON cannot hold (a YAML date or
timestamp, NaN, Infinity, an unpaired surrogate) with the new reason `config_value_not_json`;
quote the value as a string. `subset_request_from_config` refuses NaN, Infinity and an unpaired
surrogate the same way, but keeps a naive timestamp literal, the only spelling a zone-less
timestamp column accepts; the subset request fingerprint writes it as tagged wall-clock text.
No `SEED_PROTOCOL_VERSION` change.

**2026-11-20, windowed_date offsets (pre-GA break, GEN-WINDOWED-BATCH S2).** `windowed_date`
(mask and generate) now draws each row's offset from the pool sampler's index kernel, in one
batch per column, instead of a numpy Generator built per row. For global row number `r` and draw
`k` the offset is `min_days + derive_index(seed, namespace, int(2 * r + k), pool_size=span + 1)`
(`k = 0`; `early` and `late` also draw `k = 1` and take the minimum or maximum). The draw index
is part of the source, not of the namespace. Output dates change for the same seed, with no shim
and no flag: regenerate stored `windowed_date` output. The window, null-anchor, determinism and
partitioning guarantees are unchanged. Global row numbers must now be below `2**62` (before:
below `2**64`); a negative or larger row number raises `windowed_date_row_number_out_of_range`.
A window with `min_days` or `max_days` past the day-bound limit (see the 2026-12-25 day-bounds paragraph) is refused at parse with
`plan/windowed_date_window_out_of_range`.
The draw-site entry `mask.windowed_date` moves to family `source_keyed_hmac` and the catalogue
pin, provider golden and `TestWindowedDateGolden` are re-baselined with it.
`SEED_PROTOCOL_VERSION` stays 7: a bump would rekey every keyed column and vault before GA, and
only this site moves.

**2026-12-03, mask formula draws are keyed (pre-GA break, EXPR-ENGINE P1).** A mask `formula`
that names a draw function (`randint`, `choice`, `random` or `gauss`) now seeds each row from
`derive(mask_key, "formula/" + identity, r.to_bytes(8, "big"))`, where `r` is the global row
number and the identity names the table and column. Before, one `random.Random` per column was
seeded from the column name and formula text and used in row order. The output of every drawing
formula changes, with no shim and no flag, and such a job now needs a mask secret. A formula with
no draw function does not change. A nested child formula keys on its JSON leaf position instead
of the row number, so its draws move when earlier leaves change or a `when:` gate selects
different outer rows. `SEED_PROTOCOL_VERSION` stays 7. The draw-site entry `mask.formula` moves
to `entropy_root` `mask_key`, identity `row_index`, partitionable, and the catalogue pin and
provider golden are re-baselined with it.

**Faker pin and output lock (FAKER-MIGRATE, decided 2026-11-18).** The Faker version is exact-pinned and
is part of the determinism guarantee. `scripts/faker-determinism/output_lock.json` records the provider output of the
pinned version for every locale. The rules for a Faker bump in a 1.x release:

- The freeze covers the default install. The `mimesis` extra rebinds five providers and is outside the freeze.
- A lock diff may carry added providers, added locales, newly reproducible pairs and pairs that are no longer
  calendar-dependent. A changed digest, a removed provider, locale or keyword argument, or a pair that becomes
  unstable or calendar-dependent is a major change.
- Linux is blocking now. A Windows-only difference is fixed in the engine, not excluded from the lock.
- After 1.0, the pin moves only with a rewritten lock, the DP certified rows and a changelog fragment that names the diff.

### 3.4 The public API + CLI contract

- **Pass-through text width (O3, 2026-11):** a pass-through `large_string` column leaves
  every route as `string` when its values fit 32-bit offsets, and as `large_string` after
  one value that cannot fit. Each batch is judged from its own offsets: a batch whose total
  exceeds the limit is split at row boundaries into ordered `string` slices, and the source is
  never pre-scanned or reread. A value that cannot fit promotes the column to `large_string`
  for the rest of the run: the CSV writer keeps the value, and resident output widens its
  earlier chunks. Parquet cannot store a single value of 2 GiB or more on any head: the raw
  writer raises `ArrowInvalid` and a strict file-access write raises `FileAccessReadError`.
  O3 adds no earlier refusal. A sink whose writer schema is fixed before the first batch
  keeps the source `large_string` field, byte-equal to the previous release: the out-of-core
  sink, the streamed `run_auto_chunk` sink and any `TransactionalSink`. Narrowing to `string`
  applies to resident results, `run_mask_chunked` chunks, whole-frame output and CSV.

- **Python:** the symbols re-exported from `decoy_engine/__init__.py` and
  `decoy_engine/sdk.py`, with their signatures and output-affecting defaults.
  As of 2026-09-30 this includes `read_fixed_width` and `FixedWidthParseError`
  (A5a): a `format: fixed_width` `FileSource` can now be read through these
  names instead of importing the private `decoy_engine.profile._fixed_width_reader`
  module, which the additive-only rule in §4.1 does not cover.
  It also includes the experimental source-read conversions `arrow_to_frame`, `arrow_to_series`,
  `arrow_to_frame_pair` and `widened_columns` (SOURCE-READ-BOUNDARY S1b-1 and S1b-2, pre-release, not frozen): one Arrow-to-pandas
  conversion that calls a required `on_unrepresentable(column)` callback, which must raise, for a
  column pandas cannot hold, instead of leaking pandas' value-quoting error. With `widen=True`
  (read-only callers) a failing `date32`, `date64` or nanosecond `time64` column converts to
  `datetime64[ms]` or `timedelta64[ns]`, and `widened_columns(frame)` names its Arrow type.
  A widenable column whose own conversion fails with a memory error raises that value-free memory
  error and is not widened.
  For a dictionary column with unsigned 64-bit indices, `types_mapper` must return `None` or a `pd.ArrowDtype`; any other dtype raises `TypeError`.
  The public chunked entry points `run_mask_chunked` and `run_mask_pipeline_chunked` raise the same
  coded `ExecutionError` for such a column (`runtime/source_column_unrepresentable` from the
  first-chunk profile read, `full_frame_value_unrepresentable` from a later chunk) where a raw
  `ArrowInvalid`, `ArrowTypeError` or `ValueError` used to escape. Catch `ExecutionError` and read
  `.code`.
  It also includes `generated_table_to_pandas(table)` (2026-11-08): converts a generated
  Arrow table to pandas with every integer column kept as a pandas nullable integer, so
  output written from the frame prints `1` where a plain `to_pandas()` prints `1.0`.
  From 2026-12-22 (EXACT-READ E0) it delegates to the new experimental `table_to_pandas_exact(table)`,
  which drops a stored pandas index for a fresh unnamed `RangeIndex`, labels columns with the stored
  text display labels (the field name otherwise), keeps the pandas dtypes the footer describes, and
  refuses an unusable footer, repeated field names or repeated labels with the coded
  `source_column_unrepresentable` error. Only an integer column with nulls that `to_pandas()` would
  widen to float64 changes: it becomes a matching-width nullable integer. A null-free integer
  column with no footer dtype is NumPy (it was a nullable integer before).
  It also includes `decoy_engine.profile.profile_relationships_from_config(relationships_config)
  -> tuple[Relationship, ...]` (CLI-QA1 E-b): the config's `relationships:` block as one
  `Relationship` per child, skipping malformed entries; an unequal composite column count, or an
  empty column list, raises `ValueError`. It replaces the private `_build_relationships`.
  It also includes 30 names the root now exports (24zj W0a and W0e, 2026-11-30 and 2026-12-01; additive, §4.1): `PipelineConfigError`,
  `FixedWidthLayout`, `GenerateColumnConfig`, `CustomDetectorSpec`, `FixedWidthWriteError`, `TokenVaultWriter`,
  `FileAccess`, `FileAccessDenied`, `FileAccessUnavailable`, `FileHandle`, `FileRequest`, `FileRole`, `OutputDir`, `OutputTxn`, `PlanCompileError`, `ColumnSeed`,
  `Plan`, `PlanCompileResult`, `SeedEnvelope`, `DpVerification`, `GenerationPlan`, `PinnedSnapshot`,
  `PinnedStatisticalSpec`, `LazySource`, `Profile`, `PublicationState`, `ConfigRef`, `Links`, `NativeRoute` and
  `TableDelivery`. Each is the object its owning package already exports, so `isinstance` and `except` give the same
  answer on either path.
  It also includes `decoy_engine.plan.NO_SOURCES` (SIGNATURE-SENTRY, 2026-11): the value a caller passes
  as the required `sources` argument of `compile_plan` when it holds no tables. `decoy_engine.plan.SourceFacts`,
  the type of that argument, is experimental (3.6) while COLUMN-SHAPE still moves its fields.
  The signatures of every frozen and experimental name are checked against the last release tag by the
  signature sentry (`tests/sentry/release/test_public_signatures.py`). A break needs one `Breaking:`
  line in a `changelog.d` fragment that names the object and, for a parameter, the parameter, both in backticks.
  It also includes `read_csv_source`, `CsvDialect` and `resolve_csv_dialect`
  (CLI-DIALECT, 2026-11): `read_csv_source(path, dialect, *, table, dtype=None,
  nrows=None, chunksize=None, file_access=None, field_key="source.path",
  columns=None, compression="infer", exact_text=False, column_types=None)` reads
  a CSV source under its declared dialect. `compression` is pandas' argument; the default infers
  it from the declared file name. `columns` is a list of names, or a number `n` for the first n
  columns. `exact_text` reads every cell as the text it is, `NA` and an empty field too; an empty field
  of a column in `CsvDialect.lexeme_columns` is an empty cell. `column_types`
  (2026-12-28), for a whole read with `dtype=None`, maps a column to `str` (it stays text) or
  `datetime.date` (it becomes dates by the rule of pandas' `parse_dates`); a name the file lacks
  is a `ValueError`, and a repeated name means its first column (the others are text).
  `read_csv_bytes` takes `dtype`, `exact_text` and `column_types` with the same result; without
  one, every cell is exact text. `dtype=str` with the default dialect
  equals `pd.read_csv(path, dtype=str)` when every record has as many fields as the header.
  With `dtype=None` a column that holds a number with an exponent of ten or more digits
  is text (2026-12-27); every other column that has no declared type has the type and the
  values of `pd.read_csv(path)`. A column with a declared `logical_type` is read as exact text
  (see the entry on words for no value in declared columns). With a header, each value stands under the name
  at its position and no field becomes a row label (2026-12-28, a pre-GA break). Extra fields at the
  end of a record that are all empty (nothing between the delimiters, or `""`; a blank is a value) are
  dropped; a record with an extra field that holds something is refused before its values are
  returned. A record with fewer fields than the header is refused too; a blank line is no record
  (CSV-SHORT, 2027-01-01). The text names the record, its first line and
  both counts: the exact number of fields, or `at least N` when a quoted field of the record is
  still open where the refusal falls. A bounded read (`nrows`), a head sample of a scan and a profile sample
  are checked for the records they return. The cloud CSV readers and `read_csv_bytes` follow the
  same rule. A CSV `lookup` file with such a record is refused at compile with
  `plan/lookup_file_unreadable`, without the counts. The headerless read and `iter_csv_chunks` drop
  nothing: they refuse a record with an empty extra field too. A run refuses before it publishes
  through a `TransactionalSink`; a plain callable sink keeps the tables it got before the refusal,
  as for every late failure. A headerless file is width-checked and
  a refusal is `PipelineValidationError` with `source_file.column_count_mismatch`,
  `source_file.nul_byte` or `source_file.lone_cr`; the message is
  `<code>: source <table> <detail>` and holds no value, path or file name. New
  parameters are keyword-only and additive. `CsvDialect` and `resolve_csv_dialect`
  refuse an incoherent dialect, or a `column_names` that is not a list or tuple of
  strings, with `ConfigError` whose fixed text never echoes a submitted value.
  A csv `FileSource` must set `has_header`. With `has_header: false` it names its
  columns inline (`column_names`) or in `column_names_file`, never both: a
  one-record UTF-8 header file of at most 1 MiB, read with the source's delimiter
  and quoting, BOM and blank lines skipped, names kept unstripped, under the bound
  file-access policy. A file that is missing, unreadable or not a regular file,
  not UTF-8, empty, over 1 MiB, holds a NUL byte or a lone CR, has more than one
  record, or a blank or duplicate name is refused with
  `source_file.column_names_file_invalid` and a fixed phrase that names no value.
  `resolve_csv_dialect(descriptor, *, table="source", file_access=None)` requires
  `has_header` in the descriptor and raises `ConfigError` before any IO without it.
  `nrows=0` returns the empty frame with the declared columns. The keyword-only
  `columns` (SCAN-MULTI S1b) parses only the named columns and returns every frame
  or chunk with exactly them in the order given; a headerless file maps the names
  onto `column_names`; an unknown or repeated name is a `ValueError` that quotes
  no name.
  It also includes `scan_sources(sources, *, tables=None, sample_rows=10_000, strategy="head",
  file_access=None)`, `ScanSet`, `TableScan`, `ScanSetCore` and `scan_set_to_dict(scan, *, detail)`
  (SCAN-MULTI S1a, 2026-11): new keyword-only parameters are additive; errors name the table and
  the cause's class only. SCAN-MULTI S1b adds the keyword-only `relationships`, `integrity` and
  `spill_dir`, and `RelationshipFacts` and `ChildFacts` (counts only, in `ScanSet.relationships`
  and the `relationships` member of `scan-set/v1`).
  It also includes `parse_pipeline_config`, `ConfigProblem` and `ConfigRuleError`
  (VALUE-FREE-ERRORS, 2026-11; since 24zj W6 `ConfigRuleError` is imported from `decoy_engine.errors`, not the root): `parse_pipeline_config(raw)` raises
  `PipelineConfigError` whose `problems` are `ConfigProblem(code, location, text)`
  with config names kept and submitted values dropped. `PipelineConfigError` no
  longer sets `__cause__`; its `validation_error=` argument is removed. A
  validator's message is shown only when it is a `ConfigRuleError`.
  It also includes `run_mask_chunked` (2026-10-01): the chunked
  dispatcher as a public entry point. Its signature is
  `run_mask_chunked(config, chunks, *, table, engine_version, registry=None,
  adapter=None, vault_writer=None, chunk_result_sink=None, key_provider=None,
  base_row_offset=0, native_threads=None, route_evidence_sink=None,
  pool_cache=None, file_access=None, sources=None)`: `config` and `chunks` are positional-or-keyword, everything
  after the `*` is keyword-only, and new parameters are additive. `sources` (COLUMN-SHAPE-RULE E6,
  2026-11-30) is an additive keyword: a `SourceFacts` with the caller's schemas for the config's
  other tables and for the masked table when `chunks` is empty. `None` is `NO_SOURCES`, as before,
  and a first chunk's schema outranks the caller's schema for the masked table. Its pinned
  guarantees are value equality with `run_mask_pipeline_chunked` (stated
  exceptions: on the stock-adapter path, a passthrough column no `when:` predicate,
  sibling-reading strategy or composite generator reads or writes is the source
  column itself and never goes through pandas. The oracle also writes an untouched column from the
  source, so a nullable integer above 2^53 or a `timestamp[ns]` of `-2**63` is exact on both
  entries. A value pandas refuses to convert, such as a `time64[ns]` with nanoseconds or a `date32`
  outside pandas' range, raises on the oracle and comes back exact here; a read passthrough
  column that pandas refuses raises `chunked_passthrough_value_unrepresentable`. An adapter that
  is not exactly `PandasExecutionAdapter`, a subclass included, runs the oracle leg and carries
  nothing (`reroute_reason="adapter_requested"` when the table would otherwise run natively;
  an earlier reason such as `when_predicate_not_native:<col>` wins otherwise). The oracle types each chunk on its own,
  so an all-null masked chunk can be `null` there), one output type per column per call (`string` for hash, truncate,
  string-redact and native-admissible deterministic categorical columns, the source type for passthrough, except
  that a pass-through `large_string` column is `string` while its values fit 32-bit offsets; see
  "Pass-through text width" in §3.4), no pandas
  metadata on yielded chunks, and identical validation on both routes. A column
  that is `null`-typed in the first chunk and typed in a later one raises
  `chunked_leading_null_type` on both routes. Its error codes are
  `invalid_native_threads`, `native_chunk_schema_drift`, `chunked_schema_mismatch`,
  `chunked_leading_null_type`, `chunked_passthrough_value_unrepresentable` and
  `chunked_route_evidence_inconsistent`; each chunk's
  `quality_metrics["chunked_route"]` carries `pandas_read_passthrough`. Under the
  `warn` unconfigured-column policy (the pre-GA default) source columns the config
  does not cover run on the native route and come back as the source column, with the
  oracle route's one `undeclared_output_columns` warning per chunk; under `error` the
  table keeps the oracle route and raises. The reroute reason
  `unconfigured_set_mismatch:<oracle set>:<native set>` is a defensive cross-check
  between the two definitions of "unconfigured".
  Non-deterministic categorical became seeded on 2026-10-04 (slice C1b-i), a determinism-contract
  change on the whole-frame path: the draw for the non-null row at ordinal `g` is
  `derive_index(mask_key, namespace, encode_int(g), ...)`, where `g` is the ordinal within the
  frame the handler receives (the physical row for a plain table, the match ordinal under
  `when:`, the synthetic-frame ordinal under FK orphan remapping). The same job seed and input
  now give the same output; before, two runs differed. The draw ignores the source value, so
  it does not preserve joins, and a namespace is now required (`categorical_requires_namespace`).
  No routing outcome changed: multi-table split, out-of-core and the native and chunked routes
  still decline it.
  Non-deterministic `reuse` Faker became position-keyed on 2026-10-05 (slice C5b-i), a
  determinism-contract change on the whole-frame path and a one-time pre-GA output break for every
  such column. The draw for the non-null row at ordinal `g` is
  `pool.values[derive_index(job_seed, selection_namespace, encode_int(g), pool.size)]`, with `g`
  the ordinal within the frame the handler receives (same rule as categorical) and
  `selection_namespace` the configured namespace, else `faker-nd/{len(table)}:{table}/{len(column)}:{column}`
  (a nested child uses the outer column; `None` and `""` both mean "not configured"). The key is
  `job_seed`. Pool identity and contents are unchanged. Columns without a namespace used to share a
  stream and now differ. Non-deterministic `unique`, `match_source_cardinality` and
  `scale_source_cardinality`, deterministic Faker, and generation are unchanged. No routing outcome
  changed.
  Deterministic categorical joined the native chunked route on 2026-10-04 (slice C1).
  A native-admissible column (deterministic or `allow_collisions`, namespaced, all-string
  categories, buildable CDF, `string` source) is masked by the compiled index kernel and its
  chunked output type is pinned to `string` on both chunked legs; before, the oracle gave
  `null` for an all-null chunk and `double` for an empty one. This is a new route-dependent
  output-type case under ROUTE-OUTPUT-CONTRACT: the full-frame and unified-slice routes still
  resolve the type at assembly, so an all-null categorical column is `null` there and `string`
  on the chunked route, and a split multi-table job can carry both shapes. Masked values are
  unchanged on every route. A categorical column the native operator cannot run (numeric
  categories, a non-`string` source, unbuildable weights) keeps its oracle values and
  types. A non-deterministic categorical column runs on the native chunked route (slice C1b-ii)
  when its config is complete before any chunk: a namespace, explicit all-`string` categories
  without `from_profile`, and weights the CDF can build. Its draw is keyed by global row
  position (`base_row_offset` plus the local index, as a `uint64`), so native chunked output
  equals the oracle chunked route and the whole-frame run for any chunk size. Any other
  non-deterministic categorical column fails chunked preflight with
  `categorical_nondeterministic_not_chunk_safe`. An admitted one whose first-chunk source is
  not `string` (including an all-null source) runs the chunked oracle route with the same
  seeded draw, the path a deterministic categorical already takes, so it never fails an
  auto-chunked job that the whole-frame run completes. A null-typed first chunk followed by
  a typed chunk raises the existing `chunked_leading_null_type` for every chunked strategy.
  A column carrying `when:` fails with `chunked_categorical_nondeterministic_when_not_supported`. A table with a declared
  FK relationship still runs on the oracle route, reproducibly. Multi-table split (C1b-iii)
  and out-of-core (C1b-iv) still decline it. The unified full-frame route runs it from
  2026-10-06 (slice C5b-iii), for a single-table job whose source is `string`, with no `when:`,
  vault or FK relationship, and the output equals the pandas run. A deterministic one
  without a namespace, with `from_profile`, or without explicit categories keeps
  `chunked_strategy_conditions_unmet`.
  `bucket_perturb` joined the native chunked route on 2026-10-04 (slice C2). A native-admissible
  column (explicit non-empty `date_format` without `%z` or `%Z`, valid `bucket`, namespaced, no
  `when:`, `string` source) is masked by the compiled index kernel. Its chunked output type is
  unchanged under ROUTE-OUTPUT-CONTRACT: it equals the oracle chunked route's content-dependent
  type (a zero-row or all-null chunk is `null`, any chunk holding a non-null value is `string`),
  and the schema rule does not pin it. A `large_string` source, an autodetected or timezone
  format, an invalid bucket, `when:` and FK-key edges keep their oracle path and codes. A column
  whose every chunk had no parseable row reports `executed_backend` `arrow_python`, not
  `rust_companion`, and `compiled_kernel_executed` stays `False`.
  `date_shift` joined the native chunked route on 2026-10-05 (slice C4). A native-admissible
  column (explicit non-empty `date_format` without `%z` or `%Z`, namespaced, no `group_by`,
  no `when:`, integer day bounds, `string` source) is shifted by the compiled index kernel.
  Its chunked output type is pinned to `string` on both chunked legs, with or without the
  companion. Under ROUTE-OUTPUT-CONTRACT the whole-frame route still resolves the type at
  assembly, so an empty column is `double` there and an all-null column is `null` there,
  while both are `string` on the chunked route; shifted values are unchanged. A non-null
  unparseable value fails closed with `RowErrorsFailedError` on both chunked legs, with
  chunk-local `row_index` records. A non-string source, an autodetected format, `group_by`,
  `when:` and FK-key edges keep their oracle path and codes.
  Both date operators accept the additive `preserve_values` provider_config key (Phase D / D1c):
  exact ISO dates emitted unchanged, with an explicit `date_format`. Sentinel rows are removed
  before compute on every route, so the route choice and the unset output are unchanged. A
  configured column adds a value-free `preserved_rows` count to its evidence. v1 supports payload
  columns and the parent key of one single-column, two-table relationship; `group_by` and every
  other FK shape are rejected at compile time.
  `group_key` joined the native chunked route on 2026-10-05 (slice C3). A column whose
  `group_by` sibling is an unmasked `string`, `int64` or `bool` column (no `when:`, not an FK
  key) is keyed by the compiled raw-hex kernel. Its chunked output type is pinned to `string`
  on both chunked legs, with or without the companion. Under ROUTE-OUTPUT-CONTRACT the
  whole-frame route still resolves an empty column to `double` at assembly while the chunked
  route yields `string`; keys are unchanged on every route. A row whose `group_by` value is null has a null key, so a
  nonempty all-null key column is `string` on the chunked route and `null` on the whole-frame
  route; the values agree. The chunked output type is `string` for every `group_key` column
  without `when:`, including a wider sibling type, a masked sibling and a self-anchor, which
  keep running on the oracle chunked leg.
  `text_redact` joined both native routes on 2026-10-06 (slice C6c-i) as an `arrow_python`
  operator. A native-admissible column (no `ner`, a string `token`, `detectors` absent, null, a
  list or a tuple, no `when:`, a `string` source) runs the oracle's own span detection and splice
  over Arrow values, so values equal the oracle byte for byte. The column's own speed is
  unchanged; what changes is that it no longer sends the rest of its table to pandas. Evidence
  reports `rust_companion` for a column whose span kernel saw at least one batch, and `arrow_python`
  when it saw none (no companion, or zero rows). Since the text_redact Rust splice, a `text_redact`
  column plans `rust_companion` and reports it only when a batch spliced at least one cell in Rust;
  an admitted column of nulls, or of cells the kernel declines, reports `arrow_python` on every route.
  A `text_mask` column follows the same rule: it plans `rust_companion`, and reports it only when a
  batch spliced a cell in Rust (a `redact` or `passthrough` config on a wheel with the additive
  entry, or the checked legacy splice); candidates alone and the hybrid FF1 path report `arrow_python`. Its chunked output type is pinned to `string`
  on both chunked legs, with or without the companion. Under ROUTE-OUTPUT-CONTRACT the unified
  full-frame route still resolves an empty or all-null column to `null`, while the chunked route
  yields `string`; values are unchanged. `ner`, a non-`string` source and `when:` keep their oracle
  path; `ner` reports `text_redact_ner_not_native` on the eligibility report, and a non-`string`
  chunked source reports `text_redact_source_type_not_string`. An option key or value outside the
  `text_redact` rule (docs/strategies.md) is refused at compile with
  `mask.text_redact_option_invalid` and reaches no route; the route reasons
  `text_redact_token_not_string` and `text_redact_detectors_malformed` are not produced. The
  `string` pin applies only to a native-admissible text_redact config; a column with `ner` keeps
  the type its route produces.
  Non-deterministic `reuse` Faker joined the chunked route on 2026-10-06 (slice C5b-ii). It
  keeps the position-keyed draw of slice C5b-i, taken at the chunk's global row offset, so
  chunked output equals the whole-frame run for any chunk size. A column is admitted when it
  uses a provider in the C1
  string-output allowlist (the `faker` operator's `provider_allowlist` in
  `execution/_operator_registry.py`), has no `when:` and is not
  `unique`, `match_source_cardinality` or `scale_source_cardinality`; the namespace stays
  optional. A string source runs the compiled path and any other source type runs the chunked
  oracle leg with the same draw. A column that fails one of these conditions keeps running
  whole-frame, and a provider outside the allowlist reports
  `chunked_strategy_conditions_unmet` naming the unmet condition. A missing `pool_size` is not a
  condition (FAKER-DEFAULT-POOL, 2026-11-22): the pool takes the default of 10,000 on every
  route, as the whole-frame run does. A column that is admitted and
  carries `when:` fails with `chunked_faker_nondeterministic_when_not_supported`, because the
  oracle numbers only the matching rows. The chunked output type of an admitted column is
  pinned to `string` on both chunked legs, with or without the companion. Under
  ROUTE-OUTPUT-CONTRACT a whole-frame column that is empty or entirely null keeps the type
  pandas infers there, while the chunked route yields `string`; values are unchanged. A custom
  provider registered under an allowlisted name whose pool holds non-string values fails closed
  with `chunked_faker_nondeterministic_pool_not_string` before any chunk is written on both
  dispatcher legs (the legacy `chunked_dispatcher_enabled=False` lane does not run this check and
  can instead fail later with `chunked_schema_mismatch`), which is
  a new failure for an auto-chunked job that ran whole-frame before; disable auto-chunking or
  register the provider under another name. A multi-table split run now dispatches an
  above-threshold Faker table chunked like its siblings, with the same values. Out-of-core
  still declines it. The unified full-frame route runs it from 2026-10-06 (slice C5b-iii), for a
  single-table job whose source is `string`, with no `when:`, vault or FK relationship, and the
  values equal the pandas run. A zero-row table reports `arrow_python` evidence there, as an idle
  chunked column does.
  Deterministic Faker (and the `allow_collisions: true` alias) over a `bool`, signed-integer or
  unsigned-integer source joined the native routes on 2026-10-09 (slice C5c-ii), output
  byte-identical to the pandas route when it landed (a parity check, not the rule). The draw
  keys from the source value, so the chunked route
  admits a column only from a producer that guarantees the stream schema (resident slices or
  fixed-schema reconstructed batches) and whose schema metadata is in a closed allowlist (metadata
  absent, or plain pyarrow `b"pandas"` metadata with an identity column mapping whose per-column
  `pandas_type` and `numpy_type` both match the physical type); any other metadata shape, and any
  ordinary table iterable, declines to the oracle with `faker_conversion_schema_not_guaranteed` or
  `faker_conversion_metadata_not_allowlisted`, output unchanged. The unified full-frame route admits
  the same families for a single-table job whose pandas round trip is value-identical, including a
  pandas nullable `Int64`/`UInt64` column that the conservative chunked allowlist still declines
  (an intentional, safe route-dependent asymmetry). Float and temporal sources stay on the oracle.
  Under ROUTE-OUTPUT-CONTRACT an admitted column whose output is empty or entirely null is now
  Arrow `string` on every route (option A), where pandas inferred `double` for empty and `null` for
  all-null before; the string-output provider makes `string` the honest type and value-bearing
  output was already `string`. Only the empty/all-null case changes, and only for a newly admitted
  column. The full-frame and unified routes carry pandas string metadata on that column; the chunked
  route carries none, the same metadata difference the other pinned strategies record here. A custom
  provider registered under the configured name whose pool holds non-string values fails closed with
  `faker_provider_output_not_string` before any chunk is written, as for the position-keyed variant.
  FAKER-DEFAULT-POOL (2026-11-22): a deterministic or non-deterministic `reuse` Faker with no
  `pool_size` (absent or null, at top level or in `provider_config`) is admitted exactly as the
  same column declaring `pool_size: 10000`, on the unified, chunked, sequential and out-of-core
  routes. Values are unchanged. The ROUTE-OUTPUT-CONTRACT string typing of an empty or all-null
  output applies to the newly admitted chunked columns. An out-of-core job whose faker pools
  exceed the pool budget now fails with `out_of_core_faker_pool_budget_exceeded` before the run
  starts, and the message no longer carries the provider, pool size or byte counts.
  `ColumnConfig` gained an optional `when: str` field (2026-10-06, slice C8-i), additive. It accepts
  a closed grammar only (a comparison of one column and one literal, `in` and `not in` over a
  literal list, `and`, `or`, `not` and parentheses), validated when the config loads with the
  error type `when_outside_closed_grammar` at `tables.<i>.columns.<j>.when`; a blank value is
  `None`. The pandas route still evaluates a validated predicate with `DataFrame.eval`, and a raw
  dict passed to `run_pipeline` is not re-validated. On the chunked route `when:` runs natively for
  `hash`, `redact`, `truncate` and deterministic `categorical` over a `string` source: the row mask
  is the oracle's own predicate function over the oracle's own conversion of the columns the
  predicate reads, per chunk; every row gets True or False, blank ones too. A target
  that is not `string`, a predicate outside the grammar and every other strategy keep the oracle leg, with the codes `when_predicate_not_native` and
  `when_predicate_outside_native_subset`. A `when:` picks rows by the row's ORIGINAL values, from
  any column, on every route (2026-11-23, WHEN-READS-SOURCE S2): a predicate that names a column
  an earlier work node masks reads the value the source held, so column order and names no longer
  change which rows it selects, and the native lanes admit it. The reason codes
  `route.when_reads_masked_column` and `runtime.when_predicate_reads_masked_column` are
  deprecated and no longer produced. The chunked output type
  of a native-admitted `when:` column is pinned to `string` on both chunked legs; under
  ROUTE-OUTPUT-CONTRACT a whole-frame column that is empty or entirely null keeps the type pandas
  infers (Arrow `null`), while the chunked route yields `string`; values are unchanged. The
  auto-chunk planner keeps such a table chunked only when every column the predicate reads is a
  `string`. Out-of-core still refuses `when:`.
  The `when:` grammar gained reference forms (2026-11-22, WHEN-READS-SOURCE S1), additive: a column
  is a bare name or `source.<name>` (the same thing: the original value), a backtick-quoted name
  (`` `a.b` ``, with or without the prefix) for a name outside `[A-Za-z0-9_]`, or `masked.<name>`,
  which parses and is refused with the new error type `when_masked_reference_unsupported`
  (V1 reads original values only). The prefix set is exactly `source` and `masked`; any other
  dotted prefix stays `when_outside_closed_grammar`. A quoted name holds no backtick, backslash or
  control character, and `RESERVED_NAMES` applies to the name inside the quotes. Every predicate that
  parsed before parses to the same tree and selects the same rows.
  `run_pipeline` gains two keyword-only arguments (2026-10-01): `native_threads: int = 1`
  (the default moved on 2026-11-20 to `None`, see the ENGINE-THREADS-DEFAULT entry below; 1 to 1024; the kernel thread budget of the auto-chunk dispatcher lane, no output
  byte depends on it) and `chunked_dispatcher_enabled: bool = True` (the kill switch that
  restores the previous auto-chunk lane). This is an owner-approved pre-GA
  output-contract cutover: on the auto-chunk route masked values are route-neutral
  (equal to the full-frame route's), while schema, passthrough types, field nullability,
  field metadata, the native Faker all-null type and schema metadata follow the
  dispatcher's contract (passthrough columns are the source column exactly, string-output
  columns are `string`, no schema metadata) and may differ from the full-frame and
  unified-slice routes. Converging those routes is roadmap item ROUTE-OUTPUT-CONTRACT.
  Output Parquet key/value metadata (OUTPUT-METADATA-LEAK, 2026-11-19): on every route, a
  published Parquet file carries no field metadata at any depth (this ends "passthrough
  field metadata kept"), writes an extension-type column as its storage type (except
  `arrow.uuid`, `arrow.bool8`, `arrow.json` and the pandas period and interval types) and
  carries one schema key at most, `b"pandas"`, rebuilt from the output schema
  (see `docs/security/output-metadata.md`). The schema metadata difference between routes
  narrows to "a sanitized pandas blob or none". Output bytes change only for a source with
  custom metadata, `attrs`, field metadata, a column-index name or a range index; masked
  values, column names, other Arrow types, nullability and row-group layout do not change. The
  public names `output_schema` and `output_table` are additive. In-memory results returned
  to a caller are outside this promise.
  ROUTE-OUTPUT-CONTRACT, untouched columns (UF-DOMAIN S1, 2026-11-22): on every pandas-built
  route (full-frame, sequential, unified slice) a column no rule changes is written from the
  source Arrow column as stored, not from a pandas round trip. A `decimal` keeps its precision,
  a nullable integer not declared lossless stays an integer, carried text follows the
  pass-through text width rule (O3) on every route, an all-null or zero-row column keeps its source type (not `null`), and a float
  NaN stays NaN (pandas turned it into null); this is what the chunked lane already wrote. One function,
  `table_from_pandas_keeping_source_types`, builds that output from the source table's row
  count and column order, and raises `ExecutionError` (`output_assembly_rows_changed`, `output_assembly_columns_mismatch`)
  before any output exists if the frame no longer holds the source's rows. A carried column keeps
  the pandas dtype hint its source named.
  The earlier output of those routes changes for the lossy types named above.
  ROUTE-OUTPUT-CONTRACT, large non-FK tables (NONFK-OOM S2, S3 and S5, 2026-11-20 to 2026-11-25):
  under `auto`, a large non-FK table whose only non-chunk-stable columns are unread passthrough
  columns, or masked `hash`, `redact` or deterministic `faker` columns of an integer-with-nulls,
  decimal or binary type, takes the chunked lane instead of the full-frame route. The output type of
  those columns on a large table is now exact: `int64` for an integer with nulls above 2^53,
  the declared `decimal128(p, s)`, the source dictionary index width, and the source binary, list,
  struct and map types. The other columns keep their values. A table's output type therefore
  depends on its size for these columns, until the routes converge. With
  `chunked_dispatcher_enabled=False` the full-frame types return. Also under `auto`, a no-FK job
  that stays on the full-frame route and cannot fit the host or cgroup memory ceiling is refused
  with `runtime/nonfk_full_frame_capacity_exceeded` (a capacity code, `decoy run` exit 5) before
  output opens, in place of an out-of-memory kill. A linked `auto` job on the sequential route
  whose lower bound passes the same ceiling is refused with `runtime/fk_sequential_capacity_exceeded`
  (exit 5) before output opens; a job under it runs and sends one `route/fk_sequential_fit_unverified`
  progress warning. No frozen artifact shape changes.
  `run_pipeline` gains one more keyword-only argument (2026-10-02),
  `multi_table_dispatch_enabled: bool = True`: with no FK edge in the job, each mask table
  that would auto-chunk alone dispatches on the same lane, so the auto-chunk shape above now
  applies per table inside an independent multi-table job, and one result can mix that shape
  with the full-frame shape for the tables left in the full-frame group. `False` restores
  the single full-frame call.
  `run_pipeline` gains one more keyword-only argument (2026-10-02), `stream_chunked_output:
  bool = True`, next to `chunked_dispatcher_enabled`. The existing `sink` argument is now
  also consumed by the auto-chunk dispatcher lane and by a B7 split in which every table is
  dispatched: the masked chunks go to `sink.write_batches` one Parquet row group at a time,
  `sink.commit()` runs once as the last action, any failure calls `sink.abort()` once, and
  the result carries `outputs == {}` with `quality_metrics["execution"]["outputs_streamed"]`
  true and a per-table `quality_metrics["auto_chunk"]["output"]` evidence block. A caller
  that passes a sink must accept that shape; a caller that passes none, or sets
  `stream_chunked_output=False`, gets the resident outputs as before. Validators,
  quarantine, `fidelity_report` and `post_validation` keep the run resident, each with a
  recorded reason. (EXPECT-OFF-ROUTE S2, 2026-11-24: validators no longer decline the unified
  slice, the mixed route or the physical drivers; they run on the output of the route chosen.
  The physical plan hash no longer includes the validator count. Validators do not change what a
  plain callable `sink` receives. On the unified slice, full frame, the mixed route and the physical
  drivers, a validator failure raises before the run returns. The out-of-core route validates each batch as the sink receives it, after declared formatting, and a `TransactionalSink` aborts on a failure; it does not take a plain callable sink. EXPECT-OFF-ROUTE S4, 2026-12-03, additive: `ValidationReport.results` holds one `ValidatorResult` per configured entry, passes included, and `leak_check` records each column or table it does not check with a `leak_check_skip_*` code. A column that `leak_check` names in `columns:` and skips adds one `QualityWarning`, `leak_check_column_not_checked`, under `quality_metrics["validation"]["warnings"]`. The run still passes. The `warning/` prefix is registry notation for the namespace. The emitted string is the bare code. A named table the run does not produce records one `leak_check_skip_table_not_produced` skip with `column=None`, and the warning builder drops it, so a caller must read `ValidatorResult.skipped` to see it. `plan_scope` and `unchecked_named_columns` are public in `decoy_engine.validators`. `plan_scope(config, entry).config_skips()` returns only the exclusions known from config. `unchecked_named_columns(config, report)` needs a completed `ValidationReport`. A caller needs that report to detect skips from a missing output or too few non-null cells.)
  With `ParquetTransactionalSink` the published file is byte-identical to
  `pq.write_table` of the resident table whenever no row group was cut by the byte cap.
  `run_pipeline` now admits a `LazySource` in `sources` to auto-chunk and to the B7 split
  (2026-10-03, B6b). Routing reads each lazy table's Parquet footer once (row count, schema,
  per-column null counts, row-group layout) and judges it with the same gates as a resident
  table. When the output streams, the table is read as record batches re-cut to the resident
  chunk boundaries and never materialized; otherwise it is materialized once before the lane.
  A gated column (an integer column, or a bucketize source column) with no footer null count
  declines auto-chunk with `lazy_source_null_count_unavailable`. A compressed CSV source (gzip,
  bzip2, xz, zip, tar or zstd, by the declared file name) now gets the lazy CSV backend too
  (RUN-STREAM E6): pandas decompresses it as a stream, one chunk in memory, and a decoder
  failure mid-stream is the value-free refusal `chunked_passthrough_value_unrepresentable`, never
  the decoder's text. Before, `build_lazy_source` returned `None` for it and the run read the file
  whole. New error codes:
  `lazy_source_changed` (the opened file's footer facts differ from the routing snapshot, raised
  before the first chunk), `lazy_source_row_count_mismatch` (the stream's row total differs from
  the footer's, raised before commit) and `hold_back_spill_unavailable` (a streamed run's schema
  hold-back must spill and the sink has no `open_spill_scratch`). `LazySource` gains `footer_facts()`
  (one open handle) and `open_batches(batch_rows, *, pre_buffer=None, buffer_size=0,
  use_threads=True)`, which now returns an `OpenedLazyBatches` owner (`schema`, `num_rows`,
  row-group facts, `batches`, an idempotent `close()`) instead of a `(schema, iterator)` pair.
  `ParquetTransactionalSink.spill_parent` was removed pre-GA (F25 G6-3): the hold-back now spills
  into a scratch arena the sink opens through `open_spill_scratch`, under the one scratch root. A
  caller's own sink may
  provide three optional members the engine reads by name (RUN-STREAM E6): `open_spill_scratch`, a
  callable that returns a `ScratchArena` for a schema hold-back (without it the run fails with
  `hold_back_spill_unavailable`); `committed_table_path(table)`, the path the table is published
  to, which the quarantine alias guard compares against the sidecar path; and
  `bounded_write_batches = True`, the marker that `write_batches` appends one batch at a time and
  never holds the stream (without it a generated table does not stream, reason
  `sink_not_bounded`). None of the three is part of the `TransactionalSink` protocol, and a sink
  that lacks one is still accepted. Every routed table's
  input block (`quality_metrics["auto_chunk"]["input"]`, written `auto_chunk.input`) records `mode`, `reason` and, for a lazy table,
  `source_row_groups` and `source_max_row_group_rows`; `execution.loaded_fully_in_memory` is
  `False` when every source of a streamed run was read lazily. A caller that passes resident
  tables sees no change except the added `input` block.
  SCAN-ML M1 (2026-11) adds `ModelRef`, `ModelStatus`, `classifier_status`, `ner_status`,
  `load_detectors`, `ModelUnavailableError`, `PreScanConfig` and `Dismissal`, and the config fields
  `pre_scan.detectors`, `pre_scan.ner_model`, `post_scan.detectors`, `post_scan.ner_model`,
  `post_scan.ner_findings` and `post_scan.dismissed`. All are additive. A field equal to its default
  is left out of the dump, so a config that predates them keeps its exact dump,
  `pipeline_config_hash` and plan hash; the plan hash leaves out `pre_scan` and keeps
  `post_scan.dismissed` (under `ner_findings: fail` a dismissal decides what blocks). Registry 1.8.0
  adds `config.detectors_invalid`, `config.post_scan_inactive`, `config.pre_scan_ner_inactive`,
  `config.ner_model_invalid`, `config.dismissal_invalid`, `provider.classifier_unavailable` and
  `provider.ner_model_incompatible`. Three behavior changes. `ensure_ner_available` now checks the
  model name (one `fullmatch` rule) and refuses a model built for another spaCy minor, so a
  `text_redact` `ner` column fails at validate time where it used to fail at load. A name counts as
  an installed model only when it is an installed distribution that ships a spaCy `meta.json`; a
  plain importable module (`os`, `json`) is refused with `provider.ner_model_not_installed` and is
  never imported. `ModelPackLoadError` gains a `cause` field (`disabled`, `import` or `pack`).
  SCAN-ML M5 (2026-11) adds `PostScanRouteError` and one coordinated pre-GA break. The entries
  that mask without running the post-scan, `run_sequential`, `run_fk_out_of_core`,
  `run_mask_pipeline_chunked`, `run_mask_chunked` and `run_native_or_oracle_chunked`, now refuse a
  config whose `post_scan.integrity` is true and whose `post_scan.detectors` holds a model detector
  or whose `post_scan.ner_findings` is `fail`, before any source is read. The error carries
  `route.post_scan_models_unsupported` (registry unreleased); `str(error)` and `message` are the fixed
  registry summary, `route` and `setting` name the route and the config field, and the exception
  chain is empty. Regex-only `integrity: true` is not refused on these routes; `run_pipeline` judges it from the staged output (POSTSCAN-STREAM PS-12). `run_sequential`
  and `run_fk_out_of_core` take a required keyword-only `config` (the raw pipeline config), as do
  the wrappers that forward to them (`PandasExecutionAdapter.run_sequential`, the physical
  `SequentialAdapter.run` and `OutOfCoreAdapter.run`); a caller that passed none must now pass
  it. `run_pipeline` is unchanged: its resident auto-chunk lane calls guard-free cores and runs the
  post-scan itself.
  PM-1a (2026-11) adds the keyword-only `writes=` to `run_post_mask` and `run_post_mask_tables`
  (default `None`, so existing calls are unchanged): the run's writer query, which says per table
  which columns may have been written. `None` computes it from the config and the output field
  names. A passthrough column that another writer may own is now source-compared, so a
  comparison that raised on it is an `error` finding where it was quiet. The private
  `execution._column_access` module moved to `decoy_engine.plan.column_access`. A coded engine
  error inside the policy comparison now propagates unchanged instead of becoming an `error`
  finding. A deferred post-scan whose suite raised reports `pass_failed_with`, and under
  `ner_findings: fail` its `check_error` raises `PostScanBlockedError` where the run delivered.
  PM-1 (2026-11) routes every post-scan cell comparison through `internal.cell_identity`. A
  policy column whose output is an export spelling of the source (a Decimal as its text, UTF-8
  bytes as their text) now fails as unchanged where it passed as masked, and a record or a cyclic
  cell gives that column an `error` finding instead of failing its table. No public signature
  changes; the private `internal.canonical_cell` module is gone.
  SCAN-ML M4 (2026-11) adds `PostScanBlockedError` and model findings in the post-scan.
  `run_post_mask` takes a keyword `detectors` (a `DetectorSet`); `None`, the default and the
  platform hook's call, runs the regex detectors as before. `run_pipeline` with
  `post_scan.integrity` true loads its `post_scan.detectors` strictly at run start, so a model that
  cannot run refuses the run with `ModelUnavailableError` before any row is masked, and runs each
  model over every output table after the regex pass. Under `post_scan.ner_findings: fail` an NER
  finding at `fail`, or an NER pass that raised, makes `run_pipeline` raise `PostScanBlockedError`
  (`post_scan.ner_blocked`, registry unreleased) before it returns: `report` is the value-free
  report, `verdict` the one decision, and the exception chain is empty; when NER alone blocks,
  `str(error)` and `message` are the fixed registry summary. `post_scan_verdict` takes
  `ner_findings` (`warn` by default) in place of `ner_blocked`; a model finding blocks only through
  `ner_blocked`, which ranks last, and a classifier finding never blocks. A
  `post_scan.dismissed` entry now lowers the `warning` it names to `info`. `classify_frame` gains a
  keyword `subsample` (default `False`, so `classify_fields` is unchanged): `True` classifies a
  seeded subsample of at most 60 non-null values per column.
  SCAN-ML M3a (2026-11) adds the keyword `pre_scan: PreScanConfig | None = None` to `scan_sources`,
  `ModelHit` (exported from `decoy_engine` and `decoy_engine.profiling`), `TableScan.model_hits`
  (column name to a tuple of `ModelHit`, empty by default) and `ScanSet.detectors` (a tuple of
  `DetectorRun`, `regex` always first). `None` runs the regex detectors only, as before. The models
  load strictly once before the first table, so an unavailable model raises
  `ModelUnavailableError` and no table is read; any other model failure is a `ScanSourceError`
  naming the table and the exception class. `decoy_engine.detection` exports `DetectorRun`,
  `ModelRef`, `NerRate`, `ner_rates`, `log_detector_run` and `log_detector_models`. `scan-set/v1`
  gains `detectors` on `ScanSetCore` and `model_hits` on each field, both additive with empty
  defaults and strict models (`ModelHitCore`, `ModelRefCore`, a tagged detector-run union): a record
  written before M3a still validates and reads back with empty lists, `ScanSetCoreRead` ignores
  unknown keys, and no stored field can hold a cell value (a source, a detector id, a model id and
  version, a band and a rate bucket). The starter config ignores model hits.
  SCAN-ML-MD M-1 (2026-11) makes the NER hit rate per model: `decoy_engine.detection._ner_rate`
  gains `NER_MIN_RATES` (sm 0.211, md 0.122) and `NerRate.min_rate`, and `NER_MODEL_WHEELS` gains
  the `en_core_web_md` 3.8.0 wheel. The default model is unchanged. `load_detectors` now refuses an
  installed NER model that has no entry in `NER_MIN_RATES` with `ModelUnavailableError`
  (`provider.ner_model_uncalibrated`, registry unreleased), so a config that names
  `en_core_web_lg`, `en_core_web_trf` or a non-English model for `pre_scan` or `post_scan` is
  refused at load, before any row is read, where it used to run on sm's 0.211. A model that is
  absent or incompatible keeps its own earlier reason. `text_redact` and `text_mask` `ner` columns
  read no rate and are not refused for any model name.
- **CLI:** verb names, flag names, and the exit-code contract. The CLI owns the exit-code
  table (the "Exit codes" section of its README and `decoy explain exit-codes`); the engine
  does not restate the integers.
- **Config:** the `pipeline.yaml` schema. An old config must keep validating and
  running, or be deprecated through §4.4.

  Pre-GA default change (ENGINE-THREADS-DEFAULT, 2026-11-20).
  `run_pipeline(..., native_threads: int | None = None)`: `None` uses the usable cores
  (`detect_usable_cpus`, capped at 1024; 1 if detection fails). Explicit values are unchanged and
  never fall back. Output data does not depend on the thread count. Default runs now read lazy
  Parquet sources with Arrow threads and record `native_thread_clamp` under `auto_chunk`. Every
  run records `quality_metrics["execution"]["native_threads"] = {"count": int, "source": str}`,
  where `source` is one of `explicit`, `auto` or `auto_fallback` (a closed set). `count` is the
  requested value; the native kernels apply at most the host's usable cores (and
  `DECOY_NATIVE_MASK_THREAD_KNEE` when it is set), which `auto_chunk["native_thread_clamp"]`
  reports. `run_pipeline_isolated` with a `mem_cap_bytes`
  and no `native_threads` forwards `native_threads=1`, because the Rust shared pool is sized to
  the host's cores and its thread stacks count against RLIMIT_DATA. `run_job_with_governor` with
  no `native_threads` also forwards 1, because a governed job shares the host with other slots.
  Both runs record source `explicit`. The thread count now
  differs by host for library callers, as it already does for the CLI. Re-pin checklist: the
  platform passes its own thread grant; check any platform call that omits `native_threads`.

  Pre-GA default change (NATIVE-THREADS-DEFAULT S1, 2026-12-02).
  `run_mask_chunked(..., native_threads: int | None = None)`: the default moves from `1` to
  `None`, which uses the usable cores the same way `run_pipeline` does (`native_threads_for_run`:
  `detect_usable_cpus`, capped at 1024; 1 if detection fails). An explicit value is kept and
  validated as before (`invalid_native_threads`). Output bytes do not depend on the thread
  count; a caller that needs one thread passes `native_threads=1`. The internal chunked
  helpers keep their own `native_threads` defaults and take the value the public entry resolved.

  Pre-GA default change (NATIVE-THREADS-DEFAULT S1b, 2026-12-06).
  The default knee of 4 is removed: a native kernel call runs on `min(requested, host cores)`
  threads, lower only when `DECOY_NATIVE_MASK_THREAD_KNEE` is set, and `native_thread_clamp`
  `applied` reports that value. A batch splits into one range per 16,384 non-null rows at most.
  Inside `run_pipeline` the run's count also reaches the index draws (faker, pool, windowed_date)
  and the FF1 worker pool, which sized itself from `os.cpu_count()` before. Output bytes do not
  depend on the thread count.

`run_pipeline` gained `token_vault_writer` on 2026-10-26 (B-6 tokenization
write-seam). It is keyword-only, defaults to `None`, and is additive under §4.1:
a caller that does not pass it sees no change, and the `tokenize` strategy only
runs when it is supplied (the job fails closed with `tokenize_requires_vault`
otherwise). Passing it forces the full-frame route and disables auto-chunk when
the route is left on `auto`; an explicitly bounded `execution_mode` is left as
set and the job fails closed instead, since the bounded routes do not thread the
writer. The frozen-signature table in
`tests/unit/execution/test_r3_public_signature_freeze.py` records the new
parameter. The platform-facing `TokenVaultWriter` protocol is scoped by
namespace: `lookup_existing(namespace, plaintext)` and
`put(namespace, plaintext, token)` both take the column namespace, so a vault
keys identity by `(namespace, plaintext)`, not plaintext alone. A platform
implementation must key its store the same way, or the same value under two
namespaces would collapse to one token. tokenize is an always-keyed strategy,
so at GA it requires a resolved >=32-byte secret like every other keyed
surface (`keyed_strategy_requires_secret`); it never derives tokens from the
public job seed.

A file-vault `vault_writer` is accepted only where the engine holds every output
row until the caller can publish the vault first (B-6 boundary rule B0, 2026-11-01;
breaking, pre-GA): `run_pipeline(sink=..., vault_writer=...)` with both set,
`run_mask_chunked` and `run_mask_pipeline_chunked` with any `vault_writer`, and
`run_fk_out_of_core` with both a `sink` and a `vault_writer` raise
`ExecutionError(code="vault_requires_resident_output")` before any source or chunk
is read. The parameters stay in the signatures (so the refusal is explicit, not a
`TypeError`); `vault_writer=None` is unchanged. A vault job runs through
`run_pipeline` without a sink; its auto-chunk lane still bounds masking memory.

`TokenVaultWriter` gained a required `derivation_scope: bytes` attribute on
2026-11-01 (B-6 D2; a breaking protocol change, legal pre-GA only): a non-secret,
vault-unique 16-to-64-byte value the vault owner mints once and stores with the
vault. Tokens are derived under it (`tokenize-key/v1` subkey), so two vaults never
mint the same token for one plaintext and a token payload is never a `hash`
output. Tokens minted before this change cannot be reproduced: a writer without a
scope is refused with `token_vault_derivation_unsupported`, and a malformed one
with `tokenize_vault_scope_required`, before any source is read. There is no
compatibility derivation and no migration (hard cut); an old vault stays readable
only by the release that wrote it.

`keyed_columns_for_config` and `KeyedColumn` joined the public API on 2026-11-08
(init wizard part E3), additive under §4.1. Since 24zj W5 (2026-12-05) both are imported from
`decoy_engine.secret_providers`, not the root; the objects and behavior are unchanged. `keyed_columns_for_config(config)`
returns every column of a raw config mapping that needs the mask secret, in
config order, as `KeyedColumn(table, column, strategy)`; each field is the name
as written, or `None` when the config leaves it out. It reads names only, never
a value, a schema or a row. It uses the same column walk as
`secret_requirements_for_config`, so a config needs the mask secret exactly when
this list is non-empty or a relationship has a composite parent key (keyed with
no single field, so not listed) or a missing or malformed parent, which fails
safe. `tests/secret_providers/test_keyed_columns.py`
pins the result with a written-out oracle and the parity rule.

`decoy_engine.is_valid_pipeline_name` and `PipelineConfig.name` joined the public
surface on 2026-11-09 (PROJECT-LAYOUT E1), additive under §4.1.
`is_valid_pipeline_name(value)` is the one pipeline-name rule: 1 to 64
characters from `[A-Za-z0-9_.-]`, first character a letter or digit, no trailing
dot, not a Windows device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1` to `COM9`,
`LPT1` to `LPT9`, any case, any extension); a non-string is never valid.
`PipelineConfig.name` is optional and strict: a non-string or a name that fails
the rule is refused with `config.pipeline_name_invalid` (registry 1.12.0) and
nothing is coerced. While `name` is unset the config dump and
`Plan.pipeline_config_hash` are byte-identical to before, and a set `name` is
excluded from the plan hash because it is data binding, not masking semantics.
`tests/unit/config/test_pipeline_name.py` pins all of this.

`PipelineConfig` refuses `delivery.mode: best_effort` with `config.delivery_best_effort_unreleased` (DELIV BE0-E,
ships in 0.28.5, registry 1.35.0), at the location `delivery`. The mode was accepted before and no run
implemented it, so the narrowing is pre-GA. `compile_plan` refuses the same value on a raw mapping through
`decoy_engine.config.refuse_unreleased_delivery`. `DeliveryConfig`, `plan_delivery` and the frozen
`pipeline-config.schema.json` keep `best_effort`, so row 61b lifts the refusal without a schema change and the
lift is additive under §4.1. `tests/unit/config/test_delivery_config.py` pins it.

**Declaration gate on the run, isolated and profile routes (CONFIG-EXPLICIT E2c).** `prepare_declared_sources`
(`DeclarationRequest.for_run`, `for_descriptors`) is the one boundary. `profile_source` calls it first, or accepts the
`PreparedDeclaredSources` that `build_run_context` already made for the same config object (`declared=`; a capability
for another config raises `ValueError`). `build_run_context` checks the config descriptors, the supplied tables and
`source_loader_schemas` together, then wraps the loader with `checked_loader` so a table that materializes with other
columns is refused before it is profiled or masked. `run_pipeline_isolated` runs the same check in the parent before
staging or spawn, and the child `run_pipeline` rechecks. The refusals are `source_file.undeclared_column` (names a
position and a count, never a column) and `source_file.undeclared_table`.
`DeclarationRequest.for_validate` is the offline form for `decoy validate`: it reads only local file headers, never opens an `s3`, `gcs` or other non-file source, and names those sources in `remote_sources` so the caller can report them as not checked (additive, 2026-11-16, QA-GATE G-eng).

`DeclarationRequest.for_scan(config, tables=None)` is the scan form (additive, SCAN-MULTI E-S1c, 2026-11-19). It reads `sources`, `relationships` and `version` of a sources-only file or a full pipeline, checks the inputs with the one `scan_sources` validator and opens no data file. A `column_names_file` is read once. `scan_sources` takes the additive keyword `relationship_positions`. The capability's `scan_declaration` property is a frozen `ScanDeclaration`; on a capability from any other request it raises `TypeError`.

**Declaration gate on the chunked entries (CONFIG-EXPLICIT E2d).** `run_mask_pipeline_chunked`,
`run_mask_chunked` and `run_native_or_oracle_chunked` call `prepare_declared_sources`
(`DeclarationRequest.for_chunks`) after the subset refusal and before `chunks` is touched, then
check every chunk's columns against the declared set. `run_mask_pipeline_chunked` gains the required
keyword-only `source_schema: pa.Schema` (a breaking signature change, no default): the table and that
schema are checked at entry, and a chunk column outside the schema is refused with
`source_file.undeclared_column`. The two native entries keep their signatures. They check the config
level at entry (an undeclared table) and the first chunk's columns right after it is read, before
profile, compile or mask (a named limit: one chunk is pulled before the column check); later chunks
are checked lazily before each masks, so earlier chunks may already be in the sink, as for drift
refusals. The private `_run_chunked`, `_oracle_preflight` and `_oracle_preflight_admitted` take a
required `declared` capability. The CLI's `run --chunked` moves in CLI Part C1.

**Columns the config creates (CONFIG-EXPLICIT E2b-r1).** `profile_source` gains the optional
`supplied_sources` mapping: a supplied-only table is profiled (a same-name descriptor keeps
profiling its own file), which `build_run_context` now passes. Execution routes obtain the
`PreparedDeclaredSources` capability only through `prepare_declared_execution_sources`
(`execution/_guards.py`), which hands `profile` a policy built from `SURFACE_DECLARATIONS`: an entry
creates its own target when its row says so, every column it reads is a source column, and none of
them is the target. This slice only records the policy; it adds no refusal and no reason code.

**Declared-but-missing columns (CONFIG-EXPLICIT E2b-r).** The same boundary now also refuses a column the config
declares for a mask table (a `columns` entry, a `drop_column` column or a composite-relationship child column) that
the source's header, footer or schema does not have: `source_file.declared_column_missing`, registry unreleased. It runs
on every catalog the routes above already check, so the refusal comes before any data row is read; for the chunked
entries the catalog is `source_schema` (pipeline entry) or the first chunk, and each later chunk is checked before it
masks. It names the first missing column and the count (config names, never a value). Order is undeclared table,
undeclared source column, then missing declared column. Before this, `run` failed late with a bare `KeyError`. The reverse rule belongs to the execution
choke point, which knows the columns the config creates: `profile_source`, `prepare_declared_sources`
and `check_columns_declared` called without a created-column policy apply the forward rule only.

**Required strategy settings (CONFIG-EXPLICIT E2b-s).** `compile_plan` and `run_config_only_checks` refuse a column
that omits a setting its strategy needs, with the code the executor guard raises (registered again under the `plan`
namespace, registry unreleased): a `namespace` for `hash`, `fpe`, `date_shift`, `bucket_perturb`, `categorical`,
`tokenize`, `shuffle` with `deterministic: true` and `code_set` with `provider_config.mode: gen`, and
`provider_config.strategy` and `target` for `nested`. Missing means absent, `None`, an empty string or an empty
collection. The requirements are `StrategyRequirement` descriptors in `decoy_engine.plan.checks`, and
`StrategyInfo.requirements` carries the same rows. Specific earlier checks keep precedence.

**Strategy shapes (COLUMN-SHAPE E5, 2026-11-26).** Pre-GA addition, no break. `StrategyInfo.shape` is a frozen
`StrategyShape(family, declaration, admitted)`, or `None` for a strategy the shape table does not govern.
`family` and `admitted` (sorted shape names) are read from `SHAPE_REQUIREMENTS_BY_STRATEGY`, the one table the
plan check uses. `declaration` is the column-entry path that tells the engine how to read a text column
(`provider_config.date_format` for the date family, `logical_type` for the number family, `None` for `fpe`).
The starter config writes `date_format` for a text or unknown-shape date. When a date detector matches a typed
date (a Parquet date or zoned timestamp) it writes a `date_shift` with no `date_format`; a zoned timestamp no
detector matches still gets the fallback `redact`. It never writes a format the compiler would only warn about. Scan documents and
the profile document do not change: the observed shape is not written into them.

**Nested cell reading and output (F07 E1).** Recorded pre-GA semantic change (2026-11-17): the `nested`
strategy reads each cell with `strict_json_read` under bounds (16 MiB, depth 64) and writes a number it did
not select as it was read, so `1.10`, `1e400` and a long decimal are no longer rewritten. A cell that repeats
a key, is over a bound or holds a raw lone surrogate (an escaped `\ud800` is valid) fails its row with a closed warning code (`nested_cell_duplicate_key`,
`nested_cell_oversized`, `nested_cell_too_deep`, `nested_cell_json_parse_error`). A selected integer too long
for `int` fails the row (`nested_cell_number_out_of_range`). A leaf list of integers with a null now reaches
the child as integers and a null, not as `float64` with `NaN`, so `hash` and `tokenize` accept it. A child
output of `NaN` or a pandas null is written as JSON `null`; an infinite output fails the row
(`nested_child_non_finite`). A null-free leaf list and an all-float-exact cell give the bytes they gave before.

**Nested target grammar (NESTED-FREEZE, 2026-11-23).** Recorded pre-GA change. `provider_config.target` of a
`nested` column is a closed subset of RFC 9535 JSONPath. It is `$` followed by segments: `.name`, `.*`,
`['name']` or `["name"]` (RFC escapes), `[*]`, `[index]` and `[start:end:step]`. An index is an integer with no
leading zero, not `-0`, within plus or minus 2^53 - 1; a slice start, end and step follow the same integer rules. A step is 1 or more. A quoted name allows only the RFC escapes and no raw control character or unpaired surrogate. Nothing else is accepted: no `..`,
filter, function, union or blank space outside a quoted name, no missing `$`, no dot-quoted name, no quoted name
`*`, and none of the jsonpath-ng extensions (`|`, `&`, `where`, backticks). A target outside the grammar is refused by
`compile_plan` and `run_config_only_checks` with the new plan reason `plan.nested_target_unsupported`. The
message names table, column, config path, character position and form, and shows the target text up to 64
characters (a longer one reads `first 64 of N characters`); it never shows a cell. `nested_jsonpath_parse_error`
stays as the handler backstop when the handler runs without a compiled plan. The engine evaluates the grammar itself (`TargetPath.find`), so what a target selects does not depend on the
any JSONPath library. A name selects a member of an object. `.*` selects the members of an object or the items of an
array, at any depth. A quoted name decodes its RFC 9535 2.3.1.2 escapes. `[*]`, an index and a slice select items of an array only; on an object or a scalar they fail closed with
`nested_target_unwritable_container` (the index case was a bare `KeyError`), and on a null they select nothing. An
index outside an array selects nothing for that branch only. `nested_jsonpath_path_overlap` stays registered and is no
longer raised, because no subset target can match a path and its prefix. The engine no longer depends on jsonpath-ng:
the requirement is removed and `tests/sentry/defects/test_nested_target_choke_point.py` fails on any import of it.

**Nested `rules` form (F07 E3b).** Additive, unreleased: a `nested` column may set
`provider_config.rules`, a list of rules each with `target`, `strategy`, `strategy_config` and an optional
`namespace` (absent means the column's), instead of the single `target` and `strategy`. Setting both is refused
(`nested_rules_and_target_both_set`), as is an empty or non-list `rules` (`nested_rules_empty`), two rules with one
target (`nested_rule_target_duplicate`) and a second `code_set` rule (`nested_rules_code_set_repeated`). The
required-settings rows for `nested` carry an additive `unless_present` path, so a `rules` column is not refused for
a missing top-level target or strategy. At run time every rule matches on the parsed cell before any write; two
rules that reach the same position, or an ancestor and its descendant, fail the column (`nested_rules_overlap`).
Each rule draws on its own identity (the column plus the rule position) while `code_set` evidence and attribution keep the real
column. The draw identity is the rule's position in the list, so reordering rules changes their draws. A
rule is a closed set of keys (`target`, `strategy`, `strategy_config`, `namespace`); any other key, such as
`when`, is refused (`nested_rule_key_unknown`), and a `namespace` that is not a non-blank string is refused
(`nested_rule_namespace_invalid`). A `faker` rule takes its provider from its own `strategy_config.provider`, else
from the column's `provider`; with neither it is refused (`nested_rule_faker_provider_missing`), and a rule that
sets the `provider` key to anything but a non-blank string is refused (`nested_rule_provider_invalid`) with no
fallback to the column's. A rule provider the registry does not know, or that is not poolable, is refused at the rule. The single form
is unchanged and keeps taking the column's `provider`.

- **Locator display (LOCATOR-CREDS, 2026-11):** `decoy_engine.safe_output` exports `scan_locator`,
  `LocatorScan` and `LocatorKind` (not the root `__all__`). `scan_locator(text)` is the one decision
  on whether a file locator carries credentials and what it shows. `LocatorScan.shown` is the input
  with credential spans replaced by `<redacted>` and no other change; `carries_credentials` is
  `shown != text`; `published` is the third-party form (origin only, or `None` to withhold). The
  result for each row of `tests/fixtures/locator_credentials/cases.json` is the contract; the CLI
  vendors that file by hash. A new row may be added, and an existing row's expected value changes
  only with a plan delta.
- **Strict text checks (F31 AC0a, 2026-12-07):** `decoy_engine.safe_output` exports `strict_checks`
  and `strict_checks_enabled` (not the root `__all__`). `strict_checks()` is a context manager for
  tests: a refused `SafeText` build raises `TypeError` inside it, and the earlier state returns on
  exit, also after an exception. `strict_checks_enabled()` is false in a forked or spawned child.
  No code under `src/` calls it. The CLI mint registrar module is now `decoy._safe_slots` (was
  `decoy.cli._mint_callers`); no CLI release registered under the old name.
- **Summary-only coded refusals (F31 V1, 2026-12-20, pre-GA break):** the text of `ExecutionError`
  and its subclasses (`StrategyError`, `DeclaredCastRouteError`, `DeclaredCastValueError`,
  `QuarantineError`, `NativeChunkSchemaDriftError`, `CgroupMappingError`) and of `PlanCompileError`
  (with `NamespaceConfigError` and `DateShiftWindowError`) is the reason registry summary of the
  code, with no `[code]` prefix. `str(exc)`, `args[0]` and `.message` are that one text. A
  `message=` or positional message is accepted and dropped. `.code` is the registered
  `ReasonCode`: a registered symbol keeps its namespace, a plain string is looked up under the
  raising family, and an unknown code becomes `decoy/unregistered_reason`. Fields keep only
  checked values: `.column` and the drift `table` pass `approve_name`, `PlanCompileError.path`
  only when every dotted segment does, `StrategyError.strategy` and `QuarantineError.cleanup_state`
  only from a fixed set, `chunk_index` only as an exact `int`, and drift `detail` is one of
  `columns`, `stored_index` or `type_changed`. A pickled copy keeps the code, text, fields, the
  capacity seal and the tagged reason record. `validate_plan` reports `PlanCheckError.message` as
  the same checked text. Read `.code`, never the message.

### 3.5 Disguises

Disguises are dated/versioned specs (`disguises/`, `disguises/loader.py`,
`disguises/schema.py`). A config pins a disguise version so its output stays
stable. No test yet refuses an edit to a released version (known limit `RGF1-KL-3` in
[frozen surfaces](frozen-surfaces.md)); the loader tests pin only the dated version field and the
bundle set.

**Rule:** **never edit a released disguise version.** Add a new dated version.
Review enforces this until a test does; do not "fix" a shipped disguise in place.

### 3.6 Experimental surfaces

Every public engine name has one of three tiers. **Frozen** names follow sections 3.1 to 3.5 and section 4. An
**experimental** name may change or be removed in any minor release; the change gets a `Changed` or `Removed`
changelog fragment that starts with "Experimental:", and no deprecation window is promised. **Internal** names may
change in any release. The registry is `src/decoy_engine/contracts/stability.py`, and
`tests/sentry/release/test_public_census.py` gives every exported name exactly one tier.

- Section 3.4 freezes `decoy_engine/__init__.py` and `decoy_engine/sdk.py` whole, plus the subpackage names it lists
  one by one. A public subpackage that section 3.4 does not name defaults to internal, unless one of its objects
  is exported by a frozen path or the registry lists the name as frozen or experimental. No name is unclassified:
  each export matches one explicit registry row or one package rule.
  Inside a subpackage that section 3.4 names, a name it does not list is internal too (for example
  `detection.load_detectors`).
- The tier belongs to the object and applies to every path that exports it. A constant is matched by its name and
  its object identity, so `SEED_PROTOCOL_VERSION` has one tier wherever it is exported. Only the paths that section
  3.4 names are a stability promise. Another path to a frozen object, such as `decoy_engine.execution.ExecutionResult`,
  is an internal import path to a frozen object: the object does not change incompatibly, but the path may move.
  `decoy_engine.sdk.FileSource` is an experimental object, and the other `sdk` objects are the same. Since 24zj W2
  the root no longer re-exports the 13 connector classes and constants; `PermanentError` and `TransientError` stay
  importable from the root. `sdk.ConfigError` and `sdk.ConnectorError` are the frozen `errors` objects.
- Everything `sdk.py` defines is experimental: each class or function whose `__module__` is `decoy_engine.sdk`, and
  each constant assigned there, so a new `sdk` name starts experimental. The Faker provider registration functions
  live elsewhere and are listed in the registry by identity.
- Determinism is never experimental. Output bytes made through an experimental surface (a custom provider's values,
  a connector's rows once masked) follow section 3.3. Stored records are frozen whatever the tier of the code that
  wrote them.
- An experimental class or function starts its docstring with `Experimental:`. An experimental constant has no
  docstring, so the docstring of its module starts with the marker and names it. The documentation page for an
  experimental surface carries the marker in its first paragraph. A sentry checks the marker against the registry
  both ways.
- A public package that needs an optional extra may fail to import only for that extra. The census then reads its
  declared names from source and fails on any other import error, on an `__all__` it cannot read, and on a public
  package without `__all__` that is not on the registry's counted list. The census floors are 59 packages and
  1,186 names.
- An experimental surface becomes frozen by moving its registry row and dropping the marker in a minor release. A
  frozen name never goes back to experimental inside a major.
- The CLI package's Python API is experimental too. Its list lives in the CLI repository's `docs/release/versioning.md`.
- The CLI census reads this registry through one seam in `decoy_engine.contracts.stability`: the tier labels,
  `EXPERIMENTAL_MARKER`, `is_experimental_export` and `tier_key`. Both censuses call the two functions and keep no
  copy of the rule. `is_experimental_export` takes a third argument, a function from module name to source text, so the
  caller does the file read and `contracts` does none. Renaming or moving any of these names needs a CLI repin in the same release train.

- `explain_pipeline` returns a `RoutePlan` whose `probe_required` field is true when a run with the same inputs
  would attempt a memory measurement. The plan starts no probe and authorizes no run. When measurement is the only
  chance of admitting a job, the plan is a provisional `full_frame` with the reason that explains the bounded routes
  (for example `fidelity_report_requested`), never `probe_recovered_full_frame`. Routes decided without a
  measurement match the run exactly. The field and this reading are experimental.

The experimental names at 1.0, one per line (the sentry compares this list with the registry):

```text
CAP_DRY_RUN
CAP_INTROSPECTION
CAP_MULTIPART
CAP_RESUMABLE
CAP_SIGNED_URL
CAP_STREAMING
CheckResult
ConnectorConfig
FileMeta
FileSink
FileSource
PermanentError
RunTuning
SDK_VERSION
TransientError
WriteResult
arrow_to_frame
arrow_to_frame_pair
arrow_to_series
atomic_swap_db_providers
explain_pipeline
load_custom_providers
register_faker_list_provider
register_faker_provider
table_to_pandas_exact
unregister_faker_provider
widened_columns
```

### 3.7 What can change in 1.x (the contract notice)

**(a) What can change in a 1.x release, with no deprecation window.**

- The per-route metrics blocks of the run result (the `quality_metrics` keys a route writes, such as
  `out_of_core_<strategy>` and `sequential_<strategy>`) are not a stable contract.
- The reported route value may change. `chunked` may be added and `mixed` may be removed.
- New `when:` functions use call syntax and add no reserved word.

**(b) What stays promised.**

- The nine held `when:` words (`null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith`,
  `endswith`) stay reserved and case-sensitive. A new infix word needs a 2.0 or one of these nine.
- `execution_mode="sequential"` is deprecated. It is still supported in 1.x, and its removal follows the
  deprecation path of section 4.4.

Reason code renames are listed in section 1, and the exit codes are in the CLI table named in
section 3.4. The CLI repository's `docs/release/versioning.md` ("Public surface (the contract MAJOR protects)",
items 6 and 7 of its list of what is not stable) holds the CLI half of this notice and follows these route names.

## 4. The rules for adding a feature without breaking anyone

### 4.1 Additive-only public surface

New parameters are keyword-only with defaults that preserve existing behavior.
Never remove or rename a public symbol, and never change a default that changes
output, without the deprecation path in §4.4. The **engine-stays-narrow** rule
(best-practices §3.3) is your ally: the smaller the public surface, the less you
*can* break. Convenience layers (`decoy.mask`) live in the CLI package, not the
engine.

### 4.2 Format versioning, never mutation

See §3.1. Bump the tag, keep the old reader. Prefer an additive optional field
over a version bump when old readers can safely ignore it.

### 4.3 Determinism is sacred within a major

This rule starts with 1.0; section 3.3 says what holds before it. If a feature *needs* to change derivation (e.g. a better KDF), it is a
major-version project with a migration story, not a feature PR.

### 4.4 Deprecation mechanics (when you must change CLI/API)

The `pre-scan scan` → `pre-scan analyze` rename is the template. To retire or change a
public surface:

1. Keep the old surface working as a shim.
2. Emit a `DeprecationWarning` to stderr (CLI: the exit code follows the CLI exit-code table, see section 3.4).
3. Hold it for **at least one minor release.**
4. Document the removal target version.
5. Add a `CHANGELOG.md` entry (Keep-a-Changelog).

Exit codes stay stable throughout.

### 4.5 The vault is forever

See §3.2. No exceptions.

### 4.6 Platform specifics (when the platform unfreezes)

- Alembic migrations are reversible (up **and** down) and there is a **single
  head** — the gap-closure work already enforces this.
- Ship features dark behind a flag (the `DECOY_ENABLE_ENVIRONMENTS` pattern) so
  code can land before it activates.

### 4.7 Correctness rule, change classes and pandas disagreements

The written rule decides what correct output is ("Output rules" in `strategies.md`).
Pandas output is a parity metric, not the definition of correct. New Rust or Arrow code must
not copy a pandas quirk; quirks already copied stay until their slice changes them. When a
route and the pandas route disagree, the rule
decides. If pandas is wrong and the fix is cheap, fix pandas. Otherwise list the difference
in `tests/parity/SEMANTIC_DIFFERENCES.md`.

Every change to output falls into one of four classes. GA comes with CLI 1.0 (section 1).

| Class | Example | Before GA | After GA |
|---|---|---|---|
| A. No output change (docs, tests, tooling) | a doc rewording | any time | any time |
| B. Output type only, degenerate shapes (empty, zero-row, all-null) | an all-null column typed `float64` becomes `string` | pre-GA correction | next major |
| C. Masked value change | a null group value gets a null key instead of a shared text key | PO approval per change, with its fixed vector | next major, with a migration note |
| D. Function-break or data-loss fix | a job that raises and should complete | any time | any time |

## 5. The decision procedure

Before you change something, find it in this table.

| You want to change… | Frozen? | What to do |
|---|---|---|
| Add a new strategy / detector / report metric | No (additive) | Ship it. Register through the public path. New optional config only. |
| Add `fpe_join_group` to an fpe column | No (additive opt-in) | Permitted under the additive-only rule. A manifest that USES a join group freezes its tweak resolution: if the group name changes or a member is removed from the group, the ciphertext changes and unmask against the old config will not reverse the new output. Treat a group name as part of the masking key for that column. |
| Add an optional field to an existing artifact | No (additive) | Add it; ensure old readers ignore it; no version bump. |
| Change the **shape** of an existing `name/vN` artifact | **Yes** | Mint `name/v(N+1)`, keep the `vN` reader. PO review. |
| Change hashing / FPE / Faker seeding / `derive` | **Yes** | Major-version project + migration story. Not a feature PR. |
| Move the pinned Faker version | **Yes** | Rewrite `output_lock.json` and the DP rows with their tools (section 3.3). Added or newly reproducible pairs and no-longer-calendar-dependent pairs ship in 1.x; a changed digest is major. |
| Change/remove a public Python symbol or default that affects output | **Yes** | Deprecation path §4.4, or major bump. |
| Rename/remove a CLI verb or flag | **Yes** | Deprecation shim §4.4 (one-minor window). |
| Edit a released disguise version | **Yes** | Forbidden. Add a new dated version. |
| Any change to vault read/write | **Yes (forever)** | New version + permanent prior-version reader + PO review. |
| Change a `pipeline.yaml` schema field | **Yes** | Keep old configs valid, or deprecate §4.4. |
| Internal refactor with no surface change | No | Golden + compatibility tests must stay green; if a golden baseline moves, you changed a guarantee — stop. |

If your change is **Yes (frozen)** and you cannot justify a major bump, the
answer is almost always: **make it additive instead.** Most "I need to change X"
turns into "I can add X alongside the old X" with five more minutes of thought.

## 6. How the freeze is enforced (the machinery)

- **Signature sentry** (`tests/sentry/release/test_public_signatures.py`). Griffe compares the HEAD tree with
  the newest release tag. Every parameter, kind, default, removal and base-class break on a frozen or
  experimental name needs a pending `Breaking:` line that names it in backticks. Types and constant values
  are out of scope; golden tests own the values. A reviewed false break goes in `SIGNATURE_EXEMPTIONS`.
- **Golden / determinism snapshots** (the `tests/snapshots/golden` baselines a test
  reads, `tests/unit/determinism/test_derive_vectors.py`,
  `tests/native/test_draw_site_providers_golden.py` with
  `tests/native/test_determinism_goldens.py`) catch **output drift**. A baseline change is a red flag, not a refresh chore.
- **The cross-version compatibility corpus** (`tests/integration/compat_corpus/`).
  Golden tests regenerate artifacts with *current* code, so they do **not** catch
  *format* drift. The corpus freezes synthetic artifacts produced at a known
  engine version and verifies the *current* engine can read and round-trip every
  one. It currently covers two read-back artifact kinds, three artifacts:

  - `decoy-vault/v3` (current) and `decoy-vault/v2` (read-only, kept): each a full
    `load_vault` round-trip plus a tamper bite-test (verifies the guard actually fires on a
    corrupted artifact). The v2 file is never deleted or regenerated; `regenerate.py` carries its
    manifest entry forward.
  - `distribution-snapshot/v1`: full `load_spec` round-trip for each reader branch
    (numeric, categorical, conditioned-joint) plus a `schema_version` tamper
    bite-test.

  Intentionally **not** in corpus scope for now: masked CSV/Parquet output (the
  engine has no owned reader for its own masked output; freezing it would only
  retest pandas/pyarrow), and plan YAML / profile JSON (real cross-version readers
  exist, but these are in-process artifacts today; add them once the platform
  persists plans/profiles to disk for cross-version reuse).

  The corpus is synthetic pre-GA: artifacts carry `synthetic: true` and
  `produced_by_engine_version: "0.1.0"`. At GA, replace or supplement with a real
  (`synthetic: false`) artifact of each read-back kind.
- **`decoy-resume-run/v1` and `decoy-resume-table/v1` samples** (`tests/integration/compat_corpus/resume/`).
  Hand-authored canonical bytes with no `manifest.json` entry, like the run-result fixtures.
  `tests/unit/delivery/resume/test_records.py` decodes each and re-encodes it to the same bytes (the files end in one newline that the test strips).
- **`decoy-run-result/v1` fixtures** (`tests/integration/compat_corpus/run_result/run-result-v1*.json`).
  They live in the corpus directory, in their own subfolder, so the frozen samples sit in one place.
  They are hand-authored reader samples, not artifacts minted by `regenerate.py`: there is no
  producing code to regenerate and they have no entry in `manifest.json`. The manifest-driven corpus
  test does not read them. `tests/unit/run_result/test_model.py` reads the sample and the cross-minor
  variants through `RunResultRead` and refuses them on the write model.
- **`CHANGELOG.md`** records every user-visible change.
- **The regression-gate** runs the above on every PR.

## 7. Versioning policy and the 0.x wrinkle

Per-package independent semver. The CLI pins the engine it ships with; the
engine publishes before the CLI.

**The wrinkle:** under semver, a `0.x` *minor* bump is technically allowed to
break. Users do not read our semver philosophy; they just get broken.
**Decision: the data contracts (§3.1 artifacts, §3.3 determinism) freeze at GA,
with CLI 1.0, and the vault (§3.2) from the first vault a user writes (decided
2026-12-26; see §1).** Until GA a 0.1.x release may break an artifact format or an
output, and the changelog names it.

## 8. When you genuinely must break something

Major version bump + a real migration tool (read old format, write new) + a
deprecation window + a loud `CHANGELOG.md` entry. **Never silent.** A break the
user discovers by getting wrong output is a defect in this process, not an
acceptable cost.

## 9. Pre-flight checklist (paste into the PR description)

- [ ] I read this document.
- [ ] My change is additive, OR it follows the §5 decision for a frozen item.
- [ ] No `name/vN` artifact shape changed under its existing tag (or: I minted a
      new version and kept the old reader).
- [ ] No determinism golden baseline changed (or: I made a reviewed,
      version-gated decision, or before GA a dated entry in this document,
      and said so in the PR).
- [ ] Vault read/write is untouched (or: PO-reviewed new-version + permanent old
      reader).
- [ ] No released disguise version was edited in place.
- [ ] Any CLI/API removal goes through a deprecation shim with a `CHANGELOG`
      entry.
- [ ] The cross-version compatibility corpus still passes.
- [ ] If I touched `run_mask_chunked` or the oracle preflight it shares with
      `run_mask_pipeline_chunked`: both entry points still raise the same error
      for the same rejected config before any chunk beyond the first is read, and
      the pinned output types (§3.4) did not change.
- [ ] If I touched passthrough handling on `run_mask_chunked`: the exception list
      in §3.4 (what a carried column returns that the oracle alters or refuses)
      and the read-set rule still match the code, and the public oracle and
      `run_native_or_oracle_chunked` still convert every passthrough column.

**Pre-GA correction (`unmask` hashes before it restores, decided 2026-12-31).** Breaking for a
caller that passes no `vault_origin`: a value of a full-length `hash` column now comes back only when
the hash of the vault value's normal form, under the hash rule's namespace and the mask key, is the
masked cell. Otherwise the cell stays masked and counts in `left_masked`. `vault_miss` means at least
one non-null cell and no accepted recovery, also when every cell has a vault entry; an empty or
all-null column keeps `vault_reversed_unverified` with both counts zero. The match is of the normal
form, so a vault of another run can give another spelling of one text. `"stated"` and `"proven"` are
unchanged. No reason code changes, and the signatures of `unmask_pipeline` and the vault file API and
the vault format stay as they were.

**Typed reasons for a CSV source that cannot be read (CSV-FAULT-REASONS, decided 2026-12-30).** A CSV source
that cannot be read raises `PipelineValidationError` with a `source_file.*` code and the table in `.table` (as the name
policy shows it; empty for a cloud source that has no table):
`config/source_file.empty`, `config/source_file.not_utf8`, `config/source_file.damaged_compressed` and
`config/source_file.unterminated_quote` are new. A decode failure raised `ExecutionError` with
`runtime/chunked_passthrough_value_unrepresentable`; that code is not retired and keeps its meaning for a carried
column, and it is still raised for a decoder failure the read cannot name. An empty file raised pandas
`EmptyDataError`, an unclosed quote a pandas parser error (or `FileAccessReadError` under a strict policy), and a
headerless file that is empty or ends inside quotes gave `source_file.column_count_mismatch`. A NUL byte, a lone
carriage return and a row with too many fields keep their codes. A row with too few fields is still accepted, and
no file that was read before is refused (short rows changed by CSV-SHORT, below). Pre-GA, this is the dated
entry. No config key, plan hash, artifact shape
or golden baseline changes.

**Truncate reads whole numbers with empty cells (decided 2026-12-27).** A `truncate` column of
whole numbers may hold empty cells: `truncate(3)` on `[60601, 7, empty]` gives `"606"`, `"7"` and
empty. `categorical` refuses such a column with `null_bearing_int_unsupported`. A `truncate` column
with `when:` over an integer or float source is refused by the chunked oracle from the source
schema, before the first chunk, with `gated_string_output_on_numeric_unsupported`, so the split
into chunks does not change the verdict. `run_mask_chunked` raises the same `ExecutionError` with
that code for a source with rows; it raised `PlanCompileError` with
`when_string_output_on_numeric_unsupported`. Pre-GA, this is the dated entry for these changes. No
golden baseline, artifact shape, plan hash or reason code changes.

---

**Words for no value in declared columns (DECLARED-WORDS, decided 2026-12-28).** In a CSV column with a
`logical_type`, the words that pandas reads as empty cells (`NA`, `n/a`, `null` and 15 more) are
text on every reader and route. A number, date or currency column gives such a cell to its
`error_policy`, and a `string` column keeps or masks it. An empty field is null, also in quotes;
`iter_csv_chunks(lexeme_columns=...)` and the profile gave the text `""`. A word in
`sentinel_to_null` is empty, as before. A column without a `logical_type` does not change. Pre-GA,
this is the dated entry; no config key, plan hash or reason code moves.

**Generation route record, per-column routes (GEN-PER-COLUMN S2a, 2026-12-06).** A plan whose
declined columns are all simple held columns (`unique` on a built-in kind, `formula` without
`references`, `derived`, `grouped_series`, `group_key`, same-table `derived_aggregate`,
`categorical` with `condition_on`), in a table that keeps a streamed column, now runs on the streamed
core. `quality_metrics["generation_route"]` reports `streamed` or `resident` for it, and `declines`
lists the held columns. Before, it reported `legacy`. The block keeps its two keys, and `legacy`
still always carries at least one decline. Generated bytes are unchanged; tests compare them with
digests recorded before the change. New runtime code `generation_value_type_mismatch`.

**Gated text categorical has one output type (ENGINE-REPIN--GATED-LARGE-STRING, 2026-12-19).** A
`when`-gated `categorical` column with string labels now leaves every route as `string`, whatever the
gate matches, the pandas storage of the source or the chunk boundaries. Before, a zero or partial gate
over a `large_string` source, or over a pyarrow-backed `StringDtype` column, kept `large_string` on one
route and gave `string` on the other. This joins the `string` pin that §3.4 already gives
native-admissible categorical columns. A column with more than 2 GiB of text is written as several
`string` arrays. A single surviving value over 2 GiB raises `chunked_schema_mismatch`. Masked values
do not change, and no determinism golden baseline changed.

**Faker pool picks stay exact (EXACT-PRODUCED-INTS E5, 2026-12-20).** A `faker` pool of
integers now writes its picks through the shared exact-value boundary. The output type comes from
the whole pool: a signed pool is `int64`, a pool past the signed range is `uint64`, and a pool or a
source with a missing value gives the nullable type of that width in every chunk. Before, the picks
went through a Python list beside the source's missing cells, so pandas read them as `float64` and
rounded integers above 2**53, and a chunk that picked only small values could differ in type from
the whole run. A computed integer draw (`random_int_range`) keeps its declared integer type, also
when every draw is missing. Float `categorical` labels are built with the Arrow type the label kind
names. Text and float pools are unchanged, and the picked slots do not change. Pre-GA, this is the
dated entry for these output-type changes. No golden baseline or artifact shape changes.

**Formula results stay exact (EXACT-PRODUCED-INTS E7, 2026-12-21).** A `formula` column without
draws over a categorical source runs pandas' own category mapping (each category once, in
category order, unused ones included); any other column is evaluated once per physical row, in
order, from the original Python value. The results are built through the shared exact-value entry. A signed integer result beside a null is `Int64` and one past int64 is
`UInt64`; before, pandas read it as `float64` and rounded integers above 2**53. A null-free integer
result is `int64`, and one of 2**63 or more is `uint64`. An integer too large for a float, beside a float, stays an exact object cell in the frame
instead of rounding there; if that mixture is still present when the output table is built, the job
stops with `masked_output_not_convertible` (the delivered column is never a rounded one);
a small integer beside a float is unchanged (`float64` without draws, object
with draws). A list-valued source cell is a value, not a missing cell, and a categorical source is
mapped per category as before, and a one-to-one mapping stays categorical with the same dtype and
category order unless a label would round an integer result (then the recorded results are
expanded to the rows and built exactly). An
empty nullable integer source keeps its object dtype. The per-value draw schedule of MASK-VALUE-KEYED S5 is unchanged, so no seed or
draw vector moves. Pre-GA, this is the dated entry for these output-type changes. No golden
baseline or artifact shape changes.

**Code set failed rows keep their integer (EXACT-PRODUCED-INTS E6, 2026-12-21).** A `code_set`
row whose lookup fails keeps its original cell until quarantine. The handler now builds the column
through the shared exact-value entry, so a failed integer beside a null stays an exact `Int64` (or
`UInt64` past the signed range) instead of a rounded `float64`. Valid rows keep their code, a null
stays null, and an empty chunk is still a `string` column. The row error carries the row index and
the fixed reason, never the cell. Pre-GA, this is the dated entry for this output-type change. No
golden baseline or artifact shape changes.

**Failed cells leave the frame where their row errors drain (EXACT-PRODUCED-INTS E6b, 2026-12-21).**
A cell a handler could not mask is made missing, with no byte of it left in its column, where the
pandas adapters drain the node's row errors. It is no longer a raw value that a later node can
copy. Pre-GA, this is the dated entry for these behavior changes; the `decoy-quarantine/v1` field
set, the `RowError` and `RowErrorRecord` shapes and the golden baselines do not change.

1. On pandas routes the failed cell is missing after the drain, including a direct `run` return
   and the oracle chunk sink. A later `c = b` with explicit null propagation reads null. A resident
   quarantine entry carries the retained original in the failed column and null in the copy. A cell
   that was already missing stays missing.
2. Validators judge the unfiltered output, where the failed cell is missing. A `column_in_set` with
   `params.allow_null: false` can reject a row whose raw value used to pass, and a
   `reconciliation_holds` sum can change when a contribution goes missing. With `validation_fail`
   covered the validator trigger is attributed first; otherwise a failing validator can stop a job
   that used to complete. In the other direction a cell-tier `leak_check` that flagged the raw
   failed cell now passes. The mask error still removes the row or fails the job.
3. Vacating a NumPy integer or bool column gives nullable pandas storage. The physical Arrow type
   stays the same, but the pandas metadata of a published Parquet file can change (`int64` to
   `Int64`, `bool` to `boolean`) and a pandas reader sees that dtype on the surviving rows. This
   was measured as a controlled drain comparison: an `int64` column drained on this change and
   on the base, with the handler stubbed to keep its NumPy integers, gave the same physical
   schema, rows and quarantine JSONL, and only the pandas metadata and readback dtype differed. A
   column whose every cell failed keeps the type its strategy gives a populated column: text for
   `code_set`, `bucket_perturb`, `top_code`, text `date_shift`, text `nested` and a text
   `bucketize` (an integer source included), and the source type for a typed date. A failed cell
   of such a column reaches quarantine in the form it was captured in (a failed bytes cell is
   still written as the bytes object). A strategy that declares no output type, and any unrelated
   all-missing column, keeps the Arrow type the conversion gives it (`null` for an all-null object
   column), as before.
4. A `derived` column with `null_propagation: sentinel` or `default` can raise
   `derived_evaluation_failed` on a newly missing operand, so the job fails before quarantine where
   it used to quarantine the row. The default `explicit_null` propagates null. A
   `derived_aggregate` reads the missing input and its result can change on every surviving row.
   A failed maximum is never written to published rows.
5. Post-mask declared formatting sees null and cannot add a second format disposition for the cell.

**Redact and joint_mask integers stay exact (EXACT-PRODUCED-INTS E4, 2026-12-20).** `redact` (a
nested child, or the fallback for a column Arrow cannot read) and `joint_mask` now build their
output column from the original values. An integer column with a missing cell is `Int64` (or
`UInt64` past the signed range), and a null-free one is `int64` or `uint64`. Before, the result
went through a Python list and pandas read it as `float64`, which rounded integers above 2**53.
This supersedes the TYPE-ROUNDTRIP S2 (2026-12-03/04) and GATED-TYPE-LEAK (2026-12-17) wording that
nested calls keep their earlier behavior: a nested `redact` with `redact_with: 7` on `$.x` now
writes `{"x": 7}` where it wrote `{"x": 7.0}`. Pre-GA, this is the dated entry for these
output-type changes. No golden baseline or artifact shape changes.

**Derived integers stay exact (EXACT-PRODUCED-INTS E1, 2026-12-19).** A `derived` column that
mixes integers with missing values is now `int64` (or `uint64` past the signed range) with nulls.
Before, it was `float64` and rounded integers above 2**53. `derived` reads, comparisons and bounds
use Python numbers, so arithmetic on a `Float32` column runs at 64 bits and comparisons are exact.
Float division by zero follows IEEE on every route. Integers no single Arrow type holds are
refused with `masked_output_not_convertible` or `generation_value_type_mismatch`, naming no value.
Pre-GA, this is the dated entry for these output-type changes. No golden baseline changes.

**Nested integers stay exact (EXACT-PRODUCED-INTS E2, 2026-12-20).** A source list, struct-in-list,
`large_list`, `fixed_size_list` or list-of-lists column whose integer leaf holds a null is now read
with Python integers and `None` in the affected cells. Before, every cell of such a column was
`float64` and integers above 2**53 were rounded. Nested formula output on those cells follows the
source integer type, not `double`. `list_view` and `large_list_view` columns are rebuilt as lists
before conversion, because pyarrow 24 read a sliced view as `None`. The two type-roundtrip drift
entries for shuffle over a nullable nested integer column are removed, because the output now
matches the source. Pre-GA, this is the dated entry for these output-type changes. No golden
baseline or artifact shape changes.

**Scan scores count every identifier detector (QA-SCAN-SCORE-1, 2026-12-26).** `pii_score` counted
only ten of the 25 built-in detectors, so a column of card numbers, addresses or IBANs scored at most
0.15 and `pii_candidate` was false. Each detector now states an identifier class and the score reads
it. The two values can rise in a new `scan-set/v1` or profile document; none falls. An `icd10` match is
still reported and does not raise the flag, because plain keys such as `C001` have the same form. A drift check
against an older baseline can report the rise, and `pre_scan` with `on_findings: fail` can refuse a
run that leaves such a column unmasked. Pre-GA, this is the dated entry for this change. No field,
artifact shape, detector match, plan hash or reason code changes, and one test golden moves
(`tests/fixtures/profile_full_frame/profiles.json`, two scores).

**A read keeps the proven type of a gated nested write (EXACT-PRODUCED-INTS E3, 2026-12-20).** A
gated write of a list, struct-in-list, `large_list`, `fixed_size_list` or list-of-lists integer column
proves the column's Arrow type. A later node that only reads the column used to drop the proof, so the
job refused with `masked_output_not_convertible` (an unsigned value above the signed range beside a
null) or delivered the wider inferred type (`list<int32>` came out as `list<int64>`). The output now
keeps the proven type and takes every value from the final frame. A cell that is a float, a bool, an
integer outside the proven width, of the wrong fixed length, or a struct with a key the type does not
name is refused with the same reason, naming the column and no value. Maps, list views, dictionaries
and structs with a non-integer field are unchanged. Pre-GA, this is the dated entry for this
output-type change. No golden baseline, artifact shape, plan hash or reason code changes.

**Refusal record names its counts (MEMLIMIT-REFUSE M5e, 2026-12-18).** The reason record of
`runtime/fk_sequential_capacity_exceeded` now carries the three counts `lower_bound_bytes`,
`budget_bytes` and `host_limit_bytes` and reports phase `resolve` (it reported `unknown`), so a
`decoy-error-v1` document shows `reason.phase: "resolve"`. The registry allows `resolve` for this
reason beside its earlier phases. The message text, the code and the exit status do not change.
`tag_exception` gains an optional `context` keyword and `SafeCount.memory_fit_counts` is a new
typed output helper for the CLI; both are additive. No frozen artifact shape changes.

**Pre-GA refusal added (day bounds, OPTION-VALUE-RULES, 2026-12-25).** `min_days`, `max_days` and `jitter_days` of
`date_shift`, `min_days` and `max_days` of `text_mask`, and `min_days` and `max_days` of `windowed_date` are exact
integers of at most 36,500 days from zero. A boolean, a float, a string, a null bound and an `int` subclass are
refused; a null `jitter_days` means absent. A `date_shift` or `text_mask` window of (0, 0) is refused, `jitter_days` is at least 1, and a `windowed_date`
column that is its own anchor refuses the window (0, 0). The codes are `plan/date_shift_window_invalid`,
`plan/windowed_date_days_not_int`, `plan/windowed_date_window_out_of_range`,
`plan/windowed_date_self_anchor_window_zero` and, at native admission, `route/date_shift_window_zero`. This paragraph
replaces the sentences of the 2026-11-19 `DATE-SHIFT-JITTER` paragraph on bound conversion and on the bound
limit, and the 2026-11-20 sentence on the `windowed_date` bound limit. Re-check: every config that writes
a day bound as anything but a plain integer, or past 36,500, or a window of (0, 0), and every `text_mask` pair written
high first: a reversed pair is swapped (change class C, section 4.7).

**Pre-GA refusal added (joint_mask columns, OPTION-VALUE-RULES, 2026-12-25).** A `joint_mask` `columns` list holds
non-empty column names, each once, includes the column that declares the strategy and names only declared columns of
that table; on a foreign key child it holds no column that nothing else masks, and a second child key column counts as masked only when its parent key is (`plan/joint_mask_columns_invalid`). `joint_mask` as a `nested` child is refused
(`plan/joint_mask_unsupported_in_nested`). `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse both.
Re-check: every `joint_mask` entry whose list names a column the table does not declare or omits its own column, and
every `joint_mask` group declared on a foreign key child.

**Pre-GA refusal added (config containers, OPTION-VALUE-RULES, 2026-12-25).** In a config passed as a mapping,
`tables`, a table's `columns`, `generate_columns` and `transforms`, `relationships`, a relationship's `children` and
each key `columns` are lists (`list` or a subclass), and table, column and relationship entries are mappings (`dict`
or a subclass). A `provider_config` is a mapping. A null container means absent. Anything else is refused with `plan/config_container_invalid` by `run_config_only_checks`,
`compile_plan`, `run_pipeline`, `run_mask_chunked`, `run_mask_pipeline_chunked` and `estimate_job_capacity`;
`estimate_job` returns an unpriceable estimate. A YAML or JSON load and `PipelineConfig.model_dump()` give these
types. Re-check: configs built in Python with tuples, sets or iterators.

**Pre-GA refusal added (free-text and nested options, TEXT-REDACT-OPTIONS, 2026-12-26).** A `text_redact` column or
`nested` child holds only `token` (a string), `label_token` (`true` or `false`), `detectors` (null or a list of
built-in span detector ids) and `ner` (null, `true`, `false`, or a non-empty mapping of `model` and `entities`). Types
are exact. A `text_mask` column or child holds only the option keys it reads, its `ner` follows the same rule, and
`unmatched_span_policy` and `sub_floor_span` hold one of their documented choices or null. A
`nested` `provider_config` holds only the keys of its form. The codes are `config/mask.text_redact_option_invalid`,
`config/mask.text_mask_option_invalid` and `plan/nested_key_unknown` at plan compile, and `runtime/text_option_invalid`
from a handler reached without compile. The route reasons `route/text_redact_token_not_string` and
`route/text_redact_detectors_malformed` stay registered and are no longer produced. A config the rules accept keeps
its output (class A, section 4.7). Re-check: every `text_redact` option value, and every unknown or misspelled key of a
`text_redact`, `text_mask` or `nested` column.

**Pre-GA refusal added (unknown strategy options, CLOSED-OPTIONS, 2026-12-26).** A mask column's `provider_config`
and a `nested` child's `strategy_config` hold only the options the strategy reads. A `faker` column also takes the
options of its provider, a `composite_custom` bundle item holds only `column`, `provider` and `config`, and the
`bounds` of a `derived` column hold only `min` and `max`. Any other key is refused with `plan/strategy_option_unknown`
by `run_config_only_checks`, `compile_plan` and `run_pipeline`, before any value is masked. The options of a provider the caller
registered or rebound are not checked; `run_config_only_checks` gains an optional `registry` for them. `pool_size` and
`locale` are not options of a composite provider: its generators use a fixed pool size and locale. A
composite member takes the options of its composite only. Options that are not a mapping are refused with the same
code, and a `pool_size` that is not an integer with `plan/pool_size_not_integer`. Unknown keys of `text_redact`,
`text_mask` and `nested` keep the codes of the entry above. A config the rule accepts keeps its output (class A,
section 4.7), its plan hash and its artifacts. Re-check: every `provider_config` and `strategy_config` key against `docs/strategies.md`,
"Unknown options" and the section of the strategy.

**Pre-GA refusal added (option values, OPTION-VALUES, 2026-12-28).** `run_config_only_checks`, `compile_plan` and
`run_pipeline` accept only these values, on a column and on a `nested` child. `geo_generalize`: a `type` of `zip` or
`lat_lng`, a `cascade` of its levels that ends with `suppress`, and a `k_threshold` that is a whole number of 2 or more.
`fpe` `preserve_separators` and `validate_luhn`, `truncate` `from_end` and `code_set` `chapter_preserve`: `true` or
`false`; without a `checksum`, `validate_luhn: true` needs a charset of digits. `code_set`: a shipped `code_set` or a
name with a `customer:` source, and a `mode` of `mask` or `gen`. `bucket_perturb` `bucket`: `week`, `month` or `quarter`.
`categorical` `weights`: one number for each category. `joint_mask`: `columns` that are given, a `reference` that is a
shipped `joint_mask` table or a `customer:` file, and a text `key_by` that names a declared column in mode `mask`.
`faker` `locale`: one that the provider has. Types are exact, so a number or boolean in quotes is text. The table "Option values" in
`docs/strategies.md` has the defaults and what a null means. A null `provider_config` is an empty one, and a required
option is also reported when the column has none. A value that breaks the rule is refused before any value is masked,
with its own `plan` reason or with `plan/strategy_option_value_invalid`. `GeoGeneralizeConfig.from_dict`,
`CodeSetConfig.from_dict` and `validate_joint_mask_config` follow the same rules. The options of a provider the caller
registered or rebound are not checked. An accepted config keeps its output (class A, section 4.7), its plan hash and its
artifacts. To migrate: run `decoy validate`, write numbers and booleans without quotes, and set each reported option to
a value from the table.

**Pre-GA refusal added (more option values, OPTION-VALUES, 2026-12-28).** The rule of the entry above also covers
`fpe` `charset`, `checksum` and `fpe_join_group` (a `nested` child too, which counts as a member of a group);
`truncate` `length`; `hash` `truncate`; `code_set` `corpus_source`; `bucketize` `format` and `declared_integer_output`;
`date_shift` `group_by`; `grouped_series` `group_by`, `order_by`, `start`, `step` and `max_step`; `group_key` `group_by`,
`length` and `prefix`; `text_mask` `token`; `derived` `expression` and `bounds`; `derived_aggregate` `column` and
`windowed_date` `anchor`. It covers the options of the built-in providers too, except `person_dob` `tzinfo`: on a `faker`
column, a composite group and a `composite_custom` bundle item. The tables "Option values" in `docs/strategies.md` have the
valid values, the defaults and what a null means. `GroupKeyConfig`, `GroupedSeriesConfig`, `DerivedConfig`,
`DerivedAggregateConfig` and `WindowedDateConfig` follow the same rules in `from_dict`, so a `bounds` side
that is a boolean, and a name other than `min` and `max`, is refused on a generated `derived` column as well. An accepted config keeps its output (class A, section 4.7), its plan hash
and its artifacts, with one change of class C: `person_email` with `domain` or `safe` draws with Faker when the `mimesis`
extra is installed, so the domain or the safe domains are the ones the config asks for. To migrate: run
`decoy validate`, write numbers and booleans without quotes, give lists as lists, and set each reported option to a value
from the tables. Pre-GA, this is the dated entry for these changes.

**Pre-GA addition (whole numbers read as text, READ-AS-TEXT, 2026-12-28).** Additive. A Parquet source
(`file`, `s3` or `gcs`) takes `read_as_text`, a list of columns stored as an integer or as a decimal with scale 0.
Every reader of the source gives such a column as Arrow `string`, the digits of each value, before any pandas step.
`LazySource` and `SubsetSource` gain the keyword-only field `read_as_text`, and `iter_parquet_chunks` the keyword-only
argument. The files that `run_subset` writes hold the column as text. Another stored type, or a supplied table, loader
table or chunk that holds a declared column as a number, is refused with `source_file.read_as_text_unsupported`; a name
that the source does not have is refused with `source_file.declared_column_missing`. `pipeline_config_hash` covers the
declared columns per table when there are any, because they change masked values; it does not cover where the source is.
An absent key, `null` and an empty list mean the same, stay out of a config dump, and leave the dump, the config hash
and the plan hash of an existing config as they were. No determinism golden, reason code or artifact shape changes for a
config without the key.

**Pre-GA refusal added (key types of a relationship, KEY-TYPES, 2026-12-28).** A relationship whose two ends
hold types that never have an equal key is refused with `plan/relationship_key_types_differ`: a number against text,
binary against anything else, a date against a timestamp, a timestamp with a time zone against one without. Each column
of a composite key is judged. `run_config_only_checks` and `compile_plan` refuse it when they know both types, a
generated column's included where the config fixes it. A `subset:` run gives this refusal before the subset's own
rules. Every runner judges the tables it is given before it masks the child table: `run_pipeline`,
`PandasExecutionAdapter.run` and `run_sequential`, and the out-of-core runner. `run_sequential` knows the type of a
derived key only when it loads the table, so earlier tables are masked by then: a `TransactionalSink` publishes nothing,
and a plain callable sink keeps what it was given, as for every later failure of that route. The refusal holds for
every orphan policy, so under `remap` such a pair can now have this reason in place of
`out_of_core_fk_key_dtype_unsupported`. The error's `path` is the column to change and `reference` the other end. A
column of unknown type and an all-empty column with no type are not judged. `SourceFacts` gains the field
`handed_over`, the tables that a caller supplies as Arrow data. The compile warning `plan/namespace_key_types_differ`
is additive. A config that is accepted keeps its output, plan hash and artifacts. To migrate, make the edit that the
error names: `read_as_text` for a whole-number column of a Parquet file, and for every other source the one in
`docs/relationships.md`.

**Pre-GA refusal added (types in a `when:` condition, WHEN-TYPES, 2026-12-28).** A `when:` that compares a
text column with a number, or a number column with quoted text, is refused with `plan/when_literal_type_mismatch` by
`run_config_only_checks`, `compile_plan`, `run_pipeline`, `run_mask_chunked` and `run_mask_pipeline_chunked`. It holds
for each comparison and each item of an `in` or `not in` list, whatever `and`, `or` or `not` surrounds it. A CSV
column with no `logical_type` is text, and a fixed-width column has the type of its layout. Columns of unknown type are not judged (the entry below names the other types). A type
that is not known at compile is judged on the values, before that table gives output. A stream of chunks is judged by
its known schema before the first yield, and is refused at the chunk where the type changes, after the chunks before it
were yielded. A per-table entry judges only the table whose source it knows. The check is the last of a compile, so each
older refusal keeps its place. `PlanCompileError` gains the field `reference` (keyword of the constructor, default None), here the
compared column, None for a name that is not safe to print; the text holds no name, condition or value. `run_config_only_checks` gains an optional `sources: SourceFacts`,
read by its column shape checks too. Additive: the default gives the former result. A config the rule accepts keeps its
output (class A, section 4.7), its plan hash and its artifacts. Re-check: each `when:` with an unquoted number over a
CSV column, and each with a quoted number over a Parquet number column.

**Pre-GA change (dates and the other types in a `when:` condition, WHEN-DATES, 2026-12-28).** A quoted day written
`YYYY-MM-DD` compares with a `date` column on every route, and selects the rows it selects on a timestamp column with no
time zone. A day or time past the year 2262 compares exactly on a date or timestamp column, alone and in a list.
`plan/when_literal_type_mismatch` of the entry above also refuses: a text column with `True` or `False`, a boolean
column with quoted text, a date column with anything but a real day, a timestamp column with a text that is no time, a
time with an offset on a timestamp with no zone and one with no offset on a zoned timestamp, and every literal on a time
or binary column. An empty text on a timestamp column selected the blank rows and is refused. Lists, structs, durations
and columns of unknown type are not judged. Class D of section 4.7 for the dates; every other condition the rule accepts
keeps its rows. No plan hash, artifact shape or config key changes. Re-check: each `when:` over a date, timestamp, time,
binary or boolean column, and each `== True` over a CSV column.
A blank cell counts the same in every storage form: `!=`, `not in` and `not (...)` select it, also in a pandas nullable
`string`, `boolean` or `Float64` column (Parquet written by pandas), where a missing answer selected nothing (class D).
Re-check: each `not (...)` over such a column.

**Pre-GA refusal added (types in table transforms, TRANSFORM-TYPES, 2026-12-28).** A `filter` or `derive`
expression that compares a column with a literal of another type, or calculates with a text column, is refused with `plan/expression_literal_type_mismatch`: by `run_config_only_checks`, `compile_plan` and
`run_pipeline` when the type is known (`PlanCompileError`, `path` `tables.<table>.transforms[<n>].expression`,
`reference` the column), else on the values with `runtime/expression_literal_type_mismatch`, before the table gives output (`TransformError`, `column`). A transform
reads the source before the declared cast (changed by the entry below). Additive: text joins to text with `+` in both expressions; that raised
`derive_expression_error` or `filter_expression_error` (class D, section 4.7). Every other expression keeps its result.
No plan hash, artifact shape or config key changes. Re-check: each `filter` that compares a CSV column with an unquoted
number, or a Parquet number column with a quoted one; with `!=` or `not in` it kept every row; and each such `derive`, which gave one value in every row.

**Pre-GA change (whole numbers in table transforms, TRANSFORM-INTEGERS, 2026-12-28).** A `filter` or `derive` expression
calculates whole numbers in 64 bits, with or without an empty cell. The result of `+`, `-`, `*`, `//`, `%`, `**` and a sign over
operands that all hold whole numbers or truth values, a call such as `v.fillna(0)` among them, is exact: `int64`, or `uint64` for a result above the
`int64` range. `//` rounds down, and `%` gives the remainder that belongs to it. Truth values alone (`b + b`) are no calculation of whole numbers. A result that fits neither type, a division by zero with `//` or `%`,
and a column of whole numbers to a negative power are refused with `derive_expression_error` or `filter_expression_error`, before the table gives output. Class D. A `derive` over a nullable
column narrower than 64 bits is `int64` where it had the type of the column, and one over a `uint64` column is `int64` or `uint64` where it could be
`double`. A `derive` that copies a column keeps its type. Additive: a number before `//` (`7 // v`). No plan hash, artifact shape or config key changes. Re-check:
each `derive` or `filter` that calculates with a whole-number column of a Parquet source.

**Pre-GA change (declared types in table transforms, DECLARED-VIEW, 2026-12-28).** A `filter`, `derive` or `sort` reads a
source column with a `logical_type` through a typed view, with the parser, sentinels and `error_policy` of the declared
cast. It read the text (class D, section 4.7). The table and the cast after the transforms do not
change: the cast counts and quarantines the rows that are left, and a transform on the typed column can leave other rows. A comparison of such a column with text is refused with the codes of the entry above, and so is a text
column beside a column of another type. A decimal column compares with a literal as the decimal that is written, in a
`when:` too (class D: `price == 1.10` selected nothing). No plan hash, artifact shape or config key changes. Re-check:
each table with a `logical_type` and a `filter`, `derive` or `sort` on the same column, and each condition over a decimal
column with a fraction.

**Pre-GA refusal added (columns made by a transform, DERIVE-ENTRY, 2026-12-31).** A `derive` target that reaches
the output needs its own entry under `columns` when its expression reads, directly or through other derives, a column that
is not plainly unchanged: one with a rule, with any key of a `passthrough` entry besides the declared-type keys, dropped
later, named by a relationship, or written by another entry. Without the entry `run_config_only_checks`, `compile_plan`,
`run_pipeline`, `apply_table_transforms` and `run_sequential` refuse with `plan/derived_column_needs_entry`
(`PlanCompileError`, `path` `tables.<table>.columns.<column>`, `reference` the column). Class D of section 4.7. An entry
`passthrough` keeps the values as made; `run_pipeline` then returns the warning `derived_passthrough_of_hidden`, and the
new public function `decoy_engine.verification.derived_target_notices(config)` returns the same warnings without running; it refuses a name that
reads as a credential. `PandasExecutionAdapter.run_sequential` returns the warnings too. `apply_table_transforms` gains
the optional keyword `registry`, the provider registry of the job. No plan hash, artifact
shape or config key changes. Re-check: each pipeline with a `derive` transform.

**Pre-GA refusal added (aggregates by column type, AGGREGATE-TYPES, 2026-12-31).** A `derived_aggregate` refuses with
`plan/derived_aggregate_needs_type` (`PlanCompileError`, `reference` the source column) when its `op` cannot calculate
with what the column holds as it is read: `sum` and `mean` take numbers and truth values, `min` and `max` also dates and
times, and `count` takes every column. The rule holds for mask and generate. `run_config_only_checks` and `compile_plan`
refuse it where the config fixes the column's type: a source column with no rule of its own and no transform,
relationship or other rule that writes it, whose type a declaration, a CSV source or a known schema gives. Otherwise
the run refuses it before the table gives output. Class D of section 4.7. No plan hash, artifact shape or config key
changes. Re-check: each `derived_aggregate` over a CSV column or a text column.

The same entry changes output. A generate `derived_aggregate` reads the values of a source column whose generator
declares a number result (`sequence` without prefix, suffix or padding, a number `faker_type`) as numbers; the source
column keeps its bytes. A `sum` over the counter 1, 2, 3, 4 is 10, where the column held the text `1234`, and its type
is a number type; `mean`, `min` and `max` compare and calculate numbers. Digests that move, and only these:
`same_table_date_and_scalar_aggregate` (resident and pinned) and `held_derived_aggregate_first`, `_middle` and `_last`.
A declared `output_type` of `int` or `decimal(n)` makes the aggregate calculate with the numbers, whatever generator
made the text, and a value that does not convert raises `output_type_cast_failed`. `min` and `max` take the dates of a
`windowed_date` column or of one with `output_type: date`, as the text they are; `sum` and `mean` refuse them. Text
with no declared type is refused; `count` takes it.

A mask aggregate leaves blank cells out, in a date or dictionary column too. A `sum` of whole numbers is exact; a total
outside the signed 64-bit range (unsigned for an unsigned source) is refused with
`plan/derived_aggregate_total_out_of_range`, where it wrapped to another number. A source column with a declared
`output_type` is read as the job writes it.

**Pre-GA refusal added (composite bundles, SYNTHETIC-IDS, 2026-12-28).** `run_config_only_checks`, `compile_plan` and
each run entry refuse a `composite_custom` bundle that a run cannot draw: an unknown provider, a provider with no pool, a
composite inside a bundle, more than 4 items, or an item with a missing or wrong `column` or `provider`. They also refuse a
`nested` column in the single form whose child is `faker` and that names no `provider`
(`plan/nested_rule_faker_provider_missing`), and a `faker` child with a composite provider
(`plan/non_poolable_provider_with_pool_backend`). Such configs stopped at the run before, as soon as there was a value to
mask. To migrate: name a provider that has a pool, and for the single form name it on the column. An accepted config keeps
its output (class A, section 4.7), its plan hash and its artifacts.

**Pre-GA change (the environment of an isolated run, CHILD-ENVIRONMENT, 2026-12-29).** The child process of
`run_pipeline_isolated`, and that of the memory probe of `run_pipeline`, get the variables of a fixed list. The list is in `execution/isolated/_environment.py`, with a reason for each name. Every
child gets the settings of Python, the shared library loader, the temporary folder, the locale, the time zone, the memory
allocators, Arrow, numpy, numexpr and polars, and `DECOY_ML_DISABLED`, `DECOY_PACK_REQUIRE_SIGNATURE` and
`DECOY_NATIVE_MASK_THREAD_KNEE`. A child can get these credentials, and only when its job asks for them: the variable that
`mask_secret_ref: env:NAME` names; the variable that `credentials_ref: env:NAME` of a source names; `DECOY_PACK_SIGNING_KEY`
when the post-scan uses the `classifier` detector; `AWS_*`, `BOTO_CONFIG` and one proxy setting of the AWS client for a source of type `s3`; and the variables that
the Google client reads for its sign-in and project, `NETRC` among them, for a source of type `gcs`. A cloud source also adds the proxy and
certificate settings, because the child checks the columns of the source again. A proxy address can hold a password. The type
of a target adds nothing, because the parent publishes. The names are exact, except `AWS_*`. To migrate: a GCS sign-in through
an AWS identity needs a credentials file, because a `gcs` source does not add `AWS_*`. A job that needs another variable runs
with `isolate=False`. Output, plan hash and artifacts are unchanged.

**Pre-GA refusal added (registered functions in an isolated run, ISOLATED-FUNCTIONS, 2026-12-29).**
`run_pipeline_isolated` with `isolate=True` refuses a job that draws from a function registered with
`register_faker_provider_v2` or `register_faker_provider`, or from a word list of `load_custom_providers`, with
`plan/isolated_function_not_carried`. The child process does not have the function. The check covers a mask column, a
`nested` child, a bundle item, a composite whose own names it draws, and a generated column. To migrate: call `run_pipeline`,
pass `isolate=False`, or remove the function. A job can be refused although it would not draw from the function, in two cases:
a function for an optional pool of `composite_person` that the job does not ask for, and a generated `faker` column whose own
locale has the type while the default locale does not. The same edit helps there. The memory probe of
`run_pipeline` does not measure such a job; the run then takes the route for a job of unknown size.

**Pre-GA change and refusal added (options of a composite group, GROUP-OPTIONS, 2026-12-29).** An option of a
`coherent_with` group counts on whichever column of the group it stands. Before, a run read the options of the first column
only. A config whose later column writes an option that the first column does not write gets that option now. Its masked
values change once, and with them the default namespace of the group and the plan hash (class C, section 4.7). To keep the
old values: remove the option that had no effect. A default value on a later column changes the plan hash and not the cells.
When the first column of the group is a part of a composite foreign key, the plan seed of the next column gets the options of
the first one too, so the plan hash changes when the next column did not write them. Before, only the seed of the first
column held them. A run of such a job is refused as before, with
`plan/relationship_key_order_unsupported`. `run_config_only_checks`, `compile_plan` and each run
entry refuse a group that writes one option with two values, with `plan/composite_wiring_inconsistent`: `path` names the
second column and `reference` the first. Such a config ran before with the value of the first column. To migrate: write the
option on one column, or the same value on both; a `keep` list is the exception and stays on every masked member of an address group. An option value is judged beside the options of its whole group, so an
`email_format` that takes a character which a configured domain of another column does not have is refused with
`plan/strategy_option_value_invalid`. A foreign key between two groups compares the options of the whole groups: equal options
on different columns are accepted now, and different options are refused with `plan/relationship_child_rule_differs` also when
they stand beside the key column. To migrate: write the options of the parent group on the child group. The check
`composite_coherence` of `post_validation` reads the `email_format` of the group; before, it reported a right
address as incoherent when the part before the `@` was not `first.last`, as with `{last}@{domain}`. A group with its options on the first column only, or with the same options on every column, keeps
its output and its plan hash, except in the foreign-key case above. `keep` keeps its own rule.

**Pre-GA change (memory cap of the isolated child on macOS, MAC-PROBE, 2026-12-31).** A hard cap needs Linux. On macOS
`run_pipeline_isolated` with `mem_cap_bytes` refuses with `runtime/isolated_memory_cap_unsupported` before a child starts,
and the sample probe runs without a cap. On macOS the probe now returns a measured number, so it can admit or refuse a
job. On Linux nothing changes. No plan hash, artifact shape, output value or config key changes.

**Pre-GA correction (short CSV records are refused, CSV-SHORT, 2027-01-01).** Breaking, no shim and no
setting: a record of a headed CSV that is not blank and has fewer fields than the header is refused
by every CSV read. Before, it was read with empty last
columns. A headerless file was already refused. The bounded Arrow reader (`iter_csv_chunks`) answers a
short record with `csv_malformed`, the other readers with `source_file.column_count_mismatch`, whose
message names the record, the line and both counts. A read of the first rows checks those rows only. No config key, plan hash, artifact shape,
vault format or golden baseline changes.

**Pre-GA change (no refusal of a linked job on an estimate, LINKED-NOTICE, 2027-01-01).** With byte-estimate routing on,
no `source_loader` and a known memory limit, a linked job that no bounded route can run and that no estimate shows to
fit is held whole and sends the memory notice. The one refusal left for it is a single input table that the engine can
see, before reading it, is over the limit. This rule changes no job that ran before it: each keeps its route, reason, notice and floor. The
`full_frame_reject_rows` rule is unchanged. No plan hash of another job, artifact shape, output value or config key
changes.

**Pre-GA change (one memory notice, and two refusals lifted, MEM-NOTICE, 2026-12-31).** A job that holds its data and
may need more memory than there is sends `route/memory_may_not_fit`, and records `quality_metrics["memory_notice"]`
and `RoutePlan.memory` (`need_bytes`, `limit_bytes`, `limit_is_container`). `RoutePlan.memory_notice_due` says whether
the run sends it, and `RoutePlan.memory_notice_provisional` says the run may differ (no `sink` given where one could make
the route stream, or a pending measurement that could lift the notice). A text column with empty cells now has `avg_length` and `max_length` in the profile. The warning `fk_sequential_fit_unverified` is no longer
sent. A linked job that the byte estimate judges, with a key cycle or with `fidelity_report` or `post_validation`, is
no longer refused because the estimate does not fit; it runs and sends the notice. It is still refused when its proven
bytes are over the memory limit (`runtime/fk_input_exceeds_memory`; the routing budget never refuses it), when a measured probe peak is far over the limit, with a token vault,
or with no price or no known memory limit. A caller that runs the engine for a person (the command line) must show the
notice before it takes this version: print the event, show `RoutePlan.memory` when `memory_notice_due` is set, and drop
any text for `fk_sequential_fit_unverified`. Known limits: `explain_pipeline` reads what it read before, which with the resident fallback includes the whole table. The notice can come after the pandas copy a resident transform makes. A mixed generate-and-mask job and a sequential job without a sink are not priced for the output they keep. The price counts characters where text takes more than one byte for each, and it may read a Parquet footer a second time. No plan hash, artifact shape,
output value or config key changes.

**Pre-GA correction (one output_format on both ends of a link, LINKED-DATE, 2027-01-01).** Breaking, no
shim: a relationship whose parent and child column do not declare the same `output_format`, or where
only one declares one, is refused when the plan is compiled, with
`declared_type_strategy_incompatible`. A job whose two ends write the key the same way joins as before.
No config key, plan hash, artifact shape, vault format or golden baseline changes.

## Pre-GA corpus action item

The cross-version compatibility corpus (§6) exists and runs in CI, covering
`decoy-vault/v2`, `decoy-vault/v3` and `distribution-snapshot/v1`. Before GA: capture a real
(`synthetic: false`) artifact of each read-back kind at the `0.2.0` cut and
add it alongside the existing synthetic fixtures. The corpus cannot be
retrofitted after users hold artifacts we no longer have fixtures for.

## Cross-references

- Engineering best practices §8 (pre-GA/post-GA), §3.3 (library stays narrow):
  `decoy-platform/docs/guides/engineering-best-practices.md`
- Determinism contract: `decoy-engine/docs/determinism.md`
- Roadmap versioning lock: `decoy/docs/ROADMAP.md` section 5.5, the versioning freeze at V1
  (https://github.com/decoy-data/decoy/blob/main/docs/ROADMAP.md)
- This document should be linked from each repo's `CONTRIBUTING.md` and named as
  a required pre-read in the PR template.
