### Fixed (concat() in a masked table's filter and derive, F04, 2026-12-30)

`concat(a, b)` in a `filter` or `derive` of a masked table now works on text columns and gives
exactly what `a + b` gives, also for empty cells. It never adds numbers: a part that is not text
or empty is refused, also when an expression computes it. `if()`, `case_when()`, `slice()` and `days_between()` belong to the `derived` column of a
generate table; in a `filter` or `derive` they are now refused with a text that says what to
write instead.
A refused expression of a `derived` column no longer chains the parser's own error.
