Breaking: `run_pipeline_isolated` with `mem_cap_bytes` on macOS refuses before a child starts.

### Fixed (memory probe on macOS)

A hard memory cap on the isolated worker needs Linux. On macOS the sample probe runs without one and
returns a measured number, so it can admit or refuse a job. `run_pipeline_isolated` with
`mem_cap_bytes` refuses there with `decoy/isolated_memory_cap_unsupported`.
