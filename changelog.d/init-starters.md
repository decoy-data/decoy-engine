### Changed (what `decoy init` now writes, INIT-STARTERS, 2026-12-27)

- A column that is recognised only by its values, with no hint in its name, is now written as `hash` when the usual starter for that kind cuts, merges or blanks values. An example is an order number that looks like a ZIP code. The same value gets the same token in one namespace, so a join holds, and the review note says why and how to change it. A column whose name hints its type keeps the suggestion it had. A column stored as a float or as a timestamp with no zone keeps it too, because `hash` cannot read those types.
- A card security code (CVV) that the scan detects is written as `redact`, with or without a hint in the column name. A column used as a join key still gets `hash`.
- A diagnosis code (ICD-10) column is now written as `hash`. When the column name says diagnosis, the note names `code_set` as the choice for output that still looks like a code.
- The ZIP note now gives the whole Safe Harbor rule: 3 digits only where the area has more than 20,000 people, else 000. `truncate` does not write 000.
- A run with `post_scan.distribution` now warns when a column that is 90% distinct or more comes out of a cutting strategy such as `truncate` with fewer distinct values. `redact` is not reported.
