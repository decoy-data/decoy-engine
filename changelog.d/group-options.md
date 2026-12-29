Breaking: an option on a later column of a composite group (`coherent_with`) now counts, so a config that has one gets new masked values once; two different values for one option of a group are refused (`plan/composite_wiring_inconsistent`)

### Fixed (every option of a composite group counts, GROUP-OPTIONS, 2026-12-29)

- An option of a composite group counts on whichever column of the group it stands. Before, only the
  options of the first column counted, and the others were ignored without a message. For example,
  `domain_pool: [corp.test]` on the `email` column of a `composite_name_email` group had no effect when
  `first_name` came first. Now the addresses end in `corp.test`.
- Such a config gets new masked values once. To keep the old values, remove the option that had no
  effect.
- Two columns of one group that write one option with different values are refused, and the error names
  both columns. Write the option on one column, or the same value on both. A bundle of
  `composite_custom` is one option.
