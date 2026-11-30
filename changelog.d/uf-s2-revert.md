### Changed (passthrough columns back on the pandas frame, LARGE-STRING-CAST UF-S2 revert, 2026-11-29)

The change that kept untouched passthrough columns in Arrow (#856) is reverted. Full-frame columns that pandas cannot hold (for example time64 ns, or a date in year 10183) are refused again with `full_frame_value_unrepresentable`, as before #856. The change will return with its own tests.
