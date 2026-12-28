### Changed (memory that was not measured, MEMPROBE-124, 2026-12-28)

- A run over 20,000 rows or more that wanted to measure its memory and never could now carries one
  `warning/memory_not_measured` entry and a log line. Either the mask key was passed only as a
  `key_provider` object (name `global_settings.mask_secret_ref` to be measured), or the measuring
  process gave no number. A smaller job gets the log line only.
- No measuring process is started for a keyed job whose only key is a `key_provider` object. It could
  not have used that key.
