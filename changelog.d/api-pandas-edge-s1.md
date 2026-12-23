### Added (source schema resolver, API-PANDAS-EDGE-S1, 2026-12-23)

`decoy_engine.contracts.source_schema` resolves the schema of in-memory source data from its
physical Arrow types and the config's declarations, without reading a cell. An untyped column
takes its declared type or is reported as unresolved. It is internal by path, no existing
function calls it and no behavior changes.
