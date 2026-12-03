### Fixed (group_key gives a null group value a null key, GROUP-KEY-NULL, 2026-12-02)

A row whose `group_by` value is null now gets a null `group_key` on every route (full frame, unified, chunked and sequential). Before, the null was keyed from the text "None", "<NA>" or "nan", so it shared a key with a real string of that spelling. Real "None", "<NA>" and "nan" strings keep their keys. Jobs with a null `group_by` value produce different output for those rows.
