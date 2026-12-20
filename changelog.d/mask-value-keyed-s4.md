Breaking: code_set output changes once, gen mode keys on the source value

### Changed (breaking, code_set; MASK-VALUE-KEYED S4, 2026-12-20)

`code_set` in `mode: gen` now picks its code from the source value and the full mask key, never from the row position. For one corpus and namespace, a value gets the same code in every row, order, subset and table that shares the rule, key and corpus. A column with few distinct values now gives few distinct codes, and code frequencies in the source carry into the output. With `chapter_preserve`, the source text still picks the chapter and the excluded code before the draw. Without it, gen can return the source code itself for the same fixed share of distinct values on every repeat.

Output moves in three cases:

1. Every `code_set` gen job changes once, even a column with no nulls, because the draw now uses the value bytes and the whole key where it used the row number and the first 8 bytes of the key.
2. `code_set` mask on an integer column that holds a null now keys the integer as `"7"`, where the widened float gave `"7.0"`. The code for `7` no longer depends on a null elsewhere in the column.
3. A `chapter_preserve` job on such a column that was refused with `code_set_chapter_absent` on `"7.0"` can now deliver.

`code_set` is added to the one test that keeps an integer column exact in the frame (`scalar_reads_live`). Both modes memoize one answer per distinct value, keyed on the text and the value bytes, so an integer 7 and the string `"7"` are two keys. A text cell that holds a lone surrogate still delivers: `faker_key_bytes` takes a `surrogatepass` option that only `code_set` uses. The chunked and out-of-core routes keep declining gen. No new error text. `SEED_PROTOCOL_VERSION` does not change.
