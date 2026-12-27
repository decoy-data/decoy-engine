### Changed (`decoy init` reads ZIP codes as ZIP codes, INIT-STARTERS, 2026-12-27)

- A ZIP column is now written as `geo_generalize(type: zip, cascade: [zip3, suppress])` instead of `truncate(length: 3)`. A ZIP code that was stored as a number and lost its leading zero no longer gives three wrong digits: the cell comes out empty.
- A cell also comes out empty when it is not a 5 or 9 digit ZIP code, or when its 3-digit area is small or unknown. The note beside the column says that a cell can come out empty, and the run counts the cells it could not read. Store ZIP codes as text with all their digits to keep them.
