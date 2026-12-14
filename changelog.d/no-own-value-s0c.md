### Added (own-value draw helpers, NO-OWN-VALUE S0c, 2026-12-13)

`keyed_slots` and `nth_allowed_slot` in `decoy_engine.generation.pool`: a keyed draw over a replacement set that takes a second keyed draw when the first pick is the row's own source value. Small sets are checked against the pair rules first and refused with the S0b reasons when they disagree. Nothing calls them yet, so no output changes.
