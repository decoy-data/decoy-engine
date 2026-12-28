### Changed (the first parent of a child key, CHILD-KEY-RULE, 2026-12-28)

- A masking rule of its own on a key in the middle of a chain is refused with
  `plan/relationship_child_rule_differs` when another parent of the key below masks the orphans.
  That is the first parent by table name.
- A `declared_by` entry of several columns gives its namespace to a single column only when the
  columns are one `coherent_with` group.
