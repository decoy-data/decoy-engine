### Changed (table stage moved, GEN-PER-COLUMN S0a, 2026-12-06)

The per-table stage of the generation core moved from `generation/_streamed.py` to `generation/stream/_table_stage.py`. It reads one `StageContext` that the run builds once. Generated values do not change.
