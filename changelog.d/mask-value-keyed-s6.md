Breaking: a nested column that writes a namespace different from its binding is refused with `namespace_ambiguity`

### Changed (breaking, nested; MASK-VALUE-KEYED S6, 2026-12-21)

A `nested` child now takes its scope in this order: its own `namespace` (in the single form or in a rule), then the column's resolved namespace, then the default of its strategy. A binding from a `namespaces:` block or a relationship reaches the children of a nested column that wrote no namespace of its own. A nested column that writes a namespace different from its binding is refused with `namespace_ambiguity`, as `faker` and composite columns are. A single-form child namespace that is blank, null or not a string is refused with `nested_rule_namespace_invalid`, as a rule's was.

Output can move once in two cases: a binding now reaches a nested child that used its strategy default, or a single-form child namespace that was ignored now takes effect. Nothing else in a nested job changes. `SEED_PROTOCOL_VERSION` does not change.

The draw-site catalogue entries for `mask.categorical_deterministic`, `mask.faker`, `mask.code_set` and `mask.formula` now describe the value-keyed draws of S2 to S5, and `mask.formula` is keyed on `source_value`. A new sentry fails when a value-replacing mask draw is keyed on a row. `docs/strategies.md` gains a nested section and drops the position-draw text for faker.

A text key that holds a lone surrogate (for example a nested JSON leaf `"\ud800"`) is now refused with `runtime/cell_unreadable`. The message is fixed and carries no part of the value. Before, the raw encode error reached the caller with the character in its text.
