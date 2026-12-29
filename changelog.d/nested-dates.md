### Fixed (a nested child writes a drawn date, SYNTHETIC-IDS, 2026-12-29)

A `nested` column whose child is `faker` with provider `person_dob` runs. JSON has no date type, so the
date is text in the form that a CSV holds: `2001-02-03`.
