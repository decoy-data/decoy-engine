### Changed (record inputs, refusal texts and one reason, SMALL-POINTS, 2026-12-31)

An input fingerprint of an evidence record can carry `format` and `layout`, as an output does. A
record without them reads and writes as before. A reader from before this change accepts such a
record and keeps the keys in its raw payload, but its default export withholds the record and its
writer refuses the keys.

A declared type that lacks `parse_format` or `logical_type` says which one to add, with an
example, and an unknown format id lists the ids that the setting takes. The advice for a type
mismatch names no engine file, and says that no column can be declared true/false.

`decoy/atomic_write_failed` is a registered reason. The engine does not raise
it.
