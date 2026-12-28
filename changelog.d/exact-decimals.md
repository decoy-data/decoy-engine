### Fixed (exact decimals and days in a condition, EXACT-DECIMALS, 2026-12-28)

- A decimal column compares with the number as it is written, in a `when:` and in a transform: `price == 1.10` finds 1.10. It found nothing. An integer column compares exactly with a number that has a fraction, in a transform as in a `when:`. A number whose exponent is written with ten digits or more is refused.
- A `filter` compares a `date` column with a quoted day.
- A `derive` that names one column copies it, also text and dates. It stopped the run.
- A text column beside a column of another type is refused in a transform. Every row had the same answer.
