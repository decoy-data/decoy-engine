Breaking: a `faker` or composite draw no longer returns the row's source value in another letter case or spacing, so the output of those rows changes: mask related tables again together

### Changed (a masked value is never the source in another spelling, OWN-VALUE-FOLD, 2026-12-27)

A source value and a drawn value are now the same value when they differ only in letter case or in
outer or repeated spaces (`RIVERA` and `Rivera`). The draw then takes its second keyed pick. This
covers pooled `faker` providers, `random_choice`, nested `faker` children and composite members.
In `reuse` mode no other row changes. In `unique` and `match_source_cardinality` another value can
move with a changed pick. A two-value set over its own values in another case is now refused
(`own_value_forced_swap`), as it is for the same case. Each pool's index is larger, so a run close
to a pool byte budget can now be refused by that budget.
