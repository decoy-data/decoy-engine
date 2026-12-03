### Added (Scratch arena sweep removal, F26 E3b-2, 2026-12-02)

`decoy_engine.fileaccess.sweep_scratch(apply=True)` removes the scratch arenas in the scratch root that are proved dead, and counts each one as `removed` or `failed`. It uses the same removal steps as an arena's own reclaim, so a live arena, another user's arena and any directory without a valid marker are left alone. An empty arena-named directory with a free lock is removed with a plain `rmdir`.
