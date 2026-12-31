Breaking: `unmask_pipeline` without `vault_origin` returns a value of a `hash` column only when its hash is the masked cell.

### Fixed (unmask checks the hash before it restores, UNMASK-HASH-CHECK, 2026-12-31)

Without `vault_origin`, `unmask` now hashes each value from the vault again and returns it only
when the result is the masked cell. A cell that does not match stays masked and is counted in
`left_masked`; the column report says how many. Before, the current pipeline file decided alone, so
a rule changed to `hash` after the run could give a value that was not the original. The check takes
about 16 to 26 seconds for each million distinct values. A timestamp with nanoseconds stays masked
without `vault_origin`; pass `"stated"` when you know the vault belongs to the files.
