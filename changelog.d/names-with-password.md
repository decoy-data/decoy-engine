Breaking: a table, column, reference, namespace or layout name that holds `scheme://user:password@` with anything after it, also inside the name, is refused with `config/name_holds_password`, not only one that begins with it

### Changed (names that hold a password URL, NAMES-PW, 2026-12-31)

A name such as `source https://user:pw@host/x` is refused at every place where a name that
begins with such a URL was refused. Not refused: a name that ends at its only `@`. Inside a name,
also not a URL with white space between `://` and `@`, or a URL in quotes whose closing quote
comes before the `@`. A URL with only white space or `jdbc:` before it counts as at the start.
A URL without a password, an e-mail address, `user@host`, times and ratios are allowed. Rename
the column or table.

`unmask` says that the vault dropped a key only for a column that has masked values left.
