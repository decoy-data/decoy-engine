Breaking: an option on a later column of a composite group (`coherent_with`) now counts, so such a config can get new masked values once. Two different values for one option of a group are refused (`plan/composite_wiring_inconsistent`), and so is a foreign key between two groups with different options (`plan/relationship_child_rule_differs`): write one value, the same in both groups. A `keep` list stays on every masked member of an address group

### Fixed (every option of a composite group counts, GROUP-OPTIONS, 2026-12-29)

- An option of a composite group counts on whichever column of the group it stands. Before, only the
  options of the first column counted, and the others were ignored without a message. For example,
  `domain_pool: [corp.test]` on the `email` column of a `composite_name_email` group had no effect when
  `first_name` came first. Now the addresses end in `corp.test`.
- Such a config gets new masked values once. To keep the old values, remove the option that had no
  effect. A default value on a later column changes the plan hash and not the masked values.
- Two columns of one group that write one option with different values are refused, and the error names
  both columns. Write the option on one column, or the same value on both. A `keep` list is the exception: it stays on every masked member of an address group. A bundle of
  `composite_custom` is one option.
- Validation judges an option beside those of the whole group: an `email_format` that takes a character
  which a domain on another column does not have is refused before the run.
- A foreign key between two groups accepts equal options on different columns. Different options are
  refused also when they stand beside the key column.
- A group whose first column is part of a composite foreign key gets a new plan hash when that column
  has options that the next one lacks. Before, only the plan seed of `first_name` held its
  `domain_pool: [corp.test]`. After, the seed of `last_name` holds it too. A run of such a job is refused as before.
- The `composite_coherence` check of `post_validation` knows the `email_format` of the group. Before, it
  reported a right address as incoherent when the part before the `@` was not `first.last`, as with
  `{last}@{domain}`.
