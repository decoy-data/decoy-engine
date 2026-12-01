Breaking: a generate column of Faker type `word`, `sentence`, `date_of_birth`, `email`, `safe_email`, `free_email`, `company_email`, `user_name`, `phone_number`, `url`, `domain_name`, `ipv4`, `street_address`, `address`, `postcode` or `zipcode` now draws from a pool at 50,000 rows or more, so its values change for a given seed; `generate_rows` refuses a table holding such a column at 50,000 rows or more with `CODE_NOT_CLASS_A`

### Changed (pooled Faker types and key columns, GEN-STREAM-ALL S1b-B, 2026-11-30)

These types now pool, in the five locales the determinism harness certified (`de_DE`, `en_GB`,
`en_US`, `es_ES`, `fr_FR`; `zipcode` only in `en_US`). A pooled column draws from about 10,000
values with repeats, which is faster (10M `email` rows were about 20 minutes) and reproduces the
same bytes for any batch size and for resident or sink runs.

A column of these types that another column joins on keeps per-row draws, so its values stay
distinct: the target of a `reference` column, and the parent key an `inherit` column reads
through. A join target outside the plan is not visible to the engine. Mark it `unique: true` or
`pooled: false`. Columns of the older pooled types (`first_name`, `company` and the certified
locale pairs) are not affected.

`generate_rows` cannot serve a pooled column from a window, so it refuses such a table with
`CODE_NOT_CLASS_A` and the reason `pooled_faker`. A table below 50,000 rows, or one where the
column is a join key, is served as before.
