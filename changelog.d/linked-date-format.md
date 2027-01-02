Breaking: a link whose two columns declare different `output_format` values is refused when the plan is compiled.

### Changed (output_format on the two ends of a link, LINKED-DATE, 2027-01-01)

A relationship whose parent and child column do not declare the same `output_format`, or where only
one of them declares one, is refused at compile with `declared_type_strategy_incompatible`. The
error names the child column and, as its reference, the parent table and column. Give both columns
the same `output_format`, or give neither one. Before, such a job failed during the run, or with
`error_policy: null` emptied the child keys.
