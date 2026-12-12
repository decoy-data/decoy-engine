### Changed (compat corpus capture and explicit fixture policy, RG-GA-1, 2026-12-12)

`tests/integration/compat_corpus/regenerate.py` gains `--real --out DIR`. It appends version-named vault and v2 distribution snapshot files written by the production writers and keeps every existing entry. Default regeneration now refuses a corpus that holds real entries. The out-of-core and FK performance fixtures that carry undeclared payload columns now set `unconfigured_column_policy` to `warn` on purpose, so they no longer depend on the pre-GA default. No engine behavior changes.
