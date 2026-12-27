### Changed (`decoy init` reads ZIP codes as ZIP codes, INIT-STARTERS, 2026-12-27)

- A ZIP column is now written as `geo_generalize(type: zip, cascade: [zip3, suppress])` instead of `truncate(length: 3)`. It keeps three digits or writes an empty cell.
- A cell comes out empty when it is not a 5 or 9 digit ZIP code, such as a number that lost its leading zero, or when its 3-digit area is withheld: 20,000 people or fewer in the 2000 or 2020 Census, or not known. The note beside the column says that a cell can come out empty, and the run counts the cells it could not read. Store ZIP codes as text with all their digits to keep them.
