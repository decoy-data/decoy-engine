### Fixed (typed columns in the output check, TYPED-CHECK, 2027-01-01)

With post-scan integrity on, a typed column in a run that masks in chunks, or that also generates
tables, is compared by its declared type, as in a run that holds the whole table. A run that writes
to a sink and quarantines rows compares the rows it kept.
