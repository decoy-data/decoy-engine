### Changed (positional Faker draw moved, NO-OWN-VALUE R1a, 2026-12-14)

The positional Faker draw moves from `execution/native/_operator_step.py` into `execution/native/draw/_faker_array.py`. The sequential, chunked, computed and out-of-core callers import it from there. No output changes.
