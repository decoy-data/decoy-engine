### Added (the kind of a type mismatch, TYPE-PROBLEM-KIND, 2026-12-29)

- `PlanCompileError` and `TransformError` have a new attribute, `problem`. For `when_literal_type_mismatch` and `expression_literal_type_mismatch` it is a string from the closed list `decoy_engine.reasons.TypeProblem`, for example `"text_with_number"`. For any other refusal it is `None`.
- `decoy_engine.reasons.type_problem_text(problem)` gives the fixed text of a kind: what is wrong and what to write. It holds no name and no value of yours. The text for quoted text beside a number column also says how to find a word such as `n/a`, the one for a timestamp says when to add an offset, and the one for `None` says how to find the rows without a value.
- A type mismatch that shows only when the transform runs now says what to write, as the check before the run does.
- `TypeProblem` and `type_problem_text` are experimental: they may change in a minor release.
