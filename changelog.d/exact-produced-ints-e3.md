### Fixed (a later read keeps the type of a gated nested write, EXACT-PRODUCED-INTS E3, 2026-12-20)

A gated write of a nested integer column (`formula` with a `when:` over a `list<uint64>` column, for example) proves the whole column. A later node that only read that column dropped the proof, and the job then refused with `masked_output_not_convertible` when the cells held an unsigned value above the signed range beside a null, or delivered a wider type than the one proven (`list<int64>` for `list<int32>`).

A read now keeps the proven Arrow type and drops only the recorded values. The output takes every value from the final frame, so a cell a later node changed is delivered as changed, at the proven width. This holds for a list, large list, fixed-size list and struct built only from these, with an integer at every leaf. A map, a list view, a dictionary and any struct that holds a non-integer field keep their earlier path.

Each cell is checked against the proven type before Arrow builds the column, with no type inference and no float round trip. A float (including `1.0` and `NaN`), a bool, an integer outside the proven width, a wrong fixed-list length and a struct key the type does not name are refused with `masked_output_not_convertible`, naming the column and no value. The refusal carries no cause or context. No rule, draw or row order changes.
