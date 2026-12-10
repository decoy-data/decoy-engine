### Added (international check-digit schemes, INTL-IDS.1, 2026-12-10)

- `decoy_engine.checksums.validate` and `calc_check_digit` accept nine national identifier schemes:
  `gb_nhs`, `ca_sin`, `in_aadhaar`, `au_tfn`, `de_idnr`, `fr_nir`, `es_dni`, `es_nie` and
  `it_codice_fiscale`, validated through python-stdnum (already a core dependency). A malformed body
  raises `ValueError`; an NHS or TFN body with no valid check digit raises `ValueError`. Each scheme
  cites its published standard in the `checksums` module docstring.
- FPE checksum mode keeps its seven schemes and refuses the new ones with the existing
  `plan.fpe_checksum_unknown_scheme`. No existing behavior changes.
