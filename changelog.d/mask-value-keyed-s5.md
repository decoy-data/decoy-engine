Breaking: formula draws change once, they key on the source value

### Changed (breaking, formula; MASK-VALUE-KEYED S5, 2026-12-20)

A `formula` that names `randint`, `choice`, `random` or `gauss` now seeds each cell from the mask key, the scope and the bytes of its source value. It used to seed from the table, the column and the row number. One value gets the same draws, and so the same output, in every row, order, subset, chunk and table that shares the key and scope. A column with few distinct values gives few distinct outputs. The scope is the column's written or bound namespace, else `mask.formula`.

Output moves in two cases:

1. Every drawing formula job changes once, even a column with no nulls, because the seed now uses the value bytes and not the row number.
2. A drawing formula over an integer column that holds a null now evaluates the integer, where the widened float gave `7.0`. `len(str(value))` of `7` is 1, not 3, and the draw no longer depends on a null elsewhere in the column.

A formula with no draw function keeps its bytes and still reads the widened float. `drawing formula` joins `scalar_reads_live`, so the column stays an exact nullable integer in the frame. The reference provider for `mask.formula` takes `(mask_key, namespace, canonical_value)` and has `value_seed` in place of `row_seed`. A text cell that holds a lone surrogate still delivers. No new error text. `SEED_PROTOCOL_VERSION` does not change.
