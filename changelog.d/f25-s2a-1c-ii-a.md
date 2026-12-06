### Changed (out-of-core relation build spills into its own child, F25 S2a-1c-ii-a, 2026-12-06)

Each out-of-core relation build now spills into its own private child folder, and the folder is removed when the build ends. The relation is written to a private `.part` file and renamed into place only when it is fully built, so a failed rebuild keeps the earlier relation and leaves no partial file. The file-access sentry also checks DuckDB `execute` calls routed through `scratch_native`. Output values do not change.
