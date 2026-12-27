### Changed (the `hipaa` disguise, HIPAA-IDENTIFIERS, 2026-12-27)

- The `hipaa` disguise is now named "HIPAA identifiers" and has version 2026-12-27. Its texts say what the rules cover: 17 of the 18 identifier categories of 45 CFR 164.514(b)(2), A to Q, for the columns a scan recognises. It is not a Safe Harbor certification. Dates are shifted, not reduced to the year, and ages over 89 are not grouped. Review your data for additional identifiers listed in 45 CFR 164.514(b)(2).
- The ZIP rule starts at three digits: `cascade: [zip3, state, suppress]`. A config made from this version writes no full ZIP.
- The other rules, the triggers and the expected fields are the same. An existing `hipaa` config keeps the cascade it holds. To write no full ZIP, remove `zip5` from it. Such a config also gets the new ZIP behaviour of `geo_generalize` in this release, because that is a change of the engine. A tool that compares the version of the disguise with a recorded one sees the new date.
