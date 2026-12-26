### Added (ip_prefix strategy, MASK-KEEP.3, 2026-12-26)

The `ip_prefix` mask strategy writes, for an IPv4 or IPv6 address, another address of the same family with the same first `keep_bits_v4` or `keep_bits_v6` bits. It needs a namespace and a mask secret. It refuses `plan/ip_prefix_requires_namespace` at plan and `runtime/ip_prefix_keep_invalid`, `runtime/ip_prefix_option_unknown`, `runtime/ip_prefix_requires_namespace` and `runtime/ip_prefix_requires_text` at run. A text cell that is not an address is written as `0.0.0.0` under the `warning/ip_prefix_malformed_values` warning.
