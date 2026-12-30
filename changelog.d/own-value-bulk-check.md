### Changed (faster own-value check for text columns, OWN-VALUE-SPEED, 2026-12-30)

Masking a text column with `faker` is faster. The check that a masked value differs from the row's
own source value now runs in bulk for plain text, instead of one row at a time in Python. A
10-million-row job with six `faker` columns takes less than half the time. The masked values are
the same as before, byte for byte. Text with non-ASCII characters, number-like text, odd spacing
or control characters is still checked one row at a time.
