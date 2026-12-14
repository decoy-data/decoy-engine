Breaking: `resolve_seed` refuses a missing seed with `seed_required`; composite `generate_bundle` and `build_pool`, `PoolAdapter.generate_batch`, `FakerAdapter.generate_batch` and `MimesisAdapter.generate_batch` with no seed use the default seed zero

### Changed (unseeded generation is deterministic, MASK-VALUE-KEYED S1, 2026-12-14)

A composite spec with no seed, and a `generate_batch` call with no seed on PoolAdapter, FakerAdapter or MimesisAdapter, now give the same values as an explicit seed of zero. Before, each call drew a fresh seed from the operating system. For fresh values, set `determinism: fresh` in config or pass `seed=fresh_seed()` in the library. A new helper, `resolve_generation_seed`, applies this default in one place. `resolve_seed(None)` now raises `seed_required` (new reason code) so no masking draw can take OS entropy by accident.

The six composite factories (address, city_state_zip, custom, name_email, person, provider) no longer keep a pool between calls, so a changed slot config shows in the next call.

### Added (acceptance harness, MASK-VALUE-KEYED S1, 2026-12-14)

`tests/acceptance/mask_value_keyed/` holds the case registry and one delivery checkpoint (`run_case`) for the value-keyed masking row. Cells that fail on the base are strict expected failures; each later slice removes its own.
