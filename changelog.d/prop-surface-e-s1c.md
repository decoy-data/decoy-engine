Breaking: `run_pipeline` loses the keyword `stream_chunked_output`

### Removed (stream_chunked_output and its reason, PROP-SURFACE E-S1c, 2026-11-30)

Only tests passed this keyword. A run with a sink that needs resident outputs now passes no sink and writes `result.outputs`; the streamed file is still byte-identical to `pq.write_table` of the resident table. The default behavior of every call that did not pass the keyword is unchanged.

The reason `route/streaming_disabled` is retired with no successor. Its code stays resolvable, and no run produces it.
