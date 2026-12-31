Breaking: `unmask_pipeline` without `vault_origin` returns a value of a `hash` column only when the hash of its normal form is the masked cell.

### Fixed (unmask checks the hash before it restores, UNMASK-HASH-CHECK, 2026-12-31)

Without `vault_origin`, `unmask` now hashes each value from the vault again and returns it only
when the hash of its normal form is the masked cell. A cell that does not match stays masked and is
counted in `left_masked`; the column report says how many. Two spellings of one text have one
normal form. The check takes about 16 to 26 seconds for each million distinct values.

Without `vault_origin` two kinds of value stay masked: a child key that spells its parent's number
another way (`1.2` under `1.20`), and a timestamp with digits below a microsecond. Pass `"stated"`
when you know the vault belongs to the files.
