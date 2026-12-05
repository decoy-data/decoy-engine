### Changed (strict stream keeps base --chunked output, RUN-STREAM E8, 2026-12-05)

#### Four parity fixes

`run_pipeline(execution_mode="stream")` now matches the base chunked run in four places.

- A `large_string` passthrough column with a sink keeps base's text width: `string` while every value fits 32-bit offsets, `large_string` once one does not. Before, the stream widened every such column to `large_string`. Runs that do not require streaming are unchanged.
- The empty-table schema handed to the sink goes through `output_schema`, so the allowed footer metadata (the `pandas` entry) survives. Before, all schema metadata was stripped.
- `fpe_join_group` and a frame-scoped `when` no longer veto the stream. They still keep an `auto` run on the full-frame route.
- `stream_precheck(config)` (in `decoy_engine.execution`) returns the reason a config alone keeps the output resident (declared casting), reading no data. A `stream` run now calls it before the source is profiled, so a declared-casting job is refused with `streaming_unavailable` before any row is read.

#### New parameter: stream_tables

`run_pipeline(..., stream_tables=frozenset({...}))`, valid only with `execution_mode="stream"`, streams just the named mask tables. Admission, declared-column checks and FK edge checks still read the whole config. `sources` holds only the named tables. A run narrowed this way never takes the out-of-core route, because that route masks every table, and is refused with `streaming_unavailable` when it would need it. `stream_tables` is a keyword-only addition to the frozen `run_pipeline` signature (now 44 parameters); `None` changes nothing. A bad value, or `stream_tables` without `execution_mode="stream"`, raises `invalid_execution_knob`.

`classify_job` renames its `ignore_size_threshold` keyword to `stream_required`, which now also drops the two preferences above.
