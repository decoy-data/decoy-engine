### Changed (Sequence, constant and distribution columns build Arrow arrays directly, GEN-VECTOR-STREAMS S1, 2026-11-28)

Streamed generation now builds sequence, constant and distribution columns as Arrow arrays without an intermediate Python list. Output bytes do not change for any seed or batch layout.
