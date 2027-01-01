### Fixed (e-mail search on long text, EMAIL-LINEAR, 2027-01-01)

`text_redact`, `text_mask` and every other search for e-mail addresses now take time in line with
the length of a cell. A long run of characters without a match took the square of its length: one
cell of some hundred thousand characters could stall a run. The hits do not change.

`decoy_engine.detection` has three new functions: `contains_email(text)`, `contains_iban(text)` and
`count_holding_rows(array)`, which counts the rows of a text column (a view or a dictionary of text too) that hold each kind.
The warning codes `warning/unmasked_email_found`, `warning/unmasked_iban_found` and
`warning/unmasked_check_incomplete` are registered; no release gives these warnings yet.
