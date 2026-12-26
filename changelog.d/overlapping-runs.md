### Added (overlapping runs of one pipeline can all deliver, QA-RUN-PAR-1, 2026-12-26)

`DeliveryStage.open` takes an optional `names_later`, a function that says whether a pointer value
names a later run than this one. With it, runs that overlap all deliver to their own run folder and
the pointer ends on the latest of them. A run that finds a later run there binds its folder, leaves
the pointer alone and returns a `DeliveryReceipt` with the new field `superseded` set to true.

Without `names_later` nothing changes: a pointer that moved since `open` refuses the run with
`delivery_pointer_moved`. An unreadable pointer, and a pointer that moved to something that is not a
run id, stay refused in both cases. The rule and its outcomes are in `docs/publication.md`, "Runs that
overlap".
