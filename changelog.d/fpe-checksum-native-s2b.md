Breaking: eligible string `fpe` payload columns with luhn, npi, ean13, gtin, isbn13 or vin checksums now run in the native companion. Checksum FK keys stay on Python. The companion ABI is now `decoy-native-abi-4`.

### Changed (Native fpe checksum columns, FPE-CHECKSUM-NATIVE S2b, 2026-11-30)

An `fpe` column with a `checksum` scheme (luhn, npi, ean13, gtin, isbn13, vin) now runs on the Rust companion on every route when its charset is inside the scheme's ASCII alphabet. The audit probe, `fpe(checksum: npi)` over 120,000 rows, took 39.8 s on the pandas oracle. Output bytes do not change: the Python oracle stays the reference and the tests compare against it. A wider charset, `iban` and checksum FK keys still run on Python and carry their existing decline reasons.

`fpe_transform_batch` takes a keyword-only `checksum` argument, so the companion ABI tag moves from `decoy-native-abi-3` to `decoy-native-abi-4`. An older companion no longer loads with this engine. The load self-test now checks one known answer per scheme as well as the plain FF1 vector, and the loader and the companion status record share that one probe.
