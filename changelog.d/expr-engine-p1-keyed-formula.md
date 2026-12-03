Breaking: drawing mask formulas now give different output and need a mask secret.

### Changed (Mask formula draws are keyed by the mask secret, EXPR-ENGINE-P1, 2026-12-03)

A mask `formula` that calls `randint`, `choice`, `random` or `gauss` used to draw from one `random.Random` per column, seeded from the column name and the formula text. Anyone with the config and the output could replay the noise and undo it, and a null row moved every later row.

Each row now seeds its own Random from the mask secret, the table and column, and the full-table row number. The output of every drawing formula changes, so regenerate stored output. A job with a drawing formula now needs a mask secret and is refused at admission without one (`keyed_strategy_requires_secret`). A formula that names no draw function is unchanged and still needs no secret. A nested child formula keys on its JSON leaf position.
