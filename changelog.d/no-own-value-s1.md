### Added (one-to-one placement can exclude value ids, NO-OWN-VALUE S1, 2026-12-16)

One-to-one pool placement takes an optional per-key set of value ids that the key must not receive. An excluded home slot moves the key to the next free allowed slot, or swaps it with a placed key when both stay legal. A key with no legal slot raises a placement error that names counts only. No caller passes excluded ids yet, so no output changes.
