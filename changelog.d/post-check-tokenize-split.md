### Fixed (multi-table split declines when a token vault writer is present, POST-CHECK-FIX-A, 2026-12-12)

A job with a token vault writer no longer runs on the multi-table split route. The split declines and the job runs whole, as it already did when a vault writer is present. The split's grouped call does not pass the token vault, so tokens written there were lost.
