### Changed (a medical record number holds a digit, MRN-DIGIT, 2026-12-28)

The `mrn` detector counts a value only when it holds at least one digit. A column such as
`account_status` with `active` and `lapsed` is no longer reported as a medical record number: the
check before a run does not name it, and `starter_config` gives it `redact` with a note to review
it, not `hash`. `MRN-004512`, `0045123`, `A1B2C3` and plain account or customer numbers are found
as before.

In a mixed column, values without a digit count against the match rate. A column that the name
hints at is reported when at least 40% of its non-empty values match, as for other detectors. A
column of codes made of letters alone, such as `ALFKI`, is not reported as `mrn`.
