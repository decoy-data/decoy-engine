### Fixed (the unmask report names the columns a run kept, UNMASK-KEPT, 2026-12-28)

`unmask_pipeline` reports a column the run kept, such as a `passthrough` column, with the status
`kept`: it holds its source values. A column that a transform writes, or that a declared cast can
turn into null, stays `irreversible`.

A listed foreign key that takes its value through an unlisted key says that it may still hold its
parent's masked value, as the unlisted keys do, and is not reported as `kept`.
