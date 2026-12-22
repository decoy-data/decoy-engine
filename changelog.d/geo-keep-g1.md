### Changed (locality index and kept-state coherence check, GEO-KEEP G1, 2026-12-22)

The `us_zip5_city_state` table gains one locality index (scope, candidates, block) with state-scoped candidate selection. The address generators do not use it yet, so generated and masked addresses do not change.

The post-run composite coherence check changes. It now requires keep roles and a passthrough state column before it accepts a kept state, and it checks the masked output cells in their existing types. A row with a null kept state was skipped before; it is now counted when city and ZIP are present, and it fails if that pair is not in the locality table. A ZIP that is not text gets a full in-scope scan instead of the ZIP prefilter. The coherence report and its pass or fail result can therefore change.
