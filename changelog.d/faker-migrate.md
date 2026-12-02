Breaking: deterministic `faker` output changes for the listed provider and locale pairs because the pinned Faker moves from 40.23.0 to 40.54.0 (`faker`, `uuid1`, `uuid7`, `currency_code`, `currency_name`, `currency_symbol`); re-run masking to keep joins stable across the change

### Changed (Faker 40.54.0 repin, FAKER-MIGRATE S2, 2026-12-02)

The pinned Faker moves from 40.23.0 to 40.54.0. `scripts/faker-determinism/output_lock.json` is rewritten with `scripts/faker-determinism/output_lock.py --write`. The diff has no removed pair, no newly unstable pair and no newly calendar-dependent pair.

In `en_US` only the currency providers and `uuid1` and `uuid7` change. The name, email, phone and address providers are unchanged there, and so is every `provider` route cell and composite cell of the five harness locales.

Changed digests, by locale and provider (names only, generated from the `output_lock.py --write` diff; `argumented` cells are folded into their provider):

- `am_ET`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_AA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_AE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_BH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_DZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_EG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_JO`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_PS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_SA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `az_AZ`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `bg_BG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `bn_BD`: `bank`, `currency_symbol`, `date_time_between`, `swift`, `swift11`, `swift8`, `uuid1`, `uuid7`
- `bs_BA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `cs_CZ`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `da_DK`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `de`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `de_AT`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_CH`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_DE`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `de_LI`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_LU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `dk_DK`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `el_CY`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `el_GR`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_AU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_BD`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `ssn`, `uuid1`, `uuid7`
- `en_GB`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `en_IE`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `en_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_KE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_MS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_NZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_PK`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_TH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_US`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `es_AR`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CL`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CO`: `adapter synthetic_account_number`, `ascii_company_email`, `ascii_email`, `bank`, `bank_country`, `bban`, `company_email`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dga`, `domain_name`, `hostname`, `iban`, `swift`, `swift11`, `swift8`, `tld`, `uri`, `url`, `uuid1`, `uuid7`, `xml`
- `es_ES`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `mask_pool synthetic_account_number`, `uuid1`, `uuid7`
- `es_MX`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `license_plate`, `uuid1`, `uuid7`
- `et_EE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fa_IR`: `adapter synthetic_account_number`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `fi_FI`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fil_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_BE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_CH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_DZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_FR`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_QC`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ga_IE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `gu_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ha_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `he_IL`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hi_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hr_HR`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hu_HU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hy_AM`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `id_ID`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ig_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `is_IS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `it_CH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `it_IT`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `ja_JP`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ka_GE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ko_KR`: `address`, `administrative_unit`, `csv`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dsv`, `json`, `land_address`, `province`, `psv`, `road_address`, `street_address`, `tsv`, `uuid1`, `uuid7`
- `la`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lb_LU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lt_LT`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lv_LV`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `mr_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `mt_MT`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ne_NP`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ng_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `nl_BE`: `adapter synthetic_account_number`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `nl_NL`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `no_NO`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `or_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `pl_PL`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `pt_BR`: `adapter person_phone`, `adapter synthetic_account_number`, `bank`, `bank_country`, `bban`, `cellphone_number`, `cnpj`, `company_id`, `cpf`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `job`, `job_female`, `job_male`, `msisdn`, `phone_number`, `rg`, `ssn`, `swift`, `swift11`, `swift8`, `uuid1`, `uuid7`
- `pt_PT`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ro_RO`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ru_RU`: `adapter synthetic_account_number`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `sk_SK`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sl_SI`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sq_AL`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sv_SE`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sw`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ta_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `th`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `th_TH`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tl_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tr_TR`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tw_GH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `uk_UA`: `adapter synthetic_account_number`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `uz_UZ`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `vi_VN`: `adapter address_city`, `adapter address_full`, `adapter address_state`, `adapter address_street`, `adapter address_zip`, `address`, `administrative_unit`, `building_number`, `city`, `city_prefix`, `csv`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dsv`, `json`, `postcode`, `postcode_in_state`, `psv`, `state`, `state_abbr`, `street_address`, `street_name`, `tsv`, `uuid1`, `uuid7`
- `yo_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zh_CN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zh_TW`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zu_ZA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`

Added: the locales `mk_MK`, `si_LK` and `sr_BA`; the `file_path` keyword `allowed_path_traversal_elements` in every locale; `use_alphanumeric` on `pt_BR` `cnpj` and `company_id`; `license_plate_by_state` `state_abbr`; new `vi_VN`, `es_MX` and `pt_BR` provider names.

Changed: `uuid1` and `uuid7` in every locale (reflected and argumented, 428 cells): digest changed and no longer depends on the calendar. They now draw their timestamp from the seeded generator, so two calls from one seed give equal values.

Changed: `date_time_between` with equal bounds, every locale: digest changed.

Changed: `pyfloat(positive=True, max_value=0)` raised `RecursionError` under 40.23.0 and returns a float under 40.54.0. A negative `max_value` raises `ValueError` on both versions.

The parked platform stays on Faker 40.23.0 until it repins. `.github/dependabot.yml` now excludes `faker` from the `python-minor-patch` group.
