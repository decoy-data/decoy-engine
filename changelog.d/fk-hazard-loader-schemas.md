### Fixed (FK dtype hazard routing for source-loader jobs, 2026-12-03)

A relationship job whose tables come from a `source_loader` is now typed from its declared `source_loader_schemas` when the router checks for the FK dtype hazard. Before, those tables counted as an unknown schema, so every large loader job was kept off out-of-core and ran sequential, whatever its key types. A loader job with clean keys routes to out-of-core again when it is large. A loader job with a real hazard (decimal, uint64, mixed int and float keys) still runs sequential.
