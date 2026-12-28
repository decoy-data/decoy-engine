### Added (the parts of a folder source in the evidence record, SRC-PREFIX-E3, 2026-12-28)

- An input entry of the evidence record can list the parts of a folder source: `parts`,
  `parts_pattern` and `fingerprint_method: parts`. Older records keep their bytes and hashes.
- A parts source gives the list and each part's SHA-256 with `part_digests()`. A set that changed
  is refused with `runtime.lazy_source_changed`.
- An entry is written with `parts`, `parts_pattern` and the method `parts` together or not at all.
