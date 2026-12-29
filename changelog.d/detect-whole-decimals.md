Breaking: a run with `pre_scan.on_findings: fail` can now stop on a decimal column of whole numbers that it passed before.

### Changed (detectors read whole decimals, INIT-STARTERS, 2026-12-29)

A decimal column whose values are all whole numbers, such as an ID that a database exports as `321549876.00`, is now
judged like the whole-number column it is. Scan, `init` and the checks before and after a run can name it as an SSN,
phone number, card number or another kind. A column with any fraction is judged as before.

A column of whole amounts can be named too, in the same way the same column of integers is. A card number in a decimal
column gets `redact` from `init`, because `fpe` cannot read decimals. If only a model finds it and the column name gives
no hint, a column of different values gets `hash`.

To let a run pass, give the column a masking strategy, or confirm that it stays as it is. `decoy validate` prints the
entry for each finding. In YAML:

```
post_scan:
  dismissed:
    - {table: orders, column: amount, detector_id: us_zip, source: regex, strategy: passthrough}
```

`strategy: passthrough` is for a column that has a rule, also for the rows that a `when` leaves as they are. For a
column with no rule, leave `strategy` out. `detector_id` is the kind the check names.
