Breaking: `parent_window_respected` refuses a text or numeric date field with no declared layout or unit

### Changed (parent_window_respected binds dates by type, NO-INFER-DATES, 2026-12-22)

`parent_window_respected` now binds the parent window start, the parent window end and the child date one by one, from each field's own Arrow type. A date or timestamp field needs nothing. A text field needs its strptime layout in `params.window_start_format`, `params.window_end_format` or `params.child_format`. A number needs its unit (`day`, `s`, `ms`, `us` or `ns`) in `params.window_start_unit`, `params.window_end_unit` or `params.child_unit`. Before, the first cell chose the parser, so integer bounds such as 1000 and 3000 with a child of 2000 passed as timestamps.

A field with no declaration is refused with the new reason code `runtime/validator_date_binding_undeclared`. The message names the table, the column and the param to add, and holds no cell value. A text cell that misses its layout is a finding, as an unparseable date was before. The validator no longer imports pandas.

The out-of-core `bucket_perturb` decline code still says "autodetect". Renaming it is left for a later change.
