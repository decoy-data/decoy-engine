### Changed (ratchet follows pure code moves, RATCHET-GROWTH MK-E1, 2026-11-30)

The sentry ratchet no longer counts a pure move of a site as baseline growth. A lost key and a grown key of the same sentry pair up when they keep their bound and exactly one of file or qualname, their entries match (`max` may fall, `min` may rise, `category` stays), the two defs are equal once the def's own name is masked, and the old site is gone. File-level keys follow git's rename record. A tie, a raised bound or a surviving old site stays growth. Each admitted move prints `ratchet: <id>: moved <old> -> <new> (inferred or declared; proof)` in the gate output.

A `moved_from` declaration now works on every sentry with a key shape, and a counted entry may be declared moved when its `max` does not rise. The old `re-homed` report line is now the `moved ... (declared` line.
