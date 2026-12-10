### Added (starter config keeps shared key columns joinable, INIT-FK-KEYS E1, 2026-12-09)

`starter_config` now gives a key-named column that appears in two or more scanned tables `hash` in
one namespace in every one of them, so equal source keys give equal masked keys across tables. A
name is key-named when its last word is `id`, `key`, `uuid` or `guid`, after case and `_`, `-` and
space differences are removed (`customer_id` and `CustomerID` are one name). The bare names `id`,
`key`, `uuid`, `guid`, `pk` and `rowid` are never shared. A declared relationship still wins.
A group forms only when its members span two or more tables, each reads and writes `csv` or `parquet`, and all
share one stored shape, text or integer. Any other column keeps the suggestion it had before. A key stored as float
or as a timestamp with no zone never gets `hash`, whichever rule chose it. The namespace is the column name of the
first table, made unique within the scan. A key-named column whose values look unique (or a bare `id`, `key`, `uuid`, `guid`, `pk`, `rowid`) in a csv or parquet table gets `hash` in its own namespace when the suggestion is `redact`, which writes one constant, whichever rule chose it, a classifier hit included. When the suggestion is another strategy that makes different keys equal, such as `truncate`, it is kept and the review note offers `hash`, because another column may refer to the key. A review that edits a grouped key to `hash` without a namespace keeps the
group's namespace, and `shared_keys` of the reviewed result lists only members still hashed in it.

New names, all additive: `StarterConfig.shared_keys` (a tuple of `SharedKey`), `ColumnSuggestion.inferred_key`,
two `ColumnSuggestion.decided_by` values (`shared_key`, `unique_key`), and `profiling.DECIDED_BY`, the one
ordered list of `decided_by` values. A consumer with a closed list of `decided_by` values must read
`DECIDED_BY`; the first CLI pin past this release must read `profiling.DECIDED_BY` and drop its own
tuple. The new modules live in the `profiling.starter` package.
