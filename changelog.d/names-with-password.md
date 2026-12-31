Breaking: a table, column, reference, namespace or layout name that holds `scheme://user:password@` anywhere is refused with `config/name_holds_password`, not only one that begins with it

### Changed (names that hold a password URL, NAMES-PW, 2026-12-31)

A name such as `source https://user:pw@host/x` is refused at every place where a name that
begins with such a URL was refused. A URL without a password, an e-mail address, `user@host`,
times and ratios are allowed. Inside a name, a URL whose user name holds a space is not a
sign-in. Rename the column or table.

`unmask` says that the vault dropped a key only for a column that has masked values left.
