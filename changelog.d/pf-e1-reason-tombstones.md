Breaking: the reason code `route.legacy_lane` is now `route.dispatcher_off`, and `safe_output.legacy_withheld` is now `safe_output.unchecked_withheld`.

### Changed (reason codes renamed, PRE-FREEZE E1, 2026-12-13)

A run with the chunked dispatcher turned off now reports `route.dispatcher_off` where it reported `route.legacy_lane`. The older log line placeholder code `safe_output.legacy_withheld` is now `safe_output.unchecked_withheld`. Both old codes stay in the reason registry as tombstones that name their replacement, so saved evidence that carries them still reads.
