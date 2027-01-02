### Fixed (post-scan output check judges each table once, GATE-PER-TABLE, 2027-01-01)

With `post_scan.integrity` on, the sequential route (collected and with a sink), the resident
full-frame route and the collected mixed route now judge each table while the run holds what it
masked, and build the report from those results. A collected sequential or full-frame run
copies no source table to disk and reads none again at the end; a collected mixed run casts its
resident source once more to compare. The unified slice, out of core, the chunked and
split full-frame routes and the other staged sinks keep the earlier check, and the key check keeps
its private scratch copy of key columns. A run the check blocks seals no quarantine file on any
route. A mask table with no result or no source ends the run with a named reason. A date column with an
`output_format`, or a number such as `007`, that a mask wrote back as the source spelled it stops
the run on these routes, in memory and with a sink. A chunked run that keeps
its output in memory for the fidelity report keeps the source spelling for that check. A survivor
among covered cells is reported with its share of them. A mask table supplied by a `source_loader` is
judged on the sequential route with a sink too, on a host that can write the scratch copy the check
needs (not Windows); elsewhere the run is reported as deferred.
