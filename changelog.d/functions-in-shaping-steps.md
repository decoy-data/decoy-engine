### Fixed (functions in a masked table's filter and derive, F04, 2026-12-30)

`concat()`, `if()`, `case_when()`, `slice()` and `days_between()` belong to the `derived` column of
a generate table. In a `filter` or `derive` of a masked table each is refused before the run, with
a text that says what to write: join text with `+`, keep part of a text with the `truncate`
strategy, change only some rows with a rule's `when:`. None of them ran there before.
A refused expression of a `derived` column no longer chains the parser's own error.
