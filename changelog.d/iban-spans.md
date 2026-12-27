Breaking: `text_redact` and `text_mask` replace an IBAN at its country's length, whatever stands around it, so masked output changes for cells that hold one.

### Fixed (IBAN spans in free text, IBAN-SPANS, 2026-12-27)

- The `iban` span detector matches a number at its country's length, in either case, with short runs of whitespace between its characters, whatever stands before or after it. Two numbers glued together give two matches.
- A compiled companion built for an older detector catalog is not used for text detection; the Python path runs.
