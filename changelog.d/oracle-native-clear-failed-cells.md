### Fixed (Failed cells are null in the chunk sink on the oracle and native-only chunked routes, ORACLE-SINK-LEAK S1, 2026-12-06)

A chunk that raised row errors used to hand `chunk_result_sink` a table whose failed cells still held
the source value. This happened on the oracle and native-only chunked routes. The failed cells are
now null in the sink. Output for chunks with no row errors does not change.
