Breaking: a generate column of the legacy-ten Faker types (`first_name`, `last_name`, `name`, `prefix`, `suffix`, `city`, `state`, `country`, `job`, `company`) or of an original certified locale pair now pools at any row count, join-key columns included, so its values (and the values of columns that join on it) change for a given seed below 50,000 rows; `generate_rows` refuses a table holding such a column at any row count with `CODE_NOT_CLASS_A`

### Changed (pool rule for small tables, GEN-STREAM-ALL S1b-C, 2026-12-05)

The 50,000 row minimum now covers only the types S1b-B added (`word`, `sentence`,
`date_of_birth`, `text`, `paragraph`, `email` and the other key-like types). The legacy-ten types
and the original certified locale pairs have no minimum. The pool holds
`min(rows, 10,000)` values. A table of 10,000 rows or fewer is the pool in build order. A table of
10,001 to 49,999 rows picks from a 10,000 value pool. At 50,000 rows or more nothing moves.

Join keys follow the same split. The key opt-out still covers only the group A and B types, which keep
per-row draws as keys. A legacy-ten or original-pair column that a `reference` or `inherit` column joins on
(for example a `company` parent key) now pools below 50,000 rows too, so the parent values and the child values
drawn from them change for the same seed. Mark such a key `unique: true` or `pooled: false` to keep per-row draws.

The pool reservation and the preflight charge the pool actually built, so a small table no longer
reserves room for 10,000 values.

`generate_rows` cannot serve a pooled column from a window. A table with one of these columns is
now refused at any row count with `CODE_NOT_CLASS_A` and the reason `pooled_faker`. The full run
still serves the table.
