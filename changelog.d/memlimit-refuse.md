### Changed (the byte-estimate refusal names its byte counts, MEMLIMIT-REFUSE M2, 2026-12-16)

When the memory estimate stops a linked job (`fk_full_frame_oom_risk_rejected`), the text now
gives the estimate, the figure with its 30% error band, the memory budget and the host limit,
all from the calculation that made the decision. `run_pipeline` and the physical-plan compiler
give the same text for the same job. If the estimate cannot be priced, or the host limit cannot
be detected, the text stays as before. Codes, routes and the size comparison do not change.
