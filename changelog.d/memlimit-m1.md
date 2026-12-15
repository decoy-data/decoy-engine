### Changed (linked-job capacity refusals built by one factory, MEMLIMIT-M1, 2026-12-14)

The four refusals that stop a linked job before it reads (`fk_full_frame_oom_risk_rejected` and
`fk_full_frame_oom_risk_rejected_estimated`) now share one builder. The codes do not change. The
text now starts with the code's registered summary, says whether a row count is exact or
estimated, names the out-of-core and sequential reasons as codes, and no longer points at an
internal plan file. `ExecutionError` now refuses these two codes unless the builder made it, so
no other code path can raise them.
