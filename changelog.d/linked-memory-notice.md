### Changed (more linked jobs run with a notice, LINKED-NOTICE, 2027-01-01)

A linked job that no bounded route can run, and whose size estimate does not confirm that it fits,
is now held whole and says so with `route/memory_may_not_fit`. Before, it was refused: a token
vault job, transforms on a lazy table, a size that could not be priced, or an estimate over the
routing budget. The one refusal left for such a job is a single input table that the engine can
see, before reading it, is larger than the memory limit. A table already in memory, or one the
resident fallback has read whole, is not judged that way.

This applies when the engine can read every table itself, byte-estimate routing is on (the
default) and the memory limit of the machine is known. A job with a `source_loader`, with
`byte_estimate_routing=False` or with no known limit is refused as before. A job that ran before
is judged as before: a priced key cycle over lazy tables is still refused when its tables together
are over the limit. A vault job of a key cycle that the resident fallback reads whole now runs
with the notice, also when its tables together are over the limit. The `full_frame_reject_rows`
rule is unchanged.
