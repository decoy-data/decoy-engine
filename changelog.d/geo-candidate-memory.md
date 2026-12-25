### Fixed (address masking no longer keeps a whole state per source address, GEO-KEEP-MEM, 2026-12-25)

`composite_city_state_zip` and `composite_address` remembered every excluded row of the source state for each different source address, about 21 KB each for Texas. A table with a million different addresses could run out of memory. The exclusion is now held as runs of rows, and the memory of past addresses is capped. Every masked value stays the same.
