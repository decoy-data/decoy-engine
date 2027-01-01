### Fixed (e-mail search on long text, EMAIL-LINEAR, 2027-01-01)

`text_redact`, `text_mask` and every other search for e-mail addresses now take time in line with
the length of a cell. A long run of characters without a match took the square of its length: one
cell of some hundred thousand characters could stall a run. The hits do not change.

`decoy_engine.detection` has two new functions, `contains_email(text)` and `contains_iban(text)`.
The warning codes `warning/unmasked_value_found` and `warning/unmasked_check_incomplete` are registered; no release gives
either warning yet.
