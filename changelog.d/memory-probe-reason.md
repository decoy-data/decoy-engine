### Changed (memory that was not measured, MEMPROBE-124, 2026-12-28)

- A run of 20,000 rows or more that has to measure its memory and cannot now says so: a
  `warning/memory_not_measured` entry in the result's warnings and a log line, with a cause. The most
  common one: the mask key is a `key_provider` object, so name `global_settings.mask_secret_ref` in
  the config to be measured.
- A smaller job needs no measurement: it gets a log line only.
- No measuring process is started when it could not measure the job.
