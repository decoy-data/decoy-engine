### Added (`decoy init` says which columns no longer fit, INIT-STARTERS, 2026-12-27)

- The note beside a column now says when the masked output may not fit the old column type, length or unique rule. Examples are "number becomes text, 64 characters" for a hashed number and "length can change, values can repeat" for a made-up email address. `init --json` gives the same facts as full sentences, and the legend at the top of the file explains the words.
- The new note kind is `schema_fit`. No rule and no masked value changes.
- The legend line for a number that looks like a key now says how to join it: give the other column `hash` in the same namespace.
