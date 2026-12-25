### Added (email_mask plan rules, MASK-KEEP.1, 2026-12-25)

A config that names `email_mask` outside the accepted options, column keys or relationship shapes
is refused at plan with `plan/email_mask_keep_invalid`, `plan/email_mask_option_unknown`,
`plan/email_mask_setting_unsupported`, `plan/email_mask_unsupported_in_nested` or
`plan/email_mask_relationship_ends_differ`.
