### Added (own-value run refusals, NO-OWN-VALUE S0b, 2026-12-13)

Three pending runtime reasons for masking draws that would deliver the row's own source value or have no other value to deliver: `runtime/own_value_no_alternative`, `runtime/own_value_forced_swap` and `runtime/own_value_comparison_unproven`. Each message names the table and column and nothing from the data. A run raises them before delivery and before a second draw. Nothing raises them yet.
