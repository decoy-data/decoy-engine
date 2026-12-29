### Fixed (composite bundles are judged before a run, SYNTHETIC-IDS, 2026-12-28)

- `decoy validate` refuses a `composite_custom` bundle that a run cannot draw: an unknown provider, a
  provider with no pool of values (such as `synthetic_mrn`, `synthetic_ndc` or `uuid`), a composite
  inside a bundle, more than 4 items, or an item without a `column` or `provider`.
- `decoy validate` refuses a `nested` column in the single form whose child is `faker` and that names no
  `provider`, and a `faker` child whose provider is a composite.
- The notes of a scan for SSN, MRN, NPI, IBAN and NDC columns name an `fpe` rule that validation
  accepts.
