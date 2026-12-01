### Added (Native bucketize and top_code entry points, BUCKET-TOPCODE-NATIVE A2, 2026-11-30)

The native route now has entry points for `bucketize` and `top_code`, with the params they read and the config checks that send a column to the pandas strategy. A `bucketize` integer width of 2**53 or more, or a declared integer output, is declined by code. Nothing calls the entry points yet, so no run changes.
