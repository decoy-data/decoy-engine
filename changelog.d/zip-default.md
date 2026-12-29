### Changed (text_mask and a 5-digit ZIP, ZIP-DEFAULT-149, 2026-12-29)

- A `text_mask` column with no `sub_floor_span` now means `redact`. A run that met a 5-digit ZIP, or
  another value too short to encrypt or with a wrong check digit, stopped with
  `fpe_unencryptable_domain`; it now finishes, writes the token for that value and counts it in the
  `text_mask_sub_floor_span_handled` warning. Output of runs that finished before does not change,
  except as the next line says.
  `sub_floor_span: synthetic` and `per_detector_strategy` work as before for spans whose digits are
  all ASCII.
- A `text_mask` span that holds a digit which is not ASCII is now redacted and counted in the same
  warning, when its strategy is `fpe`, `faker` or `date_shift`.
