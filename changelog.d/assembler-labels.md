### Fixed (assembler labels, ASSEMBLER-LABELS, 2026-12-03)

A source whose pandas column labels are not its Arrow field names (integer labels, tuple labels from a
MultiIndex, or labels that read the same after `str()`) no longer loses, refuses or mixes up columns
on the full-frame route. The output assembler now pairs each frame column with its source field by
position. Untouched columns keep their stored type.
