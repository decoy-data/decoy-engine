### Changed (an account or chart column of words is not a record number, MRN-DIGIT, 2026-12-28)

When the only hint in a column name is `account`, `acct` or `chart`, the `mrn` detector counts a
value only if it holds a digit. `account_status` with `active` and `lapsed`, `account_type` and
`chart_type` are no longer reported as medical record numbers: the check before a run does not name
them, and `starter_config` gives them `redact` with a note to review, not `hash`. In such a column,
values without a digit count against the 40% match rate.

A name that says identifier keeps the old rule, so codes made of letters alone are still found:
`mrn`, `patient_id`, `customer_id`, `employee_id`, `account_id`, `account_number`, `chart_number`
and the like, and each name hint you add for `mrn`. In a name that holds `account`, `acct` or
`chart` as a word, `-`, `.` and camel case count as `_`: `account-id` reads as `account_id`.

The same holds for `license_num`, when the only hint is `license`, `licence`, `cert`, `certificate`
or `credential`, and for `health_plan_id`, when it is `beneficiary` or `health_plan`:
`license_status` and `beneficiary_type` with plain words are no longer reported. `license_number`,
`cert_id`, `member_id`, `plan_id` and the like keep the old rule.
