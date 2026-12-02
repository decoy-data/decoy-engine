### Added (Scratch arena sweep preview, F26 E3b-1, 2026-12-01)

`decoy_engine.fileaccess.sweep_scratch(*, apply)` judges every scratch arena in the scratch root and counts what a removal would take as `eligible`. With `apply=False` it changes nothing on disk. `apply=True` raises `NotImplementedError` until the removal arm is wired in. The report is the same value-free `ReclaimReport` that `reclaim_stages` returns.
