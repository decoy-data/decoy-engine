### Added (rows set aside per table, HEALTH-ENGINE, 2027-01-01)

`QuarantineSummary.rows_by_table` gives the distinct rows removed from each table, and
`quality_metrics["quarantine"]` holds it. A caller no longer has to count them again.

The recorded output of a full-frame run with a quarantine file gains only this one field.
