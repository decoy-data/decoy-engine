### Fixed (text lengths with empty cells, MEM-NOTICE, 2026-12-31)

A text column with empty cells now has an average and longest length in the profile, measured over
the cells that have a value. The free-text advisory can therefore warn on a long text column with
empty cells, and stops warning on a short code column whose name only suggested free text.

A job that holds its data sends the memory notice even when a text width is unknown. A plan made
without a `sink` says its answer is provisional when a sink could change it
(`RoutePlan.memory_notice_provisional`).
