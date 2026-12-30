Breaking: a table, column, reference, namespace or layout name that is a URL with a password is now refused (`name_holds_password`); rename the column or table.
### Changed (a name that holds a password is refused where it comes in, NAMES, 2026-12-30)

Config validation, the profile-free and compile checks, source headers and footers, supplied
tables, fixed-width layouts, data frames that are profiled, scan and subset sources, query results
and review decisions refuse such a name with
`config/name_holds_password`. The refusal gives the position and never the name. A plain
URL, a URL with a user and no password, a query or a fragment, an e-mail address, a unit, a path
and a UNC name are accepted as before.
