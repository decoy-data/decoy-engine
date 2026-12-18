Breaking: composite group masking output changes once

### Changed (breaking, composite groups; MASK-VALUE-KEYED S3, 2026-12-18)

A composite group is value-keyed as a whole. Each member is a `faker` rule that draws by source value from the mask key, and the group keys on its complete source tuple in provider-role order, so two rows that share one member but differ in another get different bundles. A null member stays null, and a row whose members are all null delivers a null bundle. Masking output of every composite changes once, including one that writes `deterministic: true`. `deterministic: false` on a member is refused with `config/faker_requires_value_key`, and a composite needs the mask secret.

A group with no `namespace` and no binding takes the kind scope `kind/<composite provider>/default/10000/<digest>` in place of `composite/<table>/<members>`, which held the table and column names. Two tables with the same roles link. A `namespaces:`, relationship or profile binding of the whole group, in any column order, outranks that default; conflicting explicit claims still raise `namespace_ambiguity`.

The masking handler no longer has a `job_seed` branch. `generate_bundle` takes an optional `frames` argument (framed bytes, one per row) beside `source`, and its scalar `source` path keeps its results while now keying floats and timezone-naive timestamps. Reads of a composite in the column-access declaration cover every group member.
