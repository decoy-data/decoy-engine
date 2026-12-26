### Added (ip_prefix plan rules, MASK-KEEP.3, 2026-12-26)

A config that names `ip_prefix` outside the accepted options, column keys or relationship shapes
is refused at plan with `plan/ip_prefix_keep_invalid`, `plan/ip_prefix_option_unknown`,
`plan/ip_prefix_setting_unsupported`, `plan/ip_prefix_unsupported_in_nested` or
`plan/ip_prefix_relationship_key_unsupported`.
