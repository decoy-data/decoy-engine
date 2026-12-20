Breaking: composite group masking output changes once

### Changed (breaking, composite groups; MASK-VALUE-KEYED S3, 2026-12-18)

A composite group is value-keyed as a whole. Each member is a `faker` rule that draws by source value from the mask key, and the group keys on its complete source tuple in provider-role order, so two rows that share one member but differ in another get different bundles. A null member stays null, and a row whose members are all null delivers a null bundle. Masking output of every composite changes once, including one that writes `deterministic: true`. `deterministic: false` on a member is refused with `config/faker_requires_value_key`, and a composite needs the mask secret.

A group with no `namespace` and no binding takes the kind scope `kind/<composite provider>/default/10000/<digest>` in place of `composite/<table>/<members>`, which held the table and column names. Two tables with the same roles link. A `namespaces:`, relationship or profile binding of the whole group, in any column order, outranks that default; conflicting explicit claims still raise `namespace_ambiguity`.

The masking handler no longer has a `job_seed` branch. `generate_bundle` takes an optional `frames` argument (framed bytes, one per row) beside `source`, and its scalar `source` path keeps its results while now keying floats and timezone-naive timestamps. Reads of a composite in the column-access declaration cover every group member.

#### Changed (exact integers in the frame, MASK-VALUE-KEYED S3, 2026-12-19)

A null-bearing integer column that a deterministic Faker, an ungated hash or a composite group reads now stays an exact nullable integer in the working frame, so a value above 2**53 keys exactly whatever runs before it. The separate copy of the source integers is gone. A `when:`-gated write into such a column follows the GATED-TYPE-LEAK rule: the column ingests exact as a gated-write target, a zero-match gate and an integer or whole-float write deliver `int64` with the untouched values exact, and a bool or a fraction beside the retained integers is refused with `gated_string_output_on_numeric_unsupported`, naming no value. Example: source `[2**53, 2**53+1, 7, null]` with a gate that selects only the 7 and writes 10 delivers `int64 [2**53, 2**53+1, 10, null]`.

A formula, FPE or other non-keyed reader of such a column that no gated write targets and no `derived` expression reads still sees float64 with NaN (`str(value)` gives `"7.0"`) until a whole-column write replaces the column. After a gated write targets it, the reader sees the integers (`"7"`), whether or not the gate matched a row.
