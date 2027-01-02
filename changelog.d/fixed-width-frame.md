Breaking: `exact_record_width` of a fixed-width layout is `true`, `false` or unset (`FixedWidthLayout.exact_record_width`), and an unset layout now refuses text outside its columns

### Changed (fixed-width framing checks, FIXED-WIDTH-FRAME, 2027-01-02)

A fixed-width source now checks its lines by default. With `exact_record_width` unset, every character in a gap between two columns, or after the last column, must be a space. A line that breaks this stops the run before anything is published, with `runtime/fixed_width_outside_columns_not_blank`; the message names the file, the line and the position, and never the character. The run also adds one `warning/fixed_width_line_lengths_differ` warning for each table whose lines differ in length from its first line. It gives how many lines differ and the number of the first one, and says a value may have shifted into the next column. The count is the same for a whole read, a bounded read and the row count, and a run lists the warning once.

`exact_record_width: true` keeps its meaning and also applies both checks. `exact_record_width: false` turns both off and reads as before. A line shorter than the layout is refused in every case. A file that has text in a gap or after the last column needs a column for it or `exact_record_width: false`.
