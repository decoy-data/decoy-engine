### Fixed (single quotes in a generate column, F03, 2026-12-30)

A `derived` column's expression reads text in single quotes, such as
`concat(tier, '-', customer_id)`, as `when:` and `where` do. Single quotes hold the text as
written, with no quote and no backslash in it. Write such a text in double quotes.
