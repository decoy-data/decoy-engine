### Fixed (out-of-core reads no longer load a whole key stream into memory, OOC-STREAM, 2026-12-25)

The out-of-core foreign key join writes the child table's keys to disk and joins them one batch at a time. DuckDB read that file through a pyarrow scanner that loads ahead in the background, so most of the file could be in memory at once, outside the engine's memory budget. The join now reads each batch only when it needs it. In the 3-million-row memory test the peak fell from 602-704 MB to 492-511 MB. The parent key build and the distinct count of the post-mask check read their input the same way and have the same fix. Output is unchanged.

A failure while one of these streams is read now keeps its type. An out-of-memory or full-disk error, or a coded refusal from the engine, came back as a DuckDB input error or as `file could not be read: engine.scratch`. The DuckDB error could also carry the text of the original failure; that text is no longer shown.
