### Added (bounded Arrow CSV text reader, not yet used by any run, IO-ARROW-CSV, 2026-12-24)

`decoy_engine.io.csv_text` reads a CSV file into Arrow batches of text from a declared dialect, with a fixed memory bound. No run reads through it yet, so no output, default, refusal or exit code changes. It adds one reason code, `config/source_file.column_limit`, for a file of more than 4,096 columns.
