### Added (checkpoint measurement, 1.1b RE1, 2026-12-10)

`decoy_engine.publication.measure_checkpoint(path)` measures one file with the same code that measures a publication unit. It returns an `Artifact` with the size, the SHA-256 and, for a `*.parquet` file, the footer row count. Any other file, such as a CSV, has `rows=None`. A file that cannot be measured raises `ValueError("checkpoint file cannot be measured")`, with no path or detail in the message. `decoy run --resume` will use it to compare a stored table with its record. Nothing changes for current callers.
