### Changed (the memory refusal names its counts in its record, MEMLIMIT-REFUSE M5e, 2026-12-18)

The reason record of `runtime/fk_sequential_capacity_exceeded` now carries the lower bound, the budget and the host limit as integer counts, and its phase is `resolve` instead of `unknown`. The code, the message and the exit status do not change. A caller can show the three numbers from the record without reading the message.
