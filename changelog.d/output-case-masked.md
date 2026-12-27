### Added (letter case of masked faker values, OUTPUT-CASE, 2026-12-27)

A masked `faker` column takes `provider_config.letter_case`: `upper`, `lower`, `title` or
`sentence`. The fakes are drawn as without it and written in that case, and the own-value rule, the
uniqueness modes and relationship keys work on the cased values. It is opt-in: a config without the
key keeps its output and plan. Name, email, street, city, state and `lorem_text` providers take it.
Other strategies and providers refuse it at plan compile. New codes:
`plan/letter_case_invalid`, `plan/letter_case_unsupported`, `plan/letter_case_relationship_differs`
and `runtime/letter_case_requires_text`. See `docs/strategies.md`, "Letter case".
