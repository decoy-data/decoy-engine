### Added (record kinds can read older schema tags, PRE-FREEZE E4a, 2026-12-13)

A record kind can list exact older payload tags it still reads (`KindSpec.read_aliases`). An aliased record decodes with the kind's current read model and is stripped in a default export instead of withheld. Any other tag is refused as before. No kind lists an alias yet and no write tag changes.
