### Changed (row-level leakage check compares own rows, LEAK-ROWLEVEL, 2026-12-12)

The row-level leakage check compares each masked cell with its own source cell, counting the delivered rows against their own source rows. The faker and date_shift handlers record only which rows were eligible. It no longer asks whether a masked value appears anywhere in the source column. A column with no counts is reported as not checked and fails. It never passes unread.
