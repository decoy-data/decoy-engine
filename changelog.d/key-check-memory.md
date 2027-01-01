### Fixed (key check out of memory, KEY-CHECK-MEMORY, 2026-12-31)

A key check that runs out of memory blocks the run under its own reason,
`post_scan/check_out_of_memory`, in every post-scan mode, and publishes nothing. So does a failure to
get memory while counting the inputs. The message names memory, and names a larger memory budget
(`--max-memory`) only when the check had less than it can use.

Orphans are counted in parts, by a hash of the key, so large linked jobs stay inside the check's
memory limit. Counts do not change.
