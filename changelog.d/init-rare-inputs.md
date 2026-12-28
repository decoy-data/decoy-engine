### Changed (`decoy init` keeps joins and writes runnable configs for more inputs, INIT-RARE-INPUTS, 2026-12-28)

- A column name that one table's values identify is hashed in one namespace in every table that would otherwise redact it.
- Where one table holds a hashed column's whole numbers as text and another as integers, the text column is declared `logical_type: integer`, so equal numbers get equal tokens. A run stops on a cell there that is not a whole number. It is declared only from a whole read in which every cell is a plain whole number; otherwise both column notes say that equal ids do not get equal tokens.
- A column named `vault`, or with another reserved name, gets the namespace `key-<name>`.
- A fixed-width target gets wider fields, and later fields move, where the masked value does not fit the source layout. The column note says so.
- A column stored as decimal numbers or zoneless timestamps is redacted where `hash` was suggested for it.
- The note of a diagnosis code recognised by its values names `code_set`.
