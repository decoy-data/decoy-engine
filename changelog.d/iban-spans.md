Breaking: `text_redact` and `text_mask` match an IBAN at its registry country's length, whatever stands around it, so stored output can change for affected cells.

### Fixed (IBAN spans in free text, IBAN-SPANS, 2026-12-27)

- The `iban` span detector matches a number of a registry country at that country's length, in either case, with at most 30 whitespace characters between two characters, whatever stands before or after it. A run of capitals, digits and whitespace that passes mod 97 for a country in the engine's own list also matches, at any IBAN length: the first four characters written together, then 11 to 34 such characters, 15 to 34 letters and digits in all. A number outside both is not matched. Spans that overlap are one span, and two numbers that only touch are two.
- A compiled companion built for an older detector catalog is not used for text detection; the Python path runs.
