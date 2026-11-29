### Fixed (Validator parameter refusal at a list entry, ENGINE-MAIN-S7, 2026-11-28)

A bad parameter on a `validators` list entry now gives its refusal with the entry position, for example `validators[2].params.min_rows`. Before this fix, it stopped with a `TypeError`.
