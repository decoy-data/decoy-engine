### Fixed (names in scan, file and generation errors, NAMES, 2026-12-30)

The errors for a source that cannot be read, a denied or unreadable file, a fixed-width cast or
width fault, a snapshot's joint or high-cardinality refusal and a pool that runs out show a table
or column name only when it is a plain name, and `<name>` otherwise. A plain name is shown as
before. A name longer than 128 characters or with a character that does not print is refused too.
The fixed-width writer's missing, extra and duplicate column lists follow the same rule. A strict file handle's `display` hides such a name the same way, so reader messages that
print it do too. `ScanSourceError.table` holds the name as shown.
