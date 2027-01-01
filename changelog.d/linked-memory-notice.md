### Changed (more linked jobs run with a notice, LINKED-NOTICE, 2027-01-01)

A linked job that no bounded route can run, and whose size estimate does not confirm that it fits,
is now held whole and says so with `route/memory_may_not_fit`. Before, it was refused: a token
vault job, transforms on a lazy table, a size that could not be priced, or an estimate over the
routing budget. Such a job is refused only when one input table alone is over the memory limit.

This applies when the engine can read every table itself and byte-estimate routing is on, which is
the default. A job with a `source_loader`, or with `byte_estimate_routing=False`, is refused as
before. A job the resident fallback reads whole is still refused when its tables together are over
the limit, for example a vault job of a key cycle over lazy tables. The `full_frame_reject_rows`
rule is unchanged.
