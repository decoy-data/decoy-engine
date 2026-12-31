### Changed (record inputs, refusal texts and one reason, SMALL-POINTS, 2026-12-31)

An input fingerprint of an evidence record can carry `format` and `layout`, as an output does. A
record without them reads and writes as before. A reader from before this change refuses the new
keys.

A declared type that lacks `parse_format` or `logical_type` says which one to add, with an
example, and an unknown format id lists the known ids. The refusal of a repeated character in an
`fpe` charset says that the value is not a known name and lists the names. The advice for a type
mismatch names no engine file, and says that no column can be declared true/false.

`atomic_write_failed` is a registered reason in the `decoy` namespace. The engine does not raise
it.
