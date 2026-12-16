### Added (starter short notes, INIT-REVIEW-QUIET E1, 2026-12-16)

- `StarterConfig.reasons` holds one short, value-free note per column (`ColumnNote`: its kinds, its text and the
  `(table, column)` names its long note embeds). `profiling` exports `ColumnNote`, `NotePart`, `NoteKind`,
  `NOTE_LEGEND` and `note_legend`, which gives one legend line per kind. The wording of every starter note now lives in
  `profiling/starter/_notes.py`. The long notes in `StarterConfig.notes` are unchanged.
- `apply_review` keeps `reasons` in step with `notes`: a confirm, edit or drop removes the reason, a reject writes a
  `rejected` note, and a shared key group rewrites its claim from the final members.
