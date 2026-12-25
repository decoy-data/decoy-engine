### Added (national identifier check-digit schemes, INTL-IDS.1, 2026-12-25)

- Experimental: `decoy_engine.checksums.validate` and `calc_check_digit` accept nine national
  identifier schemes: `gb_nhs`, `ca_sin`, `in_aadhaar`, `au_tfn`, `de_idnr`, `fr_nir`, `es_dni`,
  `es_nie` and `it_codice_fiscale`, validated through python-stdnum. `list_schemes` includes them.
  A malformed body, or an NHS or TFN body with no valid check digit, raises `ValueError`.
- FPE checksum mode does not take them: plan compile refuses them with
  `plan.fpe_checksum_unknown_scheme`, and unmask with `fpe.checksum_unsupported`.
