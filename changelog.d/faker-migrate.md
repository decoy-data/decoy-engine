Breaking: deterministic `faker` output changes for the listed provider and locale pairs because the pinned Faker moves from 40.23.0 to 40.54.0 (`faker`, `uuid1`, `uuid7`, `currency_code`, `currency_name`, `currency_symbol`); re-run masking to keep joins stable across the change

### Changed (Faker 40.54.0 repin, FAKER-MIGRATE S2, 2026-12-02)

The pinned Faker moves from 40.23.0 to 40.54.0. `scripts/faker-determinism/output_lock.json` is rewritten with `scripts/faker-determinism/output_lock.py --write`. The diff has no removed pair, no newly unstable pair and no newly calendar-dependent pair.

In `en_US` only the currency providers and `uuid1` and `uuid7` change. The name, email, phone and address providers are unchanged there, and so is every `provider` route cell and composite cell of the five harness locales.

Changed digests, by pair:

- `uuid1` and `uuid7`: all 107 locales.
- `currency_symbol`: all 107 locales. `currency_code` and `currency_name`: 90 locales.
- `bank`: 26 locales (`bn_BD`, `cs_CZ`, `da_DK`, `de`, `de_AT`, `de_DE`, `en_IE`, `en_PH`, `es`, `es_CO`, `es_ES`, `fi_FI`, `fil_PH`, `fr_FR`, `it_IT`, `nl_NL`, `no_NO`, `pl_PL`, `pt_BR`, `pt_PT`, `ro_RO`, `sk_SK`, `th`, `th_TH`, `tl_PH`, `tr_TR`).
- `bban` and `iban`: `da_DK`, `en_IE`, `es`, `es_CO`, `es_ES`, `fa_IR`, `nl_BE`, `no_NO`, `pt_BR`, `ru_RU`, `uk_UA`.
- `vat_id`: `bg_BG`, `de`, `de_DE`, `en_GB`, `it_IT`.
- `swift`, `swift8` and `swift11`: `bn_BD`, `es_CO`, `pt_BR`.
- `ssn`: `en_CA`, `pt_BR`.
- `pt_BR`: `cnpj`, `cpf`, `company_id`, `cellphone_number`, `job`, `job_female`, `job_male`, `msisdn`, `phone_number`, `rg`, `bank_country`.
- `ko_KR` and `vi_VN`: the address family (`address`, `city`, `state`, `street_name`, `street_address`, `postcode` and related names).
- The masking providers: `synthetic_account_number` in `da_DK`, `en_IE`, `es`, `es_CO`, `es_ES`, `fa_IR`, `nl_BE`, `no_NO`, `pt_BR`, `ru_RU` and `uk_UA`; `person_phone` in `pt_BR`; `address_city`, `address_full`, `address_state`, `address_street` and `address_zip` in `vi_VN`. The `mask_pool` cell `es_ES synthetic_account_number` moves with its adapter cell.

Added: the locales `mk_MK`, `si_LK` and `sr_BA`; the `file_path` keyword `allowed_path_traversal_elements` in every locale; `use_alphanumeric` on `pt_BR` `cnpj` and `company_id`; `license_plate_by_state` `state_abbr`; new `vi_VN`, `es_MX` and `pt_BR` provider names.

Changed: `uuid1` and `uuid7` in every locale (reflected and argumented, 428 cells): digest changed and no longer depends on the calendar. They now draw their timestamp from the seeded generator, so two calls from one seed give equal values.

Changed: `date_time_between` with equal bounds, every locale: digest changed.

Changed: `pyfloat(positive=True, max_value=0)` raised `RecursionError` under 40.23.0 and returns a float under 40.54.0. A negative `max_value` raises `ValueError` on both versions.

The parked platform stays on Faker 40.23.0 until it repins. `.github/dependabot.yml` now excludes `faker` from the `python-minor-patch` group.
