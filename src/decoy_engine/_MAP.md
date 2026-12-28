# decoy_engine package map

One line per package or module. The full navigation map with history is
`CODEMAP.md` at the repo root; this file is the quick in-package index and a
sentry (`tests/sentry/test_package_map_paths.py`) asserts every path here exists.

| Path | What lives here |
|---|---|
| `__init__.py` | Public API (`__all__` is the contract) |
| `config/` | `PipelineConfig` and the source/target/table/relationship models |
| `config/policy/` | The pipeline `policy` block: selector grammar, 5-level precedence, pure expansion, prohibitions and the `policy-expansion/v1` explanation (F16; wired into `PipelineConfig` in slice E3) |
| `plan/` | `compile_plan` -> frozen `Plan`, seed envelope, plan-time checks; `plan/checks/_joint_mask.py` checks `joint_mask` column lists; `plan/checks/_containers.py` holds the config container rule |
| `plan/_output_type/` | The declared output type of a masked column, from the config and the source schemas (`mask_output_types`); internal by path, no caller |
| `execution/` | `run_pipeline` spine, routes (full-frame oracle, unified slice, chunked dispatcher, sequential and out-of-core FK), strategy handlers, native companion bridge, transactional sink, capacity |
| `progress.py`, `_progress_events.py` | Progress contract: `ProgressSink`, the channel, value-free versioned events (`_progress_events.py` holds the event types and serializers), `use_progress` |
| `_canonical/` | The one canonical JSON owner: `canonical_json_bytes` (digests) and `seed_fingerprint_bytes` (the frozen seed form); `_strict_spec.py` holds the strict persisted-reader specs the publication descriptor and the resume records share |
| `_capacity/` | `unique_capacity_ok`, the one UNIQUE domain-versus-rows rule config and generation both read |
| `_run_threads/` | `run_native_threads` and `run_native_threads_budget`: the thread count the current run resolved, in a ContextVar, read by the index draws in `generation` and the FF1 pool in `execution`. A foundation leaf that imports nothing from the engine |
| `_mountinfo/` | The one parser of `/proc/self/mountinfo` records (`records`, `parse_record`, `unescape`), read by the cgroup probe and the mount-aware tree removal in `fileaccess` |
| `_config_text/` | Config refusal text foundation: `config_refusal` builds the text and `path` key of every loader refusal from a position, a closed problem and a closed expected type, and `read_config` turns a read or parse failure into one. A sub-package because the engine root is at its fan-out cap and `safe_output` imports pyarrow |
| `_duckdb_read/` | The one reader of a single DuckDB row (`fetch_row`, `fetch_scalar`); drains the result so DuckDB 2.x can register again |
| `_nested_json/` | Nested JSON cell foundation: `nested_children` (`_rules.py`), the one reader of a nested column's child strategy and config, used by the plan checks, the secret requirements, column access, the multi-table runner and the nested handler |
| `reasons/` | The versioned reason-code registry (`ReasonSpec`, `ReasonRecord`, one catalog module per namespace) |
| `publication/` | F22 output publication: the `decoy-publication/v1` descriptor codec and `result_id` (`_descriptor.py`), request and receipt types (`_types.py`), judge and bind (`_publish.py`), the sink state table (`_sink_state.py`), the managed `LATEST` pointer (`_current.py`), the run-folder delivery stage (`_stage.py`: `reserve`, `complete`, claim, seal check); vault ordering arrives in a later slice |
| `run_result/` | The `decoy-run-result/v1` run record: write and read models, value-free types, `derive_outcome`, `_project.py` (`project_tables`, the per-table projection) |
| `records/` | The local record library's engine side: `decoy-record/v1` envelope, `build`/`encode`/`decode`, the kind registry, canonical form and ids, the `decoy-library-export/v1` codec, the `decoy-job-log/v1` header and reader (no filesystem access) |
| `reason_adapter.py` | `reason_from_exception`, `reasons_from_report`, the per-run failure scope |
| `generation/` | The generation core (resident and streamed), pinned generation, pools |
| `generators/` | `ColumnGenerator` (formula and cardinality bounds the V2 core reuses) |
| `kernel/` | Backend-neutral Arrow masking kernels (hash, redact, truncate, passthrough) |
| `transforms/` | Transform implementations the strategy handlers reuse (fpe, text_mask, code_set, derived, joint_mask, geo_generalize, group_key, windowed_date); `transforms/text_options/` holds the `text_redact` and `text_mask` option rule, `transforms/fpe_options/` the resolved `fpe` options |
| `expressions/` | Closed-grammar parsers (`derived`, `when`) and the `formula` safe-eval |
| `detection/` | PII detectors, patterns, validators, NER, name hints; `cell_scan.py` counts the cells of a text column that hold a value of an exact form (called by `profiling/scan_set.py`) |
| `profiling/` | Column profiler, classification, sentinels, recommendations, starter config rules (`starter/`), ML model pack, eval, `scan-diff/v1` and the bound baseline (`scan_diff.py`, `scan_set_read.py`, `bound_baseline.py`) |
| `verification/` | Post-mask integrity checks |
| `profile/` | Source profiling, readers (CSV, Parquet, fixed-width), the folder-of-Parquet-parts reader (`parts/`, the `parts` source key), fixed-width writer |
| `io/` | Bounded source readers shared by CLI and platform: CSV record framer, Parquet/CSV byte-budget chunk cutter (`ChunkBudget`); `source_refusals.py`, the constructor of coded source-table refusals (`source_refusal`); `csv_text.py`, the Arrow reader of a declared CSV dialect (text columns only, no caller yet), with `csv_batches.py` for its exact batch sizes |
| `quality/` | Fidelity report, distribution snapshot, DP fit |
| `anonymize/` | Anonymity enforcement: `type_family` (value identity) and `hierarchies/` (generalization hierarchies, `check_hierarchy`, the level-vector `Lattice`); library only, reached by import |
| `validators/` | Job-level validators (`validators:` block) |
| `support/` | Pseudonymised support-bundle types (F32): closed `SupportBundle` dataclasses with no free-text field, `Label` ordinal names and `Version` checked types, with the central `reasons.ReasonRef` registry-checked. Reads `execution`, `profile` and `reasons`; nothing in the engine imports it |
| `quarantine.py` | Quarantine-row routing (`quarantine:` block) |
| `contracts/` | Versioned engine-owned contracts consumed by CLI/platform: `value_keyed.py` (KEY-ONE: `resolve_deterministic`, the one resolver of a masking column's `deterministic` flag, and `default_namespace`), `job_seed.py` (`DEFAULT_SEED`), `declared_casting.py` (F06 per-column parse/sentinel/policy/output contract), `source_schema.py` (the schema of in-memory source data from its physical types and the config's declarations, without reading a cell; unresolved columns are reported, not guessed), `_declared_base.py`, `_declared_formats.py` (the closed format shapes) |
| `declared_casting/` | F06 casting boundary: `_catalog.py` (the only format registry + capability manifest), `_numeric.py`/`_date.py`/`_cobol.py` kernels, `_boundary.py` (`DeclaredCastRun`: pre-mask cast, post-mask format), `_counts.py`, `_eligibility.py` (`evaluate_declared_casting`, `declared_route_guard`), `_quarantine_protocol.py`, `_quarantine_local.py` (Fernet reference sink) |
| `validation/`, `validation_result.py` | `validate_config`, the validation wire shape, and the two config reviews: `validation/starter_review.py` (pre-scan: `column_entry`, `apply_review`) and `validation/finding_review.py` (post-scan: `finding_edits`) |
| `relationships/` | Relationship graph, namespace registry, orphan policy |
| `signed_evidence/` | Signed evidence (F33): strict JSON, RFC 8785 statement, detached ES256 JWS envelope, trust policy, required-check catalog, artifact binding, the pinned expectations loader, the bundle capability and the verifier entries. Imports only the engine `_canonical`, `_error_base`, `reasons` and `fileaccess` owners |
| `subset/` | FK-aware subsetting (preflight, plan, run) |
| `delivery/` | Delivery planning: `plan_delivery` decides which tables become visible together (strict or best-effort) from the table-level dependency graph; `resume/` holds the run fingerprint a resume store is tied to, the two store records (`decoy-resume-run/v1`, `decoy-resume-table/v1`) and `plan_resume`, the keep or rerun decision |
| `providers_v2/`, `providers.py` | Provider registry and identifier adapters |
| `arrow_frames.py` | Public experimental Arrow-to-pandas conversion names (wraps `internal/pandas_compat`) |
| `identifiers.py`, `checksums.py`, `_checksums_national/`, `codesets/`, `reference_tables/` | Identifier families, check digits, code corpora, reference datasets |
| `disguises/` | Compliance disguise bundles |
| `determinism/`, `keyprovider.py`, `_reference_date.py` | Seed protocol, key derivation, reference-date anchoring |
| `vault/`, `unmask.py` | Token vault write and unmask |
| `connectors/`, `sdk.py` | Connector SDK and in-tree file connectors (S3, GCS, SFTP, Postgres snapshot) and the conditional-write object store |
| `data_discovery.py` | Read-only SQL over output (DuckDB) |
| `context.py`, `instrumentation/` | Caller context and `Logger` protocol; opt-in timing collector |
| `errors.py` | Engine exception types |
| `release.py` | `RELEASE_PHASE` / `is_pre_ga` |
| `walks/` | Cross-file drift/inference helpers (platform-consumed, not public API) |
| `internal/` | Private helpers (regex sentry enforces the boundary) |
