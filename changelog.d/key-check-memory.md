### Fixed (key check out of memory, KEY-CHECK-MEMORY, 2026-12-31)

A key check that runs out of memory now blocks the run under its own reason, in every post-scan mode,
`post_scan/check_out_of_memory`, and publishes nothing. The message names memory, and names a larger
memory budget (`--max-memory`) only when the check had less than it can use. Before, such a run
reported that a check had raised, and a failure while counting the inputs was only a warning.

Orphans are now counted in parts, by a hash of the key, so large linked jobs no longer run the check
out of memory. Counts are unchanged.
