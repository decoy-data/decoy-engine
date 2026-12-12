### Added (sampled_values_withheld quality warning, LEAK-ROWLEVEL, 2026-12-12)

`sampled_values` withholds the samples of a column whose output text can come from its own source. It records the quality warning `warning/sampled_values_withheld` with the detail `reason` set to `text_not_fresh` and `withheld_samples` set to the number of samples withheld.
