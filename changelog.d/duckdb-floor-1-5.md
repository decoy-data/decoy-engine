Breaking: the package now needs `duckdb` 1.5.0 or later (below 1.5.5); an environment that pins an older DuckDB must upgrade it

### Changed (DuckDB 1.5.0 is the lowest supported version, OOC-STREAM, 2026-12-25)

The declared range is now `duckdb>=1.5.0,<1.5.5`; it was `>=0.10.0,<1.5.5`. The out-of-core joins already needed 1.5.0, because they read their results with `to_arrow_reader`, which 1.4 does not have. The locked version stays 1.5.4.
