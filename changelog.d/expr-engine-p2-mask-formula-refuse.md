### Fixed (A mask formula that cannot run is refused, EXPR-ENGINE-P2, 2026-12-02)

A mask column with `strategy: formula` and no usable formula used to warn and write the source column unchanged, so a job succeeded and published the raw values. A missing, empty, blank or non-text formula is now refused at plan compile (and in `decoy validate`) with `plan/mask.formula_missing`, and again when the handler runs, with `runtime/mask.formula_missing`. A formula that does not parse, or uses syntax the evaluator cannot run, is refused with `config/mask.formula_invalid` at plan compile and `runtime/mask.formula_invalid` in the handler. A `nested` formula child is checked the same way.

A row that fails now raises `runtime/mask_formula_evaluation_failed`. The text names the table, the column, the full-table row number and a fixed reason. It never carries the cell value or the formula text, and the original error is not chained.

The formula is parsed once per column instead of once per row. One shared parser, `parse_formula`, now serves the mask check and both generate-formula checks. Output of formulas that already worked is unchanged. A generate formula that does not parse is now refused by the plan check as well as by the config layer.
