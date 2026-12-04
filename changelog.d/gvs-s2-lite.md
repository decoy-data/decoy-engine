### Changed (reference random draws replayed in chunks, GEN-VECTOR-STREAMS S2-lite, 2026-12-04)

Generating a `reference` column with `distribution: random` is faster. The engine now draws
the key indices in chunks of up to 4096 and picks the keys from the parent list, instead of
calling `choice` once per row. Output bytes and the generator state after each batch are the
same as before. Weighted, sequential and empty-pool references, and all other column types,
are unchanged.
