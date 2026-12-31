### Fixed (memory probe on macOS)

On macOS the isolated child now runs without a memory cap, because the system refuses every finite
limit. The sample probe returns a measured number there, so it can admit or refuse a job as it
already does on Linux.
