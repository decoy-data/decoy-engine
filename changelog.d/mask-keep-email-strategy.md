### Added (email_mask strategy, MASK-KEEP.1, 2026-12-26)

The `email_mask` mask strategy replaces the local part of an email address with a keyed token and
keeps the domain (`keep: domain`) or its class (`keep: domain_class`). It refuses with
`plan/email_mask_requires_namespace`, `runtime/email_mask_keep_invalid`,
`runtime/email_mask_option_unknown`, `runtime/email_mask_requires_namespace` or
`runtime/email_mask_requires_text`, reports cells with no usable domain as
`warning/email_mask_malformed_values`, and the native routes decline it with
`route/kernel_less_per_row_text`.
