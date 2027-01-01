### Fixed (output formats in the output check, OUTPUT-COMPARE, 2027-01-01)

With post-scan integrity on, a column that declares an `output_format` is compared value against
value, so a value left as it was is found however it is written.
