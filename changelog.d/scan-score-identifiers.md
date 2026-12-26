Breaking: a scan now counts every direct identifier it recognizes (card number, address, IBAN and the others listed under QA-SCAN-SCORE-1), so `pii_score` can rise for such a column and `pii_candidate` can become true. A drift check against a baseline from an older engine can report `pii_bucket_increased`: review the column, then scan again and save a new baseline. `pre_scan` with `on_findings: fail` can refuse a run that passed before, because the pipeline leaves such a column unmasked: give the column a masking rule

### Fixed (a scan flags every direct identifier it recognizes, QA-SCAN-SCORE-1, 2026-12-26)

The scan recognized card numbers, street addresses, IBANs and other identifiers, but its PII score
counted only email, SSN, phone and name matches, plus ZIP codes and dates at a lower weight. A
column of valid card numbers scored 0.15 and was not a PII candidate, and the `pre_scan` check
before a run gave no finding when the pipeline left it unmasked.

Each built-in detector now states what a match identifies, and the score reads that:

- A person, account or device on its own: email, SSN, phone, fax, first, last and full name, address, card number, card security code, IBAN, NPI, health plan id, license number, vehicle id, device id, biometric id and IPv4 address. Every match makes the column a PII candidate.
- A person only together with other columns: ZIP code, date, medical record number and URL. A column where every value matches is a candidate; below that, it depends on the match rate and on how unique the values are. The medical record number is here because its column names include plain account and customer ids.

The scan still reports an ICD-10 match, and the match does not raise the flag, as before: a diagnosis
code names no one, and plain keys such as `C001` have the same form. What the detectors match, the confidence they report and the rules `decoy init`
proposes do not change. The strongest match sets the score when several detectors match. A custom
detector with an id of its own still adds no score.
