Breaking: a composite group whose columns write different provider options is refused at plan compile (`plan/composite_wiring_inconsistent`): write the options on the first column of the group, and the same options or none on the others

### Fixed (composite groups are judged before a run, SYNTHETIC-IDS, 2026-12-28)

- The columns of a composite group (`coherent_with`) write the same provider options, or only the
  first column writes them. Different options are refused, and the error names both columns.
- `decoy validate` refuses a `composite_custom` bundle that a run cannot draw: an unknown provider, a
  provider with no pool of values (such as `synthetic_mrn`, `synthetic_ndc` or `uuid`), a composite
  inside a bundle, more than 4 items, or an item without a `column` or `provider`.
- `decoy validate` refuses a `nested` column in the single form whose child is `faker` and that names no
  `provider`, and a `faker` child whose provider is a composite.
- The notes of a scan for SSN, MRN, NPI, IBAN and NDC columns name an `fpe` rule that validation
  accepts.
